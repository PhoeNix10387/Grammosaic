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
import { readResearchElementsDrop } from "../../shared/ResearchElement";
import { categoryFlowLayout } from "./categoryFlowLayout";
import { TransformComparisonView } from "./TransformComparisonView";

afterEach(cleanup);
type Comparison = components["schemas"]["TransformComparison"];
function fixture(): Comparison {
  const distribution = (id: string) => ({
    variable_id: id,
    column_id: id,
    kind: "nominal" as const,
    valid_units: 2,
    excluded_units: 1,
    weight: 2,
    categories: [
      { code: "a", label: "甲", weight: 1, proportion: 0.5 },
      { code: "b", label: "乙", weight: 1, proportion: 0.5 },
    ],
  });
  const item = (value: string | number | null, reason = "usable") => ({
    value,
    reason,
    observations: [],
  });
  return {
    variable_id: "out",
    method: { kind: "binary", selected_codes: ["a"] },
    scope: null,
    unit: "original_society_record",
    conditions: [],
    variables: ["first", "second", "out"].map((variable_id) => ({
      variable_id,
      name: variable_id,
      measurement_unit: null,
      distribution: distribution(variable_id),
    })),
    rows: [
      {
        object_key: "society:one",
        name: "同名",
        unit: "original_society_record",
        values: { first: item("a"), second: item(8), out: item("b") },
      },
      {
        object_key: "society:two",
        name: "同名",
        unit: "original_society_record",
        values: { first: item("b"), second: item(9), out: item("b") },
      },
      {
        object_key: "society:unknown",
        name: "未知",
        unit: "original_society_record",
        values: {
          first: {
            ...item(null, "duplicate_observations"),
            observations: [
              {
                observation_id: "raw1",
                value: "a",
                raw_value: "甲原值",
                raw_code: "a",
                status: "observed",
                unit_usable: true,
              },
              {
                observation_id: "raw2",
                value: "b",
                raw_value: "乙原值",
                raw_code: "b",
                status: "observed",
                unit_usable: true,
              },
            ],
          },
          second: item(null, "no_observation"),
          out: item(null, "transform_undefined"),
        },
      },
    ],
  };
}
it("selects the actual objects on a flow and target without conflating equal names", () => {
  const select = vi.fn();
  render(<TransformComparisonView value={fixture()} onSelection={select} />);
  expect(screen.getByText("加工前 · 原材料")).toBeTruthy();
  expect(screen.getByText("二值事件")).toBeTruthy();
  expect(screen.getByText("加工后 · 已保存的新材料")).toBeTruthy();
  const figure = screen.getByRole("figure");
  expect(within(figure).getByText("加工前 · 原材料")).toBeTruthy();
  expect(within(figure).getByText("加工后 · 已保存的新材料")).toBeTruthy();
  expect(
    within(figure).getByRole("heading", { name: "类别流向" }),
  ).toBeTruthy();
  const objectSummary = screen.getByText("逐个对象对照");
  const objectTable = objectSummary.closest("details");
  expect(objectTable?.open).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "甲 → 乙：1 条社会记录" }));
  expect(select).toHaveBeenLastCalledWith(["society:one"]);
  const focused = screen.getByRole("region", { name: "原对象全部组成与结果" });
  expect(objectTable?.contains(focused)).toBe(false);
  expect(objectTable?.open).toBe(false);
  const target = within(figure).getByRole("button", {
    name: "目标类别 乙：2 条社会记录",
  });
  expect(within(target).getByText("乙")).toBeTruthy();
  expect(within(target).getByText("1 / 2")).toBeTruthy();
  fireEvent.click(target);
  expect(select).toHaveBeenLastCalledWith(["society:one", "society:two"]);
  fireEvent.click(within(figure).getByRole("button", { name: "清除选择" }));
  expect(select).toHaveBeenLastCalledWith([]);
  expect(target.getAttribute("aria-pressed")).toBe("false");
  expect(objectTable?.open).toBe(false);
});
it("checks just the selected members, then lets the reader return to all rows without changing selection", () => {
  const onSelection = vi.fn();
  render(<TransformComparisonView value={fixture()} onSelection={onSelection} />);
  fireEvent.click(screen.getByRole("button", { name: "目标类别 乙：2 条社会记录" }));
  fireEvent.click(screen.getByRole("button", { name: "核对所选" }));
  const details = screen.getByText("逐个对象对照").closest("details")!;
  expect(details.open).toBe(true);
  const list = within(details);
  expect(list.getByText("选区内 2 条社会记录")).toBeTruthy();
  expect(list.queryByTitle("society:unknown")).toBeNull();
  fireEvent.click(list.getByTitle("society:one"));
  expect(onSelection).toHaveBeenLastCalledWith(["society:one"]);
  expect(list.getByTitle("society:two")).toBeTruthy();
  expect(list.queryByTitle("society:unknown")).toBeNull();
  fireEvent.click(list.getByRole("button", { name: "查看全部 3 条社会记录" }));
  expect(list.getByTitle("society:unknown")).toBeTruthy();
  expect(onSelection).toHaveBeenCalledTimes(2);
  expect(list.getByTitle("society:one").getAttribute("aria-pressed")).toBe("true");
});

