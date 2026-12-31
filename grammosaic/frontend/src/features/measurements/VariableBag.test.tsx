// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
  act,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Study } from "../../shared/study";
import { workspaceApi, type Material } from "../../shared/api/workspace";
import { VariableBag } from "./VariableBag";
import type { CardRef } from "../../shared/contracts";
import {
  readResearchElementsDrop,
  RESEARCH_ATTACHMENT_EVENT,
  writeResearchElementsDrag,
} from "../../shared/ResearchElement";
import {
  AssistantHome,
  ModalAssistantProvider,
} from "../../shared/ModalAssistant";

vi.mock("../../shared/api/workspace", () => ({
  workspaceApi: {
    remove: vi.fn(async () => ({})),
    renameMaterial: vi.fn(async () => ({})),
    exclude: vi.fn(async () => ({})),
    restoreExclusion: vi.fn(async () => ({})),
    collectMaterials: vi.fn(async () => ({})),
  },
}));
let resize: ResizeObserverCallback;
const originals = Object.fromEntries(
  ["showModal", "close"].map((key) => [
    key,
    Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, key),
  ]),
);
beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: ResizeObserverCallback) {
        resize = callback;
      }
      observe() {}
      disconnect() {}
    },
  );
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value() {
      this.setAttribute("open", "");
    },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true,
    value() {
      this.removeAttribute("open");
    },
  });
});
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  vi.unstubAllGlobals();
  for (const [key, descriptor] of Object.entries(originals)) {
    if (descriptor)
      Object.defineProperty(HTMLDialogElement.prototype, key, descriptor);
    else Reflect.deleteProperty(HTMLDialogElement.prototype, key);
  }
});
const card = (id: string, name = id, database = "Grambank"): CardRef => ({
  id,
  name,
  database,
  sha256: `sha-${id}`,
  description: "",
  path: "",
});
function setup(
  cards = [card("grambank:GB001", "语言现象")],
  assistant = false,
) {
  const study = {
    server: {
      id: "r",
      bag: cards.map((item) => item.id),
      materials: cards.map(({ id, sha256, name }) => ({
        id,
        measurement: { id, sha256 },
        name,
        scope: id.startsWith("dplace:")
          ? { kind: "society", society_areas: null, excluded_society_areas: [] }
          : { kind: "language", family_roots: null, excluded_family_roots: [] },
      })),
      products: [],
      exclusions: [
        {
          kind: "measurement",
          id: "dplace:EA001",
          reason: "定义不符合问题",
          origin: { actor: "user" },
        },
      ],
    },
    context: {
      card: { id: cards[0]?.id, sha256: cards[0]?.sha256 },
      active_analysis_id: "analysis",
    },
    draft: { question: "问题" },
    flush: vi.fn(async () => {}),
    refresh: vi.fn(async () => {}),
    snapshot: () => study.server,
  } as unknown as Study;
  const openCard = vi.fn();
  const discover = vi.fn();
  const props = { study, cards, openCard, discover };
  const element = <VariableBag {...props} />;
  const view = render(
    assistant ? (
      <ModalAssistantProvider
        assistant={<textarea aria-label="助手输入" defaultValue="同一草稿" />}
      >
        <AssistantHome />
        {element}
      </ModalAssistantProvider>
    ) : (
      element
    ),
  );
  return { study, openCard, discover, view, props };
}
function transfer() {
  const values: Record<string, string> = {};
  return {
    types: [] as string[],
    setData(type: string, value: string) {
      values[type] = value;
      this.types.push(type);
    },
    getData(type: string) {
      return values[type] ?? "";
    },
  };
}

it("moves keyboard focus between material tabs and exposes the selected panel", () => {
  setup();
  const variables = screen.getByRole("tab", { name: "变量 1" });
  const literature = screen.getByRole("tab", { name: "文献 0" });
  variables.focus();
  expect(variables.tabIndex).toBe(0);
  expect(literature.tabIndex).toBe(-1);
  fireEvent.keyDown(variables, { key: "ArrowRight" });
  expect(document.activeElement).toBe(literature);
  expect(literature.tabIndex).toBe(0);
  expect(screen.getByRole("tabpanel", { name: "文献 0" }).id).toBe(
    literature.getAttribute("aria-controls"),
  );
  fireEvent.keyDown(literature, { key: "Home" });
  expect(document.activeElement).toBe(variables);
  expect(screen.getByRole("tabpanel", { name: "变量 1" }).id).toBe(
    variables.getAttribute("aria-controls"),
  );
});

it("only checks via the checkbox and never changes that state while inspecting the name", () => {
  const { openCard, study } = setup();
  const checkbox = screen.getByRole("checkbox", { name: "选择 语言现象" });
  const name = screen.getByRole("button", { name: "语言现象" });
  fireEvent.click(name);
  expect(openCard).toHaveBeenCalledWith(study.server.materials[0]);
  expect(checkbox).toHaveProperty("checked", false);
  fireEvent.click(checkbox);
  expect(openCard).toHaveBeenCalledTimes(1);
  fireEvent.click(name);
  expect(openCard).toHaveBeenCalledTimes(2);
  expect(checkbox).toHaveProperty("checked", true);
  expect(screen.queryByRole("region", { name: "所选材料详情" })).toBeNull();
});

it("keeps Shift anchored across a definition, but forgets the anchor after deselection", () => {
  const { openCard } = setup(["A", "B", "C", "D"].map(id => card(id)));
  const boxes = screen.getAllByRole("checkbox") as HTMLInputElement[];
  fireEvent.click(boxes[0]);
  fireEvent.click(boxes[0]);
  fireEvent.click(boxes[3], { shiftKey: true });
  expect(boxes.map(box => box.checked)).toEqual([false, false, false, true]);
  fireEvent.click(screen.getByRole("button", { name: "A" }), { shiftKey: true });
  expect(openCard).toHaveBeenCalledOnce();
  fireEvent.click(boxes[1], { shiftKey: true });
  expect(boxes.map(box => box.checked)).toEqual([false, true, true, true]);
  boxes[3].focus();
  fireEvent.keyDown(boxes[3], { key: "ArrowUp" });
  expect(document.activeElement).toBe(boxes[2]);
  expect(boxes.map(box => box.checked)).toEqual([false, true, true, true]);
  fireEvent.click(screen.getByRole("button", { name: "清除选择" }));
  expect(document.activeElement).toBe(boxes[1]);
  expect(boxes.some(box => box.checked)).toBe(false);
});

