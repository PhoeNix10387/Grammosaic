// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { App } from "./main";
import { SessionPaused } from "../shared/session";
import { ApiError } from "../shared/api/client";
import { BrowserDrafts } from "../shared/browserDrafts";

const mocks = vi.hoisted(() => ({ request: vi.fn(), load: vi.fn() }));
vi.mock("react-dom/client", () => ({
  createRoot: () => ({ render: vi.fn() }),
}));
vi.mock("../shared/api/client", async (original) => ({
  ...(await original<object>()),
  request: mocks.request,
}));
vi.mock("../shared/data", () => ({ httpAdapter: { load: mocks.load } }));
vi.mock("../shared/study", () => ({
  useStudy: (research: { id: string }) => ({
    ...research,
    processing: {flush:async()=>{}, failures: []},
    flush: async () => {},
  }),
}));
vi.mock("./Workspace", () => ({
  Workspace: ({
    study,
    choose,
  }: {
    study: { id: string };
    choose: () => void;
  }) => (
    <div>
      Opened {study.id}
      <SessionPaused.Consumer>
        {(paused) => paused ? <span>Polling paused</span> : null}
      </SessionPaused.Consumer>
      <button onClick={choose}>Choose research</button>
    </div>
  ),
}));
vi.mock("./Auth", () => ({
  Auth: ({ complete }: { complete: (user: { id: string; username: string }) => void }) =>
    <button onClick={() => complete({ id: "user", username: "User" })}>Auth</button>,
  AuthLoading: () => <div>Loading</div>,
}));
vi.mock("./ResearchPicker", () => ({
  ResearchPicker: ({
    items,
    select,
    create,
    openStarted,
    remove,
    error,
  }: {
    items: { id: string; available: boolean | null }[];
    select: (item: { id: string; available: boolean | null }) => void;
    create: (question: string, allowWeb: boolean) => Promise<void>;
    openStarted: () => Promise<void>;
    remove: (item: { id: string; available: boolean | null }) => Promise<void>;
    error?: string;
  }) => (
    <div>
      Research list
      <button onClick={() => void create("名词与量词的顺序", false)}>Create study</button>
      <button onClick={() => void openStarted()}>Open pending study</button>
      {error && <p role="alert">{error}</p>}
      {items.map((item) => (
        <div key={item.id}>
          <button
            key={item.id}
            disabled={item.available === false}
            onClick={() => select(item)}
          >
            Open {item.id}
          </button>
          <button onClick={() => void remove(item).catch(() => {})}>
            Delete {item.id}
          </button>
        </div>
      ))}
    </div>
  ),
}));

beforeEach(() => {
  mocks.request.mockReset();
  mocks.load.mockReset().mockResolvedValue({});
  sessionStorage.clear();
  localStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});
