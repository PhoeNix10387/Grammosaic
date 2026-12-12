// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import {
  classificationForest,
  ClassificationForest,
} from "./ClassificationForest";
import { classificationFixture } from "./__fixtures__/classification";
beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
afterEach(cleanup);
const openEdgeView = () => {
  fireEvent.click(screen.getByLabelText("其他分类操作"));
  fireEvent.click(screen.getByRole("button", { name: "原分类边" }));
};
it("uses only original edges, preserving internal-node languages, duplicate native records and disconnected display starts", () => {
  const value = classificationFixture(),
    original = structuredClone(value),
    model = classificationForest(value);
  expect(model.descendants.get("root")).toEqual(["L0", "L1", "L2", "L3"]);
  expect(model.associated.get("branch")?.map((l) => l.language_id)).toEqual([
    "L0",
    "L1",
  ]);
  expect(model.associated.get("internal")?.[0].language_id).toBe("L2");
  expect(model.children.get("internal")).toEqual(["dialect"]);
  expect(model.descendants.get("above-gap")).toEqual([]);
  expect(model.descendants.get("fragment")).toEqual(["L4"]);
  expect(model.parents.has("fragment")).toBe(false);
  expect(model.languages.has("L5")).toBe(true);
  expect(value).toEqual(original);
});

it("opens one language at its original lineage and preserves the user's view choice", () => {
  const source = classificationFixture();
  const language = source.languages.find((item) => item.node_id === "dialect")!;
  const value = {
    ...source,
    language_count: 1,
    unknown_language_count: 0,
    languages: [language],
    display_root_ids: ["root"],
    nodes: source.nodes.filter((node) =>
      ["root", "branch", "internal", "dialect"].includes(node.id),
    ),
    missing_node_ids: [],
  };
  const selectBranch = vi.fn();
  const view = render(
    <ClassificationForest
      value={value}
      model={classificationForest(value)}
      highlightedIds={null}
      selectBranch={selectBranch}
      chooseLanguage={vi.fn()}
    />,
  );
  expect(view.container.querySelectorAll(".classification-edge")).toHaveLength(
    3,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "高亮分类 Original dialect" }),
  );
  expect(selectBranch).toHaveBeenCalledWith([language.language_id]);
  fireEvent.click(screen.getByLabelText("其他分类操作"));
  fireEvent.click(screen.getByRole("button", { name: "冠图概览" }));
  expect(
    view.container
      .querySelector(".classification-forest")
      ?.getAttribute("data-view"),
  ).toBe("crowns");
});