it("removes a hidden selection individually without changing the filter or the remaining payload", () => {
  const { view, props } = setup(["A", "B", "C"].map(id => card(id)));
  const onProcess = vi.fn();
  view.rerender(<VariableBag {...props} onProcess={onProcess} />);
  for (const box of screen.getAllByRole("checkbox")) fireEvent.click(box);
  const search = screen.getByRole("searchbox");
  fireEvent.change(search, { target: { value: "无匹配" } });
  const review = screen.getByRole("button", { name: "含 3 项未显示" });
  fireEvent.click(review);
  const list = screen.getByRole("list", { name: "未显示的所选材料" });
  expect(review.getAttribute("popovertarget")).toBe(list.id);
  expect(list.getAttribute("popover")).toBe("auto");
  expect(within(list).getAllByText(/^筛选外/)).toHaveLength(3);
  fireEvent.click(within(list).getByRole("button", { name: "取消勾选 B" }));
  expect(search).toHaveProperty("value", "无匹配");
  expect(screen.getByText("已选 2")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "加工与范围" }));
  expect(onProcess).toHaveBeenCalledWith(["A", "C"]);
  fireEvent.change(search, { target: { value: "" } });
  expect(screen.getByRole("checkbox", { name: "选择 B" })).toHaveProperty("checked", false);
});

