import { material } from "../test/materials";
// @vitest-environment jsdom
import { createElement } from "react";
import { ContinuityControls } from "../features/analysis/ContinuityControls";
import { act, fireEvent, render, screen, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useStudy } from "./study";
import { ApiError, request } from "./api/client";
import type { Research } from "./api/client";
import type { ContinuityOut, ResearchContinuity } from "./api/continuity";
vi.mock("./api/client", async () => {
  const actual =
    await vi.importActual<typeof import("./api/client")>("./api/client");
  return {
    ...actual,
    request: vi.fn(),
    operationId: vi.fn(() => crypto.randomUUID()),
  };
});
const initial: Research = {
  id: "research",
  web_search_enabled: true,
  title: "Title",
  question: "Question",
  notes: "",
  bag: [],
  materials: [],
  exclusions: [],
  exploration: null,
  version: 1,
  view_version: 1,
  updated_at: "2026-09-28",
  view: {
    center: "exploration",
    inspector: "evidence",
  },
};
const mock = vi.mocked(request);
const continuity: ResearchContinuity = { version: "research-continuity-v1" };
const continuityReceipt = (version = 2) =>
  ({
    version: "owned-research-continuity-v1",
    research_id: initial.id,
    view_version: version,
    value: continuity,
    current: {},
  }) as ContinuityOut;
