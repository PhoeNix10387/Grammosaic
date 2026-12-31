// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { workspaceApi, type InquiryContent, type InquiryItem, type InquiryOverview, type Material } from "../../shared/api/workspace";
import type { MaterialReadingSummary } from "../../shared/materials";
import { InquiryEditor } from "./InquiryEditor";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

type Question = Extract<InquiryContent, { kind: "question" }>;
const reading = (id: string, version: string, area: string, interpretation: string): MaterialReadingSummary => ({
  material: {
    id, adoption: { id, digest: version.repeat(64) }, name: "动产继承",
    measurement: { id: "dplace:EA076", sha256: "1".repeat(64) },
    scope: { kind: "society", society_areas: [area] },
  },
  interpretation, source_declaration: !interpretation, basis: interpretation ? "查原始代码册" : null,
});
const original = reading("first", "a", "非洲", "单列复合码");
const current = reading("first", "b", "亚洲", "");
const other = reading("another", "c", "欧洲", "仅看父系继承");
const readings = new Map([original, current, other].map(r => [r.material.adoption!.digest, r]));
const adopted = {
  adoption: original.material.adoption!, role: "adopted" as const, purpose: "比较双数标记", reason: "与早期调查一致",
};
const content: Question = { kind: "question", text: "继承制度如何变化？", material_uses: [adopted] };
const item: InquiryItem = {
  id: "q1", version: 7, updated_at: "2026-12-26", origin: { actor: "user" }, content,
};
const overview: InquiryOverview = { items: [item], interest: null, measurements: [], analyses: [] };

function editor(materials: Material[] = [current.material, other.material]) {
  const props = {
    overview, research: "study", initial: item.id, materials, readings,
    onClose: vi.fn(), onRefresh: vi.fn(), onSaved: vi.fn(),
  };
  const save = vi.spyOn(workspaceApi, "saveInquiry").mockResolvedValue(item);
  return { props, save };
}

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const change = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

it("saves two distinct original data rows for one analysis without treating the header as a row", async () => {
  const { props, save } = editor();
  const original = { run_id: "first", artifact_name: "summary.csv" };
  const analysis = { id: "a", title: "分语系比较", tables: [original, { ...original, run_id: "later" }] };
  render(<InquiryEditor {...props} overview={{ ...overview, analyses: [analysis] }} />);
  fireEvent.click(screen.getByRole("checkbox", { name: "分语系比较" }));
  for (const [i, purpose] of ["全部语系", "至少两种语言的语系"].entries()) {
    if (i) fireEvent.click(button("添加另一项用途"));
    fireEvent.change(screen.getAllByLabelText("这项分析在这里有何用途")[i], { target: { value: purpose } });
    fireEvent.change(screen.getAllByLabelText(/直接打开的图表或选区/)[i], { target: { value: "0" } });
    fireEvent.change(screen.getAllByLabelText(/原表记录行号/)[i], { target: { value: i + 7 } });
  }
  fireEvent.click(button("保存"));
  await waitFor(() => expect(props.onSaved).toHaveBeenCalledOnce());
  expect(save.mock.calls[0][1].content).toMatchObject({
    uses: [
      { analysis_id: "a", purpose: "全部语系", table: { ...original, row_indices: [6] } },
      { analysis_id: "a", purpose: "至少两种语言的语系", table: { ...original, row_indices: [7] } },
    ],
  });
});

it("retains each existing chart selection and its own denominator while editing what it is used for", async () => {
  const { props, save } = editor();
  const file = { run_id: "earlier", artifact_name: "same.view.json" };
  const table = (reference_rows: number[]) => ({
    ...file, selection_ids: ["region"],
    member_focus: {
      role: "numerator" as const, run_id: "data", artifact_name: "original.csv", row_indices: [2], reference_rows,
    },
  });
  const uses = [
    { analysis_id: "a", purpose: "参照同一区域", table: table([0, 2]) },
    { analysis_id: "a", purpose: "参照全部", table: table([0, 1, 2, 3]) },
  ];
  const analysis = { id: "a", title: "分区", tables: [], figures: [{ ...file, title: "分布" }] };
  render(<InquiryEditor {...props} overview={{
    ...overview, items: [{ ...item, content: { ...content, uses } }], analyses: [analysis],
  }} />);
  const menus = screen.getAllByLabelText(/直接打开的图表或选区/) as HTMLSelectElement[];
  expect(menus.map(m => m.selectedOptions[0].textContent)).toEqual([
    expect.stringContaining("参照 2 行"), expect.stringContaining("参照 4 行"),
  ]);
  fireEvent.change(screen.getAllByLabelText("这项分析在这里有何用途")[1], { target: { value: "参照所有地区" } });
  fireEvent.click(button("保存"));
  await waitFor(() => expect(props.onSaved).toHaveBeenCalledOnce());
  expect(save.mock.calls[0][1].content).toMatchObject({
    uses: [uses[0], { ...uses[1], purpose: "参照所有地区" }],
  });
});