it("packs equal marks for original records, keeps fragments separate and focuses actual subgroups", () => {
  const value = classificationFixture();
  const onSelectNode = vi.fn();
  const chooseLanguage = vi.fn();
  const props = {
    value,
    model: classificationForest(value),
    selectBranch: vi.fn(),
    onSelectNode,
    chooseLanguage,
  };
  const view = render(
    <ClassificationForest {...props} highlightedIds={["L2"]} />,
  );
  const leaves = () => [
    ...view.container.querySelectorAll("svg [data-language-id]"),
  ];
  expect(
    leaves()
      .map((mark) => mark.getAttribute("data-language-id"))
      .sort(),
  ).toEqual(["L0", "L1", "L2", "L3", "L4"]);
  expect(
    new Set(
      leaves().map((mark) => mark.querySelector("circle")?.getAttribute("r")),
    ).size,
  ).toBe(1);
  expect(view.container.querySelector('[data-node-id="branch"]')).toBeNull();
  expect(view.container.querySelectorAll(".classification-edge")).toHaveLength(
    0,
  );
  expect(screen.queryByText(/分类起点 ·|双击分支聚焦/)).toBeNull();
  expect(
    screen.getByRole("option", {
      name: "Detached classification · 1 · 上级缺失",
    }),
  ).toBeTruthy();
  const family = screen.getByRole("button", { name: "高亮分类 Source family" });
  expect(family.getAttribute("tabindex")).toBe("-1");
  const mainIds = props.model.descendants.get("root")!;
  view.rerender(<ClassificationForest {...props} highlightedIds={mainIds} />);
  expect(family.getAttribute("data-outline")).toBe("full");
  expect(view.container.querySelectorAll('.classification-crown-group[data-outline="full"]')).toHaveLength(1);
  expect(view.container.querySelectorAll('.classification-crown-language[data-outline="true"]')).toHaveLength(0);
  view.rerender(<ClassificationForest {...props} highlightedIds={["L2"]} />);
  expect(family.getAttribute("data-muted")).toBe("false");
  expect(
    screen
      .getByRole("button", { name: "高亮原语言 Fragment record" })
      .getAttribute("data-muted"),
  ).toBe("true");
  fireEvent.click(family, { shiftKey: true });
  expect(onSelectNode).toHaveBeenLastCalledWith(
    "root",
    ["L0", "L1", "L2", "L3"],
    "toggle",
  );
  const group = screen.getByRole("button", {
    name: "高亮分类 Internal language",
  });
  fireEvent.doubleClick(group);
  expect(
    leaves()
      .map((mark) => mark.getAttribute("data-language-id"))
      .sort(),
  ).toEqual(["L2", "L3"]);
  expect(onSelectNode).toHaveBeenCalledTimes(1);
  const record = screen.getByRole("button", {
    name: "高亮原语言 Internal record",
  });
  expect(record.getAttribute("aria-pressed")).toBe("true");
  expect(record.getAttribute("data-outline")).toBe("true");
  fireEvent.click(record, { metaKey: true });
  expect(chooseLanguage).toHaveBeenLastCalledWith("L2", record, "toggle");
  view.rerender(
    <ClassificationForest {...props} highlightedIds={["L2", "L3"]} />,
  );
  expect(group.getAttribute("data-outline")).toBe("full");
  expect(record.getAttribute("aria-pressed")).toBe("true");
  expect(
    leaves().every((mark) => mark.getAttribute("data-outline") === "false"),
  ).toBe(true);
  expect(
    within(screen.getByRole("navigation", { name: "分类祖先路径" })).getByRole(
      "button",
      { name: "Internal language" },
    ),
  ).toBeTruthy();
  view.rerender(
    <ClassificationForest
      {...props}
      highlightedIds={["L2", "L3"]}
      activeLanguageId="L2"
    />,
  );
  expect(record.getAttribute("data-outline")).toBe("true");
  fireEvent.click(screen.getByRole("button", { name: "返回森林" }));
  expect(leaves()).toHaveLength(5);
});