function setup(available: boolean | null) {
  const summary = {
    id: "saved",
    title: "Saved research",
    version: 1,
    updated_at: "2026-10-20",
    available,
    unavailable_reason: available ? null : "停用格式",
  };
  mocks.request.mockImplementation(async (path: string) => {
    if (path === "/auth/me") return { id: "user", username: "User" };
    if (path === "/researches") return [summary];
    if (path === "/researches/saved")
      return { ...summary, question: "Full research", view_version: 0, view: {center:"overview",inspector:"assistant"} };
    throw new Error(`Unexpected request: ${path}`);
  });
}
it("fetches full details before restoring an available research", async () => {
  setup(true);
  sessionStorage.setItem("research:user", "saved");
  render(<App />);
  await screen.findByText("Opened saved");
  expect(mocks.request).toHaveBeenCalledWith(
    "/researches/saved",
    expect.objectContaining({ signal: expect.any(AbortSignal) }),
  );
});
it("keeps an unavailable saved research in the picker without requesting its details", async () => {
  setup(false);
  sessionStorage.setItem("research:user", "saved");
  render(<App />);
  await screen.findByText("Research list");
  expect(
    (screen.getByRole("button", { name: "Open saved" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  expect(mocks.request.mock.calls.map((call) => call[0])).not.toContain(
    "/researches/saved",
  );
  expect(sessionStorage.getItem("research:user")).toBe("saved");
});
it("loads full details when opening a list entry", async () => {
  setup(true);
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: "Open saved" }));
  await screen.findByText("Opened saved");
  await waitFor(() =>
    expect(sessionStorage.getItem("research:user")).toBe("saved"),
  );
  expect(mocks.request).toHaveBeenCalledWith(
    "/researches/saved", expect.objectContaining({ signal: expect.any(AbortSignal) }),
  );
});

function removalEvent(id: string, owner = "user") {
  window.dispatchEvent(new StorageEvent("storage", {
    key: "grammosaic.drafts." + owner + ":deleted", newValue: id,
  }));
}

it.each(["Create study", "Open pending study"])("ignores a prior login's late receipt for %s", async (action) => {
  const owner = "first";
  if (action === "Open pending study") {
    new BrowserDrafts(owner).write("creating", "", {
      id: "from-first-account", create: {question:"名词与量词的顺序"}, files: [],
    });
  }
  let release!: (value: object) => void;
  const pending = new Promise(resolve => { release = resolve; });
  let exited = false;
  mocks.request.mockImplementation(async (path: string, init?: RequestInit) => {
    if (path === "/auth/me") return {id:owner, username:"First"};
    if ((path === "/researches" && init?.method==="POST") || path === "/researches/from-first-account")
      return pending;
    if (path === "/researches") return [{id:exited?"independent":"from-first-account", available:true}];
    throw new Error(path);
  });
  render(<App />);
  fireEvent.click(await screen.findByText(action));
  await waitFor(() => expect(mocks.request.mock.calls.some(([path, config]) =>
    path==="/researches/from-first-account" || config?.method==="POST")).toBe(true));
  exited = true;
  act(() => window.dispatchEvent(new StorageEvent("storage", {
    key:"grammosaic.drafts.first:logout", newValue:"exit",
  })));
  fireEvent.click(await screen.findByText("Auth"));
  await screen.findByText("Open independent");
  await act(async () => release({id:"from-first-account", view:{center:"overview",inspector:"assistant"}}));
  expect(screen.queryByText("Opened from-first-account")).toBeNull();
  expect(screen.getByText("Open independent")).toBeTruthy();
  expect(sessionStorage.getItem("research:user")).toBeNull();
});

it("closes a deleted study only for the correct owner and clears its report address", async () => {
  setup(true);
  sessionStorage.setItem("research:user", "saved");
  render(<App />);
  await screen.findByText("Opened saved");
  window.history.replaceState(null, "", "#study=saved&report=r1&basis=0");
  act(() => {
    removalEvent("saved", "another");
    removalEvent("sibling");
  });
  expect(screen.getByText("Opened saved")).toBeTruthy();
  act(() => removalEvent("saved"));
  expect(screen.queryByText("Opened saved")).toBeNull();
  expect(screen.queryByText("Open saved")).toBeNull();
  expect(screen.getByText("Research list")).toBeTruthy();
  expect(sessionStorage.getItem("research:user")).toBeNull();
  expect(window.location.hash).toBe("");
});

it("never reopens a removed research from a late successful read", async () => {
  setup(true);
  const read = mocks.request.getMockImplementation()!;
  let finish!: (data: unknown) => void;
  mocks.request.mockImplementation((path: string, init?: RequestInit) =>
    path === "/researches/saved" ? new Promise(resolve => { finish = resolve; }) : read(path, init));
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: "Open saved" }));
  act(() => removalEvent("saved"));
  await act(async () => finish({ id: "saved", version: 1, view_version: 1, view: {center:"overview",inspector:"assistant"} }));
  expect(screen.queryByText("Opened saved")).toBeNull();
  expect(screen.queryByText("Open saved")).toBeNull();
  expect(sessionStorage.getItem("research:user")).toBeNull();
});

it("reconciles drafts left by an offline browser without discarding an unreadable study", async () => {
  setup(false);
  const book = new BrowserDrafts("user");
  book.write("question", "saved", { prompt: "kept" });
  book.write("question", "removed", { prompt: "deleted" });
  book.write("creating", "", { id: "removed", create: { question: "old" } });
  render(<App />);
  await screen.findByText("Research list");
  expect(book.read("question", "saved")).toEqual({prompt: "kept"});
  expect(book.read("question", "removed")).toBeUndefined();
  expect(book.read("creating")).toBeUndefined();
});

it("keeps the active-task explanation distinct from a version conflict", async () => {
  setup(true);
  const read = mocks.request.getMockImplementation()!;
  mocks.request.mockImplementation(async (path: string, init?: RequestInit) => {
    if (init?.method === "DELETE") throw new ApiError(409, "请先停止正在进行的任务。", "research_busy");
    return read(path, init);
  });
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: "Delete saved" }));
  await screen.findByText("请先停止正在进行的任务。");
  expect(screen.getByText("Open saved")).toBeTruthy();
  expect(mocks.request.mock.calls.filter(([path]) => path === "/researches")).toHaveLength(1);
});