it("keeps a new question independent of registered materials until a version is chosen", async () => {
  const { props, save } = editor();
  render(<InquiryEditor {...props} initial="question" />);
  change("研究问题", "双数标记在哪里出现？");
  fireEvent.click(button("关联材料"));
  expect(screen.queryByLabelText("用途")).toBeNull();
  fireEvent.click(button("保存"));
  await waitFor(() => expect(props.onSaved).toHaveBeenCalledOnce());
  expect(save).toHaveBeenCalledWith("study", expect.objectContaining({
    expected_version: 0, content: { kind: "question", text: "双数标记在哪里出现？" },
  }));
});

it("offers material links on questions only, including when opening directly on a new concept", () => {
  const { props } = editor();
  render(<InquiryEditor {...props} initial="concept" />);
  expect(screen.getByLabelText("概念名称")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "关联材料" })).toBeNull();
  fireEvent.click(button("添加问题"));
  expect(button("关联材料")).toBeTruthy();
});

it("distinguishes homonyms by scope and reading and saves the exact chosen version even after a refresh", async () => {
  const { props, save } = editor();
  const ui = render(<InquiryEditor {...props} />);
  expect(button(/采用.*动产继承.*历史版.*非洲.*单列复合码/)).toBeTruthy();
  fireEvent.click(button("关联材料"));
  expect(button(/动产继承.*亚洲.*按来源定义判读/)).toBeTruthy();
  fireEvent.click(button(/动产继承.*欧洲.*仅看父系继承/));
  expect(document.activeElement).toBe(screen.getByLabelText("用途"));
  change("用途", "   ");
  fireEvent.click(button(/采用.*欧洲/));
  expect(screen.getByLabelText("用途")).toBeTruthy();
  fireEvent.click(button("保存"));
  expect(save).not.toHaveBeenCalled();
  change("用途", "检验另一种解释");
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "candidate" } });
  change("选择理由（可选）", "仅作初筛");
  const changed = reading("another", "d", "美洲", "新判读");
  ui.rerender(<InquiryEditor {...props} materials={[current.material, changed.material]} />);
  expect(button(/候选.*历史版.*欧洲.*仅看父系继承/)).toBeTruthy();
  fireEvent.click(button("保存"));
  await waitFor(() => expect(props.onSaved).toHaveBeenCalledOnce());
  expect(save).toHaveBeenCalledWith("study", expect.objectContaining({
    expected_version: 7, subject_id: "q1",
    content: { ...content, material_uses: [adopted,
      { adoption: other.material.adoption, role: "candidate", purpose: "检验另一种解释", reason: "仅作初筛" },
    ] },
  }));
});

it("adds a second version as an alternative and requires an explicit change before replacing the adoption", async () => {
  const { props, save } = editor();
  render(<InquiryEditor {...props} />);
  fireEvent.click(button("关联材料"));
  fireEvent.click(button(/动产继承.*亚洲/));
  expect((screen.getByRole("combobox") as HTMLSelectElement).value).toBe("alternative");
  expect((screen.getByRole("option", { name: "采用" }) as HTMLOptionElement).disabled).toBe(true);
  change("用途", "查看不同地区");
  fireEvent.click(button(/采用.*历史版.*非洲/));
  expect(screen.getByText(/判读依据.*查原始代码册/)).toBeTruthy();
  const [oldVersion, newVersion] = screen.getAllByRole("combobox");
  fireEvent.change(oldVersion, { target: { value: "alternative" } });
  fireEvent.change(newVersion, { target: { value: "adopted" } });
  fireEvent.click(button("保存"));
  await waitFor(() => expect(props.onSaved).toHaveBeenCalledOnce());
  expect(save.mock.calls[0][1].content).toEqual({ ...content, material_uses: [
    { ...adopted, role: "alternative" }, { adoption: current.material.adoption, role: "adopted", purpose: "查看不同地区" },
  ] });
});

it("does not borrow the current scope when the saved reading is missing or lose it in an unrelated edit", async () => {
  const { props, save } = editor();
  render(<InquiryEditor {...props} readings={undefined} />);
  const saved = button(/采用.*历史版.*aaaaaaaa/);
  expect(saved.textContent).not.toContain("亚洲");
  expect(saved.textContent).toContain("暂时无法读取");
  change("研究问题", "继承制度有何变化？");
  fireEvent.click(button("保存"));
  await waitFor(() => expect(props.onSaved).toHaveBeenCalledOnce());
  expect(save.mock.calls[0][1].content).toEqual({ ...content, text: "继承制度有何变化？" });
});

