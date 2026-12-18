// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { WorkPageTabs, type WorkPage } from "./WorkPageTabs";
afterEach(cleanup);
const pages: WorkPage[] = [
  { id: "first", title: "变量探索 1", group: "materials" },
  { id: "second", title: "变量探索 2", group: "materials" },
  { id: "analysis", title: "分析甲", group: "analyses" },
];
it("shows the current work title and keeps background titles available when only the group is printed", () => {
  const work: WorkPage[] = [
    ...pages,
    { id: "edit", title: "加工 · Order of Subject, Object and Verb", group: "processing" },
  ];
  const tabs = (active: string) =>
    <WorkPageTabs pages={work} active={active} onSelect={vi.fn()} onClose={vi.fn()} />;
  const view = render(tabs("overview"));
  const labels = () => screen.getAllByRole("tab").map(tab => tab.textContent);
  expect(labels()).toEqual(["变量", "加工", "分析"]);
  const edit = screen.getByRole("tab", { name: work[3].title });
  expect(edit.title).toBe(work[3].title);
  view.rerender(tabs("edit"));
  expect(labels()).toEqual(["变量", "Order of Subject, Object and Verb", "分析"]);
  expect(edit.tabIndex).toBe(0);
  fireEvent.click(screen.getByRole("button", { name: "切换变量页面" }));
  expect(screen.getByRole("menuitem", { name: "变量探索 2" })).toBeTruthy();
});

it("groups open pages, opens menus without navigation, and restores menu focus", async () => {
  const select = vi.fn();
  render(
    <WorkPageTabs
      pages={pages}
      active="second"
      onSelect={select}
      onClose={vi.fn()}
    />,
  );
  expect(screen.getAllByRole("tab")).toHaveLength(2);
  const trigger = screen.getByRole("button", { name: "切换变量页面" });
  expect(trigger.textContent).toBe("2 页");
  expect(screen.getByRole("tab", { selected: true }).textContent).toBe("变量探索 2");
  fireEvent.click(trigger);
  expect(document.activeElement).toBe(screen.getByRole("menuitem", { name: "变量探索 2" }));
  expect(select).not.toHaveBeenCalled();
  fireEvent.keyDown(screen.getByRole("menu"), { key: "Escape" });
  await new Promise((resolve) => requestAnimationFrame(resolve));
  expect(document.activeElement).toBe(trigger);
  expect(screen.queryByRole("menu")).toBeNull();
  fireEvent.click(trigger);
  fireEvent.click(screen.getByRole("menuitem", { name: "变量探索 1" }));
  expect(select).toHaveBeenCalledWith("first");
});
it("closes the current page to the most recently visited page in its group", () => {
  const close = vi.fn();
  const view = render(
    <WorkPageTabs
      pages={pages}
      active="first"
      onSelect={vi.fn()}
      onClose={close}
    />,
  );
  view.rerender(
    <WorkPageTabs
      pages={pages}
      active="second"
      onSelect={vi.fn()}
      onClose={close}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "收起变量探索 2" }));
  expect(close).toHaveBeenCalledWith("second", "first");
});
it("switches groups with arrow keys and labels all mounted readers", () => {
  const select = vi.fn();
  render(
    <WorkPageTabs
      pages={pages}
      active="overview"
      onSelect={select}
      onClose={vi.fn()}
    />,
  );
  const first = screen.getByRole("tab", {name: "变量探索 1"});
  expect(first.tabIndex).toBe(0);
  fireEvent.keyDown(first, {
    key: "ArrowRight",
  });
  expect(select).toHaveBeenCalledWith("analysis");
  for (const page of pages)
    expect(
      document.getElementById(`workspace-tab-${page.id}`)?.textContent,
    ).toContain(page.title);
});
it("returns across groups and skips pages that were closed in the meantime", () => {
  const close = vi.fn();
  const page = (active: string, open = pages) => (
    <WorkPageTabs pages={open} active={active} onSelect={vi.fn()} onClose={close} />
  );
  const view = render(page("analysis"));
  view.rerender(page("first"));
  view.rerender(page("second", pages.slice(1)));
  fireEvent.click(screen.getByRole("button", {name:"收起变量探索 2"}));
  expect(close).toHaveBeenCalledWith("second", "analysis");
  view.rerender(page("analysis", pages.slice(2)));
  fireEvent.click(screen.getByRole("button", {name:"收起分析甲"}));
  expect(close).toHaveBeenCalledWith("analysis", "overview");
});
