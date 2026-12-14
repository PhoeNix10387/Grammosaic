import type { components } from "../../shared/api/generated";
import type { Activity, HistoryReading, HistorySource, PathNode } from "../../shared/api/workspace";

export type { Activity, HistoryReading, HistorySource };
export type SourceRef = components["schemas"]["ActivitySourceRef"];
export type HistorySelection = {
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

export function productNode(source: HistorySource): PathNode | undefined {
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
    (kind !== "message" || origin === "user_request" || origin === "user" || origin === undefined)
  );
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
  const text = typeof data.text === "string" ? data.text : typeof body.text === "string" ? body.text : "";
  const references = Array.isArray(data.references) ? data.references : [];
  return {
    text,
    assistant:
      data.role === "assistant" || ["reply", "result", "model_completed"].includes(String(body.kind)),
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
