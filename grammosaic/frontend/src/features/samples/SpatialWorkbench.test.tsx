// @vitest-environment jsdom
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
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
