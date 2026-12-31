// @vitest-environment jsdom
import type { ComponentProps } from "react";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { RESEARCH_ELEMENT_MIME } from "../shared/ResearchElement";
import { BrowserDrafts, DraftContext } from "../shared/browserDrafts";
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
    title: "双数的比较", onRename: vi.fn(), username: "Test", active: "overview", pages: [],
    focused: false, historyOpen: false, following: false, assistantOpen: false, questions: [],
    onFocus: vi.fn(), onChoose: vi.fn(), onLogout: vi.fn(), onSelect: vi.fn(), onReport: vi.fn(),
    onHistory: vi.fn(), onQuestion: vi.fn(), onResource: vi.fn(), onClosePage: vi.fn(),
    onAssistant: vi.fn(), onDragOver: vi.fn(), onDrop: vi.fn(), onFollow: vi.fn(),
    statusRef: { current: null },
  };
}

const button = (name: string) => screen.getByRole("button", { name });

function editName(title: string) {
  fireEvent.click(button(`编辑研究名称，${title}`));
  return screen.getByRole<HTMLInputElement>("textbox", { name: "研究名称" });
}

it("selects the full study name and submits once on Enter after IME composition", () => {
  const props = options();
  const view = render(<WorkspaceNavigation {...props}/>);
  const field = editName(props.title);
  expect(document.activeElement).toBe(field);
  expect(field.value).toBe(props.title);
  expect([field.selectionStart, field.selectionEnd]).toEqual([0, props.title.length]);
  expect(field.maxLength).toBe(200);
  fireEvent.change(field, { target: { value: "双数" } });
  fireEvent.keyDown(field, { key: "Enter", isComposing: true });
  fireEvent.keyDown(field, { key: "Escape", isComposing: true });
  fireEvent.keyDown(field, { key: "Enter", keyCode: 229 });
  expect(document.activeElement).toBe(field);
  expect(props.onRename).not.toHaveBeenCalled();
  fireEvent.change(field, { target: { value: "  双数与动产继承  " } });
  fireEvent.keyDown(field, { key: "Enter" });
  expect(props.onRename).toHaveBeenCalledExactlyOnceWith("双数与动产继承");
  view.rerender(<WorkspaceNavigation {...props} title="双数与动产继承"/>);
  expect(document.activeElement).toBe(button("编辑研究名称，双数与动产继承"));
});

it("cancels on Escape and leaves the name intact for blank, unchanged or invalid values", () => {
  const props = options();
  render(<WorkspaceNavigation {...props}/>);
  const field = editName(props.title);
  fireEvent.change(field, { target: { value: "待定" } });
  fireEvent.keyDown(field, { key: "Escape" });
  expect(document.activeElement).toBe(button(`编辑研究名称，${props.title}`));
  for (const value of ["　 ", ` ${props.title} `, "名".repeat(201)]) {
    const field = editName(props.title);
    fireEvent.change(field, { target: { value } });
    fireEvent.blur(field);
  }
  expect(props.onRename).not.toHaveBeenCalled();
  expect(screen.getByText(props.title)).toBeTruthy();
});

it("accepts an incoming name on untouched blur and preserves an edited draft until blur", () => {
  const props = { ...options(), title: "未命名研究" };
  const view = render(<WorkspaceNavigation {...props}/>);
  const field = editName(props.title);
  view.rerender(<WorkspaceNavigation {...props} title="双数标记"/>);
  fireEvent.blur(field);
  expect(props.onRename).not.toHaveBeenCalled();

  const draft = editName("双数标记");
  const name = "双数与动产继承？".padEnd(200, "按语系分组");
  fireEvent.change(draft, { target: { value: name } });
  view.rerender(<WorkspaceNavigation {...props} title="双数的跨语言比较"/>);
  expect(draft.value).toBe(name);
  const next = button("查找与导入");
  act(() => next.focus());
  expect(props.onRename).toHaveBeenCalledExactlyOnceWith(name);
  view.rerender(<WorkspaceNavigation {...props} title={name}/>);
  expect(document.activeElement).toBe(next);
  expect(button(`编辑研究名称，${name}`).title).toBe(name);
  expect(button(`编辑研究名称，${name}`).textContent).toBe(name);
  expect(editName(name).value).toBe(name);
});

