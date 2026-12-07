// @vitest-environment jsdom
import {
  act,
  cleanup,
  render,
  renderHook,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  AssistantActivity,
  AssistantMessages,
  AssistantWebSources,
  assistantPhase,
  interimActivityEvents,
  useAssistantEvents,
} from "./AssistantActivity";
import { Assistant } from "./Assistant";
import type { Event, Task } from "./taskState";
import type { Study } from "../../shared/study";
import type { Assistance } from "./useAssistant";
import { request } from "../../shared/api/client";

vi.mock("../../shared/api/client", async () => ({
  ...(await vi.importActual<typeof import("../../shared/api/client")>(
    "../../shared/api/client",
  )),
  request: vi.fn(),
}));
vi.mock("./useResearchActions", () => ({
  useResearchActions: () => ({ busy: false }),
}));
const mock = vi.mocked(request);
const task = {
  id: "task",
  kind: "assistant",
  research_id: "research",
  generation: 1,
  status: "running",
  question: "先核查测量，再研究",
  references: [],
} as unknown as Task;
function event(
  id: number,
  kind: string,
  data: Record<string, unknown> = {},
  generation = 1,
): Event {
  return {
    id,
    generation,
    kind,
    at: `2026-10-24T10:00:${String(id % 60).padStart(2, "0")}Z`,
    data,
  };
}
function activity(events: Event[], status: Task["status"] = "running") {
  return (
    <AssistantActivity
      task={{ ...task, status }}
      events={events}
      error={false}
      names={{ variables: { "db:1": "语序类型" } }}
    />
  );
}
beforeEach(() => {
  vi.useFakeTimers();
  mock.mockReset();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

it("clears the recovered question warning while keeping unrelated failed questions visible", () => {
  const ask = (id: number, question: string, status: string) => [
    event(id, "tool_started", { tool: "research.ask", arguments: { question, operation_id: String(id) } }),
    event(id + 1, "tool_completed", { tool: "research.ask", status }),
  ];
  const failed = ask(1, "请选择研究范围", "error");
  const recovered = [...failed, ...ask(3, "请选择研究范围", "ok")];
  const view = render(activity(failed, "waiting_for_input"));
  expect(screen.getByLabelText("需留意的操作").textContent).toContain("失败");
  view.rerender(activity(recovered, "waiting_for_input"));
  expect(screen.queryByLabelText("需留意的操作")).toBeNull();
  view.rerender(activity([...ask(0, "要比较哪些社会？", "error"), ...recovered], "waiting_for_input"));
  expect(screen.getByLabelText("需留意的操作").textContent).toContain("失败");
});

it("shows grounded activity labels for web search, limited reads and unavailable pages", () => {
  const search = event(1, "tool_started", { tool: "web.search" });
  const evidence = event(2, "model_completed", {
    web_sources: [{ url: "https://wals.info/", title: "WALS Online", scope: "search_snippet" }],
  });
  expect(assistantPhase(task, [search]).label).toBe("正在查找公开网页");
  expect(assistantPhase(task, [search, evidence]).label).toBe("已保存网页来源");
  const fetch = event(3, "tool_completed", {
    tool: "web.fetch",
    status: "ok",
    web_sources: [{ url: "https://example.net/", title: "Example", scope: "title_only" }],
  });
  expect(assistantPhase(task, [fetch]).label).toBe("网页仅返回标题");
  const failure = event(4, "tool_completed", {
    tool: "web.fetch",
    status: "error",
    error: { code: "page_unavailable" },
  });
  expect(assistantPhase(task, [fetch, failure]).label).toBe("网页链接已失效，助手正在处理");
});

it("shows saved source links for stopped history and distinguishes limited reading scopes", () => {
  render(
    <AssistantWebSources events={[
      event(1, "model_completed", {
        web_sources: [
          { url: "https://wals.info/", title: "WALS Online", scope: "search_snippet" },
          { url: "javascript:alert(1)", title: "Skip", scope: "search_snippet" },
        ],
      }),
      event(2, "tool_completed", {
        tool: "web.fetch",
        status: "ok",
        web_sources: [{ url: "https://wals.info/", title: "WALS Online", scope: "title_only" }],
      }),
      event(3, "tool_completed", { tool: "web.fetch", status: "error" }),
      event(4, "stopped", {}, 2),
    ]} />,
  );
  expect(screen.getByText("已保存的网页来源（2 条记录）")).toBeTruthy();
  expect(screen.getByText("仅返回标题 1 次 · 未取回网页 1 次")).toBeTruthy();
  expect(screen.getByText("· 搜索结果")).toBeTruthy();
  expect(screen.getByText("· 仅返回标题")).toBeTruthy();
  expect(screen.getAllByText("WALS Online")).toHaveLength(2);
  expect(screen.queryByText("Skip")).toBeNull();
});

it("shows visible explanations in the running Assistant body and deduplicates the final answer", async () => {
  const events = [
    event(1, "model_started", { response: { reasoning: "hidden reasoning" } }),
    event(2, "model_completed", {
      messages: ["我先核查各数据库的定义。"],
      response: { output: "private context" },
    }),
    event(3, "tool_started", {
      tool: "variables.read",
      arguments: { ids: ["db:1"] },
    }),
  ];
  mock.mockImplementation(
    async (url) =>
      (String(url).includes("/events?") ? events : { state: "ready" }) as never,
  );
  const study = {
    server: { id: "research", materials: [], products: [] },
    draft: {},
    context: {},
    refresh: vi.fn(),
  } as unknown as Study;
  const props = {
    study,
    assistance: { tasks: [task], busy: false } as Assistance,
    openCard: vi.fn(),
    prompt: "",
    setPrompt: vi.fn(),
    variableNames: { "db:1": "语序类型" },
  };
  const view = render(<Assistant {...props} />);
  await act(async () => {});
  const body = view.container.querySelector(".assistant-output")!;
  expect(
    within(body as HTMLElement).getByText("我先核查各数据库的定义。"),
  ).toBeTruthy();
  expect(screen.getByRole("status").textContent).toContain(
    "核查测量定义 · 语序类型",
  );
  expect(view.container.textContent).not.toContain("hidden reasoning");
  expect(view.container.textContent).not.toContain("private context");
  view.rerender(
    <Assistant
      {...props}
      assistance={{
        ...props.assistance,
        tasks: [
          {
            ...task,
            status: "succeeded",
            result: {
              text: "我先核查各数据库的定义。\n\n核查后发现定义不同。",
              fit_executed: false,
            },
          },
        ],
      }}
    />,
  );
  await act(async () => {});
  expect(screen.getAllByText("我先核查各数据库的定义。")).toHaveLength(1);
  expect(screen.getByText("核查后发现定义不同。")).toBeTruthy();
  expect(view.container.querySelector("[data-active]")).toBeNull();
  expect(screen.queryByLabelText("助手工作进展")).toBeNull();
});

it("reuses main workspace activity for the same task and reads separately when opening historical work", async () => {
  const history = { ...task, id: "historical", status: "succeeded" } as Task;
  mock.mockImplementation(
    async (url) =>
      (String(url).includes("/events?") ? [] : { state: "ready" }) as never,
  );
  const study = {
    server: { id: "research", materials: [], products: [] },
    draft: {},
    context: {},
    refresh: vi.fn(),
  } as unknown as Study;
  const props = {
    study,
    assistance: { tasks: [history, task], busy: false } as Assistance,
    openCard: vi.fn(),
    prompt: "",
    setPrompt: vi.fn(),
    workStatusManaged: true,
    sharedActivity: {
      researchId: "research",
      taskId: task.id,
      generation: task.generation,
      events: [
        event(1, "model_completed", {
          messages: ["主工作区已经收到这条说明。"],
        }),
        event(2, "tool_started", { tool: "research.files" }),
      ],
      error: false,
      retry: vi.fn(),
    },
  };
  const view = render(<Assistant {...props} />);
  await act(async () => {});
  expect(screen.getByText("主工作区已经收到这条说明。")).toBeTruthy();
  const progress = screen.getByLabelText("助手工作进展");
  expect(progress.previousElementSibling?.querySelector(".user-question")).toBeTruthy();
  expect(progress.closest(".assistant-output")).toBeTruthy();
  expect(screen.getByRole("status").textContent).toContain("读取研究者上传的资料");
  expect(
    mock.mock.calls.filter(([url]) => String(url).includes("/events?")),
  ).toHaveLength(0);
  view.rerender(<Assistant {...props} requestedTask={{ id: history.id }} />);
  await act(async () => {});
  expect(
    mock.mock.calls.filter(([url]) =>
      String(url).includes("/historical/events?"),
    ),
  ).toHaveLength(1);
});

it("keeps chronological message order and ignores malformed or repeated text", () => {
  const view = render(
    <AssistantMessages
      events={[
        event(1, "model_completed", { messages: ["第一步说明", null, ""] }),
        event(2, "model_completed", { messages: ["第二步说明", "第一步说明"] }),
        event(3, "model_completed", { messages: "not-an-array" }),
        event(4, "model_failed", { messages: ["不应显示"] }),
      ]}
    />,
  );
  expect(view.container.textContent!.indexOf("第一步说明")).toBeLessThan(
    view.container.textContent!.indexOf("第二步说明"),
  );
  expect(screen.getAllByText("第一步说明")).toHaveLength(1);
  expect(screen.queryByText("不应显示")).toBeNull();
});

it("distinguishes tool starts, completion and failure without leaking IDs, arguments or code", () => {
  const started = event(1, "tool_started", {
    tool: "code.execute",
    arguments: {
      title: "核查缺失分布",
      code: "print(secret)",
      analysis_id: "private-id",
    },
  });
  const view = render(activity([started]));
  expect(screen.getByRole("status").textContent).toContain(
    "运行分析 · 核查缺失分布",
  );
  expect(screen.queryByLabelText("需留意的操作")).toBeNull();
  expect(view.container.textContent).not.toMatch(/private-id|print\(secret\)/);
  const completed = event(2, "tool_completed", {
    tool: "code.execute",
    status: "ok",
  });
  view.rerender(activity([started, completed]));
  expect(screen.queryByLabelText("需留意的操作")).toBeNull();
  expect(screen.getByRole("status").textContent).toContain("正在整理研究资料");
  expect(view.container.querySelector("details")).toBeNull();
  expect(view.container.textContent).not.toContain("分析成功");
  const failed = event(3, "tool_started", {
    tool: "variables.read",
    arguments: { ids: ["db:1"], name: "550e8400-e29b-41d4-a716-446655440000" },
  });
  view.rerender(
    activity([
      started,
      completed,
      failed,
      event(4, "tool_completed", {
        tool: "variables.read",
        status: "error",
        error: { code: "invalid_reference", message: "private error" },
      }),
    ]),
  );
  expect(screen.getByRole("status").textContent).toContain("助手正在检查操作反馈");
  expect(screen.queryByLabelText("需留意的操作")).toBeNull();
  expect(view.container.textContent).not.toMatch(/550e8400|private error/);
});

it("keeps a recoverable tool input error in the running turn", () => {
  render(activity([event(1, "tool_completed", {
    tool: "data.connections", status: "error", error: {code: "invalid_input"},
  })]));
  expect(screen.getByRole("status").textContent).toContain("操作参数有误，助手正在处理");
  expect(screen.queryByLabelText("需留意的操作")).toBeNull();
});
it("groups repeated useful work and omits successful bookkeeping from the operation list", () => {
  render(
    activity([
      event(1, "tool_started", { tool: "workspace.read" }),
      event(2, "tool_completed", { tool: "workspace.read", status: "ok" }),
      event(3, "tool_started", { tool: "variables.read" }),
      event(4, "tool_completed", { tool: "variables.read", status: "ok" }),
      event(5, "tool_started", { tool: "variables.read" }),
      event(6, "tool_completed", { tool: "variables.read", status: "ok" }),
    ]),
  );
  expect(screen.queryByLabelText("需留意的操作")).toBeNull();
  expect(screen.queryByText(/本轮操作/)).toBeNull();
  expect(screen.queryByText(/核查测量定义 · 2 次/)).toBeNull();
});

it.each([
  "stopped",
  "failed",
  "interrupted",
  "succeeded",
  "stale",
  "waiting_for_input",
] as const)("does not keep a running indicator for %s", (status) => {
  const view = render(
    activity([event(1, "tool_started", { tool: "code.execute" })], status),
  );
  expect(view.container.querySelector("[data-active]")).toBeNull();
  expect(
    within(screen.getByLabelText("需留意的操作")).getByText(
      "未确认完成 · 运行分析",
    ),
  ).toBeTruthy();
  expect(screen.getByRole("status").textContent).not.toContain(
    "正在整理研究资料",
  );
});

it("shows model failure without a pulsing working indicator", () => {
  const view = render(
    activity([
      event(1, "model_started"),
      event(2, "model_failed", { code: "provider_error" }),
    ]),
  );
  expect(screen.getByRole("status").textContent).toContain("模型请求失败");
  expect(view.container.querySelector("[data-active]")).toBeNull();
});

it("shows the real surrogate and code phases and clears a completed stage", () => {
  const events = [
    event(1, "model_started", { source: "surrogate" }),
    event(2, "model_completed", { messages: ["旧阶段的说明"] }),
    event(3, "progress", { disposition: "continue", text: "旧阶段已交付" }),
    event(4, "code_work", { status: "running" }),
    event(5, "result", { disposition: "wait_background", report_review_wait: {} }),
  ];
  expect(assistantPhase(task, events.slice(0, 1)).label).toBe("助手正在工作");
  expect(assistantPhase(task, events.slice(0, 4)).label).toBe("正在执行代码");
  expect(interimActivityEvents(task, events.slice(0, 4))).toEqual([events[3]]);
  expect(assistantPhase(task, events)).toMatchObject({
    label: "报告草稿已保存，等待独立审阅",
    active: false,
  });
  expect(interimActivityEvents(task, events)).toEqual([]);
});

it("drains all pages even for a finished task, deduplicates IDs, then stops polling", async () => {
  const first = Array.from({ length: 100 }, (_, index) =>
    event(index + 1, "progress"),
  );
  mock
    .mockResolvedValueOnce(first)
    .mockResolvedValueOnce([
      first[99],
      event(101, "model_completed", { messages: ["保存的中间说明"] }),
    ]);
  const { result } = renderHook(() =>
    useAssistantEvents("research", { ...task, status: "succeeded" }),
  );
  await act(async () => {});
  expect(mock.mock.calls.map(([url]) => url)).toEqual([
    "/researches/research/tasks/task/events?after=0",
    "/researches/research/tasks/task/events?after=100",
  ]);
  expect(result.current.events).toHaveLength(101);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(5000);
  });
  expect(mock).toHaveBeenCalledTimes(2);
});

