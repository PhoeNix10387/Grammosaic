// @vitest-environment jsdom
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { codeApi, type CodeRunSummary } from "../../shared/api/code";
import { useCodeRuns } from "./useCodeRuns";

vi.mock("../../shared/api/code", () => ({ codeApi: { list: vi.fn() } }));
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.clearAllMocks();
});

it("recovers a failed list read and clears its local error", async () => {
  vi.useFakeTimers();
  vi.mocked(codeApi.list)
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValue([]);
  const { result } = renderHook(() => useCodeRuns("r", "1"));
  await act(async () => {});
  expect(result.current.error).toBe("offline");
  await act(async () => {
    await vi.advanceTimersByTimeAsync(5000);
  });
  expect(codeApi.list).toHaveBeenCalledTimes(2);
  expect(result.current.error).toBe("");
});

it("does not scan completed code runs every 2.5 seconds while visible", async () => {
  vi.useFakeTimers();
  vi.mocked(codeApi.list).mockResolvedValue([
    { research_id: "r", status: "succeeded" } as CodeRunSummary,
  ]);
  renderHook(() => useCodeRuns("r", "1", true));
  await act(async () => {});
  await act(async () => {
    await vi.advanceTimersByTimeAsync(10000);
  });
  expect(codeApi.list).toHaveBeenCalledTimes(1);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(20000);
  });
  expect(codeApi.list).toHaveBeenCalledTimes(2);
});

it("announces each new group of settled runs once, across a failed read", async () => {
  vi.useFakeTimers();
  const onSettled = vi.fn();
  const runs = (...states: CodeRunSummary["status"][]) => states.map(
    (status, index) => ({ research_id: "r", id: String(index), status }) as CodeRunSummary,
  );
  vi.mocked(codeApi.list)
    .mockResolvedValueOnce(runs("succeeded", "queued", "running", "running"))
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce(runs("succeeded", "running", "failed", "succeeded"))
    .mockResolvedValue(runs("succeeded", "stopped", "failed", "succeeded"));
  renderHook(() => useCodeRuns("r", "1", true, onSettled));
  await act(async () => { await vi.advanceTimersByTimeAsync(2500); });
  expect(onSettled).not.toHaveBeenCalled();
  await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
  expect(onSettled).toHaveBeenCalledTimes(1);
  await act(async () => { await vi.advanceTimersByTimeAsync(32500); });
  expect(onSettled).toHaveBeenCalledTimes(2);
});
