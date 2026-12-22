import { chapterLabel, PublicationTable, type Chapter, type PublishedTable } from "../sources/PublicationReading";
import { samplingDesignText } from "../../shared/samplingArtifacts";
import {
  RecordIdentity,
  type FormationRecord,
} from "../samples/CommonSampleFormation";
import { denominators, sampleTitle } from "../samples/sampleReadings";
import { WebExcerpt } from "./WebExcerpt";
import { CitedMessage, CitedRows } from "./SourceReadings";
import {
  MaskedPrediction,
  type ValidationSummary,
} from "../samples/MaskedPrediction";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import type { components } from "../../shared/api/generated";
import { request } from "../../shared/api/client";
import { formatNumber } from "../../shared/formatNumber";
import { Icon } from "../../shared/Icon";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { MarkdownReading } from "../../shared/MarkdownReading";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { ScientificDetail } from "../code/ScientificDetail";
import type { ScientificReading } from "../../shared/api/code";
import "./evidence.css";

type S = components["schemas"];
export type Location = S["RecordTarget"];
type Link = S["EvidenceLink"];
type Trace = S["EvidenceTrace"];

export const VisitOriginal = createContext<((target: Location, source?: S["SourceReference"]) => void) | null>(
  null,
);

const names: Partial<Record<Location["kind"], string>> = {
  code: "代码运行",
  common_sample: "共同样本",
  measurement: "测量定义",
  analysis: "分析",
  visualization: "分布图",
  reduction: "降维计算",
  material: "研究材料",
  trial: "试验",
  passage: "来源读件",
  message: "研究原话",
  observation: "原始读件",
  task: "助手答复",
  inquiry: "问题、概念或比较",
  record: "研究判断",
  report: "研究报告",
  input: "运行时输入",
};
const roles = {
  bound: "计算依据",
  available: "可供读取",
  declared: "作者注明使用",
  cited: "引用",
  discusses: "讨论对象",
  unknown: "依据未明",
};
const direct: Partial<Record<Location["kind"], string>> = {
  code: "打开原件",
  common_sample: "查看样本",
  report: "打开报告",
};

export function describe(item: Location) {
  const part = item.row_indices?.length
    ? `${item.row_indices.length} 行${item.column ? "，" + item.column + " 列" : ""}`
    : "";
  const sample =
    item.sample_reading?.weighting === "equal_language"
      ? "每种语言等权"
      : item.sample_reading?.weighting === "members"
        ? "每个成员等权"
        : "";
  if (item.selection_ids?.length)
    return "图中选区（" + item.selection_ids.length + " 项）";
  if (item.kind === "common_sample" && item.sample_reading?.cell)
    return sampleTitle(item.sample_reading);
  return [item.artifact_name || names[item.kind], part, sample]
    .filter(Boolean)
    .join("　");
}

export function TraceButton({
  research,
  target,
  label = "依据与引用",
}: {
  research: string;
  target: Location;
  label?: string;
}) {
  const [selected, setSelected] = useState<Location>();
  return (
    <>
      <button
        type="button"
        className="evidence-button"
        onClick={(e) => {
          e.stopPropagation();
          setSelected(target);
        }}
      >
        {label}
      </button>
      {selected && (
        <EvidenceReader
          research={research}
          target={selected}
          close={() => setSelected(undefined)}
        />
      )}
    </>
  );
}