it("uses the largest received ID as cursor and only retains the current generation", async () => {
  mock
    .mockResolvedValueOnce([
      event(5, "progress", {}, 0),
      event(3, "model_completed", { messages: ["当前说明"] }),
      event(2, "progress"),
      event(3, "model_completed", { messages: ["当前说明"] }),
    ])
    .mockResolvedValue([]);
  const { result } = renderHook(() => useAssistantEvents("research", task));
  await act(async () => {});
  expect(result.current.events.map((value) => value.id)).toEqual([2, 3]);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1500);
  });
  expect(mock.mock.calls[1][0]).toBe(
    "/researches/research/tasks/task/events?after=5",
  );
});

it.each(["research", "task", "generation"] as const)(
  "clears events on %s change and ignores the old request",
  async (change) => {
    let resolveOld!: (events: Event[]) => void;
    mock.mockImplementationOnce(
      () =>
        new Promise<Event[]>((resolve) => {
          resolveOld = resolve;
        }),
    );
    mock.mockResolvedValueOnce([
      event(
        2,
        "model_completed",
        { messages: ["当前任务"] },
        change === "generation" ? 2 : 1,
      ),
    ]);
    const { result, rerender } = renderHook(
      ({ research, value }) => useAssistantEvents(research, value),
      { initialProps: { research: "research", value: task } },
    );
    const signal = mock.mock.calls[0][1]?.signal;
    rerender({
      research: change === "research" ? "next-research" : "research",
      value: {
        ...task,
        id: change === "task" ? "next-task" : "task",
        generation: change === "generation" ? 2 : 1,
      },
    });
    expect(result.current.events).toEqual([]);
    expect(signal?.aborted).toBe(true);
    await act(async () => {});
    await act(async () => {
      resolveOld([event(9, "model_completed", { messages: ["旧任务"] })]);
    });
    expect(result.current.events.map((value) => value.data.messages)).toEqual([
      ["当前任务"],
    ]);
  },
);

