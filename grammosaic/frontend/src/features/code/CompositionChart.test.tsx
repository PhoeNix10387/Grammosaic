// @vitest-environment jsdom
import { render, fireEvent, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { NativeView } from "../../shared/api/code";
import { CompositionChart, compositionLayout } from "./CompositionChart";
import { figureReading } from "./FigureCaption";
import { chartReading } from "./chartMeasure";

const view: NativeView = {
  title: "Renamed chart",
  primary: false,
  description: "",
  chart: {
    kind: "bar",
    source: { artifact_name: "raw.csv" },
    group: "band",
    group_order: ["Y", "X"],
    x: "case",
    y: "value",
    measure: { unit: "percent" },
    show_legend: true,
  },
  columns: ["case", "band", "value"],
  row_indices: [3, 19, 7, 11],
  rows: [
    ["b", "X", "20"],
    ["b", "Y", "80"],
    ["a", "X", "100"],
    ["a", "Y", "0"],
  ],
  group_rates: {
    partition: true,
    unit: "语言",
    scale: 100,
    cells: [
      { count: 1, total: 5 },
      { count: 4, total: 5 },
      { count: 2, total: 2 },
      { count: 0, total: 2 },
    ],
  },
};

it("keeps the chart key without repeating an explanation already in the caption", () => {
  const description = "段长表示组内比例，数字表示成员数。计数单位为语言。";
  expect(figureReading({ ...view, description }, "full")).toBe(description);
  expect(figureReading(view, "full")).toContain("每行合计为 100%");
  expect(figureReading(view, "aligned")).toContain("计数单位为 语言");
});

it("lays out the original segments in the chosen order, including a zero and a common baseline", () => {
  const layout = compositionLayout(view, 820, {})!;
  const [b1, b2, a1, a2] = layout.bands;
  expect(layout.bands.map((b) => b.index)).toEqual([19, 3, 11, 7]);
  expect(a1.left).toEqual(a1.right);
  expect(b1.left).toEqual(layout.left);
  expect(b1.right).toEqual(b2.left);
  expect(b2.right).toEqual(a2.right);
  const aligned = compositionLayout(view, 820, { group: "X" })!;
  expect(aligned.bands.map((b) => b.left)).toEqual([layout.left, layout.left]);
  expect(aligned.bands.map((b) => b.index)).toEqual([3, 7]);
  expect(compositionLayout(view, 700, { raw: true })).toBeUndefined();
  const change = vi.fn(),
    toggle = vi.fn();
  render(
    <svg>
      <CompositionChart
        layout={layout}
        selected={new Set(["first"])}
        selections={new Map([[19, new Set(["first"])]])}
        change={change}
        toggle={toggle}
        emphasis={new Set()}
      />
    </svg>,
  );
  const mark = screen.getByRole("button", { name: /4\/5/ });
  expect(mark.getAttribute("aria-pressed")).toBe("true");
  fireEvent.keyDown(mark, { key: " ", shiftKey: true });
  expect(toggle).toHaveBeenCalledWith(["first"], true);
  fireEvent.click(screen.getByRole("button", { name: "X" }));
  expect(change).toHaveBeenCalledWith({ group: "X" });
});

it("reads units and precision independently of display labels and preserves rare outcomes", () => {
  const read = chartReading({
    ...view.chart,
    y: "z",
    y_label: "幅度",
    measure: { unit: "percentage_points", decimals: 2 },
  });
  expect(read.title).toBe("幅度（百分点）");
  expect(read.read(23.45191)).toBe("23.45");
  expect(read.read(-0.000014)).not.toEqual("-0.00");
  expect(chartReading({ ...view.chart, y_label: "新标题" }).mark(18.905)).toBe(
    "18.9%",
  );
  expect(
    chartReading({ ...view.chart, measure: { unit: "fraction" } }).mark(0.9),
  ).toBe("0.9");
});

it("keeps tenths of percentage points readable on a fractional bar axis", () => {
  const chart = { ...view.chart, measure: { unit: "fraction" as const, decimals: 1 } };
  const bar = chartReading(chart);
  expect(bar.mark(442 / 473)).toBe("0.934");
  expect(bar.mark(54 / 444)).toBe("0.122");
  expect(bar.mark(0.99999)).toBe("<1");
  expect(bar.mark(0.00001)).not.toBe("0");
  expect(chartReading({ ...chart, measure: { unit: "fraction", decimals: 4 } })
    .mark(442 / 473)).toBe("0.9345");
  expect(chartReading({ ...chart, measure: { unit: "value", decimals: 1 } })
    .mark(442 / 473)).toBe("0.9");
});

it("uses percentage points only for a specified subtraction of two contribution groups", () => {
  const contributions = {
    artifact_name: "members.csv", scenario: "case", key: "id", label: "name",
    group: "band", groups: { X: "甲", Y: "乙" }, category: "value", target: "yes",
    scale: "percent" as const,
  };
  const chart = { ...view.chart, measure: null, contributions };
  expect(chartReading(chart).title).toBe("value（%）");
  expect(chartReading(chart).mark(75)).toBe("75.0%");
  const delta = chartReading({ ...chart, group: null, contributions: { ...contributions, focal: "Y" } });
  expect(delta.title).toBe("乙 − 甲　value（百分点）");
  expect(delta.mark(-25)).toBe("-25.0");
  const fraction = chartReading({ ...chart, contributions: { ...contributions, scale: "fraction" } });
  expect(fraction.mark(0.99999)).toBe("<1");
});
