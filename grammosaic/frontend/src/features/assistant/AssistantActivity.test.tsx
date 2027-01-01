// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  AssistantActivity,
  AssistantMessages,
  StageReplies,
  AssistantWebSources,
  assistantPhase,
  AssistantOperationHistory,
  interimActivityEvents,
  savedWorkOnFailure,
  useAssistantEvents,
} from "./AssistantActivity";
import { Assistant } from "./Assistant";
import { AssistantPageLinks } from "./AssistantPageLinks";
import { pairedReadings } from "./pairedReadings";
import { ReplyReading } from "./ReplyReading";
import { ResearchMarkdown } from "./ResearchMarkdown";
import type { Event, Task } from "./taskState";
import type { Study } from "../../shared/study";
import { useAssistant, type Assistance } from "./useAssistant";
import { ApiError, request } from "../../shared/api/client";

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

it("keeps the opening deliverable beside live work only for its own running generation", () => {
  const text = "你会看到两组语言的比例和可比较的样本。";
  const intent = event(2, "work_intent", { text });
  const running = [intent, event(3, "tool_started", { tool: "variables.semantic" })];
  const view = render(activity(running));
  expect(within(screen.getByLabelText("助手工作进展")).getByText(text)).toBeTruthy();
  view.rerender(activity([
    ...running, event(4, "model_started"),
    event(5, "work_intent", { scope: "step", text }),
    event(6, "work_intent", { scope: "step", text: "旧任务的查证目的。" }, 0),
  ]));
  expect(screen.getAllByText(text)).toHaveLength(1);
  expect(screen.getByRole("note").textContent).toBe(text);
  view.rerender(activity([event(2, "work_intent", { text }, 0)]));
  expect(screen.queryByText(text)).toBeNull();
  for (const status of ["succeeded", "failed", "waiting_for_input"] as const) {
    view.rerender(activity(running, status));
    expect(screen.queryByText(text)).toBeNull();
  }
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
  const search = event(1, "model_progress", { state: "web_active" });
  const evidence = event(2, "model_completed", {
    web_sources: [{ url: "https://wals.info/", title: "WALS Online", scope: "search_snippet" }],
  });
  expect(assistantPhase(task, [search]).label).toBe("正在查阅公开网页");
  expect(assistantPhase(task, [search, evidence]).label).toBe("已记录网页线索");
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
  expect(assistantPhase(task, [fetch, failure]).label).toBe("暂时无法取得网页，助手正在处理");
});

it("opens the counted population before a stage and uses the current step's own reason", () => {
  const open = vi.fn();
  const sample = {
    sample_ref: "sample:frozen", unit: "language_society_pair", count: 176,
    language_count: 162, society_count: 176,
  };
  const read = event(3, "tool_completed", {
    tool: "data.connections", status: "ok", common_sample: sample,
  });
  const events = [
    event(1, "work_intent", { text: "我会列出配对并比较村镇规模。" }),
    event(2, "tool_started", { tool: "data.connections", arguments: { kind: "coverage" } }),
    read,
    event(4, "work_intent", { scope: "step", text: "要核查同一语言条目在表中出现了几次。" }),
    event(5, "model_progress", { state: "responding" }),
  ];
  const work = (history: Event[]) => (
    <AssistantActivity task={task} events={history} error={false} onOpenProduct={open} />
  );
  const view = render(work(events.slice(0, 2)));
  expect(screen.getByRole("status").textContent).toContain("核查哪些记录可以共同使用");
  expect(screen.queryByRole("button", { name: /查看样本/ })).toBeNull();
  view.rerender(work(events));
  expect(screen.getByRole("note").textContent).toBe("要核查同一语言条目在表中出现了几次。");
  expect(screen.queryByText(/我会列出/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /176 项配对，涉及 176 个社会、162 个语言条目/ }));
  expect(open).toHaveBeenCalledWith({ kind: "common_sample", id: "sample:frozen" });
  expect(mock).not.toHaveBeenCalled();
  view.rerender(work([...events, event(6, "progress", { disposition: "continue", text: "目前能确认配对数。" })]));
  expect(screen.queryByText(/出现了几次/)).toBeNull();
  expect(screen.queryByRole("button", { name: /查看样本/ })).toBeNull();
});

it("keeps mixed levels and scoped populations distinct from a wider pairing read", () => {
  const sample = {
    sample_ref: "sample:two", unit: "language_society_pair", count: 3, language_count: 2,
    language_object_levels: { language: 1, dialect: 1 }, society_count: 3,
  };
  const read = (extra = {}) => event(2, "tool_completed", {
    tool: "exploration.sample", status: "ok", common_sample: { ...sample, ...extra },
  });
  const view = render(activity([read()]));
  expect(screen.getByText(/3 项配对，涉及 3 个社会、2 个语言侧对象（语言 1、方言 1）/)).toBeTruthy();
  for (const events of [
    [read(), read({ match_filter: "exact_glottocode" })],
    [read({ selected_cell: { row: 3 } })],
    [{ ...read(), generation: 0 }],
    [event(3, "tool_completed", { status: "error", common_sample: sample })],
    [event(4, "tool_completed", { status: "ok", tool: "exploration.pairing", matched_societies: 934 })],
    [read(), event(5, "stopped")],
  ]) {
    view.rerender(activity(events));
    expect(screen.queryByText(/项配对|934/)).toBeNull();
  }
});

it("marks only the earlier answer revised in this attempt and preserves the original wording", () => {
  const first = event(4, "progress", { disposition: "continue", text: "样本内较多。" });
  const other = event(5, "progress", { disposition: "continue", text: "同时核对了社会记录。" });
  const revision = { event_id: 4, reason: "合并重复观察后，差异方向改变。" };
  const later = event(6, "progress", { disposition: "continue", text: "样本内较少。", stage_revision: revision });
  const view = render(<StageReplies task={task} events={[first, other, later]} />);
  expect(screen.getByText("阶段答复 1（后续已修订）")).toBeTruthy();
  expect(screen.getByText("阶段答复 2")).toBeTruthy();
  expect(screen.getByText("阶段答复 3")).toBeTruthy();
  const note = screen.getByText(revision.reason);
  expect(within(note.closest("details")!).getByText("样本内较多。")).toBeTruthy();
  const done = event(7, "result", { disposition: "deliver", stage_revision: revision });
  view.rerender(<StageReplies task={{ ...task, status: "succeeded" }} events={[first, done]}
    finalText="原话是样本内较多。重新计数后，这一判断需要修订。" />);
  expect(screen.getByText("阶段答复（后续已修订）")).toBeTruthy();
  expect(screen.getByText(revision.reason)).toBeTruthy();
  view.rerender(<StageReplies task={task} events={[first, { ...done, generation: 0 }]} />);
  expect(screen.queryByText(/后续已修订/)).toBeNull();
});