it("refreshes terminal events after a running status and leaves no further polling", async () => {
  mock
    .mockResolvedValueOnce([event(1, "model_started")])
    .mockResolvedValueOnce([
      event(1, "model_started"),
      event(2, "model_completed", { messages: ["最后的说明"] }),
    ]);
  const { result, rerender } = renderHook(
    ({ value }) => useAssistantEvents("research", value),
    { initialProps: { value: task } },
  );
  await act(async () => {});
  rerender({ value: { ...task, status: "succeeded" } });
  await act(async () => {});
  expect(result.current.events.at(-1)?.id).toBe(2);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(6000);
  });
  expect(mock).toHaveBeenCalledTimes(2);
});

it("keeps received messages on a polling failure and reports stale progress", async () => {
  mock
    .mockResolvedValueOnce([
      event(1, "model_completed", { messages: ["已收到的说明"] }),
    ])
    .mockRejectedValueOnce(Error("offline"));
  const { result } = renderHook(() => useAssistantEvents("research", task));
  await act(async () => {});
  const lastUpdatedAt = result.current.lastUpdatedAt;
  expect(lastUpdatedAt).toBeTruthy();
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1500);
  });
  expect(result.current.events).toHaveLength(1);
  expect(result.current.error).toBe(true);
  expect(result.current.lastUpdatedAt).toBe(lastUpdatedAt);
  const view = render(
    <AssistantActivity
      task={task}
      events={result.current.events}
      error={result.current.error}
    />,
  );
  expect(screen.getByRole("alert").textContent).toContain(
    "暂时无法读取工作进展",
  );
  expect(view.container.querySelector("[data-active]")).toBeNull();
});

