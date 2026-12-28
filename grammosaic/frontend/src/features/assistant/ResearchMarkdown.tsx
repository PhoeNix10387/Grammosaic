import {
  Children,
  Fragment,
  createContext,
  useContext,
  type ReactNode,
} from "react";
import { ReadingTable } from "../../shared/ReadingTable";
import Markdown, { defaultUrlTransform, type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkCjkFriendly from "remark-cjk-friendly/parseOnly";
import { remarkFormatNumbers } from "../../shared/remarkFormatNumbers";
import {
  isStudyUploadLink,
  uploadedTable,
  type ResearchFile,
} from "../../shared/api/files";
import { CsvSessionNotice } from "../code/CsvSessionNotice";
import { ReplyReading } from "./ReplyReading";
import { reportProductLabel } from "../report/reportEdition";
import { remarkTableRows } from "./remarkTableRows";
import type { PathTarget } from "../../shared/api/workspace";
import { replyDestination, type Task } from "./taskState";

// Let a value and its parenthesized details wrap independently. A soft
// break keeps the copied text intact and never splits a number or a link.
function cellText(children: ReactNode) {
  return Children.map(children, (child) => {
    if (typeof child !== "string" || !/[（(]/u.test(child)) return child;
    return child.split(/(?=[（(])/u).map((part, index) => (
      <Fragment key={index}>
        {/^[（(]/u.test(part) && <wbr />}
        {part}
      </Fragment>
    ));
  });
}

// Keep the author's label. An explicit number may already be there, but a
// later edition can still make the original link historical.
function editionHint(label: string, children: ReactNode) {
  if (!label) return "";
  const text = Children.toArray(children)
    .filter(child => typeof child === "string").join("").replace(/\s/g, "");
  return label.split("　")
    .filter(cue => !/^第 \d+ 版$/.test(cue) || !text.includes(cue.replace(/ /g, "")))
    .join("　");
}

// Component types must remain stable through workspace refreshes so an open
// reader can return focus to the very same link in a Markdown table.
const LinkContext = createContext<
  | {
      research?: string;
      files?: ResearchFile[];
      workspace: React.ContextType<typeof ReplyReading>;
      replyTarget: (url: string) => PathTarget | undefined;
      reportLabel: (id: string) => string;
      onOpenDelivery?: (target: PathTarget) => void;
    }
  | undefined
>(undefined);
const components: Components = {
  table: ReadingTable,
  code: function ReplyCode({ children, className }) {
    const { replyTarget, onOpenDelivery } = useContext(LinkContext)!;
    const original = typeof children === "string" && replyTarget(children);
    return original && original.kind === "common_sample" ? (
      <button
        type="button"
        className="assistant-file-link"
        onClick={() => onOpenDelivery?.(original)}
      >
        {original.design_ref
          ? "查看样本对照"
          : original.scenario_ref
            ? "查看改配差异"
            : "打开原样本"}
      </button>
    ) : (
      <code className={className}>{children}</code>
    );
  },
  td: ({ children, style }) => <td style={style}>{cellText(children)}</td>,
  a: function ReplyAnchor({ children, href }) {
    const { workspace, research, files, replyTarget, reportLabel, onOpenDelivery } =
      useContext(LinkContext)!;
    if (href?.endsWith("/download#download") && isStudyUploadLink(href, research))
      return <a href={href} download>{children}</a>;
    const target = href && replyTarget(href);
    // Only the study's registered whole file can be downloaded from a reply.
    // Cell, row and figure references keep their original reading destinations.
    if (research && href && target && target.kind === "code" &&
        target.artifact_name && !target.row_indices?.length && !target.selection_ids?.length &&
        !target.column && !target.pointer && !target.sample_reading && !target.version &&
        href.endsWith("#download") && !href.includes("?") &&
        decodeURIComponent(href) ===
          `/api/researches/${research}/code-runs/${target.id}/files/${target.artifact_name}#download`) {
      return (
        <>
          <a href={href} download={target.artifact_name.split("/").at(-1)}>{children}</a>
          <CsvSessionNotice inline research={research} run={target.id} name={target.artifact_name} />
        </>
      );
    }
    if (target) {
      const edition = target.kind === "report" ? editionHint(reportLabel(target.id), children) : "";
      return (
        <button
          type="button"
          className="assistant-file-link"
          title={
            target.kind === "personal_note" ? "核对引用的个人笔记" :
            target.kind === "script_revision" ? (
              target.from_revision ? "对照两版脚本" : "打开引用的这版脚本"
            ) :
            target.kind === "report" ? "打开这版研究报告" :
            target.kind === "common_sample" && target.scenario_ref ? "查看这份方案的配对变化" :
            target.kind === "evidence"
              ? "查看原始证据"
              : "在工作台打开原件，可在原件页下载"
          }
          onClick={() => onOpenDelivery?.(target)}
        >
          {children}{edition && <small>　{edition}</small>}
        </button>
      );
    }
    const source = href && uploadedTable(href, research, files);
    if (source && workspace) {
      const label =
        source.reading.filename + (source.row ? ` 第 ${source.row} 行` : "");
      return (
        <button
          type="button"
          className="assistant-file-link"
          data-file-row={source.row}
          title={`打开原表　${label}`}
          aria-label={source.row ? label : undefined}
          onClick={() => workspace.openTable(source)}
        >
          {children}
        </button>
      );
    }
    if (href?.startsWith("/api/") && href.includes("#row="))
      return <span>{children}</span>;
    return href ? (
      <a href={href} target="_blank" rel="noopener noreferrer">
        {children}
      </a>
    ) : (
      <span>{children}</span>
    );
  },
  img: ({ alt }) => <span>{alt}</span>,
};

/** Render the saved text without interpreting HTML or executing embedded code. */
export function ResearchMarkdown({
  text,
  task,
  onOpenDelivery,
  verbatim,
}: {
  text: string;
  verbatim?: boolean;
  task?: Pick<Task, "reply_links" | "products"> & Partial<Pick<Task, "research_id">>;
  onOpenDelivery?: (target: PathTarget) => void;
}) {
  const workspace = useContext(ReplyReading);
  const research = task?.research_id;
  const files = workspace?.research === research ? workspace?.files : undefined;
  const reportLabel = (id: string) => reportProductLabel(
    task?.products ?? [], id, workspace?.research === research ? workspace?.inquiry?.reports : undefined,
  );
  function replyTarget(url: string) {
    if (!onOpenDelivery || !task?.reply_links) return;
    try {
      const key = decodeURIComponent(url);
      return Object.hasOwn(task.reply_links, key)
        ? replyDestination(task.reply_links[key])
        : undefined;
    } catch {
      return undefined;
    }
  }
  return (
    <LinkContext.Provider
      value={{ workspace, research, files, replyTarget, reportLabel, onOpenDelivery }}
    >
      <div className="research-markdown">
        <Markdown
          remarkPlugins={[
            remarkGfm,
            remarkCjkFriendly,
            [remarkTableRows, { research, files }],
            ...(verbatim ? [] : [remarkFormatNumbers]),
          ]}
          urlTransform={(url) =>
            replyTarget(url) ||
            isStudyUploadLink(url, task?.research_id) ||
            /^(https?:|mailto:|#)/i.test(url)
              ? defaultUrlTransform(url)
              : ""
          }
          components={components}
        >
          {text}
        </Markdown>
      </div>
    </LinkContext.Provider>
  );
}