it("keeps unpinning independent of editing and exclusion reasons", async () => {
  const { study } = setup();
  expect(screen.queryByText("定义不符合问题")).toBeNull();
  expect(
    screen.queryByRole("button", { name: "不再固定：语言现象" }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 语言现象" }));
  expect(
    screen.queryByRole("button", { name: "不再固定：语言现象" }),
  ).toBeNull();
  const manage = screen.getByRole("button", { name: "编辑材料：语言现象" });
  fireEvent.click(manage);
  const name = screen.getByLabelText("材料名称");
  expect(document.activeElement).toBe(name);
  fireEvent.keyDown(name, { key: "Escape" });
  expect(document.activeElement).toBe(manage);
  expect(screen.queryByRole("group", { name: "材料操作" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "不再固定（1）" }));
  await waitFor(() => expect(study.refresh).toHaveBeenCalled());
  expect(workspaceApi.remove).toHaveBeenCalledWith("r", "grambank:GB001");
  fireEvent.click(screen.getByRole("button", { name: "已排除 1" }));
  const dialog = within(screen.getByRole("dialog", { name: "已排除" }));
  expect(dialog.getByText("定义不符合问题")).toBeTruthy();
});
it("separates material and measurement exclusions from ordinary removal", async () => {
  const { study, props, view } = setup();
  study.server.materials = [{ ...study.server.materials[0], id: "scoped" }];
  study.server.bag = ["scoped"];
  view.rerender(<VariableBag {...props} />);
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 语言现象" }));
  fireEvent.click(screen.getByRole("button", { name: "编辑材料：语言现象" }));
  const input = screen.getByLabelText("排除理由（可选）");
  fireEvent.change(input, { target: { value: "此范围不适合当前问题" } });
  fireEvent.click(screen.getByRole("button", { name: "不考虑这份范围材料" }));
  await waitFor(() =>
    expect(workspaceApi.exclude).toHaveBeenCalledWith(
      "r",
      expect.objectContaining({
        kind: "material",
        id: "scoped",
        reason: "此范围不适合当前问题",
      }),
    ),
  );
  expect(workspaceApi.remove).not.toHaveBeenCalled();
  await waitFor(() =>
    expect(screen.queryByRole("group", { name: "材料操作" })).toBeNull(),
  );
  fireEvent.click(screen.getByRole("button", { name: "编辑材料：语言现象" }));
  fireEvent.click(screen.getByRole("button", { name: "不考虑整个测量" }));
  await waitFor(() =>
    expect(workspaceApi.exclude).toHaveBeenCalledWith(
      "r",
      expect.objectContaining({ kind: "measurement", id: "grambank:GB001" }),
    ),
  );
});
it("renames the catalogue object without replacing its identity", async () => {
  const { study } = setup();
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 语言现象" }));
  fireEvent.click(screen.getByRole("button", { name: "编辑材料：语言现象" }));
  fireEvent.change(screen.getByLabelText("材料名称"), {
    target: { value: "新的显示名" },
  });
  fireEvent.click(screen.getByRole("button", { name: "保存名称" }));
  await waitFor(() =>
    expect(workspaceApi.renameMaterial).toHaveBeenCalledWith(
      "r",
      "grambank:GB001",
      expect.objectContaining({ name: "新的显示名" }),
    ),
  );
  expect(study.server.bag).toEqual(["grambank:GB001"]);
});
it("keeps unpinned materials in the main list and restores the same reference", async () => {
  const { study, props, view } = setup();
  study.server.bag = [];
  view.rerender(<VariableBag {...props} />);
  expect(screen.getByRole("tab", { name: "变量 1" })).toBeTruthy();
  expect(screen.getByText("未固定")).toBeTruthy();
  fireEvent.click(screen.getByRole("checkbox", {name: "选择 语言现象"}));
  fireEvent.click(screen.getByRole("button", {name: "固定所选（1）"}));
  await waitFor(() =>
    expect(workspaceApi.collectMaterials).toHaveBeenCalledWith("r", [
      "grambank:GB001",
    ]),
  );
  expect(study.server.materials).toHaveLength(1);
  study.server.exclusions = [
    {
      ...study.server.exclusions[0],
      kind: "material",
      id: "grambank:GB001",
    },
  ];
  view.rerender(<VariableBag {...props} />);
  expect(screen.queryByRole("checkbox", {name: "选择 语言现象"})).toBeNull();
  fireEvent.click(screen.getByRole("button", {name: "已排除 1"}));
  const dialog = within(screen.getByRole("dialog", { name: "已排除" }));
  expect(dialog.getByText("范围材料 · Grambank GB001")).toBeTruthy();
  expect(dialog.queryByRole("button", {name: /固定所选/})).toBeNull();
});
it("filters sources and processed materials while keeping names separate from codes", () => {
  const cards = [
    card("grambank:GB001", "语言现象"),
    card("dplace:EA002", "社会现象", "D-PLACE"),
    card("dplace:derived_x", "生计合并", "加工产物"),
  ];
  const { study, props, view, openCard } = setup(cards);
  study.server.products = [
    {
      measurement: { id: cards[2].id, sha256: cards[2].sha256 },
      name: cards[2].name,
      input_variable_ids: [cards[1].id],
      input_materials: [study.server.materials[1]],
      method: { kind: "category_merge", mapping: [] },
      fixed_parameters: {},
      counts: {},
      estimation_scope: null,
      estimation_status: "not_applicable",
    },
  ] as typeof study.server.products;
  view.rerender(<VariableBag {...props} />);
  fireEvent.click(screen.getByRole("button", { name: "社会" }));
  expect(
    screen.getByRole("button", { name: "社会现象" }),
  ).toBeTruthy();
  expect(screen.queryByRole("checkbox", { name: "选择 生计合并" })).toBeNull();
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 社会现象" }));
  expect(screen.queryByRole("region", { name: "所选材料详情" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "加工产物" }));
  const variable = screen.getByRole("button", { name: "生计合并" });
  expect(variable.textContent).not.toContain("derived_x");
  expect(within(variable).queryByText("来自 社会现象")).toBeNull();
  expect(screen.queryByRole("region", { name: "所选材料详情" })).toBeNull();
  expect(variable.getAttribute("aria-description")).toBe("查看定义与加工前后");
  fireEvent.click(variable);
  expect(openCard).toHaveBeenCalledTimes(1);
  expect(screen.getByRole("checkbox", { name: "选择 生计合并" })).toHaveProperty("checked", false);
  expect(openCard).toHaveBeenCalledWith(study.server.materials[2]);
  expect(study.context.active_analysis_id).toBe("analysis");
  view.rerender(<VariableBag {...props} cards={cards.slice(0, 2)} />);
  const withoutCard = screen.getByRole("button", { name: "生计合并" });
  expect(withoutCard.getAttribute("aria-description")).toBe("查看加工依据");
  fireEvent.click(withoutCard);
  expect(openCard).toHaveBeenCalledTimes(1);
  const provenance = within(screen.getByRole("dialog", { name: "生计合并 · 加工依据" }));
  expect(provenance.getByText("社会现象")).toBeTruthy();
  expect(provenance.getByText("已保存原类别到新类别的固定映射。")).toBeTruthy();
});
it("keeps selection across search and height-based pages and drags the selected original identities", () => {
  const cards = Array.from({ length: 7 }, (_, i) =>
    card(`grambank:GB00${i + 1}`, `完整语言名称${i + 1}`),
  );
  const { study, openCard } = setup(cards);
  act(() =>
    resize(
      [{ contentRect: { height: 168 } } as ResizeObserverEntry],
      {} as ResizeObserver,
    ),
  );
  expect(screen.getByText("1 / 4")).toBeTruthy();
  expect(screen.queryByRole("group", { name: "变量类型" })).toBeNull();
  expect(screen.getByRole("tab", { name: "变量 7" })).toBeTruthy();
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 完整语言名称1" }));
  fireEvent.click(screen.getByRole("button", { name: "变量下一页" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 完整语言名称3" }));
  expect(screen.getByText("已选 2")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "自动研究" })).toBeNull();
  const dataTransfer = transfer();
  fireEvent.dragStart(
    screen.getByRole("checkbox", { name: "选择 完整语言名称3" }).closest("li")!,
    { dataTransfer },
  );
  expect(readResearchElementsDrop(dataTransfer)).toEqual({
    researchId: "r",
    references: [cards[0], cards[2]].map(({ id }) => ({
      kind: "material",
      material_id: id,
      concept: "问题",
    })),
  });
  fireEvent.change(screen.getByLabelText("查找本研究变量"), {
    target: { value: "gb001" },
  });
  expect(
    (
      screen.getByRole("checkbox", {
        name: "选择 完整语言名称1",
      }) as HTMLInputElement
    ).checked,
  ).toBe(true);
  expect(screen.getByText("已选 2")).toBeTruthy();
  expect(openCard).not.toHaveBeenCalled();
  expect(study.context.card?.id).toBe(cards[0].id);
  expect(study.context.active_analysis_id).toBe("analysis");
});
it("supports range selection and drags an unselected row alone", () => {
  const cards = [card("GB001"), card("GB002"), card("GB003")];
  setup(cards);
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 GB001" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 GB003" }), {
    shiftKey: true,
  });
  expect(screen.getByText("已选 3")).toBeTruthy();
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 GB002" }));
  const dataTransfer = transfer();
  fireEvent.dragStart(
    screen.getByRole("checkbox", { name: "选择 GB002" }).closest("li")!,
    { dataTransfer },
  );
  expect(readResearchElementsDrop(dataTransfer)?.references).toHaveLength(1);
  expect(screen.getByText("已选 2")).toBeTruthy();
});

