// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { SpatialReadingLegend } from "./SpatialReadingLegend";

afterEach(cleanup);
const data = {
  variables: [
    {
      variable_id: "X",
      unit: "original_society_record",
      definition: { values: { unit: "等级" } },
    },
  ],
  descriptive: {
    basis: "society_equal",
    sample_variables: ["X"],
    conditions: [],
    variables: [
      {
        variable_id: "X",
        kind: "nominal",
        categories: Array.from({ length: 9 }, (_, i) => ({
          code: String(i),
          label: `类别${i}`,
        })),
      },
    ],
  },
} as unknown as Parameters<typeof SpatialReadingLegend>[0]["data"];

it("keeps all category colors in the same compact key", () => {
  render(<SpatialReadingLegend data={data} variableId="X" mode="value" />);
  const key = screen.getByRole("group", { name: "当前图形的颜色图例" });
  expect(within(key).getByText("类别0")).toBeTruthy();
  expect(within(key).getByText("类别8")).toBeTruthy();
  expect(within(key).getByText("未确定")).toBeTruthy();
  expect(within(key).queryByRole("button")).toBeNull();
});

it("explains the tree denominator and drops coordinate warnings after clearing a selection", () => {
  const { rerender } = render(
    <SpatialReadingLegend data={data} variableId={null} mode="availability" hasTree unlocatedSites={4} />,
  );
  expect(screen.getByText("谱系按来源记录计数。")).toBeTruthy();
  expect(screen.getByText("选区内 4 个位置缺少有效坐标。")).toBeTruthy();
  rerender(<SpatialReadingLegend data={data} variableId={null} mode="availability" />);
  expect(screen.queryByText(/谱系按|缺少有效坐标/)).toBeNull();
});

it("switches the visible key from category values to availability without retaining stale labels", () => {
  const { rerender } = render(
    <SpatialReadingLegend data={data} variableId="X" mode="value" />,
  );
  rerender(
    <SpatialReadingLegend data={data} variableId="X" mode="availability" />,
  );
  expect(screen.queryByText("类别0")).toBeNull();
  const key = screen.getByRole("list", { name: "当前可用性颜色" });
  expect(within(key).getByText("可用")).toBeTruthy();
  expect(within(key).getByText("缺失／不可用")).toBeTruthy();
});
