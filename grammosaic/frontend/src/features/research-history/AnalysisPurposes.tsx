import type { InquiryOverview } from "../../shared/api/workspace";
import { Icon } from "../../shared/Icon";
import { AnalysisReadingLink } from "./AnalysisReadingLink";
import { analysisQuestions, relations, roles, type Visit } from "./inquiryLayout";

/** The analysis is shared. Each question keeps its own use and its own original. */
export function AnalysisPurposes({ overview, analysisId, visit, onQuestion }: {
  overview: InquiryOverview;
  analysisId: string;
  visit: Visit;
  onQuestion: (id: string) => void;
}) {
  const work = overview.analyses.find(a => a.id === analysisId);
  if (!work) return null;
  const entries = analysisQuestions(overview).get(analysisId);
  if (!entries?.length) return <p className="unassigned-work">这项分析尚未关联研究问题。</p>;
  const grouped = entries.map(({q}) => ({q, uses: relations(q, analysisId)}));
  return <section className="analysis-purposes" aria-label="各题的用途与依据">
    {grouped.map(({q, uses}) => <section key={q.id}>
      <h3><button type="button" onClick={() => onQuestion(q.id)} title="在研究图中查看">
        {q.content.text}<Icon name="arrow-right" size={14} />
      </button></h3>
      {uses.map((u, i) => <div key={i}>
        <span>{u.role && <small>{roles[u.role]}</small>}{u.purpose}</span>
        {u.table && <AnalysisReadingLink analysis={work} reading={u.table}
          visit={(target, name) => visit(target, name, q.id)} purpose={u.purpose} />}
      </div>)}
    </section>)}
  </section>;
}