it("ignores an earlier directory response after a user has opened a study", async () => {
  setup(true);
  const read = mocks.request.getMockImplementation()!;
  let finish!: (value: unknown[]) => void;
  let started: AbortSignal | undefined;
  mocks.request.mockImplementation((path: string, init?: RequestInit) => {
    if (path === "/researches" && !started) {
      started = init?.signal ?? undefined;
      return new Promise((resolve) => { finish = resolve; });
    }
    return read(path, init);
  });
  render(<App />);
  await waitFor(() => expect(started).toBeDefined());
  expect(screen.queryByRole("button", {name: "我的研究／新研究"})).toBeNull();
  fireEvent.click(screen.getByRole("button", {name: "打开或新建研究"}));
  fireEvent.click(await screen.findByRole("button", {name: "Open saved"}));
  await screen.findByText("Opened saved");
  expect(started?.aborted).toBe(true);
  await act(async () => finish([{ id: "outdated", available: true }]));
  expect(screen.queryByText("Research list")).toBeNull();
  expect(screen.getByText("Opened saved")).toBeTruthy();
});

for (const outcome of [
  "deleted",
  "delayed",
  "exists",
  "unreadable",
  "network",
] as const) {
  it(`reconciles a timed out deletion when research is ${outcome}`, async () => {
    setup(true);
    const original = mocks.request.getMockImplementation()!;
    let deleted = false;
    let checks = 0;
    mocks.request.mockImplementation(
      async (path: string, init?: RequestInit) => {
        if (init?.method === "DELETE") {
          deleted = true;
          throw outcome === "network"
            ? new ApiError(0, "网络连接中断")
            : new ApiError(0, "请求超时", "request_timeout");
        }
        if (deleted && path === "/researches") {
          checks++;
          if (outcome === "deleted" || (outcome === "delayed" && checks >= 3))
            return [];
          if (outcome === "unreadable") throw new ApiError(0, "网络连接中断");
        }
        return original(path, init);
      },
    );
    sessionStorage.setItem("research:user", "saved");
    render(<App />);
    await screen.findByText("Opened saved");
    fireEvent.click(screen.getByRole("button", { name: "Choose research" }));
    const deleteButton = await screen.findByRole("button", {
      name: "Delete saved",
    });
    vi.useFakeTimers();
    fireEvent.click(deleteButton);
    await act(() => vi.advanceTimersByTimeAsync(6000));
    vi.useRealTimers();
    expect(
      mocks.request.mock.calls.filter(([, init]) => init?.method === "DELETE"),
    ).toHaveLength(1);
    if (outcome === "deleted" || outcome === "delayed") {
      await waitFor(() =>
        expect(
          screen.queryByRole("button", { name: "Delete saved" }),
        ).toBeNull(),
      );
      expect(screen.queryByText("Opened saved")).toBeNull();
      expect(sessionStorage.getItem("research:user")).toBeNull();
    } else {
      await screen.findByText(
        outcome === "exists" || outcome === "network"
          ? "删除结果仍待确认，研究暂时保留在列表中。请稍后重试确认。"
          : "无法确认删除结果，研究列表已保留。请恢复连接后重试确认。",
      );
      expect(screen.getByText("Opened saved")).toBeTruthy();
      expect(sessionStorage.getItem("research:user")).toBe("saved");
      expect(
        mocks.request.mock.calls.filter(
          ([, init]) => init?.method === "DELETE",
        ),
      ).toHaveLength(1);
      vi.useFakeTimers();
      fireEvent.click(screen.getByRole("button", { name: "Delete saved" }));
      await act(() => vi.advanceTimersByTimeAsync(6000));
      vi.useRealTimers();
      await waitFor(() =>
        expect(
          mocks.request.mock.calls.filter(
            ([, init]) => init?.method === "DELETE",
          ),
        ).toHaveLength(2),
      );
      const calls = mocks.request.mock.calls.filter(
        ([, init]) => init?.method === "DELETE",
      );
      expect(JSON.parse(calls[1][1].body).operation_id).toBe(
        JSON.parse(calls[0][1].body).operation_id,
      );
    }
    expect(checks).toBe(
      outcome === "deleted" ? 1 : outcome === "delayed" ? 3 : 8,
    );
    const paths = mocks.request.mock.calls.map(([path, init]) => [
      path,
      init?.method || "GET",
    ]);
    const deletion = paths.findIndex(([, method]) => method === "DELETE");
    expect(paths[deletion + 1]).toEqual(["/researches", "GET"]);
  });
}

