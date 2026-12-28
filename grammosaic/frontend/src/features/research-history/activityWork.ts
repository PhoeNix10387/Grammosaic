import { runStatus } from "../code/runStatus";
import type { PathNode, workspaceApi } from "../../shared/api/workspace";
import { editionCaption } from "../report/reportEdition";

export type Catalog = Awaited<ReturnType<typeof workspaceApi.activityWork>>;
type Entry = PathNode & {
  category?: Catalog["items"][number]["artifact_category"];
};
// Compare only catalog entries here. Selected rows, readings of a map and
// other fine-grained citations retain their own full destinations.
export function workKey(t: NonNullable<PathNode["target"]>) {
  if (t.kind === "analysis") return JSON.stringify([t.kind, t.id]);
  if (t.kind === "code" && !t.row_indices?.length && !t.selection_ids?.length &&
      !t.member_focus && !t.pointer && !t.column && !t.version)
    return JSON.stringify([t.kind, t.id, t.artifact_name]);
  return JSON.stringify(t);
}

export function savedWork(
  target: NonNullable<PathNode["target"]>,
  title: string,
): PathNode {
  return {
    id: workKey(target),
    target,
    title,
    kind: "work",
    role: "analysis",
    summary: "",
    status: "saved",
  };
}

export const ungroupedId = "history:unassigned-work";

function runLabels(runs: Catalog["runs"]) {
  const counts = new Map<string, number>();
  for (const run of runs)
    counts.set(run.title, (counts.get(run.title) ?? 0) + 1);
  return runs.map((run) => {
    const when = (counts.get(run.title) ?? 0) > 1 && run.run_at
      ? new Date(run.run_at).toLocaleString("zh-CN", {
          month: "numeric",
          day: "numeric",
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit",
        })
      : "";
    return {run, label: when ? run.title + "　" + when : run.title};
  });
}

// A single operation may label an otherwise anonymous card. It never renames
// the analysis or stands in for a group of operations.
export function withAnalysisRunLabels(catalog: Catalog): Catalog {
  const { inquiry, runs } = catalog;
  if (!inquiry?.analyses.length || !runs.length) return catalog;
  const single = new Map<string, string | undefined>();
  for (const { run, label } of runLabels(runs)) {
    const id = run.analysis_id;
    if (id) single.set(id, single.has(id) ? undefined : label);
  }
  const analyses = inquiry.analyses.map((analysis) => {
    const runLabel = single.get(analysis.id);
    return runLabel ? { ...analysis, runLabel } : analysis;
  });
  return { ...catalog, inquiry: { ...inquiry, analyses } };
}

// The graph and the chronological reader must lead to the same run and artifact.
// An activity can own work independently of any question that uses it.
export function activityWork(catalog?: Catalog) {
  const entriesByTarget = new Map<string, Entry>();
  const workByActivity = new Map<string, PathNode[]>();
  const place = (entry: Entry, activities: string[]) => {
    if (!entriesByTarget.has(entry.id)) entriesByTarget.set(entry.id, entry);
    for (const activity of activities.length ? activities : [ungroupedId]) {
      const group = workByActivity.get(activity) ?? [];
      if (!group.some((node) => node.id === entry.id)) group.push(entry);
      workByActivity.set(activity, group);
    }
  };

  // A run remains addressable even while running or after an interruption.
  // Each individual artifact gets its own target, including selections.
  for (const {run, label} of runLabels(catalog?.runs ?? [])) {
    const status = runStatus[run.status as keyof typeof runStatus];
    const title = run.status === "succeeded" || !status ? label : label + "　" + status;
    place(
      { ...savedWork(run.target, title), status: run.status },
      run.activity_ids,
    );
  }
  const reports = catalog?.inquiry?.reports ?? [];
  for (const item of catalog?.items ?? []) {
    const report = item.target.kind === "report" && reports.find(r => r.id === item.target.id);
    const title = report
      ? [item.title, editionCaption(reports, report)].filter(Boolean).join("　")
      : item.title;
    place(
      {
        ...savedWork(item.target, title),
        ...(report && { role: "report" as const, edition: report.edition }),
        category: item.artifact_category,
      },
      item.activity_ids,
    );
  }
  return { workByActivity, entries: [...entriesByTarget.values()] };
}
