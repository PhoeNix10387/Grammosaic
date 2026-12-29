import { languageEntries } from "../samples/sampleReasons";
import { Icon } from "../../shared/Icon";
import type { components } from "../../shared/api/generated";
import { request } from "../../shared/api/client";
import { useObjectRead } from "../../shared/useObjectRead";
import { formatPoints } from "../../shared/formatNumber";
import { roles, type Branch, type Visit } from "./inquiryLayout";
import type { Reading, Source, BasisCard } from "./inquiryReadings";

type Schema = components["schemas"];
function SampleBars({ target, research, open }: { target: Reading; research?: string; open: () => void }) {
  const { axes, weighting } = target.sample_reading ?? {};
  const body = JSON.stringify({ sample_ref: target.id, view: "table", weighting, column_ids: axes });
  const read = useObjectRead(research && axes ? research + body : null, (signal) =>
    request<Schema["CommonSampleView"]>("/researches/" + research + "/samples/read", {
      method: "POST",
      body,
      signal,
      readOnly: true,
    }),
  );
  const data = read.value;
  const table = data?.table;
  if (
    !data ||
    !table ||
    !axes ||
    data.sample_ref !== target.id ||
    data.weighting !== weighting ||
    table.axes[0] !== axes[0] ||
    table.axes[1] !== axes[1]
  ) {
    return <small>{read.pending ? "正在读取共同样本…" : "查看记录中的样本依据"}</small>;
  }
  const columns = Object.keys(table.column_labels);
  const rows = Object.keys(table.row_labels).map((row) => ({
    row,
    cells: columns.map((key) => table.cells.find((c) => c.row === row && c.column === key)),
  }));
  const binary =
    columns.length === 2 &&
    rows.length <= 8 &&
    rows.length > 0 &&
    rows.every((r) => r.cells.every((c) => c?.row_proportion != null));
  return (
    <>
      <button type="button" className="graph-sample-preview" onClick={open}>
        <strong>{axes.map((key) => key.split(":").pop()).join(" × ")}</strong>
        {binary && (
          <>
            <span className="graph-sample-key">
              {columns.map((key) => (
                <span key={key} title={key}>
                  {table.column_labels[key]}
                </span>
              ))}
            </span>
            {rows.map(({ row, cells }) => (
              <span key={row} className="graph-sample-line" title={table.row_labels[row]}>
                <span>{row}</span>
                <span>{formatPoints(100 * cells[0]!.row_proportion!)}%</span>
                <i aria-hidden="true">
                  <i style={{ width: 100 * cells[0]!.row_proportion! + "%" }} />
                </i>
                <span>{formatPoints(100 * cells[1]!.row_proportion!)}%</span>
              </span>
            ))}
          </>
        )}
      </button>
      <small>
        {[
          data.society_count && data.society_count + " 个社会",
          data.language_count && languageEntries(data.language_count),
          weighting === "equal_language" ? "按语言条目等权" : "每条记录等权",
        ]
          .filter(Boolean)
          .join("，")}
      </small>
    </>
  );
}

function Passages({ entries, research, visit }: { entries: Source[]; research?: string; visit: Visit }) {
  const path = research && "/researches/" + research + "/evidence/web-readings";
  const documents = useObjectRead(path || null, (signal) =>
    request<Schema["WebDocument"][]>(path!, { signal }),
  );
  const titles = new Map(
    documents.value?.flatMap((doc) => doc.positions.map((p) => [p.reference, doc.title] as const)),
  );
  return (
    <div className="graph-passages">
      {entries.slice(0, 3).map(({ target, fact }, i) => {
        const title = titles.get(target.id + "#" + target.pointer) || fact.title || fact.statement;
        const label = entries.some((entry, j) => j !== i && entry.target.id === target.id)
          ? "引文 " + (i + 1) + "　" + title : title;
        return (
          <button
            type="button"
            key={JSON.stringify([fact.id, target.id, target.version, target.pointer])}
            title={label}
            onClick={() => visit({ kind: "evidence", id: target.id, location: target }, label)}
          >
            <span>{label}</span>
            <Icon name="chevron-right" size={14} />
          </button>
        );
      })}
    </div>
  );
}

export function OriginalLinks({ branch, visit, compact, more, sources }: {
  sources?: NonNullable<Branch["content"]["evidence_uses"]>;
  branch: Branch; visit: Visit; compact?: boolean; more?: () => void;
}) {
  const entries = sources ?? branch.content.evidence_uses ?? [];
  if (!entries.length) return null;
  return <div className={compact ? "graph-passages" : "graph-evidence-uses"}>
    {entries.slice(0, compact ? 2 : undefined).map((entry, i) => {
      const { target, title, purpose, role } = entry;
      const action = role ? roles[role] : "";
      const name = title || target.artifact_name || "原始资料";
      const line = [...new Set([action, name, purpose].filter(Boolean))].join("　");
      return <button key={i} type="button" title={line}
        data-evidence={JSON.stringify(target)}
        onClick={() => visit({kind:"evidence", id: target.id, location:target}, name, branch.id)}>
        <span>
          {action && <small>{action}　</small>}{name}
          {!compact && purpose !== action && purpose !== name && <span className="graph-original-use">{purpose}</span>}
        </span>
        <Icon name="chevron-right" size={14} />
      </button>;
    })}
    {compact && entries.length > 2 && <button type="button" onClick={more}>
      查看全部 {entries.length} 处原件
    </button>}
  </div>;
}

export function InquirySource({
  card,
  research,
  visit,
  compact,
  detail,
  outside,
  follow,
}: {
  follow?: React.HTMLAttributes<HTMLElement>;
  card: BasisCard;
  research?: string;
  visit: Visit;
  compact?: boolean;
  detail: () => void;
  outside: boolean;
}) {
  const sample = card.kind === "sample";
  const target = card.entries[0].target;
  const open = sample
    ? () => visit({ kind: "common_sample", id: target.id, sample_reading: target.sample_reading }, "共同样本")
    : detail;
  return (
    <article
      data-port={card.id}
      {...follow}
      className={"graph-card graph-source" + (outside ? " outside" : "")}
    >
      <button type="button" className="graph-card-head" onClick={open}>
        <Icon name={sample ? "table" : card.kind === "originals" ? "link" : "book"} size={16} />
        <h4>{sample ? "共同样本" : card.kind === "originals" ? (card.cited ? "判断引用的资料" : "直接引用的资料") : "文献依据"}</h4>
        <Icon name="undock" size={14} />
      </button>
      {!compact &&
        (card.kind === "originals" ? (
          <OriginalLinks branch={card.branch} compact more={detail} visit={visit} sources={card.entries} />
        ) : sample ? (
          <SampleBars target={target} research={research} open={open} />
        ) : (
          <Passages entries={card.entries} research={research} visit={visit} />
        ))}
    </article>
  );
}