it("keeps all input components and conflicting raw observations inspectable", () => {
  render(<TransformComparisonView value={fixture()} />);
  const objectSummary = screen.getByText("逐个对象对照");
  fireEvent.click(objectSummary);
  expect(objectSummary.closest("details")?.open).toBe(true);
  fireEvent.change(screen.getByLabelText("搜索比较对象"), {
    target: { value: "society:unknown" },
  });
  fireEvent.click(screen.getByTitle("society:unknown"));
  const detail = screen.getByRole("region", { name: "原对象全部组成与结果" });
  const heading = within(detail).getByRole("heading", { name: "未知" });
  expect(heading.getAttribute("title")).toBe("society:unknown");
  expect(within(detail).getByText("原输入 · first")).toBeTruthy();
  expect(within(detail).getByText("原输入 · second")).toBeTruthy();
  expect(within(detail).getByText(/甲原值/)).toBeTruthy();
  expect(within(detail).getByText(/乙原值/)).toBeTruthy();
  expect(within(detail).getByText("加工后无法定义")).toBeTruthy();
});
it("distinguishes a selected flow from its partially selected destination category", () => {
  const value = fixture();
  value.rows[1].values.out.value = "b";
  const select = vi.fn();
  render(<TransformComparisonView value={value} onSelection={select} />);
  fireEvent.click(screen.getByRole("button", { name: "甲 → 乙：1 条社会记录" }));
  const destination = screen.getByRole("button", { name: "目标类别 乙：2 条社会记录" });
  expect(destination.getAttribute("aria-pressed")).toBe("mixed");
  expect(destination.getAttribute("aria-description")).toBe("已选 1 条社会记录，共 2 条社会记录");
  expect(select).toHaveBeenLastCalledWith(["society:one"]);
  fireEvent.click(destination);
  expect(destination.getAttribute("aria-pressed")).toBe("true");
  expect(select).toHaveBeenLastCalledWith(["society:one", "society:two"]);
});
it("pairs numeric points by original identity and omits unusable values from the numeric axes", () => {
  const value = fixture();
  for (const variable of value.variables)
    variable.distribution = {
      ...variable.distribution,
      kind: "continuous",
      categories: [],
      histogram: [],
    };
  value.rows[0].values.first.value = 4;
  value.rows[0].values.out.value = 16;
  value.rows[1].values.first.value = 9;
  value.rows[1].values.out.value = null;
  value.rows[1].values.out.reason = "transform_undefined";
  const select = vi.fn();
  render(<TransformComparisonView value={value} onSelection={select} />);
  const chart = screen.getByLabelText("原对象加工前后配对图");
  expect(screen.getByText("横轴 · first")).toBeTruthy();
  expect(screen.getByText("纵轴 · out")).toBeTruthy();
  expect(screen.getByText("加工前分布")).toBeTruthy();
  expect(screen.getByText("加工后分布")).toBeTruthy();
  expect(within(chart).getAllByRole("button")).toHaveLength(1);
  fireEvent.click(within(chart).getByRole("button", { name: /society:one/ }));
  expect(select).toHaveBeenLastCalledWith(["society:one"]);
  expect(screen.getByText(/2 个对象因数值未可用/)).toBeTruthy();
  fireEvent.click(screen.getByText("无法配对的对象 · 2"));
  fireEvent.click(
    screen.getByRole("button", {
      name: /^产物 · 加工后无法定义 ?· 1$/,
    }),
  );
  expect(select).toHaveBeenLastCalledWith(["society:two"]);
  expect(screen.getByText("逐个对象对照").closest("details")?.open).toBe(true);
  expect(screen.queryByTitle("society:one")).toBeNull();
  fireEvent.change(screen.getByLabelText("比较输入"), {
    target: { value: "second" },
  });
  fireEvent.click(within(chart).getByRole("button", { name: /society:one/ }));
  expect(
    within(
      screen.getByRole("region", { name: "原对象全部组成与结果" }),
    ).getByText("原输入 · first"),
  ).toBeTruthy();
});

