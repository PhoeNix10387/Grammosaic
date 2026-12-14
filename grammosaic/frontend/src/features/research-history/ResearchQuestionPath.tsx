import { Icon } from "../../shared/Icon";
import { workspaceApi, type PathNode } from "../../shared/api/workspace";

type Catalog = Awaited<ReturnType<typeof workspaceApi.activityWork>>;
type ResearchQuestion = NonNullable<Catalog["research_path"]>;
type Evidence = ResearchQuestion["findings"][number]["evidence"][number];

export function EvidenceLinks({
  evidence,
  onOpen,
}: {
  evidence: Evidence[];
  onOpen: (node: PathNode) => void;
}) {
  if (!evidence.length) return null;
  const figures = evidence.filter((item) => item.kind === "figure");
  const originals = figures.filter(
    ({ target }) => !target.selection_ids?.length && !target.row_indices?.length,
  );
  const primary = originals.length ? originals : figures.length ? figures : evidence;
  const others = evidence.filter((item) => !primary.includes(item));
  function link({ target, kind, title }: Evidence) {
    const id = JSON.stringify(target);
    const marks = target.selection_ids;
    const rows = target.row_indices;
    const peers = evidence.filter((item) => item.title === title);
    const number = peers.length > 1 ? " " + (peers.findIndex((item) => item.target === target) + 1) : "";
    const part = marks?.length
      ? "图中选区（" + marks.length + " 项）"
      : rows?.length === 1
        ? "第 " + (rows[0] + 1) + " 行"
        : rows?.length
          ? "选中 " + rows.length + " 行"
          : target.sample_reading?.weighting === "equal_language"
            ? "每种语言等权"
            : "";
    return (
      <button
        type="button"
        key={id}
        className="history-evidence-link"
        data-evidence={id}
        onClick={() =>
          onOpen({ id, title, summary: "", kind: "work", role: "analysis", status: "saved", target })
        }
      >
        <Icon name={kind === "figure" ? "chart" : kind === "table" ? "table" : "link"} size={16} />
        <span>
          {title}
          {!part && number}
          {part && <small>　{part}</small>}
        </span>
        <Icon name="arrow-right" size={14} />
      </button>
    );
  }
  return (
    <div className="history-finding-evidence" aria-label="判断依据">
      {primary.map(link)}
      {others.length > 0 && (
        <details>
          <summary>其他引用（{others.length}）</summary>
          <div>{others.map(link)}</div>
        </details>
      )}
    </div>
  );
}

export function ResearchQuestionPath({
  path,
  onOpen,
  onRead,
  activities,
  onActivity,
}: {
  path: ResearchQuestion;
  onOpen: (node: PathNode) => void;
  onRead: (id: string) => void;
  activities?: Catalog["activities"];
  onActivity?: (id: string) => void;
}) {
  return (
    <section className="history-question-path" aria-label="研究问题与判断">
      {path.findings.length > 0 && (
        <section className="history-finding-path" aria-label="当前研究判断">
          <div className="history-path-label">当前判断</div>
          {path.findings.map((finding, index) => (
            <article key={finding.id} data-finding={finding.id}>
              <span className="history-finding-index" aria-hidden="true">
                {index + 1}
              </span>
              {finding.judgment_kind === "hypothesis" && <small>待检验的假设</small>}
              <h4>
                <button type="button" onClick={() => onRead(finding.id)}>
                  {finding.title}
                  <Icon name="arrow-right" size={15} />
                </button>
              </h4>
              {finding.summary && finding.summary !== finding.title && <p>{finding.summary}</p>}
              {finding.qualification && finding.qualification !== finding.summary && (
                <p className="finding-scope">{finding.qualification}</p>
              )}
              <EvidenceLinks evidence={finding.evidence} onOpen={onOpen} />
              {onActivity &&
                activities
                  ?.filter((activity) => finding.activity_ids.includes(activity.id))
                  .map((activity) => (
                    <button
                      className="text-button"
                      type="button"
                      key={activity.id}
                      onClick={() => onActivity(activity.id)}
                    >
                      <Icon name="history" size={14} />
                      {activity.title}
                    </button>
                  ))}
            </article>
          ))}
        </section>
      )}
      {path.pending_judgments && Object.keys(path.pending_judgments).length > 0 && (
        <section className="history-finding-path" aria-label="待复核判断">
          <div className="history-path-label">待复核判断</div>
          {Object.entries(path.pending_judgments).map(([id, title]) => (
            <article key={id} data-finding={id}>
              <h4>
                <button type="button" onClick={() => onRead(id)}>
                  {title}
                </button>
              </h4>
            </article>
          ))}
        </section>
      )}
    </section>
  );
}