it("draws weighted observation sectors per record and reads coverage without collapsing missing states", () => {
  const value = classificationFixture();
  const view = render(
    <ClassificationForest
      value={value}
      model={classificationForest(value)}
      highlightedIds={null}
      selectBranch={vi.fn()}
      chooseLanguage={vi.fn()}
      coverage={{
        label: "Measurement",
        byLanguage: new Map([
          ["L0", "usable"],
          ["L1", "unavailable"],
          ["L2", "unresolved"],
        ]),
      }}
      languageColorSegments={
        new Map([
          [
            "L0",
            [
              { color: "#112233", label: "A", weight: 3 },
              { color: "#445566", label: "B", weight: 1 },
            ],
          ],
        ])
      }
    />,
  );
  const weighted = view.container.querySelector('svg [data-language-id="L0"]')!;
  const sectors = [...weighted.querySelectorAll("path")];
  expect(sectors.map((sector) => sector.getAttribute("fill"))).toEqual([
    "#112233",
    "#445566",
  ]);
  expect(sectors[0].getAttribute("d")).toContain(" 0 1 1 ");
  expect(sectors[1].getAttribute("d")).toContain(" 0 0 1 ");
  expect(weighted.querySelector("title")?.textContent).toContain("A · B");
  expect(
    view.container
      .querySelector('svg [data-language-id="L1"]')
      ?.getAttribute("data-state"),
  ).toBe("unavailable");
  expect(
    view.container
      .querySelector('svg [data-language-id="L3"]')
      ?.getAttribute("data-state"),
  ).toBe("absent");
  fireEvent.change(screen.getByRole("combobox", { name: "选择分类起点" }), {
    target: { value: "root" },
  });
  expect(screen.queryByText("覆盖记录")).toBeNull();
  openEdgeView();
  fireEvent.click(
    screen.getByRole("button", {
      name: "Source family · Measurement · 可用 1 · 不可用 1 · 未确定 1 · 无此资料 1",
    }),
  );
  expect(
    screen.getByText("可用 1 · 不可用 1 · 未确定 1 · 无此资料 1"),
  ).toBeTruthy();
});
it("highlights a branch using original IDs and offers independent reading for same-node records and unknown languages", () => {
  const value = classificationFixture(),
    select = vi.fn(),
    choose = vi.fn();
  render(
    <ClassificationForest
      value={value}
      model={classificationForest(value)}
      highlightedIds={null}
      selectBranch={select}
      chooseLanguage={choose}
    />,
  );
  openEdgeView();
  fireEvent.click(
    screen.getByRole("button", { name: "聚焦分类 Source family" }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "高亮分类 Shared classification" }),
  );
  expect(select).toHaveBeenLastCalledWith(["L0", "L1", "L2", "L3"]);
  fireEvent.click(
    screen.getByRole("button", { name: "聚焦分类 Shared classification" }),
  );
  fireEvent.click(
    screen.getByRole("button", {
      name: "查看关联原记录 Shared classification",
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Original one" }));
  expect(choose.mock.calls.at(-1)?.[0]).toBe("L1");
  fireEvent.click(
    screen.getByRole("button", {
      name: "查看关联原记录 Shared classification",
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Original zero" }));
  expect(choose.mock.calls.at(-1)?.[0]).toBe("L0");
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "返回森林" }));
  expect(screen.getByText("1 原语言 · 上级缺失")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "未完整映射 · 3" }));
  fireEvent.click(screen.getByRole("button", { name: "No code" }));
  expect(choose.mock.calls.at(-1)?.[0]).toBe("L5");
});
it("reveals the original classification path on map/table selection without making the language a synthetic leaf", () => {
  const value = classificationFixture(),
    model = classificationForest(value);
  const view = render(
    <ClassificationForest
      value={value}
      model={model}
      highlightedIds={null}
      selectBranch={vi.fn()}
      chooseLanguage={vi.fn()}
    />,
  );
  openEdgeView();
  view.rerender(
    <ClassificationForest
      value={value}
      model={model}
      activeLanguageId="L2"
      highlightedIds={["L2"]}
      selectBranch={vi.fn()}
      chooseLanguage={vi.fn()}
    />,
  );
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "查看关联原记录 Internal language" }),
  );
  expect(
    screen
      .getByRole("button", { name: "Internal record" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
  expect(
    screen.getByRole("button", { name: "聚焦分类 Original dialect" }),
  ).toBeTruthy();
  view.rerender(
    <ClassificationForest
      value={value}
      model={model}
      activeLanguageId="L5"
      highlightedIds={["L5"]}
      selectBranch={vi.fn()}
      chooseLanguage={vi.fn()}
    />,
  );
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "未完整映射 · 3" }));
  expect(screen.getByText("未完整映射的原语言 · 3") !== null).toBe(true);
  expect(model.associated.get("internal")?.[0].language_id).toBe("L2");
});
it("does not fabricate roots for empty collections or repair bad/cyclic edges", () => {
  const empty = {
    ...classificationFixture(),
    nodes: [],
    edges: [],
    display_root_ids: [],
    languages: [],
    language_count: 0,
    unknown_language_count: 0,
  };
  render(
    <ClassificationForest
      value={empty}
      model={classificationForest(empty)}
      highlightedIds={null}
      selectBranch={vi.fn()}
      chooseLanguage={vi.fn()}
    />,
  );
  expect(screen.getByText("暂无语言记录")).toBeTruthy();
  const bad = classificationFixture();
  bad.edges.push({ parent_id: "above-gap", child_id: "fragment" });
  expect(() => classificationForest(bad)).toThrow("分类边");
  const cycle = classificationFixture();
  cycle.nodes.find((n) => n.id === "root")!.parent_id = "dialect";
  cycle.edges.push({ parent_id: "dialect", child_id: "root" });
  expect(() => classificationForest(cycle)).toThrow("循环");
});

