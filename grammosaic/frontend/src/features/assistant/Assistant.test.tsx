// @vitest-environment jsdom
HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
HTMLDialogElement.prototype.close = function () {
  this.open = false;
};
import {
  act,
  fireEvent,
  render,
  renderHook,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Assistant, currentConversationTask } from "./Assistant";
import { KnowledgeConfirmations } from "./KnowledgeConfirmations";
import { ReplyReading } from "./ReplyReading";
import type { InquiryOverview } from "../../shared/api/workspace";
import { useAssistant } from "./useAssistant";
import { type Task } from "./taskState";
import { ApiError, request, type Research } from "../../shared/api/client";
import { useStudy, type Study } from "../../shared/study";
import { useState } from "react";
import { Modal } from "../../shared/Modal";
import { SessionPaused } from "../../shared/session";
import {
  AssistantHome,
  ModalAssistantProvider,
} from "../../shared/ModalAssistant";

vi.mock("../../shared/api/client", async () => ({
  ...(await vi.importActual<typeof import("../../shared/api/client")>(
    "../../shared/api/client",
  )),
  request: vi.fn(),
}));
const mock = vi.mocked(request);
const study = {
  server: { id: "r", version: 1, view_version: 1 },
  draft: { question: "Question", measurements: [] },
  context: {},
  flush: vi.fn(async () => {}),
  refresh: vi.fn(async () => {}),
  updateContext: vi.fn(),
  saveContinuity: vi.fn(async () => ({})),
  snapshot: () => ({ id: "r", version: 2, view_version: 3 }),
} as unknown as Study;

it("does not send a stale or duplicate copy, or undo a confirmed copy on a failed refresh", async () => {
  const choice = {
    id: "button", action: "copy" as const, confirmed: false,
    items: [{ edition_id: "personal", revision: 2, title: "标注", scope: ["脚本 main.py"] }],
  };
  const refresh = vi.fn().mockRejectedValue(new Error("暂时无法刷新"));
  function view(status: Task["status"], confirmed = false) {
    const task = { id: "parent", generation: 5, research_id: "r", status,
      result: { knowledge_confirmations: [{...choice, confirmed}] } } as Task;
    return <KnowledgeConfirmations task={task} refresh={refresh} />;
  }
  let complete!: (response: unknown) => void;
  mock.mockReturnValueOnce(new Promise(resolve => { complete = resolve; }));
  const mounted = render(view("stale"));
  expect(screen.queryByRole("button")).toBeNull();
  mounted.rerender(view("waiting_for_input"));
  const save = screen.getByRole("button", { name: "确认另存" });
  fireEvent.click(save);
  fireEvent.click(save);
  expect(mock).toHaveBeenCalledTimes(1);
  await act(async () => complete({ confirmed: true }));
  expect(screen.getByRole("status").textContent).toBe("已确认另存到本研究");
  expect(screen.queryByRole("button")).toBeNull();
  mounted.unmount();
  const reopened = render(view("succeeded", true));
  expect(screen.getByRole("status").textContent).toBe("已确认另存到本研究");
  expect(mock).toHaveBeenCalledTimes(1);
  reopened.unmount();
});

it("confirms the exact displayed proposal in a past answer without applying the current one", async () => {
  vi.useRealTimers();
  const refresh = vi.fn(async () => []);
  const changed = vi.fn();
  window.addEventListener("grammosaic:knowledge", changed);
  const proposals = vi.fn(async () => ({ confirmed: true }));
  proposals.mockRejectedValueOnce(new Error("尚未收到保存回执。"));
  mock.mockImplementation(async url => url.endsWith("/knowledge/confirm") ? proposals() : []);
  const older = {
    id: "first", generation: 7, research_id: "r", status: "succeeded", origin: "user",
    question: "请留给今后研究。", references: [],
    result: { text: "请确认要保留的资料。", knowledge_confirmations: [{
      id: "retain-exact", action: "retain", confirmed: false,
      items: [
        { edition_id: "v1", revision: 1, title: "词形", scope: ["所附全部 2 处原文或单元格内容"] },
        { edition_id: "v2", revision: 2, title: "判据", scope: ["完整编码表（17 行）", "脚本 classify.py"] },
      ],
    }] },
  } as unknown as Task;
  const newer = {
    ...older, id: "latest", generation: 2, question: "我查了第一条。",
    result: { text: "只登记第一条。", knowledge_confirmations: [{
      id: "check-one", action: "review", confirmed: false,
      items: [{ edition_id: "v2", revision: 2, title: "判据", scope: ["本人已核读编码表第 1 行（不计表头）"] }],
    }] },
  } as Task;
  function view(tasks: Task[]) {
    return <Assistant study={study} prompt="这是未发送的草稿" setPrompt={vi.fn()} openCard={vi.fn()}
      assistance={{ tasks, refresh, busy: false } as unknown as ReturnType<typeof useAssistant>} />;
  }
  const mounted = render(view([older, newer]));
  try {
    expect(screen.getByText(/本人已核读编码表第 1 行/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "查看上一轮" }));
    const history = within(screen.getByRole("region", { name: "此前讨论" }));
    expect(history.getByText("完整编码表（17 行）")).toBeTruthy();
    expect(history.getByText("脚本 classify.py")).toBeTruthy();
    expect(history.getByText(/全部 2 处原文/)).toBeTruthy();
    expect(proposals).not.toHaveBeenCalled();
    fireEvent.click(history.getByRole("button", {name: "确认留存"}));
    expect(await history.findByText("尚未收到保存回执。")).toBeTruthy();
    expect(changed).not.toHaveBeenCalled();
    fireEvent.click(history.getByRole("button", {name: "确认留存"}));
    expect(await history.findByText("已确认存入个人笔记")).toBeTruthy();
    const sent = mock.mock.calls.filter(([url]) => url === "/researches/r/knowledge/confirm");
    expect(sent).toHaveLength(2);
    for (const [, init] of sent) {
      expect(init?.method).toBe("POST");
      expect(JSON.parse(String(init?.body))).toEqual({ task_id: "first", generation: 7, id: "retain-exact" });
    }
    expect(changed).toHaveBeenCalledTimes(1);
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("button", {name: "确认核读范围"})).toBeTruthy();
    fireEvent.click(screen.getByRole("button", {name: "确认核读范围"}));
    expect(await screen.findByText("已确认核读范围")).toBeTruthy();
    const reviewed = mock.mock.calls.filter(([url]) => url.endsWith("/knowledge/confirm")).at(-1);
    expect(JSON.parse(String(reviewed?.[1]?.body))).toEqual({ task_id: "latest", generation: 2, id: "check-one" });
    mounted.rerender(view([{...newer, generation: 3}]));
    expect(screen.getByRole("button", {name: "确认核读范围"})).toBeTruthy();
    expect(screen.queryByText("已确认核读范围")).toBeNull();
    expect(proposals).toHaveBeenCalledTimes(3);
    expect((screen.getByLabelText("助手消息") as HTMLTextAreaElement).value).toBe("这是未发送的草稿");
  } finally {
    mounted.unmount();
    window.removeEventListener("grammosaic:knowledge", changed);
  }
});