const deferred = <T>() => {
  let resolve!: (x: T) => void;
  const promise = new Promise<T>((r) => (resolve = r));
  return { promise, resolve };
};
beforeEach(() => {
  mock.mockReset();
});
afterEach(() => vi.useRealTimers());
describe("server-backed research saving", () => {
  it("serializes durable positions with normal view saves and retains newer gestures", async () => {
    const saved = deferred<ContinuityOut>();
    mock.mockReturnValueOnce(saved.promise).mockResolvedValueOnce({
      ...initial,
      view_version: 3,
      view: { ...initial.view, continuity, analysis_scroll: 72 },
    });
    const { result, unmount } = renderHook(() => useStudy(initial));
    let saving!: Promise<ContinuityOut>;
    await act(async () => {
      saving = result.current.saveContinuity(continuity);
      await Promise.resolve();
    });
    act(() => result.current.updateContext({ analysis_scroll: 72 }));
    await act(async () => {
      saved.resolve(continuityReceipt());
      await saving;
      await result.current.flush();
    });
    expect(mock.mock.calls[0][0]).toBe("/researches/research/continuity");
    expect(
      JSON.parse(mock.mock.calls[0][1]!.body as string).expected_view_version,
    ).toBe(1);
    const gesture = JSON.parse(mock.mock.calls[1][1]!.body as string);
    expect(gesture.expected_version).toBe(2);
    expect(gesture.view.analysis_scroll).toBe(72);
    expect(gesture.view).not.toHaveProperty("continuity");
    expect(result.current.context.continuity).toEqual(continuity);
    expect(result.current.server.view_version).toBe(3);
    expect(result.current.server.version).toBe(1);
    unmount();
  });
  it("retries an uncertain continuity save with the identical operation", async () => {
    mock
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce(continuityReceipt());
    const { result, unmount } = renderHook(() => useStudy(initial));
    await act(async () => {
      await result.current.saveContinuity(continuity).catch(() => {});
    });
    expect(result.current.error?.status).toBe(0);
    await act(async () => {
      await result.current.saveContinuity(continuity);
    });
    expect(mock.mock.calls[1][1]!.body).toBe(mock.mock.calls[0][1]!.body);
    expect(result.current.context.continuity).toEqual(continuity);
    unmount();
  });
  it("does not rebase or replace durable state after a continuity conflict", async () => {
    mock.mockRejectedValueOnce(new ApiError(409, "View changed"));
    const { result, unmount } = renderHook(() => useStudy(initial));
    await act(async () => {
      await result.current.saveContinuity(continuity).catch(() => {});
    });
    expect(mock).toHaveBeenCalledTimes(1);
    expect(result.current.error?.status).toBe(409);
    expect(result.current.server.view_version).toBe(1);
    expect(result.current.context.continuity).toBeUndefined();
    unmount();
  });
  it("recovers an uncertain receipt before saving subsequent browsing gestures", async () => {
    mock
      .mockRejectedValueOnce(new Error("response lost after commit"))
      .mockResolvedValueOnce(continuityReceipt())
      .mockResolvedValueOnce({
        ...initial,
        view_version: 3,
        view: { ...initial.view, continuity, analysis_scroll: 91 },
      });
    const { result, unmount } = renderHook(() => useStudy(initial));
    await act(async () => {
      await result.current.saveContinuity(continuity).catch(() => {});
    });
    act(() => result.current.updateContext({ analysis_scroll: 91 }));
    expect(result.current.errorKind).toBe("continuity");
    expect(mock).toHaveBeenCalledTimes(1);
    // The original source reader is gone. Only the global action is left.
    await act(() => result.current.flush());
    expect(mock.mock.calls[1][0]).toBe("/researches/research/continuity");
    expect(mock.mock.calls[1][1]!.body).toBe(mock.mock.calls[0][1]!.body);
    const gesture = JSON.parse(mock.mock.calls[2][1]!.body as string);
    expect(gesture.expected_version).toBe(2);
    expect(gesture.view.analysis_scroll).toBe(91);
    expect(gesture.view).not.toHaveProperty("continuity");
    expect(result.current.context.continuity).toEqual(continuity);
    expect(result.current.server.view_version).toBe(3);
    unmount();
  });
  it("acknowledges normalized view defaults once without a save loop", async () => {
    const { result, unmount } = renderHook(() => useStudy(initial));
    const submitted = { ...initial.view, inspector: "members" as const };
    mock.mockResolvedValue({
      ...initial,
      view_version: 2,
      view: { ...submitted, reader: null },
    });
    act(() => result.current.saveContext(submitted));
    await act(() => result.current.flush());
    expect(mock).toHaveBeenCalledTimes(1);
    expect(result.current.status).toBe("已保存");
    expect(result.current.context.reader).toBeNull();
    unmount();
  });
  it("debounces typing then saves exactly once", async () => {
    vi.useFakeTimers();
    mock.mockResolvedValue({ ...initial, notes: "final", version: 2 });
    const { result, unmount } = renderHook(() => useStudy(initial));
    act(() => result.current.edit({ notes: "draft" }));
    await act(() => vi.advanceTimersByTimeAsync(500));
    act(() => result.current.edit({ notes: "final" }));
    await act(() => vi.advanceTimersByTimeAsync(799));
    expect(mock).not.toHaveBeenCalled();
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(mock).toHaveBeenCalledTimes(1);
    expect(result.current.status).toBe("已保存");
    unmount();
  });
  it("serializes newer input and never replaces it with a late response", async () => {
    const first = deferred<Research>();
    mock
      .mockReturnValueOnce(first.promise)
      .mockResolvedValueOnce({ ...initial, notes: "new", version: 3 });
    const { result, unmount } = renderHook(() => useStudy(initial));
    act(() => result.current.edit({ notes: "old" }));
    let saving!: Promise<void>;
    act(() => {
      saving = result.current.flush();
    });
    act(() => result.current.edit({ notes: "new" }));
    await act(async () => {
      first.resolve({ ...initial, notes: "old", version: 2 });
      await saving;
    });
    expect(result.current.draft.notes).toBe("new");
    expect(mock).toHaveBeenCalledTimes(2);
    const second = JSON.parse(mock.mock.calls[1][1]!.body as string);
    expect(second.expected_version).toBe(2);
    expect(second.notes).toBe("new");
    unmount();
  });
  it("retries the identical operation after an uncertain network failure", async () => {
    mock
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce({ ...initial, notes: "local", version: 2 });
    const { result, unmount } = renderHook(() => useStudy(initial));
    act(() => result.current.edit({ notes: "local" }));
    await act(async () => {
      await result.current.flush().catch(() => {});
    });
    expect(result.current.status).toBe("保存失败");
    expect(result.current.draft.notes).toBe("local");
    await act(() => result.current.flush());
    expect(mock.mock.calls[0][1]!.body).toEqual(mock.mock.calls[1][1]!.body);
    expect(result.current.status).toBe("已保存");
    unmount();
  });
  it("view responses cannot advance the version used for a later content edit", async () => {
    const view = { ...initial.view, inspector: "members" as const };
    mock
      .mockResolvedValueOnce({
        ...initial,
        notes: "other window",
        version: 2,
        view,
        view_version: 2,
      })
      .mockRejectedValueOnce(new ApiError(409, "conflict"));
    const { result, unmount } = renderHook(() => useStudy(initial));
    act(() => result.current.saveContext(view));
    await act(() => result.current.flush());
    expect(mock).toHaveBeenCalledTimes(1);
    expect(result.current.server.version).toBe(1);
    act(() => result.current.edit({ notes: "my changes" }));
    await act(async () => {
      await result.current.flush().catch(() => {});
    });
    expect(
      JSON.parse(mock.mock.calls[1][1]!.body as string).expected_version,
    ).toBe(1);
    expect(result.current.draft.notes).toBe("my changes");
    expect(result.current.error?.status).toBe(409);
    unmount();
  });
  it("a rejected invalid title can be corrected without replaying the invalid operation", async () => {
    mock
      .mockRejectedValueOnce(new ApiError(422, "title is empty"))
      .mockResolvedValueOnce({ ...initial, title: "Corrected", version: 2 });
    const { result, unmount } = renderHook(() => useStudy(initial));
    act(() => result.current.edit({ title: "" }));
    await act(async () => {
      await result.current.flush().catch(() => {});
    });
    act(() => result.current.edit({ title: "Corrected" }));
    await act(() => result.current.flush());
    expect(JSON.parse(mock.mock.calls[1][1]!.body as string).title).toBe(
      "Corrected",
    );
    expect(result.current.status).toBe("已保存");
    unmount();
  });
  it("conflicts require an explicit decision before rebasing local edits", async () => {
    mock
      .mockRejectedValueOnce(new ApiError(409, "conflict"))
      .mockResolvedValueOnce({ ...initial, notes: "remote", version: 2 })
      .mockResolvedValueOnce({ ...initial, notes: "local", version: 3 });
    const { result, unmount } = renderHook(() => useStudy(initial));
    act(() => result.current.edit({ notes: "local" }));
    await act(async () => {
      await result.current.flush().catch(() => {});
    });
    expect(mock).toHaveBeenCalledTimes(1);
    await expect(result.current.flush()).rejects.toMatchObject({ status: 409 });
    expect(mock).toHaveBeenCalledTimes(1);
    await act(() => result.current.resolve(true));
    expect(
      JSON.parse(mock.mock.calls[2][1]!.body as string).expected_version,
    ).toBe(2);
    expect(result.current.draft.notes).toBe("local");
    unmount();
  });
});

