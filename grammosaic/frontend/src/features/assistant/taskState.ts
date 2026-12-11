import type { components } from "../../shared/api/generated";

export type TaskDetail = components["schemas"]["TaskOut"];
export type Task = components["schemas"]["TaskSummary"] | TaskDetail;
export type Event = components["schemas"]["TaskEvent"];
export type Source = components["schemas"]["SourceReference"];
export const activeTask = (t: Task) =>
  ["queued", "running", "waiting_for_input", "stopping"].includes(t.status);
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
  if (data && !data.report_review_wait && (data.disposition === "answer" || data.disposition === "deliver")
      && typeof data.text === "string" && data.text.trim()) return data.text;
}

export function comparisonDeliveryLabel(task?: Task) {
  const progress = task?.products?.find(item => item.target.kind === "comparison_group")?.comparison_progress;
  if (!progress || !task) return undefined;
  const available = progress.result_ids.length - Number(progress.baseline_readable);
  const interrupted = ["failed", "interrupted", "stopped"].includes(task.status);
  const waiting = task.status === "waiting_for_input" || task.result?.disposition === "wait_researcher";
  if (!progress.baseline_readable || available < progress.total - 1) {
    const reading = !available ? "基线拟合结果可读" :
      `${available} / ${progress.total - 1} 项候选拟合结果可读` + (progress.baseline_readable ? "" : "，基线尚未就绪");
    return reading + (interrupted ? "，解读未完成" : waiting ? "，等待你的回答" : "");
  }
  if (interrupted) return "已有比较结果可读，解读未完成";
  if (waiting) return "已有比较结果可读，等待你的回答";
  if (task.result?.delivery?.status === "complete" && task.result.disposition === "deliver")
    return "模型比较与解读已交付";
  if (task.result?.delivery?.status === "partial" && task.result.disposition === "deliver")
    return "比较结果可读，解读尚不完整";
  if (task.background_delivery && ["running", "queued"].includes(task.status))
    return "比较结果可读，正在整理比较解读";
  return "比较结果可读，等待解读";
}

/** Only name saved objects that can be opened while a turn is still working. */
export function readableWorkLabel(task?: Task) {
  if (task?.status !== "running") return;
  const counts = { "张图": 0, "张数表": 0, "份报告": 0, "项结果": 0 };
  for (const {target, artifact_category} of task.products ?? []) {
    if (target.kind === "visualization" || artifact_category === "figure") counts["张图"]++;
    else if (artifact_category === "table") counts["张数表"]++;
    else if (target.kind === "report") counts["份报告"]++;
    else if (artifact_category === "work" || (target.kind === "job" && target.result_id)) counts["项结果"]++;
  }
  const items = Object.entries(counts).filter(([,n]) => n).map(([unit,n]) => `${n} ${unit}`);
  if (items.length) return items.join("、") + "可查看";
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
  const expected = current.find(event => event.kind === "interpretation_started")?.data.result_ids;
  const results: InterpretationTarget[] = Array.isArray(expected)
    ? expected.filter((id): id is string => typeof id === "string").map(id => ({kind: "result", id}))
    : [];
  const save = current.filter(event => event.data.tool === "research.record.save" &&
    (event.kind === "tool_started" || event.kind === "tool_completed")).at(-1);
  if (save?.kind !== "tool_started") return results;
  const args = save.data.arguments as {record_type?: string; targets?: InterpretationTarget[]} | undefined;
  if (args?.record_type === "finding" && Array.isArray(args.targets))
    results.push(...args.targets.filter(target => target && ["code", "result", "visualization"].includes(target.kind)));
  return results;
}
