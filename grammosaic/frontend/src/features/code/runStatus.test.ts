import { describe, expect, it } from "vitest";
import { calculationProgress, calculationRecovery, calculationState } from "./runStatus";

describe("calculation feedback", () => {
  it("keeps failed groups visible while the next calculation continues", () => {
    expect(calculationProgress({
      status: "running", progress: {
        phase: "running", case_number: 4, cases: 11, failed_cases: 3, elapsed_seconds: 62,
      },
    })).toBe("第 4/11 组，已有 3 组失败，正在计算，已用 1 分 2 秒");
  });
  it("distinguishes waiting for a result and waiting for execution capacity", () => {
    expect(calculationState({ status: "queued", progress: { phase: "waiting_files" } }))
      .toBe("等待前序计算结果");
    expect(calculationState({ status: "queued", progress: { phase: "environment" } }))
      .toBe("正在准备计算环境");
    expect(calculationProgress({ status: "queued", progress: { phase: "waiting_files" } }))
      .toBe("等待前序计算结果");
    expect(calculationProgress({
      status: "queued", progress: { phase: "waiting_files", elapsed_seconds: 1063 },
    })).toBe("等待前序计算结果，已等 17 分 43 秒");
    expect(calculationProgress({ status: "queued", progress: { phase: "queued" } }))
      .toBe("计算排队中");
    expect(calculationProgress({ status: "running", progress: { phase: "registering" } }))
      .toBe("正在核对并登记结果");
  });
  it("shows actual counts only when supplied and never extrapolates an end time", () => {
    expect(calculationProgress({
      status: "running", progress: {
        phase: "running", case_number: 2, cases: 3, elapsed_seconds: 49,
        program: { stage: "sample", completed: 1081, total: 4000 },
      },
    })).toBe("第 2/3 组，模型抽样（含预热） 1,081/4,000");
    expect(calculationProgress({
      status: "running", progress: { phase: "running", elapsed_seconds: 132 },
    })).toBe("正在计算，已用 2 分 12 秒");
  });
  it("makes partial delivery distinct from both failure and success", () => {
    expect(calculationState({
      status: "failed", case_results: [{ key: "sample", status: "succeeded" }, { key: "alt", status: "failed" }],
    })).toBe("已完成 1 组，共 2 组");
  });
  it("separates a handoff, a surviving process and registration of an earlier exit", () => {
    const ongoing = {
      status: "running", background: true, auto_background: true,
      progress: { phase: "running", program: { stage: "fit" } },
    } as const;
    expect(calculationProgress(ongoing)).toBe("已转入后台，拟合模型");
    expect(calculationProgress({ ...ongoing, recovery_state: "reconnected" }))
      .toBe("已接回原计算，拟合模型");
    expect(calculationProgress({ ...ongoing, dependency_ids: ["earlier"] })).toBe("拟合模型");
    expect(calculationProgress({ ...ongoing, progress: { phase: "registering" } }))
      .toBe("正在核对并登记结果");
    expect(calculationRecovery({ status: "succeeded", recovery_state: "completed_offline" }))
      .toContain("没有重新计算");
  });
  it("distinguishes an interrupted calculation from a deliberate stop", () => {
    expect(calculationState({ status: "stopped" })).toBe("已停止");
    expect(calculationState({ status: "stopped", interrupted_at: "running",
      recovery_state: "rerun_required" })).toBe("中断，无法直接接续");
    expect(calculationRecovery({ status: "stopped", interrupted_at: "queued",
      recovery_state: "rerun_required" })).toContain("程序尚未启动");
  });
});
