import { useState } from "react";
import type { PathNode, PathTarget, ReportDelivery, workspaceApi } from "../shared/api/workspace";
import { Icon } from "../shared/Icon";
import { ResearchDelivery } from "../features/report/ResearchDelivery";
import { EvidenceLinks } from "../features/research-history/ResearchQuestionPath";
import type { HistorySelection } from "../features/research-history/researchHistoryProjection";
import "./research-overview.css";

type Catalog = Awaited<ReturnType<typeof workspaceApi.activityWork>>;

type Props = {
  question: string;
  catalog?: Catalog;
  delivery?: ReportDelivery | null;
  error: string;
  retry: () => void;
  onHistory: (place: HistorySelection) => void;
  onEvidence: (node: PathNode) => void;
  onOpen: (target: PathTarget) => void;
  onResume?: () => void;
  onDiscussion?: () => void;
};

export function ResearchOverview({ question, catalog, delivery, error, retry, onHistory, onEvidence, onOpen, onResume, onDiscussion }: Props) {
  const [expanded, setExpanded] = useState(false);
  const path = catalog?.research_path;
  const prompt = path?.question?.trim() || question;
  const findings = path?.findings ?? [];
  const pending = Object.entries(path?.pending_judgments ?? {});
  const activities = [...(catalog?.activities ?? [])].sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at));
  const reports = catalog?.items.filter(item => item.target.kind === "report") ?? [];
  const analyses = catalog?.items.filter(item => item.target.kind === "analysis") ?? [];
  const read = (id: string) => onHistory({ source: { kind: "record", id } });
  const hasJudgment = !!(findings.length || pending.length);
  const recent = <section aria-label="近期研究活动">
    {activities.length > 0 && <>
      <h2>近期活动</h2>
      {activities.slice(0, 4).map(item => <button key={item.id} className="overview-link"
        onClick={() => onHistory({ activity_id: item.id })}>
        <span>{item.title || item.question}</span><Icon name="arrow-right" size={15} />
      </button>)}
    </>}
    <button className="overview-link" onClick={() => onHistory({})}>
      <Icon name="history" size={16} />查看研究历程
    </button>
    <button className="overview-link" onClick={() => onHistory({ chronological: true })}>
      <Icon name="chat" size={16} />按时间查原话
    </button>
  </section>;
  return <section className="research-overview" aria-label="研究概况">
    <div className="overview-sheet">
      <header>
        <div className="frontispiece-label">研究问题</div>
        <h1>{prompt.length > 160 && !expanded ? prompt.slice(0, 160) + "…" : prompt}</h1>
        {prompt.length > 160 && <button className="text-button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          {expanded ? "收起问题" : "展开完整问题"}
        </button>}
      </header>
      {delivery && <ResearchDelivery value={delivery} onOpen={onOpen} />}
      {error && <p role="alert">未能更新研究概况。{error} <button className="text-button" onClick={retry}>重试</button></p>}
      <div className="overview-columns">
        <div className="overview-main">
          {findings.length > 0 && <section aria-label="当前判断">
            <h2>当前判断</h2>
            {findings.map((finding, index) => <article key={finding.id}>
              <h3><button onClick={() => read(finding.id)}>
                <span className="overview-number" aria-hidden>{String(index + 1).padStart(2, "0")}</span>
                <span>{finding.judgment_kind === "hypothesis" && <small>待检验的假设</small>}{finding.title}</span>
              </button></h3>
              {finding.summary && finding.summary !== finding.title && <p>{finding.summary}</p>}
              {finding.qualification && <p className="overview-qualification">{finding.qualification}</p>}
              <div className="overview-foot">
                <EvidenceLinks evidence={finding.evidence} onOpen={onEvidence} />
                <button className="text-button" onClick={() => read(finding.id)}>阅读判断与限定 <Icon name="arrow-right" size={14} /></button>
                {activities.filter(item => finding.activity_ids.includes(item.id)).map(item =>
                  <button key={item.id} className="text-button" onClick={() => onHistory({ activity_id: item.id })}>
                    <Icon name="history" size={14} />{item.title}
                  </button>)}
              </div>
            </article>)}
          </section>}
          {pending.length > 0 && <section aria-label="待复核判断">
            <h2>待复核判断</h2>
            {pending.map(([id, title]) => <button key={id} className="overview-link" onClick={() => read(id)}>
              <span>{title}</span><Icon name="arrow-right" size={15} />
            </button>)}
          </section>}
          {!hasJudgment && analyses.length > 0 && <section aria-label="已有分析">
            <h2>已有分析</h2>
            {analyses.slice(0, 4).map(item => <button className="overview-link" key={item.target.id}
              onClick={() => onOpen(item.target)}>
              <span>{item.title}</span><Icon name="arrow-right" size={15} />
            </button>)}
          </section>}
          {!hasJudgment && recent}
        </div>
        <aside aria-label="继续研究">
          {(onResume || onDiscussion || (!delivery && reports.length > 0)) && <section>
            <h2>继续研究</h2>
            {onResume && <button className="overview-link" onClick={onResume}>
              <Icon name="chart" size={16} />打开最近成果
            </button>}
            {onDiscussion && <button className="overview-link" onClick={onDiscussion}>
              <Icon name="reply" size={16} />阅读助手回复
            </button>}
            {!delivery && reports.slice(0, 2).map(report => <button className="overview-link" key={report.target.id} onClick={() => onOpen(report.target)}>
              <Icon name="book" size={16} /><span><small>已保存的报告</small>{report.title}</span>
            </button>)}
          </section>}
          {hasJudgment && recent}
        </aside>
      </div>
    </div>
  </section>;
}
