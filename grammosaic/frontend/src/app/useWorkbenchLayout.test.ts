// @vitest-environment jsdom
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useWorkbenchLayout } from "./useWorkbenchLayout";

const stage = { current: null };

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.removeItem("grammosaic.workspace.placements");
});

it("keeps another workbench's placement when resetting only this page kind", () => {
  const overview = renderHook(() => useWorkbenchLayout("overview", false, false, stage));
  const analyses = renderHook(() => useWorkbenchLayout("analyses", false, false, stage));
  act(() => analyses.result.current.place("left"));
  act(() => overview.result.current.place("bottom"));
  act(() => analyses.result.current.reset());

  const reopened = renderHook(() => useWorkbenchLayout("overview", false, false, stage));
  expect(reopened.result.current.assistant).toBe("bottom");
  expect(analyses.result.current.assistant).toBe("right");
});

it("keeps per-page choices in memory when storage writes fail", () => {
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("quota"); });
  const { result, rerender } = renderHook(
    (page: "overview" | "materials") => useWorkbenchLayout(page, false, false, stage),
    { initialProps: "overview" as "overview" | "materials" },
  );
  act(() => result.current.place("floating"));
  rerender("materials");
  act(() => result.current.place("bottom"));
  rerender("overview");
  expect(result.current.assistant).toBe("floating");
});
