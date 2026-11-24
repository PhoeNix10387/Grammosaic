import type { WorkspacePlan } from "../../shared/api/workspace";
import { ResearchElement } from "../../shared/ResearchElement";
import { ResearchMarkdown } from "../assistant/ResearchMarkdown";

export function AnalysisPlan({
  plan,
  researchId,
  names,
  sampleStatus,
}: {
  plan: WorkspacePlan;
  researchId: string;
  names: Record<string, string>;
  sampleStatus?: string;
}) {
  const { definition } = plan;
  const name = (id: string) => {
    const saved = plan.variables.find((item) => item.measurement.id === id);
    return saved
      ? names[`${id}@${saved.measurement.sha256}`] || saved.name || names[id] || id
      : names[id] || id;
  };
  const reasons = [...new Set(plan.choice_reasons.map((choice) => choice.reason))].filter(Boolean);
  const adjustments = [
    definition.parameters.phylogeny && "谱系依赖",
    definition.parameters.spatial && "空间依赖",
    definition.family_heterogeneity?.intercept_prior && "语系基线差异",
    definition.family_heterogeneity?.coefficient && "关联随语系变化",
    definition.family_decomposition && "区分语系间与语系内关联",
  ].filter(Boolean);
  return (
    <article className="analysis-plan-reading" aria-label="助手保存的方案">
      <header>
        <ResearchElement
          researchId={researchId}
          reference={{ kind: "plan", plan_id: plan.id }}
          label={plan.title}
        />
        {sampleStatus && <span className="analysis-plan-sample">{sampleStatus}</span>}
      </header>
      {plan.question && plan.question !== plan.title && <ResearchMarkdown text={plan.question} />}
      {plan.objective.detail && plan.objective.detail !== plan.question && (
        <ResearchMarkdown text={plan.objective.detail} />
      )}
      <dl>
        {definition.y_id && (
          <div><dt>结果变量</dt><dd>{name(definition.y_id)}</dd></div>
        )}
        {!!definition.terms.length && (
          <div><dt>解释变量</dt><dd>{definition.terms.map((term) => name(term.variable_id)).join("、")}</dd></div>
        )}
        {!!adjustments.length && (
          <div><dt>模型考虑</dt><dd>{adjustments.join("、")}</dd></div>
        )}
      </dl>
      {!!reasons.length && (
        <section aria-label="选择依据">
          <h3>选择依据</h3>
          {reasons.map((reason) => <ResearchMarkdown key={reason} text={reason} />)}
        </section>
      )}
    </article>
  );
}
