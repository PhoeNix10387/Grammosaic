import type { components } from "../../shared/api/generated";
import type {
  Activity,
  HistoryReading,
  HistorySource,
  PathEdge,
  PathNode,
  PathTarget,
  ResearchPath,
} from "../../shared/api/workspace";

export type ActivityArrival = { key: string; activity?: string; related?: string[]; products?: PathTarget[] };
export type { Activity, HistoryReading, HistorySource };
export type SourceRef = components["schemas"]["ActivitySourceRef"];
export type HistorySelection = {
  chronological?: boolean;
  activity_id?: string | null;
  source?: SourceRef | null;
};
export const sourceKey = (source: SourceRef) => `${source.kind}:${source.id}`;
export function activityJudgment(activity: Activity, findings?: Record<string, string> | null) {
  if (activity.reviewed_change?.needs_review) return "依据已变化，判断待复核";
  return activity.reviewed_change?.title?.trim() || findings?.[activity.id]?.trim() || "";
}

export const relationLabels = {
  progression: "推进",
  correction: "修正",
  contrast: "对照",
};
export type ActivityGraphRelation = {
  activity_id: string;
  target_id: string;
  record_id: string;
};

/** The analytical reading follows actual method ownership and its saved ancestors. */
export function analysisTracks(activities: Activity[], methods: ReadonlyMap<string, readonly PathNode[]>, ungroupedId: string) {
  const byId = new Map(activities.map(item => [item.id, item]));
  const visible = new Set<string>();
  for (const activity of activities) {
    if (activity.id === ungroupedId || (!methods.has(activity.id) && !activity.reviewed_change)) continue;
    let current = byId.get(activity.id);
    while (current && !visible.has(current.id)) {
      visible.add(current.id);
      current = byId.get(current.parent_id ?? "");
    }
  }
  if (!visible.size || !activities.some(a => !visible.has(a.id))) return;
  return { activities: activities.filter(a => visible.has(a.id)), visible };
}

/** Hidden activity endpoints resolve to the closest visible ancestor. */
export function activityGraph(
  activities: Activity[],
  expansion: ReadonlyMap<string, boolean> = new Map(),
) {
  const groups = activityGroups(activities);
  const parentOf = new Map<string, string>();
  const childrenOf = new Map<string, Activity[]>();
  const visibleAncestor = new Map<string, string>();
  const visible = new Set<string>();
  const expanded = new Set<string>();
  for (const { members } of groups) {
    const ancestors: Activity[] = [];
    for (const { activity, depth } of members) {
      const parent = ancestors[depth - 1];
      ancestors[depth] = activity;
      if (parent) {
        parentOf.set(activity.id, parent.id);
        const siblings = childrenOf.get(parent.id) ?? [];
        siblings.push(activity);
        childrenOf.set(parent.id, siblings);
      }
      if (expansion.get(activity.id) ?? depth === 0) expanded.add(activity.id);
      if (!parent || (visible.has(parent.id) && expanded.has(parent.id)))
        visible.add(activity.id);
      visibleAncestor.set(
        activity.id,
        visible.has(activity.id)
          ? activity.id
          : visibleAncestor.get(parent.id)!,
      );
    }
  }
  const edges = new Map<
    string,
    {
      edge: PathEdge;
      kind: NonNullable<Activity["relations"]>[number]["kind"];
      relations: ActivityGraphRelation[];
    }
  >();
  for (const activity of activities)
    for (const relation of activity.relations ?? []) {
      const source = visibleAncestor.get(relation.target_id),
        target = visibleAncestor.get(activity.id);
      if (!source || !target || source === target) continue;
      const id = `${relation.kind}:${source}:${target}`;
      if (!edges.has(id))
        edges.set(id, {
          edge: {
            id,
            source,
            target,
            kind:
              relation.kind === "correction"
                ? "revises"
                : relation.kind === "progression"
                  ? "motivates"
                  : "uses",
            label: relationLabels[relation.kind],
            reason: "",
          },
          kind: relation.kind,
          relations: [],
        });
      // Only the displayed route is merged. Every saved reason retains its exact endpoints.
      edges.get(id)!.relations.push({
        activity_id: activity.id,
        target_id: relation.target_id,
        record_id: relation.record_id,
      });
    }
  const value: ResearchPath = {
    research_id: "activity-layout",
    title: "研究活动",
    activities: [],
    nodes: activities
      .filter((activity) => visible.has(activity.id))
      .map((activity) => ({
        id: activity.id,
        kind: "work",
        role: "analysis",
        title: activity.title,
        summary: activity.question,
        status: "saved",
        created_at: activity.created_at,
      })),
    edges: [...edges.values()].map(({ edge }) => edge),
  };
  return {
    value,
    groups,
    parentOf,
    childrenOf,
    expanded,
    visibleAncestor,
    edges: [...edges.values()],
    // Hierarchy constrains placement only; it never creates a scientific arrow.
    hierarchyEdges: [...parentOf].flatMap(([child, parent]) =>
      visible.has(child) ? [{ source: parent, target: child }] : [],
    ),
    orderingEdges: [...edges.values()]
      .filter((item) => item.kind !== "contrast")
      .map(({ edge }) => ({
        source: edge.source,
        target: edge.target,
      })),
  };
}

