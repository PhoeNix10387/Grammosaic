// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import type { NativeView } from "../../shared/api/code";
import { FigureCaption, FindingComparisons, pairedBarReading } from "./FigureCaption";
import { NativeChartPreview } from "./NativeCodeView";

afterEach(cleanup);

const cell = (row_index: number, column: string) => ({
  run_id: "original", artifact_name: "regional.csv", row_index, column,
});
const group = (label: string, row: number, n: number, total: number) => ({
  label, numerator: [cell(row, "cases")], denominator: [cell(row, "eligible")],
  numerator_count: n, denominator_count: total, rate: n / total,
});
const comparison = {
  kind: "group_contrast" as const, outcome: "观察到某一形式", scope: "有材料的语言",
  focal: group("甲", 11, 1, 3), reference: group("乙", 7, 2, 7),
  difference: 1 / 21, caption: "完整计算",
};
const view: NativeView = {
  title: "同一材料的两组比较", primary: false, description: "组内每种语言只计一次。",
  chart: {
    kind: "bar", show_legend: false, x: "region", y: "value", y_label: "出现比例（%）",
    source: { run_id: "original", artifact_name: "regional.csv" }, denominator_columns: ["eligible"],
  },
  columns: ["eligible", "value", "region", "cases"], row_indices: [7, 11],
  rows: [["7", String(2 / 7 * 100), "乙", "2"], ["3", String(100 / 3), "甲", "1"]],
  resolved_key_comparisons: [comparison],
};

it("marks the weighted comparison only when the selected rows and its exact calculation agree", () => {
  const weight = (row: number, label: string, n: number, d: number, column="cases") => ({
    label, numerator:[{...cell(row,column),value:String(n)}],
    denominator:[{...cell(row,"eligible"),value:String(d)}],
    numerator_weight:String(n),denominator_weight:String(d),rate:n/d,
  });
  const matching = {...comparison, outcome:"加权结果", weighting:"按语言平分",
    focal:weight(17,"甲",1.5,4.5), reference:weight(20,"乙",1,3.5)};
  const chart: NativeView = {
    ...view,
    row_indices: [...view.row_indices,17,20], columns:[...view.columns,"alternative"],
    rows:[...view.rows.map(row => [...row,"0"]),
      ["4.5",String(100/3),"甲","1.5","1.5"], ["3.5",String(2/7*100),"乙","1","1"]],
    resolved_key_comparisons:[comparison,matching],
  };
  const show = (data: NativeView, rows=[20,17]) => <FigureCaption view={data} annotated={false} draft={false}
    selection={{runId:"local",rows}} research="r"/>;
  const {container,rerender} = render(show(chart));
  const current = () => container.querySelector('.figure-comparison[aria-current="true"]');
  expect(current()?.textContent).toContain("加权结果");
  rerender(show(chart,[11,7]));
  expect(current()?.textContent).toContain(comparison.outcome);
  rerender(show(chart,[17]));
  expect(current()).toBeNull();
  rerender(show({...chart,chart:{...chart.chart,source:{...chart.chart.source,run_id:"different"}}}));
  expect(current()).toBeNull();
  rerender(show({...chart,chart:{...chart.chart,denominator_columns:["alternative"]}}));
  expect(current()).toBeNull();
  rerender(show({...chart,rows:chart.rows.map((row,i)=>i===2 ? ["4.5","33.33","甲","1.5","1.5"] : row)}));
  expect(current()).toBeNull();
  // Matching row indices and even identical numbers do not distinguish two different outcomes.
  const other = {...matching,outcome:"另一项统计",
    focal:weight(17,"甲",1.5,4.5,"alternative"),reference:weight(20,"乙",1,3.5,"alternative")};
  rerender(show({...chart,resolved_key_comparisons:[matching,other]}));
  expect(current()).toBeNull();
});

