// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  TransformEditor,
  TransformDistribution,
  TransformProvenance,
} from "./TransformEditor";
import { workspaceApi } from "../../shared/api/workspace";
import type { TransformSummary } from "../../shared/api/workspace";
vi.mock("../../shared/api/workspace", () => ({
  workspaceApi: { transformProduct: vi.fn() },
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
function selectCategories(...names: string[]) {
  for (const name of names)
    fireEvent.click(screen.getByLabelText(`选择原类别 ${name}`));
}
const mergeCodes = ["甲", "乙", "丙"].map((Name, i) => ({
  ID: String(i),
  Name,
}));
function chooseMerge() {
  fireEvent.change(screen.getByLabelText("加工工具"), {
    target: { value: "category_merge" },
  });
}

it("browses tool families without creating a draft or forgetting an existing rule", () => {
  const onEditorState = vi.fn();
  const props = {
    numeric: false, codes: mergeCodes, busy: false, execute: vi.fn(), onEditorState,
    inputs: [{ id: "source", name: "语序", numeric: false }],
  };
  render(<TransformEditor {...props} />);
  const categories = screen.getByRole("button", { name: "类别整理" });
  const combine = screen.getByRole("button", { name: "指标构造" });
  fireEvent.click(combine);
  expect(screen.getByRole("button", { name: /^公式/ })).toBeTruthy();
  fireEvent.click(categories);
  expect(onEditorState).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: /^二值事件/ }));
  fireEvent.click(screen.getByLabelText("事件类别 乙"));
  onEditorState.mockClear();
  fireEvent.click(combine);
  fireEvent.click(categories);
  expect(screen.getByLabelText("事件类别 乙")).toHaveProperty("checked", true);
  expect(onEditorState).not.toHaveBeenCalled();
  fireEvent.click(combine);
  fireEvent.click(screen.getByRole("button", { name: /^公式/ }));
  expect(onEditorState).toHaveBeenCalledTimes(1);
});

it("keeps the referenced and executed mapping in sync with the actual groups", () => {
  const onEditorState = vi.fn();
  const onLayoutChange = vi.fn();
  const execute = vi.fn();
  render(
    <TransformEditor
      numeric={false} codes={mergeCodes} busy={false}
      {...{ onEditorState, onLayoutChange, execute }}
    />,
  );
  chooseMerge();
  expect(onEditorState.mock.lastCall?.[1]).toBeNull();
  onEditorState.mockClear();
  onLayoutChange.mockClear();
  selectCategories("甲");
  expect(onEditorState).not.toHaveBeenCalled();
  expect(onLayoutChange).not.toHaveBeenCalled();
  fireEvent.click(screen.getByLabelText("加入此类 新类别1"));
  expect(onEditorState.mock.lastCall?.[1].method.mapping[0].from_code).toBe("0");
  fireEvent.change(screen.getByLabelText("目标类别名称 1"), {target: {value: "合并类"}});
  selectCategories("乙");
  fireEvent.click(screen.getByLabelText("加入此类 合并类"));
  fireEvent.click(screen.getByRole("button", {name: "生成并保存到研究"}));
  const [editor, draft] = onEditorState.mock.lastCall!;
  expect(draft.method.mapping).toEqual([
    { from_code: "0", to_code: "merged_1", label: "合并类" },
    { from_code: "1", to_code: "merged_1", label: "合并类" },
  ]);
  expect(JSON.parse(editor).method).toEqual(draft.method);
  expect(execute).toHaveBeenCalledWith(draft);
  fireEvent.click(screen.getByLabelText("新增目标类别"));
  expect(onEditorState.mock.lastCall?.[1]).toBeNull();
});