it("keeps the old answer and focus while a background result arrives, then returns to the new answer", () => {
  mock.mockResolvedValue([]);
  const earlier = { id: "early", research_id: "r", generation: 1, status: "succeeded", origin: "user",
    question: "当时覆盖了多少种语言？", references: [],
    result: { text: "当时有二十种。", direction: {id: "branch", version: 1, text: "最初的范围"} } } as unknown as Task;
  const last = { ...earlier, id: "last", question: "分区再看呢？", result: { text: "正在核查。" } } as Task;
  const done = { ...last, id: "later", origin: "host_continuation", parent_id: last.id, result: { text: "分成三个区。" } } as Task;
  const inquiry = { items: [{ id: "branch", version: 2, content: {kind: "question", text: "收窄后的范围"} }],
    findings: [{ positions: [{ question_id: "other", status: "current" }, { question_id: "branch", status: "pending" }] }]
  } as unknown as InquiryOverview;
  const graph = vi.fn();
  function view(tasks: Task[]) {
    return <ReplyReading.Provider value={{research:"r", tasks, inquiry, openTable: vi.fn(), openTarget: vi.fn()}}>
      <Assistant study={study} prompt="" setPrompt={vi.fn()} openCard={vi.fn()} onOpenDirection={graph}
        assistance={{tasks, busy:false} as ReturnType<typeof useAssistant>} />
    </ReplyReading.Provider>;
  }
  const panel = render(view([earlier, last]));
  fireEvent.click(screen.getByRole("button", {name: "查看上一轮"}));
  const question = screen.getByRole("button", {name: /在研究图中查看问题/});
  question.focus();
  panel.rerender(view([earlier, last, done]));
  expect(document.activeElement).toBe(question);
  expect(screen.queryByRole("button", { name: "返回当前讨论" })).toBeNull();
  expect(screen.getByText("当时有二十种。")).toBeTruthy();
  expect(screen.getByText("最初的范围")).toBeTruthy();
  expect(screen.getByText(/收窄后的范围/)).toBeTruthy();
  expect(screen.queryByText("查看当前判断")).toBeNull();
  fireEvent.click(question);
  expect(graph).toHaveBeenCalledWith("branch");
  fireEvent.click(screen.getByRole("button", {name:"回到本轮"}));
  expect(screen.getByText("分成三个区。")).toBeTruthy();
  expect(screen.queryByText("当时有二十种。")).toBeNull();
  panel.unmount();
});

it("keeps one draft across nested modals and leaves expansion to the workspace", () => {
  mock.mockResolvedValue([]);
  function View() {
    const [open, setOpen] = useState(false);
    const [nested, setNested] = useState(false);
    return (
      <ModalAssistantProvider
        assistant={
          <Assistant
            study={study}
            assistance={
              { tasks: [], busy: false } as unknown as ReturnType<
                typeof useAssistant
              >
            }
            openCard={vi.fn()}
            prompt="Draft stays"
            setPrompt={vi.fn()}
          />
        }
      >
        <AssistantHome />
        <button onClick={() => setOpen(true)}>Open modal</button>
        {open && (
          <Modal title="Outer" close={() => setOpen(false)}>
            <button onClick={() => setNested(true)}>Open nested</button>
            {nested && (
              <Modal title="Inner" close={() => setNested(false)}>
                Definition
              </Modal>
            )}
          </Modal>
        )}
      </ModalAssistantProvider>
    );
  }
  const view = render(<View />);
  const assistant = screen.getByRole("region", { name: "研究助手" });
  const draft = within(assistant).getByRole("textbox", { name: "助手消息" });
  expect(within(assistant).queryByText("研究助手")).toBeNull();
  fireEvent.click(screen.getByText("Open modal"));
  expect(within(assistant).getByText("研究助手")).toBeTruthy();
  fireEvent.click(screen.getByText("Open nested"));
  expect(within(screen.getByRole("dialog", { name: "Inner" })).getByRole("textbox")).toBe(draft);
  fireEvent.click(
    within(screen.getByRole("dialog", { name: "Inner" })).getByRole("button", {
      name: "关闭窗口",
    }),
  );
  expect(within(screen.getByRole("dialog", { name: "Outer" })).getByRole("textbox")).toBe(draft);
  fireEvent.click(
    within(screen.getByRole("dialog", { name: "Outer" })).getByRole("button", {
      name: "关闭窗口",
    }),
  );
  expect(screen.getByRole("region", { name: "研究助手" })).toBe(assistant);
  expect(within(assistant).queryByRole("button", { name: /缩小阅读|放大阅读/ })).toBeNull();
  expect(within(assistant).getByRole("textbox")).toBe(draft);
  expect(draft).toHaveProperty("value", "Draft stays");
  view.unmount();
});

it("keeps a newer discussion and draft displayed when background delivery arrives", async () => {
  mock.mockResolvedValue([]);
  const task = {
    id: "discussion",
    kind: "assistant",
    status: "succeeded",
    question: "看看进度",
    references: [],
    result: { text: "仍在计算" },
  } as unknown as Task;
  const assistance = {
    tasks: [task],
    busy: false,
    error: "",
    command: vi.fn(),
    send: vi.fn(),
  } as unknown as ReturnType<typeof useAssistant>;
  const setPrompt = vi.fn();
  const view = render(
    <Assistant
      study={study}
      assistance={assistance}
      openCard={vi.fn()}
      prompt="下一条尚未发送"
      setPrompt={setPrompt}
    />,
  );
  const delivery = {
    ...task,
    id: "delivery",
    question:
      "后台preparation internal-id（generation=1）已完成，请继续原研究。",
    delegation_id: "original-delegation",
    origin: "host_continuation",
    background_delivery: false,
    result: { text: "原分析的解释" },
  } as unknown as Task;
  view.rerender(
    <Assistant
      study={
        {
          ...study,
          server: {
            ...study.server,
            delegations: [{ id: "original-delegation", request: "原分析请求" }],
          },
        } as Study
      }
      assistance={{ ...assistance, tasks: [task, delivery] }}
      openCard={vi.fn()}
      prompt="下一条尚未发送"
      setPrompt={setPrompt}
    />,
  );
  await act(async () => {});
  expect(screen.getByText("仍在计算")).toBeTruthy();
  expect(screen.queryByText("原分析的解释")).toBeNull();
  expect((screen.getByLabelText("助手消息") as HTMLTextAreaElement).value).toBe(
    "下一条尚未发送",
  );
  expect(setPrompt).not.toHaveBeenCalled();
  view.rerender(
    <Assistant
      study={
        {
          ...study,
          server: {
            ...study.server,
            delegations: [{ id: "original-delegation", request: "原分析请求" }],
          },
        } as Study
      }
      assistance={{ ...assistance, tasks: [task, delivery] }}
      openCard={vi.fn()}
      prompt="下一条尚未发送"
      setPrompt={setPrompt}
      requestedTask={{ id: delivery.id }}
    />,
  );
  expect(screen.getByText("原分析的解释")).toBeTruthy();
  expect(screen.getByText("原分析请求")).toBeTruthy();
  expect(screen.queryByText(/generation=1/)).toBeNull();
  view.unmount();
});
beforeEach(() => {
  mock.mockReset();
  vi.mocked(study.refresh).mockClear();
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

it.each([
  { status: "running", conflict: false },
  { status: "queued", conflict: false },
  { status: "running", conflict: true },
])("waits for web search revocation during a $status task (conflict=$conflict)", async ({ status, conflict }) => {
  const initial = { ...study.server, title: "研究", question: "", notes: "", view: {}, web_search_enabled: true } as Research;
  const task = { id: "turn", generation: 1, status, origin: "user", question: "查阅资料", references: [] } as unknown as Task;
  let confirm!: (value: Research) => void;
  let reject!: (reason: Error) => void;
  const receipt = new Promise<Research>((resolve, fail) => { confirm = resolve; reject = fail; });
  mock.mockImplementation(async (_, options) => options?.method === "PATCH" ? receipt : []);
  function View({ active = true }) {
    const current = useStudy(initial);
    return <Assistant study={current} prompt="" setPrompt={vi.fn()} openCard={vi.fn()}
      assistance={{ tasks: active ? [task] : [], busy: false } as ReturnType<typeof useAssistant>} />;
  }
  const view = render(<View />);
  const toggle = within(view.container).getByRole("switch", { name: "允许本研究搜索公开网页" }) as HTMLButtonElement;
  expect(toggle.disabled).toBe(false);
  expect(toggle.title).toContain("已发出的请求无法撤回");
  fireEvent.click(toggle);
  const edits = mock.mock.calls.filter(([, options]) => options?.method === "PATCH");
  expect(edits).toHaveLength(1);
  expect(JSON.parse(edits[0][1]!.body as string)).toMatchObject({ expected_version: 1, web_search_enabled: false });
  expect(toggle.disabled).toBe(true);
  expect(toggle.getAttribute("aria-checked")).toBe("true");
  expect(toggle.textContent).toContain("正在保存");
  await act(async () => {
    if (conflict) reject(new ApiError(409, "保存冲突"));
    else confirm({ ...initial, version: 2, web_search_enabled: false });
  });
  expect(toggle.getAttribute("aria-checked")).toBe(conflict ? "true" : "false");
  expect(toggle.title).toContain(conflict ? "保存错误" : "已发出的请求无法撤回");
  expect(toggle.textContent).not.toContain("正在保存");
  expect(toggle.disabled).toBe(true);
  view.rerender(<View active={false} />);
  expect(toggle.disabled).toBe(conflict);
  view.unmount();
});

it("retains an ordinary follow-up draft after submission to a waiting discussion fails", async () => {
  mock.mockResolvedValue([]);
  const task = {
    id: "original-waiting",
    kind: "assistant",
    status: "waiting_for_input",
    version: 7,
    references: [],
    result: null,
  } as unknown as Task;
  const command = vi.fn();
  const send = vi
    .fn()
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValue(task);
  const setPrompt = vi.fn();
  const assistance = {
    tasks: [task],
    busy: false,
    error: "",
    command,
    send,
  } as unknown as ReturnType<typeof useAssistant>;
  const view = render(
    <Assistant
      study={study}
      assistance={assistance}
      openCard={vi.fn()}
      prompt="请先核查来源；我不授权运行。"
      setPrompt={setPrompt}
    />,
  );
  expect(screen.getAllByText("等待补充")).toHaveLength(1);
  await act(async () =>
    fireEvent.click(screen.getByRole("button", { name: "发送" })),
  );
  expect(send).toHaveBeenCalledWith("请先核查来源；我不授权运行。", {
    parentTaskId: task.id,
    references: [],
  });
  expect(command).not.toHaveBeenCalled();
  expect(setPrompt).not.toHaveBeenCalled();
  await act(async () =>
    fireEvent.click(screen.getByRole("button", { name: "发送" })),
  );
  expect(send).toHaveBeenCalledTimes(2);
  expect(send).toHaveBeenLastCalledWith("请先核查来源；我不授权运行。", {
    parentTaskId: task.id,
    references: [],
  });
  expect(setPrompt).toHaveBeenCalledWith("");
  view.unmount();
});

it.each([
  [new TypeError("Failed to fetch"), "正在重连"],
  [new ApiError(401, "Authentication required"), "正在重新确认助手进度"],
] as const)("clears a transient polling failure after %s", async (error, message) => {
  mock
    .mockRejectedValueOnce(error)
    .mockResolvedValue([]);
  const { result, unmount } = renderHook(() => useAssistant(study));
  await act(async () => {});
  expect(result.current.connectionError).toContain(message);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(3000);
  });
  expect(result.current.connectionError).toBe("");
  expect(result.current.error).toBe("");
  unmount();
});

