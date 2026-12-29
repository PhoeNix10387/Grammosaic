// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import type { ExplorationResult } from "../../shared/api/workspace";
import { ExplorationDescription } from "./ExplorationDescription";
beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
afterEach(cleanup);
const summary = {
  variables: [
    {
      variable_id: "grambank:Y",
      kind: "nominal",
      valid_units: 2,
      excluded_units: 1,
      weight: 2,
      categories: [{ code: "a", label: "A", weight: 2, proportion: 1 }],
      exclusion_reasons: { missing: 1 },
    },
    {
      variable_id: "dplace:X",
      kind: "continuous",
      valid_units: 3,
      excluded_units: 0,
      weight: 3,
      categories: [],
      numeric: {
        minimum: 1,
        q25: 1,
        median: 2,
        q75: 3,
        maximum: 3,
        mean: 2,
        standard_deviation: 1,
      },
      histogram: [{ lower: 1, upper: 3, weight: 3 }],
    },
  ],
  sample_variables: ["grambank:Y", "dplace:X"],
  basis: "language_equal_paired",
  candidate_unit: "fixed_link_or_unlinked_original",
  missing_pattern_unit: "fixed_link_or_unlinked_original",
  candidate_units: 4,
  common_units: 2,
  language_count: 1,
  society_count: 2,
  contribution_count: 2,
  total_weight: 1,
  missing_patterns: [{ reasons: { "grambank:Y": "missing" }, units: 1 }],
  area_composition: [
    { area: "Africa", units: 2, weight: 1 },
    { area: null, units: 1, weight: 0.5 },
  ],
  conditions: [],
  pair: {
    variables: ["grambank:Y", "dplace:X"],
    kind: "category_continuous",
    groups: [
      {
        category: "a",
        distribution: {
          variable_id: "dplace:X",
          kind: "continuous",
          valid_units: 2,
          excluded_units: 0,
          weight: 1,
          numeric: {
            minimum: 1,
            q25: 1,
            median: 2,
            q75: 3,
            maximum: 3,
            mean: 2,
            standard_deviation: 1,
          },
        },
      },
    ],
    points: [],
  },
} as unknown as NonNullable<ExplorationResult["descriptive"]>;
it("opens formation for a single selected sample column and preserves the larger shared sample", () => {
  const open = vi.fn();
  const value = {
    ...summary,
    sample_ref: "sample:frozen",
    variables: summary.variables.slice(0, 1),
    sample_column_ids: ["grambank:Y"],
    pair: null,
    basis: "language_equal" as const,
  };
  const { rerender } = render(<ExplorationDescription value={value} name={(id) => id} onOpenSample={open} />);
  fireEvent.click(screen.getByRole("button", { name: "样本形成" }));
  expect(open).toHaveBeenCalledOnce();

  rerender(<ExplorationDescription value={{ ...value, sample_column_ids: summary.sample_variables }} name={(id) => id} onOpenSample={open} />);
  expect(screen.queryByRole("button", { name: "样本形成" })).toBeNull();
});
it("distinguishes paired weights and original distributions and renders grouped summaries", () => {
  render(<ExplorationDescription value={summary} name={(id) => id} />);
  expect(screen.getByRole("group", {name:"本次配对"}).textContent).toContain("1 个语言侧对象，2 个社会");
  expect(screen.queryByText(/总权重/)).toBeNull();
  expect(screen.queryByRole("button", { name: "放大描述性分析" })).toBeNull();
  expect(screen.queryByRole("button", { name: "缺失组合" })).toBeNull();
  expect(
    screen.getByRole("option", { name: "所选两变量的联合分布" }),
  ).toBeTruthy();
  expect(screen.queryByRole("button", { name: "样本条件与计数" })).toBeNull();
  expect(screen.getByText("语言等权")).toBeTruthy();
  expect(screen.queryByText(/原记录等权分布/)).toBeNull();
  expect(screen.getByRole("img", { name: "分组箱线图" })).toBeTruthy();
  expect(screen.queryByRole("img", { name: "连续变量直方图" })).toBeNull();
  fireEvent.change(screen.getByLabelText("分布读法"), {
    target: { value: "variable:dplace:X" },
  });
  expect(screen.getByText("原记录等权")).toBeTruthy();
  expect(screen.queryByRole("img", { name: "分组箱线图" })).toBeNull();
  expect(screen.getByRole("img", { name: "连续变量直方图" })).toBeTruthy();
  fireEvent.change(screen.getByLabelText("分布读法"), {
    target: { value: "main" },
  });
  fireEvent.change(screen.getByLabelText("样本构成维度"), {
    target: { value: "area" },
  });
  expect(
    screen.getByRole("list", { name: "共同样本社会区域权重" }).textContent,
  ).toContain("未知 Area");
  expect(screen.queryByRole("button", { name: "区域构成数值" })).toBeNull();
  expect(
    screen.getByRole("list", { name: "共同样本社会区域权重" }).textContent,
  ).toContain("1 社会记录");
});
it("pair drilldown explicitly retains or releases the group sample", () => {
  const onPair = vi.fn();
  const value = {
    ...summary,
    variables: [
      ...summary.variables,
      { ...summary.variables[0], variable_id: "grambank:Z" },
    ],
    sample_variables: ["grambank:Y", "dplace:X", "grambank:Z"],
    pair: null,
  };
  render(
    <ExplorationDescription value={value} name={(id) => id} onPair={onPair} />,
  );
  fireEvent.click(screen.getAllByRole("button", { name: "选作第一轴" })[0]);
  fireEvent.click(screen.getAllByRole("button", { name: "与此变量联看" })[0]);
  expect(onPair).toHaveBeenLastCalledWith(
    ["grambank:Y", "dplace:X"],
    value.sample_variables,
  );
  fireEvent.click(screen.getAllByRole("button", { name: "选作第一轴" })[0]);
  fireEvent.click(screen.getByRole("checkbox", { name: "保留本组共同样本" }));
  fireEvent.click(screen.getAllByRole("button", { name: "与此变量联看" })[0]);
  expect(onPair).toHaveBeenLastCalledWith(["grambank:Y", "dplace:X"], null);
});