function EvidenceBody({ value, research }: { value: Trace; research: string }) {
  const original = value.original ?? {};
  const table = original.table as
    | { columns: string[]; rows: string[][]; row_indices: number[] }
    | undefined;
  const text = typeof original.text === "string" ? original.text : undefined;
  const result = original.scientific_result as ScientificReading | undefined;
  const detail = original.value ?? original.preview ?? original.content;
  const design = samplingDesignText(value.target.artifact_name, detail);
  const scroll = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const focus =
      scroll.current?.querySelector<HTMLElement>("[data-focus=true]");
    focus?.scrollIntoView?.({ block: "nearest", inline: "center" });
  }, [table, value.target.column]);
  const cell = original.selected_cell as S["SelectedCell"] | undefined;
  const labels = original.cell_labels as string[] | undefined;
  const reading = value.target.sample_reading;
  const metric = reading?.metric;
  const sources = original.source_records as
    | Record<string, FormationRecord>
    | undefined;
  const columns = original.column_names as Record<string, string> | undefined;
  const member =
    reading?.member_index != null
      ? (original.members as S["CommonSampleView"]["members"])?.[0]
      : undefined;
  const choices = original.choices as
    | { weighting?: string; estimand?: string }
    | undefined;
  const comparisons = original.comparisons as string[] | undefined;
  const quantities = original.quantities as string[] | undefined;
  if (value.excerpt?.row) return <CitedRows research={research} items={[{row:value.excerpt.row,index:0}]}/>;
  if (value.excerpt?.message_id) return <CitedMessage research={research} excerpt={value.excerpt} index={0}/>;
  if (value.excerpt && value.target.kind==="measurement") {
    const source=(original.value as {source_details?:{
      section?:{text:string}; document?:{text:string}; bibliography?:{citation?:string};
      variable?:{name:string};
    }})?.source_details;
    const passage=source?.section??source?.document;
    if(passage?.text)return <>
      {source?.variable?.name && <strong>{source.variable.name}</strong>}
      <div className="source-chapter" lang="und"><MarkdownReading text={passage.text}/></div>
      {source?.bibliography?.citation && <p className="evidence-note">{source.bibliography.citation}</p>}
      <details><summary>章节与版本</summary><Reading value={original.value}/></details>
    </>
  }
  if(value.excerpt?.text)return <>
    <p className="evidence-text">{value.excerpt.text}</p>
    <details><summary>原始读数</summary><Reading value={original.value}/></details>
  </>;
  const passages = original.passages as { text?: string; table?: PublishedTable }[] | undefined;
  if (value.publication && passages?.length) return (
    <section className="evidence-publication" lang="und">
      {passages.map((part, index) => part.table
        ? <PublicationTable key={index} value={part.table} />
        : <p key={index} className="evidence-text">{part.text}</p>)}
      <details><summary>原始读件</summary><Reading value={detail} /></details>
    </section>
  );
  if (original.masking && value.target.kind === "observation") {
    return (
      <MaskedPrediction
        key={value.target.id}
        research={research}
        resultRef={value.target.id}
        value={original.masking as ValidationSummary}
      />
    );
  }
  return (
    <>
      {original.status === "superseded" && (
        <p className="evidence-note">这是修订前的判断，以下保留当时的依据。</p>
      )}
      {text && original.web_excerpt ? (
        <WebExcerpt key={JSON.stringify(value.target)} research={research} target={value.target} original={original} />
      ) : (
        text &&
        value.target.kind !== "task" && <p className="evidence-text">{text}</p>
      )}
      {design && <p className="evidence-text">{design}</p>}
      {original.kind === "comparison" && value.target.kind === "inquiry" && (
        <>
          <p className="evidence-text">{String(original.reason)}</p>
          <p className="evidence-note">要估计的量　{String(original.target)}</p>
          <details>
            <summary>当时的完整方案</summary>
            <Reading value={original} />
          </details>
        </>
      )}
      {comparisons?.map((caption, index) => (
        <p key={index}>{caption}</p>
      ))}
      {!!quantities?.length && (
        <details>
          <summary>核对数值和范围</summary>
          {quantities.map((line) => <p key={line}>{line}</p>)}
        </details>
      )}
      {original.count != null && (
        <p>
          共 {String(original.count)} 条记录
          {original.language_count != null && (
            <>，覆盖 {String(original.language_count)} 种语言</>
          )}
          {original.society_count != null && (
            <>、{String(original.society_count)} 个社会</>
          )}
          ，总权重为 {formatNumber(Number(original.total_weight))}。
          {original.weighting === "equal_language"
            ? "同一种语言对应的多条记录合计占一份。"
            : "每条记录各占一份。"}
        </p>
      )}
      {member && reading?.member_index != null && (
        <section className="evidence-note" aria-label="所选成员">
          <strong>
            样本第 {reading.member_index + 1} 条{"　"}
            {[
              member.language_name || member.language_key,
              member.society_name || member.society_key,
            ]
              .filter(Boolean)
              .join(" × ")}
          </strong>
          {typeof member.weight === "number" && (
            <p>权重　{formatNumber(member.weight)}</p>
          )}
          {sources &&
            Object.entries(sources).map(([key, record]) => (
              <div
                key={key}
                className="evidence-source-record formation-record"
              >
                <strong>{columns?.[key] ?? key}</strong>
                <RecordIdentity record={record} />
              </div>
            ))}
          <details>
            <summary>成员原始记录</summary>
            <Reading value={member} />
          </details>
        </section>
      )}
      {cell && (
        <section className="evidence-cell" aria-label="所选单元格">
          <strong>{labels?.join(" × ")}</strong>
          <span>
            {cell.members} 条记录，权重合计 {formatNumber(cell.weight)}
          </span>
          {denominators(cell).map((rate) => (
            <span
              key={rate.metric}
              data-focus={metric === rate.metric || metric === rate.total}
            >
              {rate.label}　{rate.fraction}　{rate.percent}
            </span>
          ))}
        </section>
      )}
      {table && (
        <div ref={scroll} className="evidence-table">
          <table>
            <thead>
              <tr>
                <th>原行</th>
                {table.columns.map((col, i) => (
                  <th key={i}>{col}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {table.rows.map((row, i) => (
                <tr key={table.row_indices[i]}>
                  <th>{table.row_indices[i] + 1}</th>
                  {row.map((cell, j) => (
                    <td
                      key={j}
                      data-focus={table.columns[j] === value.target.column}
                    >
                      {cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {result && (
        <>
          {result.items.map((item) => (
            <ScientificDetail key={item.key} item={item} />
          ))}
          {result.unassigned.map((issue, i) => (
            <p key={i} className="scientific-limitation">
              尚未定位到本项　{issue.message}
            </p>
          ))}
          {result.unreadable.map((message, i) => (
            <p key={i} role="alert">
              {message}
            </p>
          ))}
        </>
      )}
      {detail != null &&
        (result || design ? (
          <details>
            <summary>
              {design ? "逐组名额和每个对象的原始记录" : "原始结果声明"}
            </summary>
            <Reading value={detail} />
          </details>
        ) : (
          <Reading value={detail} />
        ))}
      {choices?.weighting && (
        <p className="evidence-weight">权重说明　{choices.weighting}</p>
      )}
      {text && value.target.kind === "task" && (
        <details>
          <summary>阅读答复原文</summary>
          <p className="evidence-text">{text}</p>
        </details>
      )}
      {[
        original.sha256,
        original.quantities,
        original.source,
        original.reading,
        original.selected_cell,
        value.target.version,
      ].some((v) => v != null) && (
        <details>
          <summary>版本与读数</summary>
          <Reading
            value={{
              ...(original.sha256 ? { sha256: original.sha256 } : {}),
              ...(value.target.version
                ? { version: value.target.version }
                : {}),
              ...Object.fromEntries(
                ["quantities", "source", "reading", "selected_cell"]
                  .filter((k) => original[k] != null)
                  .map((k) => [k, original[k]]),
              ),
            }}
          />
        </details>
      )}
    </>
  );
}

function Reading({ value }: { value: unknown }) {
  if (!value || typeof value !== "object")
    return <span>{String(value ?? "—")}</span>;
  const data = value as Record<string, unknown>;
  const text = [data.name, data.definition, data.text].filter(
    (s) => typeof s === "string",
  );
  const structured = <pre>{JSON.stringify(value, null, 2)}</pre>;
  return text.length ? (
    <>
      {text.map((line, i) => (
        <p key={i} className="evidence-text">
          {String(line)}
        </p>
      ))}
      <details>
        <summary>完整原件</summary>
        {structured}
      </details>
    </>
  ) : (
    structured
  );
}

function Relations({
  links,
  heading,
  select,
  reverse,
}: {
  links: Link[];
  heading: string;
  select: (t: Location) => void;
  reverse?: boolean;
}) {
  if (!links.length) return null;
  return (
    <section className="evidence-relations">
      <h3>{heading}</h3>
      {links.map(({ label, role, detail, target }, index) => {
        const name = target && describe(target);
        const caption = !reverse && role === "cited" && detail;
        const labelText =
          caption || (reverse || role !== "cited" ? label : name || label);
        const supporting = [
          !caption && detail,
          !caption && name !== labelText && name,
          target?.selection_ids?.length && !reverse && target.artifact_name,
        ]
          .filter(Boolean)
          .join("　");
        const purpose =
          reverse &&
          role === "bound" &&
          target?.artifact_name?.endsWith(".view.json")
            ? "用于绘图"
            : reverse && role === "bound"
              ? "用于计算"
              : reverse && role === "discusses" && target?.kind === "inquiry"
                ? "研究用途"
                : roles[role];
        const body = (
          <>
            <span className="evidence-role" data-role={role}>
              {purpose}
            </span>
            <span>
              {labelText}
              {supporting && <small>{supporting}</small>}
            </span>
          </>
        );
        return target ? (
          <button type="button" key={index} onClick={() => select(target)}>
            {body}
            <Icon name="arrow-right" size={15} />
          </button>
        ) : (
          <p key={index}>{body}</p>
        );
      })}
    </section>
  );
}

function passageHeading(trace?: Trace) {
  const link = trace?.publication;
  const chapter = link?.chapter as Chapter | undefined;
  if (chapter?.title) {
    return {
      title: chapter.title,
      subtitle: [chapterLabel(chapter), link?.year, link?.section?.replace(/^\*\*(.+)\*\*$/, "$1")].filter(Boolean).join("　"),
    };
  }
  if (trace?.target.kind !== "passage") return;
  if (link?.title) return {
    title: link.title,
    subtitle: [link.year, link.page && `第 ${link.page} 页`].filter(Boolean).join("　"),
  };
  const source = trace.original?.source as
    | { title?: string; year?: number }
    | undefined;
  if (!source?.title) return;
  const reading = trace.original?.reading as
    | { location?: { page?: number } }
    | undefined;
  const page = reading?.location?.page;
  return {
    title: source.title,
    subtitle: [source.year, page != null && `第 ${page} 页`]
      .filter(Boolean)
      .join("　"),
  };
}

export function EvidenceReader({
  research,
  target,
  close,
  returnToReport,
}: {
  research: string;
  target: Location;
  close: () => void;
  returnToReport?: () => void;
}) {
  const [trail, setTrail] = useState<Location[]>([target]);
  const item = trail[trail.length - 1];
  const body = JSON.stringify(item);
  const read = useObjectRead(research + body, (signal) =>
    request<Trace>(`/researches/${research}/evidence/trace`, {
      method: "POST",
      body,
      signal,
    }),
  );
  const visit = useContext(VisitOriginal);
  const select = (next: Location) => setTrail((old) => [...old, next]);
  const trace = read.value;
  const inputs = trace?.inputs ?? [];
  const sources = inputs.filter(
    (link) => link.role !== "available" && link.role !== "unknown",
  );
  const uncertain = inputs.filter((link) => link.role === "unknown");
  const marks = trace?.original?.marks as string[] | undefined;
  const passage = passageHeading(trace);
  const title =
    passage?.title ?? (marks?.length === 1 ? marks[0] : trace?.title);
  const subtitle = item.row_indices?.length
    ? "原表选区　" + item.row_indices.length + " 行"
    : marks?.length === 1
      ? trace?.title
      : item.artifact_name === title
        ? "运行产物"
        : passage?.subtitle || (trace?.excerpt && item.kind==="measurement" ? "来源原文" : describe(item));
  const available = inputs.filter((link) => link.role === "available");
  return (
    <ModalAssistantContext.Provider value={null}>
      <Modal
        title="依据与引用"
        headingContent={
          returnToReport && (
            <button
              type="button"
              className="text-button"
              onClick={returnToReport}
            >
              返回报告
            </button>
          )
        }
        close={returnToReport ?? close}
        className="evidence-reader"
        layout="reading"
      >
        <article key={body} className="evidence-sheet">
          {trail.length > 1 && (
            <button
              type="button"
              className="text-button"
              onClick={() => setTrail((t) => t.slice(0, -1))}
            >
              ← 返回上一处
            </button>
          )}
          <ReadFeedback label="依据" {...read} />
          {trace && (
            <>
              {trace.excerpt?.unavailable && <p role="status">暂时无法核实这处原件的位置，以下是当时保存的读数。</p>}
              <header>
                <div>
                  {subtitle !== title && <small>{subtitle}</small>}
                  <h2>{title}</h2>
                </div>
                {visit && trace.publication && (
                  <button type="button" className="text-button" onClick={() => {
                    close();
                    visit(item, trace.publication!);
                  }}>查看原文 →</button>
                )}
                {visit && direct[item.kind] && (
                  <button
                    type="button"
                    className="text-button"
                    onClick={() => {
                      close();
                      visit(item);
                    }}
                  >
                    {direct[item.kind]} →
                  </button>
                )}
              </header>
              <EvidenceBody value={trace} research={research} />
              <Relations
                heading={
                  item.kind === "inquiry" ? "关联的原件" : "这项内容依据什么"
                }
                links={sources}
                select={select}
              />
              {uncertain.map((link, i) => (
                <p className="evidence-note" key={i}>
                  {link.label}
                </p>
              ))}
              <Relations
                heading="在哪里用到"
                links={trace.uses ?? []}
                select={select}
                reverse
              />
              {available.length > 0 && (
                <details>
                  <summary>运行时可读取的文件（{available.length}）</summary>
                  <Relations
                    heading="仅凭挂载记录无法确定是否参与计算"
                    links={available}
                    select={select}
                  />
                </details>
              )}
              {!trace.uses?.length && !inputs.length && (
                <p className="evidence-empty">尚未发现其他引用。</p>
              )}
            </>
          )}
        </article>
      </Modal>
    </ModalAssistantContext.Provider>
  );
}
