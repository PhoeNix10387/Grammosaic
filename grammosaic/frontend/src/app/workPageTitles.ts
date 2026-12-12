import type { CodeRunSummary } from "../shared/api/code";
import type { Research } from "../shared/api/client";
import type { ResearchAnalysis } from "../shared/api/workspace";

// Use the whole study, including closed analyses, so the same page keeps its
// name when neighbours are closed or the user switches figures within a run.
export function analysisPageTitles(
  research: Research,
  runs: CodeRunSummary[],
  readingTitle: (analysis: ResearchAnalysis) => string,
) {
  const analyses = research.analyses ?? [];
  const byRun = new Map(runs.map((run) => [run.id, run]));
  const byPlan = new Map(research.plans.map((plan) => [plan.id, plan.title]));
  const counts = (names: string[]) => {
    const seen = new Map<string, number>();
    for (const name of names) seen.set(name, (seen.get(name) ?? 0) + 1);
    return seen;
  };
  const original = analyses.map(readingTitle);
  const duplicates = counts(original);
  const names = analyses.map((analysis, i) => {
    const title = original[i];
    if (title && duplicates.get(title) === 1 &&
        title !== research.question && title !== research.title &&
        title !== analysis.question && title.length <= 40) return title;
    const run = byRun.get(analysis.code_run_ids[0]);
    const candidates = [
      run?.title,
      analysis.workspace_plan_ids.map((id) => byPlan.get(id)).find(Boolean),
      run?.artifacts?.find((item) => item.view?.title)?.view?.title,
    ];
    return candidates.find((name) => name?.trim() && name !== title) || title || "分析";
  });
  const collisions = counts(names);
  return new Map(analyses.map(({ id }, i) => [
    id, collisions.get(names[i]) === 1 ? names[i] : `分析 ${i + 1} · ${names[i]}`,
  ]));
}
