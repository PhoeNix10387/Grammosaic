// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { WorkPageTabs, useWorkPageClose, type WorkPage } from "./WorkPageTabs";
import { labelPages } from "./workPageTitles";

afterEach(cleanup);
const pages: WorkPage[] = [
  { id: "first", title: "变量探索 1", group: "materials" },
  { id: "second", title: "变量探索 2", group: "materials" },
  { id: "analysis", title: "分析甲", group: "analyses" },
  { id: "edit", title: "加工 · Order of Subject, Object and Verb", tooltip: "WALS 81A", group: "processing" },
];
function Directory({ active, open = pages, select = vi.fn(), close = vi.fn() }: {
  active: string;
  open?: WorkPage[];
  select?: (id: string) => void;
  close?: (id: string) => void;
}) {
  const closePage = useWorkPageClose(open, active, close);
  return <>
    <button id="workspace-overview">研究图</button>
    <WorkPageTabs pages={open} active={active} onSelect={select} onClose={closePage} />
    {open.map(page => <div key={page.id} role="tabpanel" hidden={page.id !== active}
      id={`workspace-panel-${page.id}`} aria-labelledby={`workspace-tab-${page.id}`}/>)}
  </>;
}

it("lists every reader exactly once with its complete title and panel identity", () => {
  render(<Directory active="edit"/>);
  const tabs = screen.getAllByRole("tab");
  expect(screen.getByRole("tablist").getAttribute("aria-orientation")).toBe("vertical");
  expect(tabs.map(tab => tab.getAttribute("aria-label"))).toEqual(pages.map(page => page.title));
  for (const [index, page] of pages.entries()) {
    expect(tabs[index].id).toBe(`workspace-tab-${page.id}`);
    expect(tabs[index].getAttribute("aria-controls")).toBe(`workspace-panel-${page.id}`);
    expect(tabs[index].tabIndex).toBe(page.id === "edit" ? 0 : -1);
  }
  expect(tabs[3].title).toBe(pages[3].title + "\nWALS 81A");
  expect(tabs[3].getAttribute("aria-description")).toBe("WALS 81A");
  expect(screen.getByRole("tabpanel", { name: pages[3].title })).toBeTruthy();
  expect(screen.queryByRole("menu")).toBeNull();
});

it("keeps duplicate numbers outside the clamped title and preserves the complete tab names", () => {
  const title = "各语系在不同条件下所观测到的语序差异和分布对比";
  const open = labelPages(pages.slice(0, 2).map(page => ({ ...page, title })), new Map());
  render(<Directory active="second" open={[...open, { ...pages[2], title: title + "（分析 11）" }]} />);
  for (const suffix of ["（2）", "（分析 11）"]) {
    const tab = screen.getByRole("tab", { name: title + suffix });
    expect(tab.querySelector(".directory-label")?.textContent).toBe(title);
    expect(tab.contains(screen.getByText(suffix))).toBe(true);
  }
});

it("reaches all pages from the graph by arrow keys, including siblings and long names", () => {
  const select = vi.fn();
  render(<Directory active="overview" select={select}/>);
  const tabs = screen.getAllByRole("tab");
  expect(tabs.map(tab => tab.tabIndex)).toEqual([0, -1, -1, -1]);
  tabs[0].focus();
  fireEvent.keyDown(tabs[0], { key: "ArrowLeft", altKey: true });
  expect(select).not.toHaveBeenCalled();
  const move = (key: string, index: number) => {
    fireEvent.keyDown(document.activeElement!, { key });
    expect(document.activeElement).toBe(tabs[index]);
    expect(select).toHaveBeenLastCalledWith(pages[index].id);
  };
  move("ArrowDown", 1);
  move("ArrowRight", 2);
  move("Home", 0);
  move("ArrowUp", 3);
  move("ArrowLeft", 2);
  move("End", 3);
  move("ArrowDown", 0);
});

it("returns to the last open reader across groups and restores focus after Delete", () => {
  const close = vi.fn();
  const view = render(<Directory active="analysis" close={close}/>);
  view.rerender(<Directory active="first" close={close}/>);
  view.rerender(<Directory active="second" open={pages.slice(1)} close={close}/>);
  fireEvent.keyDown(screen.getByRole("tab", { selected: true }), { key: "Delete" });
  expect(close).toHaveBeenCalledWith("second");
  view.rerender(<Directory active="analysis" open={pages.slice(2)} close={close}/>);
  expect(document.activeElement).toBe(screen.getByRole("tab", { name: "分析甲" }));
  fireEvent.keyDown(document.activeElement!, { key: "Delete", repeat: true });
  expect(close).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button", { name: "关闭工作页 分析甲" }));
  expect(close).toHaveBeenCalledWith("analysis");
  view.rerender(<Directory active="overview" open={pages.slice(3)} close={close}/>);
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "研究图" }));
});

it("closes a background page without navigating away from the reader", () => {
  const close = vi.fn(), select = vi.fn();
  const view = render(<Directory active="second" close={close} select={select}/>);
  fireEvent.click(screen.getByRole("button", { name: "关闭工作页 变量探索 1" }));
  expect(close).toHaveBeenCalledWith("first");
  view.rerender(<Directory active="second" open={pages.slice(1)} close={close} select={select}/>);
  expect(document.activeElement).toBe(screen.getByRole("tab", { selected: true }));
  expect(select).not.toHaveBeenCalled();
});
