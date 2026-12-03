// @vitest-environment jsdom
import { act, renderHook, waitFor, cleanup } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError } from "../../shared/api/client";
import { relationshipApi } from "../../shared/api/relationships";
import { useRelationshipRead, useRelationships } from "./useRelationships";
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});
it("describes a read timeout without suggesting the saved fit is uncertain", async () => {
  const { result } = renderHook(() =>
    useRelationshipRead("saved", async () => {
      throw new ApiError(
        0,
        "请求超时，尚未确认操作结果，请检查后重试。",
        "request_timeout",
      );
    }),
  );
  await waitFor(() => expect(result.current.pending).toBe(false));
  expect(result.current.error).toBe("读取超时，请重新读取已保存资料。");
});

it("can reuse a completed scoped reading on return while retry and identity changes read fresh data", async () => {
  const reader = vi.fn(async () => ({ count: 42 }));
  const { result, rerender } = renderHook(
    ({ id, enabled }) => useRelationshipRead(id, reader, undefined, { enabled, reuseCompleted: true }),
    { initialProps: { id: "original", enabled: false } },
  );
  expect(reader).not.toHaveBeenCalled();
  rerender({ id: "original", enabled: true });
  await waitFor(() => expect(result.current.value?.count).toBe(42));
  rerender({ id: "original", enabled: false });
  expect(result.current.value?.count).toBe(42);
  rerender({ id: "original", enabled: true });
  expect(reader).toHaveBeenCalledTimes(1);
  rerender({ id: "changed", enabled: false });
  expect(result.current.value).toBeUndefined();
  rerender({ id: "changed", enabled: true });
  await waitFor(() => expect(result.current.value?.count).toBe(42));
  act(() => result.current.retry());
  await waitFor(() => expect(reader).toHaveBeenCalledTimes(3));
});

it("backs off completed model catalogs and refreshes on task feedback", async () => {
  vi.useFakeTimers();
  const plans = vi.spyOn(relationshipApi, "plans").mockResolvedValue([]);
  const { rerender } = renderHook(
    ({ version }) => useRelationships("r", true, version),
    { initialProps: { version: "1" } },
  );
  await act(async () => {});
  await act(async () => {
    await vi.advanceTimersByTimeAsync(10000);
  });
  expect(plans).toHaveBeenCalledTimes(1);
  rerender({ version: "2" });
  await act(async () => {});
  expect(plans).toHaveBeenCalledTimes(2);
});

it("retries a failed catalog read and clears the error", async () => {
  vi.useFakeTimers();
  const plans = vi
    .spyOn(relationshipApi, "plans")
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValue([]);
  const { result } = renderHook(() => useRelationships("r", true));
  await act(async () => {});
  expect(result.current.error).toBe("offline");
  await act(async () => {
    await vi.advanceTimersByTimeAsync(5000);
  });
  expect(plans).toHaveBeenCalledTimes(2);
  expect(result.current.error).toBe("");
  expect(result.current.loaded).toBe(true);
});

it("keeps active predictive jobs on the short polling interval", async () => {
  vi.useFakeTimers();
  vi.spyOn(relationshipApi, "plans").mockResolvedValue([{ id: "p" }] as Awaited<
    ReturnType<typeof relationshipApi.plans>
  >);
  const jobs = vi
    .spyOn(relationshipApi, "jobs")
    .mockResolvedValue([
      { kind: "run", status: "succeeded", predictive: { prior: "running" } },
    ] as Awaited<ReturnType<typeof relationshipApi.jobs>>);
  const { result } = renderHook(() => useRelationships("r", true));
  await act(async () => {});
  expect(result.current.busy).toBe(true);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(2000);
  });
  expect(jobs).toHaveBeenCalledTimes(2);
});

it("keeps a hidden idle catalog quiet and discovers new work on feedback", async () => {
  vi.useFakeTimers();
  const plans = vi.spyOn(relationshipApi, "plans").mockResolvedValue([]);
  const { rerender } = renderHook(({ version }) => useRelationships("r", true, version, false),
    { initialProps: { version: "initial" } });
  await act(async () => { await vi.advanceTimersByTimeAsync(61000); });
  expect(plans).toHaveBeenCalledTimes(1);
  rerender({ version: "finished" });
  await act(async () => {});
  expect(plans).toHaveBeenCalledTimes(2);
});