it("refreshes conflicts and starts a new operation after renewed confirmation", async () => {
  setup(true);
  const original = mocks.request.getMockImplementation()!;
  mocks.request.mockImplementation(async (path: string, init?: RequestInit) => {
    if (init?.method === "DELETE") throw new ApiError(409, "版本已修改");
    return original(path, init);
  });
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: "Delete saved" }));
  await screen.findByText(
    "研究已被修改。请取消删除、检查刷新后的研究，再重新确认。",
  );
  expect(
    mocks.request.mock.calls.filter(([path]) => path === "/researches"),
  ).toHaveLength(2);
  expect(
    mocks.request.mock.calls.filter(([path]) => path === "/researches/saved"),
  ).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Delete saved" }));
  await waitFor(() =>
    expect(
      mocks.request.mock.calls.filter(([, init]) => init?.method === "DELETE"),
    ).toHaveLength(2),
  );
  const calls = mocks.request.mock.calls.filter(
    ([, init]) => init?.method === "DELETE",
  );
  expect(JSON.parse(calls[1][1].body).operation_id).not.toBe(
    JSON.parse(calls[0][1].body).operation_id,
  );
});

it("does not leave an expired-session alert on the current study after reauthentication", async () => {
  setup(true);
  sessionStorage.setItem("research:user", "saved");
  render(<App />);
  await screen.findByText("Opened saved");
  mocks.request.mockImplementationOnce(async () => {
    window.dispatchEvent(new Event("session-expired"));
    throw new ApiError(401, "Authentication required");
  });
  fireEvent.click(screen.getByRole("button", { name: "Choose research" }));
  const auth = await screen.findByRole("button", { name: "Auth" });
  expect(screen.getByText("Polling paused")).toBeTruthy();
  fireEvent.click(auth);
  expect(screen.queryByText("Polling paused")).toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.getByText("Opened saved")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Choose research" }));
  expect(await screen.findByText("Research list")).toBeTruthy();
});

it("preserves authorization errors during deletion reconciliation", async () => {
  setup(true);
  const original = mocks.request.getMockImplementation()!;
  let deleting = false;
  mocks.request.mockImplementation(async (path: string, init?: RequestInit) => {
    if (init?.method === "DELETE") {
      deleting = true;
      throw new ApiError(0, "请求超时", "request_timeout");
    }
    if (deleting && path === "/researches")
      throw new ApiError(401, "请重新登录");
    return original(path, init);
  });
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: "Delete saved" }));
  await screen.findByText("请重新登录");
  expect(screen.getByRole("button", { name: "Delete saved" })).toBeTruthy();
  expect(
    mocks.request.mock.calls.filter(([, init]) => init?.method === "DELETE"),
  ).toHaveLength(1);
  expect(
    mocks.request.mock.calls.filter(([path]) => path === "/researches"),
  ).toHaveLength(2);
});

it("never auto-opens an unconfirmed study and allows the owner to retry", async () => {
  setup(null);
  sessionStorage.setItem("research:user", "saved");
  render(<App />);
  const button = await screen.findByRole("button", { name: "Open saved" });
  expect(mocks.request.mock.calls.map(([path]) => path)).not.toContain("/researches/saved");
  fireEvent.click(button);
  await screen.findByText("Opened saved");
});

it.each([true, false])("refreshes a changed study when opening it (automatic %s)", async (automatic) => {
  setup(true);
  if (automatic) sessionStorage.setItem("research:user", "saved");
  const read = mocks.request.getMockImplementation()!;
  let changed = false;
  mocks.request.mockImplementation(async (path: string, init?: RequestInit) => {
    if (path === "/researches/saved") {
      changed = true;
      throw new ApiError(409, "保存内容无法打开", "research_unreadable");
    }
    if (changed && path === "/researches") return [
      { id: "saved", version: 2, available: false }, { id: "other", available: true },
    ];
    return read(path, init);
  });
  render(<App />);
  if (!automatic) fireEvent.click(await screen.findByRole("button", { name: "Open saved" }));
  await screen.findByText("保存内容无法打开");
  expect(screen.getByRole("button", {name: "Open saved"}).hasAttribute("disabled")).toBe(true);
  expect(screen.getByRole("button", {name: "Open other"}).hasAttribute("disabled")).toBe(false);
});

it("does not strand a study when the detail request is interrupted", async () => {
  setup(true);
  sessionStorage.setItem("research:user", "saved");
  const read = mocks.request.getMockImplementation()!;
  let attempt = 0;
  mocks.request.mockImplementation(async (path: string, init?: RequestInit) => {
    if (path === "/researches/saved" && ++attempt === 1)
      throw new ApiError(503, "暂时无法读取研究", "research_read_interrupted");
    return read(path, init);
  });
  render(<App />);
  await screen.findByText("暂时无法读取研究");
  fireEvent.click(screen.getByRole("button", { name: "Open saved" }));
  await screen.findByText("Opened saved");
  expect(attempt).toBe(2);
});