it("adds a cross-page selection to the current exploration by click or drop, including unpinned readings", () => {
  const { study, props, view } = setup([card("v1"), card("v2"), card("v3")]);
  const target = { name: "加入当前探索" };
  expect(screen.queryByRole("button", target)).toBeNull();
  const add = vi.fn();
  study.server.bag = ["v1"];
  const [first, second, third] = study.server.materials;
  third.adoption = { id: "v3", digest: "version-3" };
  view.rerender(<VariableBag {...props} onAddToExploration={add} />);
  const button = screen.getByRole("button", target);
  fireEvent.click(button);
  expect(add).not.toHaveBeenCalled();
  const drop = (id: string) => {
    const dataTransfer = transfer();
    const row = screen.getByRole("checkbox", { name: `选择 ${id}` }).closest("li")!;
    fireEvent.dragStart(row, { dataTransfer });
    fireEvent.dragEnter(button, { dataTransfer });
    expect(fireEvent.dragOver(button, { dataTransfer })).toBe(false);
    fireEvent.drop(button, { dataTransfer });
  };
  drop("v2");
  expect(add).toHaveBeenLastCalledWith([second]);
  act(() => resize(
    [{ contentRect: { height: 168 } } as ResizeObserverEntry],
    {} as ResizeObserver,
  ));
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 v1" }));
  fireEvent.click(screen.getByRole("button", { name: "变量下一页" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 v3" }));
  expect(screen.getByText("含 1 项未显示")).toBeTruthy();
  expect(screen.getByText(/^其他页，/)).toBeTruthy();
  expect(screen.getByRole("button", target)).toBe(button);
  drop("v3");
  expect(add).toHaveBeenLastCalledWith([first, third]);
  fireEvent.click(button);
  expect(add).toHaveBeenLastCalledWith([first, third]);
  expect(add).toHaveBeenCalledTimes(3);
  expect(workspaceApi.collectMaterials).not.toHaveBeenCalled();
});

it("rejects a whole invalid drop and preserves the cited version when adding to an exploration", () => {
  const { study, props, view } = setup([card("v1"), card("v2")]);
  const [first, second] = study.server.materials;
  first.adoption = { id: "v1", digest: "current" };
  const prior = { ...first, adoption: { id: "v1", digest: "prior" } };
  const readings = new Map([["prior", {
    material: prior, interpretation: "旧判读", source_declaration: false,
  }]]);
  study.server.exclusions.push({ kind: "material", id: second.id, reason: "待复核", origin: { actor: "user" } });
  const add = vi.fn();
  view.rerender(<VariableBag {...props} readings={readings} onAddToExploration={add} />);
  const button = screen.getByRole("button", { name: "加入当前探索" });
  const drop = (research: string, ...ids: [string, string?][]) => {
    const dataTransfer = transfer();
    writeResearchElementsDrag(dataTransfer as unknown as DataTransfer, research,
      ids.map(([material_id, adoption_digest]) => ({ kind: "material", material_id, adoption_digest })));
    fireEvent.drop(button, { dataTransfer });
  };
  drop("elsewhere", ["v1"]);
  expect(screen.getByRole("alert").textContent).toContain("当前研究");
  drop("r", ["v1"], ["v2"]);
  expect(screen.getByRole("alert").textContent).toContain("已排除");
  drop("r", ["v1", "lost"]);
  expect(screen.getByRole("alert").textContent).toContain("暂时不可读");
  drop("r", ["v1"], ["v1", "prior"]);
  expect(screen.getByRole("alert").textContent).toContain("一种判读");
  expect(add).not.toHaveBeenCalled();
  drop("r", ["v1", "prior"]);
  expect(add).toHaveBeenCalledWith([prior]);
  expect(screen.queryByRole("alert")).toBeNull();
  add.mockImplementationOnce(() => { throw new Error("已有另一版本"); });
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 v1" }));
  fireEvent.click(button);
  expect(screen.getByRole("alert").textContent).toBe("已有另一版本");
  expect(screen.getByText("已选 1")).toBeTruthy();
});
it("unpins selected materials directly and preserves the assistant draft", async () => {
  const { study } = setup([card("GB001"), card("GB002")], true);
  const input = screen.getByLabelText("助手输入");
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 GB001" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 GB002" }));
  fireEvent.click(screen.getByRole("button", { name: "不再固定（2）" }));
  await waitFor(() => expect(study.refresh).toHaveBeenCalled());
  expect(workspaceApi.remove).toHaveBeenCalledTimes(2);
  expect(study.flush).toHaveBeenCalledTimes(1);
  expect(screen.getByLabelText("助手输入")).toBe(input);
  expect((input as HTMLTextAreaElement).value).toBe("同一草稿");
  expect(
    screen.queryByRole("button", { name: /管理材料架|收起材料架/ }),
  ).toBeNull();
});
it("refreshes after a partially failed batch and shows the failure", async () => {
  const { study } = setup([card("GB001"), card("GB002")]);
  vi.mocked(study.refresh).mockImplementationOnce(async () => {
    study.server.bag = ["GB002"];
  });
  vi.mocked(workspaceApi.remove)
    .mockResolvedValueOnce({} as never)
    .mockRejectedValueOnce(new Error("移除失败"));
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 GB001" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 GB002" }));
  fireEvent.click(screen.getByRole("button", { name: "不再固定（2）" }));
  await waitFor(() =>
    expect(screen.getByRole("alert").textContent).toContain("移除失败"),
  );
  expect(study.refresh).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("button", { name: "不再固定（1）" })).toBeNull();
  expect(screen.getByRole("checkbox", {name: "选择 GB002"})).toHaveProperty("checked", true);
  expect(screen.getByText("已取消固定 1 项，GB001")).toBeTruthy();
  expect(screen.getByText(/仍固定.*GB002/)).toBeTruthy();
  expect(screen.getByRole("button", {name:"重新固定 1 项"})).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name:"重试其余 1 项"}));
  await waitFor(() => expect(workspaceApi.remove).toHaveBeenCalledTimes(3));
  expect(vi.mocked(workspaceApi.remove).mock.calls.map(call => call[1])).toEqual(["GB001","GB002","GB002"]);
});
it("verifies a lost response before retrying and never repeats a completed removal", async () => {
  const {study} = setup([card("GB001"), card("GB002")]);
  vi.mocked(workspaceApi.remove).mockRejectedValueOnce(new Error("lost response"));
  vi.mocked(study.refresh).mockRejectedValueOnce(new Error("offline"))
    .mockImplementationOnce(async () => { study.server.bag = ["GB002"]; });
  for (const name of ["GB001","GB002"])
    fireEvent.click(screen.getByRole("checkbox", {name: "选择 " + name}));
  fireEvent.click(screen.getByRole("button",{name:"不再固定（2）"}));
  fireEvent.click(await screen.findByRole("button",{name:"核对固定状态"}));
  fireEvent.click(await screen.findByRole("button",{name:"重新固定 1 项"}));
  await waitFor(() => expect(workspaceApi.collectMaterials).toHaveBeenCalledWith("r",["GB001"]));
  expect(workspaceApi.remove).toHaveBeenCalledOnce();
});
it("drops selection if a material identity changes", () => {
  const { study, props, view } = setup();
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 语言现象" }));
  study.server.materials = [
    { ...study.server.materials[0], id: "new-material" },
  ];
  study.server.bag = ["new-material"];
  view.rerender(<VariableBag {...props} />);
  expect(screen.queryByText("已选 0")).toBeNull();
  expect(
    screen.queryByRole("button", { name: /收起材料架|展开材料架/ }),
  ).toBeNull();
});