it("previews original objects by category before creating a separate material", () => {
  const execute = vi.fn();
  const source = {
    descriptive: {
      basis: "language_equal",
      variables: [
        {
          valid_units: 1376,
          excluded_units: 1286,
          categories: [
            { code: "0", weight: 564 },
            { code: "1", weight: 623 },
            { code: "2", weight: 189 },
          ],
        },
      ],
    },
  } as never;
  render(
    <TransformEditor
      numeric={false}
      codes={mergeCodes}
      source={source}
      busy={false}
      execute={execute}
      inputs={[
        { id: "saved", name: "语序", sourceNumber: "WALS 81A", numeric: false },
      ]}
    />,
  );
  expect(screen.getByText("WALS 81A")).toBeTruthy();
  expect(screen.queryByText("x1")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /^二值事件/ }));
  expect(
    screen.getByLabelText("事件类别 丙").closest("label")?.textContent,
  ).toContain("189");
  fireEvent.click(screen.getByLabelText("事件类别 甲"));
  expect(screen.getByText("564 种语言记为 1")).toBeTruthy();
  expect(screen.getByText("812 种语言记为 0")).toBeTruthy();
  expect(screen.getByText("另有 1,286 种语言不参与编码")).toBeTruthy();
  fireEvent.click(screen.getByLabelText("事件类别 丙"));
  expect(screen.getByText("753 种语言记为 1")).toBeTruthy();
  expect(screen.getByText("623 种语言记为 0")).toBeTruthy();
  expect(execute).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "生成并保存到研究" }));
  expect(execute).toHaveBeenCalledOnce();
  expect(execute.mock.calls[0][0].method.selected_codes).toEqual(["0", "2"]);
});

it("does not call the weights of paired observations original language counts", () => {
  render(
    <TransformEditor
      numeric={false}
      codes={mergeCodes}
      busy={false}
      execute={vi.fn()}
      source={
        {
          descriptive: {
            basis: "language_equal_paired",
            variables: [
              { valid_units: 2, categories: [{ code: "0", weight: 2 }] },
            ],
          },
        } as never
      }
    />,
  );
  fireEvent.change(screen.getByLabelText("加工工具"), {
    target: { value: "binary" },
  });
  fireEvent.click(screen.getByLabelText("事件类别 甲"));
  expect(screen.queryByText(/种语言记为/)).toBeNull();
  expect(screen.getByLabelText("甲 加工后的值").textContent).toBe("1");
});

it("starts with an editable target area and submits a single-member recoding without changing other categories", () => {
  const execute = vi.fn();
  const source = {
    descriptive: {
      basis: "society_equal",
      variables: [
        {
          valid_units: 12,
          categories: [
            { code: "a", weight: 7 },
            { code: "b", weight: 5 },
          ],
        },
      ],
    },
  } as never;
  render(
    <TransformEditor
      numeric={false}
      codes={[
        { ID: "a", Name: "甲" },
        { ID: "b", Name: "乙" },
        { ID: "merged_1", Name: "原有类别" },
      ]}
      source={source}
      busy={false}
      execute={execute}
    />,
  );
  chooseMerge();
  expect(screen.getByRole("group", { name: "目标类别 新类别1" })).toBeTruthy();
  expect(screen.getByText("拖入类别")).toBeTruthy();
  const generate = screen.getByRole("button", { name: "生成并保存到研究" });
  expect((generate as HTMLButtonElement).disabled).toBe(true);
  expect(
    screen.getByLabelText("选择原类别 甲").closest("label")?.textContent,
  ).toContain("7");
  selectCategories("甲");
  fireEvent.click(screen.getByRole("button", { name: "加入此类 新类别1" }));
  fireEvent.change(screen.getByLabelText("目标类别名称 1"), {
    target: { value: "重命名类别" },
  });
  selectCategories("乙");
  expect(
    (screen.getByLabelText("选择原类别 乙") as HTMLInputElement).checked,
  ).toBe(true);
  expect((generate as HTMLButtonElement).disabled).toBe(false);
  expect(execute).not.toHaveBeenCalled();
  fireEvent.click(generate);
  expect(execute.mock.calls[0][0].method.mapping).toEqual([
    { from_code: "a", to_code: "merged_2", label: "重命名类别" },
  ]);
});