it("keeps the past question readable and explicitly clears the last link, even without a current catalogue", async () => {
  const { props, save } = editor([]);
  vi.spyOn(workspaceApi, "inquiryVersions").mockResolvedValue([item]);
  render(<InquiryEditor {...props} />);
  fireEvent.click(button(/保存的第 7 版/));
  await screen.findByText(/选择理由.*与早期调查一致/);
  fireEvent.click(button(/采用.*动产继承/));
  expect(screen.getByText(/这份材料目前不可用/)).toBeTruthy();
  expect(screen.queryByLabelText("用途")).toBeNull();
  fireEvent.click(button("解除关联"));
  expect(screen.queryByRole("button", { name: "关联材料" })).toBeNull();
  expect(screen.getByText(/非洲.*单列复合码/)).toBeTruthy();
  fireEvent.click(button("保存"));
  await waitFor(() => expect(props.onSaved).toHaveBeenCalledOnce());
  expect(save.mock.calls[0][1].content).toEqual({ ...content, material_uses: [] });
});

it("can reuse another question's exact version and filters long lists without submitting the form", async () => {
  const extra = ["d", "e", "f", "0"].map(n => reading(n, n, "南亚", "其他").material);
  const { props, save } = editor([current.material, other.material, ...extra,
    { ...reading("preview", "9", "未保存", "").material, adoption: null },
  ]);
  render(<InquiryEditor {...props} initial="question" />);
  change("研究问题", "原口径下的继承制度？");
  fireEvent.click(button("关联材料"));
  expect(screen.queryByText(/未保存/)).toBeNull();
  change("查找材料", "复合码");
  expect(fireEvent.keyDown(screen.getByRole("searchbox"), { key: "Enter" })).toBe(false);
  expect(screen.queryByText(/亚洲/)).toBeNull();
  fireEvent.click(button(/动产继承.*历史版.*非洲/));
  change("用途", "复用原口径");
  fireEvent.click(button("保存"));
  await waitFor(() => expect(props.onSaved).toHaveBeenCalledOnce());
  expect(save.mock.calls[0][1].content).toMatchObject({
    material_uses: [{ adoption: original.material.adoption, role: "adopted", purpose: "复用原口径" }],
  });
});

it("edits only material uses for the selected question while retaining its other links and version", async () => {
  const { props, save } = editor();
  const target = { ...content, related_ids: ["q2"], uses: [{ analysis_id: "a", purpose: "对照" }] };
  render(<InquiryEditor {...props} materialsOnly overview={{
    ...overview, analyses: [{ id: "a", title: "分区", tables: [] }],
    items: [{ ...item, id: "q2" }, { ...item, content: target }],
  }} />);
  expect(screen.getByText(content.text)).toBeTruthy();
  expect(screen.queryByLabelText("研究问题")).toBeNull();
  expect(screen.queryByRole("complementary")).toBeNull();
  expect(screen.queryByText("分区")).toBeNull();
  expect(screen.getByDisplayValue(adopted.purpose)).toBeTruthy();
  expect(button("关联材料")).toBeTruthy();
  change("用途", "复核原始判读");
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "candidate" } });
  fireEvent.click(button("保存"));
  await waitFor(() => expect(props.onSaved).toHaveBeenCalledOnce());
  expect(save).toHaveBeenCalledWith("study", expect.objectContaining({
    subject_id: item.id, expected_version: item.version,
    content: { ...target, material_uses: [{ ...adopted, purpose: "复核原始判读", role: "candidate" }] },
  }));
});

it("opens the picker for an unlinked question and cancels without saving", () => {
  const { props, save } = editor();
  const empty = { ...overview, items: [{ ...item, content: { ...content, material_uses: [] } }] };
  const ui = render(<InquiryEditor {...props} materialsOnly overview={empty} materials={[]} />);
  expect(screen.getByText(/暂无可关联的材料/)).toBeTruthy();
  ui.rerender(<InquiryEditor {...props} materialsOnly overview={empty} />);
  fireEvent.click(button(/动产继承.*亚洲/));
  change("用途", "对照");
  fireEvent.click(button("取消"));
  expect(props.onClose).toHaveBeenCalledOnce();
  expect(save).not.toHaveBeenCalled();
});

it("never carries material edits into another question or falls back when the selected question disappears", () => {
  const { props, save } = editor();
  const both = { ...overview, items: [item, { ...item, id: "q2" }] };
  const ui = render(<InquiryEditor {...props} materialsOnly overview={both} />);
  change("用途", "草稿");
  ui.rerender(<InquiryEditor {...props} materialsOnly overview={both} initial="q2" />);
  expect(screen.getByDisplayValue(adopted.purpose)).toBeTruthy();
  expect((button("保存") as HTMLButtonElement).disabled).toBe(true);
  ui.rerender(<InquiryEditor {...props} materialsOnly initial="q2" />);
  expect(screen.getByRole("alert").textContent).toContain("当前问题不可用");
  expect(screen.queryByRole("button", { name: "保存" })).toBeNull();
  fireEvent.click(button("关闭"));
  expect(props.onClose).toHaveBeenCalledOnce();
  expect(save).not.toHaveBeenCalled();
});
