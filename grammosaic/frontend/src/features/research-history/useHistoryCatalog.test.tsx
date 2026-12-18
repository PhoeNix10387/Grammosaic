// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { workspaceApi } from "../../shared/api/workspace";
import { useHistoryCatalog } from "./useHistoryCatalog";
import { activityWork, type Catalog } from "./activityWork";
import { analysisName } from "./inquiryLayout";
vi.mock("../../shared/api/workspace", () => ({ workspaceApi: { activityWork: vi.fn() } }));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
const graph = (title: string) => ({
  activities: [],
  runs: [],
  items: [],
  finding_titles: { activity: title },
});

it("labels anonymous analyses by a single owned run, without changing the scientific title", async () => {
  const topic = "哪些语言有多个社会？";
  const analysis = (id: string, title = topic) => ({ id, title, tables: [] });
  const run = (id: string, owner: string, title: string, time: string) => ({
    id, title, run_at: time, activity_ids: [], analysis_id: owner, status: "succeeded",
    target: { kind: "code" as const, id, artifact_name: null },
  });
  const first = "2026-01-01T10:15:30Z", second = "2026-01-01T10:18:30Z";
  const input: Catalog = {
    ...graph(topic),
    inquiry: {
      title: topic, interest: null, items: [], measurements: [],
      analyses: [
        analysis("a"), analysis("b"), analysis("c"), analysis("d", "已命名分析"),
        analysis("other"), { ...analysis("fig"), figures: [
          { run_id: "f", artifact_name: "figure", title: "语言分布" },
        ] },
      ],
    },
    runs: [
      run("b1", "b", "复算", second), run("a1", "a", "复算", first),
      run("c1","c","计算基线", first), run("c2","c","检查敏感性", second),
      run("d1","d","运行脚本", first), run("f","fig","整理图表", first),
    ],
  };
  vi.mocked(workspaceApi.activityWork).mockResolvedValue(input);
  const hook = renderHook(() => useHistoryCatalog("r","1",true));
  await waitFor(() => expect(hook.result.current.value?.inquiry).toBeTruthy());
  const catalog = hook.result.current.value!;
  const inquiry = catalog.inquiry!;
  const names = inquiry.analyses.map(a => analysisName(a, inquiry));
  const byRun = new Map(activityWork(catalog).entries.map(e => [e.target?.id, e.title]));
  expect(names).toEqual([byRun.get("a1"), byRun.get("b1"), topic, "已命名分析", topic, "语言分布"]);
  expect(names[0]).not.toBe(names[1]);
  expect(inquiry.analyses[0].title).toBe(topic);
  expect(input.inquiry?.analyses[0]).toEqual(analysis("a"));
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
    .mockResolvedValue({ activities: [], items: [], runs: [] });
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