it("closes the account menu on outside pointer or focus and restores focus only on Escape", () => {
  const props = options();
  const view = render(<WorkspaceNavigation {...props}/>);
  const trigger = screen.getByLabelText("账户 Test");
  const menu = trigger.closest("details")!;
  fireEvent.click(trigger);
  expect(menu.open).toBe(true);
  fireEvent.pointerDown(document.body);
  expect(menu.open).toBe(false);

  fireEvent.click(trigger);
  button("退出账户").focus();
  expect(menu.open).toBe(true);
  const overview = button("研究图");
  overview.focus();
  expect(menu.open).toBe(false);
  expect(document.activeElement).toBe(overview);

  fireEvent.click(trigger);
  fireEvent.keyDown(button("退出账户"), { key: "Escape" });
  expect(menu.open).toBe(false);
  expect(document.activeElement).toBe(trigger);
  expect(props.onLogout).not.toHaveBeenCalled();

  fireEvent.click(trigger);
  view.rerender(<WorkspaceNavigation {...props} focused/>);
  view.rerender(<WorkspaceNavigation {...props}/>);
  expect(menu.open).toBe(false);
  fireEvent.click(trigger);
  view.rerender(<WorkspaceNavigation {...props} active="a" pages={[analysis]}/>);
  expect(menu.open).toBe(false);
});

it("opens draft settings from the account menu and leaves the menu closed", () => {
  const prototype = HTMLDialogElement.prototype;
  const original = Object.getOwnPropertyDescriptors(prototype);
  Object.assign(prototype, {
    showModal(this: HTMLDialogElement) { this.open = true; },
    close(this: HTMLDialogElement) { this.open = false; },
  });
  try {
    const view = render(<DraftContext.Provider value={new BrowserDrafts("navigation-test")}>
      <WorkspaceNavigation {...options()}/>
    </DraftContext.Provider>);
    const trigger = screen.getByLabelText("账户 Test");
    fireEvent.click(trigger);
    const drafts = button("管理本机草稿");
    fireEvent.pointerDown(drafts);
    fireEvent.click(drafts);
    expect(trigger.closest("details")!.open).toBe(false);
    expect(screen.getByRole("dialog", { name: "本机草稿" })).toBeTruthy();
    view.unmount();
  } finally {
    for (const key of ["showModal", "close"] as const) {
      if (original[key]) Object.defineProperty(prototype, key, original[key]);
      else Reflect.deleteProperty(prototype, key);
    }
  }
});

