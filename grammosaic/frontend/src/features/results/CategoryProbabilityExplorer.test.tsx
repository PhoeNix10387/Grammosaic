// @vitest-environment jsdom
import {
  cleanup,
  createEvent,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import type { RelationshipResult } from "../../shared/api/relationships";
import { CategoryDifferenceMatrix } from "./CategoryDifferenceMatrix";
import { CategoryProbabilityExplorer } from "./CategoryProbabilityExplorer";
import { categoryColor, effectColors } from "../../shared/scientificVisuals";
import {
  RESEARCH_ATTACHMENT_EVENT,
  RESEARCH_ELEMENT_MIME,
} from "../../shared/ResearchElement";
import { useState } from "react";
import type { components } from "../../shared/api/generated";

type Saved = RelationshipResult["value"];
const posterior = (median: number) => ({
  mean: median,
  sd: 0.01,
  median,
  q025: median - 0.02,
  q975: median + 0.02,
});
// Synthetic display summaries only; no fitted posterior or scientific calculations.
const value = {
  result_id: "result",
  input: {
    input_id: "input",
    sample: { languages: 5 },
    terms: [
      {
        variable_id: "x",
        kind: "ordinal",
        ordered_code_ids: ["b", "a"],
        levels: [
          { code_id: "a", label: "甲" },
          { code_id: "b", label: "乙" },
        ],
      },
    ],
  },
  contrasts: [
    {
      definition: {
        kind: "category_comparison",
        variable_id: "x",
        numerator_code_id: "b",
        denominator_code_id: "a",
      },
    },
    {
      definition: {
        kind: "category_comparison",
        variable_id: "x",
        numerator_code_id: "a",
        denominator_code_id: "b",
      },
    },
  ],
  category_probabilities: {
    status: "complete",
    reason: null,
    result: {
      input_id: "input",
      result_id: "result",
      categories: [
        { variable_id: "x", code_id: "a", posterior: posterior(0.2) },
        { variable_id: "x", code_id: "b", posterior: posterior(0.35) },
      ],
      differences: [
        {
          variable_id: "x",
          from_code_id: "a",
          to_code_id: "b",
          posterior: posterior(0.17),
        },
        {
          variable_id: "x",
          from_code_id: "b",
          to_code_id: "a",
          posterior: posterior(-0.15),
        },
      ],
    },
  },
} as unknown as Saved;
beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
afterEach(cleanup);

function openDifferenceChart() {
  const details = screen.getByText("概率差区间图").closest("details")!;
  details.open = true;
  return screen.getByRole("status", { name: "当前概率差" });
}
it("shows saved probabilities as percent, differences as percentage points, preserves ordinal order and maps direction to original contrast", () => {
  const onSelect = vi.fn();
  render(
    <CategoryProbabilityExplorer
      value={value}
      variable="x"
      selected={0}
      onSelect={onSelect}
    />,
  );
  expect(
    screen.getAllByRole("rowheader").map((item) => item.textContent),
  ).toEqual(["乙目标", "甲参照"]);
  expect(screen.getByRole("img", { name: /乙：35%/ })).toBeTruthy();
  const difference = screen.getByRole("status", { name: "当前概率差" });
  expect(within(difference).getByText("目标").closest("dl")!.textContent).toBe(
    "目标乙",
  );
  expect(within(difference).getByText("参照").closest("dl")!.textContent).toBe(
    "参照甲",
  );
  expect(difference.textContent).toContain("[15, 19] 个百分点");
  expect(
    screen.getByRole("img", {
      name: "概率差 17 个百分点，95% 等尾区间 15 个百分点 至 19 个百分点",
    }),
  ).toBeTruthy();
  expect(screen.queryByLabelText("目标类别")).toBeNull();
  expect(screen.queryByRole("button", { name: "选择目标类别 甲" })).toBeNull();
  const reverse = within(difference).getByRole("button", {
    name: "反向查看 甲 − 乙",
  });
  expect(reverse.parentElement).toBe(
    within(difference).getByText("目标").closest("dl")!.parentElement,
  );
  fireEvent.click(reverse);
  expect(onSelect).toHaveBeenCalledWith(1);
  const readAll = screen.getByRole("button", { name: "参照与数值" });
  expect(readAll.closest("p")?.textContent).toContain(
    "每一行都用同一批 5 种语言",
  );
  readAll.focus();
  fireEvent.click(readAll);
  const dialog = screen.getByRole("dialog", { name: "概率条件与保存数值" });
  expect(within(dialog).getByText(/各次后验抽样中的中位数/)).toBeTruthy();
  expect(
    within(dialog).getByRole("table", { name: "全部保存概率差" }),
  ).toBeTruthy();
  fireEvent.click(within(dialog).getByRole("button", { name: "关闭窗口" }));
  expect(document.activeElement).toBe(readAll);
});
it("keeps absence explicit and never derives probabilities from OR", () => {
  render(
    <CategoryProbabilityExplorer
      value={{
        ...value,
        category_probabilities: {
          status: "not_computed",
          reason: "未保存此产物",
          result: null,
        },
      }}
      variable="x"
      selected={0}
      onSelect={vi.fn()}
    />,
  );
  expect(
    screen.getByText(/此原结果未计算类别概率与概率差/).textContent,
  ).toContain("原保存 OR 仍可查看");
  expect(screen.queryByRole("table")).toBeNull();
});
it("refuses summaries belonging to another input", () => {
  render(
    <CategoryProbabilityExplorer
      value={{ ...value, input: { ...value.input, input_id: "different" } }}
      variable="x"
      selected={0}
      onSelect={vi.fn()}
    />,
  );
  expect(screen.getByRole("alert").textContent).toContain("身份不一致");
  expect(screen.queryByRole("table")).toBeNull();
});
function nominalWithThreeLevels() {
  const nominal = structuredClone(value);
  const term = nominal.input.terms[0];
  if (term.kind === "continuous") throw new Error("category fixture required");
  term.kind = "nominal";
  term.levels.push({ ...term.levels[0], code_id: "c", label: "丙" });
  return nominal;
}

it("shows two nominal categories with their saved difference directly", () => {
  const nominal = nominalWithThreeLevels();
  const term = nominal.input.terms[0];
  if (term.kind === "continuous") throw new Error("category fixture required");
  term.levels.pop();
  const view = render(
    <CategoryProbabilityExplorer
      value={nominal}
      variable="x"
      selected={0}
      onSelect={vi.fn()}
    />,
  );
  expect(screen.getAllByRole("rowheader")).toHaveLength(2);
  expect(screen.queryByLabelText("全部类别概率差矩阵")).toBeNull();
  expect(screen.getByRole("status").textContent).toContain("17 个百分点");
  view.rerender(
    <CategoryProbabilityExplorer
      value={nominal}
      variable="x"
      selected={1}
      onSelect={vi.fn()}
    />,
  );
  expect(screen.getAllByRole("status")).toHaveLength(1);
  const difference = screen.getByRole("status");
  expect(within(difference).getByText("目标").closest("dl")!.textContent).toBe(
    "目标甲",
  );
  expect(within(difference).getByText("参照").closest("dl")!.textContent).toBe(
    "参照乙",
  );
  expect(screen.getByRole("status").textContent).toContain("-15 个百分点");
  expect(screen.getByRole("button", { name: "反向查看 乙 − 甲" })).toBeTruthy();
});

it("keeps nominal source order instead of sorting by probability", () => {
  const nominal = nominalWithThreeLevels();
  render(
    <CategoryProbabilityExplorer
      value={nominal}
      variable="x"
      selected={0}
      onSelect={vi.fn()}
    />,
  );
  expect(screen.getByText("此次结果没有保存两端的实际观察量。")).toBeTruthy();
  expect(screen.queryByText("分组观察明细")).toBeNull();
  expect(screen.queryByText("端点概率与观察明细")).toBeNull();
  expect(
    within(
      screen.getByRole("table", {
        name: "后验中位数 · 圆点表示逐项95%等尾后验区间不包含0",
      }),
    )
      .getAllByRole("rowheader")
      .map((item) => item.textContent),
  ).toEqual(["甲", "乙", "丙"]);
});
it("navigates saved matrix cells in two dimensions without changing the selected comparison", () => {
  const levels = ["a", "b", "c", "d"].map(code => ({ code_id: code, label: code }));
  const pairs = [["a", "b"], ["a", "d"], ["d", "b"]];
  const differences = pairs.map(([from, to]) => ({
    ...value.category_probabilities!.result!.differences[0],
    from_code_id: from, to_code_id: to, posterior: posterior(.12),
  }));
  const select = vi.fn();
  render(<CategoryDifferenceMatrix levels={levels} differences={differences}
    selectedCells={[{ from_code_id: "a", to_code_id: "b" }]} current={differences[0]} onSelectCells={select} />);
  const [ab, ad, db] = within(screen.getByRole("table")).getAllByRole("button");
  expect([ab.tabIndex, ad.tabIndex, db.tabIndex]).toEqual([0, -1, -1]);
  ab.focus();
  fireEvent.keyDown(ab, { key: "ArrowRight" });
  expect(document.activeElement).toBe(ad);
  expect(screen.getByText(/d − a · 12 个百分点/)).toBeTruthy();
  fireEvent.keyDown(ad, { key: "Home" });
  fireEvent.keyDown(ab, { key: "ArrowDown" });
  expect(document.activeElement).toBe(db);
  expect(select).not.toHaveBeenCalled();
  fireEvent.keyDown(db, { key: "Enter", shiftKey: true });
  expect(select).toHaveBeenCalledWith([{ from_code_id: "a", to_code_id: "b" }, { from_code_id: "d", to_code_id: "b" }]);
});

it("orders both matrix axes by the frozen ordinal scale", () => {
  const saved = nominalWithThreeLevels();
  const term = saved.input.terms[0];
  if (term.kind === "continuous") throw new Error("category fixture required");
  term.kind = "ordinal";
  term.ordered_code_ids = ["c", "b", "a"];
  render(
    <CategoryProbabilityExplorer
      value={saved}
      variable="x"
      selected={0}
      onSelect={vi.fn()}
    />,
  );
  const matrix = within(screen.getByRole("region", { name: "类别概率差比较" }));
  expect(
    matrix.getAllByRole("rowheader").map((cell) => cell.textContent),
  ).toEqual(["丙", "乙", "甲"]);
  expect(
    matrix
      .getAllByRole("columnheader")
      .slice(1)
      .map((cell) => cell.textContent),
  ).toEqual(["丙", "乙", "甲"]);
});

it("maps matrix column-minus-row to the original saved directed contrast without subtracting category medians", () => {
  const nominal = nominalWithThreeLevels();
  const support = {
    languages: 3,
    observations: 5,
    weight_sum: 3,
  };
  nominal.category_probabilities!.result!.categories[1].observation_support = {
    total: support,
    by_family: { Austronesian: support },
    by_society_area: {},
    note: "使用原观察。",
  };
  const onSelect = vi.fn();
  const view = render(
    <CategoryProbabilityExplorer
      value={nominal}
      variable="x"
      selected={0}
      onSelect={onSelect}
    />,
  );
  const forward = screen.getByRole("button", {
    name: /乙 − 甲：17 个百分点；95%/,
  });
  expect(forward.title).toContain("[15, 19]");
  expect(forward.textContent).toContain("●");
  expect(forward.style.getPropertyValue("--matrix-fill")).toBe(
    effectColors.positive,
  );
  const reverse = screen.getByRole<HTMLButtonElement>("button", {
    name: /甲 − 乙：-15 个百分点/,
  });
  expect(reverse.textContent).toContain("●");
  expect(reverse.style.getPropertyValue("--matrix-fill")).toBe(
    effectColors.negative,
  );
  expect(
    screen.getByRole("img", { name: /^乙：35%/ }).getAttribute("color"),
  ).toBe(categoryColor("b", "x"));
  expect(forward.getAttribute("aria-pressed")).toBe("true");
  const reading = screen.getByRole("region", { name: "所选概率差" });
  expect(reading.nextElementSibling).toBe(
    screen.getByRole("region", { name: "类别概率差比较" }),
  );
  expect(
    within(reading).getByRole("heading", { name: "乙 比 甲 高" }),
  ).toBeTruthy();
  expect(within(reading).getByText("+17")).toBeTruthy();
  expect(
    within(reading).getByText("95% 等尾后验区间 [15, 19] 个百分点"),
  ).toBeTruthy();
  openDifferenceChart();
  expect(
    screen.getByRole("status", { name: "当前概率差" }).textContent,
  ).toContain("模型估计，“乙”类别下事件概率比“甲”类别下高约 17 个百分点。");
  fireEvent.click(
    screen.getByRole("button", { name: /甲 − 乙：-15 个百分点；95%/ }),
  );
  expect(onSelect).toHaveBeenCalledWith(1);
  view.rerender(
    <CategoryProbabilityExplorer
      value={nominal}
      variable="x"
      selected={1}
      onSelect={onSelect}
    />,
  );
  const matrixReading = screen.getByRole("region", { name: "类别概率差比较" });
  const probabilities = screen.getByRole("region", {
    name: "原保存类别概率与概率差",
  });
  const selectedInterval = within(probabilities).getByRole("status", {
    name: "当前概率差",
  });
  expect(
    within(selectedInterval).getByText("目标").closest("dl")!.textContent,
  ).toBe("目标甲");
  expect(
    within(selectedInterval).getByText("参照").closest("dl")!.textContent,
  ).toBe("参照乙");
  expect(selectedInterval.textContent).toContain("[-17, -13] 个百分点");
  expect(selectedInterval.textContent).toContain(
    "模型估计，“甲”类别下事件概率比“乙”类别下低约 15 个百分点。",
  );
  expect(within(matrixReading).getAllByRole("table")).toHaveLength(1);
  const comparison = within(probabilities).getByRole("region", {
    name: "所选概率差",
  });
  const supportTable = within(comparison).getByRole("table", {
    name: "端点观察支持",
  });
  expect(
    within(supportTable).getByRole("row", { name: "语言数 未保存 3" }),
  ).toBeTruthy();
  expect(
    within(supportTable).getByRole("row", { name: "贡献数 未保存 5" }),
  ).toBeTruthy();
  expect(within(supportTable).getByRole("row", { name: "权重和 未保存 3" })).toBeTruthy();
  expect(within(supportTable).getByRole("columnheader", { name: "参照 · 乙" })).toBeTruthy();
  const endpointDetails = within(comparison)
    .getByText("分组观察明细")
    .closest("details")!;
  expect(endpointDetails.open).toBe(false);
  expect(supportTable.nextElementSibling).toBe(endpointDetails);
  endpointDetails.open = true;
  expect(endpointDetails.textContent).not.toContain("20%");
  expect(endpointDetails.textContent).not.toContain("35%");
  expect(within(endpointDetails).getByText("语系 · Austronesian")).toBeTruthy();
  expect(
    within(probabilities).getByRole("rowheader", { name: "甲 目标" }),
  ).toBeTruthy();
  expect(
    within(probabilities).getByRole("rowheader", { name: "乙 参照" }),
  ).toBeTruthy();
  expect(
    within(comparison).queryByRole("button", { name: "参照与数值" }),
  ).toBeNull();
  expect(
    within(probabilities).getByRole("button", { name: "参照与数值" }),
  ).toBeTruthy();
});

it("quotes the initial directed cell and keeps probability choices linked to the matrix", () => {
  const nominal = nominalWithThreeLevels();
  const identity = {
    kind: "result",
    result_handle: "result-handle",
    input_id: "input",
    content_result_id: "result",
  } as const;
  render(
    <CategoryProbabilityExplorer
      value={nominal}
      variable="x"
      selected={0}
      onSelect={vi.fn()}
      research="study"
      discussionReference={{ ...identity, contrast_index: 0 }}
    />,
  );
  const quote = screen.getByRole("button", { name: "引用到讨论" });
  const attach = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attach, { once: true });
  fireEvent.click(quote);
  expect(attach.mock.calls[0][0].detail).toEqual({
    researchId: "study",
    references: [
      {
        ...identity,
        category_difference_selection: {
          variable_id: "x",
          cells: [{ from_code_id: "a", to_code_id: "b" }],
        },
      },
    ],
  });
  fireEvent.click(screen.getByRole("button", { name: "选择目标类别 甲" }));
  expect(
    screen.getByRole("button", { name: /甲 − 乙：-15/, pressed: true }),
  ).toBeTruthy();
  expect(screen.getByRole("heading", { name: "甲 比 乙 低" })).toBeTruthy();
  expect(screen.getByRole("rowheader", { name: "乙 参照" })).toBeTruthy();
});