it("reports the comparison input and preserves the same original selection when switching inputs", () => {
  const value = fixture();
  const selection = vi.fn();
  const inputChange = vi.fn();
  const onReferenceChange = vi.fn();
  const { rerender } = render(
    <TransformComparisonView
      value={value}
      selectedObjects={["society:one"]}
      inputVariableId="first"
      onInputChange={inputChange}
      onSelection={selection}
      researchId="research"
      onReferenceChange={onReferenceChange}
    />,
  );
  fireEvent.change(screen.getByLabelText("比较输入"), {
    target: { value: "second" },
  });
  expect(inputChange).toHaveBeenCalledWith("second");
  expect(selection).not.toHaveBeenCalled();
  rerender(
    <TransformComparisonView
      value={value}
      selectedObjects={["society:one"]}
      inputVariableId="second"
      onInputChange={inputChange}
      onSelection={selection}
      researchId="research"
      onReferenceChange={onReferenceChange}
    />,
  );
  expect((screen.getByLabelText("比较输入") as HTMLSelectElement).value).toBe(
    "second",
  );
  fireEvent.click(screen.getByText("逐个对象对照"));
  expect(
    screen
      .getByRole("button", { name: /^同名 ?8 ?→ ?乙$/ })
      .getAttribute("aria-pressed"),
  ).toBe("true");
  const expected = {
    kind: "transform",
    variable_id: "out",
    input_variable_id: "second",
    object_keys: ["society:one"],
  };
  expect(onReferenceChange).toHaveBeenLastCalledWith(expected);
  const payload = new Map<string, string>();
  const transfer = {
    setData: (type: string, value: string) => payload.set(type, value),
    getData: (type: string) => payload.get(type) ?? "",
    get types() {
      return [...payload.keys()];
    },
  };
  const figureTitle = within(screen.getByRole("figure")).getByRole("heading", {
    name: "类别流向",
  });
  const draggableTitle = within(figureTitle).getByTitle(
    "类别流向，拖入助手讨论",
  );
  expect(draggableTitle.getAttribute("draggable")).toBe("true");
  expect(within(figureTitle).queryByRole("button")).toBeNull();
  fireEvent.dragStart(draggableTitle, {
    dataTransfer: transfer,
  });
  expect(readResearchElementsDrop(transfer)).toEqual({
    researchId: "research",
    references: [expected],
  });
});

it("shows readable unresolved status labels in the diagram and raw observation detail", () => {
  const value = fixture();
  value.rows[2].values.first.reason = "ambiguous_language_identity";
  value.rows[2].values.first.observations[0].status = "duplicate_status";
  value.rows[2].values.out.reason = "undetermined";
  render(<TransformComparisonView value={value} />);
  expect(
    screen.getByRole("button", {
      name: "语言身份不唯一 → 语义未定：1 条社会记录",
    }),
  ).toBeTruthy();
  fireEvent.click(screen.getByText("逐个对象对照"));
  fireEvent.click(screen.getByTitle("society:unknown"));
  expect(
    within(
      screen.getByRole("region", { name: "原对象全部组成与结果" }),
    ).getByText(/状态 重复观察状态/),
  ).toBeTruthy();
  expect(
    screen.queryByText(
      /ambiguous_language_identity|duplicate_status|undetermined/,
    ),
  ).toBeNull();
});

