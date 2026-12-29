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

type Reading = Pick<CodeRunSummary, "status" | "progress" | "case_results">;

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

export function calculationState(run: Reading) {
  const completed = run.case_results?.filter((c) => c.status === "succeeded").length;
  if (run.status === "failed" && completed)
    return `已完成 ${completed} 组，共 ${run.case_results?.length} 组`;
  return runStatus[run.status];
}

export function calculationProgress(run: Reading) {
  const progress = run.progress;
  if (!progress)
    return run.status === "queued" ? runStatus.queued : "正在计算";
  const phase = {
    preparing: "正在准备输入",
    waiting_files: "等待前序计算结果",
    queued: runStatus.queued,
    environment: "正在准备计算环境",
    running: "正在计算",
    registering: "正在核对并登记结果",
  }[progress.phase];
  const { program, case_number, cases, elapsed_seconds, failed_cases } = progress;
  const group = case_number && cases ? `第 ${case_number}/${cases} 组，` : "";
  const failures = failed_cases ? `已有 ${failed_cases} 组失败，` : "";
  const activity = program ? stages[program.stage] : phase;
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
  return group + failures + activity + quantity + elapsed;
}
