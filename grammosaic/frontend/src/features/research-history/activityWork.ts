import { runStatus } from "../code/runStatus";
import type { PathNode, workspaceApi } from "../../shared/api/workspace";

export type Catalog = Awaited<ReturnType<typeof workspaceApi.activityWork>>;
type Entry = PathNode & {
  category?: Catalog["items"][number]["artifact_category"];
};
// Compare only catalog entries here. Selected rows, readings of a map and
// other fine-grained citations retain their own full destinations.
export function workKey(t: NonNullable<PathNode["target"]>) {
  if (t.kind === "analysis") return JSON.stringify([t.kind, t.id]);
  if (t.kind === "code" && !t.row_indices?.length && !t.selection_ids?.length)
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
  const counts = new Map<string, number>();
  for (const run of catalog?.runs ?? [])
    counts.set(run.title, (counts.get(run.title) ?? 0) + 1);
  for (const run of catalog?.runs ?? []) {
    const showTime = (counts.get(run.title) ?? 0) > 1 && run.run_at;
    const when = showTime
      ? new Date(showTime).toLocaleString("zh-CN", {
          month: "numeric",
          day: "numeric",
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit",
        })
      : "";
    const status = runStatus[run.status as keyof typeof runStatus];
    const label = [run.title, when, run.status === "succeeded" ? "" : status]
      .filter(Boolean)
      .join("　");
    place(
      { ...savedWork(run.target, label), status: run.status },
      run.activity_ids,
    );
  }
  for (const item of catalog?.items ?? []) {
    place(
      {
        ...savedWork(item.target, item.title),
        category: item.artifact_category,
      },
      item.activity_ids,
    );
  }
  return { workByActivity, entries: [...entriesByTarget.values()] };
}