it("opens the picker and submits the first question while the catalog is still loading", async () => {
  let finish!: (value: unknown) => void;
  mocks.load.mockImplementation(() => new Promise((resolve) => { finish = resolve; }));
  mocks.request.mockImplementation(async (path: string, init?: RequestInit) => {
    if (path === "/auth/me") return {id:"user", username:"User"};
    if (path === "/researches" && !init?.method) return [];
    if (path === "/researches" && init?.method === "POST")
      return {id:"new", version:1, view_version:0, view:{}};
    throw new Error(path);
  });
  render(<App />);
  fireEvent.click(await screen.findByText("Create study"));
  await screen.findByText("正在打开工作台…");
  expect(mocks.load).toHaveBeenCalledTimes(1);
  expect(mocks.load.mock.calls[0][0].aborted).toBe(false);
  await act(async () => finish({manifest:{cards:[]}}));
  await screen.findByText("Opened new");
  expect(mocks.request.mock.calls.filter(([,init]) => init?.method==="POST")).toHaveLength(1);
});

it("retries only the catalog when the study has already opened", async () => {
  setup(true);
  mocks.load.mockRejectedValueOnce(new Error("材料读取中断"));
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: "Open saved" }));
  await screen.findByText(/材料读取中断/);
  fireEvent.click(screen.getByRole("button", { name: "重试加载" }));
  await screen.findByText("Opened saved");
  expect(mocks.load).toHaveBeenCalledTimes(2);
  expect(mocks.request.mock.calls.filter(([path]) => path === "/researches/saved")).toHaveLength(1);
});

it("keeps a report address on failed opening and clears it after a successful switch and reload", async () => {
  let reject = true;
  const other = { id: "other", available: true };
  const linked = { id: "linked", available: true };
  const link = "#study=linked&report=r1&basis=0";
  window.history.replaceState(null, "", "/work?check=1" + link);
  mocks.request.mockImplementation(async (path: string) => {
    if (path === "/auth/me") return { id: "user", username: "User" };
    if (path === "/researches") return [linked, other];
    if (path === "/researches/linked") return {...linked,view:{center:"overview",inspector:"assistant"}};
    if (path === "/researches/linked/reports/r1")
      return { html: '<span data-workbench-object=\'{"kind":"record","id":"example"}\'></span>' };
    if (reject) throw new ApiError(0, "offline");
    return {...other,view:{center:"overview",inspector:"assistant"}};
  });
  try {
    const app = render(<App />);
    await screen.findByText("Opened linked");
    fireEvent.click(screen.getByText("Choose research"));
    fireEvent.click(await screen.findByText("Open other"));
    await screen.findByText("offline");
    expect(location.hash).toBe(link);
    reject = false;
    fireEvent.click(screen.getByText("Open other"));
    await screen.findByText("Opened other");
    expect(location.hash).toBe("");
    expect(location.pathname + location.search).toBe("/work?check=1");
    app.unmount();
    render(<App />);
    await screen.findByText("Opened other");
  } finally {
    window.history.replaceState(null, "", "/");
  }
});

it("drops this window's study address when another window signs out", async () => {
  setup(true);
  sessionStorage.setItem("research:user", "saved");
  render(<App />);
  await screen.findByText("Opened saved");
  window.history.replaceState(null, "", "#study=saved&report=r1&basis=0");
  try {
    act(() => window.dispatchEvent(new StorageEvent("storage", {
      key: "grammosaic.drafts.user:logout", newValue: "exit",
    })));
    await screen.findByText("Auth");
    expect(sessionStorage.getItem("research:user")).toBeNull();
    expect(window.location.hash).toBe("");
  } finally {
    window.history.replaceState(null, "", "/");
  }
});

it("returns to the picker when deletion overtakes startup restoration", async () => {
  setup(true);
  sessionStorage.setItem("research:user", "saved");
  const read = mocks.request.getMockImplementation()!;
  let finish!: (value: object) => void;
  mocks.request.mockImplementation((path: string, init?: RequestInit) =>
    path === "/researches/saved" ? new Promise(resolve => { finish = resolve; }) : read(path, init));
  render(<App />);
  await waitFor(() => expect(finish).toBeDefined());
  act(() => removalEvent("saved"));
  expect(screen.getByText("Research list")).toBeTruthy();
  await act(async () => finish({ id: "saved" }));
  expect(screen.queryByText("Opened saved")).toBeNull();
  expect(screen.getByText("Research list")).toBeTruthy();
  expect(screen.queryByText("Open saved")).toBeNull();
});
