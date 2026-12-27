// @vitest-environment jsdom
import type { ComponentProps } from "react";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { RESEARCH_ELEMENT_MIME } from "../shared/ResearchElement";
import { WorkspaceNavigation } from "./WorkspaceNavigation";
import type { WorkPage } from "./WorkPageTabs";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const analysis: WorkPage = { id: "a", title: "动产继承与双数标记", group: "analyses" };
const second: WorkPage = { id: "b", title: "仅精确配对", group: "analyses" };
const report: WorkPage = { id: "report", title: "研究报告", group: "reports", tooltip: "配对影响" };
function options(): ComponentProps<typeof WorkspaceNavigation> {
  return {
    title: "双数的比较", username: "Test", active: "overview", pages: [], recentPages: { current: [] },
    focused: false, historyOpen: false, following: false, assistantOpen: false, questions: [],
    onFocus: vi.fn(), onChoose: vi.fn(), onLogout: vi.fn(), onSelect: vi.fn(), onReport: vi.fn(),
    onHistory: vi.fn(), onQuestion: vi.fn(), onResource: vi.fn(), onClosePage: vi.fn(),
    onAssistant: vi.fn(), onDragOver: vi.fn(), onDrop: vi.fn(), onFollow: vi.fn(),
    statusRef: { current: null },
  };
}

const button = (name: string) => screen.getByRole("button", { name });

it("offers every resource to a new study with no questions or open pages", () => {
  const props = options();
  render(<WorkspaceNavigation {...props}/>);
  const trigger = within(screen.getByRole("banner")).getByRole("button", { name: "查找与导入" });
  expect(screen.queryByRole("button", { name: /材料架/ })).toBeNull();
  expect(screen.queryByRole("tablist")).toBeNull();
  expect(screen.queryByRole("navigation", { name: "研究问题" })).toBeNull();
  for (const [label, kind] of [
    ["查找变量", "variables"], ["上传文件", "files"], ["查看文献", "literature"],
    ["研究笔记", "readings"], ["全部材料", "all"],
  ]) {
    fireEvent.click(trigger);
    fireEvent.click(screen.getByRole("menuitem", { name: label }));
    expect(props.onResource).toHaveBeenLastCalledWith(kind);
    expect(screen.queryByRole("menu")).toBeNull();
    expect(document.activeElement).toBe(trigger);
  }
  expect(props.onQuestion).not.toHaveBeenCalled();
  expect(props.onSelect).not.toHaveBeenCalled();
});

it("lets the keyboard explore and dismiss the resource menu without opening a reader", () => {
  const props = options();
  render(<WorkspaceNavigation {...props}/>);
  const trigger = button("查找与导入");
  fireEvent.keyDown(trigger, { key: "ArrowUp" });
  const items = screen.getAllByRole("menuitem");
  expect(document.activeElement).toBe(items.at(-1));
  fireEvent.keyDown(document.activeElement!, { key: "ArrowDown" });
  expect(document.activeElement).toBe(items[0]);
  fireEvent.keyDown(items[0], { key: "End" });
  expect(document.activeElement).toBe(items.at(-1));
  fireEvent.keyDown(document.activeElement!, { key: "Escape" });
  expect(document.activeElement).toBe(trigger);
  expect(trigger.getAttribute("aria-expanded")).toBe("false");
  fireEvent.keyDown(trigger, { key: "ArrowDown" });
  expect(document.activeElement).toBe(screen.getByRole("menuitem", { name: "查找变量" }));
  fireEvent.pointerDown(button("研究图"));
  expect(screen.queryByRole("menu")).toBeNull();
  expect(props.onResource).not.toHaveBeenCalled();
});

it("keeps fixed destinations, question identity, open pages and running work in one directory", () => {
  const questions = [
    { id: "q1", text: "重复计数是否影响比较？" },
    { id: "q2", text: "仅使用精确配对并重新分配权重后，双数标记的比较结论是否改变？" },
  ];
  const running = { label: questions[1].text, open: vi.fn() };
  const props = options();
  render(<WorkspaceNavigation {...props} questions={questions} activeQuestion="q1"
    pages={[analysis, second]} running={running}/>);
  const sidebar = within(screen.getByRole("complementary", { name: "工作台导航" }));
  const list = sidebar.getByRole("tablist", { name: "研究工作区" });
  expect(sidebar.getByRole("button", { name: "收起目录" })).toBeTruthy();
  expect(button(questions[0].text).getAttribute("aria-current")).toBe("location");
  expect(button(questions[1].text).title).toBe(questions[1].text);
  fireEvent.click(button(questions[1].text));
  expect(props.onQuestion).toHaveBeenCalledWith("q2");
  expect(props.onSelect).not.toHaveBeenCalled();
  fireEvent.click(button("收起目录"));
  expect(sidebar.getByRole("tablist")).toBe(list);
  fireEvent.click(within(list).getByRole("tab", { name: second.title }));
  expect(props.onSelect).toHaveBeenCalledWith(second.id);
  fireEvent.click(button("正在处理，" + running.label));
  expect(running.open).toHaveBeenCalledOnce();
  fireEvent.click(button("研究图"));
  fireEvent.click(button("研究记录"));
  fireEvent.click(button("打开研究报告"));
  expect(props.onSelect).toHaveBeenLastCalledWith("overview");
  expect(props.onHistory).toHaveBeenCalledOnce();
  expect(props.onReport).toHaveBeenCalledOnce();
});

