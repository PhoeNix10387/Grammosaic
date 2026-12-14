// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { workspaceApi } from "../../shared/api/workspace";
import { useHistoryCatalog } from "./useHistoryCatalog";
vi.mock("../../shared/api/workspace", () => ({ workspaceApi: { activityWork: vi.fn() } }));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
const graph = (title: string) => ({
  activities: [],
  analyses: [],
  items: [],
  finding_titles: { activity: title },
});
it("lets a slow request finish, coalesces updates and restores a read graph without rereading", async () => {
  let finish!: (value: ReturnType<typeof graph>) => void;
  vi.mocked(workspaceApi.activityWork)
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    )
    .mockResolvedValue(graph("new"));
  const h = renderHook(({ version, active }) => useHistoryCatalog("r", version, active), {
    initialProps: { version: "1", active: true },
  });
  h.rerender({ version: "2", active: true });
  h.rerender({ version: "3", active: true });
  expect(workspaceApi.activityWork).toHaveBeenCalledTimes(1);
  expect(vi.mocked(workspaceApi.activityWork).mock.calls[0][1]?.aborted).toBe(false);
  await act(async () => finish(graph("original")));
  await waitFor(() => expect(h.result.current.value?.finding_titles?.activity).toBe("new"));
  expect(workspaceApi.activityWork).toHaveBeenCalledTimes(2);
  h.rerender({ version: "3", active: false });
  h.rerender({ version: "3", active: true });
  expect(workspaceApi.activityWork).toHaveBeenCalledTimes(2);
});
it("keeps saved graph readable on refresh failure and retries explicitly", async () => {
  vi.mocked(workspaceApi.activityWork)
    .mockResolvedValueOnce(graph("saved"))
    .mockRejectedValueOnce(Error("offline"))
    .mockResolvedValue(graph("refreshed"));
  const h = renderHook(({ version }) => useHistoryCatalog("r", version, true), {
    initialProps: { version: "1" },
  });
  await waitFor(() => expect(h.result.current.value?.finding_titles?.activity).toBe("saved"));
  h.rerender({ version: "2" });
  await waitFor(() => expect(h.result.current.error).toBe("offline"));
  expect(h.result.current.value?.finding_titles?.activity).toBe("saved");
  expect(workspaceApi.activityWork).toHaveBeenCalledTimes(2);
  act(() => h.result.current.retry());
  await waitFor(() => expect(h.result.current.value?.finding_titles?.activity).toBe("refreshed"));
});
it("never shows a late graph from another research", async () => {
  let finish!: (value: ReturnType<typeof graph>) => void;
  vi.mocked(workspaceApi.activityWork)
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    )
    .mockResolvedValue(graph("other"));
  const h = renderHook(({ research }) => useHistoryCatalog(research, "1", true), {
    initialProps: { research: "r" },
  });
  const signal = vi.mocked(workspaceApi.activityWork).mock.calls[0][1];
  h.rerender({ research: "b" });
  expect(signal?.aborted).toBe(true);
  await waitFor(() => expect(h.result.current.value?.finding_titles?.activity).toBe("other"));
  await act(async () => finish(graph("late")));
  expect(h.result.current.value?.finding_titles?.activity).toBe("other");
});

it("keeps a graph baseline while reading a chart and skips intermediate polls until publication", async () => {
  const catalog = vi
    .mocked(workspaceApi.activityWork)
    .mockResolvedValue({ activities: [], items: [], analyses: [] });
  const hook = renderHook(
    ({ version, visible, checkpoint }) => useHistoryCatalog("r", version, visible, checkpoint),
    { initialProps: { version: "1", visible: false, checkpoint: "a" } },
  );
  await waitFor(() => expect(hook.result.current.value).toBeTruthy());
  hook.rerender({ version: "2", visible: false, checkpoint: "a" });
  hook.rerender({ version: "3", visible: false, checkpoint: "a" });
  expect(catalog).toHaveBeenCalledTimes(1);
  hook.rerender({ version: "4", visible: false, checkpoint: "b" });
  await waitFor(() => expect(hook.result.current.busy).toBe(false));
  expect(catalog).toHaveBeenCalledTimes(2);
  hook.rerender({ version: "4", visible: true, checkpoint: "b" });
  expect(catalog).toHaveBeenCalledTimes(2);
});