it("preserves answers and stops polling until the same account signs back in", async () => {
  let paused = false;
  const task = { id: "previous", research_id: "r", created_at: "2026-12-18T09:15:00Z", generation: 1, status: "succeeded",
    origin: "user", question: "这份清单里有几种语言？", references: [], version: 1 };
  mock.mockResolvedValueOnce([task]).mockResolvedValueOnce([
    task, { ...task, id: "next", created_at: "2026-12-18T09:16:00Z" },
  ]);
  const { result, rerender, unmount } = renderHook(() => useAssistant(study), {
    wrapper: ({children}) => <SessionPaused.Provider value={paused}>{children}</SessionPaused.Provider>,
  });
  await act(async () => {});
  expect(result.current.tasks).toEqual([task]);
  paused = true;
  rerender();
  window.dispatchEvent(new Event("online"));
  await act(async () => { await vi.advanceTimersByTimeAsync(90000); });
  expect(mock).toHaveBeenCalledTimes(1);
  expect(result.current.tasks).toEqual([task]);
  paused = false;
  rerender();
  expect(result.current.tasks).toEqual([task]);
  await act(async () => {});
  expect(mock).toHaveBeenCalledTimes(2);
  expect(result.current.tasks.map(t => t.id)).toEqual(["previous", "next"]);
  unmount();
});

it("shows the accepted task before the next task list arrives", async () => {
  const previous = {
    id: "previous",
    research_id: "r",
    status: "succeeded",
    generation: 1,
    version: 2,
    created_at: "2026-11-10T12:00:00Z",
  } as Task;
  const queued = {
    ...previous,
    id: "new",
    status: "queued",
    version: 1,
    created_at: "2026-11-10T12:01:00Z",
  } as Task;
  mock
    .mockResolvedValueOnce([previous])
    .mockImplementation((_path, options) =>
      options ? Promise.resolve(queued) : new Promise(() => {}),
    );
  const { result, unmount } = renderHook(() => useAssistant(study));
  await act(async () => {});
  expect(result.current.tasks).toEqual([previous]);
  await act(async () => {
    await result.current.send("继续寻找");
  });
  expect(result.current.submitting).toBe(false);
  expect(result.current.tasks).toEqual([previous, queued]);
  unmount();
});

it("syncs assistant writes during a running task and once when it finishes", async () => {
  const task = {
    id: "working",
    generation: 1,
    version: 2,
    status: "running",
    created_at: "2026-10-17",
  } as Task;
  mock.mockResolvedValue([task]);
  const { result, unmount } = renderHook(() => useAssistant(study));
  await act(async () => {});
  expect(study.refresh).toHaveBeenCalledTimes(1);
  await act(async () => {
    await result.current.refresh();
  });
  // Saving a measurement need not change the enclosing assistant task's version.
  expect(study.refresh).toHaveBeenCalledTimes(2);
  mock.mockResolvedValue([{ ...task, status: "succeeded", version: 3 }]);
  await act(async () => {
    await result.current.refresh();
  });
  expect(study.refresh).toHaveBeenCalledTimes(3);
  await act(async () => {
    await result.current.refresh();
  });
  expect(study.refresh).toHaveBeenCalledTimes(3);
  unmount();
});

it("refreshes waiting shared work after its original assistant task finishes", async () => {
  mock.mockResolvedValue([
    {
      id: "original",
      status: "succeeded",
      version: 2,
      generation: 1,
      created_at: "2026-10-17",
    },
  ]);
  const current = {
    ...study,
    server: { ...study.server, delegations: [{ status: "waiting" }] },
  } as unknown as Study;
  const { result, unmount, rerender } = renderHook(
    ({ value }) => useAssistant(value),
    { initialProps: { value: current } },
  );
  await act(async () => {});
  await act(async () => {
    await result.current.refresh();
  });
  expect(study.refresh).toHaveBeenCalledTimes(2);
  rerender({
    value: { ...current, server: { ...current.server, delegations: [] } },
  });
  await act(async () => {
    await result.current.refresh();
  });
  expect(study.refresh).toHaveBeenCalledTimes(2);
  unmount();
});

it("retries an unknown network outcome with the same operation and saved input versions", async () => {
  const bodies: unknown[] = [];
  mock.mockImplementation(async (_path, options) => {
    if (!options) return [];
    bodies.push(JSON.parse(String(options.body)));
    if (bodies.length === 1) throw new Error("offline");
    return { id: "task" };
  });
  const { result, unmount } = renderHook(() => useAssistant(study));
  await act(async () => {});
  await act(async () => {
    await expect(result.current.send("检查当前样本")).rejects.toThrow(
      "offline",
    );
  });
  await act(async () => {
    await result.current.send("检查当前样本");
  });
  expect(bodies).toHaveLength(2);
  expect(bodies[0]).toEqual(bodies[1]);
  expect(bodies[0]).toMatchObject({
    kind: "assistant",
    origin: "user",
    expected_version: 2,
  });
  for (const field of [
    "include_context",
    "target",
    "semantic",
    "search_strategy",
    "recommendation_index",
  ])
    expect(bodies[0]).not.toHaveProperty(field);
  unmount();
});

it("ignores late task polls from a previously opened research", async () => {
  let delayed!: (value: unknown) => void;
  mock.mockImplementation((path) =>
    path.includes("/r/tasks")
      ? new Promise((resolve) => {
          delayed = resolve;
        })
      : Promise.resolve([]),
  );
  const { result, rerender, unmount } = renderHook(
    ({ value }) => useAssistant(value),
    { initialProps: { value: study } },
  );
  rerender({ value: { ...study, server: { ...study.server, id: "other" } } });
  await act(async () => {
    delayed([{ id: "old-task", created_at: "2026-09-28" }]);
  });
  expect(result.current.tasks).toEqual([]);
  unmount();
});

