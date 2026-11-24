// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ModelPerformance } from "./ModelPerformance";
import { syntheticResultValue } from "./syntheticResult.fixture";

afterEach(cleanup);

// Synthetic saved summaries only; no posterior calculation in these tests.
const source = {
  input_id: "original-input",
  result_id: "original-content",
  artifact: "result" as const,
  pointer: "/loo",
};
const summary = {
  looic: 12.345,
  elpd_loo: -6.1725,
  p_loo: 2.2,
  observations: 5,
  draws: 600,
  seed: 123,
  posterior_approximation: "INLA_joint_configuration_posterior" as const,
  relative_efficiency: 1 as const,
  loo_version: "2.9.0",
  pareto_k_threshold: 0.64,
  bad_pareto_k_count: 0,
  nonfinite_pareto_k_count: 0,
  reliable: true,
  mcse_elpd_loo: 0.15,
  method: "psis_loo" as const,
  observation_unit: "language" as const,
  source,
};

it("reads the saved LOOIC and exact source, with language-level interpretation", () => {
  const onSource = vi.fn();
  render(
    <ModelPerformance
      value={{
        ...syntheticResultValue,
        loo: { status: "complete", result: summary },
      }}
      onSource={onSource}
    />,
  );
  expect(screen.getByText(/模型表现 · LOOIC 12.345/)).toBeTruthy();
  expect(screen.getByText(/越低越好/)).toBeTruthy();
  expect(screen.getByText("ELPD_LOO").nextElementSibling?.textContent).toBe(
    "-6.173",
  );
  expect(screen.getByText("后验抽样数").nextElementSibling?.textContent).toBe(
    "600",
  );
  expect(screen.getByText(/每语言一次 Bernoulli/)).toBeTruthy();
  expect(
    screen.queryByText(/原输入：original-input · 原结果：original-content/),
  ).toBeNull();
  expect(screen.getByText(/不表示因果效应或对未见语系的泛化能力/)).toBeTruthy();
  fireEvent.click(screen.getByText("完整 PSIS-LOO 与逐语言数值"));
  expect(onSource).toHaveBeenCalledWith(source);
});

it("flags unreliable PSIS approximation without declaring diagnostic success", () => {
  render(
    <ModelPerformance
      value={{
        ...syntheticResultValue,
        loo: {
          status: "complete",
          result: {
            ...summary,
            reliable: false,
            bad_pareto_k_count: 2,
            nonfinite_pareto_k_count: 1,
          },
        },
      }}
      onSource={vi.fn()}
    />,
  );
  expect(screen.getByRole("alert").textContent).toContain("PSIS 近似需检查");
  expect(screen.getByRole("alert").textContent).toContain("2 种语言");
  expect(screen.getByRole("alert").textContent).toContain("非有限 k：1 种语言");
  expect(screen.queryByText(/诊断通过/)).toBeNull();
});

it("shows uncomputed explicitly while retaining a legitimately computed zero", () => {
  const view = render(
    <ModelPerformance
      value={{
        ...syntheticResultValue,
        loo: { status: "uncomputed", result: null },
      }}
      onSource={vi.fn()}
    />,
  );
  expect(screen.getByText(/LOOIC 未计算/)).toBeTruthy();
  expect(screen.queryByText(/LOOIC 0/)).toBeNull();
  view.rerender(
    <ModelPerformance
      value={{
        ...syntheticResultValue,
        loo: { status: "complete", result: { ...summary, looic: 0 } },
      }}
      onSource={vi.fn()}
    />,
  );
  expect(screen.getByText(/LOOIC 0/)).toBeTruthy();
  expect(screen.queryByText(/未计算/)).toBeNull();
});
