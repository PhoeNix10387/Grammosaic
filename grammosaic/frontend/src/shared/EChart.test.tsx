// @vitest-environment jsdom
import { StrictMode } from "react";
import { act, cleanup, render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { getInstanceByDom } from "echarts/core";
// Load the real runtime at collection. The tests exercise mounting and disposal,
// independently of how long the bundler needs to compile ECharts on a cold start.
import "./echartsRuntime";
import { EChart } from "./EChart";
import { countBarOption } from "./chartOptions";
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("defers hidden charts, applies latest counts on opening, resizes, and disposes under StrictMode", async () => {
  let width = 0;
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(
    () => width,
  );
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(140);
  const observers: {
    callback: () => void;
    disconnect: ReturnType<typeof vi.fn>;
  }[] = [];
  vi.stubGlobal(
    "ResizeObserver",
    class {
      callback: () => void;
      disconnect = vi.fn();
      observe = vi.fn();
      constructor(callback: () => void) {
        this.callback = callback;
        observers.push(this);
      }
    },
  );
  const view = render(
    <StrictMode>
      <EChart label="旧记录" option={countBarOption(1, 20)} />
    </StrictMode>,
  );
  const node = view.container.firstElementChild as HTMLElement;
  expect(getInstanceByDom(node)).toBeUndefined();
  view.rerender(
    <StrictMode>
      <EChart label="当前记录" option={countBarOption(7, 20)} />
    </StrictMode>,
  );
  node.style.fontFamily = '"Noto Sans CJK SC", "Noto Serif SC", sans-serif';
  width = 300;
  act(() => observers.at(-1)!.callback());
  await act(() => vi.dynamicImportSettled());
  expect(getInstanceByDom(node)).toBeDefined();
  const chart = getInstanceByDom(node)!;
  expect(chart.getOption()).toMatchObject({
    textStyle: { fontFamily: getComputedStyle(node).fontFamily },
    series: [{ data: [7] }],
    aria: { enabled: true, description: "当前记录" },
  });
  width = 600;
  act(() => observers.at(-1)!.callback());
  expect(chart.getWidth()).toBe(600);
  view.unmount();
  expect(chart.isDisposed()).toBe(true);
  expect(getInstanceByDom(node)).toBeUndefined();
  expect(
    observers.every((observer) => observer.disconnect.mock.calls.length === 1),
  ).toBe(true);
});

it("does not initialize a chart after its visible reader unmounts during loading", async () => {
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(300);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(140);
  const view = render(<EChart label="原记录" option={countBarOption(3, 20)} />);
  const node = view.container.firstElementChild as HTMLElement;
  view.unmount();
  await act(() => vi.dynamicImportSettled());
  expect(getInstanceByDom(node)).toBeUndefined();
});