it("uses confirmed model and research operations for current progress", () => {
  vi.setSystemTime(new Date(event(10, "model_progress").at));
  const phases = [
    [event(1, "model_progress", { state: "queued" }), "正在排队，等待助手"],
    [event(2, "model_progress", { state: "retrying", code: "provider_overloaded" }),
      "模型服务繁忙，正在自动重试"],
    [event(3, "model_progress", { state: "resumed" }), "助手已恢复响应"],
    [event(3, "model_progress", { state: "web_active" }), "正在查阅公开网页"],
    [event(3, "model_progress", { state: "web_finished" }), "正在整理网页查证结果"],
    [event(3, "model_progress", { state: "compacting" }), "助手正在整理前文"],
    [event(3, "model_progress", { state: "compacted" }), "助手已整理前文"],
    [event(3, "model_progress", { state: "responding" }), "助手正在处理本轮问题"],
    [event(3, "model_progress", { state: "responding", writing: true }), "助手正在生成内容"],
    [event(4, "tool_started", { tool: "exploration.sample", arguments: { view: "formation" } }),
      "核查共同样本形成过程"],
    [event(5, "tool_started", { tool: "code.edit", arguments: { name: "analysis.py" } }),
      "编辑研究脚本（analysis.py）"],
    [event(6, "tool_completed", { tool: "code.edit", status: "ok" }), "脚本修订已保存"],
  ] as const;
  const view = render(activity([]));
  for (const [i, [step, label]] of phases.entries()) {
    const events = phases.slice(0, i + 1).map(([value]) => value);
    expect(assistantPhase(task, events)).toMatchObject({ label, event: step });
    view.rerender(activity(events));
    expect(screen.getByRole("status").textContent).toContain(label);
  }
});

it("keeps a separate reader's calls within the review until its tool receipt arrives", () => {
  const review = { tool: "research.review", invocation_id: "private-invocation" };
  const parent = event(1, "model_started", { name: "research" });
  const start = event(2, "tool_started", { ...review, arguments: {
    mode: "independent", allow_calculation: true, question: "private question", title: "private title",
  } });
  const events = [parent, start];
  expect(assistantPhase(task, [parent]).label).not.toMatch(/复核|复算/);
  expect(assistantPhase(task, events).label).toBe("请另一位助手独立复核争点");
  const reader = { review_step: "initial" };
  events.push(event(3, "model_started", reader),
    event(4, "model_progress", { ...reader, state: "responding", writing: true }));
  expect(assistantPhase(task, events).label).toBe("另一位助手正在复核争点");
  events.push(event(5, "model_completed", {
    ...reader, messages: ["private assessment"],
    web_sources: [{ url: "https://example.org/private", scope: "search_snippet" }],
  }));
  expect(assistantPhase(task, events)).toMatchObject({ active: true, label: "复核助手已回应，正在核对反馈" });
  expect(interimActivityEvents(task, events)).toEqual([parent, start]);
  const view = render(<>
    <AssistantMessages events={events} /><AssistantWebSources events={events} />
    <AssistantOperationHistory task={task} events={events} full />
  </>);
  expect(view.container.textContent).toContain("进行中：请另一位助手独立复核争点");
  expect(view.container.textContent).not.toMatch(/private|research.review|已收到|复算/);
  events.push(event(6, "tool_completed", { ...review, status: "ok" }));
  expect(assistantPhase(task, events)).toMatchObject({ active: true, label: "已收到复核意见" });
  view.rerender(<AssistantOperationHistory task={{ ...task, status: "succeeded" }} events={events} />);
  expect(screen.getByText("研究与复核操作")).toBeTruthy();
  expect(view.container.textContent).not.toMatch(/private|复算/);
  view.rerender(<AssistantOperationHistory task={task} events={events.slice(-1)} full />);
  expect(screen.getByText("已收到意见：请另一位助手复核争点")).toBeTruthy();
});

it.each([
  ["succeeded", "单独复算已完成"],
  ["failed", "单独复算失败"],
  ["timed_out", "单独复算超时"],
])("reports a %s review calculation separately from the opinion and the study", (status, description) => {
  const tool = "research.review";
  const events = [
    event(1, "tool_started", { tool, arguments: { mode: "challenge", allow_calculation: true } }),
    event(2, "model_started", { review_step: "after_calculation" }),
  ];
  expect(assistantPhase(task, events).label).toBe("复核助手正在查看单独复算的反馈");
  events.push(event(3, "tool_completed", { tool, status: "ok", calculation_status: status }));
  expect(assistantPhase(task, events)).toMatchObject({ active: true, label: "已收到复核意见，" + description });
  render(<AssistantOperationHistory task={task} events={events} full />);
  expect(screen.getByText("已收到意见：请另一位助手检查论证漏洞（" + description + "）")).toBeTruthy();
});

it("keeps a failed review separate from a failure in the parent model", () => {
  const events = [event(1, "model_failed", { review_step: "initial", outcome: "unknown" })];
  expect(assistantPhase(task, events)).toMatchObject({ active: true, label: "复核请求未成功，本轮仍在进行" });
  events.push(event(2, "tool_completed", { tool: "research.review", status: "error" }));
  expect(assistantPhase(task, events)).toMatchObject({ active: true, label: "未取得复核意见，本轮仍在进行" });
  events.push(event(3, "model_started"));
  expect(assistantPhase(task, events).label).toBe("助手正在工作");
  events.push(event(4, "model_failed", { outcome: "unknown" }));
  expect(assistantPhase(task, events)).toMatchObject({ active: false, label: "尚未收到完整答复，正在核对任务状态" });
});

it("distinguishes project operations without exposing file contents or command arguments", () => {
  vi.setSystemTime(new Date(event(20, "model_progress").at));
  const project = { project_id: "p", revision: "version" };
  const phases = [
    ["research.files", project, "读取项目目录"],
    ["research.files", { ...project, path: "main.R" }, "读取项目文件"],
    ["project.inspect", { ...project, action: "search", query: "private" }, "搜索项目"],
    ["project.inspect", { ...project, action: "diff" }, "比较项目版本"],
    ["project.inspect", { ...project, action: "software", path: "private" }, "核对软件环境"],
    ["project.inspect", { ...project, action: "components", query: "private" }, "查找科研组件"],
    ["project.edit", { ...project, action: "create", new_text: "private" }, "新建项目文件"],
    ["project.edit", { ...project, action: "replace" }, "修改项目文件"],
    ["project.edit", { ...project, action: "rename" }, "更改项目路径"],
    ["code.execute", { project: { ...project, argv: ["private"] }, title: "重跑" }, "运行项目命令（重跑）"],
  ] as const;
  const events: Event[] = [];
  for (const [tool, args, label] of phases) {
    events.push(event(events.length + 1, "tool_started", { tool, arguments: args }));
    expect(assistantPhase(task, events).label).toBe(label);
    events.push(event(events.length + 1, "tool_completed", {
      tool, status: "ok",
      execution: tool === "code.execute" ? { title: "重跑", status: "queued" } : undefined,
    }));
    if (tool === "project.edit") expect(assistantPhase(task, events).label).toBe("项目新版本已保存");
    if ("action" in args && args.action === "software")
      expect(assistantPhase(task, events).label).toBe("已核对软件环境");
    if ("action" in args && args.action === "components")
      expect(assistantPhase(task, events).label).toBe("已查阅科研组件目录");
  }
  render(<AssistantOperationHistory task={{ ...task, status: "succeeded" }} events={events} />);
  expect(screen.getByText("项目与分析操作")).toBeTruthy();
  expect(screen.getByText("已完成：读取项目文件")).toBeTruthy();
  expect(screen.getByText("已完成：核对软件环境")).toBeTruthy();
  expect(screen.getByText("已完成：查找科研组件")).toBeTruthy();
  expect(screen.getByText("已返回执行反馈：运行项目命令（重跑）")).toBeTruthy();
  expect(screen.queryByText(/private/)).toBeNull();
});