it("offers every resource to a new study with no questions or open pages", () => {
  const props = options();
  render(<WorkspaceNavigation {...props}/>);
  const trigger = within(screen.getByRole("banner")).getByRole("button", { name: "查找与导入" });
  expect(screen.queryByRole("button", { name: /材料架/ })).toBeNull();
  expect(screen.queryByRole("tablist")).toBeNull();
  expect(screen.queryByRole("navigation", { name: "研究问题" })).toBeNull();
  for (const [label, kind] of [
    ["查找变量", "variables"], ["上传文件", "upload"], ["全部材料", "all"],
    ["已收藏文献", "literature"], ["研究笔记", "readings"],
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

it("keeps the two groups keyboard accessible while the study file is uploading", () => {
  const props = options();
  render(<WorkspaceNavigation {...props} uploading/>);
  fireEvent.click(button("查找与导入"));
  const actions = within(screen.getByRole("group", { name: "获取材料" }));
  const saved = within(screen.getByRole("group", { name: "查看已有材料" }));
  const upload = actions.getByRole("menuitem", { name: "正在上传…" });
  expect(upload).toHaveProperty("disabled", true);
  fireEvent.click(upload);
  expect(props.onResource).not.toHaveBeenCalled();
  fireEvent.keyDown(actions.getByRole("menuitem", { name: "查找变量" }), { key: "ArrowDown" });
  expect(document.activeElement).toBe(saved.getByRole("menuitem", { name: "全部材料" }));
  expect(saved.getAllByRole("menuitem").map(item => item.textContent)).toEqual([
    "全部材料", "已收藏文献", "研究笔记",
  ]);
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
  expect(sidebar.getByText("研究目录")).toBeTruthy();
  expect(button(questions[0].text).getAttribute("aria-current")).toBe("location");
  expect(button(questions[1].text).title).toBe(questions[1].text);
  fireEvent.click(button(questions[1].text));
  expect(props.onQuestion).toHaveBeenCalledWith("q2");
  expect(props.onSelect).not.toHaveBeenCalled();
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
  fireEvent.click(button("关闭工作页 " + analysis.title));
  expect(props.onClosePage).toHaveBeenCalledWith("a");
  view.rerender(desk("report", [report]));
  expect(document.activeElement).toBe(button("打开研究报告"));
  expect(screen.getByRole("tabpanel", { name: "研究报告" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "关闭工作页 研究报告" })).toBeNull();
  fireEvent.keyDown(button("打开研究报告"), {key: "Delete"});
  expect(props.onClosePage).toHaveBeenCalledTimes(1);
});

it("places an incoming reply to the left of the resource menu", () => {
  const props = options();
  const view = render(<WorkspaceNavigation {...props}/>);
  const trigger = button("查找与导入");
  view.rerender(<WorkspaceNavigation {...props} onReply={vi.fn()}/>);
  expect(button("查找与导入")).toBe(trigger);
  expect(button("查看新回复").compareDocumentPosition(trigger) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

it("keeps named pages visible on desktop and opens a full directory on mobile", () => {
  vi.stubGlobal("innerWidth", 840);
  const props = { ...options(), pages: [analysis], active: "a" };
  const view = render(<WorkspaceNavigation {...props}/>);
  expect(screen.queryByRole("button", { name: /目录/ })).toBeNull();
  fireEvent.keyDown(screen.getByRole("tab"), { key: "Escape" });
  expect(screen.getByRole("tab").textContent).toBe(analysis.title);
  vi.stubGlobal("innerWidth", 480);
  fireEvent.resize(window);
  expect(screen.queryByRole("complementary")).toBeNull();
  fireEvent.click(button("研究目录"));
  fireEvent.keyDown(screen.getByRole("tab"), { key: "Escape" });
  expect(document.activeElement).toBe(button("研究目录"));
  expect(screen.queryByRole("complementary")).toBeNull();
  fireEvent.click(button("研究目录"));
  fireEvent.click(screen.getByRole("tab", { name: analysis.title }));
  expect(button("研究目录").getAttribute("aria-expanded")).toBe("false");
  expect(props.onSelect).toHaveBeenCalledWith("a");
  vi.stubGlobal("innerWidth", 1366);
  fireEvent.resize(window);
  expect(screen.getByRole("tab").textContent).toBe(analysis.title);
  view.rerender(<WorkspaceNavigation {...props} focused/>);
  expect(screen.queryByRole("complementary")).toBeNull();
  expect(screen.queryByRole("button", { name: "查找与导入" })).toBeNull();
  expect(screen.queryByRole("button", { name: /编辑研究名称/ })).toBeNull();
  expect(within(screen.getByRole("banner")).getByText(analysis.title)).toBeTruthy();
  expect(document.getElementById("workspace-tab-a")).toBeNull();
  expect(button("退出专注")).toBeTruthy();
  view.rerender(<WorkspaceNavigation {...props}/>);
  expect(screen.getByText("研究目录")).toBeTruthy();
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