it("keeps view-only save progress quiet but reports its failure distinctly", async () => {
  vi.useFakeTimers();
  mock.mockRejectedValue(new Error("offline"));
  const { result, unmount } = renderHook(() => useStudy(initial));
  act(() => result.current.updateContext({ analysis_scroll: 450 }));
  expect(result.current.status).toBe("已保存");
  await act(async () => {
    await result.current.flush().catch(() => {});
  });
  expect(result.current.status).toBe("浏览状态保存失败");
  expect(result.current.errorKind).toBe("view");
  expect(result.current.context.analysis_scroll).toBe(450);
  unmount();
});

it("does not resubmit a rejected position on later gestures and resolves to the latest local position", async () => {
  vi.useFakeTimers();
  const remote = { ...initial, view_version: 2 };
  const view = { ...initial.view, analysis_scroll: 900 };
  mock.mockRejectedValueOnce(new ApiError(409, "View version changed"))
    .mockResolvedValueOnce(remote)
    .mockResolvedValueOnce({ ...remote, view, view_version: 3 });
  const { result, unmount } = renderHook(() => useStudy(initial));
  act(() => result.current.updateContext({ analysis_scroll: 200 }));
  await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
  act(() => result.current.saveContext(view));
  await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
  expect(result.current.errorKind).toBe("view");
  await expect(result.current.flush()).rejects.toMatchObject({ status: 409 });
  expect(mock).toHaveBeenCalledTimes(1);
  await act(() => result.current.resolveView());
  expect(JSON.parse(String(mock.mock.calls[2][1]?.body))).toMatchObject({ expected_version: 2, view });
  expect(result.current.error).toBeUndefined();
  unmount();
});