it("replies to the waiting task with its original query reference and saves first", async () => {
  const bodies: { path: string; body: Record<string, unknown> }[] = [];
  const waiting = {
    id: "waiting",
    kind: "assistant",
    status: "waiting_for_input",
    version: 4,
    created_at: "now",
  } as Task;
  mock.mockImplementation(async (path, options) => {
    if (!options) return path.endsWith("/tasks?view=workbench") ? [waiting] : waiting;
    const body = JSON.parse(String(options.body));
    bodies.push({ path, body });
    return { ...waiting, id: "graph-task", status: "queued" };
  });
  const beforeSend = vi.fn(async () => {});
  const { result, unmount } = renderHook(() => useAssistant(study, beforeSend));
  await act(async () => {});
  const discussion = { kind: "code" as const, run_id: "run", artifact_name: "sample.csv", row_indices: [50, 51] };
  await act(async () => {
    await result.current.send("请审阅这个临时视图", {
      parentTaskId: waiting.id,
      references: [discussion],
    });
  });
  expect(beforeSend).toHaveBeenCalledWith([discussion]);
  expect(bodies).toHaveLength(1);
  expect(bodies[0].path).toBe("/researches/r/tasks");
  expect(bodies[0].body).toMatchObject({
    parent_id: waiting.id,
    references: [discussion],
    question: "请审阅这个临时视图",
  });
  expect(study.updateContext).not.toHaveBeenCalledWith(
    expect.objectContaining({ family_roots: [] }),
  );
  unmount();
});

it("keeps the original result discussion in a pending start when later viewing changes", async () => {
  const bodies: Record<string, unknown>[] = [];
  mock.mockImplementation(async (_path, options) => {
    if (!options) return [];
    bodies.push(JSON.parse(String(options.body)));
    if (bodies.length === 1) throw Error("unknown");
    return { id: "graph" };
  });
  const { result, unmount } = renderHook(() => useAssistant(study));
  await act(async () => {});
  const original = {
kind:"code" as const,run_id:"original-run",artifact_name:"result.csv",row_indices:[2],
  };
  await act(async () => {
    await expect(
      result.current.send("解释原结果", { references: [original] }),
    ).rejects.toThrow();
  });
  await act(async () => {
    await expect(
      result.current.send("解释原结果", {
        references: [{ ...original, row_indices: [0] }],
      }),
    ).rejects.toThrow("当前草稿已保留");
  });
  expect(bodies).toHaveLength(1);
  expect(bodies[0].references).toEqual([original]);
  unmount();
});

it("reconciles the original request only, even after changing a viewing range with the same size", async () => {
  const bodies: Record<string, unknown>[] = [];
  mock.mockImplementation(async (_path, options) => {
    if (!options) return [];
    bodies.push(JSON.parse(String(options.body)));
    if (bodies.length === 1) throw Error("unknown");
    return { id: "received" };
  });
  const { result, unmount } = renderHook(() => useAssistant(study));
  await act(async () => {});
  const original = { kind: "code" as const, run_id: "a", artifact_name: "x.csv", row_indices: [4, 8] };
  await act(async () => {
    await expect(result.current.send("解释这两行", { viewing: original })).rejects.toThrow();
  });
  const retry = result.current.unconfirmed!;
  expect(retry.question).toBe("解释这两行");
  expect(retry.references).toEqual([original]);
  await act(async () => {
    await expect(result.current.send("解释这两行", { viewing: { ...original, row_indices: [4, 9] } }))
      .rejects.toThrow("当前草稿已保留");
  });
  expect(bodies).toHaveLength(1);
  await act(async () => { await retry.reconcile(); });
  expect(result.current.unconfirmed).toBeUndefined();
  expect(result.current.acceptedMessage?.taskId).toBe("received");
  await act(async () => { await retry.reconcile(); });
  expect(bodies).toEqual([bodies[0], bodies[0]]);
  unmount();
});

it("reconciles only the original independent question even when another draft has no parent", async () => {
  const bodies: Record<string, unknown>[] = [];
  mock.mockImplementation(async (_path, options) => {
    if (!options) return [];
    bodies.push(JSON.parse(String(options.body)));
    if (bodies.length === 1) throw Error("unknown");
    return { id: "received" };
  });
  const { result, unmount } = renderHook(() => useAssistant(study));
  const references = [{kind: "report" as const, report_id: "r40"}];
  await act(async () => {
    await expect(result.current.send("解释这份报告", {references, new_discussion:true})).rejects.toThrow("unknown");
    await expect(result.current.send("解释这份报告", {references})).rejects.toThrow("当前草稿已保留");
  });
  expect(bodies).toHaveLength(1);
  await act(async () => { await result.current.unconfirmed!.reconcile(); });
  expect(bodies[0]).toMatchObject({new_discussion:true, parent_id:null, references});
  expect(bodies).toEqual([bodies[0], bodies[0]]);
  unmount();
});

it("retries the same selected recommendation even when two choices share the text and references", async () => {
  const bodies: Record<string, unknown>[] = [];
  mock.mockImplementation(async (_path, options) => {
    if (!options) return [];
    bodies.push(JSON.parse(String(options.body)));
    if (bodies.length === 1) throw Error("unknown");
    return { id: "received" };
  });
  const { result, unmount } = renderHook(() => useAssistant(study));
  await act(async () => {});
  const parentTaskId = "recommendation-origin";
  await act(async () => {
    await expect(
      result.current.send("继续", { parentTaskId, recommendationIndex: 1 }),
    ).rejects.toThrow("unknown");
    await expect(
      result.current.send("继续", { parentTaskId, recommendationIndex: 0 }),
    ).rejects.toThrow("当前草稿已保留");
    await result.current.send("继续", { parentTaskId, recommendationIndex: 1 });
  });
  expect(bodies[0]).toMatchObject({
    question: "继续",
    parent_id: parentTaskId,
    recommendation_index: 1,
    references: [],
  });
  expect(bodies).toEqual([bodies[0], bodies[0]]);
  unmount();
});

it("confirms a timed-out send only from the original research and operation message", async () => {
  let operation = "";
  mock.mockImplementation(async (_path, options) => {
    if (!options) return [];
    operation = JSON.parse(String(options.body)).operation_id;
    throw new ApiError(500, "request timed out");
  });
  const { result, unmount } = renderHook(() => useAssistant(study));
  await act(async () => {});
  await act(async () => {
    await result.current.send("Review saved posterior").catch(() => {});
  });
  const task = { id: "late", research_id: study.server.id } as Task;
  const event = (operationId: string) => [
    {
      id: 1,
      generation: 1,
      at: "2026-11-03",
      kind: "message",
      data: {
        role: "user",
        source: "user_request",
        operation_id: operationId,
        text: "Review saved posterior",
      },
    },
  ];
  act(() => result.current.observeMessages(task, event("another-operation")));
  expect(result.current.error).toBe("request timed out");
  act(() =>
    result.current.observeMessages(
      { ...task, research_id: "other" },
      event(operation),
    ),
  );
  expect(result.current.acceptedMessage).toBeUndefined();
  act(() => result.current.observeMessages(task, event(operation)));
  expect(result.current.error).toBe("");
  expect(result.current.acceptedMessage).toMatchObject({
    operationId: operation,
    question: "Review saved posterior",
    taskId: "late",
  });
  expect(
    mock.mock.calls.filter(([, options]) => options?.method === "POST"),
  ).toHaveLength(1);
  unmount();
});

it("follows a fast action only through its actual receipt, preserving the original generation", async () => {
  const source = {
    id: "child",
    research_id: "r",
    kind: "assistant",
    status: "stopped",
    generation: 2,
    created_at: "1",
  } as Task;
  const unrelated = {
    id: "unrelated-new",
    research_id: "r",
    parent_id: "child",
    kind: "assistant",
    status: "queued",
    generation: 1,
    created_at: "3",
  } as Task;
  const linked = { ...unrelated, id: "actual-next", created_at: "2" } as Task;
  mock.mockImplementation(async (path, options) => {
    if (path.endsWith("/tasks/child")) return source;
    if (path.endsWith("/tasks?view=workbench")) return [source, unrelated, linked];
    if (path.endsWith("/actions/context")) {
      const body = JSON.parse(String(options?.body));
      return {
        questions: [],
choices:
          body.task_id === linked.id
            ? [
                {
                  origin: { task_id: source.id, generation: 1 },
                  continuation_task_id: linked.id,
                },
              ]
            : [],
        applicable: true,
      };
    }
    throw Error(path);
  });
  const { result, unmount } = renderHook(() => useAssistant(study));
  await act(async () => {});
  await act(async () => {
    expect(await result.current.followContinuation("child")).toBe(
      "actual-next",
    );
  });
  expect(result.current.followedTaskId).toBe("actual-next");
  unmount();
});

