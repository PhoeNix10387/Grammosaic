import type { components } from "../../shared/api/generated";
import type { PathTarget } from "../../shared/api/workspace";

export type TaskDetail = components["schemas"]["TaskOut"];
export type Task = components["schemas"]["TaskSummary"] | TaskDetail;

/** Open an entire saved product directly. More specific citations need the evidence reader. */
export function replyDestination(link: PathTarget): PathTarget {
  const source = link.kind === "evidence" ? link.location : undefined;
  if (source?.kind !== "code" || !source.artifact_name || source.column || source.version ||
      source.pointer || source.sample_reading || source.row_indices?.length || source.selection_ids?.length)
    return link;
  return { kind: "code", id: source.id, artifact_name: source.artifact_name };
}
export type Event = components["schemas"]["TaskEvent"];
export type Source = components["schemas"]["SourceReference"];
export const activeTask = (t: Task) =>
  ["queued", "running", "waiting_for_input", "stopping"].includes(t.status);
export const workingTask = (task: Task) => activeTask(task) && task.status !== "waiting_for_input";
export const labels: Record<Task["status"], string> = {
  queued: "排队中",
  running: "正在处理当前讨论",
  waiting_for_input: "等待补充",
  stopping: "正在停止",
  stopped: "已停止",
  interrupted: "已中断",
  succeeded: "本次回答已完成",
  failed: "未完成",
  stale: "输入版本已变化",
};

/** Events and the task list are polled independently; either can deliver the committed answer first. */
export function deliveredAnswerText(task: Task | undefined, events: Event[]): string | undefined {
  if (!task) return;
  if (task.result?.text) return task.result.text;
  if (!["queued", "running", "succeeded"].includes(task.status)) return;
  const final = [...events].reverse().find(event => event.generation === task.generation && event.kind === "result");
  const data = final?.data;
  if (data && (data.disposition === "answer" || data.disposition === "deliver")
      && typeof data.text === "string" && data.text.trim()) return data.text;
}

/** A task can stop after some of its products have become readable. */
export function readableWorkLabel(task?: Task) {
  if (!task || !["running", "failed", "interrupted", "stopped"].includes(task.status)) return;
  const counts = { "张图": 0, "张数表": 0, "份报告": 0, "项结果": 0 };
  for (const {target, artifact_category} of task.products ?? []) {
    if (target.kind === "code" && !target.artifact_name) continue;
    if (target.kind === "visualization" || artifact_category === "figure") counts["张图"]++;
    else if (artifact_category === "table") counts["张数表"]++;
    else if (target.kind === "report") counts["份报告"]++;
    else if (artifact_category === "work") counts["项结果"]++;
  }
  const items = Object.entries(counts).filter(([,n]) => n).map(([unit,n]) => `${n} ${unit}`);
  if (!items.length) return;
  if (task.status === "stopped" || task.status === "interrupted")
    return `本轮${labels[task.status]}，${items.join("、")}仍可查看`;
  return items.join("、") + (task.status === "failed" ? "可查看，本轮未完成" : "可查看");
}

/** Final branch decisions take precedence; an empty answer does not erase saved discovery progress. */
export function candidateGroupsForTask(task?: Task) {
  if (task?.result?.candidate_groups?.length)
    return task.result.candidate_groups;
  return (task?.partial_candidate_groups ?? []).map((group) => ({
    ...group,
    status: group.status === "available" ? ("partial" as const) : group.status,
  }));
}

/** Only actual interpretation work with an identified subject can mark a reader pending. */
export type InterpretationTarget = Pick<components["schemas"]["RecordTarget"], "kind" | "id" | "artifact_name">;

export function pendingInterpretations(task: Task | undefined, events: Event[]): InterpretationTarget[] {
  if (task?.status !== "running") return [];
  const current = events.filter(event => event.generation === task.generation);
  const results: InterpretationTarget[] = [];
  const save = current.filter(event => event.data.tool === "research.record.save" &&
    (event.kind === "tool_started" || event.kind === "tool_completed")).at(-1);
  if (save?.kind !== "tool_started") return results;
  const args = save.data.arguments as {record_type?: string; targets?: InterpretationTarget[]} | undefined;
  if (args?.record_type === "finding" && Array.isArray(args.targets))
    results.push(...args.targets.filter(target => target && ["code", "visualization"].includes(target.kind)));
  return results;
}