it("rebases an explicitly retried view conflict without replacing local viewing or content", async () => {
  const localView = { ...initial.view, analysis_scroll: 450 };
  mock
    .mockRejectedValueOnce(new ApiError(409, "view changed"))
    .mockResolvedValueOnce({
      ...initial,
      version: 2,
      notes: "Saved by assistant",
      view_version: 3,
    })
    .mockResolvedValueOnce({
      ...initial,
      version: 2,
      notes: "Saved by assistant",
      view_version: 3,
    })
    .mockResolvedValueOnce({
      ...initial,
      version: 2,
      notes: "Saved by assistant",
      view_version: 4,
      view: localView,
    });
  const { result, unmount } = renderHook(() => useStudy(initial));
  act(() => result.current.saveContext(localView));
  await act(async () => {
    await result.current.flush().catch(() => {});
  });
  expect(result.current.errorKind).toBe("view");
  await act(() => result.current.refresh());
  expect(result.current.error?.status).toBe(409);
  expect(result.current.errorKind).toBe("view");
  await act(async () => {
    await result.current.resolveView();
  });
  expect(result.current.context.analysis_scroll).toBe(450);
  expect(result.current.draft.notes).toBe("Saved by assistant");
  expect(JSON.parse(String(mock.mock.calls[3][1]?.body)).expected_version).toBe(
    3,
  );
  expect(result.current.error).toBeUndefined();
  unmount();
});

it("keeps acknowledged content and viewing versions after an older refresh resolves", async () => {
  const refreshed = deferred<Research>();
  const view = { ...initial.view, analysis_scroll: 450 };
  const saved = { ...initial, notes: "Already saved", version: 2 };
  mock
    .mockReturnValueOnce(refreshed.promise)
    .mockResolvedValueOnce(saved)
    .mockResolvedValueOnce({ ...saved, view, view_version: 2 });
  const { result, unmount } = renderHook(() => useStudy(initial));
  let refreshing!: Promise<void>;
  act(() => {
    refreshing = result.current.refresh();
    result.current.edit({ notes: saved.notes });
    result.current.saveContext(view);
  });
  await act(() => result.current.flush());
  await act(async () => {
    refreshed.resolve(initial);
    await refreshing;
    await result.current.flush();
  });
  expect(result.current.server).toMatchObject({
    version: 2,
    view_version: 2,
    notes: saved.notes,
    view,
  });
  expect(result.current.context).toEqual(view);
  expect(result.current.draft.notes).toBe(saved.notes);
  expect(mock).toHaveBeenCalledTimes(3);
  unmount();
});

it("refreshes bag changes while retaining newer local edits", async () => {
  const refreshed = deferred<Research>();
  mock.mockReturnValueOnce(refreshed.promise);
  const { result, unmount } = renderHook(() => useStudy(initial));
  let refreshing!: Promise<void>;
  act(() => {
    refreshing = result.current.refresh();
  });
  act(() => {
    result.current.edit({ notes: "New local note" });
  });
  const measurements = [material({ id: "grambank:GB001", sha256: "g" })];
  await act(async () => {
    refreshed.resolve({
      ...initial,
      bag: measurements.map((item) => item.id),
      materials: measurements,
      version: 2,
    });
    await refreshing;
  });
  expect(result.current.server.bag).toHaveLength(1);
  expect(result.current.server.bag).toEqual(
    measurements.map((item) => item.id),
  );
  expect(result.current.draft.notes).toBe("New local note");
  unmount();
});

it("acknowledges a late edit receipt without rolling back refreshed material or text", async () => {
  const receipt = deferred<Research>();
  const saved = { ...initial, version: 2, notes: "Submitted note" };
  const measurement = material({ id: "grambank:GB001", sha256: "g" });
  const newer = {
    ...saved,
    version: 3,
    bag: [measurement.id],
    materials: [measurement],
    notes: "Later server note",
  };
  mock.mockReturnValueOnce(receipt.promise).mockResolvedValueOnce(newer);
  const { result, unmount } = renderHook(() => useStudy(initial));
  act(() => result.current.edit({ notes: saved.notes }));
  let saving!: Promise<void>;
  act(() => {
    saving = result.current.flush();
  });
  await act(() => result.current.refresh());
  await act(async () => {
    receipt.resolve(saved);
    await saving;
  });

  expect(mock).toHaveBeenCalledTimes(2);
  expect(result.current.server).toEqual(newer);
  expect(result.current.draft.notes).toBe(newer.notes);
  expect(result.current.status).toBe("已保存");
  unmount();
});

