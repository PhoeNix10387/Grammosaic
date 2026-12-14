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
import { ApiError } from "../shared/api/client";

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
    remove,
  }: {
    items: { id: string; available: boolean }[];
    select: (item: { id: string; available: boolean }) => void;
    remove: (item: { id: string; available: boolean }) => Promise<void>;
  }) => (
    <div>
      Research list
      {items.map((item) => (
        <div key={item.id}>
          <button
            key={item.id}
            disabled={!item.available}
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
  mocks.load.mockResolvedValue({});
  sessionStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});
function setup(available: boolean) {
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
      return { ...summary, question: "Full research", view_version: 0 };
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
  expect(mocks.request).toHaveBeenCalledWith("/researches/saved");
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
  fireEvent.click(await screen.findByRole("button", { name: "Auth" }));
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