it("directly drags an unchecked category and carries the whole selection when dragging a checked category", () => {
  const execute = vi.fn();
  render(
    <TransformEditor
      numeric={false}
      codes={mergeCodes}
      busy={false}
      execute={execute}
    />,
  );
  chooseMerge();
  selectCategories("甲", "乙");
  fireEvent.click(screen.getByRole("button", { name: "加入此类 新类别1" }));
  fireEvent.click(screen.getByRole("button", { name: "新增目标类别" }));
  const target = screen.getByRole("group", { name: "目标类别 新类别2" });
  const payload = new Map<string, string>();
  const dataTransfer = {
    types: ["application/x-grammosaic-category"],
    setData: (type: string, data: string) => payload.set(type, data),
    getData: (type: string) => payload.get(type) ?? "",
  };
  fireEvent.dragStart(
    screen.getByLabelText("选择原类别 丙").closest("label")!,
    { dataTransfer },
  );
  expect(JSON.parse(payload.get("application/x-grammosaic-category")!)).toEqual(
    ["2"],
  );
  fireEvent.dragOver(target, { dataTransfer });
  expect(target.className).toContain("is-drag-over");
  fireEvent.drop(target, { dataTransfer });
  expect(target.className).not.toContain("is-drag-over");
  expect(
    within(target).getByRole("button", { name: "移出成员 丙" }),
  ).toBeTruthy();
  selectCategories("甲", "乙");
  fireEvent.dragStart(
    screen.getByLabelText("选择原类别 甲").closest("label")!,
    { dataTransfer },
  );
  expect(JSON.parse(payload.get("application/x-grammosaic-category")!)).toEqual(
    ["0", "1"],
  );
  fireEvent.drop(target, { dataTransfer });
  expect(
    within(screen.getByRole("group", { name: "目标类别 新类别1" })).getByText(
      "拖入类别",
    ),
  ).toBeTruthy();
  expect(screen.getAllByRole("button", { name: "移出成员 甲" })).toHaveLength(
    1,
  );
  const generate = screen.getByRole("button", { name: "生成并保存到研究" });
  expect((generate as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "删除目标类别 新类别1" }));
  fireEvent.click(generate);
  expect(execute.mock.calls[0][0].method.mapping).toEqual([
    { from_code: "2", to_code: "merged_2", label: "新类别2" },
    { from_code: "0", to_code: "merged_2", label: "新类别2" },
    { from_code: "1", to_code: "merged_2", label: "新类别2" },
  ]);
});

