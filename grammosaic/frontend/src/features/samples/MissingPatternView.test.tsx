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
import { MissingPatternView } from "./MissingPatternView";

type Summary = NonNullable<ExplorationResult["descriptive"]>;
const summary: Summary = {
  variables: [],
  sample_variables: ["Y", "X1", "X2"],
  basis: "language_equal",
  candidate_unit: "original_language",
  missing_pattern_unit: "original_language",
  candidate_units: 12,
  common_units: 4,
  common_member_keys: [],
  language_count: 4,
  society_count: 0,
  contribution_count: 4,
  total_weight: 4,
  missing_patterns: [
    { reasons: { X1: "unknown" }, units: 5 },
    { reasons: { X1: "unknown", X2: "missing" }, units: 3 },
  ],
};
const labels = {
  name: (id: string) => id,
  recordUnit: () => "原记录",
  unitLabel: (unit: string) =>
    ({
      original_language: "语言",
      original_society: "社会记录",
      fixed_link_or_unlinked_original: "固定连接与未配对原记录",
    })[unit] ?? unit,
};
const barWidths = (element: HTMLElement) =>
  [
    ...element.querySelectorAll<HTMLElement>(".missing-frequency-track > span"),
  ].map((bar) => parseFloat(bar.style.width));

afterEach(cleanup);

it("compares the recorded candidate and common counts and shows the exact joint combinations", () => {
  const onPatternSelection = vi.fn();
  render(
    <MissingPatternView
      value={summary}
      {...labels}
      onPatternSelection={onPatternSelection}
    />,
  );
  const overview = screen.getByRole("region", { name: "共同样本概览" });
  expect(within(overview).getByText("未纳入 8")).toBeTruthy();
  expect(barWidths(overview)[0]).toBeCloseTo((4 / 12) * 100);
  expect(screen.queryByText(/查看完整变量名称/)).toBeNull();
  const matrix = screen.getByRole("table", { name: "联合完整性组合" });
  expect(barWidths(matrix)[0]).toBeCloseTo((5 / 12) * 100);
  expect(barWidths(matrix)[1]).toBe(25);
  fireEvent.click(within(matrix).getByRole("button", { name: /^2 项不可用，X1/ }));
  expect(screen.getByLabelText("所选组合详情").closest("tr")?.previousElementSibling)
    .toBe(within(matrix).getByRole("button", { name: /^2 项不可用，X1/ }).closest("tr"));
  expect(onPatternSelection).toHaveBeenCalledWith({
    X1: "unknown",
    X2: "missing",
  });
  expect(screen.getByLabelText("所选组合详情").textContent).toContain(
    "X1：来源标为未知X2：缺失",
  );
});

it("shows paired support separately and keeps different combination units on their own scale", () => {
  render(
    <MissingPatternView
      value={{
        ...summary,
        basis: "language_equal_paired",
        candidate_unit: "fixed_link_or_unlinked_original",
        missing_pattern_unit: "original_society",
        language_count: 2,
        society_count: 4,
        total_weight: 2,
      }}
      {...labels}
    />,
  );
  const overview = screen.getByRole("region", { name: "共同样本概览" });
  expect(overview.textContent).toContain("2 个语言侧对象，4 个社会");
  expect(overview.textContent).not.toContain("12");
  expect(barWidths(overview)).toEqual([]);
  expect(screen.getByText("2 种（社会记录）")).toBeTruthy();
  const matrix = screen.getByRole("table", { name: "联合完整性组合" });
  expect(barWidths(matrix)).toEqual([100, 60]);
  expect(within(matrix).getByText("固定连接与未配对原记录")).toBeTruthy();
});