it("box-selects saved directed cells, toggles and adds cells, and attaches the exact selection", () => {
  const saved = nominalWithThreeLevels();
  type Selection = components["schemas"]["CategoryDifferenceSelection"];
  function Reader({ restored }: { restored?: Selection }) {
    const [selection, setSelection] = useState(restored);
    return (
      <CategoryProbabilityExplorer
        value={saved}
        variable="x"
        selected={0}
        onSelect={vi.fn()}
        research="study"
        categorySelection={selection}
        onCategorySelection={setSelection}
        categoryDiscussionReference={
          selection && {
            kind: "result",
            result_handle: "result",
            input_id: "input",
            content_result_id: "result",
            category_difference_selection: selection,
          }
        }
      />
    );
  }
  const view = render(<Reader />);
  const matrix = screen.getByRole("region", { name: "类别概率差比较" });
  const viewport = within(matrix).getByLabelText("浏览完整概率差矩阵");
  const forward = within(matrix).getByRole("button", { name: /乙 − 甲：17/ });
  const reverse = within(matrix).getByRole("button", { name: /甲 − 乙：-15/ });
  const bounds = (
    element: Element,
    x: number,
    y: number,
    width: number,
    height: number,
  ) => {
    vi.spyOn(element, "getBoundingClientRect").mockReturnValue({
      x,
      y,
      width,
      height,
      left: x,
      top: y,
      right: x + width,
      bottom: y + height,
      toJSON: () => ({}),
    });
  };
  bounds(viewport, 0, 0, 300, 200);
  bounds(forward, 100, 30, 30, 30);
  bounds(reverse, 60, 65, 30, 30);
  function dragEvent(
    kind: "pointerDown" | "pointerMove" | "pointerUp",
    target: Element,
    x: number,
    y: number,
  ) {
    const event = createEvent[kind](target);
    Object.assign(event, {
      button: 0,
      pointerId: 1,
      pointerType: "mouse",
      clientX: x,
      clientY: y,
    });
    fireEvent(target, event);
  }
  dragEvent("pointerDown", forward, 123, 40);
  dragEvent("pointerMove", viewport, 65, 84);
  expect(viewport.querySelector(".category-matrix-marquee")).toBeTruthy();
  dragEvent("pointerUp", viewport, 65, 84);
  fireEvent.click(forward, { detail: 1 });
  expect(forward.getAttribute("aria-pressed")).toBe("true");
  const reading = screen.getByRole("region", { name: "所选概率差" });
  expect(reading.nextElementSibling).toBe(
    screen.getByRole("region", { name: "类别概率差比较" }),
  );
  expect(
    within(reading).getByRole("heading", { name: "乙 比 甲 高" }),
  ).toBeTruthy();
  expect(within(reading).getByText("+17")).toBeTruthy();
  expect(
    within(reading).getByText("95% 等尾后验区间 [15, 19] 个百分点"),
  ).toBeTruthy();
  openDifferenceChart();
  expect(reverse.getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(forward, { ctrlKey: true });
  expect(forward.getAttribute("aria-pressed")).toBe("false");
  fireEvent.click(forward, { shiftKey: true });
  const attach = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attach, { once: true });
  const quote = within(
    screen.getByRole("region", { name: "所选概率差" }),
  ).getByRole("button", { name: "引用到讨论 所选 2 格" });
  const setData = vi.fn();
  fireEvent.dragStart(quote, { dataTransfer: { setData } });
  fireEvent.click(quote);
  const selected = {
    variable_id: "x",
    cells: [
      { from_code_id: "b", to_code_id: "a" },
      { from_code_id: "a", to_code_id: "b" },
    ],
  };
  const reference = {
    kind: "result",
    result_handle: "result",
    input_id: "input",
    content_result_id: "result",
    category_difference_selection: selected,
  };
  expect(attach.mock.calls[0][0].detail).toEqual({
    researchId: "study",
    references: [reference],
  });
  const drag = setData.mock.calls.find(
    ([mime]) => mime === RESEARCH_ELEMENT_MIME,
  )!;
  expect(JSON.parse(drag[1])).toEqual({
    researchId: "study",
    references: [reference],
  });
  view.unmount();
  render(<Reader restored={selected} />);
  expect(
    screen.getByRole("button", { name: /乙 − 甲：17/, pressed: true }),
  ).toBeTruthy();
  expect(
    screen.getByRole("button", { name: /甲 − 乙：-15/, pressed: true }),
  ).toBeTruthy();
});
it("uses the intervals of every saved direction of this X to keep one readable axis", () => {
  const nominal = nominalWithThreeLevels();
  const differences = nominal.category_probabilities!.result!.differences;
  differences[1].posterior = posterior(-0.45);
  differences.push({
    ...differences[0],
    variable_id: "other-x",
    posterior: posterior(0.95),
  });
  const view = render(
    <CategoryProbabilityExplorer
      value={nominal}
      variable="x"
      selected={0}
      onSelect={vi.fn()}
    />,
  );
  openDifferenceChart();
  const status = () =>
    within(screen.getByRole("status", { name: "当前概率差" }));
  const chart = () => status().getByRole("img");
  const intervalStart = () =>
    Number.parseFloat(
      chart().querySelector(".probability-interval")?.getAttribute("x1") ?? "",
    );
  expect(status().getByText("−50")).toBeTruthy();
  expect(status().getByText("+50")).toBeTruthy();
  expect(chart().querySelector(".probability-zero")?.getAttribute("x1")).toBe(
    "50%",
  );
  expect(intervalStart()).toBeCloseTo(64.4);
  view.rerender(
    <CategoryProbabilityExplorer
      value={nominal}
      variable="x"
      selected={1}
      onSelect={vi.fn()}
    />,
  );
  expect(status().getByText("−50")).toBeTruthy();
  expect(status().getByText("+50")).toBeTruthy();
  expect(chart().querySelector(".probability-zero")?.getAttribute("x1")).toBe(
    "50%",
  );
  expect(intervalStart()).toBeCloseTo(4.88);
});
it.each([0, 0.02, -0.02])(
  "leaves intervals containing or touching zero unmarked (median %s) and unsaved directions explicit",
  (median) => {
    const nominal = nominalWithThreeLevels();
    nominal.category_probabilities!.result!.differences = [
      {
        variable_id: "x",
        from_code_id: "a",
        to_code_id: "b",
        posterior: posterior(median),
      },
    ];
    render(
      <CategoryProbabilityExplorer
        value={nominal}
        variable="x"
        selected={0}
        onSelect={vi.fn()}
      />,
    );
    const cell = screen.getByRole("button", { name: /乙 − 甲：.*区间包含0/ });
    expect(screen.getByText(/95% 等尾后验区间 \[/)).toBeTruthy();
    const summary = document.querySelector(".category-contrast-summary")!;
    expect(summary.textContent).toContain(median === 0 ? "区间跨零" : "区间端点为零");
    expect(summary.textContent?.match(/方向仍不确定/g)).toHaveLength(1);
    if (median === 0) {
      openDifferenceChart();
      expect(
        screen.getByRole("status", { name: "当前概率差" }).textContent,
      ).toContain("模型估计，“乙”与“甲”两类的事件概率相差 0 个百分点。");
    }
    expect(cell.textContent).not.toContain("●");
    expect(cell.style.getPropertyValue("--matrix-fill")).toBe(
      median === 0
        ? effectColors.zero
        : median < 0
          ? effectColors.negative
          : effectColors.positive,
    );
    expect(screen.getAllByText("未保存")).toHaveLength(5);
    expect(screen.queryByRole("button", { name: /甲 − 乙：/ })).toBeNull();
  },
);
it("keeps all twelve categories on one shared scale without paging", () => {
  const many = structuredClone(value);
  const levels = Array.from({ length: 12 }, (_, i) => ({
    source: {
      source_preparation_id: "synthetic",
      artifact: "preparation" as const,
      pointer: `/levels/${i}`,
    },
    code_id: `c${i}`,
    label: `类别${i}`,
  }));
  const term = many.input.terms[0];
  if (term.kind === "continuous") throw new Error("category fixture required");
  term.levels = levels;
  term.ordered_code_ids = levels.map((item) => item.code_id);
  many.category_probabilities!.result!.categories = levels.map((item) => ({
    variable_id: "x",
    code_id: item.code_id,
    posterior: posterior(0.3),
  }));
  render(
    <CategoryProbabilityExplorer
      value={many}
      variable="x"
      selected={0}
      onSelect={vi.fn()}
    />,
  );
  expect(screen.getAllByRole("rowheader")).toHaveLength(12);
  expect(screen.getAllByRole("img")).toHaveLength(13);
  expect(screen.queryByRole("button", { name: "下一页" })).toBeNull();
  expect(screen.getByRole("status").textContent).toContain("95% 等尾后验区间");
});

it.each([
  [-0.10742, "低约 11", "-10.742"],
  [0.000002, "高约 0.0002", "2e-4"],
])(
  "summarizes the event in plain language and keeps the exact displayed contrast (%s)",
  (median, rounded, technical) => {
    const nominal = nominalWithThreeLevels();
    nominal.input.outcome = {
      event: { code_id: "raw-event", label: "有声调" },
    } as Saved["input"]["outcome"];
    nominal.category_probabilities!.result!.differences[0].posterior =
      posterior(median);
    render(
      <CategoryProbabilityExplorer
        value={nominal}
        variable="x"
        selected={0}
        onSelect={vi.fn()}
      />,
    );
    const difference = openDifferenceChart();
    const lead = within(difference).getByText(
      `模型估计，“乙”类别下“有声调”的概率比“甲”类别下${rounded} 个百分点。`,
    );
    expect(lead.textContent).not.toContain("raw-event");
    expect(difference.textContent).toContain(
      `后验中位数 ${technical} 个百分点 · 95% 等尾后验区间`,
    );
  },
);