it("keeps merged targets connected across source pages and renamed-category searches", () => {
  const value = fixture();
  const item = (value: string) => ({
    value,
    reason: "usable",
    observations: [],
  });
  value.rows = Array.from({ length: 15 }, (_, i) => ({
    object_key: `original:${i}`,
    name: `对象${i}`,
    unit: "original_society_record",
    values: {
      first: item(`来源${i}`),
      second: item("unused"),
      out: item("母侧"),
    },
  }));
  const select = vi.fn();
  render(<TransformComparisonView value={value} onSelection={select} />);
  expect(
    screen.getByRole("button", { name: "来源0 → 母侧：1 条社会记录" }),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "下一组类别" }));
  fireEvent.click(
    screen.getByRole("button", { name: "来源14 → 母侧：1 条社会记录" }),
  );
  expect(select).toHaveBeenLastCalledWith(["original:14"]);
  fireEvent.change(screen.getByLabelText("搜索比较类别"), {
    target: { value: "来源14" },
  });
  expect(
    screen.getByRole("button", { name: "来源14 → 母侧：1 条社会记录" }),
  ).toBeTruthy();
  fireEvent.change(screen.getByLabelText("搜索比较类别"), {
    target: { value: "母侧" },
  });
  expect(
    screen.getByRole("button", { name: "来源0 → 母侧：1 条社会记录" }),
  ).toBeTruthy();
  const objectSummary = screen.getByText("逐个对象对照");
  fireEvent.click(objectSummary);
  const table = within(objectSummary.closest("details")!);
  expect(table.getByTitle("original:0").textContent).not.toContain(
    "original:0",
  );
  fireEvent.change(table.getByLabelText("搜索比较对象"), {
    target: { value: "对象" },
  });
  fireEvent.click(table.getByRole("button", { name: "下一页对象" }));
  expect(table.queryByTitle("original:0")).toBeNull();
  expect(table.getByTitle("original:14")).toBeTruthy();
  fireEvent.click(table.getByRole("button", { name: "选择搜索结果（15）" }));
  expect(select).toHaveBeenLastCalledWith(
    value.rows.map((row) => row.object_key),
  );
});

it("removes a missing endpoint from the flow only, and restores it on demand", () => {
  const value = fixture();
  value.rows.unshift(value.rows.pop()!);
  render(<TransformComparisonView value={value}/>);
  const flow = within(screen.getByRole("figure"));
  for (const side of ["来源", "目标"]) {
    const labels = flow.getAllByRole("button", { name: new RegExp("^" + side + "类别 ") });
    expect(labels.at(-1)?.hasAttribute("data-unavailable")).toBe(true);
  }
  const count = () => flow.getAllByRole("button", {name: /→/}).length;
  const initial = count();
  fireEvent.click(flow.getByLabelText("隐藏缺失值"));
  expect(count()).toBe(initial - 1);
  fireEvent.click(flow.getByLabelText("隐藏缺失值"));
  expect(count()).toBe(initial);
});

it("shows binary codes with their meaning and retains the full saved definition for lookup", () => {
  const value = fixture();
  const output = value.variables.at(-1)!;
  output.distribution.categories = [
    { code: "0", label: "乙 [b]", weight: 1, proportion: .5 },
    { code: "1", label: "甲 [a]", weight: 1, proportion: .5 },
  ];
  value.rows[0].values.out.value = "1";
  value.rows[1].values.out.value = "0";
  render(<TransformComparisonView value={value} />);
  const event = screen.getByRole("button", { name: "目标类别 1 · 甲：1 条社会记录" });
  expect(event.title).toBe("甲 [a]");
  const other = screen.getByRole("button", { name: "目标类别 0 · 其余有效类别：1 条社会记录" });
  expect(other.title).toBe("乙 [b]");
  fireEvent.click(other);
  fireEvent.click(screen.getByRole("button", { name: "核对所选" }));
  const checked = within(screen.getByText("逐个对象对照").closest("details")!);
  const row = checked.getByTitle("society:two");
  expect(row.textContent).toContain("0 · 其余有效类别");
  expect(within(row).getByTitle("乙 [b]")).toBeTruthy();
  expect(checked.queryByTitle("society:one")).toBeNull();
  fireEvent.change(screen.getByRole("textbox", { name: "搜索比较类别" }), { target: { value: "[b]" } });
  expect(screen.getByRole("button", { name: "目标类别 0 · 其余有效类别：1 条社会记录" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "目标类别 1 · 甲：1 条社会记录" })).toBeNull();
});


it("keeps each visible destination readable and assigns separate proportional endpoints to merging links", () => {
  const { targetSlots, strokes } = categoryFlowLayout([
    { a: 0, b: 0, rows: [1, 2] },
    { a: 1, b: 0, rows: [3] },
    { a: 3, b: 1, rows: [4] },
  ], 4, 2, 48);
  expect(targetSlots).toEqual([0, 3]);
  expect(strokes[0].width).toBeCloseTo(2 * strokes[1].width);
  expect(strokes[1].to - strokes[1].width / 2).toBeCloseTo(strokes[0].to + strokes[0].width / 2);
  expect(strokes[2].to).toBe(strokes[2].from);
});