it("draws only supplied parent-child edges and navigates locally without changing the selection", () => {
  const value = classificationFixture();
  const select = vi.fn();
  const root = render(
    <ClassificationForest
      value={value}
      model={classificationForest(value)}
      highlightedIds={null}
      selectBranch={select}
      chooseLanguage={vi.fn()}
    />,
  );
  openEdgeView();
  expect(root.container.querySelector("foreignObject")).toBeNull();
  expect(root.container.querySelectorAll(".classification-edge")).toHaveLength(
    3,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "聚焦分类 Source family" }),
  );
  const edges = [...root.container.querySelectorAll(".classification-edge")];
  expect(
    edges.map((edge) => [
      edge.getAttribute("data-parent-id"),
      edge.getAttribute("data-child-id"),
    ]),
  ).toEqual([
    ["root", "branch"],
    ["branch", "internal"],
    ["internal", "dialect"],
  ]);
  expect(edges.every((edge) => edge.getAttribute("d")?.includes(" C"))).toBe(
    true,
  );
  expect(select).not.toHaveBeenCalled();
  const canvas = screen.getByRole("group", { name: /分类树画布/ });
  const initial = canvas.querySelector("g")!.getAttribute("transform");
  fireEvent.keyDown(canvas, { key: "ArrowRight" });
  expect(canvas.querySelector("g")!.getAttribute("transform")).not.toBe(
    initial,
  );
  fireEvent.keyDown(canvas, { key: "Home" });
  expect(canvas.querySelector("g")!.getAttribute("transform")).toBe(initial);
  for (const modifiers of [{}, { ctrlKey: true }, { metaKey: true }]) {
    const event = new WheelEvent("wheel", {
      bubbles: true,
      cancelable: true,
      deltaY: -100,
      ...modifiers,
    });
    canvas.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(
      !("ctrlKey" in modifiers) && !("metaKey" in modifiers),
    );
  }
  fireEvent.click(
    screen.getByRole("button", { name: "收起分类 Source family" }),
  );
  expect(root.container.querySelectorAll(".classification-edge")).toHaveLength(
    0,
  );
});

it("keeps every original root in the pannable forest", () => {
  const value = classificationFixture();
  for (let index = 0; index < 9; index++) {
    value.nodes.push({
      ...value.nodes[0],
      id: `extra-${index}`,
      glottocode: `extra-${index}`,
      name: `Additional root ${index}`,
      parent_id: null,
    });
    value.display_root_ids.push(`extra-${index}`);
  }
  const root = render(
    <ClassificationForest
      value={value}
      model={classificationForest(value)}
      highlightedIds={null}
      selectBranch={vi.fn()}
      chooseLanguage={vi.fn()}
    />,
  );
  openEdgeView();
  expect(root.container.querySelectorAll("g[data-node-id]").length).toBe(
    value.display_root_ids.length + 3,
  );
  expect(
    screen.getByRole("button", { name: "聚焦分类 Additional root 8" }),
  ).toBeTruthy();
  expect(screen.queryByRole("button", { name: "下一组分类" })).toBeNull();
});