it("keeps confirmed sample and script outcomes in historical discussion", () => {
  const events = [
    event(1, "tool_started", { tool: "exploration.imputation", arguments: { mode: "coverage" } }),
    event(2, "tool_completed", { tool: "exploration.imputation", status: "ok" }),
    event(3, "tool_started", { tool: "code.edit", arguments: { name: "analysis.py" } }),
  ];
  render(<AssistantOperationHistory task={{ ...task, status: "succeeded" }} events={events} />);
  expect(screen.getByText("样本与脚本操作")).toBeTruthy();
  expect(screen.getByText("已完成：核查插补辅助变量覆盖")).toBeTruthy();
  expect(screen.getByText("未确认完成：编辑研究脚本（analysis.py）")).toBeTruthy();
});

it("makes web receipts visible once during a continuous turn without changing the phase on replies", () => {
  const source = { url: "https://wals.info/chapter/89", title: "WALS 89", scope: "citation_only" };
  const events = [
    event(1, "native_request", { web_sources: [source] }),
    event(2, "native_feedback", {}),
    event(3, "native_request", {}),
  ];
  expect(assistantPhase(task, events).label).toBe("已记录网页线索");
  render(<AssistantWebSources events={[...events, event(4, "model_completed", { web_sources: [source] })]} />);
  expect(screen.getAllByText("WALS 89")).toHaveLength(1);
  expect(screen.getByText("仅有链接")).toBeTruthy();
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
  expect(screen.getByText("网页查阅记录（2）")).toBeTruthy();
  expect(screen.getByText("发现 1 个网页线索，仅返回标题 1 次，未取回网页 1 次")).toBeTruthy();
  expect(screen.getByText("搜索摘录")).toBeTruthy();
  expect(screen.getByText("仅返回标题")).toBeTruthy();
  expect(screen.getAllByText("WALS Online")).toHaveLength(2);
  expect(screen.queryByText("Skip")).toBeNull();
});

it("reports failed web attempts without treating a verified local chapter as missing", () => {
  const events = [
    event(1, "tool_completed", { tool: "web.fetch", status: "error" }),
    event(2, "tool_completed", { tool: "web.fetch", status: "error" }),
    event(3, "tool_completed", { tool: "variables.source", status: "ok" }),
  ];
  render(<AssistantWebSources events={events} completed />);
  expect(screen.getByRole("status").textContent).toBe("未取回网页 2 次");
  expect(screen.queryByText(/上传原文|未取得网页正文/)).toBeNull();
});

