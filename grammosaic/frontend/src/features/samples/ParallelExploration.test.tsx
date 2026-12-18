// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ExplorationResult } from "../../shared/api/workspace";
import { ExplorationDescription } from "./ExplorationDescription";
import { GroupCoverageView } from "./GroupCoverageView";

afterEach(cleanup);
type Summary = ExplorationResult["descriptive"];
const columns = ["material:original", "material:alternative"];
const names = (id: string) =>
  id === columns[0] ? "原解释" : id === columns[1] ? "另一个解释" : id;
const summary = {
  basis: "language_equal",
  candidate_unit: "original_language",
  missing_pattern_unit: "original_language",
  candidate_units: 2,
  common_units: 1,
  language_count: 1,
  society_count: 0,
  contribution_count: 1,
  total_weight: 1,
  sample_variables: ["source:Y", "source:Y"],
  sample_column_ids: columns,
  variables: columns.map((column_id) => ({
    variable_id: "source:Y",
    column_id,
    kind: "continuous",
    valid_units: 1,
    excluded_units: 1,
    weight: 1,
    categories: [],
    numeric: { minimum: 1, maximum: 4, mean: 2, median: 2, q25: 1, q75: 3 },
  })),
  sample_sites: [
    { object_keys: ["source:original-object"], common_usable: true },
  ],
  missing_patterns: [{ reasons: { [columns[1]]: "unknown" }, units: 1 }],
  conditions: [],
} as unknown as Summary;

it("reads numeric pair values by material columns and selects the original object once", () => {
  const onObjectSelection = vi.fn();
  render(
    <ExplorationDescription
      value={
        {
          ...summary,
          pair: {
            kind: "continuous_continuous",
            variables: ["source:Y", "source:Y"],
            column_ids: columns,
            points: [
              {
                values: { [columns[0]]: 1, [columns[1]]: 4 },
                object_keys: {
                  [columns[0]]: "source:original-object",
                  [columns[1]]: "source:original-object",
                },
                weight: 1,
              },
            ],
          },
        } as Summary
      }
      name={names}
      onObjectSelection={onObjectSelection}
    />,
  );
  const plot = screen.getByRole("group", { name: "连续变量散点图" });
  expect(plot.textContent).toContain("原解释 1；另一个解释 4");
  fireEvent.click(within(plot).getByRole("button"));
  expect(onObjectSelection).toHaveBeenCalledWith(["source:original-object"]);
});

it("shows parallel missing columns and preserves exact reason keys", () => {
  const onPatternSelection = vi.fn();
  render(
    <ExplorationDescription
      value={summary}
      name={names}
      mode="missing"
      onPatternSelection={onPatternSelection}
    />,
  );
  const table = screen.getByRole("table", { name: "联合完整性组合" });
  expect(
    within(table).getByRole("columnheader", { name: "原解释" }),
  ).toBeTruthy();
  expect(
    within(table).getByRole("columnheader", { name: "另一个解释" }),
  ).toBeTruthy();
  expect(table.textContent).not.toContain("source:Y");
  fireEvent.click(within(table).getByRole("button", { name: /^来源标为未知，/ }));
  expect(onPatternSelection).toHaveBeenCalledWith({ [columns[1]]: "unknown" });
});

it("restores and emits exact coverage columns with source provenance", () => {
  const onSelection = vi.fn();
  const cell = (column_id: string | null) => ({
    column_id,
    variable_id: column_id ? "source:Y" : null,
    usable_count: 1,
    unavailable_count: 0,
    unresolved_count: 0,
    excluded_by_selection_count: 0,
    usable_site_indices: [0],
    unavailable_site_indices: [],
    unresolved_site_indices: [],
  });
  const selectedCoverage = {
    dimension: "family" as const,
    group_key: "family",
    column_id: columns[1],
    variable_id: "source:Y",
    status: "usable" as const,
  };
  render(
    <GroupCoverageView
      value={
        {
          ...summary,
          grouped_coverage: [
            {
              dimension: "family",
              unit: "language",
              rows: [
                {
                  key: "family",
                  label: "语系",
                  candidate_count: 1,
                  common_count: 1,
                  candidate_site_indices: [0],
                  cells: [...columns.map(cell), cell(null)],
                },
              ],
            },
          ],
        } as Summary
      }
      name={names}
      selectedCoverage={selectedCoverage}
      onSelection={onSelection}
    />,
  );
  const alternative = screen.getByRole("button", {
    name: "语系 · 另一个解释：可用 1 / 1",
  });
  expect(alternative.getAttribute("aria-pressed")).toBe("true");
  expect(
    screen
      .getByRole("button", { name: "语系 · 原解释：可用 1 / 1" })
      .getAttribute("aria-pressed"),
  ).toBe("false");
  fireEvent.click(alternative);
  expect(onSelection).toHaveBeenLastCalledWith(
    ["source:original-object"],
    selectedCoverage,
  );
});
