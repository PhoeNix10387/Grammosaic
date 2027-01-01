import { ObservationLookup } from "./ObservationDetail";
import { codePart } from "./codeLocator";
import { CurrentQuestion, QuestionLink } from "../research-history/QuestionLink";
import { ParallelWindow } from "./ParallelWindow";
import { chapterLabel, PublicationTable, type Chapter, type PublishedTable } from "../sources/PublicationReading";
import { samplingDesignText } from "../../shared/samplingArtifacts";
import { sourceNumber } from "../../shared/materials";
import { auditBasis, auditFocus, auditObjects, languageEntries, sampleReason, type AuditCounts } from "../samples/sampleReasons";
import {
  RecordIdentity,
  type FormationRecord,
} from "../samples/RecordIdentity";
import { QuestionAdoptions } from "../measurements/AdoptionDetails";
import { EstimateFigure } from "../samples/EstimateFigure";
import { allocationExplanation, contributionWeight, denominators, locatedSampleTitle } from "../samples/sampleReadings";
import { WebExcerpt } from "./WebExcerpt";
import { ReferencedPage } from "../sources/PageImageButton";
import { EditionText, LocateReadings, PersonalDetail, type Edition } from "../knowledge/Readings";
import {useEditionChanges} from "../knowledge/editions";
import {ContrastFigure,type Comparison} from "../knowledge/ContrastFigure";
import {PairView,type Paired} from "../knowledge/CompareEditions";
import { CitedMessage, CitedRows } from "./SourceReadings";
import { record } from "./BasisReading";
import { databaseReading } from "./DatabaseReading";
import { OriginalValue } from "./OriginalValue";
import {
  MaskedPrediction,
  type ValidationSummary,
} from "../samples/MaskedPrediction";
import { createContext, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { components } from "../../shared/api/generated";
import { request } from "../../shared/api/client";
import { codeApi } from "../../shared/api/code";
import { filesApi } from "../../shared/api/files";
import { formatNumber } from "../../shared/formatNumber";
import { Icon } from "../../shared/Icon";
import { CiteSelection, researchReferenceKey } from "../../shared/ResearchElement";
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
  passage: "来源读件",
  message: "研究原话",
  observation: "原始读件",
  task: "助手答复",
  inquiry: "问题、概念或比较",
  record: "研究判断",
  report: "研究报告",
  input: "运行时输入",
  // A link alone cannot distinguish uploaded files from public imports.
  upload: "原文件",
  knowledge: "研究笔记",
};
const roles = {
  bound: "计算依据",
  available: "可供读取",
  declared: "作者注明使用",
  cited: "引用",
  support: "支持判断",
  limit: "限制解释",
  challenge: "质疑判断",
  discusses: "讨论对象",
  unknown: "依据未明",
};
const direct: Partial<Record<Location["kind"], string>> = {
  code: "打开原件",
  upload: "打开上传原件",
  common_sample: "查看样本",
  report: "打开报告",
};