it.each(["failed", "stopped", "cancelled"])(
  "shows code execution %s separately from a successful tool response",
  (status) => {
    const view = render(
      activity([
        event(1, "tool_started", {
          tool: "code.execute",
          arguments: { title: "原调用标题" },
        }),
        event(2, "tool_completed", {
          tool: "code.execute",
          status: "ok",
          execution: {
            status,
            title: "核查语言样本",
            error: "Traceback internal-file.py secret",
          },
        }),
      ]),
    );
    expect(screen.getByRole("status").textContent).toContain(
      "助手正在检查代码执行问题",
    );
    expect(screen.queryByLabelText("需留意的操作")).toBeNull();
    expect(view.container.textContent).not.toMatch(
      /Traceback|secret|分析成功|已完成/,
    );
  },
);

it("tracks recovery across a receipt, a model turn and an actual new execution", () => {
  const steps = [event(1, "code_work", {status: "failed"}),
    event(2, "tool_completed", {tool: "code.execute", status: "ok"}),
    event(3, "model_started", {})];
  const view = render(activity(steps));
  expect(screen.getByRole("status").textContent).toContain("正在检查代码执行问题");
  steps.push(event(4, "tool_started", {tool: "code.execute"}));
  view.rerender(activity(steps));
  expect(screen.getByRole("status").textContent).toContain("正在再次执行代码");
  steps.push(event(5, "code_work", {status: "succeeded"}), event(6, "model_started", {}));
  view.rerender(activity(steps));
  expect(screen.getByRole("status").textContent).toContain("助手正在工作");
});

