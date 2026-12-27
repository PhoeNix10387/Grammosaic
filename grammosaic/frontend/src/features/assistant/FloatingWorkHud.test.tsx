// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { FloatingWorkHud } from "./FloatingWorkHud";

const positionKey = "grammosaic.work-hud.position";
const hud = () => screen.getByRole("region", { name: "当前研究工作" });
const handle = () =>
  screen.getByRole("button", { name: /^(收起|展开)工作状态$/ });
const position = () => ({
  x: parseFloat(hud().style.getPropertyValue("--work-hud-x")),
  y: parseFloat(hud().style.getPropertyValue("--work-hud-y")),
});

function fixture(onStop = vi.fn(), state = "running") {
  return (
    <FloatingWorkHud
      state={state}
      compactLabel="正在处理当前讨论"
      compactStatus="正在处理当前讨论"
      compactAttention={false}
      detailsId="details"
      onCloseDetails={vi.fn()}
    >
      <span>正在处理当前讨论</span>
      <button type="button" onClick={onStop}>
        停止
      </button>
    </FloatingWorkHud>
  );
}

class TestPointerEvent extends MouseEvent {
  pointerId: number;
  isPrimary: boolean;

  constructor(type: string, options: PointerEventInit = {}) {
    super(type, options);
    this.pointerId = options.pointerId ?? 1;
    this.isPrimary = options.isPrimary ?? true;
  }
}

beforeEach(() => {
  localStorage.clear();
  vi.stubGlobal("innerWidth", 1024);
  vi.stubGlobal("innerHeight", 768);
  vi.stubGlobal("PointerEvent", TestPointerEvent);
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockImplementation(
    function (this: HTMLElement) {
      return this.closest('[data-collapsed="true"]') ? 44 : 400;
    },
  );
  vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(44);
});