it("plots source histogram bin weights with real boundaries and supplied units", () => {
  const value = { ...summary, variables: [summary.variables[1]], pair: null };
  render(
    <ExplorationDescription
      value={value}
      name={(id) => id}
      unit={() => "persons"}
    />,
  );
  const plot = screen.getByRole("img", { name: "连续变量直方图" });
  expect(plot.textContent).toContain("原测量值（persons）");
  expect(plot.textContent).toContain("1—3：原记录数 3");
  expect(plot.querySelectorAll("rect")).toHaveLength(1);
  const quantiles = within(plot).getByLabelText("中位数与四分位范围");
  expect(quantiles.textContent).toContain("中位数 2；四分位范围 1—3");
  expect(quantiles.querySelectorAll("line")).toHaveLength(2);
  expect(screen.getByText("分布统计")).toBeTruthy();
});

it("shows joint cell proportions without fabricating absent combinations", () => {
  const value = {
    ...summary,
    pair: {
      kind: "category_category",
      variables: ["grambank:Y", "dplace:X"],
      points: [],
      cells: [
        {
          row: "a",
          column: "b",
          weight: 0.75,
          joint_proportion: 0.75,
          row_proportion: 1,
          column_proportion: 1,
        },
        {
          row: "c",
          column: "d",
          weight: 0.25,
          joint_proportion: 0.25,
          row_proportion: 1,
          column_proportion: 1,
        },
      ],
    },
  } as typeof summary;
  render(<ExplorationDescription value={value} name={(id) => id} selectedObjects={["language:1"]} />);
  const matrix = screen.getAllByRole("table")[0];
  expect(screen.getByText(/当前选区不改变本表的统计范围/)).toBeTruthy();
  expect(matrix.textContent).toContain("75%");
  expect(matrix.textContent).toContain("25%");
  expect(screen.getByText(/每个语言侧对象的权重合计为 1/)).toBeTruthy();
  expect(matrix.querySelector("td small")?.textContent).toBe("0.75 / 1");
  fireEvent.change(screen.getByLabelText("比例分母"), {target: {value: "row"}});
  expect(matrix.querySelector("td small")?.textContent).toBe("0.75 / 0.75");
  expect(matrix.querySelectorAll('td[title="未返回该组合"]')).toHaveLength(2);
  expect(screen.getByText("联合与条件比例数值")).toBeTruthy();
});