it("clears only revised hidden readings and their Shift anchor, keeping a renamed selection", () => {
  const { study, props, view } = setup(["v1", "v2", "v3", "v4"].map(id => card(id)));
  const [first, second, third, fourth] = study.server.materials;
  first.adoption = { id: first.id, digest: "unchanged" };
  second.adoption = { id: second.id, digest: "before" };
  const add = vi.fn();
  const renderBag = () => view.rerender(<VariableBag {...props} onAddToExploration={add} />);
  renderBag();
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 v1" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 v2" }));
  const search = screen.getByRole("searchbox");
  fireEvent.change(search, { target: { value: "v1" } });
  expect(screen.getByText("含 1 项未显示")).toBeTruthy();
  const renamed = { ...first, name: "v1 改名" };
  study.server.materials = [
    renamed,
    { ...second, adoption: { id: second.id, digest: "after" } },
    third,
    fourth,
  ];
  renderBag();
  expect(screen.getByRole("status").textContent).toContain("“v2”的材料版本已更新");
  expect(screen.getByText("已选 1")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "加入当前探索" }));
  expect(add).toHaveBeenCalledWith([renamed]);
  fireEvent.change(search, { target: { value: "" } });
  expect(screen.getByRole("checkbox", { name: "选择 v2" })).toHaveProperty("checked", false);
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 v4" }), { shiftKey: true });
  expect(screen.queryByRole("status")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "加入当前探索" }));
  expect(add).toHaveBeenLastCalledWith([renamed, fourth]);
});

it("shows the complete variable name on keyboard focus and labels icon actions", () => {
  const name =
    "Does the language have a special construction for alienable possession with a pronominal possessor?";
  setup([card("grambank:GB001", name)]);
  const variable = screen.getByRole("button", { name: /^Does the language/ });
  act(() => variable.focus());
  expect(screen.getByRole("tooltip").textContent).toBe(name);
  act(() => variable.blur());
  expect(screen.queryByRole("tooltip")).toBeNull();
  fireEvent.click(variable);
  expect(screen.queryByRole("region", { name: "所选材料详情" })).toBeNull();
  expect(variable.title).toContain("查看定义");
  expect(variable.title).toContain(name);
  expect(variable.hasAttribute("aria-pressed")).toBe(false);
  expect(screen.queryByRole("button", { name: `查看 ${name} 的定义` })).toBeNull();
  expect(screen.getByRole("button", { name: `编辑材料：${name}` }).title).toBe(
    "编辑材料",
  );
});

it("switches material tabs and preserves variable search and selection", () => {
  setup();
  expect(screen.queryByRole("combobox", { name: "材料排序" })).toBeNull();
  expect(screen.queryByText(/按住 Shift/)).toBeNull();
  fireEvent.change(screen.getByRole("searchbox", { name: "查找本研究变量" }), {
    target: { value: "语言" },
  });
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 语言现象" }));
  fireEvent.click(screen.getByRole("tab", { name: "文献 0" }));
  expect(screen.getByText("暂无收藏文献")).toBeTruthy();
  expect(
    screen.queryByRole("searchbox", { name: "查找本研究变量" }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("tab", { name: "变量 1" }));
  expect(
    (
      screen.getByRole("searchbox", {
        name: "查找本研究变量",
      }) as HTMLInputElement
    ).value,
  ).toBe("语言");
  expect(
    (
      screen.getByRole("checkbox", {
        name: "选择 语言现象",
      }) as HTMLInputElement
    ).checked,
  ).toBe(true);
});

it("selects and unpins scoped materials independently even when their measurement is the same", async () => {
  const { study, props, view } = setup();
  const first = study.server.materials[0];
  study.server.materials = [
    first,
    {
      ...first,
      id: "scoped-second",
      name: "另一谱系材料",
      scope: {
        kind: "language",
        family_roots: ["fami1234"],
        excluded_family_roots: [],
      },
    },
  ];
  study.server.bag = study.server.materials.map((item) => item.id);
  view.rerender(<VariableBag {...props} />);
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 另一谱系材料" }));
  expect(screen.getByText("已选 1")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "不再固定（1）" }));
  await waitFor(() =>
    expect(workspaceApi.remove).toHaveBeenCalledWith("r", "scoped-second"),
  );
  expect(workspaceApi.remove).toHaveBeenCalledTimes(1);
});