it("keeps an abstract separate from a full-page reading", () => {
  const events = [event(1, "tool_completed", {
    tool: "web.fetch", status: "ok",
    web_sources: [{ url: "https://example.org/work", title: "Study", scope: "abstract_only" }],
  })];
  render(<AssistantWebSources events={events} completed />);
  expect(screen.getByText("仅返回摘要 1 次")).toBeTruthy();
  expect(screen.getByText("仅返回摘要")).toBeTruthy();
  expect(screen.queryByText(/获取正文/)).toBeNull();
  expect(assistantPhase(task, events).label).toBe("网页仅返回摘要");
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
    "正在核查语序类型的测量定义",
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
  const updateContext = vi.fn();
  mock.mockImplementation(
    async (url) =>
      (String(url).includes("/events?") ? [] : { state: "ready" }) as never,
  );
  const study = {
    server: { id: "research", materials: [], products: [] },
    draft: {},
    context: {},
    updateContext,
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
  expect(screen.getByRole("status").textContent).toContain("读取研究中的文件");
  expect(
    mock.mock.calls.filter(([url]) => String(url).includes("/events?")),
  ).toHaveLength(0);
  view.rerender(<Assistant {...props} requestedTask={{ id: history.id }} />);
  await act(async () => {});
  expect(updateContext).toHaveBeenCalledWith({reading_place: {discussion: {
    task_id: history.id, generation: history.generation,
  }}});
  expect(
    mock.mock.calls.filter(([url]) =>
      String(url).includes("/historical/events?"),
    ),
  ).toHaveLength(1);
});

it("distinguishes read failures from task failure and retries inline with shared activity", async () => {
  const retryEvents = vi.fn();
  const refreshTasks = vi.fn().mockResolvedValue([]);
  const retryTask = vi.fn().mockRejectedValueOnce(Error("重试连接超时"));
  const study = {
    server: { id: "research", materials: [], products: [] },
    draft: {},
    context: {},
    refresh: vi.fn(),
  } as unknown as Study;
  mock.mockResolvedValue({ state: "ready" });
  const panel = (current: Task, disconnected = false) => (
    <Assistant
      study={study}
      assistance={{
        tasks: [current],
        busy: false,
        connectionError: disconnected ? "暂时无法连接助手服务" : "",
        refresh: refreshTasks,
        command: retryTask,
      } as unknown as Assistance}
      openCard={vi.fn()}
      prompt=""
      setPrompt={vi.fn()}
      workStatusManaged
      sharedActivity={{
        researchId: "research",
        taskId: current.id,
        generation: current.generation,
        events: [event(1, "tool_started", { tool: "research.files" })],
        error: disconnected,
        retry: retryEvents,
      }}
    />
  );
  const view = render(panel(task, true));
  await act(async () => {});
  const inline = () => within(screen.getByLabelText("助手工作进展"));
  expect(inline().getByRole("status").textContent).toContain("上次确认的状态");
  expect(view.container.querySelector("[data-active]")).toBeNull();
  expect(inline().queryByRole("button", { name: "重试本轮" })).toBeNull();
  expect(inline().getByRole("alert").textContent).toContain("暂时无法连接助手服务");
  expect(inline().queryByRole("button", { name: "重试读取任务状态" })).toBeNull();
  fireEvent.click(inline().getByRole("button", { name: "重试读取进展" }));
  expect(retryEvents).toHaveBeenCalledOnce();
  expect(refreshTasks).toHaveBeenCalledOnce();
  expect(retryTask).not.toHaveBeenCalled();

  const failed = { ...task, status: "failed", error: "模型请求失败" } as Task;
  view.rerender(panel(failed));
  expect(inline().getByRole("status").textContent).toContain("本轮任务失败");
  expect(inline().getByRole("alert").textContent).toContain("模型请求失败");
  await act(async () => fireEvent.click(inline().getByRole("button", { name: "重试本轮" })));
  expect(retryTask).toHaveBeenCalledWith(failed, "continue");
  expect(inline().getByText("重试未确认。重试连接超时")).toBeTruthy();

  view.rerender(panel({ ...task, generation: 2 }));
  expect(inline().queryByText(/重试未确认/)).toBeNull();
  expect(inline().queryByRole("button", { name: "重试本轮" })).toBeNull();
});

it("keeps a readable comparison distinct from a failed explanation, including in history", () => {
  const failed = {
    ...task, status: "failed", error: "解读中断",
    products: [{
label:"查看共同样本比较图",target:{kind:"code",id:"comparison",artifact_name:"scores.view.json"},artifact_category:"figure",
    }],
  } as Task;
  const open = vi.fn();
  const links = <AssistantPageLinks task={failed} onOpenDelivery={open} />;
  const view = render(<>
    <AssistantActivity task={failed} events={[]} error={false} onRetryTask={vi.fn()} />
    {links}
  </>);
  const message = "1 张图可查看，本轮未完成";
  expect(screen.getByRole("status").textContent).toContain(message);
  expect(screen.getAllByText(message)).toHaveLength(1);
  expect(screen.getByRole("alert").textContent).toContain("解读中断");
  expect(screen.getByRole("button", { name: "重试本轮" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "查看共同样本比较图" }));
  expect(open).toHaveBeenCalledWith({kind:"code",id:"comparison",artifact_name:"scores.view.json"});
  view.rerender(<AssistantPageLinks task={failed} onOpenDelivery={open} historical />);
  expect(screen.getByText(message)).toBeTruthy();
});

it.each([Error("lost receipt"), new ApiError(408, "lost receipt")])(
  "replays an unconfirmed retry with its original operation ID after %s", async (lost) => {
  const failed = { ...task, status: "failed", version: 4, created_at: "2026-10-24T10:00:00Z" } as Task;
  const waiting = { ...failed, status: "waiting_for_input", version: 6, generation: 2 } as Task;
  const study = {
    server: { id: "research" },
    refresh: vi.fn().mockResolvedValue(undefined),
  } as unknown as Study;
  let current = failed;
  const post = vi.fn()
    .mockRejectedValueOnce(lost)
    .mockResolvedValueOnce(waiting);
  mock.mockImplementation(async (url, init) => {
    if (String(url).endsWith("/continue")) return post(init?.body);
    if (String(url).includes("view=workbench")) return [current];
    return current;
  });
  const { result } = renderHook(() => useAssistant(study));
  await act(async () => {});

  await act(async () => {
    await expect(result.current.command(failed, "continue")).rejects.toThrow("lost receipt");
  });
  current = waiting;
  await act(async () => {
    await expect(result.current.command(failed, "continue")).resolves.toBe(waiting);
  });
  expect(post.mock.calls[0]).toEqual(post.mock.calls[1]);

  await expect(result.current.command(failed, "continue")).rejects.toThrow("原讨论已变化");
  expect(post).toHaveBeenCalledTimes(2);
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
    "运行分析（核查缺失分布）",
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
  expect(screen.queryByText(/核查测量定义（2 次）/)).toBeNull();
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
      "未确认完成：运行分析",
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

it("does not turn an unknown model outcome into a confirmed model failure", () => {
  const view = render(activity([event(1, "model_failed", { outcome: "unknown" })]));
  const state = screen.getByRole("status").textContent;
  expect(state).toContain("尚未收到完整答复");
  expect(state).not.toMatch(/失败|重试/);
  expect(view.container.querySelector("[data-active]")).toBeNull();
});

it.each(["interrupted", "stopped"] as const)("keeps readable tables visible after %s", status => {
  const products = [
    { label: "已生成", artifact_category: "table" as const, target: { kind: "code" as const, id: "run", artifact_name: "result.csv" } },
    { label: "进行中", artifact_category: "table" as const, target: { kind: "code" as const, id: "pending" } },
  ];
  const view = render(<AssistantActivity task={{ ...task, status, products }} events={[]} error={false} />);
  expect(screen.getByRole("status").textContent).toContain(
    status === "interrupted" ? "本轮已中断，1 张数表仍可查看" : "本轮已停止，1 张数表仍可查看",
  );
  expect(view.container.querySelector("[data-active]")).toBeNull();
});

it("shows the real surrogate and code phases and clears a completed stage", () => {
  const events = [
    event(1, "model_started", { source: "surrogate" }),
    event(2, "model_completed", { messages: ["旧阶段的说明"] }),
    event(3, "progress", { disposition: "continue", text: "旧阶段已交付" }),
    event(4, "code_work", { status: "running" }),
    event(5, "result", { disposition: "wait_background" }),
  ];
  expect(assistantPhase(task, events.slice(0, 1)).label).toBe("正在连接助手");
  expect(assistantPhase(task, events.slice(0, 4)).label).toBe("正在执行代码");
  expect(interimActivityEvents(task, events.slice(0, 4))).toEqual([events[3]]);
  expect(assistantPhase(task, events)).toMatchObject({
    label: "等待后台工作，完成后继续",
    active: false,
  });
  expect(interimActivityEvents(task, events)).toEqual([]);
});

it("keeps a delivered table readable through later work, scoped to its own links", () => {
  const table = { kind: "code" as const, id: "before", artifact_name: "result.csv" };
  const events = [
    event(1, "progress", { disposition: "continue", text: "上一个版本" }, 2),
    event(2, "progress", { text: "内部步骤" }),
    event(3, "progress", {
      disposition: "continue", text: "[只看代码一致的记录](E3.table1)",
      reply_links: { "E3.table1": { kind: "evidence", id: table.id, location: table } },
    }),
    event(4, "model_started"),
  ];
  const open = vi.fn();
  const stage = { ...task, reply_links: { "E3.table1": { ...table, kind: "code" as const, id: "later" } } };
  const { rerender } = render(<StageReplies task={stage} events={events} onOpenDelivery={open} />);
  expect(screen.queryByText("上一个版本")).toBeNull();
  expect(screen.queryByText("内部步骤")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /只看代码一致的记录/ }));
  expect(open).toHaveBeenCalledWith(table);
  rerender(<StageReplies task={{ ...stage, status: "succeeded" }} events={events}
    finalText="报告已完成。" onOpenDelivery={open} />);
  const summary = screen.getByText("阶段答复");
  expect(summary.closest("details")?.open).toBe(false);
  fireEvent.click(summary);
  fireEvent.click(screen.getByRole("button", { name: /只看代码一致的记录/ }));
  expect(open).toHaveBeenCalledTimes(2);
  rerender(<StageReplies task={{ ...stage, status: "succeeded" }} events={events}
    finalText="[只看代码一致的记录](E3.table1)" onOpenDelivery={open} />);
  expect(screen.getByText("阶段答复").closest("details")?.open).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: /只看代码一致的记录/ }));
  expect(open).toHaveBeenLastCalledWith(table);
  rerender(<StageReplies task={{ ...stage, status: "succeeded", reply_links: { "E3.table1": table } }}
    events={events} finalText="[只看代码一致的记录](E3.table1)" onOpenDelivery={open} />);
  expect(screen.queryByText("阶段答复")).toBeNull();
});