it("scatter retains numeric source strings and exposes original point weights", () => {
  const value = {
    ...summary,
    pair: {
      kind: "continuous_continuous",
      variables: ["grambank:Y", "dplace:X"],
      points: [
        {
          values: { "grambank:Y": "1", "dplace:X": 3 },
          weight: 0.5,
          object_keys: { y: "original-y", x: "original-x" },
          observation_ids: {},
        },
        {
          values: { "grambank:Y": 2, "dplace:X": 5 },
          weight: 1,
          object_keys: { y: "other-y", x: "other-x" },
          observation_ids: {},
        },
      ],
    },
  } as typeof summary;
  render(
    <ExplorationDescription
      value={value}
      name={(id) => id}
      unit={() => "cm"}
    />,
  );
  const plot = screen.getByRole("img", { name: "连续变量散点图" });
  expect(
    within(plot).getByLabelText("共同样本坐标边际").querySelectorAll("line"),
  ).toHaveLength(4);
  expect(plot.querySelectorAll("circle")).toHaveLength(2);
  expect(plot.textContent).toContain("权重 0.5");
  expect(plot.textContent).toContain("original-y");
  expect(plot.textContent).toContain("grambank:Y（cm）");
});

it("missing mode separates original reading from authoritative common combinations", () => {
  render(
    <ExplorationDescription value={summary} name={(id) => id} mode="missing" />,
  );
  expect(screen.getByRole("table", { name: "联合完整性组合" })).toBeTruthy();
  expect(
    screen.queryByRole("img", { name: "grambank:Y：有效 2，排除 1" }),
  ).toBeNull();
  fireEvent.change(screen.getByLabelText("完整性读法"), {
    target: { value: "original" },
  });
  expect(
    screen.getByRole("img", { name: "grambank:Y：有效 2，排除 1" }),
  ).toBeTruthy();
  expect(screen.getByText(/不以不同来源记录数相减/)).toBeTruthy();
});

it("transposes a wide asymmetric joint matrix and swaps displayed conditional proportions", () => {
  const cells = Array.from({ length: 8 }, (_, index) => ({
    row: index === 7 ? "c" : "a",
    column: `column-${index}`,
    weight: index + 1,
    joint_proportion: (index + 1) / 36,
    row_proportion: index === 7 ? 1 : (index + 1) / 28,
    column_proportion: 1,
  }));
  const value = {
    ...summary,
    basis: "language_equal",
    candidate_unit: "original_language",
    total_weight: 36,
    pair: {
      kind: "category_category",
      variables: ["grambank:Y", "dplace:X"],
      points: [],
      cells,
    },
  } as typeof summary;
  render(
    <ExplorationDescription
      value={value}
      name={(id) =>
        id === "grambank:Y" ? "语言变量完整名称" : "社会变量完整名称"
      }
    />,
  );
  const matrix = screen.getAllByRole("table")[0];
  expect(matrix.querySelectorAll("thead th")).toHaveLength(3);
  expect(matrix.querySelectorAll("tbody tr")).toHaveLength(6);
  const firstRow = matrix.querySelector("tbody tr")!;
  expect(firstRow.querySelector("th")?.textContent).toBe("column-0");
  expect(firstRow.querySelector("td")?.firstChild?.textContent).toBe("2.778%");
  expect(firstRow.querySelector("td")?.getAttribute("title")).toContain(
    "行条件比例 100%；列条件比例 3.571%",
  );
  for (const [mode, expected, ratio] of [["row", "100%", "1 / 1"], ["column", "3.571%", "1 / 28"], ["joint", "2.778%", "1 / 36"]]) {
    fireEvent.change(screen.getByLabelText("比例分母"), {target: {value: mode}});
    expect(firstRow.querySelector("td")?.firstChild?.textContent).toBe(expected);
    expect(firstRow.querySelector("td small")?.textContent).toBe(ratio);
    expect(firstRow.querySelectorAll("td")[1].textContent).toBe("—");
  }
  expect(screen.getByTitle("社会变量完整名称").textContent).toContain("行 ↓");
  expect(screen.getByTitle("语言变量完整名称").textContent).toContain("列 →");
  fireEvent.click(screen.getByRole("button", { name: "联合与条件比例数值" }));
  const exact = screen.getAllByRole("table")[1];
  const originalFirstRow = exact.querySelector("tbody tr")!;
  expect(originalFirstRow.textContent).toContain("acolumn-0");
  expect(originalFirstRow.querySelectorAll("td")[2].textContent).toBe("3.571%");
  expect(originalFirstRow.querySelectorAll("td")[3].textContent).toBe("100%");
});