it("shows candidate measurements in the current assistant flow", () => {
  mock.mockResolvedValue([]);
  const task = {
    id: "new-variables",
    research_id: "r",
    kind: "assistant",
    status: "succeeded",
    question: "How does possession relate to hierarchy?",
    references: [],
    result: {
      candidate_groups: [
        {
          branch: {
            id: "alienability",
            concept: "Alienability",
            rationale: "Research question",
            queries: [],
          },
          status: "partial",
          gaps: [],
          candidates: [],
        },
      ],
    },
  } as unknown as Task;
  const openCandidates = vi.fn();
  const assistance = {
    tasks: [task],
    busy: false,
    error: "",
    connectionError: "",
    command: vi.fn(),
    send: vi.fn(),
  } as unknown as ReturnType<typeof useAssistant>;
  const view = render(
    <Assistant
      study={study}
      assistance={assistance}
      openCard={vi.fn()}
      openCandidates={openCandidates}
      prompt=""
      setPrompt={vi.fn()}
    />,
  );
  expect(screen.queryByText("候选测量已就绪 · 1 个概念组")).toBeNull();
  expect(screen.queryByRole("button", { name: "文献" })).toBeNull();
  expect(screen.queryByRole("button", { name: "变量" })).toBeNull();
  const discussion = screen.getByRole("region", { name: "讨论内容" });
  const currentPages = () =>
    within(discussion).getByRole("navigation", { name: "当前讨论页面" });
  const candidate = within(currentPages()).getByRole("button", {
    name: "查看候选测量",
  });
  expect(
    candidate.compareDocumentPosition(screen.getByRole("form", { name: "撰写消息" })) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  fireEvent.click(candidate);
  expect(openCandidates).toHaveBeenCalledWith(task);
  const older = {
    ...task,
    id: "older",
    question: "Earlier question",
    result: {
      candidate_groups: [
        ...(task.result!.candidate_groups ?? []),
        ...(task.result!.candidate_groups ?? []),
      ],
    },
  } as Task;
  view.rerender(
    <Assistant
      study={study}
      assistance={{ ...assistance, tasks: [older, task] }}
      openCard={vi.fn()}
      openCandidates={openCandidates}
      prompt=""
      setPrompt={vi.fn()}
      requestedTask={{ id: older.id }}
    />,
  );
  fireEvent.click(
    within(currentPages()).getByRole("button", {
      name: "查看候选测量",
    }),
  );
  expect(openCandidates).toHaveBeenLastCalledWith(older);
  expect(within(currentPages()).getAllByText("查看候选测量")).toHaveLength(1);
  view.unmount();
});

it("keeps committed source links visible after stopping and resolves the original task before opening", async () => {
  mock.mockResolvedValue([]);
  const source = {
    result_ref: "result:read",
    title: "Source reading",
    document_id: "document",
    identity: "unit:one",
    page: 4,
    release: "pinned-release",
  };
  const task = {
    id: "t",
    kind: "assistant",
    status: "stopped",
    question: "读取来源",
    references: [],
    result: null,
    partial_sources: [source],
    partial_facts: [],
  } as unknown as Task;
  const assistance = {
    tasks: [task],
    busy: false,
    error: "",
    command: vi.fn(),
    send: vi.fn(),
  } as unknown as ReturnType<typeof useAssistant>;
  mock.mockImplementation(async (path, options) => {
    if (!path.endsWith("/evidence/resolve")) return [];
    const body = JSON.parse(options!.body as string);
    return {
      version: "owned-reference-navigation-v1",
      research_id: "r",
      task_id: body.task_id,
      reference: body.reference,
      status: "resolved",
      target: {
        kind: "source",
        task_id: body.task_id,
        reference: body.reference,
        document_id: source.document_id,
        release: source.release,
        identity: source.identity,
        mode: "text",
        page: source.page,
        zoom: 1,
        offset: 0,
        scroll: 0,
      },
      return_to: body.return_to,
      value: "Saved original source",
    };
  });
  const { unmount } = render(
    <Assistant
      study={study}
      assistance={assistance}
      openCard={vi.fn()}
      prompt=""
      setPrompt={vi.fn()}
    />,
  );
  expect(screen.queryByRole("button", { name: "回答详情" })).toBeNull();
  expect(screen.queryByText("资料事实")).toBeNull();
  await act(async () => {
    fireEvent.click(
      screen.getByRole("button", { name: "第 4 页" }),
    );
  });
  expect(study.saveContinuity).toHaveBeenCalledWith(
    expect.objectContaining({
      reading: expect.objectContaining({
        task_id: "t",
        reference: source.result_ref,
        release: "pinned-release",
        page: 4,
      }),
    }),
  );
  unmount();
});

it("resolves the source supporting an individual claim at its original pinned location", async () => {
  mock.mockResolvedValue([]);
  const source = {
    result_ref: "result:source",
    title: "Sampling source",
    document_id: "doc",
    identity: "unit:body",
    page: 3,
    release: "fixed",
  };
  const task = {
    id: "t",
    kind: "assistant",
    status: "succeeded",
    question: "核查依据",
    references: [],
    result: {
      claims: [
        {
          text: "不同抽样目标需要区分。",
          basis: "source",
          evidence_refs: [source.result_ref],
          qualification: "未判定当前样本代表性。",
        },
      ],
      sources: [source],
      facts: [],
    },
  } as unknown as Task;
  const assistance = {
    tasks: [task],
    busy: false,
    error: "",
    command: vi.fn(),
    send: vi.fn(),
  } as unknown as ReturnType<typeof useAssistant>;
  mock.mockImplementation(async (path, options) => {
    if (!path.endsWith("/evidence/resolve")) return [];
    const body = JSON.parse(options!.body as string);
    return {
      version: "owned-reference-navigation-v1",
      research_id: "r",
      task_id: body.task_id,
      reference: body.reference,
      status: "resolved",
      target: {
        kind: "source",
        task_id: body.task_id,
        reference: body.reference,
        document_id: source.document_id,
        release: source.release,
        identity: source.identity,
        mode: "text",
        page: source.page,
        zoom: 1,
        offset: 0,
        scroll: 0,
      },
      return_to: body.return_to,
      value: "Saved original source",
    };
  });
  const { unmount } = render(
    <Assistant
      study={study}
      assistance={assistance}
      openCard={vi.fn()}
      prompt=""
      setPrompt={vi.fn()}
    />,
  );
  await act(async () => {
    fireEvent.click(
      screen.getAllByRole("button", { name: "第 3 页" })[0],
    );
  });
  expect(study.updateContext).toHaveBeenCalledWith(
    expect.objectContaining({
      center: "source",
      reader: expect.objectContaining({
        document_id: source.document_id,
        release: source.release,
        identity: source.identity,
        page: source.page,
      }),
    }),
  );
  expect(screen.getByText("未判定当前样本代表性。")).toBeTruthy();
  unmount();
});
it("does not apply a stale stop to a later attempt of the same task", async () => {
  const old = { id: "running", generation: 1, version: 2, status: "running", created_at: "1" } as Task;
  const resumed = { ...old, generation: 3, version: 7 };
  const writes: number[] = [];
  mock.mockImplementation(async (path, options) => {
    if (!options) return path.endsWith("/tasks?view=workbench") ? [resumed] : resumed;
    writes.push(JSON.parse(String(options.body)).expected_version);
    return { ...resumed, status: "stopped", generation: 4 };
  });
  const { result, unmount } = renderHook(() => useAssistant(study));
  await act(async () => {
    await expect(result.current.command(old, "stop")).rejects.toThrow("原讨论已变化");
  });
  expect(writes).toEqual([]);
  await act(async () => { await result.current.command(resumed, "stop"); });
  expect(writes).toEqual([7]);
  unmount();
});

it("sends several explicit objects without stopping an existing task", async () => {
  const running = { id: "active", status: "running", created_at: "now" };
  const posts: { path: string; body: Record<string, unknown> }[] = [];
  mock.mockImplementation(async (path, options) => {
    if (!options) return [running];
    posts.push({ path, body: JSON.parse(String(options.body)) });
    return { id: "next", status: "queued", created_at: "later" };
  });
  const { result, unmount } = renderHook(() => useAssistant(study));
  const references = [
{kind:"code" as const,run_id:"first"},{kind:"code" as const,run_id:"second"},
  ];
  await act(async () => {
    await result.current.send("比较这两个方案", { references });
  });
  expect(posts).toHaveLength(1);
  expect(posts[0].path).toBe("/researches/r/tasks");
  expect(posts[0].body.references).toEqual(references);
  expect(posts[0].body).not.toHaveProperty("discussion");
  unmount();
});
it("saves visible research edits before freezing a new referenced message", async () => {
  let savedVersion = 2;
  const beforeSend = vi.fn(async () => {
    savedVersion = 4;
  });
  const bodies: Record<string, unknown>[] = [];
  mock.mockImplementation(async (_path, options) => {
    if (!options) return [];
    bodies.push(JSON.parse(String(options.body)));
    return { id: "next" };
  });
  const currentStudy = {
    ...study,
    snapshot: () => ({ ...study.snapshot(), version: savedVersion }),
  } as Study;
  const { result, unmount } = renderHook(() =>
    useAssistant(currentStudy, beforeSend),
  );
  await act(async () => {
    await result.current.send("讨论这个方案", {
references:[{kind:"code",run_id:"current"}],
    });
  });
  expect(beforeSend).toHaveBeenCalledOnce();
  expect(bodies[0].expected_version).toBe(4);
  unmount();
});

it("stops the active work from the fixed composer while reading completed history", async () => {
  mock.mockResolvedValue([]);
  const history = {
    id: "finished",
    status: "succeeded",
    question: "原讨论",
    references: [],
    result: { text: "原答复" },
  } as unknown as Task;
  const running = {
    id: "running",
    status: "running",
    question: "新工作",
    references: [],
    result: null,
  } as unknown as Task;
  const command = vi.fn().mockResolvedValue(undefined);
  const view = render(
    <Assistant
      study={study}
      assistance={
        {
          tasks: [history, running],
          busy: false,
          command,
          send: vi.fn(),
        } as unknown as ReturnType<typeof useAssistant>
      }
      openCard={vi.fn()}
      prompt="未发送草稿"
      setPrompt={vi.fn()}
      requestedTask={{ id: history.id }}
    />,
  );
  expect(screen.getByText("原答复")).toBeTruthy();
  const stop = screen.getByRole("button", { name: "停止" });
  expect(stop.closest("form")?.className).toContain("assistant-compose");
  await act(async () => {
    fireEvent.click(stop);
  });
  expect(command).toHaveBeenCalledWith(running, "stop");
  expect(
    (within(view.container).getByLabelText("助手消息") as HTMLTextAreaElement)
      .value,
  ).toBe("未发送草稿");
  view.unmount();
});

it("keeps a follow-up to a waiting task unsent when saving fails", async () => {
  const beforeSend = vi.fn(async () => {
    throw Error("save failed");
  });
  const waiting = {
    id: "waiting",
    status: "waiting_for_input",
    version: 4,
  } as Task;
  mock.mockResolvedValue([]);
  const { result, unmount } = renderHook(() => useAssistant(study, beforeSend));
  await act(async () => {});
  const writesBefore = mock.mock.calls.filter(
    ([, options]) => options?.method === "POST",
  ).length;
  await act(async () => {
    await expect(
      result.current.send("原回复", { parentTaskId: waiting.id }),
    ).rejects.toThrow("save failed");
  });
  expect(beforeSend).toHaveBeenCalledTimes(1);
  expect(
    mock.mock.calls.filter(([, options]) => options?.method === "POST"),
  ).toHaveLength(writesBefore);
  unmount();
});

it.each(["follow", "independent", "default"])(
  "distinguishes an explicitly independent question from an implicit first question (%s)",
  async mode => {
    const parent = {
      id: "original-research",
      created_at: "1",
      status: "succeeded",
      kind: "assistant",
      delegation_id: "research",
    } as Task;
    let body: Record<string, unknown> | undefined;
    mock.mockImplementation(async (_path, options) => {
      if (!options) return [parent];
      body = JSON.parse(String(options.body));
      return { ...parent, id: "correction" };
    });
    const { result, unmount } = renderHook(() => useAssistant(study));
    await act(async () => {});
    await act(async () => {
      await result.current.send("Correct this term", {
        parentTaskId: mode === "follow" ? parent.id : null,
        ...(mode === "independent" && { new_discussion: true }),
      });
    });
    expect(body?.parent_id).toBe(mode === "follow" ? parent.id : null);
    expect(body?.new_discussion).toBe(mode === "independent" ? true : undefined);
    unmount();
  },
);

it("starts a follow-up on the chosen discussion even while a different task is waiting", async () => {
  const main = {
    id: "main-waiting",
    kind: "assistant",
    status: "waiting_for_input",
    version: 4,
    created_at: "1",
  } as Task;
  const original = {
    ...main,
    id: "original-finished",
    status: "succeeded",
    created_at: "0",
  } as Task;
  const writes: { path: string; body: Record<string, unknown> }[] = [];
  mock.mockImplementation(async (path, options) => {
    if (!options)
      return path.endsWith("/tasks?view=workbench")
        ? [main, original]
        : main;
    writes.push({ path, body: JSON.parse(String(options.body)) });
    return main;
  });
  const { result, unmount } = renderHook(() => useAssistant(study));
  await act(async () => {});
  await act(async () => {
    await result.current.send("只采用实际使用的定义", {
      parentTaskId: original.id,
    });
  });
  expect(writes).toHaveLength(1);
  expect(writes[0]).toMatchObject({
    path: "/researches/r/tasks",
    body: { question: "只采用实际使用的定义", parent_id: original.id },
  });
  expect(result.current.tasks.map((task) => task.id)).toEqual([
    original.id,
    main.id,
  ]);
  unmount();
});

it("follows only continuation chains belonging to the newest request", () => {
  const original = { id: "a", origin: "user", delegation_id: "d" } as Task;
  const continuation = {
    id: "b",
    origin: "host_continuation",
    delegation_id: "d",
  } as Task;
  const next = { id: "c", origin: "host_continuation", parent_id: "b" } as Task;
  expect(currentConversationTask([original, continuation, next])).toBe(next);
  const unrelated = {
    id: "x",
    origin: "host_continuation",
    delegation_id: "other",
  } as Task;
  expect(
    currentConversationTask([original, continuation, next, unrelated]),
  ).toBe(next);
  const newer = { id: "new", origin: "user" } as Task;
  expect(currentConversationTask([original, newer, continuation])).toBe(newer);
});

it("reads a final continuation by default and keeps explicit history pinned", async () => {
  mock.mockResolvedValue([]);
  const original = {
    id: "request",
    kind: "assistant",
    origin: "user",
    status: "succeeded",
    question: "原请求",
    references: [],
    delegation_id: "d",
    result: { text: "仍在审阅" },
  } as unknown as Task;
  const final = {
    ...original,
    id: "final",
    origin: "host_continuation",
    parent_id: original.id,
    result: { text: "审阅已交付" },
  } as Task;
  const assistance = {
    tasks: [original, final],
    busy: false,
    error: "",
    command: vi.fn(),
    send: vi.fn(),
  } as unknown as ReturnType<typeof useAssistant>;
  const props = {
    study,
    assistance,
    openCard: vi.fn(),
    prompt: "草稿",
    setPrompt: vi.fn(),
  };
  const view = render(<Assistant {...props} />);
  expect(screen.getByText("审阅已交付")).toBeTruthy();
  const requestedTask = { id: original.id };
  view.rerender(<Assistant {...props} requestedTask={requestedTask} />);
  expect(screen.getByText("仍在审阅")).toBeTruthy();
  const later = { ...final, id: "later", result: { text: "后续交付" } } as Task;
  view.rerender(
    <Assistant
      {...props}
      requestedTask={requestedTask}
      assistance={{ ...assistance, tasks: [original, final, later] }}
    />,
  );
  expect(screen.getByText("仍在审阅")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "返回当前讨论" }));
  expect(screen.getByText("后续交付")).toBeTruthy();
  const newer = { ...original, id: "new-question", result: { text: "另一项讨论" } } as Task;
  view.rerender(<Assistant {...props} deliveredTaskId={final.id}
    assistance={{ ...assistance, tasks: [original, newer, final] }} />);
  expect(screen.getByText("审阅已交付")).toBeTruthy();
  view.unmount();
});