it("opens a specific row with its evidence, retaining the row selection", () => {
  const link = {
    kind: "evidence", id: "run",
    location: { kind: "code", id: "run", artifact_name: "result.csv", row_indices: [2] },
  };
  const open = vi.fn();
  render(<StageReplies task={task} onOpenDelivery={open} events={[event(1, "progress", {
    disposition: "continue", text: "[第三行](E1.row3)", reply_links: { "E1.row3": link },
  })]} />);
  fireEvent.click(screen.getByRole("button", { name: "第三行" }));
  expect(open).toHaveBeenCalledWith(link);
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

it("distinguishes simultaneous reads of the same type when the first request finishes first", () => {
  const events = [
    event(1, "tool_started", {tool:"variables.read", invocation_id:"a", arguments:{ids:["wals:85A"]}}),
    event(2, "tool_started", {tool:"variables.read", invocation_id:"b", arguments:{ids:["wals:87A"]}}),
    event(3, "tool_completed", {tool:"variables.read", invocation_id:"a", status:"ok"}),
  ];
  expect(assistantPhase(task, events).label).toContain("WALS 85A");
  events.push(event(4, "tool_completed", {tool:"variables.read", invocation_id:"b", status:"error"}));
  const { container } = render(<AssistantOperationHistory task={task} events={events} full />);
  expect(container.querySelector('[data-state="completed"]')?.textContent).toContain("WALS 85A");
  expect(container.querySelector('[data-state="failed"]')?.textContent).toContain("WALS 87A");
});

it("does not describe a deliberate stop as an execution problem or retry", () => {
  const events = [event(1, "code_work", {status:"stopped"})];
  expect(assistantPhase(task, events).label).toContain("已停止");
  expect(assistantPhase(task, [...events, event(2, "model_completed")]).label).not.toMatch(/问题|重试/);
});

it.each([
  ["running", "reconnected", "已接回原计算"],
  ["succeeded", "completed_offline", "已取回原计算结果，等待助手继续"],
  ["stopped", "checkpoint", "计算中断，已保留检查点"],
  ["stopped", "rerun_required", "计算中断，无法直接接续"],
])("reports %s after %s without assuming a new run or final delivery", (status, recovery_state, phrase) => {
  const events = [event(1, "code_work", { status, recovery_state })];
  expect(assistantPhase(task, events).label).toContain(phrase);
});

it.each([
  ["failed", "助手正在检查代码执行问题", "执行未完成"],
  ["timed_out", "这项计算已超时", "执行已超时"],
  ["stopped", "这项计算已停止", "执行已停止"],
])(
  "shows code execution %s separately from a successful tool response",
  (status, phase, outcome) => {
    const events = [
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
    ];
    const view = render(activity(events));
    expect(screen.getByRole("status").textContent).toContain(phase);
    expect(screen.queryByLabelText("需留意的操作")).toBeNull();
    expect(view.container.textContent).not.toMatch(/Traceback|secret|分析成功|已完成/);
    view.rerender(<AssistantOperationHistory task={task} events={events} full />);
    expect(screen.getByText(`${outcome}：运行分析（核查语言样本）`)).toBeTruthy();
    expect(view.container.textContent).not.toMatch(
      /Traceback|secret|分析成功|已完成|已返回执行反馈/,
    );
  },
);

it.each(["queued", "running"])("keeps a %s handoff distinct from a timeout or stop", (status) => {
  const events = [
    event(1, "code_work", { run_id: "run", status, background: true, title: "核查语言样本" }),
  ];
  expect(assistantPhase(task, events).label).toMatch(/后台.*核查语言样本/);
  events.push(event(2, "tool_completed", { tool: "code.execute", status: "ok", execution: { status } }));
  expect(assistantPhase(task, events).label).toContain("后台");
  expect(assistantPhase(task, [...events, event(3, "model_started")]).label).not.toMatch(/问题|重试/);
  events.push(event(4, "code_work", { run_id: "run", status: "timed_out", background: true }));
  expect(assistantPhase(task, events).label).toContain("这项计算已超时");
});

it.each(["failed", "timed_out"])("tracks recovery from %s across a receipt, a model turn and an actual new execution", (status) => {
  const steps = [event(1, "code_work", {status}),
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
  expect(screen.queryByText("已完成：核查测量定义")).toBeNull();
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
      "未确认完成：运行分析",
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
  expect(within(recent).getByText("未确认完成：核查测量定义")).toBeTruthy();
  expect(within(recent).queryByText("已完成：核查测量定义")).toBeNull();
  expect(screen.queryByText("已完成：核查测量定义")).toBeNull();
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

it("does not announce a readable figure from a tool receipt alone", () => {
  const events = [event(1, "tool_completed", { tool: "chart.save", status: "ok" }),
    event(2, "model_started")];
  expect(assistantPhase(task, events).label).toBe("助手正在工作");
  expect(assistantPhase({...task, generation: 2}, [...events, event(3, "model_started", {}, 2)]).label)
    .toBe("助手正在工作");
});

it("grounds ongoing work and the last confirmed reading in the current operation", () => {
  const search = event(1, "tool_started", {tool: "variables.semantic",
    arguments: {query: "order of subject, object and verb", rerank_query: "区分主宾动和主动宾"}});
  expect(assistantPhase(task, [search]).label).toBe("正在查找与“区分主宾动和主动宾”有关的变量");
  expect(assistantPhase(task, [search, event(2, "progress", {text: "正在等待查找变量"})]).label)
    .toBe("正在等待查找变量“区分主宾动和主动宾”");
  const started = event(3, "tool_started", {tool: "variables.source", arguments: {ids: ["wals:81A", "wals:85A"]}});
  expect(assistantPhase(task, [search, started]).label).toBe("正在核查WALS 81A、WALS 85A的来源资料");
  const read = [search, started, event(4, "tool_completed", {tool: "variables.source", status: "ok"})];
  expect(assistantPhase(task, [...read, event(5, "model_progress", {state: "accepted"})]).label)
    .toBe("已读取WALS 81A、WALS 85A的来源资料，正在准备下一步");
  expect(assistantPhase(task, [...read, event(5, "model_progress", {state: "retrying"})]).label)
    .toContain("自动重试");
  expect(assistantPhase(task, [...read, event(6, "progress", {disposition: "continue"}), event(7, "model_started")]).label)
    .toBe("助手正在工作");
  expect(assistantPhase(task, [event(1, "code_work", {status: "running", title: "两组的后置词比例"})]).label)
    .toBe("正在计算《两组的后置词比例》");
  const calculation = event(2, "tool_completed", {tool: "code.execute", status: "ok",
    execution: {status: "succeeded", title: "两组的后置词比例"}});
  expect(assistantPhase(task, [calculation, event(3, "model_progress", {state: "accepted"})]).label)
    .toBe("已完成计算《两组的后置词比例》，正在准备下一步");
  const distribution = event(10, "tool_started", {tool: "exploration.read", arguments: {
    query: {variables: ["bag-1", "bag-2"]},
  }});
  expect(assistantPhase(task, [distribution], {materials: {"bag-1": "基本语序", "bag-2": "介词位置"}}).label)
    .toBe("正在查看基本语序、介词位置的分布");
  expect(assistantPhase(task, [distribution]).label).toBe("探索资料分布");
});

it("keeps a successful schema reading visible until computation actually starts", () => {
  vi.setSystemTime(new Date(event(4, "model_progress").at));
  const directory = event(1, "tool_started", {tool: "data.source_schema", arguments: {}});
  expect(assistantPhase(task, [directory]).label).toBe("正在查看可用数据来源");
  const start = event(1, "tool_started", {tool: "data.source_schema", arguments: {source: "wals", table: null}});
  const done = event(2, "tool_completed", {tool: "data.source_schema", status: "ok"});
  const accepted = event(4, "model_progress", {state: "accepted"});
  const events = [start, done, event(3, "model_started"), accepted];
  const view = render(activity(events));
  expect(screen.getByRole("status").textContent).toContain("已读取 WALS 的表和字段目录，正在准备下一步");
  view.rerender(activity([...events, event(5, "code_work", {status: "running", title: "两组比例"})]));
  expect(screen.getByRole("status").textContent).toContain("正在计算《两组比例》");
  const table = event(1, "tool_started", {tool: "data.source_schema", arguments: {source: "wals", table: "values"}});
  expect(assistantPhase(task, [table, done]).label).toBe("已读取 WALS 的 values 表字段定义");
  expect(assistantPhase(task, [start, {...done, data: {...done.data, status: "error"}}, accepted]).label)
    .not.toContain("已读取");
});

it("times the same accepted step through polling and only announces an explicit retry", () => {
  const accepted = event(4, "model_progress", {state: "accepted"});
  vi.setSystemTime(new Date(accepted.at));
  const events = [event(3, "tool_completed", {tool:"code.artifact",status:"ok"}), accepted];
  const view = render(activity(events));
  const current = () => screen.getByRole("status").textContent;
  act(() => vi.advanceTimersByTime(59_000));
  expect(screen.queryByText("上次确认")).toBeNull();
  view.rerender(activity(events.map(e=>({...e}))));
  act(() => vi.advanceTimersByTime(1_000));
  expect(current()).toContain("已读取分析产物。助手已接收，暂时没有新进展");
  expect(screen.getByText("上次确认").querySelector("time")?.dateTime).toBe(accepted.at);
  expect(current()).not.toContain("重试");
  view.rerender(activity([...events, event(5,"model_progress",{state:"retrying"})]));
  expect(current()).toContain("正在自动重试");
  view.rerender(activity([...events, event(6,"model_progress",{state:"accepted"})]));
  expect(screen.queryByText("上次确认")).toBeNull();
  view.rerender(activity([...events, event(7,"tool_started",{tool:"code.execute"})]));
  act(() => vi.advanceTimersByTime(61_000));
  expect(current()).toContain("运行分析");
  expect(current()).not.toMatch(/失败|重试/);
});

it("keeps a checked wait quiet and stoppable until the next real output", () => {
  const start = event(1, "tool_completed", {tool: "code.artifact", status: "ok"});
  const writing = event(2, "model_progress", {state: "responding", writing: true});
  vi.setSystemTime(new Date(writing.at));
  const stop = vi.fn();
  const events = [start, writing];
  const panel = () => <AssistantActivity task={task} events={[...events]} error={false} managed onStop={stop} />;
  const view = render(panel());
  const current = () => screen.getByRole("status").textContent;
  expect(current()).toBe("已读取分析产物，助手正在生成内容");
  act(() => vi.advanceTimersByTime(60_000));
  expect(current()).toBe("已读取分析产物，暂时没有新进展");
  const checked = {...event(3, "model_progress", {state: "waiting"}), at: new Date().toISOString()};
  events.push(checked);
  view.rerender(panel());
  expect(current()).toBe("本轮尚未结束，仍在等待助手回应");
  expect(screen.getByText("上次确认").querySelector("time")?.dateTime).toBe(checked.at);
  expect(screen.getByRole("status").querySelector("[data-active]")).toBeNull();
  fireEvent.click(screen.getByRole("button", {name: "停止本轮"}));
  expect(stop).toHaveBeenCalledOnce();
  act(() => vi.advanceTimersByTime(180_000));
  expect(current()).toBe("本轮尚未结束，仍在等待助手回应");
  events.push({...writing, id: 4, at: new Date().toISOString()});
  view.rerender(panel());
  expect(current()).toBe("已读取分析产物，助手正在生成内容");
  expect(screen.queryByText("上次确认")).toBeNull();
});

it("recovers a long wait from the receipt time, then clears it on actual new activity", () => {
  const retry = event(2, "model_progress", { state: "retrying", code: "provider_connection" });
  vi.setSystemTime(new Date(Date.parse(retry.at) + 615_000));
  const stop = vi.fn();
  const panel = (events: Event[], error = false) => (
    <AssistantActivity task={task} events={events} error={error} managed onStop={stop} />
  );
  const view = render(panel([retry]));
  expect(screen.getByRole("status").textContent).toContain("尚未恢复响应");
  expect(screen.getByText("上次确认").querySelector("time")?.dateTime).toBe(retry.at);
  fireEvent.click(screen.getByRole("button", {name: "停止本轮"}));
  expect(stop).toHaveBeenCalledOnce();
  view.rerender(panel([retry], true));
  expect(screen.getByRole("status").textContent).toContain("上次确认的状态");
  expect(screen.queryByRole("button", {name: "停止本轮"})).toBeNull();
  view.rerender(panel([retry]));
  expect(screen.getByText("上次确认")).toBeTruthy();
  for (let i = 0; i < 22; i++) {
    const step = event(3 + i, "model_progress", {
      state: i === 0 ? "resumed" : "responding", writing: i > 1,
    });
    view.rerender(panel([retry, {...step, at: new Date().toISOString()}]));
    act(() => vi.advanceTimersByTime(30_000));
    expect(screen.queryByText("上次确认")).toBeNull();
    expect(screen.getByRole("status").textContent).not.toMatch(/失败|重试|没有新进展/);
    if (i > 1) expect(screen.getByRole("status").textContent).toBe("助手正在生成内容");
  }
});

it("does not refresh the last confirmation on empty polls", async () => {
  const received = event(5, "model_progress", { state: "resumed" });
  mock.mockResolvedValueOnce([received]).mockResolvedValue([]);
  const { result } = renderHook(() => useAssistantEvents("research", task));
  await act(async () => { await vi.advanceTimersByTimeAsync(4_500); });
  expect(mock.mock.calls.length).toBeGreaterThan(1);
  expect(result.current.lastUpdatedAt).toBe(received.at);
});

it("reconnects a stalled progress read from its cursor without replaying a command", async () => {
  const accepted = event(5, "model_progress", { state: "accepted" });
  const resumed = event(6, "model_progress", { state: "responding" });
  const deadline = new AbortController();
  const timeout = vi.spyOn(AbortSignal, "timeout").mockReturnValueOnce(deadline.signal);
  try {
    mock.mockImplementationOnce(async (_path, init) => {
      await new Promise((_, reject) => init?.signal?.addEventListener("abort", () => reject(Error("lost"))));
      return [];
    });
    const { result, unmount } = renderHook(() => useAssistantEvents("research", task));
    expect(timeout).toHaveBeenCalledWith(30_000);
    await act(async () => deadline.abort());
    expect(result.current.error).toBe(true);
    mock.mockResolvedValueOnce([accepted]).mockRejectedValueOnce(Error("offline"))
      .mockResolvedValueOnce([accepted, resumed]);
    await act(async () => { await vi.advanceTimersByTimeAsync(3_000); });
    expect(result.current.error).toBe(true);
    expect(result.current.lastUpdatedAt).toBe(accepted.at);
    await act(async () => { await vi.advanceTimersByTimeAsync(1_500); });
    expect(result.current.error).toBe(false);
    expect(result.current.events).toEqual([accepted, resumed]);
    expect(mock.mock.calls.map(([url]) => url.split("after=")[1])).toEqual(["0", "0", "5", "5"]);
    expect(mock.mock.calls.every(([, init]) => !init?.method || init.method === "GET")).toBe(true);
    unmount();
  } finally {
    timeout.mockRestore();
  }
});

it("restores saved work after service interruption without a late result or a past attempt", async () => {
  mock.mockResolvedValue([
    event(1, "tool_completed", { tool: "chart.save", status: "ok" }),
    event(2, "tool_completed", { tool: "research.record.save", status: "ok" }, 2),
    event(3, "interrupted", {}, 3),
    event(4, "late_model_completed", { messages: ["迟到"] }, 2),
  ]);
  const interrupted = { ...task, status: "interrupted", generation: 3 } as Task;
  const { result } = renderHook(() => useAssistantEvents("research", interrupted));
  await act(async () => {});
  expect(result.current.events.map((item) => item.id)).toEqual([1, 2, 3]);
  expect(savedWorkOnFailure(interrupted, result.current.events)).toEqual("继续时可使用本轮已保存的研究记录。");
});

it("shows one count for an inventory of tables beside the linked stage", () => {
  const target = { kind: "code", id: "run", artifact_name: "main.csv" } as const;
  const open = vi.fn();
  const live = { ...task, products: [
    { label: "主要比较", target, artifact_category: "table" as const },
    { label: "逐项复核", target: { ...target, artifact_name: "rows.csv" }, artifact_category: "table" as const },
  ] };
  render(<AssistantPageLinks task={live} stageLinks={{ E1: target }} onOpenDelivery={open} />);
  expect(screen.queryByText("2 张数表可查看")).toBeNull();
  fireEvent.click(screen.getByText("查看 2 张数表"));
  fireEvent.click(screen.getByRole("button", { name: "主要比较" }));
  expect(open).toHaveBeenCalledWith(target);
});

it("lists whole files from the reply first and keeps same-named tables from other runs", () => {
  const earlier = { kind: "code", id: "first", artifact_name: "values.csv" } as const;
  const csv = { ...earlier, id: "second" };
  const workbook = { ...csv, artifact_name: "values.xlsx" };
  const source = { ...csv, artifact_name: "observations.csv" };
  const saved = {
    ...task, status: "succeeded",
    products: [earlier, source, csv, workbook].map(target => ({
      label: target === source ? "来源" : "编码表", target, artifact_category: "table",
    })),
    reply_links: {
      row: { ...source, row_indices: [0] },
      cell: { kind: "evidence", id: earlier.id, location: { ...earlier, column: "value" } },
      file: { kind: "evidence", id: workbook.id, location: workbook },
      view: csv,
      download: { kind: "evidence", id: csv.id, location: csv },
    },
  } as Task;
  const open = vi.fn();
  const view = render(<AssistantPageLinks task={saved} onOpenDelivery={open} />);
  fireEvent.click(screen.getByText("查看 4 张数表"));
  const links = screen.getAllByRole("button");
  expect(links.map(button => button.textContent)).toEqual([
    "编码表 XLSX（答复引用）", "编码表 CSV（答复引用）", "编码表 CSV", "来源",
  ]);
  links.forEach(link => fireEvent.click(link));
  expect(open.mock.calls).toEqual([[workbook], [csv], [earlier], [source]]);
  view.rerender(<AssistantPageLinks task={{ ...saved, reply_links: {} }}
    stageLinks={{ prior: earlier }} onOpenDelivery={open} />);
  expect(screen.queryByText(/答复引用/)).toBeNull();
});

it("identifies bare tables by their own calculation in both visible and folded groups", () => {
  const tables = [["A", "counts"], ["A", "sample"], ["B", "counts"], ["B", "frame"]].map(
    ([id, label]) => ({ label, artifact_category: "table",
      target: { kind: "code", id, artifact_name: label + ".csv" } }),
  );
  const saved = { ...task, status: "succeeded", products: tables, reply_links: {} } as Task;
  const open = vi.fn();
  const titles = new Map([
    ["A", { title: "比较两类居住习俗", artifacts: [] }],
    ["B", { title: "核查地理覆盖", artifacts: [] }],
  ]);
  render(<AssistantPageLinks task={saved} historical runsById={titles} onOpenDelivery={open} />);
  fireEvent.click(screen.getByText("其余 3 张数表"));
  expect(screen.getAllByText("比较两类居住习俗")).toHaveLength(1);
  expect(screen.getAllByText("核查地理覆盖")).toHaveLength(1);
  for (const [i, button] of screen.getAllByRole("button").entries()) {
    expect(button.getAttribute("aria-description")).toBe(titles.get(tables[i].target.id)?.title);
    fireEvent.click(button);
  }
  expect(open.mock.calls).toEqual(tables.map(({ target }) => [target]));
});

it("retains directories when a single calculation emits two tables of the same name", () => {
  const targets = ["pre/counts.csv", "post/counts.csv"].map(artifact_name =>
    ({ kind: "code", id: "r", artifact_name }));
  const saved = { ...task, status: "succeeded", reply_links: {},
    products: targets.map(target => ({ label: "counts", artifact_category: "table", target })),
  } as Task;
  const titles = new Map([["r", { title: "核对调整前后的计数", artifacts: [] }]]);
  const open = vi.fn();
  render(<AssistantPageLinks task={saved} runsById={titles} onOpenDelivery={open} />);
  expect(screen.queryByText("其余 1 张数表")).toBeNull();
  for (const target of targets) {
    fireEvent.click(screen.getByRole("button", { name: target.artifact_name }));
    expect(open).toHaveBeenLastCalledWith(target);
  }
});

it("opens one table from its full citation, keeping a separate original for row and download links", () => {
  const target = { kind: "code", id: "run", artifact_name: "counts.csv" } as const;
  const open = vi.fn();
  const answer = (href: string, row = false) => {
    const result = { text: "[复核计数](" + href + ")" };
    const saved = {
      ...task, status: "succeeded", result,
      products: [{ label: "原始计数表", target, artifact_category: "table" }],
      reply_links: { [href]: row ? { ...target, row_indices: [7] } : target },
    } as Task;
    return <>
      <ResearchMarkdown text={result.text} task={saved} onOpenDelivery={open} />
      <AssistantPageLinks task={saved} onOpenDelivery={open} />
    </>;
  };
  const { rerender } = render(<AssistantPageLinks task={{
    ...task, products: [{ label: "原始计数表", target, artifact_category: "table" }],
  }} stageLinks={{E2: target}} onOpenDelivery={open} />);
  expect(screen.queryByRole("navigation")).toBeNull();
  rerender(answer("E2"));
  expect(screen.queryByRole("navigation")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "复核计数" }));
  expect(open).toHaveBeenCalledExactlyOnceWith(target);
  rerender(answer("E2", true));
  fireEvent.click(screen.getByRole("button", { name: "复核计数" }));
  expect(open).toHaveBeenLastCalledWith({ ...target, row_indices: [7] });
  fireEvent.click(screen.getByRole("button", { name: "原始计数表" }));
  expect(open).toHaveBeenLastCalledWith(target);
  rerender(answer("/api/researches/" + task.research_id + "/code-runs/run/files/counts.csv#download"));
  expect(screen.getByRole("link", { name: "复核计数" }).hasAttribute("download")).toBe(true);
  expect(screen.getByRole("button", { name: "原始计数表" }).closest("details")).toBeNull();
});

it("keeps sampling pairs, normalized filenames and homonymous calculations distinguishable", () => {
  const names = ["a.draws.csv", "a.members.csv", "b.draws.csv", "b.members.csv", "a b.csv", "a_b.csv"];
  const targets = names.map(artifact_name => ({kind: "code", id: "a", artifact_name}));
  targets.push({ ...targets[0], id: "b" });
  const saved = { ...task, status: "succeeded", reply_links: {},
    products: targets.map(target => ({
      label: target.artifact_name.slice(0, -4).replaceAll("_", " "), artifact_category: "table", target,
    })),
  } as Task;
  const runs = new Map(["a", "b"].map(id => [id, {
    title: "抽样验证", artifacts: (id === "a" ? names : []).map(name => ({ name })),
  }] as const));
  render(<AssistantPageLinks task={saved} runsById={runs} onOpenDelivery={vi.fn()} />);
  fireEvent.click(screen.getByText("其余 6 张数表"));
  expect(screen.getByText("抽样验证（同名计算 1/2）")).toBeTruthy();
  expect(screen.getByText("抽样验证（同名计算 2/2）")).toBeTruthy();
  expect(screen.getByText("各轮抽样结果（b.draws.csv）")).toBeTruthy();
  expect(screen.getByText("抽样成员表（a.members.csv）")).toBeTruthy();
  expect(screen.getByText("a b.csv")).toBeTruthy();
  expect(screen.getByText("a_b.csv")).toBeTruthy();
});

it("opens the cited edition once while leaving a different published report reachable", () => {
  const first = { kind: "report", id: "first" } as const;
  const second = { kind: "report", id: "second" } as const;
  const saved = {
    ...task, status: "succeeded", reply_links: { E4: first },
    products: [
      { target: first, label: "第一版全文" },
      { target: second, label: "后续对照" },
    ],
  } as Task;
  const open = vi.fn();
  render(<>
    <ResearchMarkdown text="[阅读正式报告](E4)" task={saved} onOpenDelivery={open} />
    <AssistantPageLinks task={saved} onOpenDelivery={open} />
  </>);
  fireEvent.click(screen.getByTitle("打开这版研究报告"));
  expect(open).toHaveBeenLastCalledWith(first);
  expect(screen.queryByText("第一版全文")).toBeNull();
  fireEvent.click(screen.getByText("后续对照"));
  expect(open).toHaveBeenLastCalledWith(second);
});

it("identifies each edition in its original message without redirecting old links", () => {
  const first = { kind: "report", id: "first" } as const;
  const second = { kind: "report", id: "second" } as const;
  const saved: Task = {
    ...task, research_id: "study", status: "succeeded", reply_links: { E4: first },
    products: [{ target: first, label: "语序报告", edition: { work_id: "paper", number: 1 } }],
  };
  const reports = [
    { id: "first", title: "语序报告", passages_to_review: 0, edition: { work_id: "paper", number: 1 } },
    { id: "second", title: "语序报告", passages_to_review: 0, edition: { work_id: "paper", number: 2 } },
  ];
  const open = vi.fn();
  const latest: Task = { ...saved, id: "later", reply_links: {},
    products: [{ target: second, label: "语序报告", edition: reports[1].edition }] };
  render(<ReplyReading.Provider value={{
    research: "study", tasks: [saved, latest], openTable: vi.fn(), openTarget: open,
    inquiry: { interest: null, items: [], measurements: [], analyses: [], reports },
  }}>
    <ResearchMarkdown text="[阅读正式报告](E4)" task={saved} onOpenDelivery={open} />
    <ResearchMarkdown text="[原文（第1版）](E4)" task={saved} onOpenDelivery={open} />
    <ResearchMarkdown text="[修订稿（第 2 版）](E8)" task={{ ...latest, reply_links: { E8: second } }} onOpenDelivery={open} />
    <AssistantPageLinks task={saved} onOpenDelivery={open} />
    <AssistantPageLinks task={latest} onOpenDelivery={open} />
  </ReplyReading.Provider>);
  fireEvent.click(screen.getByRole("button", { name: /^原文（第1版）\s*旧版$/ }));
  expect(open).toHaveBeenLastCalledWith(first);
  fireEvent.click(screen.getByRole("button", { name: "修订稿（第 2 版）" }));
  expect(open).toHaveBeenLastCalledWith(second);
  fireEvent.click(screen.getByRole("button", { name: /阅读正式报告.*旧版.*第 1 版/ }));
  expect(open).toHaveBeenLastCalledWith(first);
  fireEvent.click(screen.getByRole("button", { name: /语序报告.*第 2 版/ }));
  expect(open).toHaveBeenLastCalledWith(second);
  expect(pairedReadings(saved, reports)).toMatchObject([
    { target: first, title: expect.stringMatching(/旧版\s+第 1 版/) },
  ]);
});

it("pairs a chart with its item reader, without combining unrelated runs or hiding destinations", () => {
  const label = "同一政治层级内的预测";
  const figure = {
    label, artifact_category: "figure",
    target: {kind: "code", id: "local", artifact_name: "check.view.json"},
  };
  const result = {
    label, artifact_category: "work",
    target: {kind: "code", id: "local", artifact_name: "check.science.json"},
  };
  const paired = { ...task, status: "succeeded", products: [result, figure] } as Task;
  const open = vi.fn();
  const view = render(<AssistantPageLinks task={paired} onOpenDelivery={open} />);
  expect(screen.getAllByText(label)).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: /查看图表.*政治层级/ }));
  fireEvent.click(screen.getByRole("button", { name: /逐项结果.*政治层级/ }));
  expect(open.mock.calls).toEqual([[figure.target], [result.target]]);
  for (const change of [{id: "other"}, {artifact_name: "other.view.json"}]) {
    const other = { ...figure, target: {...figure.target, ...change} };
    const historical = {...paired, products: [result, other]} as Task;
    view.rerender(<AssistantPageLinks historical task={historical} onOpenDelivery={open} />);
    expect(screen.getAllByText(label)).toHaveLength(2);
  }
});