it("shows twelve categories continuously with their full-population proportions and exact values", () => {
  const categories = Array.from({ length: 12 }, (_, index) => ({
    code: String(index),
    label: `category ${index}`,
    weight: index + 1,
    proportion: (index + 1) / 78,
  }));
  const value = {
    ...summary,
    pair: null,
    variables: [{ ...summary.variables[0], categories }],
  };
  render(<ExplorationDescription value={value} name={(id) => id} />);
  const bars = screen.getByRole("list", { name: "类别有效值比例" });
  expect(bars.querySelectorAll(".description-bar-row")).toHaveLength(12);
  expect(bars.textContent).toContain("1.282%");
  expect(bars.textContent).toContain("15.385%");
  expect(
    screen.queryByRole("button", { name: "类别有效值比例分页下一页" }),
  ).toBeNull();
  expect(screen.queryByRole("button", { name: "完整分布数值" })).toBeNull();
  expect(screen.queryByRole("table")).toBeNull();
});

it("shows the single variable's actual record denominator beside its reading selector", () => {
  const value = { ...summary, variables: [summary.variables[1]], pair: null };
  render(
    <ExplorationDescription
      value={value}
      name={(id) => id}
      observationUnit={() => "original_society_record"}
    />,
  );
  expect(
    screen.getByText(/有效/, { selector: ".description-relevant-summary" })
      .textContent,
  ).toBe("有效 3 / 3 社会记录");
  expect(screen.queryByText(/总权重/)).toBeNull();
  expect(screen.queryByLabelText("分布读法")).toBeNull();
  expect(screen.queryByRole("option", { name: /· 单变量/ })).toBeNull();

  expect(screen.queryByRole("button", { name: "样本条件与计数" })).toBeNull();
  expect(screen.getByText("原记录等权")).toBeTruthy();
});

it("labels material scope exclusions in the missing-pattern matrix", () => {
  render(<ExplorationDescription value={{
    ...summary,
    missing_patterns: [{ reasons: { "grambank:Y": "outside_material_scope" }, units: 2 }],
  }} name={id => id} mode="missing" />);
  const table = screen.getByRole("table", { name: "联合完整性组合" });
  expect(within(table).getByLabelText("grambank:Y：超出该材料选定的范围")).toBeTruthy();
  expect(table.textContent).not.toContain("outside_material_scope");
});

it("separates complete paired units, variable reasons and missing fixed pairs without guessing causes", () => {
  render(
    <ExplorationDescription
      value={{
        ...summary,
        candidate_units: 8,
        missing_patterns: [
          { reasons: { "grambank:Y": "source_missing" }, units: 2 },
          {
            reasons: {
              "grambank:Y": "transform_undefined",
              "dplace:X": "unknown",
            },
            units: 1,
          },
          {
            reasons: {
              "dplace:X": "no_observation",
              __link__: "no_fixed_pair",
            },
            units: 3,
          },
        ],
      }}
      name={(id) => id}
      mode="missing"
      observationUnit={(id) =>
        id === "dplace:X"
          ? "original_society_record"
          : "original_language_record"
      }
    />,
  );
  const table = screen.getByRole("table", { name: "联合完整性组合" });
  const rows = within(table).getAllByRole("row");
  expect(rows).toHaveLength(5);
  expect(within(rows[1]).getAllByLabelText(/有效/)).toHaveLength(3);
  expect(within(table).getByLabelText("grambank:Y：来源缺失")).toBeTruthy();
  expect(within(table).getByLabelText("dplace:X：来源标为未知")).toBeTruthy();
  expect(within(rows[2]).getByLabelText("固定配对：无固定配对")).toBeTruthy();
  expect(within(rows[2]).getByText("3")).toBeTruthy();
  expect(screen.getByText(/固定连接与未配对原记录/)).toBeTruthy();
  expect(screen.getByRole("region", { name: "共同样本概览" }).textContent).toContain(
    "2 对",
  );
  expect(table.querySelector('[data-status="no_fixed_pair"]')).toBeTruthy();
  fireEvent.change(screen.getByLabelText("完整性读法"), {
    target: { value: "original" },
  });
  expect(screen.getByText("有效 2 / 3 语言记录")).toBeTruthy();
  expect(screen.getByText("有效 3 / 3 社会记录")).toBeTruthy();
  expect(screen.getByText("缺失 1")).toBeTruthy();
});

