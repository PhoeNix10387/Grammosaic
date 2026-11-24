// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { workspaceApi, type ResearchPath } from "../../shared/api/workspace";
import { useResearchPath } from "./useResearchPath";
vi.mock("../../shared/api/workspace", () => ({ workspaceApi: { path: vi.fn() } }));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
const graph = (title: string, research = "r") =>
  ({ research_id: research, title, nodes: [], edges: [], activities: [] }) as ResearchPath;
it("lets a slow request finish, coalesces updates and restores a read graph without rereading", async () => {
  let finish!: (value: ResearchPath) => void;
  vi.mocked(workspaceApi.path)
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    )
    .mockResolvedValue(graph("new"));
  const h = renderHook(
    ({ version, active }) => useResearchPath("r", version, active),
    { initialProps: { version: "1", active: true } },
  );
  h.rerender({ version: "2", active: true });
  h.rerender({ version: "3", active: true });
  expect(workspaceApi.path).toHaveBeenCalledTimes(1);
  expect(vi.mocked(workspaceApi.path).mock.calls[0][1]?.aborted).toBe(false);
  await act(async () => finish(graph("original")));
  await waitFor(() => expect(h.result.current.value?.title).toBe("new"));
  expect(workspaceApi.path).toHaveBeenCalledTimes(2);
  h.rerender({ version: "3", active: false });
  h.rerender({ version: "3", active: true });
  expect(workspaceApi.path).toHaveBeenCalledTimes(2);
});
it("keeps saved graph readable on refresh failure and retries explicitly", async () => {
  vi.mocked(workspaceApi.path)
    .mockResolvedValueOnce(graph("saved"))
    .mockRejectedValueOnce(Error("offline"))
    .mockResolvedValue(graph("refreshed"));
  const h = renderHook(({ version }) => useResearchPath("r", version, true), {
    initialProps: { version: "1" },
  });
  await waitFor(() => expect(h.result.current.value?.title).toBe("saved"));
  h.rerender({ version: "2" });
  await waitFor(() => expect(h.result.current.error).toBe("offline"));
  expect(h.result.current.value?.title).toBe("saved");
  expect(workspaceApi.path).toHaveBeenCalledTimes(2);
  act(() => h.result.current.retry());
  await waitFor(() => expect(h.result.current.value?.title).toBe("refreshed"));
});
it("never shows a late graph from another research", async () => {
  let finish!: (value: ResearchPath) => void;
  vi.mocked(workspaceApi.path)
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    )
    .mockResolvedValue(graph("other", "b"));
  const h = renderHook(({ research }) => useResearchPath(research, "1", true), {
    initialProps: { research: "r" },
  });
  const signal = vi.mocked(workspaceApi.path).mock.calls[0][1];
  h.rerender({ research: "b" });
  expect(signal?.aborted).toBe(true);
  await waitFor(() => expect(h.result.current.value?.title).toBe("other"));
  await act(async () => finish(graph("late")));
  expect(h.result.current.value?.research_id).toBe("b");
});