it("retains already received explanations if the terminal refresh fails", async () => {
  mock
    .mockResolvedValueOnce([
      event(1, "model_completed", { messages: ["已经展示的工作说明"] }),
    ])
    .mockRejectedValueOnce(Error("offline"));
  const { result, rerender } = renderHook(
    ({ value }) => useAssistantEvents("research", value),
    { initialProps: { value: task } },
  );
  await act(async () => {});
  rerender({ value: { ...task, status: "failed" } });
  await act(async () => {});
  expect(result.current.events[0].data.messages).toEqual([
    "已经展示的工作说明",
  ]);
  expect(result.current.error).toBe(true);
});

it("allows a finished task's failed event read to be retried without restarting the task", async () => {
  mock
    .mockRejectedValueOnce(Error("offline"))
    .mockResolvedValueOnce([
      event(1, "model_completed", { messages: ["恢复读取的说明"] }),
    ]);
  const { result } = renderHook(() =>
    useAssistantEvents("research", { ...task, status: "succeeded" }),
  );
  await act(async () => {});
  expect(result.current.error).toBe(true);
  await act(async () => {
    result.current.retry();
  });
  expect(result.current.error).toBe(false);
  expect(result.current.events[0].data.messages).toEqual(["恢复读取的说明"]);
  expect(
    mock.mock.calls.every(([, init]) => !init?.method || init.method === "GET"),
  ).toBe(true);
});

