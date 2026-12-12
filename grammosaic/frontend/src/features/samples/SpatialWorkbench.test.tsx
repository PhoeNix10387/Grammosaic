// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { SpatialWorkbench } from "./SpatialWorkbench";

it("opens each view on demand and preserves visited views across single and split layouts", () => {
  const map = <input aria-label="Map location" />;
  const tree = <input aria-label="Classification branch" />;
  const onView = vi.fn();
  const { rerender } = render(<SpatialWorkbench view="map" onView={onView} map={map} tree={tree} />);
  const location = screen.getByLabelText("Map location");
  fireEvent.change(location, { target: { value: "A location" } });
  expect(screen.queryByLabelText("Classification branch")).toBeNull();
  rerender(<SpatialWorkbench view="tree" onView={onView} map={map} tree={tree} />);
  const branch = screen.getByLabelText("Classification branch");
  fireEvent.change(branch, { target: { value: "A branch" } });
  rerender(<SpatialWorkbench view="map" onView={onView} map={map} tree={tree} />);
  rerender(<SpatialWorkbench view="split" onView={onView} map={map} tree={tree}
    selection={<button>Discuss these languages</button>} />);
  expect(screen.getByRole("button", { name: "Discuss these languages" }).closest(".spatial-workbench-tools")).toBeTruthy();
  expect(screen.getByDisplayValue("A location")).toBe(location);
  expect(screen.getByDisplayValue("A branch")).toBe(branch);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("uses both dimensions and the last pane, restoring split and the two readers when space returns", () => {
  let resize: (width: number, height: number) => void;
  vi.stubGlobal("ResizeObserver", class {
    constructor(callback: ResizeObserverCallback) {
      resize = (width, height) => act(() => callback([{ contentRect: { width, height } } as ResizeObserverEntry], this as unknown as ResizeObserver));
    }
    observe() {}
    disconnect() {}
  });
  render(<SpatialWorkbench view="split" onView={vi.fn()}
    map={<input aria-label="map"/>} tree={<input aria-label="tree"/>}/>);
  const map = screen.getByRole("textbox", {name:"map"});
  const tree = screen.getByRole("textbox", {name:"tree"});
  fireEvent.pointerDown(tree);
  resize!(750, 460);
  expect(screen.queryByRole("textbox", {name:"map"})).toBeNull();
  expect(screen.getByRole("textbox", {name:"tree"})).toBe(tree);
  resize!(1200, 250);
  expect(screen.queryByRole("separator")).toBeNull();
  resize!(1200, 420);
  expect(screen.getByRole("separator")).toBeTruthy();
  expect(screen.getByRole("textbox", {name:"map"})).toBe(map);
  expect(screen.getByRole("textbox", {name:"tree"})).toBe(tree);
});