it("shows the entire material group and preserves exact reasons in the local reading", () => {
  const reasons = {
    "grambank:Y": "unknown",
    "dplace:X": "no_observation",
    "extra:4": "ambiguous_language_identity",
    __link__: "no_fixed_pair",
    other: "custom_reason",
  };
  const onPatternSelection = vi.fn();
  const onCommonSelection = vi.fn();
  const value = {
    ...summary,
    sample_variables: [
      "grambank:Y",
      "dplace:X",
      "extra:2",
      "extra:3",
      "extra:4",
    ],
    common_units: 0,
    candidate_units: 12,
    missing_patterns: Array.from({ length: 7 }, (_, i) => ({
      reasons: i === 6 ? reasons : { "grambank:Y": "missing" },
      units: i === 6 ? 6 : 1,
    })),
  };
  const reader = (current: typeof value) => (
    <ExplorationDescription
      value={current}
      name={(id) => id}
      mode="missing"
      onPatternSelection={onPatternSelection}
      onCommonSelection={onCommonSelection}
    />
  );
  const { rerender } = render(reader(value));
  expect(
    within(screen.getByRole("table")).getAllByRole("columnheader"),
  ).toHaveLength(9);
  expect(screen.queryByLabelText("显示变量")).toBeNull();
  expect(screen.getByLabelText("固定配对：无固定配对")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "全部有效" }));
  expect(onCommonSelection).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button", { name: /^未配对且有缺口，/ }));
  expect(onPatternSelection).toHaveBeenLastCalledWith(reasons);
  const details = screen.getByLabelText("所选组合详情");
  expect(details.textContent).toContain("extra:4：语言身份不唯一");
  expect(details.textContent).toContain("跨库配对先核对条目，再看取值");
  expect(details.textContent).toContain("other：custom_reason");
  expect(details.textContent).toContain("6 固定连接与未配对原记录");
  rerender(
    reader({
      ...value,
      sample_variables: [...value.sample_variables, "extra:5", "extra:6"],
    }),
  );
  fireEvent.change(screen.getByLabelText("显示变量"), {
    target: { value: "grambank:Y" },
  });
  expect((screen.getByLabelText("显示变量") as HTMLSelectElement).value).toBe(
    "grambank:Y",
  );
  expect(
    screen.getByRole("option", { name: "全部 9 列（可横向滚动）" }),
  ).toBeTruthy();
  expect(
    within(screen.getByRole("table", { name: "联合完整性组合" })).getAllByRole(
      "columnheader",
    ),
  ).toHaveLength(3);
  expect(screen.queryByLabelText("固定配对：无固定配对")).toBeNull();
  expect(screen.getByText("其余列原因 4")).toBeTruthy();
  const firstPattern = screen.getByRole("button", { name: /^未配对且有缺口，/ });
  fireEvent.click(firstPattern);
  expect(onPatternSelection).toHaveBeenLastCalledWith(reasons);
  // Unmatched originals cannot be a percentage of actual pairs.
  expect(firstPattern.closest("tr")?.querySelector(".missing-frequency-track")).toBeNull();
  expect(
    screen.getByRole("button", { name: /^未配对且有缺口，/ }).getAttribute("aria-pressed"),
  ).toBe("true");
  fireEvent.click(screen.getByRole("button", { name: "缺失组合分页下一页" }));
  expect(screen.getByLabelText("所选组合详情").textContent).toContain(
    "other：custom_reason",
  );
  expect(
    within(screen.getByRole("table")).getByRole("button", { name: "全部有效" }),
  ).toBeTruthy();
});