it("reduces completed work to a circle, expands new work and respects an explicit user choice", () => {
  const view = render(fixture(vi.fn(), "completed"));
  expect(position()).toEqual({ x: 24, y: 692 });
  expect(handle().getAttribute("aria-expanded")).toBe("false");
  view.rerender(fixture(vi.fn(), "running"));
  expect(handle().getAttribute("aria-expanded")).toBe("true");
  expect(position()).toEqual({ x: 512, y: 34 });
  view.rerender(fixture(vi.fn(), "completed"));
  expect(handle().getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(handle());
  expect(handle().getAttribute("aria-expanded")).toBe("true");
  view.rerender(fixture(vi.fn(), "running"));
  view.rerender(fixture(vi.fn(), "completed"));
  expect(handle().getAttribute("aria-expanded")).toBe("true");
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("centers the bar initially and treats a short pointer gesture as a click in either shape", () => {
  render(fixture());
  expect(position()).toEqual({ x: 512, y: 34 });
  const control = handle();
  control.focus();
  fireEvent.pointerDown(control, { clientX: 315, clientY: 34 });
  fireEvent.pointerMove(control, { clientX: 317, clientY: 36 });
  fireEvent.pointerUp(control, { clientX: 317, clientY: 36 });
  fireEvent.click(control, { detail: 1 });
  expect(handle().getAttribute("aria-label")).toBe("展开工作状态");
  expect(screen.getByRole("status").textContent).toBe("正在处理当前讨论");
  expect(document.activeElement).toBe(handle());
  expect(position()).toEqual({ x: 512, y: 34 });
  expect(localStorage.getItem(positionKey)).toBeNull();

  fireEvent.keyDown(control, { key: "ArrowDown" });
  expect(position()).toEqual({ x: 512, y: 50 });
  fireEvent.pointerDown(control, { clientX: 512, clientY: 50 });
  fireEvent.pointerUp(control, { clientX: 512, clientY: 50 });
  fireEvent.click(control, { detail: 1 });
  expect(handle().getAttribute("aria-label")).toBe("收起工作状态");
  expect(position()).toEqual({ x: 512, y: 50 });
  fireEvent.keyDown(control, { key: "ArrowLeft" });
  expect(position()).toEqual({ x: 496, y: 50 });
});

it("moves from the visible header slot on the first arrow key, then from the floating position", () => {
  render(<header className="study-bar"><div className="study-work-status">{fixture()}</div></header>);
  const bar = handle().parentElement!;
  vi.spyOn(bar, "getBoundingClientRect").mockReturnValue(new DOMRect(90, 12, 400, 44));
  fireEvent.keyDown(handle(), { key: "ArrowDown" });
  expect(position()).toEqual({ x: 290, y: 50 });
  fireEvent.keyDown(handle(), { key: "ArrowRight" });
  expect(position()).toEqual({ x: 306, y: 50 });
});

it("drags from the bar and the circle while keeping controls independent", () => {
  const onStop = vi.fn();
  const view = render(fixture(onStop));
  const stop = screen.getByRole("button", { name: "停止" });
  fireEvent.pointerDown(stop, { clientX: 520, clientY: 40 });
  fireEvent.pointerMove(stop, { clientX: 530, clientY: 60 });
  fireEvent.pointerUp(stop, { clientX: 530, clientY: 60 });
  fireEvent.click(stop);
  expect(onStop).toHaveBeenCalledOnce();
  expect(position()).toEqual({ x: 512, y: 34 });

  const summary = screen.getByText("正在处理当前讨论");
  fireEvent.pointerDown(summary, { clientX: 400, clientY: 34 });
  fireEvent.pointerMove(summary, { clientX: 470, clientY: 95 });
  expect(position()).toEqual({ x: 582, y: 95 });
  expect(localStorage.getItem(positionKey)).toBeNull();
  fireEvent.pointerUp(summary, { clientX: 470, clientY: 95 });
  expect(JSON.parse(localStorage.getItem(positionKey)!)).toEqual({
    x: 582,
    y: 95,
  });

  view.rerender(fixture(onStop, "completed"));
  expect(position()).toEqual({ x: 582, y: 95 });
  const circle = handle();
  fireEvent.pointerDown(circle, { clientX: 582, clientY: 95 });
  fireEvent.pointerMove(circle, { clientX: 700, clientY: 300 });
  fireEvent.pointerUp(circle, { clientX: 700, clientY: 300 });
  fireEvent.click(circle, { detail: 1 });
  expect(handle().getAttribute("aria-label")).toBe("展开工作状态");
  expect(position()).toEqual({ x: 700, y: 300 });
  expect(JSON.parse(localStorage.getItem(positionKey)!)).toEqual({
    x: 700,
    y: 300,
  });
});

it("restores remembered coordinates and clamps each shape without replacing the preference on resize", () => {
  localStorage.setItem(positionKey, JSON.stringify({ x: 1000, y: 728 }));
  const view = render(fixture());
  expect(position()).toEqual({ x: 812, y: 728 });
  fireEvent.click(handle());
  expect(position()).toEqual({ x: 990, y: 728 });
  vi.stubGlobal("innerWidth", 600);
  vi.stubGlobal("innerHeight", 400);
  fireEvent(window, new Event("resize"));
  expect(position()).toEqual({ x: 566, y: 366 });
  fireEvent.click(handle());
  expect(position()).toEqual({ x: 388, y: 366 });
  expect(JSON.parse(localStorage.getItem(positionKey)!)).toEqual({
    x: 1000,
    y: 728,
  });
  view.unmount();
  vi.stubGlobal("innerWidth", 1024);
  vi.stubGlobal("innerHeight", 768);
  render(fixture());
  expect(position()).toEqual({ x: 812, y: 728 });
});

it.each(["pointercancel", "lostpointercapture"])(
  "restores the initial position after %s without persisting a partial drag",
  (eventType) => {
    localStorage.setItem(positionKey, JSON.stringify({ x: 460, y: 180 }));
    render(fixture());
    const control = handle();
    fireEvent.pointerDown(control, { clientX: 280, clientY: 180 });
    fireEvent.pointerMove(control, { clientX: 350, clientY: 220 });
    expect(position()).toEqual({ x: 530, y: 220 });
    fireEvent(control, new PointerEvent(eventType, { bubbles: true }));
    expect(position()).toEqual({ x: 460, y: 180 });
    expect(JSON.parse(localStorage.getItem(positionKey)!)).toEqual({
      x: 460,
      y: 180,
    });
  },
);