it("explores scoped material IDs and leaves selection and definition opening independent", () => {
  const { study, props, view, openCard } = setup();
  const first = { ...study.server.materials[0], id: "scoped-first" };
  const second: Material = {
    ...first,
    id: "scoped-second",
    name: "另一谱系材料",
    scope: {
      kind: "language",
      family_roots: ["fami1234"],
      excluded_family_roots: [],
    },
  };
  study.server.materials = [first, second];
  study.server.bag = [first.id, second.id];
  const onExplore = vi.fn();
  view.rerender(<VariableBag {...props} onExplore={onExplore} />);

  expect(screen.queryByRole("button", { name: "探索所选" })).toBeNull();
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 语言现象" }));
  const explore = screen.getByRole("button", { name: "探索所选：语言现象" });
  expect(explore.textContent).toBe("探索所选");
  fireEvent.click(explore);
  expect(onExplore).toHaveBeenLastCalledWith([first.id]);
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 另一谱系材料" }));
  fireEvent.change(screen.getByRole("searchbox", { name: "查找本研究变量" }), {
    target: { value: "另一谱系" },
  });
  expect(screen.getByText("已选 2")).toBeTruthy();
  fireEvent.click(explore);
  expect(onExplore).toHaveBeenLastCalledWith([first.id, second.id]);

  fireEvent.click(
    screen.getByRole("button", { name: "另一谱系材料" }),
  );
  expect(openCard).toHaveBeenCalledWith(second);
  expect(onExplore).toHaveBeenCalledTimes(2);
  expect(study.flush).not.toHaveBeenCalled();
});

it("finds a renamed material by either its adopted name or its source name", () => {
  const { study, props, view, openCard } = setup();
  const adopted = { ...study.server.materials[0], id: "adoption", name: "本研究的读法" };
  study.server.materials = [adopted];
  study.server.bag = [adopted.id];
  view.rerender(<VariableBag {...props} />);
  for (const value of ["本研究", "语言现象"]) {
    fireEvent.change(screen.getByRole("searchbox"), { target: { value } });
    expect(screen.getByRole("checkbox", { name: "选择 本研究的读法" })).toBeTruthy();
  }
  fireEvent.click(screen.getByRole("button", { name: "本研究的读法" }));
  expect(openCard).toHaveBeenCalledWith(adopted);
});

it("adds items without notices or changing the current search and selection", () => {
  const { study, props, view, discover } = setup();
  study.server.materials = [{ ...study.server.materials[0], name: "当前采用" }];
  view.rerender(<VariableBag {...props} />);
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 当前采用" }));
  fireEvent.change(screen.getByRole("searchbox", { name: "查找本研究变量" }), {
    target: { value: "当前采用" },
  });
  const original = study.server.materials[0];
  const added: Material = {
    ...original,
    id: "new-agent-material",
    name: "Agent 保存的谱系范围",
    scope: { kind: "language", family_roots: ["fami1234"] },
  };
  study.server.materials = [...study.server.materials, added];
  study.server.bag = [...study.server.bag, added.id];
  view.rerender(<VariableBag {...props} />);
  expect(screen.queryByText("新增到材料架")).toBeNull();
  expect(screen.queryByRole("button", { name: "清除新增提示" })).toBeNull();
  expect(screen.getByRole("searchbox")).toHaveProperty("value", "当前采用");
  expect(screen.queryByRole("checkbox", { name: `选择 ${added.name}` })).toBeNull();
  fireEvent.change(screen.getByRole("searchbox", { name: "查找本研究变量" }), {
    target: { value: "" },
  });
  expect(
    screen.getByRole("checkbox", { name: `选择 ${added.name}` }),
  ).toHaveProperty("checked", false);
  expect(screen.queryByRole("region", { name: "所选材料详情" })).toBeNull();
  expect(screen.getByText("已选 1")).toBeTruthy();
  expect(discover).not.toHaveBeenCalled();
});

it("restores an excluded measurement without duplicating the main list", async () => {
  setup();
  fireEvent.click(screen.getByRole("button", { name: "已排除 1" }));
  const dialog = within(screen.getByRole("dialog", { name: "已排除" }));
  expect(dialog.queryByRole("checkbox")).toBeNull();
  expect(dialog.queryByRole("searchbox")).toBeNull();
  expect(dialog.queryByRole("button", { name: /架内/ })).toBeNull();
  fireEvent.click(dialog.getByRole("button", { name: "解除排除" }));
  await waitFor(() =>
    expect(workspaceApi.restoreExclusion).toHaveBeenCalledWith(
      "r",
      "measurement",
      "dplace:EA001",
      expect.any(String),
    ),
  );
});

it("sorts by database and natural variable code while preserving material identity and insertion order", () => {
  const cards = [
    card("dplace:EA202", "社会202", "D-PLACE"),
    card("wals:30A", "语言30", "WALS"),
    card("dplace:EA033", "社会33", "D-PLACE"),
    card("dplace:EA2", "社会2", "D-PLACE"),
  ];
  const { study, props, view } = setup(cards);
  // Two scoped materials share one measurement; sorting must keep their identities.
  const duplicate = {
    ...study.server.materials[2],
    id: "scoped-33",
    name: "社会33另范围",
  };
  study.server.materials = [...study.server.materials, duplicate];
  study.server.bag = [...study.server.bag, duplicate.id];
  view.rerender(<VariableBag {...props} />);
  const rowIds = () =>
    screen
      .getAllByRole("checkbox")
      .map((box) => box.closest("li")!.dataset.materialId);
  const insertion = [...study.server.bag];
  expect(rowIds()).toEqual(insertion);
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 社会33另范围" }));
  fireEvent.change(screen.getByRole("combobox", { name: "材料排序" }), {
    target: { value: "database" },
  });
  expect(rowIds()).toEqual([
    cards[3].id,
    cards[2].id,
    duplicate.id,
    cards[0].id,
    cards[1].id,
  ]);
  expect(
    screen.getByRole("checkbox", { name: "选择 社会33另范围" }),
  ).toHaveProperty("checked", true);
  const dataTransfer = transfer();
  fireEvent.dragStart(
    screen.getByRole("checkbox", { name: "选择 社会33另范围" }).closest("li")!,
    { dataTransfer },
  );
  expect(readResearchElementsDrop(dataTransfer)?.references).toEqual([
    { kind: "material", material_id: duplicate.id, concept: "问题" },
  ]);
  fireEvent.change(screen.getByRole("combobox", { name: "材料排序" }), {
    target: { value: "added" },
  });
  expect(rowIds()).toEqual(insertion);
  expect(study.server.bag).toEqual(insertion);
});