it("shows the committed answer when events arrive before the task list and never duplicates it", () => {
  mock.mockResolvedValue([]);
  const task = { id: "turn", generation: 2, status: "running", origin: "user",
    question: "注释写了什么？", references: [] } as unknown as Task;
  const text = "两种语序可以见于不同的词。";
  const shared = { researchId: "r", taskId: "turn", generation: 2, retry: vi.fn(), error: false };
  function panel(current: Task, generation: number, disposition: string) {
    return <Assistant study={study} assistance={{ tasks: [current], busy: false } as ReturnType<typeof useAssistant>}
      sharedActivity={{ ...shared, events: [{ id: 10, generation, kind: "result", at: "2026-12-02T00:01:00Z",
        data: { disposition, text } }] }} openCard={vi.fn()} prompt="" setPrompt={vi.fn()} />;
  }
  const view = render(panel(task, 1, "answer"));
  expect(screen.queryByText(text)).toBeNull();
  view.rerender(panel(task, 2, "continue"));
  expect(screen.queryByText(text)).toBeNull();
  view.rerender(panel(task, 2, "answer"));
  expect(screen.getAllByText(text)).toHaveLength(1);
  expect(screen.queryByLabelText("助手工作进展")).toBeNull();
  view.rerender(panel({ ...task, status: "succeeded", result: { text } } as Task, 2, "answer"));
  expect(screen.getAllByText(text)).toHaveLength(1);
  view.unmount();
});