it("keeps a manual bookmark and the discussion when the canvas changes in the same event", () => {
  const continuity = { version: "research-continuity-v1" as const,
    reading: {kind: "reference" as const, task_id: "a", reference: "book", scroll: 2} };
  const { result, unmount } = renderHook(() => useStudy({ ...initial,
    view: { ...initial.view, continuity },
  }));
  const discussion = { task_id: "question", generation: 4 };
  const report = { report_id: "earlier", anchor: 5, top: -22, scroll: 724, expanded: [true] };
  act(() => {
    result.current.updateContext({reading_place:{discussion}});
    result.current.updateContext({reading_place:{report}});
  });
  expect(result.current.context.reading_place).toEqual({discussion, report});
  act(() => result.current.updateContext({reading_place:{report:null}}));
  expect(result.current.context.reading_place).toEqual({discussion, report:null});
  expect(result.current.context.continuity).toEqual(continuity);
  unmount();
});

it("acknowledges our own late receipt without adopting another window's scroll or rolling back the server", async () => {
  const receipt = deferred<Research>();
  const saved = {
    ...initial,
    view_version: 2,
    view: { ...initial.view, analysis_scroll: 80 },
  };
  const newer = {
    ...saved,
    view_version: 3,
    view: { ...saved.view, analysis_scroll: 180, continuity },
  };
  mock.mockReturnValueOnce(receipt.promise).mockResolvedValueOnce(newer);
  const { result, unmount } = renderHook(() => useStudy(initial));
  act(() => result.current.saveContext(saved.view));
  let saving!: Promise<void>;
  act(() => {
    saving = result.current.flush();
  });
  await act(() => result.current.refresh());
  await act(async () => {
    receipt.resolve(saved);
    await saving;
  });

  expect(mock).toHaveBeenCalledTimes(2);
  expect(result.current.server).toEqual(newer);
  expect(result.current.context).toEqual({...saved.view, continuity});
  expect(result.current.viewPending).toBe(false);
  unmount();
});

it("polls shared content without switching rows or silently overwriting the other window", async () => {
  const reading = { run_id: "run", artifact_name: "data.csv", row_indices: [0] };
  const original = { ...initial, view: { ...initial.view, code_reading: reading } };
  const other = {
    ...original, notes: "New note", version: 2, view_version: 2,
    view: { ...original.view, continuity, code_reading: { ...reading, row_indices: [0, 1] } },
  };
  const saved = { ...original.view, continuity, inspector_collapsed: true };
  mock.mockResolvedValueOnce(other)
    .mockRejectedValueOnce(new ApiError(409, "conflict"))
    .mockResolvedValueOnce(other)
    .mockResolvedValueOnce({ ...other, view_version: 3, view: saved });
  const { result, unmount } = renderHook(() => useStudy(original));
  await act(() => result.current.refresh());
  await act(() => result.current.flush());
  expect(result.current.draft.notes).toBe("New note");
  expect(result.current.context).toEqual({...original.view, continuity});
  expect(result.current.viewPending).toBe(false);
  expect(mock).toHaveBeenCalledTimes(1);
  act(() => result.current.updateContext({ inspector_collapsed: true }));
  await act(async () => { await expect(result.current.flush()).rejects.toMatchObject({ status: 409 }); });
  expect(JSON.parse(String(mock.mock.calls[1][1]?.body)).expected_version).toBe(2);
  await act(() => result.current.resolveView());
  const { continuity: _bookmark, ...position } = saved;
  expect(JSON.parse(String(mock.mock.calls[3][1]?.body))).toMatchObject({ expected_version: 2, view: position });
  expect(JSON.parse(String(mock.mock.calls[3][1]?.body)).view).not.toHaveProperty("continuity");
  expect(result.current.context).toEqual(saved);
  unmount();
});