it("keeps the main graph while switching composition and retains original-record denominators", () => {
  render(
    <ExplorationDescription
      value={{
        ...summary,
        pair_coverage: { pairs: 3, paired_languages: 2, unpaired_languages: 1, unpaired_societies: 0 },
        family_composition: [
          { root: "a", name: "First", units: 1, weight: 1 },
          { root: "b", name: "Second", units: 3, weight: 3 },
        ],
      }}
      name={(id) => id}
    />,
  );
  expect(screen.getByRole("img", { name: "分组箱线图" })).toBeTruthy();
  expect(
    screen.getByRole("img", { name: "可用 2 / 3 对实际配对" }),
  ).toBeTruthy();
  expect(
    screen.getByRole("list", { name: "共同样本语系权重" }).textContent,
  ).toContain("1 个语言侧对象");
  const composition = screen.getByRole("list", { name: "共同样本语系权重" });
  expect(composition.querySelector(".description-bar-row")?.textContent).toContain("Second");
  fireEvent.change(screen.getByLabelText("样本构成维度"), {
    target: { value: "area" },
  });
  expect(screen.getByRole("img", { name: "分组箱线图" })).toBeTruthy();
  fireEvent.change(screen.getByLabelText("分布读法"), {
    target: { value: "variable:dplace:X" },
  });
  expect(
    screen.getByRole("img", { name: "有效 3 / 3；未可用 0" }),
  ).toBeTruthy();
  expect(screen.queryByRole("region", { name: "样本构成" })).toBeNull();
});

it("selects a pair from aligned original-record small plots by distinct material identity", () => {
  const onPair = vi.fn();
  const variables = ["material:wide", "material:narrow", "material:third"].map(
    (column_id) => ({ ...summary.variables[0], column_id }),
  );
  const sample_column_ids = variables.map((item) => item.column_id);
  render(
    <ExplorationDescription
      value={{ ...summary, pair: null, variables, sample_column_ids }}
      name={(id) => id}
      onPair={onPair}
    />,
  );
  expect(screen.getAllByRole("list", { name: "类别有效值比例" })).toHaveLength(
    3,
  );
  fireEvent.click(screen.getAllByRole("button", { name: "选作第一轴" })[0]);
  fireEvent.click(screen.getAllByRole("button", { name: "与此变量联看" })[0]);
  expect(onPair).toHaveBeenCalledWith(
    ["material:wide", "material:narrow"],
    sample_column_ids,
  );
});

it("shows zero common units without hiding valid original distributions or inventing composition", () => {
  const value = {
    ...summary,
    common_units: 0,
    language_count: 0,
    contribution_count: 0,
    pair_coverage: { pairs: 3, paired_languages: 2, unpaired_languages: 1, unpaired_societies: 0 },
    total_weight: 0,
    pair: null,
    family_composition: [],
    area_composition: [],
  };
  render(<ExplorationDescription value={value} name={(id) => id} />);
  expect(
    screen.getByRole("img", { name: "可用 0 / 3 对实际配对" }),
  ).toBeTruthy();
  expect(screen.getByRole("list", { name: "类别有效值比例" })).toBeTruthy();
  expect(screen.getByRole("img", { name: "连续变量直方图" })).toBeTruthy();
  expect(screen.getByText("未提供样本构成汇总")).toBeTruthy();
});

it("keeps unmatched populations out of the pair meter and opens the relevant check", () => {
  const open = vi.fn(), gaps = vi.fn();
  const value = { ...summary, sample_ref: "frozen", candidate_units: 230, pair_coverage: {
    pairs: 3, paired_languages: 2, unpaired_languages: 200, unpaired_societies: 27,
  } };
  const { rerender } = render(
    <ExplorationDescription value={value} name={String} onOpenSample={open} onOpenMissing={gaps} />,
  );
  const group = screen.getByRole("group", { name: "本次配对" });
  expect(group.textContent).not.toContain("230");
  fireEvent.click(within(group).getByRole("button", { name: /查看共同样本/ }));
  fireEvent.click(within(group).getByRole("button", { name: "1 对未纳入，查看缺失" }));
  expect(open).toHaveBeenCalledOnce();
  expect(gaps).toHaveBeenCalledOnce();
  rerender(<ExplorationDescription name={String} value={{ ...value, pair_coverage: null }} />);
  expect(within(group).queryByRole("img")).toBeNull();
  expect(group.textContent).not.toContain("230");
  rerender(<ExplorationDescription name={String} value={{ ...value, common_units: 0, pair_coverage: {
    pairs: 0, unpaired_languages: 200, unpaired_societies: 30, paired_languages: 0,
  } }} />);
  expect(group.textContent).toContain("范围内没有实际配对");
  expect(within(group).queryByRole("img")).toBeNull();
});

