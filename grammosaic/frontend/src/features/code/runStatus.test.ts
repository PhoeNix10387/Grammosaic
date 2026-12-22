import { describe, expect, it } from "vitest";
import { calculationProgress, calculationState } from "./runStatus";

describe("calculation feedback", () => {
  it("distinguishes waiting for a result and waiting for execution capacity", () => {
    expect(calculationProgress({ status: "queued", progress: { phase: "waiting_files" } }))
      .toBe("等待前序计算结果");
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
});