it("moves selected members between targets and keeps empty or unnamed targets explicit until repaired or deleted", () => {
  const execute = vi.fn();
  render(
    <TransformEditor
      numeric={false}
      codes={mergeCodes}
      busy={false}
      execute={execute}
    />,
  );
  chooseMerge();
  selectCategories("甲", "乙");
  fireEvent.click(screen.getByRole("button", { name: "加入此类 新类别1" }));
  fireEvent.click(screen.getByRole("button", { name: "新增目标类别" }));
  selectCategories("乙");
  fireEvent.click(screen.getByRole("button", { name: "加入此类 新类别2" }));
  expect(
    within(screen.getByRole("group", { name: "目标类别 新类别1" })).queryByRole(
      "button",
      { name: "移出成员 乙" },
    ),
  ).toBeNull();
  expect(
    screen.getByLabelText("选择原类别 乙").closest("label")?.textContent,
  ).toContain("新类别2");
  const generate = screen.getByRole("button", { name: "生成并保存到研究" });
  expect((generate as HTMLButtonElement).disabled).toBe(false);
  fireEvent.change(screen.getByLabelText("目标类别名称 2"), {
    target: { value: " " },
  });
  expect((generate as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("目标类别名称 2"), {
    target: { value: "第二类" },
  });
  fireEvent.click(screen.getByRole("button", { name: "移出成员 乙" }));
  expect((generate as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getByRole("group", { name: "目标类别 第二类" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "删除目标类别 第二类" }));
  fireEvent.click(generate);
  expect(execute.mock.calls[0][0].method.mapping).toEqual([
    { from_code: "0", to_code: "merged_1", label: "新类别1" },
  ]);
});

it("restores the saved semantic category mapping without executing it", () => {
  const execute = vi.fn();
  render(
    <TransformEditor
      numeric={false}
      codes={mergeCodes}
      busy={false}
      execute={execute}
      initialDraft={{
        method: {
          kind: "category_merge",
          mapping: [{ from_code: "0", to_code: "target", label: "保存组" }],
        },
        estimation_basis: "variable",
        name: "产物",
      }}
    />,
  );
  expect(screen.getByRole("group", { name: "目标类别 保存组" })).toBeTruthy();
  expect(screen.getByLabelText("产物名称")).toHaveProperty("value", "产物");
  expect(execute).not.toHaveBeenCalled();
});

it("rejects unknown dropped source categories without clearing an incomplete target", () => {
  render(
    <TransformEditor
      numeric={false}
      codes={mergeCodes}
      busy={false}
      execute={vi.fn()}
    />,
  );
  chooseMerge();
  const target = screen.getByRole("group", { name: "目标类别 新类别1" });
  fireEvent.drop(target, {
    dataTransfer: { getData: () => JSON.stringify(["source-missing-code"]) },
  });
  expect(within(target).getByText("拖入类别")).toBeTruthy();
  expect(
    (
      screen.getByRole("button", {
        name: "生成并保存到研究",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
});

it("draws supplied bins without estimating quantiles or producing a fictitious product", () => {
  const source = {
    descriptive: {
      variables: [
        {
          variable_id: "x",
          kind: "continuous",
          valid_units: 8,
          excluded_units: 2,
          weight: 8,
          histogram: [
            { lower: 1, upper: 5, weight: 3 },
            { lower: 5, upper: 10, weight: 5 },
          ],
        },
      ],
    },
  } as never;
  render(
    <TransformEditor
      numeric
      codes={[]}
      busy={false}
      source={source}
      execute={vi.fn()}
    />,
  );
  fireEvent.change(screen.getByLabelText("加工工具"), {
    target: { value: "numeric" },
  });
  expect(screen.queryByRole("img")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "原分布" }));
  let graph = screen.getByRole("img", { name: "原分布直方图" });
  expect(graph.querySelectorAll("rect")).toHaveLength(2);
  expect(graph.querySelectorAll("[stroke-dasharray]")).toHaveLength(0);
  expect(screen.queryByLabelText("尚未生成实际产物")).toBeNull();
  expect(screen.queryByRole("img", { name: /实际 X′/ })).toBeNull();
});

it("keeps missing and undefined counts attached to the actual supplied distribution", () => {
  render(
    <TransformDistribution
      label="实际 X′"
      value={{
        variable_id: "actual-product",
        column_id: "actual-product",
        kind: "continuous",
        valid_units: 7,
        excluded_units: 3,
        weight: 7,
        histogram: [],
        exclusion_reasons: { transform_undefined: 2, source_missing: 1 },
      }}
    />,
  );
  expect(screen.getByText("加工后无法定义 2")).toBeTruthy();
  expect(screen.getByText("来源缺失 1")).toBeTruthy();
  expect(screen.getByText(/有效原对象 7/)).toBeTruthy();
});

it("labels only shared scopes once and keeps focus when choosing a tool and returning", async () => {
  const editor = (scope: string) => (
    <TransformEditor
      numeric
      codes={[]}
      busy={false}
      execute={vi.fn()}
      inputs={[
        { id: "a", name: "同名指标", numeric: true, scopeLabel: "全部来源" },
        { id: "b", name: "同名指标", numeric: true, scopeLabel: scope },
      ]}
    />
  );
  const { rerender } = render(editor("全部来源"));
  const inputs = within(screen.getByLabelText("加工输入"));
  expect(inputs.getAllByText("全部来源")).toHaveLength(1);
  rerender(editor("排除 Tupian"));
  expect(inputs.getByText("全部来源").parentElement?.textContent).toContain(
    "同名指标",
  );
  expect(inputs.getByText("排除 Tupian").parentElement?.textContent).toContain(
    "同名指标",
  );
  const firstTool = () => screen.getByRole("button", { name: /^公式/ });
  fireEvent.click(firstTool());
  const picker = screen.getByLabelText("加工工具");
  await waitFor(() => expect(document.activeElement).toBe(picker));
  fireEvent.change(picker, { target: { value: "" } });
  await waitFor(() => expect(document.activeElement).toBe(firstTool()));
  expect(screen.queryByLabelText("加工公式")).toBeNull();
});

it("builds a multi-input arithmetic formula with named tokens and shares the exact semantic method", () => {
  const execute = vi.fn(),
    change = vi.fn(),
    remove = vi.fn();
  render(
    <TransformEditor
      numeric
      codes={[]}
      busy={false}
      execute={execute}
      onDraftChange={change}
      onRemoveInput={remove}
      inputs={[
        { id: "dplace:a", name: "人口", numeric: true },
        { id: "dplace:b", name: "面积", numeric: true },
      ]}
    />,
  );
  expect(screen.getByLabelText("加工输入").textContent).toContain("人口");
  expect(screen.getByRole("button", { name: "降维" })).toBeTruthy();
  expect(screen.queryByLabelText("加工工具")).toBeNull();
  expect(screen.queryByText("x1")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /公式.*输入代号/ }));
  expect(
    within(screen.getByLabelText("加工输入")).getByText("x1"),
  ).toBeTruthy();
  expect(screen.getByText("请输入公式。")).toBeTruthy();
  expect(screen.getByLabelText("加工工具")).toHaveProperty("value", "formula");
  expect(screen.queryByRole("img")).toBeNull();
  expect(
    screen
      .getByLabelText("加工公式")
      .compareDocumentPosition(
        screen.getByRole("button", { name: "生成并保存到研究" }),
      ) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(screen.getByLabelText("加工公式")).toHaveProperty("value", "");
  expect(change).not.toHaveBeenCalled();
  expect(
    (
      screen.getByRole("button", {
        name: "生成并保存到研究",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "清空" }));
  fireEvent.click(
    within(screen.getByLabelText("公式变量")).getByRole("button", {
      name: /人口/,
    }),
  );
  fireEvent.click(
    within(screen.getByLabelText("公式运算符")).getByRole("button", {
      name: "/",
    }),
  );
  fireEvent.drop(screen.getByLabelText("加工公式"), {
    dataTransfer: { getData: () => "x2" },
  });
  expect(screen.queryByText("请输入公式。")).toBeNull();
  expect(screen.getByLabelText("加工公式")).toHaveProperty(
    "value",
    " x1 /  x2",
  );
  fireEvent.click(screen.getByRole("button", { name: "生成并保存到研究" }));
  expect(execute).toHaveBeenCalledWith({
    method: { kind: "formula", expression: " x1 /  x2", unit: "" },
    estimation_basis: "variable",
    name: null,
  });
  expect(change).toHaveBeenLastCalledWith(execute.mock.calls[0][0]);
  fireEvent.click(screen.getByRole("button", { name: "移除加工输入 面积" }));
  expect(remove).toHaveBeenCalledWith("dplace:b");
});

it("offers named numeric functions and explicit weighted composite input rows", () => {
  const execute = vi.fn();
  render(
    <TransformEditor
      numeric
      codes={[]}
      busy={false}
      execute={execute}
      inputs={[{ id: "a", name: "甲", numeric: true }]}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: /^对数尺度/ }));
  expect(
    Array.from(
      (screen.getByLabelText("对数底数") as HTMLSelectElement).options,
    ).map((o) => o.value),
  ).toEqual(["ln", "log10"]);
  fireEvent.change(screen.getByLabelText("对数底数"), {
    target: { value: "log10" },
  });
  fireEvent.click(screen.getByRole("button", { name: "生成并保存到研究" }));
  expect(execute.mock.calls[0][0].method).toEqual({
    kind: "numeric",
    function: "log10",
  });
  fireEvent.click(screen.getByRole("button", { name: "指标构造" }));
  fireEvent.click(screen.getByRole("button", { name: /^复合指标/ }));
  fireEvent.change(screen.getByLabelText("组合方式"), {
    target: { value: "weighted_mean" },
  });
  fireEvent.change(screen.getByLabelText("权重 甲"), {
    target: { value: "0" },
  });
  expect(screen.getByText(/权重不能为负/)).toBeTruthy();
  expect(
    screen.getByRole("button", { name: "生成并保存到研究" }),
  ).toHaveProperty("disabled", true);
  fireEvent.change(screen.getByLabelText("权重 甲"), {
    target: { value: "2" },
  });
  expect(screen.queryByText(/权重不能为负/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "生成并保存到研究" }));
  expect(execute.mock.calls.at(-1)![0].method).toEqual({
    kind: "composite",
    mode: "weighted_mean",
    weights: [2],
    unit: "",
  });
});

it("clears incompatible parameters when switching bin and composite methods", () => {
  const execute = vi.fn();
  render(
    <TransformEditor
      numeric
      codes={[]}
      busy={false}
      execute={execute}
      inputs={[{ id: "a", name: "甲", numeric: true }]}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: /^明确阈值分组/ }));
  expect(screen.queryByLabelText("分箱方法")).toBeNull();
  expect(
    (
      screen.getByRole("button", {
        name: "生成并保存到研究",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
  fireEvent.change(screen.getByLabelText("切点（逗号分隔）"), {
    target: { value: "2, 2" },
  });
  expect(screen.getByText(/切点，数值不能重复/)).toBeTruthy();
  fireEvent.change(screen.getByLabelText("切点（逗号分隔）"), {
    target: { value: "2, 8" },
  });
  fireEvent.click(screen.getByRole("button", { name: "生成并保存到研究" }));
  expect(execute.mock.calls[0][0].method).toEqual({
    kind: "bin",
    cutpoints: [2, 8],
  });
  fireEvent.change(screen.getByLabelText("切点（逗号分隔）"), {
    target: { value: "" },
  });
  expect(
    (
      screen.getByRole("button", {
        name: "生成并保存到研究",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "指标构造" }));
  fireEvent.click(screen.getByRole("button", { name: /^复合指标/ }));
  fireEvent.change(screen.getByLabelText("组合方式"), {
    target: { value: "weighted_mean" },
  });
  fireEvent.change(screen.getByLabelText("组合方式"), {
    target: { value: "mean" },
  });
  fireEvent.click(screen.getByRole("button", { name: "生成并保存到研究" }));
  expect(execute.mock.calls[1][0].method).toEqual({
    kind: "composite",
    mode: "mean",
    weights: null,
    unit: "",
  });
  fireEvent.change(screen.getByLabelText("组合方式"), {
    target: { value: "any" },
  });
  expect(screen.queryByLabelText("产物单位")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "生成并保存到研究" }));
  expect(execute.mock.calls.at(-1)![0].method).toEqual({
    kind: "composite",
    mode: "any",
    weights: null,
    unit: null,
  });
});

it("requires explicit scores for every category before sharing or generating an interval scale", () => {
  const execute = vi.fn(),
    change = vi.fn();
  render(
    <TransformEditor
      numeric={false}
      codes={mergeCodes}
      busy={false}
      execute={execute}
      onDraftChange={change}
    />,
  );
  fireEvent.change(screen.getByLabelText("加工工具"), {
    target: { value: "category_score" },
  });
  expect(change).not.toHaveBeenCalled();
  expect(screen.getByLabelText("赋分 甲")).toHaveProperty("value", "");
  fireEvent.change(screen.getByLabelText("赋分 甲"), {
    target: { value: "0" },
  });
  expect(screen.getByLabelText("赋分 乙")).toHaveProperty("value", "");
  expect(change).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("赋分 乙"), {
    target: { value: "20" },
  });
  fireEvent.change(screen.getByLabelText("赋分 丙"), {
    target: { value: "100" },
  });
  const generate = screen.getByRole("button", { name: "生成并保存到研究" });
  fireEvent.click(generate);
  expect(execute.mock.calls[0][0].method).toEqual({
    kind: "category_score",
    scores: [
      { code: "0", score: 0 },
      { code: "1", score: 20 },
      { code: "2", score: 100 },
    ],
  });
  fireEvent.change(screen.getByLabelText("赋分 甲"), {
    target: { value: "" },
  });
  expect(generate).toHaveProperty("disabled", true);
  fireEvent.click(generate);
  expect(execute).toHaveBeenCalledOnce();
});

it.each([
  [true, true, "pca"],
  [false, false, "mca"],
  [true, false, "famd"],
])(
  "offers and persists reduction appropriate to input kinds %s / %s",
  (first, second, algorithm) => {
    const execute = vi.fn();
    const change = vi.fn();
    render(
      <TransformEditor
        numeric={first}
        codes={[]}
        busy={false}
        execute={execute}
        onEditorState={change}
        inputs={[
          { id: "a", name: "输入甲", numeric: first },
          { id: "b", name: "输入乙", numeric: second },
        ]}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "降维" }));
    fireEvent.click(
      screen.getByRole("button", {
        name: /^降维 ?在共同有效样本上计算，查看各成分后再选择要保存的结果。$/,
      }),
    );
    expect(execute).not.toHaveBeenCalled();
    expect(change).toHaveBeenLastCalledWith(
      expect.any(String),
      expect.objectContaining({
        method: { kind: "reduction", algorithm },
        estimation_basis: "common_sample",
      }),
    );
    fireEvent.click(screen.getByRole("button", { name: "计算降维" }));
    expect(execute).toHaveBeenCalledWith(
      expect.objectContaining({
        method: { kind: "reduction", algorithm },
        estimation_basis: "common_sample",
      }),
    );
  },
);

