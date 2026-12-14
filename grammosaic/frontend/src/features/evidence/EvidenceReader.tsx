import { WebExcerpt } from "./WebExcerpt";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import type { components } from "../../shared/api/generated";
import { request } from "../../shared/api/client";
import { formatNumber } from "../../shared/formatNumber";
import { Icon } from "../../shared/Icon";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useRelationshipRead } from "../analysis/useRelationships";
import "./evidence.css";

type S = components["schemas"];
export type Location = S["RecordTarget"];
type Link = S["EvidenceLink"];
type Trace = S["EvidenceTrace"];

export const VisitOriginal = createContext<((target: Location) => void) | null>(
  null,
);

const names: Partial<Record<Location["kind"], string>> = {
  code: "代码运行",
  common_sample: "共同样本",
  measurement: "测量定义",
  job: "冻结输入",
  result: "拟合读数",
  passage: "来源读件",
  message: "研究原话",
  observation: "原始读件",
  task: "助手答复",
  inquiry: "研究问题或概念",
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
  result: "打开拟合结果",
  report: "打开报告",
  job: "查看冻结输入",
};

function describe(item: Location) {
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

function EvidenceBody({ value }: { value: Trace }) {
  const original = value.original ?? {};
  const table = original.table as
    | { columns: string[]; rows: string[][]; row_indices: number[] }
    | undefined;
  const text = typeof original.text === "string" ? original.text : undefined;
  const detail = original.value ?? original.preview ?? original.content;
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
  const member =
    reading?.member_index != null
      ? (original.members as S["CommonSampleView"]["members"])?.[0]
      : undefined;
  const choices = original.choices as
    | { weighting?: string; estimand?: string }
    | undefined;
  const comparisons = original.comparisons as string[] | undefined;
  return (
    <>
      {original.status === "superseded" && (
        <p className="evidence-note">这是修订前的判断，以下保留当时的依据。</p>
      )}
      {text && original.web_excerpt ? <WebExcerpt original={original} /> : text && value.target.kind !== "task" && (
        <p className="evidence-text">{text}</p>
      )}
      {comparisons?.map((caption, index) => (
        <p key={index}>{caption}</p>
      ))}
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
            样本第 {reading.member_index + 1} 条　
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
          <span
            data-focus={metric === "row_proportion" || metric === "row_total"}
          >
            行内占比　{formatNumber(cell.weight)} /{" "}
            {formatNumber(cell.row_total)}　
            {cell.row_proportion == null
              ? "—"
              : formatNumber(cell.row_proportion * 100) + "%"}
          </span>
          <span
            data-focus={
              metric === "column_proportion" || metric === "column_total"
            }
          >
            列内占比　{formatNumber(cell.weight)} /{" "}
            {formatNumber(cell.column_total)}　
            {cell.column_proportion == null
              ? "—"
              : formatNumber(cell.column_proportion * 100) + "%"}
          </span>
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
      {detail != null && <Reading value={detail} />}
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
        original.input_id,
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
                [
                  "input_id",
                  "content_result_id",
                  "quantities",
                  "source",
                  "reading",
                  "selected_cell",
                ]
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
        const labelText = reverse || role !== "cited" ? label : name || label;
        const supporting = [
          detail,
          name !== labelText && name,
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
  const read = useRelationshipRead(research + body, (signal) =>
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
  const title = marks?.length === 1 ? marks[0] : trace?.title;
  const subtitle = item.row_indices?.length
    ? "原表选区　" + item.row_indices.length + " 行"
    : marks?.length === 1
      ? trace?.title
      : item.artifact_name === title
        ? "运行产物"
        : describe(item);
  const available = inputs.filter((link) => link.role === "available");
  return (
    <ModalAssistantContext.Provider value={null}>
      <Modal
        title="依据与引用"
        headingContent={returnToReport && (
          <button type="button" className="text-button" onClick={returnToReport}>返回报告</button>
        )}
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
              <header>
                <div>
                  {subtitle !== title && <small>{subtitle}</small>}
                  <h2>{title}</h2>
                </div>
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
              <EvidenceBody value={trace} />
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
