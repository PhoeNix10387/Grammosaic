// @vitest-environment jsdom
import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "../../shared/api/client";
import { codeApi, type CodeArtifact, type CodeRunSummary } from "../../shared/api/code";
import type { Study } from "../../shared/study";
import { useAssistant } from "../assistant/useAssistant";
import { useCodeRuns } from "./useCodeRuns";
import { SessionPaused } from "../../shared/session";

vi.mock("../../shared/api/code", () => ({ codeApi: { list: vi.fn() } }));
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

async function readWithWorkbench(readTag: (previous: string | null) => Promise<string>) {
  vi.spyOn(client, "request").mockImplementation(async (_path, init, decode) => {
    const previous = new Headers(init?.headers).get("If-None-Match");
    const tag = await readTag(previous);
    return decode!(tag === previous
      ? new Response(null, { status: 304 })
      : new Response("[]", { headers: { ETag: tag } }));
  });
  const study = { server: { id: "r" }, refresh: vi.fn(async () => {}) } as unknown as Study;
  const { result: assistant } = renderHook(() => useAssistant(study));
  await act(async () => {});
  const { result: runs } = renderHook(() =>
    useCodeRuns("r", "1", true, assistant.current.productSettled, assistant.current.latestWorkbenchPoll));
  await act(async () => {});
  return { assistant, runs };
}

it("reuses idle workbench checks and notices a revised figure without a task status change", async () => {
  vi.useFakeTimers();
  const original = { name: "original.view.json" } as CodeArtifact;
  const revised = { name: "revised.view.json" } as CodeArtifact;
  const run = { id: "1", research_id: "r", status: "succeeded", artifacts: [original] } as CodeRunSummary;
  let tag = '"original"';
  vi.mocked(codeApi.list).mockResolvedValueOnce([run])
    .mockResolvedValue([{ ...run, artifacts: [original, revised] }]);
  const { runs } = await readWithWorkbench(async () => tag);
  await act(async () => { await vi.advanceTimersByTimeAsync(120_000); });
  expect(codeApi.list).toHaveBeenCalledTimes(1);
  tag = '"revised"';
  await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
  expect(codeApi.list).toHaveBeenCalledTimes(2);
  expect(runs.current.runs[0].artifacts).toEqual([original, revised]);
  await act(async () => runs.current.refresh());
  expect(codeApi.list).toHaveBeenCalledTimes(3);
});

it("falls back to the list while task checks fail and keeps the validator for reconnection", async () => {
  vi.useFakeTimers();
  let online = true;
  vi.mocked(codeApi.list).mockResolvedValue([]);
  const read = vi.fn(async (_previous: string | null) => {
    if (!online) throw new Error("offline");
    return '"same"';
  });
  const { assistant } = await readWithWorkbench(read);
  await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
  online = false;
  await act(async () => { await vi.advanceTimersByTimeAsync(20_000); });
  expect(assistant.current.connectionError).toBeTruthy();
  expect(codeApi.list).toHaveBeenCalledTimes(2);
  online = true;
  await act(async () => {
    window.dispatchEvent(new Event("online"));
    await vi.advanceTimersByTimeAsync(1);
  });
  expect(read).toHaveBeenLastCalledWith('"same"');
  expect(assistant.current.connectionError).toBe("");
});

it("limits reuse to 30 seconds after a slow check began, even if the next check stalls", async () => {
  vi.useFakeTimers();
  vi.mocked(codeApi.list).mockResolvedValue([]);
  await readWithWorkbench(async previous => {
    if (previous) await new Promise(resolve => setTimeout(resolve, 15_000));
    return '"same"';
  });
  // The check started at 10 s and arrived at 25 s. Its successor is still pending at 40 s.
  await act(async () => { await vi.advanceTimersByTimeAsync(39_999); });
  expect(codeApi.list).toHaveBeenCalledTimes(1);
  await act(async () => { await vi.advanceTimersByTimeAsync(1); });
  expect(codeApi.list).toHaveBeenCalledTimes(2);
});

it.each([undefined, '"old"'])("rechecks a list started with tag %s before a newer tag arrived", async initialTag => {
  vi.useFakeTimers();
  let tag = initialTag;
  const latest = () => tag ? { tag, checkedAt: performance.now() } : undefined;
  let finish!: (runs: CodeRunSummary[]) => void;
  vi.mocked(codeApi.list).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }))
    .mockResolvedValue([]);
  const reader = renderHook(({ id, version }) => useCodeRuns(id, version, true, undefined, latest),
    { initialProps: { id: "r", version: "1" } });
  tag = '"new"';
  await act(async () => finish([]));
  await act(async () => { await vi.advanceTimersByTimeAsync(90_000); });
  expect(codeApi.list).toHaveBeenCalledTimes(2);
  await act(async () => reader.rerender({ id: "r", version: "2" }));
  expect(codeApi.list).toHaveBeenCalledTimes(3);
  await act(async () => reader.rerender({ id: "other", version: "2" }));
  expect(codeApi.list).toHaveBeenLastCalledWith("other", expect.any(AbortSignal));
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
  const latest = () => ({ tag: '"same"', checkedAt: performance.now() });
  renderHook(() => useCodeRuns("r", "1", true, onSettled, latest));
  await act(async () => { await vi.advanceTimersByTimeAsync(2500); });
  expect(onSettled).not.toHaveBeenCalled();
  await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
  expect(onSettled).toHaveBeenCalledTimes(1);
  await act(async () => { await vi.advanceTimersByTimeAsync(32500); });
  expect(onSettled).toHaveBeenCalledTimes(2);
});