it("offers saved partial candidates after an empty final answer", () => {
  mock.mockResolvedValue([]);
  const task = {
    id: "discovery",
    status: "succeeded",
    origin: "user",
    question: "寻找测量",
    references: [],
    result: { candidate_groups: [] },
    partial_candidate_groups: [
      {
        branch: { id: "a", concept: "概念" },
        candidates: [],
        status: "partial",
      },
    ],
  } as unknown as Task;
  const openCandidates = vi.fn();
  const view = render(
    <Assistant
      study={study}
      assistance={
        { tasks: [task], busy: false } as ReturnType<typeof useAssistant>
      }
      openCard={vi.fn()}
      openCandidates={openCandidates}
      prompt=""
      setPrompt={vi.fn()}
    />,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "查看候选测量" }),
  );
  expect(openCandidates).toHaveBeenCalledWith(task);
  view.unmount();
});

it("opens committed products in their own discussion rounds and ignores an empty history attachment", async () => {
  mock.mockResolvedValue([]);
  const report = {kind: "report", id: "published"} as const;
  const code = {kind: "code", id: "run", artifact_name: "probability.view.json"} as const;
  const open = vi.fn();
  const send = vi.fn().mockResolvedValue(undefined);
  const task = {
    id: "done",
    research_id: "r",
    kind: "assistant",
    generation: 1,
    status: "succeeded",
    question: "报告",
    result: {text: "实际交付"},
    products: [
      {label: "正式报告", target: report},
      {label: "最终概率图", target: code},
    ],
    references: [{kind: "activity", request: {kind: "activity"}, label: ""}],
  } as unknown as Task;
  const olderReport = { kind: "report", id: "previous-release" } as const;
  const openCandidates = vi.fn(), openCoverage = vi.fn();
  const older = {
    ...task,
    id: "previous",
    question: "前一次报告",
    result: {text: "前次答复", sample_coverage: {}, candidate_groups: [{branch: {id: "b", concept: "名词格"}}]},
    products: [{ label: "历史报告", target: olderReport }],
  } as unknown as Task;
  const view = render(
    <Assistant
      study={study}
      assistance={{tasks: [older, task], busy: false, send} as unknown as ReturnType<typeof useAssistant>}
      openCard={vi.fn()}
      openCandidates={openCandidates} onOpenCoverage={openCoverage}
      onOpenDelivery={open}
      prompt="另一个问题"
      setPrompt={vi.fn()}
      references={[{kind: "activity", activity_id: null, source: null}]}
    />,
  );
  const discussion = screen.getByRole("region", { name: "讨论内容" });
  const currentPages = within(discussion).getByRole("navigation", { name: "当前讨论页面" });
  const products = within(currentPages).getByRole("list", { name: "本轮成果" });
  expect(within(discussion).queryByRole("button", { name: "历史报告" })).toBeNull();
  fireEvent.click(within(discussion).getByRole("button", { name: "查看上一轮" }));
  const previousRound = within(discussion).getByRole("region", { name: "此前讨论" });
  const previousPages = within(previousRound).getByRole("navigation", { name: "此前讨论页面" });
  expect(within(previousPages).queryByRole("button", { name: "正式报告" })).toBeNull();
  expect(within(products).queryByRole("button", { name: "历史报告" })).toBeNull();
  fireEvent.click(within(previousPages).getByRole("button", { name: "历史报告" }));
  fireEvent.click(within(products).getByRole("button", {name: "正式报告"}));
  fireEvent.click(within(products).getByRole("button", {name: "最终概率图"}));
  fireEvent.click(within(previousPages).getByRole("button", { name: "查看候选测量" }));
  fireEvent.click(within(previousPages).getByRole("button", { name: "查看共同样本图" }));
  expect(openCandidates).toHaveBeenCalledWith(older);
  expect(openCoverage).toHaveBeenCalledWith(older.id);
  expect(open.mock.calls).toEqual([[olderReport], [report], [code]]);
  expect(screen.queryByRole("button", {name: "研究记录"})).toBeNull();
  expect(within(screen.getByLabelText("消息引用")).queryByRole("button")).toBeNull();
  await act(async () => fireEvent.submit(screen.getByLabelText("助手消息").closest("form")!));
  expect(send.mock.calls[0][1].references).toEqual([]);
  view.unmount();
});

it("keeps a changing run fallback out of live links and opens its final target on completion", () => {
  mock.mockResolvedValue([]);
  const open = vi.fn();
  const target = {kind: "code", id: "last-run"} as const;
  const renderTurn = (status: Task["status"]) => <Assistant study={study} openCard={vi.fn()}
    onOpenDelivery={open} prompt="" setPrompt={vi.fn()} assistance={{tasks: [{
      id: "turn", status, generation: 1, question: "检查文件", references: [],
      products: [{label: "重算样本", target}],
    }], busy: false} as unknown as ReturnType<typeof useAssistant>} />;
  const view = render(renderTurn("running"));
  expect(within(view.container).queryByRole("navigation", {name: "当前讨论页面"})).toBeNull();
  view.rerender(renderTurn("succeeded"));
  fireEvent.click(screen.getByRole("button", {name: "查看最近一次计算结果"}));
  expect(open).toHaveBeenCalledWith(target);
});

it("opens a named table while the reply is pending and retains one link when the reply arrives", () => {
  mock.mockResolvedValue([]);
  const open = vi.fn();
  const products = Array.from({length: 5}, (_, i) => ({
    label: `比较 ${i + 1}`, artifact_category: "table", target: {kind: "code", id: "run", artifact_name: `comparison-${i + 1}`},
  }));
  const renderTurn = (status: Task["status"]) => <Assistant study={study} openCard={vi.fn()}
    onOpenDelivery={open} prompt="" setPrompt={vi.fn()} assistance={{tasks: [{
      id: "turn", status, generation: 1, question: "打开比较", references: [], products,
      result: status === "succeeded" ? {text: "比较解读已完成"} : undefined,
    }], busy: false} as unknown as ReturnType<typeof useAssistant>} />;
  const view = render(renderTurn("running"));
  const conversation = within(view.container);
  const pages = within(conversation.getByRole("navigation", {name: "当前讨论页面"}));
  expect(pages.getByText("5 张数表可查看")).toBeTruthy();
  fireEvent.click(pages.getByRole("button", {name: "比较 1"}));
  expect(open).toHaveBeenLastCalledWith(products[0].target);
  fireEvent.click(pages.getByText("其余 4 张数表"));
  fireEvent.click(pages.getByRole("button", {name: "比较 5"}));
  expect(open).toHaveBeenLastCalledWith(products[4].target);
  view.rerender(renderTurn("succeeded"));
  expect(conversation.queryByText("5 张数表可查看")).toBeNull();
  expect(conversation.getAllByRole("button", {name: "比较 1"})).toHaveLength(1);
  expect(conversation.getByText("比较解读已完成")).toBeTruthy();
  view.unmount();
});