it("keeps exploration and pinning in a bottom action bar including filtered selections", async () => {
  const { props, view } = setup([
    card("dplace:EA033", "社会33", "D-PLACE"),
    card("wals:30A", "语言30", "WALS"),
  ]);
  const onExplore = vi.fn();
  const onProcess = vi.fn();
  view.rerender(<VariableBag {...props} onExplore={onExplore} onProcess={onProcess} />);
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 社会33" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 语言30" }));
  fireEvent.change(screen.getByRole("searchbox", { name: "查找本研究变量" }), {
    target: { value: "D-PLACE EA033" },
  });
  const footer = screen.getByRole("contentinfo", { name: "所选材料操作" });
  const list = screen
    .getByRole("checkbox", { name: "选择 社会33" })
    .closest("ul")!;
  expect(
    list.compareDocumentPosition(footer) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  fireEvent.click(within(footer).getByText("含 1 项未显示"));
  const hidden = within(footer).getByRole("list", { name: "未显示的所选材料" });
  expect(within(hidden).getByText("语言30")).toBeTruthy();
  expect(within(hidden).getByText(/筛选外，WALS 30A/)).toBeTruthy();
  expect(within(hidden).queryByText("社会33")).toBeNull();
  fireEvent.click(within(footer).getByRole("button", { name: "探索所选" }));
  expect(onExplore).toHaveBeenCalledWith(["dplace:EA033", "wals:30A"]);
  fireEvent.click(within(footer).getByRole("button", { name: "加工与范围" }));
  expect(onProcess).toHaveBeenCalledWith(["dplace:EA033", "wals:30A"]);
  fireEvent.click(
    within(footer).getByRole("button", { name: "不再固定（2）" }),
  );
  await waitFor(() => expect(workspaceApi.remove).toHaveBeenCalledTimes(2));
  expect(workspaceApi.remove).toHaveBeenCalledWith("r", "wals:30A");
});

it("opens each library entry on demand and remembers the reader and unfinished notes", async () => {
  const request = vi.fn(async () => Response.json({ items: [], total: 0 }));
  vi.stubGlobal("fetch", request);
  const { props, view, discover, study } = setup([]);
  study.server.exclusions = [];
  const enter = (tab: "variables" | "files" | "literature" | "readings", serial: number, visible = true) =>
    view.rerender(<VariableBag {...props} visible={visible} entry={{ tab, serial }} />);
  enter("readings", 1, false);
  expect(screen.queryByLabelText("搜索研究笔记")).toBeNull();
  expect(screen.queryByLabelText("选择上传文件")).toBeNull();
  expect(screen.queryByLabelText("查找本研究文献")).toBeNull();
  expect(request).not.toHaveBeenCalled();
  enter("variables", 2);
  fireEvent.click(screen.getByRole("button", { name: "查找变量" }));
  expect(discover).toHaveBeenCalledOnce();
  enter("files", 3);
  expect(screen.getByRole("button", { name: "上传文件" })).toBeTruthy();
  study.server.literature = [{
    work_id: "work", origin: "library", release: "r", document_id: null,
    title: "Kinship", authors: [], year: 2025, doi: null, file_sha256: null, readable: false,
  }];
  enter("literature", 4);
  const search = screen.getByRole("searchbox", { name: "查找本研究文献" });
  fireEvent.change(search, { target: { value: "kinship" } });
  expect(screen.getByRole("button", { name: "浏览文献目录" })).toBeTruthy();
  expect(request).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("tab", { name: "笔记" }));
  await screen.findByText(/核对原行或原文/);
  expect(request).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button", { name: "新建比较判据" }));
  const note = screen.getByLabelText("比较判据");
  fireEvent.change(note, { target: { value: "保留不同的读法" } });
  enter("literature", 4, false);
  enter("literature", 4);
  expect(screen.getByRole("tabpanel", { name: "笔记" })).toBeTruthy();
  enter("literature", 5);
  expect(screen.getByRole("searchbox", { name: "查找本研究文献" })).toHaveProperty("value", "kinship");
  enter("readings", 6);
  expect(screen.getByLabelText("比较判据")).toHaveProperty("value", "保留不同的读法");
});

it("keeps unpinned materials available for exploration, editing and processing", async () => {
  const { study, props, view } = setup();
  const onExplore = vi.fn();
  const onProcess = vi.fn();
  vi.mocked(study.refresh).mockImplementationOnce(async () => {study.server.bag = [];});
  view.rerender(<VariableBag {...props} onExplore={onExplore} onProcess={onProcess} />);
  const checkbox = screen.getByRole("checkbox", {name: "选择 语言现象"});
  fireEvent.click(checkbox);
  fireEvent.click(screen.getByRole("button", { name: "不再固定（1）" }));
  await screen.findByText("未固定");
  expect(screen.getByRole("checkbox", {name: "选择 语言现象"})).toBe(checkbox);
  expect(checkbox).toHaveProperty("checked", false);
  fireEvent.click(checkbox);
  fireEvent.click(screen.getByRole("button", { name: "探索所选：语言现象" }));
  fireEvent.click(screen.getByRole("button", { name: "加工与范围" }));
  expect(onExplore).toHaveBeenCalledWith(["grambank:GB001"]);
  expect(onProcess).toHaveBeenCalledWith(["grambank:GB001"]);
  fireEvent.click(screen.getByRole("button", { name: "编辑材料：语言现象" }));
  fireEvent.change(screen.getByLabelText("材料名称"), {target: {value: "保留的变量"}});
  fireEvent.click(screen.getByRole("button", {name: "保存名称"}));
  await waitFor(() => expect(workspaceApi.renameMaterial).toHaveBeenCalledWith(
    "r", "grambank:GB001", expect.objectContaining({name: "保留的变量"})));
  expect(workspaceApi.collectMaterials).not.toHaveBeenCalled();
  expect(workspaceApi.exclude).not.toHaveBeenCalled();
});