it("aggregates categorical marginal weights from the saved joint cells", () => {
  const value = {
    ...summary,
    pair: {
      kind: "category_category",
      variables: summary.sample_variables,
      points: [],
      cells: [
        {
          row: "a",
          column: "x",
          weight: 0.25,
          joint_proportion: 0.25,
          row_proportion: 0.25,
          column_proportion: 1,
        },
        {
          row: "a",
          column: "y",
          weight: 0.75,
          joint_proportion: 0.75,
          row_proportion: 0.75,
          column_proportion: 1,
        },
      ],
    },
  } as typeof summary;
  render(<ExplorationDescription value={value} name={(id) => id} />);
  const marginals = screen.getByRole("region", { name: "共同样本边际分布" });
  expect(
    within(marginals).getByRole("list", { name: "grambank:Y边际权重" })
      .textContent,
  ).toContain("A1");
  expect(
    within(marginals).getByRole("list", { name: "dplace:X边际权重" })
      .textContent,
  ).toContain("0.75");
});

it("retains ordinal source order and shows invalid records only in the excluded denominator", () => {
  const longLabel = "保留来源顺序的很长类别名称而不赋予额外数值含义";
  const value = {
    ...summary,
    basis: "society_equal" as const,
    candidate_unit: "original_society" as const,
    pair: null,
    variables: [
      {
        ...summary.variables[0],
        kind: "ordinal" as const,
        valid_units: 3,
        excluded_units: 2,
        exclusion_reasons: { invalid: 2 },
        categories: [
          { code: "z", label: longLabel, weight: 2, proportion: 2 / 3 },
          { code: "a", label: "Second", weight: 1, proportion: 1 / 3 },
        ],
      },
    ],
  };
  render(<ExplorationDescription value={value} name={(id) => id} />);
  expect(
    screen.getByRole("img", { name: "有效 3 / 5；未可用 2" }),
  ).toBeTruthy();
  const bars = screen.getByRole("list", { name: "类别有效值比例" });
  expect(
    Array.from(bars.querySelectorAll(".description-bar-row > span")).map(
      (node) => node.getAttribute("title"),
    ),
  ).toEqual([`z · ${longLabel}`, "a · Second"]);
  expect(bars.textContent).not.toContain("40%");
  expect(bars.textContent).not.toContain("累计");
  expect(screen.queryByLabelText("分布读法")).toBeNull();
});

it("reads numeric source codes by their meaning and preserves already named categories and counts", () => {
  const variable = { ...summary.variables[0], valid_units: 6, weight: 6, categories: [
    { code: "source-0", label: "0", weight: 1, proportion: 1/6 },
    { code: "other", label: "Patrilineal", weight: 2, proportion: 2/6 },
    { code: "third", label: "third", weight: 3, proportion: .5 },
  ] };
  const value = { ...summary, variables: [variable], pair: null, sample_variables: [variable.variable_id] };
  render(<ExplorationDescription value={value} name={id => id} sourceCategory={(_id, code) =>
    code === "source-0" ? { label: "0", description: "absent" } :
    code === "third" ? { label: "Bilateral", description: "Longer definition" } : { description: "Other notes" }} />);
  const list = screen.getByRole("list", { name: "类别有效值比例" });
  expect(within(list).getByText("absent")).toBeTruthy();
  expect(within(list).getByText("Patrilineal")).toBeTruthy();
  expect(within(list).getByText("Bilateral")).toBeTruthy();
  expect(within(list).getByText("50%")).toBeTruthy();
  expect(within(list).queryByText("Other notes")).toBeNull();
});