it.each(["usage-limit", "usage-unavailable"])("keeps the composer usable even with a stale %s header", async (reason) => {
  mock.mockImplementation(async (path, init, decode) => {
    if (path === "/researches/r/tasks?view=workbench" && decode)
      return decode(new Response("[]", { headers: { "X-Grammosaic-Assistant-Paused": reason } }));
    return [];
  });
  const hook = renderHook(() => useAssistant(study));
  await act(async () => {});
  const old = { id: "prior", kind: "assistant", status: "succeeded", question: "原来的问题",
    references: [], result: { text: "已保存的回答" } } as unknown as Task;
  const view = render(<Assistant study={study} assistance={{ ...hook.result.current, tasks: [old] }}
    openCard={vi.fn()} prompt="我的草稿" setPrompt={vi.fn()} />);
  expect(screen.getByText("已保存的回答")).toBeTruthy();
  expect(screen.queryByText(/用量.*暂停/)).toBeNull();
  expect(within(view.container).getByRole("textbox", { name: "助手消息" })).toHaveProperty("disabled", false);
  view.unmount();
  hook.unmount();
});

it("wakes an idle page on submit and reads new products without waiting for a task version", async () => {
  const task = { id: "turn", generation: 1, version: 1, status: "running", created_at: "now" };
  const headersSeen: (string | null)[] = [];
  let sent = false;
  let saved = false;
  mock.mockImplementation(async (_path, init, decode) => {
    if (init?.method === "POST") {
      sent = true;
      return task;
    }
    const validator = new Headers(init?.headers).get("If-None-Match");
    headersSeen.push(validator);
    const tag = !sent ? '"empty"' : saved ? '"table"' : '"working"';
    if (validator === tag) return decode!(new Response(null, { status: 304 }));
    const products = saved ? [{ label: "语序分布" }] : [];
    return decode!(new Response(JSON.stringify(sent ? [{ ...task, products }] : []), {
      headers: { ETag: tag },
    }));
  });
  const view = renderHook(() => useAssistant(study));
  await act(async () => {});
  await act(async () => { await view.result.current.send("核对语序"); });
  expect(headersSeen).toEqual([null, null]);
  saved = true;
  await act(async () => { await vi.advanceTimersByTimeAsync(1500); });
  expect(view.result.current.tasks[0]).toMatchObject({ products: [{ label: "语序分布" }] });
  await act(async () => { await vi.advanceTimersByTimeAsync(1500); });
  expect(headersSeen).toEqual([null, null, '"working"', '"table"']);
  expect(study.refresh).toHaveBeenCalledTimes(2);
  view.unmount();
});

it("rechecks a settled run once, reconnects and then parks the idle timer", async () => {
  const headersSeen: (string | null)[] = [];
  mock.mockImplementation(async (_path, init, decode) => {
    headersSeen.push(new Headers(init?.headers).get("If-None-Match"));
    if (headersSeen.length === 2) throw new Error("offline");
    if (headersSeen.length > 3) return decode!(new Response(null, { status: 304 }));
    const done = headersSeen.length === 3;
    const task = { id: "turn", generation: 1, version: 2, status: "succeeded", created_at: "now",
      result: { disposition: "wait_background" }, products: done ? [{ label: "结果表" }] : [] };
    return decode!(new Response(JSON.stringify([task]), { headers: { ETag: done ? '"table"' : '"wait"' } }));
  });
  const view = renderHook(() => useAssistant(study));
  await act(async () => {});
  await act(async () => {
    view.result.current.productSettled();
    view.result.current.productSettled();
    await vi.advanceTimersByTimeAsync(1);
  });
  expect(headersSeen).toEqual([null, '"wait"']);
  expect(view.result.current.connectionError).toContain("重连");
  await act(async () => {
    window.dispatchEvent(new Event("online"));
    await vi.advanceTimersByTimeAsync(1);
  });
  expect(view.result.current.connectionError).toBe("");
  expect(view.result.current.tasks[0].products).toEqual([{ label: "结果表" }]);
  await act(async () => { await vi.advanceTimersByTimeAsync(9998); });
  expect(headersSeen).toHaveLength(3);
  await act(async () => { await vi.advanceTimersByTimeAsync(2); });
  expect(headersSeen).toEqual([null, '"wait"', '"wait"', '"table"']);
  view.unmount();
});

it("skips an unchanged running workspace and publishes a subsequent completion", async () => {
  let finished = false;
  const headersSeen: (string | null)[] = [];
  mock.mockImplementation(async (_path, init, decode) => {
    const validator = new Headers(init?.headers).get("If-None-Match");
    headersSeen.push(validator);
    if (validator === '"running"' && !finished)
      return decode!(new Response(null, { status: 304 }));
    const task = { id: "turn", generation: 1, version: finished ? 2 : 1,
      status: finished ? "succeeded" : "running", created_at: "2026-11-30" };
    return decode!(new Response(JSON.stringify([task]), {
      headers: { ETag: finished ? '"done"' : '"running"' },
    }));
  });
  const view = renderHook(() => useAssistant(study));
  await act(async () => {});
  await act(async () => { await vi.advanceTimersByTimeAsync(1500); });
  expect(headersSeen).toEqual([null, '"running"']);
  expect(study.refresh).toHaveBeenCalledTimes(1);
  finished = true;
  await act(async () => { await vi.advanceTimersByTimeAsync(1500); });
  expect(view.result.current.tasks[0].status).toBe("succeeded");
  expect(study.refresh).toHaveBeenCalledTimes(2);
  view.unmount();
});

it.each(["before", "during"])("recognizes another window continuing the same attempt %s submit", async (when) => {
  const previous = { id: "same", research_id: "r", generation: 2, version: 2,
    question: "查看记录", status: "interrupted", created_at: "1" } as Task;
  const completed = { ...previous, generation: 3, version: 4, status: "succeeded" } as Task;
  let current = when === "before" ? completed : previous;
  let writes = 0;
  mock.mockImplementation(async (path, options) => {
    if (path.endsWith("?view=workbench")) return [current];
    if (!options) return current;
    writes++;
    current = completed;
    throw new ApiError(409, "任务状态已变化。");
  });
  const { result, unmount } = renderHook(() => useAssistant(study));
  await act(async () => {
    await expect(result.current.command(previous, "continue")).resolves.toEqual(completed);
  });
  expect(result.current.error).toBeFalsy();
  expect(writes).toBe(when === "before" ? 0 : 1);
  current = { ...completed, question: "另一个问题" };
  await act(async () => {
    await expect(result.current.command(previous, "continue")).rejects.toThrow("原讨论已变化");
  });
  unmount();
});

it("does not restore a withdrawn discussion when its delayed command arrives", async () => {
  const original = { id: "old", generation: 1, status: "running", version: 1,
    created_at: "1", research_id: "r" } as Task;
  const revised = { ...original, id: "new", created_at: "2" };
  let items = [original];
  let done!: (value: Task) => void;
  const requestInFlight = new Promise<Task>(resolve => { done = resolve; });
  mock.mockImplementation(async (path, options) => {
    if (path.endsWith("?view=workbench")) return items;
    if (!options) return original;
    return requestInFlight;
  });
  const { result, unmount } = renderHook(() => useAssistant(study));
  await act(async () => {});
  let pending!: Promise<Task>;
  await act(async () => { pending = result.current.command(original, "stop"); });
  items = [revised];
  await act(async () => { await result.current.refresh(); });
  mock.mockImplementation(async () => { throw new Error("暂时离线"); });
  await act(async () => {
    done({ ...original, generation: 2, status: "stopped" });
    await pending;
  });
  expect(result.current.tasks.map(t => t.id)).toEqual(["new"]);
  unmount();
});
