// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import { ExplorationTopology } from "./ExplorationTopology";
import { classificationFixture } from "./__fixtures__/classification";

const topology = () => ({
  ...classificationFixture(),
  read_assets_id: "bound-assets",
});
beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
afterEach(cleanup);
function openEdges() {
  fireEvent.click(screen.getByLabelText("其他分类操作"));
  fireEvent.click(screen.getByRole("button", { name: "原分类边" }));
}

it("selects original records with family hints only for actual roots", () => {
  const onSelection = vi.fn();
  render(
    <ExplorationTopology topology={topology()} onSelection={onSelection} />,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "高亮分类 Source family" }),
  );
  expect(onSelection).toHaveBeenLastCalledWith(
    { languageIds: ["L0", "L1", "L2", "L3"], familyRoot: "root", label: "Source family" },
    "replace",
    "dim",
  );
  openEdges();
  fireEvent.click(
    screen.getByRole("button", { name: "聚焦分类 Source family" }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "高亮分类 Shared classification" }),
  );
  expect(onSelection).toHaveBeenLastCalledWith(
    { languageIds: ["L0", "L1", "L2", "L3"], label: "Shared classification" },
    "replace",
    "dim",
  );
  fireEvent.click(screen.getByRole("button", { name: "返回森林" }));
  fireEvent.click(
    screen.getByRole("button", { name: "高亮分类 Detached classification" }),
  );
  expect(onSelection).toHaveBeenLastCalledWith(
    { languageIds: ["L4"], label: "Detached classification" },
    "replace",
    "dim",
  );
});

it("reveals an exact map or table selection and selects its original record", () => {
  const onSelection = vi.fn();
  render(
    <ExplorationTopology
      topology={topology()}
      selectedLanguage="L2"
      onSelection={onSelection}
    />,
  );
  expect(screen.getByRole("button", { name: "上一级" })).toBeTruthy();
  expect(
    screen
      .getByRole("button", { name: "高亮原语言 Internal record" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
  fireEvent.click(screen.getByRole("button", { name: "查找语言" }));
  const language = screen.getByRole("button", { name: "Internal record" });
  fireEvent.click(language);
  expect(onSelection).toHaveBeenLastCalledWith(
    { languageIds: ["L2"], label: "Internal record" },
    "replace",
  );
});

it("emits controlled original-ID selections and reserves family hints for genuine roots", () => {
  const onSelection = vi.fn();
  render(
    <ExplorationTopology
      topology={topology()}
      onSelection={onSelection}
      highlightedLanguageIds={["L1"]}
    />,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "高亮分类 Source family" }),
    { ctrlKey: true },
  );
  expect(onSelection).toHaveBeenLastCalledWith(
    { languageIds: ["L0", "L1", "L2", "L3"], familyRoot: "root", label: "Source family" },
    "toggle",
    "dim",
  );
  fireEvent.click(
    screen.getByRole("button", { name: "高亮分类 Detached classification" }),
  );
  expect(onSelection).toHaveBeenLastCalledWith(
    { languageIds: ["L4"], label: "Detached classification" },
    "replace",
    "dim",
  );
  fireEvent.click(screen.getByRole("button", { name: "清除分类高亮" }));
  expect(onSelection).toHaveBeenLastCalledWith({ languageIds: [] }, "replace");
});

it("keeps the language list open for controlled selections so several records can be selected", () => {
  const onSelection = vi.fn();
  render(
    <ExplorationTopology topology={topology()} onSelection={onSelection} />,
  );
  fireEvent.click(screen.getByRole("button", { name: "查找语言" }));
  fireEvent.click(screen.getByRole("button", { name: "Original zero" }));
  expect(screen.getByRole("dialog")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Original one" }), {
    ctrlKey: true,
  });
  expect(onSelection).toHaveBeenLastCalledWith(
    { languageIds: ["L1"], label: "Original one" },
    "toggle",
  );
  expect(screen.getByRole("dialog")).toBeTruthy();
});

it("draws independent roots and expandable branches ordered by supplied joint counts", () => {
  const value = topology();
  value.display_root_ids = ["above-gap", "root", "fragment"];
  const { container } = render(
    <ExplorationTopology
      topology={value}
      coverage={{
        label: "整组共同可用",
        byLanguage: new Map([
          ["L4", "usable"],
          ["L0", "unavailable"],
          ["L1", "unresolved"],
        ]),
      }}
      onSelection={vi.fn()}
    />,
  );
  openEdges();
  const point = (id: string) =>
    container
      .querySelector(`[data-node-id="${id}"]`)!
      .getAttribute("transform")!
      .match(/[\d.]+/g)!
      .map(Number);
  // Roots form separate trees, not cards in a tile grid; no fake connecting root.
  expect(point("fragment")[0]).toBe(point("root")[0]);
  expect(point("fragment")[1]).toBeLessThan(point("root")[1]);
  expect(container.querySelector("foreignObject")).toBeNull();
  const expand = screen.queryByRole("button", {
    name: "展开分类 Source family",
  });
  if (expand) fireEvent.click(expand);
  expect(point("branch")[0]).toBeGreaterThan(point("root")[0]);
  expect(
    container.querySelector('[data-parent-id="root"][data-child-id="branch"]'),
  ).toBeTruthy();
  expect(container.querySelector('[data-child-id="fragment"]')).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: "收起分类 Source family" }),
  );
  expect(container.querySelector('[data-node-id="branch"]')).toBeNull();
  for (const root of value.display_root_ids)
    expect(container.querySelector(`[data-node-id="${root}"]`)).toBeTruthy();
});

it("retains canvas wheel zoom and keyboard navigation with controls inside the canvas area", () => {
  const { container } = render(
    <ExplorationTopology topology={topology()} onSelection={vi.fn()} />,
  );
  openEdges();
  const canvas = screen.getByRole("group", { name: /分类树画布/ });
  const drawing = canvas.firstElementChild!;
  const before = drawing.getAttribute("transform");
  fireEvent.wheel(canvas, { deltaY: -120, clientX: 100, clientY: 100 });
  expect(drawing.getAttribute("transform")).not.toBe(before);
  fireEvent.keyDown(canvas, { key: "Home" });
  const home = drawing.getAttribute("transform");
  expect(home).not.toBeNull();
  fireEvent.keyDown(canvas, { key: "ArrowRight" });
  expect(drawing.getAttribute("transform")).not.toBe(home);
  fireEvent.keyDown(canvas, { key: "Home" });
  expect(drawing.getAttribute("transform")).toBe(home);
  const browserZoom = new WheelEvent("wheel", {
    deltaY: -120,
    ctrlKey: true,
    bubbles: true,
    cancelable: true,
  });
  fireEvent(canvas, browserZoom);
  expect(browserZoom.defaultPrevented).toBe(false);
  expect(
    container.querySelector(
      '.classification-overlay [aria-label="分类树工具"]',
    ),
  ).toBeTruthy();
});