it("identifies same-name readings by scope, interpretation and basis and cites the exact adoption", () => {
  const { study, props, view, openCard } = setup();
  const [base] = study.server.materials;
  const first = {
    ...base, id: "first",
    adoption: {id: "first", digest: "scientific-version-a"},
  };
  const second = {
    ...base, id: "second",
    adoption: {id: "second", digest: "scientific-version-b"},
    scope: {kind: "language" as const, family_roots: ["fami1234"]},
    included_codes: ["1", "3"],
  };
  study.server.materials = [first, second];
  study.server.bag = [first.id];
  const readings = new Map([
    [first.adoption.digest, {
      material: first, interpretation: "来源原句", source_declaration: true,
    }],
    [second.adoption.digest, {
      material: second, interpretation: "只计独立双数标记", basis: "排除可选形式", source_declaration: false,
    }],
  ]);
  const onLocate = vi.fn();
  const onExplore = vi.fn();
  view.rerender(<VariableBag {...props} readings={readings} onLocate={onLocate} onExplore={onExplore} />);
  expect(screen.getByRole("tab", {name: "变量 2"})).toBeTruthy();
  const rows = screen.getAllByRole("listitem");
  expect(rows).toHaveLength(2);
  expect(within(rows[0]).getByText("按来源定义判读")).toBeTruthy();
  const other = within(rows[1]);
  expect(other.getByText("fami1234，仅取 1、3")).toBeTruthy();
  expect(other.getByText("只计独立双数标记")).toBeTruthy();
  expect(other.getByText("排除可选形式")).toBeTruthy();
  expect(document.body.textContent).not.toContain("scientific-version");
  fireEvent.click(other.getByRole("button", { name: "语言现象" }));
  expect(openCard).toHaveBeenCalledWith(second);
  fireEvent.click(other.getByRole("button", { name: "查看 语言现象 的用途" }));
  expect(onLocate).toHaveBeenCalledWith(second);
  for (const row of rows) fireEvent.click(within(row).getByRole("checkbox"));
  const expected = [first, second].map(m => ({
    kind: "material", material_id: m.id, adoption_digest: m.adoption.digest, concept: "问题",
  }));
  const dataTransfer = transfer();
  fireEvent.dragStart(rows[1], {dataTransfer});
  expect(readResearchElementsDrop(dataTransfer)?.references).toEqual(expected);
  const cite = screen.getByRole("button", {name: "就所选提问"});
  const attach = vi.fn();
  cite.addEventListener(RESEARCH_ATTACHMENT_EVENT, attach);
  fireEvent.click(cite);
  expect(attach.mock.calls[0][0].detail.references).toEqual(expected);
  for (const value of ["独立双数", "可选形式", "fami1234"]) {
    fireEvent.change(screen.getByRole("searchbox"), { target: { value } });
    expect(screen.getByRole("checkbox").closest("li")?.dataset.materialId).toEqual(second.id);
  }
  fireEvent.click(screen.getByRole("button", {name: "探索所选"}));
  expect(onExplore).toHaveBeenCalledWith([first.id, second.id]);
  study.server.exclusions = [{...study.server.exclusions[0], id: base.measurement.id}];
  view.rerender(<VariableBag {...props} readings={readings} onExplore={onExplore} />);
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(screen.queryByRole("button", {name: "探索所选"})).toBeNull();
});

it("moves to exact requested materials only on explicit navigation", () => {
  const cards = Array.from({length: 8}, (_, index) => card("GB" + index));
  const { study, props, view } = setup(cards);
  fireEvent.change(screen.getByRole("searchbox"), {target:{value:"GB0"}});
  fireEvent.click(screen.getByRole("checkbox", {name:"选择 GB0"}));
  fireEvent.click(screen.getByRole("tab", {name:"文献 0"}));
  study.server.materials = [...study.server.materials, {...study.server.materials[0], id: "added", name: "新材料"}];
  study.server.bag = [...study.server.bag, "added"];
  view.rerender(<VariableBag {...props} />);
  expect(screen.getByRole("tabpanel", {name:"文献 0"})).toBeTruthy();
  fireEvent.click(screen.getByRole("tab", {name:"变量 9"}));
  expect(screen.getByRole("searchbox")).toHaveProperty("value", "GB0");
  expect(screen.getByRole("checkbox", {name:"选择 GB0"})).toHaveProperty("checked", true);
  const requested = ["added", "GB1"];
  view.rerender(<VariableBag {...props} focusMaterials={requested} />);
  expect(screen.getByRole("searchbox")).toHaveProperty("value", "");
  expect(screen.getByRole("checkbox", {name:"选择 GB1"})).toHaveProperty("checked", true);
  expect(screen.getByText("已选 2")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name:"变量下一页"}));
  expect(screen.getByRole("checkbox", {name:"选择 新材料"})).toHaveProperty("checked", true);
  view.rerender(<VariableBag {...props} focusMaterials={requested} visible={false}/>);
  view.rerender(<VariableBag {...props} focusMaterials={requested} visible />);
  expect(screen.getByText("2 / 2")).toBeTruthy();
  expect(screen.getByRole("checkbox", {name:"选择 新材料"})).toHaveProperty("checked", true);
});
