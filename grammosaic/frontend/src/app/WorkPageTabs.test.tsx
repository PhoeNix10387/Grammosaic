// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { WorkPageTabs, type WorkPage } from "./WorkPageTabs";
afterEach(cleanup);
const pages: WorkPage[] = [
  { id: "first", title: "变量探索 1", group: "materials", type: "变量探索" },
  { id: "second", title: "变量探索 2", group: "materials", type: "变量探索" },
  { id: "analysis", title: "分析甲", group: "analyses" },
];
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
  fireEvent.click(trigger);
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
