import type { CodeRun } from "../../shared/api/code";

export const runStatus: Record<CodeRun["status"], string> = {
  queued: "等待计算",
  running: "运行中",
  succeeded: "已完成",
  failed: "失败",
  stopped: "已停止",
  timed_out: "已超时",
};