it("limits measurement tools to explicit representations and restores a saved logarithm", () => {
  const execute = vi.fn();
  render(
    <TransformEditor
      numeric
      codes={[]}
      busy={false}
      execute={execute}
      initialDraft={{
        method: { kind: "numeric", function: "log10" },
        estimation_basis: "variable",
        name: "对数",
      }}
    />,
  );
  expect(
    screen
      .getByRole("button", { name: "测量表示" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
  expect(
    Array.from(
      (screen.getByLabelText("加工工具") as HTMLSelectElement).options,
    ).map((o) => o.value),
  ).toEqual(["", "affine", "numeric", "bin"]);
  expect(screen.queryByRole("button", { name: "尺度与敏感性" })).toBeNull();
  expect(screen.getByLabelText("对数底数")).toHaveProperty("value", "log10");
  expect(execute).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "指标构造" }));
  expect(screen.getByLabelText("加工工具")).toHaveProperty("value", "");
  expect(screen.queryByRole("button", { name: "生成并保存到研究" })).toBeNull();
  expect(execute).not.toHaveBeenCalled();
});

it("does not reinterpret or execute a reduction draft after input kinds change", () => {
  const execute = vi.fn(),
    change = vi.fn();
  render(
    <TransformEditor
      numeric
      codes={[]}
      busy={false}
      execute={execute}
      onDraftChange={change}
      inputs={[
        { id: "a", name: "连续", numeric: true },
        { id: "b", name: "类别", numeric: false },
      ]}
      initialDraft={{
        method: { kind: "reduction", algorithm: "pca" },
        estimation_basis: "common_sample",
      }}
    />,
  );
  expect(
    screen.getByRole("button", { name: "降维" }).getAttribute("aria-pressed"),
  ).toBe("true");
  const calculate = screen.getByRole("button", { name: "计算降维" });
  expect((calculate as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(calculate);
  expect(execute).not.toHaveBeenCalled();
  expect(change).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("加工工具"), {
    target: { value: "reduction" },
  });
  expect(change).toHaveBeenLastCalledWith(
    expect.objectContaining({
      method: { kind: "reduction", algorithm: "famd" },
    }),
  );
  expect(execute).not.toHaveBeenCalled();
  expect(screen.queryByText(/平衡各变量权重/)).toBeNull();
});

it("reads actual saved reduction scales and coefficients without exposing technical identities", async () => {
  const parameters = {
    component: 2,
    features: [
      {
        variable_id: "secret-input",
        label: "原输入",
        center: 7.25,
        scale: 3.5,
      },
    ],
    components: [[0.1], [0.75]],
  };
  const product = {
    name: "成分变量",
    measurement: { id: "secret-product" },
    input_variable_ids: ["secret-input"],
    input_materials: [{ measurement: { id: "secret-input" }, name: "原输入" }],
    method: { kind: "reduction", algorithm: "pca" },
    fixed_parameters: parameters,
    counts: { usable: 3 },
    estimation_scope: { sample_variables: ["secret-input"] },
  } as unknown as TransformSummary;
  vi.mocked(workspaceApi.transformProduct).mockResolvedValue({
    definition: {
      definition: "原成分定义",
      value_domain: { unit: "坐标" },
    },
    estimation_members: ["one", "two"],
    estimation_status: "estimated",
    application_members: ["one", "two", "missing"],
    observations: [{ value: 1 }, { value: null }],
    command: { method: product.method },
  } as never);
  render(
    <TransformProvenance
      product={product}
      research="r"
      inputNames={["原输入"]}
    />,
  );
  expect(screen.getByText(/要求这些材料都有值：原输入/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "查看保存的加工依据" }));
  await screen.findByText("原成分定义");
  expect(screen.getByText("7.25")).toBeTruthy();
  expect(screen.getByText("3.5")).toBeTruthy();
  expect(screen.getByText("0.75")).toBeTruthy();
  expect(screen.queryByText(/secret-/)).toBeNull();
  expect(document.querySelector("pre")).toBeNull();
});

it("presents code-generated measurement provenance without exposing technical identities", () => {
  const product = {
    name: "音位数",
    measurement: { id: "secret-product" },
    input_variable_ids: ["secret-input"],
    method: {
      kind: "code",
      run_id: "secret-run",
      artifact_name: "inventory.measurement.json",
      artifact_sha256: "secret-digest",
      input_file: "input.json",
    },
    fixed_parameters: {},
    counts: { usable: 7 },
    estimation_scope: null,
  } as unknown as TransformSummary;
  render(<TransformProvenance product={product} research="r" />);
  expect(screen.getByText("代码生成测量")).toBeTruthy();
  expect(screen.getByRole("button", { name: "查看原代码与产物" })).toBeTruthy();
  expect(screen.queryByText(/secret-/)).toBeNull();
  expect(screen.queryByText(/参数估计成员/)).toBeNull();
});