it("colors original descendants by explicit coverage and reads exact distinct records without treating absent data as unavailable", () => {
  const value = classificationFixture();
  const onSelectNode = vi.fn();
  const choose = vi.fn();
  const root = render(
    <ClassificationForest
      value={value}
      model={classificationForest(value)}
      highlightedIds={["L0"]}
      selectBranch={vi.fn()}
      onSelectNode={onSelectNode}
      chooseLanguage={choose}
      coverage={{
        label: "Measurement",
        byLanguage: new Map([
          ["L0", "usable"],
          ["L1", "unavailable"],
          ["L2", "unresolved"],
        ]),
      }}
    />,
  );
  openEdgeView();
  const coverage = screen.getByRole("button", {
    name: "Source family · Measurement · 可用 1 · 不可用 1 · 未确定 1 · 无此资料 1",
  });
  expect(
    root.container.querySelector('[data-node-id="root"] [data-state="usable"]'),
  ).toBeTruthy();
  fireEvent.click(
    screen.getByRole("button", { name: "高亮分类 Source family" }),
    { shiftKey: true },
  );
  expect(onSelectNode).toHaveBeenLastCalledWith(
    "root",
    ["L0", "L1", "L2", "L3"],
    "toggle",
  );
  fireEvent.click(coverage);
  expect(
    screen.getByText("可用 1 · 不可用 1 · 未确定 1 · 无此资料 1"),
  ).toBeTruthy();
  expect(screen.getByRole("button", { name: "Original zero" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Original one" })).toBeTruthy();
  fireEvent.change(screen.getByRole("textbox", { name: "查找原语言" }), {
    target: { value: "L1" },
  });
  expect(screen.queryByRole("button", { name: "Original zero" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Original one" }), {
    metaKey: true,
  });
  expect(choose).toHaveBeenLastCalledWith(
    "L1",
    expect.any(HTMLElement),
    "toggle",
  );
  expect(onSelectNode).toHaveBeenCalledTimes(1);
});

it("dismisses language reading windows on ordinary navigation and hides any open modal when the forest becomes invisible", () => {
  const value = classificationFixture(),
    model = classificationForest(value),
    chooseLanguage = vi.fn();
  const props = {
    value,
    model,
    highlightedIds: null,
    selectBranch: vi.fn(),
    chooseLanguage,
  };
  const view = render(<ClassificationForest {...props} />);
  fireEvent.click(screen.getByRole("button", { name: "查找语言" }));
  fireEvent.click(screen.getByRole("button", { name: "Original zero" }), {
    shiftKey: true,
  });
  expect(screen.getByRole("dialog")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Original one" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "查找语言" }));
  view.rerender(<ClassificationForest {...props} visible={false} />);
  expect(screen.queryByRole("dialog")).toBeNull();
  view.rerender(<ClassificationForest {...props} />);
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("finds an original classification directly without changing language selection", () => {
  const value = classificationFixture();
  const select = vi.fn();
  render(
    <ClassificationForest
      value={value}
      model={classificationForest(value)}
      highlightedIds={null}
      selectBranch={select}
      chooseLanguage={vi.fn()}
    />,
  );
  openEdgeView();
  fireEvent.change(
    screen.getByRole("searchbox", { name: "查找分类名称或 Glottocode" }),
    { target: { value: "internal" } },
  );
  fireEvent.change(screen.getByRole("combobox", { name: "直达分类" }), {
    target: { value: "internal" },
  });
  expect(
    screen.getByRole("button", { name: "聚焦分类 Original dialect" }),
  ).toBeTruthy();
  expect(select).not.toHaveBeenCalled();
  const canvas = screen.getByRole("group", { name: /分类树画布/ });
  const centered = canvas.querySelector("g")!.getAttribute("transform");
  fireEvent.keyDown(canvas, { key: "ArrowRight" });
  fireEvent.click(
    screen.getByRole("button", { name: "聚焦分类 Internal language" }),
  );
  expect(canvas.querySelector("g")!.getAttribute("transform")).toBe(centered);
  expect(screen.getByRole("searchbox").getAttribute("value")).toBe("");
});

it("fills the measured height with compact rows and keeps five children together", () => {
  const callbacks: ResizeObserverCallback[] = [];
  class Observer {
    constructor(callback: ResizeObserverCallback) {
      callbacks.push(callback);
    }
    observe() {
      callbacks.at(-1)!(
        [
          { contentRect: { width: 300, height: 430 } },
        ] as unknown as ResizeObserverEntry[],
        this as unknown as ResizeObserver,
      );
    }
    disconnect() {}
    unobserve() {}
  }
  vi.stubGlobal("ResizeObserver", Observer);
  try {
    const value = classificationFixture();
    for (let index = 0; index < 4; index++) {
      value.nodes.push({
        ...value.nodes[1],
        id: `child${index}`,
        name: `Child ${index}`,
        glottocode: `child${index}`,
      });
      value.edges.push({ parent_id: "root", child_id: `child${index}` });
    }
    const view = render(
      <ClassificationForest
        value={value}
        model={classificationForest(value)}
        highlightedIds={null}
        selectBranch={vi.fn()}
        chooseLanguage={vi.fn()}
      />,
    );
    openEdgeView();
    fireEvent.click(
      screen.getByRole("button", { name: "聚焦分类 Source family" }),
    );
    expect(
      view.container.querySelectorAll(".classification-edge"),
    ).toHaveLength(5);
    expect(screen.queryByRole("button", { name: "下一组分类" })).toBeNull();
  } finally {
    vi.unstubAllGlobals();
  }
});

it("expands branches independently across roots and retains deeper expansion after collapsing a parent", () => {
  const value = classificationFixture();
  value.nodes.push({
    ...value.nodes[1],
    id: "other-child",
    glottocode: "other-child",
    name: "Other child",
    parent_id: "above-gap",
  });
  value.edges.push({ parent_id: "above-gap", child_id: "other-child" });
  const root = render(
    <ClassificationForest
      value={value}
      model={classificationForest(value)}
      highlightedIds={null}
      selectBranch={vi.fn()}
      chooseLanguage={vi.fn()}
    />,
  );
  openEdgeView();
  expect(
    screen.getByRole("button", { name: "收起分类 Source family" }),
  ).toBeTruthy();
  expect(
    screen.getByRole("button", { name: "收起分类 Shared classification" }),
  ).toBeTruthy();
  fireEvent.click(
    screen.getByRole("button", { name: "展开分类 Above missing ancestor" }),
  );
  expect(
    root.container.querySelector('[data-node-id="internal"]'),
  ).toBeTruthy();
  expect(
    root.container.querySelector('[data-node-id="other-child"]'),
  ).toBeTruthy();
  const rootX = Number(
    root.container
      .querySelector('[data-node-id="root"]')!
      .getAttribute("transform")!
      .match(/translate\(([^,]+)/)![1],
  );
  const childX = Number(
    root.container
      .querySelector('[data-node-id="internal"]')!
      .getAttribute("transform")!
      .match(/translate\(([^,]+)/)![1],
  );
  expect(childX).toBeGreaterThan(rootX);
  fireEvent.click(
    screen.getByRole("button", { name: "收起分类 Source family" }),
  );
  expect(root.container.querySelector('[data-node-id="internal"]')).toBeNull();
  expect(
    root.container.querySelector('[data-node-id="other-child"]'),
  ).toBeTruthy();
  fireEvent.click(
    screen.getByRole("button", { name: "展开分类 Source family" }),
  );
  expect(
    root.container.querySelector('[data-node-id="internal"]'),
  ).toBeTruthy();
});

it("keeps an original-record list open while selection changes and offers SVG annotations and record inspection", () => {
  const value = classificationFixture(),
    model = classificationForest(value);
  const inspect = vi.fn(),
    choose = vi.fn();
  const props = {
    value,
    model,
    highlightedIds: null,
    selectBranch: vi.fn(),
    chooseLanguage: choose,
    keepLanguageListOpen: true,
    onInspectLanguage: inspect,
    renderNodeAnnotation: (id: string) => <circle data-annotation={id} r="3" />,
    annotationControl: <span>Measurement selector</span>,
  };
  const view = render(<ClassificationForest {...props} />);
  openEdgeView();
  expect(
    view.container.querySelector('svg [data-annotation="root"]'),
  ).toBeTruthy();
  expect(screen.getByText("Measurement selector")).toBeTruthy();
  fireEvent.click(
    screen.getByRole("button", {
      name: "查看关联原记录 Shared classification",
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Original one" }));
  expect(choose.mock.calls.at(-1)?.[0]).toBe("L1");
  view.rerender(<ClassificationForest {...props} activeLanguageId="L1" />);
  expect(screen.getByRole("dialog")).toBeTruthy();
  fireEvent.click(
    screen.getByRole("button", { name: "查看原记录 Original one" }),
  );
  expect(inspect).toHaveBeenLastCalledWith("L1");
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "查看关联原记录 Internal language" }),
  );
  expect(inspect).toHaveBeenLastCalledWith("L2");
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("shows every populated start, keeping selected branches separate at missing edges and internal associations", () => {
  const value = classificationFixture();
  const onFocusCrown = vi.fn();
  const onSelectNode = vi.fn();
  const props = {
    sampleOverview: true,
    value,
    model: classificationForest(value),
    highlightedIds: ["L0", "L1", "L2", "L3", "L4", "L6"],
    chooseLanguage: vi.fn(),
    selectBranch: vi.fn(),
    onSelectNode,
    onFocusCrown,
  };
  const { container, rerender } = render(<ClassificationForest {...props} />);
  expect(container.querySelectorAll(".classification-crowns[data-indexed] .classification-crown-label")).toHaveLength(2);
  const marks = [...container.querySelectorAll(".classification-crown-language circle:first-of-type")];
  expect(marks).toHaveLength(5);
  expect(new Set(marks.map((el) => el.getAttribute("r"))).size).toBe(1);
  const family = screen.getByRole("button", { name: "高亮分类 Source family" });
  fireEvent.keyDown(family, { key: "Enter" });
  expect(onSelectNode).toHaveBeenCalledWith("root", ["L0", "L1", "L2", "L3"], "replace");
  fireEvent.click(screen.getByRole("button", { name: "展开所选分支" }));
  const paths = screen.getByRole("region", { name: "选中语言的分类路径" });
  expect(paths.querySelectorAll("[data-node-id]")).toHaveLength(5);
  expect(paths.querySelectorAll('[data-node-id="branch"] > [data-language-id]')).toHaveLength(2);
  expect(paths.querySelector('[data-node-id="internal"] > [data-language-id="L2"]')).toBeTruthy();
  expect(paths.querySelector('[data-node-id="fragment"]')?.hasAttribute("data-parent-id")).toBe(false);
  expect(within(paths).getByText("上级缺失")).toBeTruthy();
  expect(within(paths).getByText(/没有对应分类节点的语言 · Node absent/)).toBeTruthy();
  expect([...paths.querySelectorAll("[data-parent-id]")].map((el) => ({
    child_id: el.getAttribute("data-node-id"),
    parent_id: el.getAttribute("data-parent-id"),
  }))).toEqual(value.edges);
  fireEvent.keyDown(paths, { key: "Escape" });
  expect(paths.isConnected).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "返回森林" }));
  expect(onFocusCrown).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "原分类边" }));
  expect(container.querySelector(".classification-edge")).toBeTruthy();
  rerender(<ClassificationForest {...props} highlightedIds={null} />);
  expect(screen.queryByRole("button", { name: "展开所选分支" })).toBeNull();
});
