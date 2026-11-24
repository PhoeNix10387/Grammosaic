// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "../../shared/api/generated";
import {
  PredictiveCheckDetail,
  PredictiveCheckList,
  PredictiveCurve,
} from "./PredictiveStatistics";
afterEach(cleanup);
type Check = components["schemas"]["PredictiveCheck"];
const check: Check = {
  check_id: "category_contrast:x:0:1",
  kind: "category_contrast",
  status: "available",
  label: "A − B",
  variable_id: "x",
  unit: "rate_difference",
  definition: "A minus B with shared Y",
  statistic: {
    draws: [-0.08, 0.2],
    median: 0.05,
    interval: [-0.08, 0.2],
    interval50: [-0.01, 0.11],
    interval_probability: 0.95,
    observed: 0.2,
  },
  support: {
    category_a_index: 0,
    category_b_index: 1,
    category_a_label: "A",
    category_b_label: "B",
    observed_minus_median: 0.15,
  },
};
it("places the original direction in column A, row B without inventing a reverse check", () => {
  const select = vi.fn();
  render(<PredictiveCheckList checks={[check]} onSelect={select} />);
  const table = screen.getByRole("table", { name: /列类别 − 行类别/ });
  const scroll = screen.getByRole("region", {
    name: "浏览完整类别预测偏离矩阵",
  });
  expect(scroll.tabIndex).toBe(0);
  expect(scroll.contains(table)).toBe(true);
  const [headers, rowA, rowB] = within(table).getAllByRole("row");
  expect(within(headers).getAllByRole("columnheader")[1].textContent).toBe("A");
  expect(within(rowB).getByRole("rowheader").textContent).toBe("B");
  const columnA = within(rowB).getAllByRole("cell")[0];
  const button = within(columnA).getByRole("button", { name: "A − B" });
  expect(button.textContent).toBe("15 百分点");
  expect(within(rowA).queryByRole("button")).toBeNull();
  fireEvent.click(button);
  expect(select).toHaveBeenCalledWith(check);
});
it("keeps directional differences and both saved predictive intervals visible", () => {
  render(<PredictiveCheckDetail check={check} />);
  expect(screen.getByRole("img").getAttribute("aria-label")).toContain(
    "50%预测区间 -1 百分点 至 11 百分点",
  );
  expect(screen.getByRole("img").getAttribute("aria-label")).toContain(
    "观察20 百分点；预测中位数 5 百分点；95%预测区间 -8 百分点 至 20 百分点",
  );
});
it("reports unavailable structure explicitly and never draws fabricated bins", () => {
  const unavailable = {
    ...check,
    kind: "spatial_disagreement" as const,
    status: "unavailable" as const,
    statistic: null,
    unavailable_reason: "No frozen coordinates",
  };
  render(
    <>
      <PredictiveCheckDetail check={unavailable} />
      <PredictiveCurve checks={[unavailable]} onSelect={vi.fn()} />
    </>,
  );
  expect(screen.getByRole("status").textContent).toContain(
    "No frozen coordinates",
  );
  expect(screen.queryByRole("group", { name: /沿保存区间/ })).toBeNull();
});
it("preserves saved bin order and exact bin selection", () => {
  const select = vi.fn();
  const bins = [0, 1].map((i) => ({
    ...check,
    check_id: `continuous_bin:x:${i}`,
    kind: "continuous_bin" as const,
    unit: "event_fraction" as const,
    variable_id: "x",
    label: `bin ${i}`,
    support: { lower: i + 0.12345678, upper: i + 1.9876543, unit: "km" },
  }));
  render(
    <PredictiveCurve
      checks={bins}
      selected={bins[1].check_id}
      onSelect={select}
    />,
  );
  const chart = screen.getByRole("group", { name: /沿保存区间/ });
  const marks = within(chart).getAllByRole("button");
  expect(marks.map((mark) => mark.querySelector("text")?.textContent)).toEqual([
    "1",
    "2",
  ]);
  const second = within(chart).getByRole("button", {
    name: "查看 x 观察范围事件率 · 1.123–2.988 km",
  });
  expect(second.getAttribute("aria-pressed")).toBe("true");
  fireEvent.keyDown(second, {
    key: "Enter",
  });
  expect(select).toHaveBeenCalledWith(bins[1]);
});
it("shows the selected bin without substituting its median for a missing observation", () => {
  const bin: Check = {
    ...check,
    check_id: "continuous_bin:x:0",
    kind: "continuous_bin",
    unit: "event_fraction",
    statistic: { ...check.statistic!, observed: null },
  };
  render(
    <PredictiveCurve
      checks={[bin]}
      selected={bin.check_id}
      onSelect={vi.fn()}
    />,
  );
  const mark = screen.getByRole("button", { name: "查看 x 观察范围事件率" });
  expect(mark.getAttribute("aria-pressed")).toBe("true");
  expect(mark.querySelector("circle")).toBeTruthy();
  expect(mark.querySelector(".predictive-curve-observed")).toBeNull();
  const chart = screen.getByRole("group", { name: /沿保存区间/ });
  expect(chart.querySelector("polygon")).toBeNull();
  expect(screen.getByRole("list", { name: "预测检查图例" }).querySelector(".predictive-key-interval50")).toBeTruthy();
});

it("leaves a gap in the observed line when a saved bin has no observation", () => {
  const bins = [0.1, 0.2, null, 0.8].map((observed, index): Check => ({
    ...check,
    check_id: `continuous_bin:x:${index}`,
    kind: "continuous_bin",
    unit: "event_fraction",
    statistic: { ...check.statistic!, observed },
  }));
  render(<PredictiveCurve checks={bins} onSelect={vi.fn()} />);
  const chart = screen.getByRole("group", { name: /沿保存区间/ });
  const observedLine = chart.querySelector(
    'path[stroke="var(--ppc-observed)"]',
  );
  expect(observedLine?.getAttribute("d")?.match(/[ML]/g)).toEqual(["M", "L", "M"]);
  expect(chart.querySelectorAll(".predictive-curve-observed")).toHaveLength(3);
  expect(chart.querySelectorAll("circle")).toHaveLength(4);
});
