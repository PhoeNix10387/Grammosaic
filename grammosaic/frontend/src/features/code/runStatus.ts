import type { CodeRun, CodeRunSummary } from "../../shared/api/code";

export const runStatus: Record<CodeRun["status"], string> = {
  queued: "计算排队中",
  running: "运行中",
  succeeded: "已完成",
  failed: "失败",
  stopped: "已停止",
  timed_out: "已超时",
};

export function isCalculationFailure(status: unknown) {
  return status === "failed" || status === "timed_out";
}

export function isCalculationActive(status: unknown) {
  return status === "queued" || status === "running";
}

type Reading = Pick<CodeRunSummary, "status" | "progress" | "case_results" |
  "recovery_state" | "interrupted_at" | "auto_background" | "background" | "dependency_ids">;

const stages = {
  prepare: "准备分析材料",
  compile: "准备模型计算",
  fit: "拟合模型",
  sample: "模型抽样（含预热）",
  resample: "重复抽样",
  predict: "计算预测结果",
  diagnose: "检查模型表现",
  summarize: "汇总比较结果",
  validate: "遮盖检验",
  save: "保存计算结果",
};
const phases = {
  preparing: "正在准备输入",
  waiting_files: "等待前序计算结果",
  queued: runStatus.queued,
  environment: "正在准备计算环境",
  running: "正在计算",
  registering: "正在核对并登记结果",
};

export function calculationState(run: Reading) {
  if (run.recovery_state === "checkpoint") return "中断，已保留检查点";
  if (run.recovery_state === "rerun_required" && run.interrupted_at === "running")
    return "中断，无法直接接续";
  if (run.interrupted_at) return "计算已中断";
  const completed = run.case_results?.filter((c) => c.status === "succeeded").length;
  if (run.status === "failed" && completed)
    return `已完成 ${completed} 组，共 ${run.case_results?.length} 组`;
  if (isCalculationActive(run.status) && run.progress && run.progress.phase !== "running")
    return phases[run.progress.phase];
  if (run.status === "running" && run.background) return "后台运行中";
  return runStatus[run.status];
}

export function calculationRecovery(run: Reading) {
  switch (run.recovery_state) {
    case "reconnected":
      return "服务恢复后接回了原来的计算，没有重新启动程序。";
    case "completed_offline":
      return "服务恢复后取回了原程序的结束记录，没有重新计算。";
    case "checkpoint":
      return "计算中断，已保留检查点。接续前需先核对保存的进度和输入。";
    case "rerun_required":
      return run.interrupted_at === "running"
        ? "计算中断，没有可用的检查点。如需完成这项计算，须重新运行。"
        : "程序尚未启动，需重新提交。";
  }
}

export function calculationProgress(run: Reading) {
  const progress = run.progress;
  const transition = run.recovery_state === "reconnected"
    ? "已接回原计算，"
    : run.background && run.auto_background && !run.dependency_ids?.length
      ? "已转入后台，"
      : "";
  if (!progress)
    return transition + (run.status === "queued" ? runStatus.queued : "正在计算");
  if (progress.phase === "registering") return phases.registering;
  const { program, case_number, cases, elapsed_seconds, failed_cases } = progress;
  const group = case_number && cases ? `第 ${case_number}/${cases} 组，` : "";
  const failures = failed_cases ? `已有 ${failed_cases} 组失败，` : "";
  const activity = program ? stages[program.stage] : phases[progress.phase];
  const quantity = program?.total != null && program.completed != null
    ? ` ${program.completed.toLocaleString("zh-CN")}/${program.total.toLocaleString("zh-CN")}`
    : "";
  const duration = !quantity && elapsed_seconds != null && elapsed_seconds >= 5
    ? elapsed_seconds >= 60
      ? `${Math.floor(elapsed_seconds / 60)} 分 ${elapsed_seconds % 60} 秒`
      : `${elapsed_seconds} 秒`
    : "";
  const waiting = progress.phase === "waiting_files" || progress.phase === "queued";
  const elapsed = duration ? `，${waiting ? "已等" : "已用"} ${duration}` : "";
  return transition + group + failures + activity + quantity + elapsed;
}
