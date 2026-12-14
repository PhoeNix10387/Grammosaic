import type { PathNode, workspaceApi } from "../../shared/api/workspace";

export type Catalog = Awaited<ReturnType<typeof workspaceApi.activityWork>>;
type Entry = PathNode & { category?: Catalog["items"][number]["artifact_category"] };
// Compare only catalog entries here. Selected rows, readings of a map and
// other fine-grained citations retain their own full destinations.
export function workKey(t: NonNullable<PathNode["target"]>) {
  if (t.kind === "job") return JSON.stringify([t.kind, t.id, t.result_id]);
  if (t.kind === "analysis") return JSON.stringify([t.kind, t.id]);
  if (t.kind === "code" && !t.row_indices?.length && !t.selection_ids?.length)
    return JSON.stringify([t.kind, t.id, t.artifact_name]);
  return JSON.stringify(t);
}

export function savedWork(target: NonNullable<PathNode["target"]>, title: string): PathNode {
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
  const methodsByActivity = new Map<string, PathNode[]>();
  for (const item of catalog?.analyses ?? []) {
    const owner = item.activity_id ?? ungroupedId;
    const methods = methodsByActivity.get(owner) ?? [];
    methods.push({
      id: `history:method:${item.id}`,
      title: item.title,
      summary: "",
      status: item.status,
      kind: "work",
      role: "analysis",
      target: item.target,
    });
    methodsByActivity.set(owner, methods);
  }
  const entriesByTarget = new Map<string, Entry>();
  for (const methods of methodsByActivity.values()) {
    for (const node of methods) entriesByTarget.set(node.target ? workKey(node.target) : node.id, node);
  }
  const workByActivity = new Map<string, PathNode[]>();
  const visibleRuns = new Map(
    (catalog?.analyses ?? [])
      .filter((item) => item.target?.kind === "job")
      .map((item) => [workKey(item.target!), item.activity_id ?? ungroupedId]),
  );
  const counts = new Map<string, number>();
  for (const item of catalog?.items ?? []) {
    if (item.method_id) counts.set(item.method_id, (counts.get(item.method_id) ?? 0) + 1);
  }
  for (const item of catalog?.items ?? []) {
    const distinguishRun = item.method_id && (counts.get(item.method_id) ?? 0) > 1 && item.run_at;
    const node: Entry = {
      id: workKey(item.target),
      category: item.artifact_category,
      kind: "work",
      role: "analysis",
      status: "saved",
      summary: "",
      title: distinguishRun
        ? item.title +
          "　" +
          new Date(item.run_at!).toLocaleString("zh-CN", {
            month: "numeric",
            day: "numeric",
            hour: "2-digit",
            minute: "2-digit",
            second: "2-digit",
          })
        : item.title,
      target: item.target,
    };
    if (!entriesByTarget.has(node.id)) entriesByTarget.set(node.id, node);
    for (const id of item.activity_ids.length ? item.activity_ids : [ungroupedId]) {
      if (item.target.kind === "job" && visibleRuns.get(node.id) === id) continue;
      const entries = workByActivity.get(id) ?? [];
      if (!entries.some((entry) => entry.id === node.id)) entries.push(node);
      workByActivity.set(id, entries);
    }
  }
  return { methodsByActivity, workByActivity, entries: [...entriesByTarget.values()] };
}