/** Preserve the saved hierarchy; dates order siblings but never create relations. */
export function activityGroups(activities: Activity[]) {
  const byId = new Map(activities.map((activity) => [activity.id, activity]));
  const sorted = [...activities].sort(
    (a, b) =>
      a.created_at.localeCompare(b.created_at) || a.id.localeCompare(b.id),
  );
  const children = new Map<string, Activity[]>();
  for (const activity of sorted) {
    if (!activity.parent_id) continue;
    const siblings = children.get(activity.parent_id) ?? [];
    siblings.push(activity);
    children.set(activity.parent_id, siblings);
  }
  const roots = sorted.filter(
    (activity) => !activity.parent_id || !byId.has(activity.parent_id),
  );
  const visited = new Set<string>();
  const groups: {
    root: Activity;
    members: { activity: Activity; depth: number }[];
  }[] = [];
  function visit(
    activity: Activity,
    depth: number,
    members: (typeof groups)[number]["members"],
  ) {
    if (visited.has(activity.id)) return;
    visited.add(activity.id);
    members.push({ activity, depth });
    for (const child of children.get(activity.id) ?? [])
      visit(child, depth + 1, members);
  }
  for (const root of [...roots, ...sorted]) {
    if (visited.has(root.id)) continue;
    const members: (typeof groups)[number]["members"] = [];
    visit(root, 0, members);
    groups.push({ root, members });
  }
  return groups;
}

export function sourceNode(source: SourceRef, path?: ResearchPath) {
  return path?.nodes.find((node) =>
    source.kind === "record"
      ? node.record_id === source.id || node.id === `finding:${source.id}`
      : source.kind === "analysis"
        ? node.analysis_id === source.id
        : node.target?.kind === source.kind && node.target.id === source.id,
  );
}

export function productNode(
  source: HistorySource,
  path?: ResearchPath,
): PathNode | undefined {
  const existing = sourceNode(source.ref, path);
  if (existing && source.ref.kind !== "plan" && source.ref.kind !== "analysis") return existing;
  const kind = source.ref.kind;
  const target =
    kind === "analysis" ||
    kind === "code" ||
    kind === "visualization" ||
    kind === "report" ||
    kind === "preparation" ||
    kind === "material"
      ? { kind, id: source.ref.id }
      : kind === "plan"
        ? source.details?.plan_type === "numerical"
          ? typeof source.details.workspace_plan_id === "string"
            ? { kind: "plan" as const, id: source.details.workspace_plan_id }
            : undefined
          : { kind: "plan" as const, id: source.ref.id }
        : kind === "result" && typeof source.details?.job_id === "string"
          ? { kind: "job" as const, id: source.details.job_id, result_id: source.ref.id }
          : undefined;
  if (!target) return undefined;
  return {
    id: sourceKey(source.ref),
    kind: "work",
    role: kind === "report" ? "report" : "analysis",
    title: source.title,
    summary: source.excerpt ?? "",
    status: source.status ?? "saved",
    target,
  };
}