it("preserves already visible work immediately when stop increments the task generation", async () => {
  const saved = [
    event(1, "model_completed", { messages: ["先核查定义，尚未运行分析。"] }),
    event(2, "tool_started", { tool: "variables.read" }),
    event(3, "tool_completed", { tool: "variables.read", status: "ok" }),
  ];
  let resolveStopped!: (events: Event[]) => void;
  mock.mockResolvedValueOnce(saved).mockImplementationOnce(
    () =>
      new Promise<Event[]>((resolve) => {
        resolveStopped = resolve;
      }),
  );
  const { result, rerender } = renderHook(
    ({ value }) => useAssistantEvents("research", value),
    { initialProps: { value: task } },
  );
  await act(async () => {});
  rerender({ value: { ...task, status: "stopped", generation: 2 } });
  expect(result.current.events).toEqual(saved);
  await act(async () => {
    resolveStopped([
      ...saved,
      event(4, "stopped", { reason: "research_action" }, 2),
      event(5, "late_model_completed", { messages: ["停止后的迟到答复"] }),
    ]);
  });
  expect(result.current.events.map((item) => item.id)).toEqual([1, 2, 3, 4]);
  const view = render(
    <>
      <AssistantActivity
        task={{ ...task, status: "stopped", generation: 2 }}
        events={result.current.events}
        error={false}
      />
      <AssistantMessages events={result.current.events} />
    </>,
  );
  expect(screen.getByRole("status").textContent).toContain("已停止");
  expect(screen.getByText("先核查定义，尚未运行分析。")).toBeTruthy();
  expect(screen.queryByText("停止后的迟到答复")).toBeNull();
  expect(screen.queryByText("已完成 · 核查测量定义")).toBeNull();
  expect(view.container.querySelector("[data-active]")).toBeNull();
  expect(mock.mock.calls[1][0]).toBe(
    "/researches/research/tasks/task/events?after=0",
  );
});