it("keeps the local rows after returning to the original view during conflict resolution", async () => {
  const reading = { run_id: "run", artifact_name: "data.csv", row_indices: [0] };
  const original = { ...initial, view: { ...initial.view, code_reading: reading, inspector_collapsed: true } };
  const other = { ...original, view_version: 2, view: {
    ...original.view, code_reading: { ...reading, row_indices: [0, 1] },
  } };
  const refresh = deferred<Research>();
  mock.mockRejectedValueOnce(new ApiError(409, "conflict"))
    .mockReturnValueOnce(refresh.promise)
    .mockRejectedValueOnce(new ApiError(409, "second conflict"))
    .mockResolvedValueOnce({ ...other, view_version: 3 })
    .mockResolvedValueOnce({ ...original, view_version: 4 });
  const { result, unmount } = renderHook(() => useStudy(original));
  act(() => result.current.updateContext({ inspector_collapsed: false }));
  await act(async () => { await result.current.flush().catch(() => {}); });
  let resolving!: Promise<void>;
  act(() => {
    resolving = result.current.resolveView();
    result.current.updateContext({ inspector_collapsed: true });
  });
  await act(async () => {
    refresh.resolve(other);
    await expect(resolving).rejects.toMatchObject({ status: 409 });
  });
  expect(result.current.context).toEqual(original.view);
  expect(result.current.errorKind).toBe("view");
  await act(() => result.current.resolveView());
  expect(result.current.context).toEqual(original.view);
  expect(result.current.error).toBeUndefined();
  for (const [index, version] of [[2, 2], [4, 3]]) {
    expect(JSON.parse(String(mock.mock.calls[index][1]?.body))).toMatchObject({
      expected_version: version, view: original.view,
    });
  }
  unmount();
});

it("retries only a stale reading position, never resubmitting a bookmark or an editor", async () => {
  const current = { ...initial.view, continuity, analysis_scroll: 55 };
  mock.mockRejectedValueOnce(new ApiError(409, "位置已变", "view_position_changed"))
      .mockResolvedValueOnce({...initial,view_version:5,view:{...current,analysis_scroll:24}})
      .mockResolvedValueOnce({...initial, view_version:6, view:current});
  const {result}=renderHook(()=>useStudy(initial));
  act(()=>result.current.updateContext({analysis_scroll:55}));
  await act(async()=>result.current.flush());
  expect(mock).toHaveBeenCalledTimes(3);
  const retried = JSON.parse(mock.mock.calls[2][1]!.body as string);
  expect(retried.expected_version).toBe(5);
  expect(retried.view).toEqual({...initial.view,analysis_scroll:55});
  expect(result.current.context).toEqual(current);
  expect(result.current.error).toBeUndefined();
});

it("a bookmark retry with a newer study only saves the bookmark, never yesterday's notes or another tab's position", async () => {
  const moved = {...initial, notes:"Revised after checking the source", version:2, view_version:8,
    view:{...initial.view,analysis_scroll:180}};
  mock.mockRejectedValueOnce(new ApiError(409,"阅读位置已更新"))
    .mockResolvedValueOnce(moved)
    .mockResolvedValueOnce(continuityReceipt(9));
  let study!:ReturnType<typeof useStudy>;
  function Bookmark(){
    study=useStudy({...initial,view:{...initial.view,analysis_scroll:80}});
    return createElement(ContinuityControls,{study,value:continuity});
  }
  const {unmount}=render(createElement(Bookmark));
  fireEvent.click(screen.getByRole("button",{name:"保存阅读位置"}));
  fireEvent.click(await screen.findByRole("button",{name:"重试保存此处"}));
  await screen.findByText("已保存");
  expect(mock.mock.calls.map(([url,opts])=>[url,opts?.method??"GET"])).toEqual([
    ["/researches/research/continuity","PUT"],
    ["/researches/research","GET"],
    ["/researches/research/continuity","PUT"],
  ]);
  expect(JSON.parse(String(mock.mock.calls[2][1]?.body))).toMatchObject({expected_view_version:8, continuity});
  expect(study.context.analysis_scroll).toBe(80);
  expect(study.draft.notes).toBe(moved.notes);
  expect(study.viewPending).toBe(false);
  unmount();
});