export function describe(item: Location, omitLabel?: string) {
  if (item.kind === "code" && !item.artifact_name && item.pointer === "/stdout") return "脚本输出";
  const part = item.row_indices?.length
    ? (item.kind === "code" && item.row_indices.length === 1 ? codePart(item) : `${item.row_indices.length} 行`) +
      (item.column ? "，" + item.column + " 列" : "")
    : "";
  const sample =
    item.sample_reading?.weighting === "equal_language"
      ? "按语言条目等权"
      : item.sample_reading?.weighting === "members"
        ? "每个成员等权"
        : "";
  if (item.selection_ids?.length) return codePart(item);
  if (item.kind === "common_sample")
    return locatedSampleTitle(item.id, item.sample_reading);
  const label = item.artifact_name || names[item.kind];
  return [label !== omitLabel && label, part, sample]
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

// Keep the exact source and the surrounding selection together when asking.
// A gap has no original row. A computed value can depend on many originals.
export function ObservationActions({
  research, sampleRef, column, record, audit, label,
}: {
  research: string;
  sampleRef: string;
  column: string;
  record: FormationRecord;
  label?: string | null;
  audit?: S["AuditPosition"];
}) {
  const ordinal = record.location?.ordinal ?? record.uploaded_file?.ordinal;
  if (record.kind !== "original" || !record.object_key ||
      (!record.observation_id && ordinal == null)) return null;
  const source_record: S["SourceRecord"] = {
    column_id: column, object_key: record.object_key,
    observation_id: record.observation_id, ordinal,
  };
  return (
    <div className="source-row-actions">
      <TraceButton research={research} label="核对原注与出处"
        target={{ kind: "observation", id: sampleRef, source_record }} />
      <CiteSelection researchId={research} label="就这条提问"
        selectionLabel={[label, record.observation_id || record.object_key].filter(Boolean).join("　")}
        reference={{
          kind: "common_sample", sample_ref: sampleRef, source_record,
          ...(audit && { sample_reading: { weighting: "members", audit } }),
        }} />
    </div>
  );
}

export function OriginalRows({ table, target, research, rowSelector }: {
  table: S["CodeTableSelection"]; target: Location; research: string;
  rowSelector?: (index: number) => ReactNode;
}) {
  const scroll = useRef<HTMLDivElement>(null);
  const uploaded = target.kind === "upload";
  const compare = !rowSelector && table.rows.length > 0 && table.rows.length <= 3 && table.columns.length > 4;
  const rowNumber = (i: number) => table.row_indices[i] + (uploaded ? 2 : 1);
  const label = (i: number) => `${uploaded ? "原表" : "数据"}第 ${rowNumber(i)} 行`;
  const column = (j: number) => table.columns[j] || `第 ${j + 1} 列`;
  // Page the rendered rows only. The saved selection may be sparse or in a
  // deliberate order, and its original coordinates must survive every page.
  const [page, setPage] = useState(0);
  const size = table.columns.length > 16 ? 50 : 100;
  const pages = Math.ceil(table.rows.length / size);
  const start = page * size;
  const visible = table.rows.slice(start, start + size);
  const download = uploaded ? filesApi.download(research, target.id)
    : target.kind === "code" && target.artifact_name
      ? codeApi.fileUrl(research, target.id, target.artifact_name) : undefined;
  const tools = (download || pages > 1 || (compare && table.rows.length === 1)) && (
    <div className="original-table-tools">
      {compare && table.rows.length === 1 && <span>{label(0)}</span>}
      {pages > 1 && <nav aria-label="原表选区分页">
        <span aria-live="polite">选区第 {start + 1}–{start + visible.length} 条，共 {table.rows.length} 条</span>
        <button type="button" className="text-button" disabled={page === 0}
          onClick={() => setPage(page - 1)}>上一页</button>
        <label>第 <input type="number" min={1} max={pages} key={page}
          aria-label="原表选区页码" defaultValue={page + 1}
          onKeyDown={event => {
            if (event.key === "Enter") {
              event.preventDefault();
              event.currentTarget.blur();
            }
          }}
          onBlur={event => {
            const next = event.currentTarget.valueAsNumber;
            if (Number.isInteger(next) && next >= 1 && next <= pages) setPage(next - 1);
            else event.currentTarget.value = String(page + 1);
          }} /> / {pages} 页</label>
        <button type="button" className="text-button" disabled={page + 1 >= pages}
          onClick={() => setPage(page + 1)}>下一页</button>
      </nav>}
      {download && <a href={download} download={target.artifact_name ?? true}
        title="下载保存的完整原表，不受选区和分页影响">下载完整原表</a>}
    </div>
  );
  useLayoutEffect(() => {
    if (scroll.current) scroll.current.scrollTop = 0;
  }, [page]);
  useEffect(() => {
    const viewport = scroll.current;
    const focus = viewport?.querySelector<HTMLElement>("td[data-focus=true]");
    if (!viewport || !focus) return;
    const cell = focus.getBoundingClientRect();
    if (compare) {
      // When two originals are open, each reader owns its scroll position.
      const body = viewport.closest<HTMLElement>(".pinned-content, .paired-originals .paired-current, .modal-body");
      if (!body) return;
      const bounds = body.getBoundingClientRect();
      if (cell.top < bounds.top || cell.bottom > bounds.bottom) {
        body.scrollTop += cell.top - bounds.top - Math.max(0, (bounds.height - cell.height) / 2);
      }
    } else {
      const bounds = viewport.getBoundingClientRect();
      const gutter = viewport.querySelector("tbody th")?.getBoundingClientRect().width ?? 0;
      if (cell.left < bounds.left + gutter || cell.right > bounds.right) {
        viewport.scrollLeft += (cell.left + cell.right - bounds.left - bounds.right - gutter) / 2;
      }
    }
  }, [table, target.column, compare, page]);
  if (compare) {
    const count = Math.max(table.columns.length, ...table.rows.map(row => row.length));
    return (
      <div className="evidence-record">
        {tools}
        <div ref={scroll} className="evidence-table">
          <table>
            {table.rows.length > 1 && (
              <thead>
                <tr>
                  <th scope="col">字段</th>
                  {table.row_indices.map((number, i) => <th scope="col" key={number}>{label(i)}</th>)}
                </tr>
              </thead>
            )}
            <tbody>
              {Array.from({ length: count }, (_, j) => {
                const focus = !!target.column && table.columns[j] === target.column;
                return (
                  <tr key={j}>
                    <th scope="row" data-focus={focus}>{column(j)}</th>
                    {table.rows.map((row, i) => (
                      <td key={table.row_indices[i]} data-focus={focus}>
                        <OriginalValue value={row[j]} column={column(j)} row={label(i)} />
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    );
  }
  return (
    <>
    {tools}
    <div ref={scroll} className="evidence-table">
      <table>
        <thead>
          <tr>
            <th title={uploaded ? "表头为第 1 行" : undefined}>{uploaded ? "原表行号" : "原行"}</th>
            {table.columns.map((col, i) => (
              <th key={i} scope="col" data-focus={col === target.column}>{col}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {visible.map((row, i) => (
            <tr key={table.row_indices[start + i]} data-row-index={table.row_indices[start + i]}>
              <th scope="row">{rowSelector
                ? <label>{rowSelector(table.row_indices[start + i])} {rowNumber(start + i)}</label>
                : rowNumber(start + i)}</th>
              {row.map((cell, j) => (
                <td key={j} data-focus={!!target.column && table.columns[j] === target.column}>
                  <OriginalValue value={cell} column={column(j)} row={label(start + i)} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
    </>
  );
}

type PassagePart = {
  target: Location;
  page: number | null;
  section: string | null;
  start: number;
  end: number;
  text: string;
};

type PassagePosition = { index: number; top: number };

function SelectedPassages({ parts, position, inspect }: {
  parts: PassagePart[];
  position?: PassagePosition;
  inspect: (target: Location, caption: string, position: PassagePosition) => void;
}) {
  const selected = useRef<HTMLButtonElement>(null);
  useLayoutEffect(() => {
    if (!position || !selected.current) return;
    const body = selected.current.closest<HTMLElement>(".modal-body");
    if (body) body.scrollTop = position.top;
    selected.current.focus({preventScroll: true});
  }, [position]);
  return (
    <div className="passage-selection">
      <p className="evidence-note">行号按当时读取的文本计算。点击行号可查看该处原文。</p>
      {parts.map((part, i) => {
        const previous = parts[i - 1];
        const heading = part.page != null ? `第 ${part.page} 页` : part.section;
        const lines = part.start === part.end ? part.start : `${part.start}–${part.end}`;
        return (
          <div key={i}>
            {heading && (part.page !== previous?.page || (part.page == null && part.section !== previous?.section))
              && <strong>{heading}</strong>}
            <div className="passage-part">
              <button type="button" ref={position?.index === i ? selected : undefined}
                onClick={event => inspect(
                  part.target, [heading, `第 ${lines} 行`].filter(Boolean).join("　"),
                  {index: i, top: event.currentTarget.closest(".modal-body")?.scrollTop ?? 0},
                )}
                aria-label={`查看第 ${lines} 行原文`}>{lines}</button>
              <p lang="und">{part.text.trim() ? part.text : "原文此处为空行"}</p>
            </div>
          </div>
        );
      })}
    </div>
  );
}

function AuditSummary({ audit, diagnosis }: {
  audit: S["AuditPosition"]; diagnosis?: S["JsonValue"];
}) {
  const { selected, base, matching } = (diagnosis ?? {}) as {
    selected?: AuditCounts; base?: AuditCounts; matching?: S["SampleMatchingBinding"];
  };
  if (!selected || !base)
    return <p className="evidence-note">缺少选区计数，请打开样本核查。</p>;
  const selectedObjects = auditObjects(selected);
  const baseObjects = auditObjects(base);
  const columnName = (id: string) => sourceNumber(id) ?? id;
  const focus = auditFocus(audit, columnName);
  const conditions = auditBasis(audit, columnName, matching);
  const frame = {
    candidates: "候选记录", corresponding: "已有对应的记录", joint: "共同可用的记录",
  }[audit.base ?? "candidates"];
  return (
    <section aria-label="样本核查范围">
      {focus && <p>{audit.complement ? "排除以下记录后取其余部分" : "选取条件"}　{focus}</p>}
      <p>
        <strong>{audit.complement ? "其余" : "选中"} {selected.units} 条记录</strong>
        {selectedObjects && "，涉及 " + selectedObjects}。
        {selected.units > 0 && audit.base !== "joint" && (selected.joint === 0
          ? "这组记录均未进入共同样本。"
          : <>其中 {selected.joint} 条记录的各项测量共同可用。</>)}
      </p>
      <p className="evidence-weight">
        {conditions}
        本次核查以 {base.units} 条{frame}为分母{baseObjects && "，涉及 " + baseObjects}。
      </p>
    </section>
  );
}

function savedTextReading(target: Location, detail: unknown, research: string) {
  if (target.kind !== "passage" || !record(detail)) return;
  // A citation can address the whole response or just its file content.
  const preview = target.pointer === "/data" ? detail.value : target.pointer === "/data/value" ? detail : null;
  if (!record(preview) || preview.format !== "text" || typeof preview.text !== "string") return;
  const { file, source, text, offset, total_rows: total, next_offset: next } = preview;
  if (!record(file) || !record(source) || typeof file.id !== "string" || !file.id ||
      file.id !== source.upload_id || file.sha256 !== source.sha256) return;
  const known = typeof offset === "number" && typeof total === "number";
  const end = known ? offset + text.split("\n").length : 0;
  const partial = !known || offset > 0 || next != null || end < total;
  return <>
    {partial && <p className="evidence-note">
      {known && offset < total
        ? `仅显示当时读取的第 ${offset + 1}${end > offset + 1 ? "–" + end : ""} 行，共 ${total} 行。`
        : "仅显示当时保存的预览。"}
    </p>}
    {text.trim() ? <p className="evidence-text" lang="und">{text}</p>
      : <p className="evidence-note">这次读取的内容为空白。</p>}
    <a href={filesApi.download(research, file.id)} download>下载完整原件</a>
    <details><summary>原始读件</summary><pre>{JSON.stringify(detail, null, 2)}</pre></details>
  </>;
}

function EvidenceBody({ value, research, inspect, database }: {
  value: Trace; research: string; inspect: (target: Location) => void;
  database?: ReactNode;
}) {
  const original = value.original ?? {};
  const table = original.table as S["CodeTableSelection"] | undefined;
  const text = typeof original.text === "string" ? original.text : undefined;
  const result = original.scientific_result as ScientificReading | undefined;
  const detail = original.observation_detail ?? original.value ?? original.preview ?? original.content;
  if (value.target.kind === "passage" && original.page_image) {
    if (original.web_excerpt)
      return <WebExcerpt key={JSON.stringify(value.target)} research={research} target={value.target} original={original} />;
    const image = original.page_image as {source?: {kind?: string}; page?: number};
    if (image.source?.kind === "upload" && value.excerpt) {
      // The filename is already the heading. Keep the cited text or block as selected.
      return <>
        <p className="evidence-note">
          文件第 {image.page} 页　<ReferencedPage research={research} image={image} inline />
        </p>
        {text != null && (text.trim()
          ? <p className="evidence-text">{text}</p>
          : <p className="evidence-note">原文此处为空行</p>)}
        {detail != null && <Reading value={detail} />}
      </>;
    }
    const excerpt = value.excerpt?.text || text;
    return <>
      <ReferencedPage research={research} image={original.page_image} />
      {excerpt && <p className="evidence-text">{excerpt}</p>}
    </>;
  }
  if (value.target.kind === "passage" && text != null && !text.trim()) {
    return <p className="evidence-note">原文此处为空行</p>;
  }
  if (original.web_excerpt && Array.isArray(detail)) {
    return <WebExcerpt key={JSON.stringify(value.target)} research={research} target={value.target} original={original} />;
  }
  const design = samplingDesignText(value.target.artifact_name, detail);
  const uploadLocation = value.target.kind === "upload"
    ? String(original.path ?? original.filename ?? value.title)
    : undefined;
  const cell = original.selected_cell as S["SelectedCell"] | undefined;
  const labels = original.cell_labels as string[] | undefined;
  const reading = value.target.sample_reading;
  const metric = reading?.metric;
  const estimate = original.estimate as S["SampleEstimate"] | undefined;
  const position = reading?.estimate;
  const ordinal = position?.parent_index ?? reading?.member_index;
  const sources = original.source_records as
    | Record<string, FormationRecord>
    | undefined;
  const columns = original.column_names as Record<string, string> | undefined;
  const member =
    ordinal != null
      ? (original.members as S["CommonSampleView"]["members"])?.[0]
      : undefined;
  const choices = original.choices as
    | { weighting?: string; estimand?: string; rationale?: string }
    | undefined;
  const comparisons = original.comparisons as string[] | undefined;
  const quantities = original.quantities as string[] | undefined;
  if (value.excerpt?.row) return <CitedRows research={research} items={[{row:value.excerpt.row,index:0}]}/>;
  if (value.excerpt?.message_id) return <CitedMessage research={research} excerpt={value.excerpt} index={0}/>;
  const span = original.source_span as {
    field: "section" | "document"; start: number; end: number;
    variable?: string; version?: string; citation?: string;
  } | undefined;
  if (span && text != null && value.target.kind === "measurement") {
    const unit = span.field === "section" ? "节" : "文档";
    return <>
      <p className="evidence-note">
        {span.variable && span.variable + "　"}本{unit}第 {span.start + 1}–{span.end} 个字符
      </p>
      <div className="source-chapter" lang="und"><MarkdownReading text={text} /></div>
      {span.citation && <p className="evidence-note" lang="und">{span.citation}</p>}
      <details>
        <summary>原始文本与定位</summary>
        {span.version && <p>来源版本　{span.version}</p>}
        <code>{value.target.pointer}</code>
        <pre>{text}</pre>
      </details>
    </>;
  }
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
  const savedText = savedTextReading(value.target, detail, research);
  if (savedText) return savedText;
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
      ) : text && (original.text_field || (value.target.kind === "code" && value.target.pointer === "/stdout")) ? (
        <pre>{text}</pre>
      ) : (
        text &&
        value.target.kind !== "task" && <p className="evidence-text">{text}</p>
      )}
      {value.target.kind === "code" && original.has_stdout === true &&
        !value.target.artifact_name && !value.target.pointer && (
        <button type="button" className="text-button"
          onClick={() => inspect({ kind: "code", id: value.target.id, pointer: "/stdout" })}>
          查看脚本输出
        </button>
      )}
      {design && <p className="evidence-text">{design}</p>}
      {value.target.kind === "inquiry" && Array.isArray(original.material_uses) &&
        <QuestionAdoptions research={research} uses={original.material_uses as S["QuestionMaterial"][]} />}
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
      {estimate && position && reading && (
        <section className="sample-estimate">
          <p>
            {columns?.[position.outcome_id] ?? position.outcome_id}
            {estimate.statistic === "proportion" && <>　{estimate.event_label ?? position.category}</>}
          </p>
          <p>
            {value.target.id.endsWith("/exact_glottocode") ? "仅精确匹配" : "全表"}共 {String(original.count)} 条记录，
            两组实际比较 {estimate.compared_rows} 条
            {original.unit === "language_society_pair" && <>，涉及 {languageEntries(estimate.language_count)}
              {!!estimate.shared_languages && <>，其中 {estimate.shared_languages} 个跨组</>}</>}。
            {allocationExplanation(reading)}
            {(estimate.shared_languages > 0 || estimate.shared_observations > 0) && (
              <>两组共用 {estimate.shared_observations} 条结果观察。</>
            )}
          </p>
          <EstimateFigure result={estimate} noun={original.unit === "language_society_pair" ? "对" : "条"}
            part={position.part} weights={reading.weighting !== "members"}
            inspect={part => inspect({
              ...value.target, sample_reading: { ...reading, estimate: {
                ...position, part, parent_index: undefined, search: undefined,
              } },
            })}/>
          {estimate.selected_language && (
            <p>{estimate.selected_language.name} 在比较组占 {estimate.selected_language.comparison} 份，
              在参照组占 {estimate.selected_language.reference} 份。</p>
          )}
        </section>
      )}
      {reading?.audit ? (
        <AuditSummary audit={reading.audit} diagnosis={original.diagnosis} />
      ) : !estimate && original.count != null && (
        <p>
          共 {String(original.count)} 条记录
          {typeof original.language_count === "number" && original.language_count > 0 && (
            <>，覆盖 {languageEntries(original.language_count, original.language_object_levels as AuditCounts["language_object_levels"])}</>
          )}
          {typeof original.society_count === "number" && original.society_count > 0 && (
            <>{original.language_count ? "、" : "，覆盖 "}{original.society_count} 个社会</>
          )}
          ，总权重为 {formatNumber(Number(original.total_weight))}。
          {original.weighting === "equal_language"
            ? "同一语言侧对象对应的多条记录合计占一份。"
            : "每条记录各占一份。"}
        </p>
      )}
      {member && ordinal != null && (
        <section className="evidence-note" aria-label="所选成员">
          <strong>
            {position ? "原表" : "样本"}第 {ordinal + 1} 条{"　"}
            {[
              member.language_name || member.language_key,
              member.society_name || member.society_key,
            ]
              .filter(Boolean)
              .join(" × ")}
          </strong>
          {typeof member.weight === "number" && (
            <p>
              {position?.part === "removed" ? "已退出当前样本，原权重" : "权重"}{"　"}
              {contributionWeight(member.weight, member.share_denominator)}
              {typeof member.original_weight === "number" && typeof member.selected_weight === "number" &&
                member.original_weight !== member.selected_weight && (
                  <>（原 {contributionWeight(member.original_weight)}
                    {" → 重分 "}{contributionWeight(member.selected_weight)}）</>
                )}
              {member.side === "reference" ? "　参照组" : member.side === "comparison" ? "　比较组"
                : position && position.part !== "removed" ? "　其他组，不进入两组的分母" : ""}
              {member.event === true ? "，计入分子" : member.event === false ? "，未计入分子" : ""}
            </p>
          )}
          {sources &&
            Object.entries(sources).map(([key, record]) => (
              <div
                key={key}
                className="evidence-source-record formation-record"
              >
                <strong>{columns?.[key] ?? key}</strong>
                <RecordIdentity record={record} />
                <ObservationActions research={research} sampleRef={value.target.id} column={key} record={record} />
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
      {uploadLocation && uploadLocation !== value.title && (
        <p className="evidence-note">
          {uploadLocation}
        </p>
      )}
      {choices?.rationale && <p className="evidence-text">{choices.rationale}</p>}
      {table && <OriginalRows table={table} target={value.target} research={research} />}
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
        ) : value.target.kind === "observation" &&
          (value.target.source_record || /^\/data\/value\/observation_evidence(?:\/(?:observations|matches)\/\d+)?$/.test(value.target.pointer ?? "")) ? (
          <ObservationReading value={detail} research={research} />
        ) : database ? (
          <>
            {database}
            <details><summary>完整原件</summary><pre>{JSON.stringify(detail, null, 2)}</pre></details>
          </>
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

type Observation = {
  provenance_read?: unknown;
  object_key: string; column_id: string; measurement_id?: string;
  raw_code?: unknown; observation_id?: string; category_label?: string;
  value?: unknown; kind?: string; status?: string;
  observation_time?: {raw?: string}; source_citations?: string[];
  source_notes?: Record<string, string>; notes?: Record<string, string>;
};

function readableObservation(row: Observation) {
  const notes = row?.source_notes ?? row?.notes;
  return typeof row?.object_key === "string" && typeof row.column_id === "string" &&
    (row.measurement_id == null || typeof row.measurement_id === "string") &&
    (row.status == null || typeof row.status === "string") &&
    (row.source_citations == null || (Array.isArray(row.source_citations) &&
      row.source_citations.every(citation => typeof citation === "string"))) &&
    (notes == null || (typeof notes === "object" && !Array.isArray(notes) &&
      Object.values(notes).every(note => typeof note === "string")));
}

function ObservationReading({ value, research }: { value: unknown; research: string }) {
  const page = value as {
    label?: string;
    object_key?: string; observations?: Observation[]; matches?: Observation[];
    note_terms?: string[]; total?: number; offset?: number;
  };
  const terms = Array.isArray(page.note_terms) && Array.isArray(page.matches) ? page.note_terms : undefined;
  const rows = (terms ? page.matches : page.observations) ?? [value as Observation];
  if ((!terms && typeof page.object_key !== "string") ||
    (page.total != null && typeof page.total !== "number") ||
    (page.offset != null && typeof page.offset !== "number") ||
    !Array.isArray(rows) || !rows.every(readableObservation)) return <Reading value={value} />;
  const offset = page.offset ?? 0;
  const labels: Record<string, string> = {
    sub_case: "涉及对象", comment: "注释", source_comment: "来源注释",
    admin_comment: "编目注释", source_coded_data: "编码出处",
  };
  return <>
    <section className="evidence-record">
      <p>
        {terms ? (terms.length ? `注释检索　${terms.join("、")}` : "全部注释")
          : [page.label, page.object_key].filter(Boolean).join("　")}
        {page.total != null && <>　{rows.length > 0 && rows.length < page.total &&
          <>第 {offset + 1}{rows.length > 1 && `–${offset + rows.length}`} 条，</>}共 {page.total} 条</>}
      </p>
      {!rows.length ? <p>{terms && page.total === 0 ? "未找到匹配的注释" : "此页没有记录"}</p> : (
        <div className="evidence-table">
          <table>
            <thead><tr><th scope="col">变量{terms ? "与对象" : "与取值"}</th><th scope="col">原始注释与出处</th></tr></thead>
            <tbody>{rows.map((row, i) => {
              const column = row.measurement_id || row.column_id;
              const context = [row.observation_time?.raw, ...(row.source_citations ?? [])].filter(Boolean);
              return <tr key={i}>
                <th scope="row">
                  {sourceNumber(column) ?? column}
                  {row.column_id !== column && !row.column_id.startsWith("material:") && <small>{row.column_id}</small>}
                  {typeof row.category_label === "string" && <div>{row.category_label}</div>}
                  {row.raw_code != null && row.raw_code !== row.value && <small>原码　{typeof row.raw_code === "object"
                    ? JSON.stringify(row.raw_code) : String(row.raw_code)}</small>}
                  {row.object_key !== page.object_key && <small>{row.object_key}</small>}
                  {row.value != null && <div>{typeof row.value === "object" ? JSON.stringify(row.value) : String(row.value)}</div>}
                  {row.kind === "derived" && <small>加工记录</small>}
                  {row.status && row.status !== "usable" && <small>{sampleReason(row.status)}</small>}
                </th>
                <td>
                  {row.observation_id && <small>原观察　{row.observation_id}</small>}
                  {Object.entries(row.source_notes ?? row.notes ?? {}).map(([key, note]) =>
                    <div key={key}><span className="evidence-role">{labels[key] ?? key}　</span>{note}</div>)}
                  {context.length > 0 && <small>{context.join("　")}</small>}
                  <ObservationLookup research={research} read={row.provenance_read} />
                </td>
              </tr>;
            })}</tbody>
          </table>
        </div>
      )}
    </section>
    <details><summary>完整原件</summary><pre>{JSON.stringify(value, null, 2)}</pre></details>
  </>;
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

function sourceLabel(source: Location) {
  const rows = source.row_indices;
  if (!rows?.length || (source.kind === "code" && rows.length === 1))
    return [describe(source), source.pointer].filter(Boolean).join("　");
  const numbers = rows.slice(0, 5).map(i => i + (source.kind === "upload" ? 2 : 1));
  return describe(source) + "（第 " + numbers.join("、") + (rows.length > 5 ? " 等行）" : " 行）");
}

export function Relations({
  links,
  heading,
  select,
  reverse,
  current,
}: {
  links: Link[];
  heading: string;
  select: (t: Location) => void;
  reverse?: boolean;
  current?: Location;
}) {
  if (!links.length) return null;
  const currentKey = current && researchReferenceKey(current);
  return (
    <section className="evidence-relations">
      <h3>{heading}</h3>
      {links.map(({ label, role, detail, target, source }, index) => {
        const name = target && describe(target);
        const caption = !reverse && role === "cited" && detail;
        const labelText =
          caption || (reverse || role !== "cited" ? label : name || label);
        const supporting = [
          !caption && detail && detail !== target?.artifact_name && detail,
          !caption && target && describe(target, labelText),
          target?.selection_ids?.length && (!reverse || detail === target.artifact_name) && target.artifact_name,
        ].filter((text) => text && text !== labelText).join("　");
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
        if (!target) return <p key={index}>{body}</p>;
        const destination = (
          <button type="button" key={index} onClick={() => select(target)}>
            {body}
            <Icon name="arrow-right" size={15} />
          </button>
        );
        if (!reverse || !source || researchReferenceKey(source) === currentKey) return destination;
        return (
          <div key={index} role="group" aria-label={labelText}>
            {destination}
            <button type="button" onClick={() => select(source)}>
              <span className="evidence-role">查看所引原件</span>
              <span>{sourceLabel(source)}</span>
              <Icon name="arrow-right" size={15} />
            </button>
          </div>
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

export function useTrace(research: string, target: Location | null,refreshKey?:string,memberOffset = 0) {
  const body = JSON.stringify(target);
  const page = memberOffset ? "?member_offset=" + memberOffset : "";
  return useObjectRead(target && research + body + page, (signal) =>
    request<Trace>(`/researches/${research}/evidence/trace` + page, {
      method: "POST", body, signal, readOnly:true,
    }),refreshKey,
  );
}

export function OriginalSelection({ research, target }: { research: string; target: Location }) {
  const read = useTrace(research, target);
  const table = read.value?.original?.table as S["CodeTableSelection"] | undefined;
  return (
    <section className="reference-reading">
      <ReadFeedback label="原始记录" {...read} />
      {table && <OriginalRows table={table} target={target} research={research} />}
      {read.value && !table && <p>这份原件没有可显示的选区。</p>}
    </section>
  );
}

function ScriptChanges({ diff }: { diff: string }) {
  if (!diff) return <p>两个版本的脚本内容相同。</p>;
  return (
    <pre className="script-revision"><code>{diff.split(/(?<=\n)/).map((line, index) => {
      const style = index < 2 || line.startsWith("@@") ? "context"
        : line.startsWith("+") ? "added" : line.startsWith("-") ? "removed" : undefined;
      return <span key={index} data-change={style}>{line}</span>;
    })}</code></pre>
  );
}

export function ScriptRevisionReader({ research, id, fromRevision, close }: {
  research: string; id: string; fromRevision?: string; close: () => void;
}) {
  const read = useObjectRead(`script:${research}:${id}:${fromRevision ?? ""}`,
    (signal) => codeApi.revision(research, id, fromRevision, signal));
  const script = read.value;
  function download() {
    if (!script) return;
    const contents = "diff" in script ? script.diff : script.text;
    const url = URL.createObjectURL(new Blob([contents], { type: "text/plain;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = script.name.split("/").pop()! + ("diff" in script ? ".patch" : "");
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return (
    <ModalAssistantContext.Provider value={null}>
      <Modal title={fromRevision ? "脚本修改对照" : "答复引用的脚本"} close={close}
        className="evidence-reader" layout="reading">
        <article className="evidence-sheet">
          <ReadFeedback label="脚本" {...read} />
          {script && <>
            <header>
              <div>
                <strong>{script.name}</strong>　<small>
                  {"diff" in script && <>
                    {script.from_name !== script.name && script.from_name + " "}
                    第 {script.from_generation} 版 → {script.from_name !== script.name && script.name + " "}
                  </>}
                  第 {script.generation} 版
                </small>
              </div>
              {("text" in script || script.diff) && <button type="button" onClick={download}>
                {"diff" in script ? "下载差异文件" : "下载这版脚本"}
              </button>}
            </header>
            {"diff" in script ? <ScriptChanges diff={script.diff} /> :
              <pre className="script-revision"><code>{script.text}</code></pre>}
          </>}
        </article>
      </Modal>
    </ModalAssistantContext.Provider>
  );
}

export function PersonalNoteReader({research,id,close,select}:{
  research:string;id:string;close:()=>void;select:(target:Location)=>void
}) {
  const [version, setVersion] = useState(id);
  return <ModalAssistantContext.Provider value={null}>
    <Modal title="个人笔记" close={close} className="evidence-reader" layout="reading">
      <article className="evidence-sheet">
        <PersonalDetail key={version} research={research} summary={{id:version}}
          select={select} backLabel={version === id ? "返回答复" : "返回引用的版本"}
          viewPersonal={item => item ? setVersion(item.id) : version === id ? close() : setVersion(id)}
        />
      </article>
    </Modal>
  </ModalAssistantContext.Provider>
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
  const [trail, setTrail] = useState<{
    item: Location; offsets: number[]; position?: PassagePosition; caption?: string;
  }[]>([{item:target,offsets:[0]}]);
  const current = trail[trail.length - 1];
  const {item,offsets} = current;
  const memberOffset = offsets[offsets.length-1];
  const turnPage = (next:number[]) => setTrail(old=>[...old.slice(0,-1),{...current,offsets:next}]);
  const revision=useEditionChanges();
  const read = useTrace(research, item, item.kind==="knowledge"?String(revision):undefined,memberOffset);
  const visit = useContext(VisitOriginal);
  const select = (next: Location) => setTrail((old) => [...old,{item:next,offsets:[0]}]);
  const trace = read.value;
  const excerpts = item.kind === "passage" ? trace?.original?.passage_selection : undefined;
  const page = trace?.member_page;
  const inputs = trace?.inputs ?? [];
  const sources = inputs.filter(
    (link) => link.role !== "available" && link.role !== "unknown",
  );
  const uncertain = inputs.filter((link) => link.role === "unknown");
  const marks = trace?.original?.marks as string[] | undefined;
  const passage = passageHeading(trace);
  const database = trace && !passage && !trace.excerpt ? databaseReading(trace, research) : undefined;
  const publicFile = item.kind === "upload" && !!trace?.original?.public_source;
  const title =
    passage?.title ?? database?.title ?? (marks?.length === 1 ? marks[0] : trace?.title);
  const subtitle = database?.subtitle ?? (trace?.original?.source_span && passage?.subtitle
    ? passage.subtitle
    : item.kind === "common_sample" && item.sample_reading?.estimate
    ? "共同样本"
    : item.row_indices?.length
    ? (publicFile ? "从公开网站导入的文件　" : "") + "原表选区　" + item.row_indices.length + " 行"
    : marks?.length === 1
      ? trace?.title
      : item.artifact_name === title
        ? "运行产物"
        : publicFile ? "从公开网站导入的文件"
        : item.kind === "upload" ? "上传原件"
        : current.caption || passage?.subtitle || (trace?.excerpt && item.kind==="measurement" ? "来源原文" : describe(item)));
  const available = inputs.filter((link) => link.role === "available");
  const uses = (trace?.uses ?? []).filter((link) => link.role !== "available");
  const possible = (trace?.uses ?? []).filter((link) => link.role === "available");
  return (
    <ModalAssistantContext.Provider value={null}>
      <ParallelWindow
        title="依据与引用"
        research={research}
        table={{
          target: trace?.original?.table ? trace.target : undefined,
          title: trace?.title,
          pending: !!item.row_indices?.length && read.pending,
        }}
        closeLabel={returnToReport && "返回报告"}
        close={returnToReport ?? close}
      >
        <article key={JSON.stringify(item)} className="evidence-sheet">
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
                <QuestionLink target={trace.target} title={title} onVisit={close} />
                {item.kind === "inquiry" && <CurrentQuestion id={item.id} close={close} />}
                {visit && trace.publication && (
                  <button type="button" className="text-button" onClick={() => {
                    close();
                    visit(item, trace.publication!);
                  }}>{trace.original?.publication_location === "section" ? "查看原小节 →" : "查看原文 →"}</button>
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
                    {publicFile ? "打开原文件" : direct[item.kind]} →
                  </button>
                )}
              </header>
              {trace.corrections?.map((cause) => (
                <p className="evidence-note" key={cause.id}>
                  <strong>{cause.kind === "fact" ? "依据有更正" : "关联待查"}</strong>{" "}
                  {cause.reason}
                  {cause.source && JSON.stringify(cause.source) !== JSON.stringify(trace.target) && (
                    <button type="button" className="text-button" onClick={() => select(cause.source!)}>
                      查看更正位置
                    </button>
                  )}
                </p>
              ))}
              {trace.original?.coding_contrast
                ? <ContrastFigure key={JSON.stringify(item)} data={trace.original.coding_contrast as Comparison} pointer={item.pointer} research={research} select={select}/>
                : trace.original?.edition_comparison
                ? <PairView data={trace.original.edition_comparison as Paired} select={select}/>
                : item.kind === "knowledge" && trace.original?.reading
                ? <EditionText key={JSON.stringify(item)} research={research} select={select} selection={item} entry={trace.original.reading as Edition} />
                : <>
                  <LocateReadings key={JSON.stringify(trace.target)} research={research} source={trace.target} select={select}/>
                  {Array.isArray(excerpts) ? (
                    <SelectedPassages parts={excerpts} position={current.position}
                      inspect={(item, caption, position) => setTrail(old => [
                        ...old.slice(0, -1), {...current, position}, {item, offsets: [0], caption},
                      ])}
                    />
                  ) : <EvidenceBody value={trace} research={research} database={database?.body} inspect={target => {
                    if (!visit || target.kind !== "common_sample") return select(target);
                    close();
                    visit(target);
                  }} />}
                </>}
              <Relations
                heading={
                  item.kind === "inquiry" ? "关联的原件" : "这项内容依据什么"
                }
                links={sources}
                select={select}
              />
              {page && page.total > 0 && <nav aria-label="来源成员分页" className="evidence-pages">
                {offsets.length>1 && <button onClick={()=>turnPage(offsets.slice(0,-1))}>上一页成员</button>}
                <span>来源成员 {page.offset+1}–{page.next_offset ?? page.total}，共 {page.total} 条</span>
                {page.next_offset!=null && <button onClick={()=>turnPage([...offsets,page.next_offset!])}>下一页成员</button>}
              </nav>}
              {uncertain.map((link, i) => (
                <p className="evidence-note" key={i}>
                  {link.label}
                </p>
              ))}
              <Relations
                heading="在哪里用到"
                links={uses}
                select={select}
                reverse
                current={trace.target}
              />
              {possible.length > 0 && (
                <details>
                  <summary>可以读取这份资料的运行（{possible.length}）</summary>
                  <Relations
                    heading="尚未确认这些运行用过所选内容"
                    links={possible}
                    select={select}
                    reverse
                  />
                </details>
              )}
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
      </ParallelWindow>
    </ModalAssistantContext.Provider>
  );
}
