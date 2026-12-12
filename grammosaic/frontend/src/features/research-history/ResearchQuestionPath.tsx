import { Icon } from "../../shared/Icon";
import { workspaceApi, type PathNode } from "../../shared/api/workspace";

type Catalog = Awaited<ReturnType<typeof workspaceApi.activityWork>>;
type ResearchQuestion = NonNullable<Catalog["research_path"]>;
type Evidence = ResearchQuestion["findings"][number]["evidence"][number];

export function EvidenceLinks({ evidence, onOpen }: { evidence: Evidence[]; onOpen: (node: PathNode) => void }) {
  if (!evidence.length) return null;
  const figures = evidence.filter(item => item.kind === "figure");
  const originals = figures.filter(({ target }) => !target.selection_ids?.length && !target.row_indices?.length);
  const primary = originals.length ? originals : figures.length ? figures : evidence;
  const others = evidence.filter(item => !primary.includes(item));
  function link({ target, kind, title }: Evidence) {
    const id = JSON.stringify(target);
    const marks = target.selection_ids;
    const rows = target.row_indices;
    const part = marks?.length === 1 ? "选区 " + marks[0] : marks?.length ? "选区 " + marks.length + " 项"
      : rows?.length === 1 ? "第 " + (rows[0] + 1) + " 行" : rows?.length ? "选中 " + rows.length + " 行" : "";
    return <button type="button" key={id} className="history-evidence-link" data-evidence={id}
      onClick={() => onOpen({ id, title, summary: "", kind: "work", role: "analysis", status: "saved", target })}>
      <Icon name={kind === "figure" ? "chart" : kind === "table" ? "table" : "link"} size={16} />
      <span>{title}{part && <small>　{part}</small>}</span>
      <Icon name="arrow-right" size={14} />
    </button>;
  }
  return <div className="history-finding-evidence" aria-label="判断依据">
    {primary.map(link)}
    {others.length > 0 && <details><summary>其他引用（{others.length}）</summary>
      <div>{others.map(link)}</div>
    </details>}
  </div>;
}

export function ResearchQuestionPath({ path, onOpen, onRead, additional, selected }: {
  path: ResearchQuestion;
  onOpen: (node: PathNode) => void;
  onRead: (id: string) => void;
  additional: PathNode[];
  selected?: string;
}) {
  return <section className="history-question-path" aria-label="研究问题与判断">
    {path.question && <header><div className="history-path-label">研究问题</div><h3>{path.question}</h3></header>}
    {path.findings.length > 0 && <section className="history-finding-path" aria-label="当前研究判断">
      <div className="history-path-label">当前判断</div>
      {path.findings.map((finding, index) => <article key={finding.id} data-finding={finding.id}>
        <span className="history-finding-index" aria-hidden="true">{index + 1}</span>
        {finding.judgment_kind === "hypothesis" && <small>待检验的假设</small>}
        <h4><button type="button" aria-pressed={selected === finding.id} onClick={() => onRead(finding.id)}>{finding.title}</button></h4>
        {finding.summary && finding.summary !== finding.title && <p>{finding.summary}</p>}
        <EvidenceLinks evidence={finding.evidence} onOpen={onOpen} />
      </article>)}
    </section>}
    {path.pending_judgments && <section className="history-finding-path" aria-label="待复核判断">
      <div className="history-path-label">待复核判断</div>
      {Object.entries(path.pending_judgments).map(([id, title]) =>
        <article key={id} data-finding={id}><h4><button type="button" aria-pressed={selected === id} onClick={() => onRead(id)}>{title}</button></h4></article>)}
    </section>}
    {additional.length > 0 && <details className="history-other-work" open={path.findings.length ? undefined : true}>
      <summary>{path.findings.length ? "其他分析与成果" : "已有分析与成果"}（{additional.length}）</summary>
      {additional.map(item => item.target
        ? <button type="button" key={item.id} data-evidence={item.id} onClick={() => onOpen(item)}>
            {item.title}{item.id.startsWith("history:method:") && <small>{item.status}</small>}<Icon name="arrow-right" size={14} />
          </button>
        : <p key={item.id}>{item.title}　{item.status}</p>)}
    </details>}
  </section>;
}
