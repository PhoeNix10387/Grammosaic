// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { RelationshipResult } from "../../shared/api/relationships";
import { ContinuousProbabilityExplorer } from "./ContinuousProbabilityExplorer";

type Saved = RelationshipResult["value"];
const posterior = (median: number) => ({
  mean: median,
  sd: 0.01,
  median,
  q025: median - 0.02,
  q975: median + 0.02,
});
// Synthetic saved summaries, deliberately distinct difference from endpoint subtraction.
const curve = {
  variable_id: "x",
  unit: "km",
  observed_min: 10,
  observed_max: 90,
  q25: 30,
  q75: 70,
  points: [
    { value: 10, posterior: posterior(0.2) },
    { value: 90, posterior: posterior(0.4) },
  ],
  difference: posterior(0.17),
  difference_reason: null,
};
const saved = (item = curve) =>
  ({
    result_id: "result",
    input: {
      input_id: "input", sample: { languages: 5 },
      measurements: [{ variable_id: "x", name: "Distance to coast" }],
    },
    category_probabilities: {
      status: "complete",
      result: { input_id: "input", result_id: "result", continuous: [item] },
    },
  }) as unknown as Saved;
afterEach(cleanup);
afterEach(() => vi.unstubAllGlobals());
it("draws saved grid and interval band on original units and uses saved difference", () => {
  const view = render(
    <ContinuousProbabilityExplorer value={saved()} variable="x" />,
  );
  expect(screen.getByRole("heading", { name: "Distance to coast · 预测概率" })).toBeTruthy();
  expect(
    screen
      .getByRole("img", { name: /原单位连续概率曲线/ })
      .getAttribute("aria-label"),
  ).toContain("10 至 90 km");
  expect(view.container.querySelector("polyline")!.getAttribute("points")).toBe(
    "100,184 540,148",
  );
  expect(
    view.container.querySelector("polygon")!.getAttribute("points")!.split(" "),
  ).toHaveLength(4);
  const difference = screen.getByRole("status", { name: "Q25 至 Q75 概率差" });
  expect(within(difference).getByText("目标").closest("dl")!.textContent).toBe(
    "目标Q7570 km",
  );
  expect(within(difference).getByText("参照").closest("dl")!.textContent).toBe(
    "参照Q2530 km",
  );
  expect(difference.textContent).toContain("[15, 19] 个百分点");
  expect(
    screen.getByRole("img", {
      name: "Q25 至 Q75 概率差 17 个百分点，95% 等尾区间 15 个百分点 至 19 个百分点",
    }),
  ).toBeTruthy();
  expect(screen.getByText("30 km")).toBeTruthy();
  expect(screen.getByText("70 km")).toBeTruthy();
  const readAll = screen.getByRole("button", { name: "参照与数值" });
  expect(readAll.closest("p")?.textContent).toContain("95% 等尾后验区间");
  expect(readAll.getAttribute("aria-haspopup")).toBe("dialog");
});
it("shows coincident quantile reason without inventing a zero contrast", () => {
  render(
    <ContinuousProbabilityExplorer
      value={saved({
        ...curve,
        q25: 30,
        q75: 30,
        difference: null,
        difference_reason: "两端分位点相同",
      } as unknown as typeof curve)}
      variable="x"
    />,
  );
  expect(screen.getByRole("status").textContent).toContain("两端分位点相同");
  expect(screen.queryByText(/^0 个百分点$/)).toBeNull();
});
it.each(["input", "result"])("rejects mismatched %s identity", (identity) => {
  const value = saved();
  if (identity === "input") value.input.input_id = "other";
  else value.result_id = "other";
  render(<ContinuousProbabilityExplorer value={value} variable="x" />);
  expect(screen.getByRole("alert").textContent).toContain("身份不一致");
  expect(screen.queryByRole("img")).toBeNull();
});
it("keeps absent continuous output explicit", () => {
  render(<ContinuousProbabilityExplorer value={saved()} variable="missing" />);
  expect(screen.getByText(/此项测量尚无已保存的概率曲线/)).toBeTruthy();
  expect(screen.queryByRole("img")).toBeNull();
});

it("observes a curve that appears after changing X and keeps its long unit outside the SVG", () => {
  const observe = vi.fn();
  vi.stubGlobal(
    "ResizeObserver",
    class ResizeObserverStub {
      observe = observe;
      disconnect() {}
    },
  );
  const unit = "长原单位名称".repeat(12);
  const value = saved({ ...curve, unit });
  const { rerender } = render(
    <ContinuousProbabilityExplorer value={value} variable="missing" />,
  );
  expect(observe).not.toHaveBeenCalled();
  rerender(<ContinuousProbabilityExplorer value={value} variable="x" />);
  const chart = screen.getByRole("img", { name: /原单位连续概率曲线/ });
  expect(observe.mock.calls[0]?.[0] === chart).toBe(true);
  expect(chart.contains(screen.getByText(`X · ${unit}`))).toBe(false);
});

it("shows the frozen groups where a selected endpoint extrapolates", () => {
  const value = saved();
  const total = {
    languages: 5,
    observations: 6,
    weight_sum: 5,
    observed_min: 10,
    observed_max: 90,
    q25_in_range: true,
    q75_in_range: true,
  };
  value.category_probabilities!.result!.continuous[0].contrast_support = {
    q25: 30,
    q75: 70,
    observation_unit: "society_contribution",
    total,
    by_family: { f: { ...total, observed_max: 40, q75_in_range: false } },
    by_society_area: {},
    note: "组内观察范围不能保证联合支持。",
  };
  render(<ContinuousProbabilityExplorer value={value} variable="x" />);
  const difference = screen.getByRole("status", { name: "Q25 至 Q75 概率差" });
  const card = difference.closest(".continuous-difference-card") as HTMLElement;
  expect(within(card).getByText(/5 种语言 · 6 条社会贡献 · 权重和 5/)).toBeTruthy();
  expect(within(card).getByText(/1 个分组至少一端在组内范围外/)).toBeTruthy();
  const summary = within(card).getByText("Q25 与 Q75 的观察支持");
  summary.closest("details")!.open = true;
  expect(screen.getByText("组内观察范围不能保证联合支持。")).toBeTruthy();
  expect(
    screen.getByRole("row", { name: /语系 · f 5 6 5 10 至 40 范围内 范围外/ }),
  ).toBeTruthy();
});

it("reads two distinct controlled probability estimands and their own increments", () => {
  const value = saved();
  value.category_probabilities!.result!.continuous = [
    {
      ...curve,
      estimand: "within_family",
      fixed_conditions: "Frozen family means",
      reference_language_keys: ["L1"],
      support: {},
    },
    {
      ...curve,
      estimand: "between_family",
      fixed_conditions: "Frozen within deviations",
      reference_language_keys: ["L1"],
      support: {},
      q25: 40,
      q75: 60,
      difference: posterior(-0.45),
    },
  ];
  render(<ContinuousProbabilityExplorer value={value} variable="x" />);
  expect(screen.getByText(/Frozen family means/)).toBeTruthy();
  expect(screen.getByText("+50")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("概率估计对象"), {
    target: { value: "between_family" },
  });
  expect(screen.getByText(/Frozen within deviations/)).toBeTruthy();
  expect(screen.getByText("40 km")).toBeTruthy();
  expect(screen.getByText(/两层增量不同/)).toBeTruthy();
  expect(screen.getByText("+50")).toBeTruthy();
});
