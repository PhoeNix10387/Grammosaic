import type { Task } from "../assistant/taskState";

const selectedPlanRequest =
  "请围绕所附分析方案撰写并交付一份研究报告，依据已保存的材料和结果说明结论与限制。";
const researchRequest =
  "请撰写并交付一份当前研究的报告，依据已保存的材料和结果说明结论与限制。";

export const reportRequest = (planId?: string) =>
  planId ? selectedPlanRequest : researchRequest;

export function currentReportWork(
  researchId: string,
  tasks: Task[],
  activeReportTaskId?: string,
) {
  const relevant = tasks.filter((task) => task.research_id === researchId);
  const continuations = new Map<string, Task>();
  for (const task of relevant) {
    if (task.origin === "host_continuation" && task.parent_id)
      continuations.set(task.parent_id, task);
  }
  const reports = relevant.filter((task) =>
    task.id === activeReportTaskId ||
    task.result?.report_review_wait ||
    (task.origin === "user" &&
      [selectedPlanRequest, researchRequest].includes(task.question)),
  );
  const progress = [...reports].reverse().map((root) => {
    let task = root;
    let revising = false;
    for (let next = continuations.get(task.id); next; next = continuations.get(task.id)) {
      revising ||= Boolean(task.result?.report_review_wait);
      task = next;
    }
    if (task.status === "stopping")
      return { pending: true, text: "正在停止报告任务…" };
    if (["queued", "running"].includes(task.status)) {
      if (task.products?.some(({ target }) => target.kind === "report"))
        return { pending: true, text: "报告已就绪，助手正在整理回复…" };
      return {
        pending: true,
        text: revising ? "正在处理审阅意见并核对报告…" : "助手正在撰写报告…",
      };
    }
    if (task.status === "waiting_for_input")
      return { pending: true, text: "报告写作等待你的回复。" };
    if (["stopped", "interrupted", "failed", "stale"].includes(task.status) ||
        task.result?.disposition === "blocked")
      return { pending: false, text: "报告交付已中断，请查看助手中的进展。" };
    if (task.result?.report_review_wait)
      return { pending: true, text: "正在独立审阅报告…" };
    return { pending: false, text: "" };
  });
  return progress.find((item) => item.pending) ?? progress[0];
}
