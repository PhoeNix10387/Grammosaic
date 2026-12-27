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
  const counts = (names: string[]) => {
    const seen = new Map<string, number>();
    for (const name of names) seen.set(name, (seen.get(name) ?? 0) + 1);
    return seen;
  };
  const original = analyses.map(readingTitle);
  const duplicates = counts(original);
  const names = analyses.map((analysis, i) => {
    const title = original[i];
    const single = analysis.code_run_ids.length === 1;
    if (analysis.code_run_ids.length > 1) {
      // A question or automatically copied run name is not a title for
      // all the other computations. Keep an explicit independent title.
      const inherited = !title || title === research.title || title === research.question ||
        title === analysis.question || analysis.code_run_ids.some(id => byRun.get(id)?.title === title);
      return inherited ? "分析 " + (i + 1) : title;
    }
    if (
      title &&
      duplicates.get(title) === 1 &&
      title !== research.question &&
      title !== research.title &&
      title !== analysis.question &&
      title.length <= 40
    )
      return title;
    const run = single ? byRun.get(analysis.code_run_ids[0]) : undefined;
    const views = run?.artifacts?.filter(item => item.view?.title) ?? [];
    const candidates = [
      run?.title,
      views.length === 1 ? views[0].view?.title : undefined,
    ];
    return (
      candidates.find((name) => name?.trim() && name !== title) ||
      title ||
      "分析"
    );
  });
  const collisions = counts(names);
  return new Map(
    analyses.map(({ id }, i) => [
      id,
      collisions.get(names[i]) === 1
        ? names[i]
        : `${names[i]}（分析 ${i + 1}）`,
    ]),
  );
}

// Keep an already numbered title when its sibling closes or reopens.
export function labelPages<T extends { id: string; title: string }>(
  pages: T[],
  previous: Map<string, string>,
) {
  const reserved = new Map<string, string>();
  const names = new Set<string>();
  for (const { id, title } of pages) {
    const last = previous.get(id);
    if (
      last &&
      !names.has(last) &&
      (last === title ||
        (last.startsWith(title) &&
          /^（[0-9]+）$/.test(last.slice(title.length))))
    ) {
      reserved.set(id, last);
      names.add(last);
    }
  }
  return pages.map((page) => {
    const saved = reserved.get(page.id);
    if (saved) return { ...page, title: saved };
    let title = page.title;
    let i = 2;
    while (names.has(title)) title = page.title + "（" + i++ + "）";
    names.add(title);
    return { ...page, title };
  });
}
