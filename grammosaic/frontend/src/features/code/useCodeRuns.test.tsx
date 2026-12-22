// @vitest-environment jsdom
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { codeApi, type CodeArtifact, type CodeRunSummary } from "../../shared/api/code";
import { useCodeRuns } from "./useCodeRuns";
import { SessionPaused } from "../../shared/session";

vi.mock("../../shared/api/code", () => ({ codeApi: { list: vi.fn() } }));
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.clearAllMocks();
});

it("makes a saved chart readable immediately even if a previous poll resolves late", async () => {
  const original = { name: "original.view.json" } as CodeArtifact;
  const edited = { name: "edited.view.json" } as CodeArtifact;
  const run = { id: "run", research_id: "r", status: "succeeded", artifacts: [original] } as CodeRunSummary;
  const other = { ...run, id: "other" };
  let stale!: (runs: CodeRunSummary[]) => void, latest!: (runs: CodeRunSummary[]) => void;
  vi.mocked(codeApi.list)
    .mockResolvedValueOnce([run, other])
    .mockImplementationOnce(() => new Promise(resolve => { stale = resolve; }))
    .mockImplementationOnce(() => new Promise(resolve => { latest = resolve; }));
  const { result } = renderHook(() => useCodeRuns("r", "1"));
  await act(async () => {});
  act(() => result.current.refresh());
  act(() => result.current.onArtifactSaved("run", edited));
  const saved = { ...run, artifacts: [original, edited] };
  expect(result.current.runs).toEqual([saved, other]);
  await act(async () => stale([run, other]));
  expect(result.current.runs).toEqual([saved, other]);
  await act(async () => latest([saved, other]));
  expect(result.current.runs).toEqual([saved, other]);
  expect(result.current.busy).toBe(false);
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

it("keeps the last run while signed out and notices a completion on reauthentication", async () => {
  vi.useFakeTimers();
  const settled = vi.fn();
  let paused = false;
  const run = { id: "1", research_id: "r", status: "running" } as CodeRunSummary;
  vi.mocked(codeApi.list).mockResolvedValueOnce([run]).mockResolvedValue([{...run, status: "succeeded"}]);
  const reader = renderHook(() => useCodeRuns("r", "1", true, settled), {
    wrapper: ({children}) => <SessionPaused.Provider value={paused}>{children}</SessionPaused.Provider>,
  });
  await act(async () => {});
  paused = true;
  reader.rerender();
  await act(async () => { await vi.advanceTimersByTimeAsync(90000); });
  expect(codeApi.list).toHaveBeenCalledTimes(1);
  expect(reader.result.current.runs).toEqual([run]);
  paused = false;
  reader.rerender();
  await act(async () => {});
  expect(reader.result.current.runs[0].status).toBe("succeeded");
  await act(async () => { await vi.advanceTimersByTimeAsync(30000); });
  expect(settled).toHaveBeenCalledTimes(1);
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