it("reopens a selected combination beyond the first page and keeps its detail while browsing", () => {
  const onCommonSelection = vi.fn();
  render(
    <MissingPatternView
      value={{
        ...summary,
        candidate_units: 32,
        missing_patterns: Array.from({ length: 7 }, (_, i) => ({
          reasons: { X1: `reason-${i}` },
          units: 7 - i,
        })),
      }}
      {...labels}
      selectedPattern={{ X1: "reason-6" }}
      onCommonSelection={onCommonSelection}
    />,
  );
  expect(
    screen.getByRole("button", { name: /^reason-6，/, pressed: true }),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "缺失组合分页上一页" }));
  expect(screen.getByRole("button", { name: /^reason-0，/ })).toBeTruthy();
  expect(screen.getByLabelText("所选组合详情").closest("tr")).toBeNull();
  expect(screen.getByLabelText("所选组合详情").textContent).toContain(
    "X1：reason-6",
  );
  fireEvent.click(screen.getByRole("button", { name: "全部有效" }));
  expect(onCommonSelection).toHaveBeenCalledOnce();
});

it("opens the recorded breakdown for the clicked frequency and counts shared causes once", () => {
  const reasons = { A: "transform_undefined", B: "transform_undefined" };
  render(
    <MissingPatternView
      {...labels}
      value={{
        ...summary,
        missing_patterns: [
          {
            reasons,
            units: 3,
            additional_exclusions: { A: { outside_category_selection: 1 } },
            cause_groups: [
              { reasons: { A: "未匹配", B: "未匹配" }, units: 2 },
              { reasons: { A: "空白", B: "空白" }, units: 1 },
            ],
          },
        ],
      }}
    />,
  );
  expect(screen.queryByText("未匹配")).toBeNull();
  fireEvent.click(
    within(screen.getByRole("table")).getByText("3", { selector: "strong" }),
  );
  const detail = screen.getByLabelText("所选组合详情");
  expect(within(detail).getByLabelText("重叠的排除原因").textContent).toContain("未纳入（1");
  expect(
    within(detail).getByText("未匹配").nextElementSibling?.textContent,
  ).toBe("2");
  expect(within(detail).getByText("空白").nextElementSibling?.textContent).toBe(
    "1",
  );
  fireEvent.click(screen.getByRole("button", { name: "全部有效" }));
  expect(screen.queryByText("未匹配")).toBeNull();
});

it("counts unavailable links in their source populations without treating them as pairs", () => {
  const links = { __link__: "no_eligible_candidate" };
  const site = (language_key: string | null, society_key: string | null, reasons: Record<string, string>) => ({
    language_key, society_key, reasons, object_keys: [society_key ?? language_key!],
    common_usable: !Object.keys(reasons).length, name: "member",
    complete_societies: null, weight: null, latitude: null, longitude: null,
  });
  render(<MissingPatternView {...labels} value={{
    ...summary, basis: "language_equal_paired", candidate_units: 4, common_units: 1,
    pair_coverage: { pairs: 2, paired_languages: 2, unpaired_languages: 1, unpaired_societies: 1 },
    candidate_unit: "fixed_link_or_unlinked_original",
    missing_pattern_unit: "fixed_link_or_unlinked_original",
    missing_patterns: [
      {reasons: {__link__: "no_fixed_pair"}, units: 1},
      {reasons: links, units: 1},
      {reasons: {X1: "no_observation"}, units: 1},
    ],
    sample_sites: [
      site("a","z",{}), site("b","q",{X1:"no_observation"}),
      site("c",null,{__link__:"no_fixed_pair"}),
      site("outside","r",links),
    ],
  }}/>);
  const overview = screen.getByRole("region", { name: "共同样本概览" });
  expect(overview.textContent).toContain("1 / 2 对实际配对");
  expect(overview.textContent).toContain("1 个语言侧对象、1 个社会未配对");
  expect(screen.getByRole("button", {name: /^语言未配对，/}).closest("tr")?.textContent).toContain("个语言侧对象");
  expect(screen.getByRole("button", {name: /^社会未配对，/}).closest("tr")?.textContent).toContain("个社会");
  expect(barWidths(overview)).toEqual([50]);
});