export function isDiscussion(source: HistorySource) {
  if (source.ref.kind !== "message") return false;
  const kind = source.details?.event_kind;
  const origin = source.details?.source;
  return (
    origin !== "host_continuation" &&
    origin !== "background" &&
    (kind !== "message" ||
      origin === "user_request" ||
      origin === "user" ||
      origin === undefined)
  );
}

/** Old studies expose only saved scientific work and explicit reasons, without invented stages. */
export function savedWorkProjection(path: ResearchPath) {
  const work = path.nodes.filter(
    (node) =>
      node.kind === "work" &&
      ["analysis", "comparison", "report"].includes(node.role),
  );
  const ids = new Set(work.map((node) => node.id));
  const byId = new Map(path.nodes.map((node) => [node.id, node]));
  const edges = new Map<string, PathEdge>();
  function add(source: string, target: string, edge: PathEdge) {
    if (source === target || !ids.has(source) || !ids.has(target)) return;
    const key = `${source}:${target}:${edge.kind}`;
    if (!edges.has(key)) edges.set(key, { ...edge, id: key, source, target });
  }
  function workBasis(id: string, seen = new Set<string>()): string[] {
    if (seen.has(id)) return [];
    seen.add(id);
    if (ids.has(id)) return [id];
    if (byId.get(id)?.kind !== "finding") return [];
    return path.edges
      .filter((edge) => edge.target === id && edge.kind === "basis")
      .flatMap((edge) => workBasis(edge.source, seen));
  }
  for (const edge of path.edges) {
    if (
      ids.has(edge.source) &&
      ids.has(edge.target) &&
      (["motivates", "revises", "challenges"].includes(edge.kind) ||
        (edge.kind === "uses" &&
          ["comparison", "report"].includes(byId.get(edge.target)?.role ?? "")))
    )
      add(edge.source, edge.target, edge);
    // A saved reason links an actual result to the work it motivated.
    if (
      edge.kind === "motivates" &&
      ids.has(edge.target) &&
      byId.get(edge.source)?.kind === "finding"
    )
      for (const basis of workBasis(edge.source))
        add(basis, edge.target, {
          ...edge,
          reason: edge.reason || byId.get(edge.source)?.summary || "",
          label: "开展理由",
        });
    if (
      edge.kind === "uses" &&
      byId.get(edge.target)?.role === "report" &&
      byId.get(edge.source)?.kind === "finding"
    )
      for (const basis of workBasis(edge.source))
        add(basis, edge.target, { ...edge, label: "汇合研究判断" });
  }
  return { ...path, nodes: work, edges: [...edges.values()] };
}

export function record(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

/** Dedicated message reads contain visible prose only; never traverse arbitrary event data. */
export function originalMessage(value: unknown) {
  const body = record(value),
    data = record(body.data);
  const text =
    typeof data.text === "string"
      ? data.text
      : typeof body.text === "string"
        ? body.text
        : "";
  const references = Array.isArray(data.references) ? data.references : [];
  return {
    text,
    assistant:
      data.role === "assistant" ||
      ["reply", "result", "model_completed"].includes(String(body.kind)),
    references,
  };
}

export function readableDate(value?: string | null) {
  if (!value) return "时间未记录";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat("zh-CN", {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      }).format(date);
}

/** Calendar controls select inclusive local days; the service uses exclusive instants. */
export function historyDateBounds(after: string, before: string) {
  const start = after ? new Date(`${after}T00:00:00`) : undefined;
  const end = before ? new Date(`${before}T00:00:00`) : undefined;
  if (end) end.setDate(end.getDate() + 1);
  return {
    ...(start ? { after: new Date(start.getTime() - 1).toISOString() } : {}),
    ...(end ? { before: end.toISOString() } : {}),
  };
}