it("returns to a single permanent report entry after closing a different reader", () => {
  const props = options();
  const desk = (active: string, pages: WorkPage[]) => <>
    <WorkspaceNavigation {...props} pages={pages} active={active}/>
    <div role="tabpanel" id="workspace-panel-report" aria-labelledby="workspace-tab-report"/>
  </>;
  const view = render(desk("report", [analysis, report]));
  expect(screen.getByRole("tabpanel", { name: "研究报告" })).toBeTruthy();
  expect(screen.queryByRole("tab", { name: "研究报告" })).toBeNull();
  expect(button("打开研究报告").getAttribute("aria-current")).toBe("page");
  view.rerender(desk("a", [analysis, report]));
  fireEvent.click(button("收起目录"));
  fireEvent.click(button("关闭工作页 " + analysis.title));
  expect(props.onClosePage).toHaveBeenCalledWith("a", "report");
  view.rerender(desk("report", [report]));
  expect(document.activeElement).toBe(button("打开研究报告"));
  expect(screen.getByRole("tabpanel", { name: "研究报告" })).toBeTruthy();
  fireEvent.click(button("关闭工作页 研究报告"));
  expect(props.onClosePage).toHaveBeenLastCalledWith("report", "overview");
});

it("collapses on small screens after selection, preserving desktop preferences and focus mode", () => {
  vi.stubGlobal("innerWidth", 1440);
  const props = { ...options(), pages: [analysis], active: "a" };
  const view = render(<WorkspaceNavigation {...props}/>);
  expect(button("收起目录")).toBeTruthy();
  vi.stubGlobal("innerWidth", 480);
  fireEvent.resize(window);
  fireEvent.click(button("展开目录"));
  fireEvent.click(screen.getByRole("tab", { name: analysis.title }));
  expect(button("展开目录")).toBeTruthy();
  expect(props.onSelect).toHaveBeenCalledWith("a");
  vi.stubGlobal("innerWidth", 1366);
  fireEvent.resize(window);
  expect(button("收起目录")).toBeTruthy();
  fireEvent.keyDown(screen.getByRole("tab"), { key: "Escape" });
  expect(document.activeElement).toBe(button("展开目录"));
  view.rerender(<WorkspaceNavigation {...props} focused/>);
  expect(screen.queryByRole("complementary")).toBeNull();
  expect(screen.queryByRole("button", { name: "查找与导入" })).toBeNull();
  expect(document.getElementById("workspace-tab-a")).toBeNull();
  expect(button("退出沉浸")).toBeTruthy();
  view.rerender(<WorkspaceNavigation {...props}/>);
  expect(button("展开目录")).toBeTruthy();
  expect(screen.getByRole("tab", { selected: true }).id).toBe("workspace-tab-a");
});

it("retains drag access to materials and the assistant, including detached assistant controls", () => {
  const props = options();
  const view = render(<WorkspaceNavigation {...props}/>);
  const drag = { dataTransfer: { types: [RESEARCH_ELEMENT_MIME] } };
  fireEvent.dragEnter(button("查找与导入"), { dataTransfer: { types: ["text/plain"] } });
  expect(props.onResource).not.toHaveBeenCalled();
  fireEvent.dragEnter(button("查找与导入"), drag);
  expect(props.onResource).toHaveBeenCalledWith("all");
  const assistant = button("打开助手");
  fireEvent.dragEnter(assistant, drag);
  fireEvent.dragOver(assistant, drag);
  fireEvent.drop(assistant, drag);
  expect(props.onAssistant).toHaveBeenCalledWith(true);
  expect(props.onDragOver).toHaveBeenCalledOnce();
  expect(props.onDrop).toHaveBeenCalledOnce();
  const recall = vi.fn();
  view.rerender(<WorkspaceNavigation {...props} onRecall={recall}/>);
  fireEvent.dragEnter(button("前往独立助手"), drag);
  expect(props.onAssistant).toHaveBeenCalledOnce();
  fireEvent.click(button("收回助手"));
  expect(recall).toHaveBeenCalledOnce();
});