it("reopens a stopped task's normal prior-generation work while excluding future and late events", async () => {
  mock.mockResolvedValue([
    event(1, "model_completed", { messages: ["正常的旧代说明"] }),
    event(2, "tool_started", { tool: "code.execute" }),
    event(3, "stopped", { reason: "research_action" }, 2),
    event(4, "late_model_completed", { messages: ["迟到说明"] }),
    event(5, "model_completed", { messages: ["未来代说明"] }, 3),
  ]);
  const { result } = renderHook(() =>
    useAssistantEvents("research", {
      ...task,
      status: "stopped",
      generation: 2,
    }),
  );
  await act(async () => {});
  expect(result.current.events.map((item) => item.id)).toEqual([1, 2, 3]);
  const view = render(
    <>
      <AssistantActivity
        task={{ ...task, status: "stopped", generation: 2 }}
        events={result.current.events}
        error={false}
      />
      <AssistantMessages events={result.current.events} />
    </>,
  );
  expect(screen.getByText("正常的旧代说明")).toBeTruthy();
  expect(screen.queryByText("迟到说明")).toBeNull();
  expect(screen.queryByText("未来代说明")).toBeNull();
  expect(
    within(screen.getByLabelText("需留意的操作")).getByText(
      "未确认完成 · 运行分析",
    ),
  ).toBeTruthy();
  expect(view.container.querySelector("[data-active]")).toBeNull();
});

it("clears stopped history on a new running generation and never pairs tools across generations", async () => {
  mock
    .mockResolvedValueOnce([
      event(1, "model_completed", { messages: ["停止历史"] }),
    ])
    .mockResolvedValueOnce([
      event(1, "model_completed", { messages: ["停止历史"] }),
      event(4, "model_started", {}, 3),
    ]);
  const { result, rerender } = renderHook(
    ({ value }) => useAssistantEvents("research", value),
    {
      initialProps: {
        value: { ...task, status: "stopped", generation: 2 } as Task,
      },
    },
  );
  await act(async () => {});
  rerender({ value: { ...task, status: "running", generation: 3 } });
  expect(result.current.events).toEqual([]);
  await act(async () => {});
  expect(result.current.events.map((item) => item.id)).toEqual([4]);
  render(
    activity(
      [
        event(1, "tool_started", { tool: "variables.read" }),
        event(2, "tool_completed", { tool: "variables.read", status: "ok" }, 2),
      ],
      "stopped",
    ),
  );
  const recent = screen.getByLabelText("需留意的操作");
  expect(within(recent).getByText("未确认完成 · 核查测量定义")).toBeTruthy();
  expect(within(recent).queryByText("已完成 · 核查测量定义")).toBeNull();
  expect(screen.queryByText("已完成 · 核查测量定义")).toBeNull();
});

it.each(["research", "task"] as const)(
  "does not retain stopped history after switching %s",
  async (change) => {
    mock
      .mockResolvedValueOnce([
        event(1, "model_completed", { messages: ["原停止任务的说明"] }),
      ])
      .mockResolvedValueOnce([
        event(2, "model_completed", { messages: ["另一停止任务的说明"] }),
      ]);
    const { result, rerender } = renderHook(
      ({ research, value }) => useAssistantEvents(research, value),
      {
        initialProps: {
          research: "research",
          value: { ...task, status: "stopped", generation: 2 } as Task,
        },
      },
    );
    await act(async () => {});
    rerender({
      research: change === "research" ? "other-research" : "research",
      value: {
        ...task,
        id: change === "task" ? "other-task" : task.id,
        status: "stopped",
        generation: 2,
      },
    });
    expect(result.current.events).toEqual([]);
    await act(async () => {});
    expect(result.current.events.map((item) => item.data.messages)).toEqual([
      ["另一停止任务的说明"],
    ]);
  },
);

it("keeps a ready figure visible while the author prepares the next response", () => {
  const events = [event(1, "tool_completed", { tool: "chart.save", status: "ok" }),
    event(2, "model_started")];
  expect(assistantPhase(task, events).label).toBe("研究图已就绪，助手正在整理回复");
  expect(assistantPhase({...task, generation: 2}, [...events, event(3, "model_started", {}, 2)]).label)
    .toBe("助手正在工作");
});