it("only identifies an empty numerator when the recorded unweighted comparison agrees with the cells", () => {
  const zero = {...view, rows: [view.rows[0], ["3", "0", "甲", "0"]],
    resolved_key_comparisons: [{...comparison, focal: group("甲", 11, 0, 3), difference: -2 / 7}]};
  expect(pairedBarReading(zero, "host")?.emptyNumerators).toEqual(new Map([[11, 3]]));
  expect(pairedBarReading({...zero, rows: view.rows}, "host")).toBeUndefined();
  expect(pairedBarReading({...zero, resolved_key_comparisons: []}, "host")).toBeUndefined();
});

it("reads denominators from bound source rows and presents the saved difference in either layout", () => {
  const { container } = render(<NativeChartPreview draft={view} />);
  expect([...container.querySelectorAll('[data-role="bar-value"]')].map(n => n.textContent))
    .toEqual(["28.6%", "33.3%"]);
  expect([...container.querySelectorAll('[data-role="category"] tspan')].map(n => n.textContent))
    .toEqual(["乙（2/7）", "甲（1/3）"]);
  expect(container.querySelector(".figure-contrast")?.textContent).toContain("4.8 个百分点");
  expect(container.querySelector(".figure-contrast")?.textContent).toContain(comparison.outcome);
  expect(container.querySelector("figcaption")?.textContent).toContain(comparison.scope);
  expect(container.querySelector("figcaption")?.textContent).not.toContain("完整计算");
  expect(container.querySelector("svg desc")?.textContent).toContain("完整计算");
});

it("states the ordered gap without drawing interval whiskers for a comparison", () => {
  const data = {
    ...view, rows: [["7", "0", "乙", "0"], view.rows[1]],
    chart: { ...view.chart, category_labels: { 乙: "乙（0/7）" } },
    resolved_key_comparisons: [{ ...comparison, focal: group("乙", 7, 0, 7),
      reference: comparison.focal, difference: -1 / 3 }],
  };
  const { container } = render(<NativeChartPreview draft={data}/>);
  const line = screen.queryByRole("img", {name: "乙比甲低 33.3 个百分点"});
  expect(line?.querySelector("path")).toBeFalsy();
  const text = line ?? container.querySelector(".figure-contrast");
  expect(text?.textContent).toMatch(/乙.*比.*甲.*低.*33.3.*个百分点/);
  expect(container.querySelector('[data-role="category"] tspan')?.textContent).toBe("乙（0/7）");
  expect(container.querySelector('[data-role="bar-value"]')?.textContent).toBe("0.0%");
  expect(container.querySelectorAll('.figure-contrast,[data-role="bar-contrast"]')).toHaveLength(1);
});

it("never binds matching values from a different source, row, column, unit or selected outcome", () => {
  expect(pairedBarReading(view, "host")?.counts.get("甲")).toBe("1/3");
  for (const patch of [
    { source: { ...view.chart.source, run_id: "other" } },
    { source: { ...view.chart.source, artifact_name: "other.csv" } },
    { y_label: "比例" }, { y_label: "差（百分点）" },
    { denominator_columns: ["other"] }, { group: "family" },
  ]) expect(pairedBarReading({ ...view, chart: { ...view.chart, ...patch } }, "host")).toBeUndefined();
  expect(pairedBarReading({ ...view, row_indices: [7, 12] }, "host")).toBeUndefined();
  expect(pairedBarReading({ ...view, rows: [view.rows[0], ["3", "33.32", "甲", "1"]] }, "host")).toBeUndefined();
});

it("shares the calculation control only for the same scope, role and source operands", () => {
  const reading = (item: typeof comparison) => <FindingComparisons.Provider value={[item]}>
    <FigureCaption view={view} annotated={false} draft={false} />
  </FindingComparisons.Provider>;
  const { rerender } = render(reading(structuredClone(comparison)));
  expect(screen.queryByRole("button", { name: "核对计算" })).toBeNull();
  for (const other of [
    { ...comparison, scope: "另一批语言" },
    { ...comparison, reference: comparison.focal, focal: comparison.reference },
    { ...comparison, focal: { ...comparison.focal, numerator: [{ ...cell(11, "cases"), run_id: "other" }] } },
  ]) {
    rerender(reading(other));
    expect(screen.getByRole("button", { name: "核对计算" })).toBeTruthy();
  }
});
