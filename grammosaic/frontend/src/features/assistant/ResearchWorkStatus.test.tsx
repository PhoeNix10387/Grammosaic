// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  ResearchWorkStatus,
  selectCurrentTask,
  type ResearchWorkStatusProps,
} from "./ResearchWorkStatus";
import {
  researchActionsApi,
  type ResearchQuestion,
} from "../../shared/api/researchActions";
import type { components } from "../../shared/api/generated";
import type { Study } from "../../shared/study";
import { codeApi } from "../../shared/api/code";
import type { Task } from "./taskState";

vi.mock("../../shared/api/researchActions", () => ({
  researchActionsApi: { questions: vi.fn() },
}));
const questions = vi.mocked(researchActionsApi.questions);
type Delegation = components["schemas"]["ResearchDelegation"];
const task = (id: string, status: Task["status"], extra: Partial<Task> = {}) =>
  ({
    id,
    research_id: "research",
    kind: "assistant",
    status,
    generation: 1,
    question: "核对实际材料并解释",
    references: [],
    created_at: "2026-10-24T10:00:00Z",
    updated_at: "2026-10-24T10:00:00Z",
    ...extra,
  }) as Task;
const delegation = (extra: Partial<Delegation> = {}) =>
  ({
    id: "delegation",
    task_id: "current",
    status: "active",
    request: "研究社会环境与语言结构",
    created_at: "2026-10-24T10:00:00Z",
    ...extra,
  }) as Delegation;
type Run = NonNullable<ResearchWorkStatusProps["codeRuns"]>[number];
const run = (
  id: string,
  status: Run["status"],
  title = "样本检查",
  error?: string,
) => ({ id, status, research_id: "research", title, error }) as Run;
function waiting(...ids: string[]): NonNullable<Task["result"]> {
  return {
    disposition: "wait_background",
    delivery: {
      status: "partial",
      items: ids.map((id) => ({
        id: "pending:" + id,
        description: "Original background work awaits delivery",
        state: "blocked",
        expected_ids: [id],
      })),
    },
  };
}
function props(
  extra: Partial<ResearchWorkStatusProps> = {},
): ResearchWorkStatusProps {
  const current = task("current", "running", { delegation_id: "delegation" });
  return {
    study: {
      server: {
        id: "research",
        version: 1,
        materials: [],
        delegations: [delegation()],
      },
    } as unknown as Study,
    task: current,
    tasks: [current],
    activity: { events: [], error: false, retry: vi.fn() },
    onOpenTask: vi.fn(),
    ...extra,
  };
}
const question = (
  id = "question",
  research_id = "research",
): ResearchQuestion =>
  ({
    id,
    research_id,
    origin: { task_id: "original", generation: 2 },
    question: "是否保留这组语言的原缺失记录？",
    blocking: true,
    created_at: "2026-10-24T10:02:00Z",
  }) as ResearchQuestion;
beforeEach(() => {
  questions.mockReset().mockResolvedValue([]);
  localStorage.clear();
});
function openDetails() {
  fireEvent.click(screen.getByRole("button", { name: "工作详情" }));
  return within(screen.getByRole("region", { name: "工作状态" }));
}
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function readAt(at: string) {
  vi.spyOn(Date, "now").mockReturnValue(Date.parse(at));
}

it("leaves the work surface clear before the first task and shows its first submission immediately", async () => {
  const empty = props({ task: undefined, tasks: [] });
  empty.study.server.delegations = [];
  const view = render(<ResearchWorkStatus {...empty} />);
  await act(async () => {});
  expect(screen.queryByRole("region", { name: "当前研究工作" })).toBeNull();
  view.rerender(<ResearchWorkStatus {...empty} submitting />);
  expect(screen.getByRole("status").textContent).toContain("正在确认发送");
  view.rerender(<ResearchWorkStatus {...empty} connectionError="连接中断" />);
  expect(screen.getByRole("status").textContent).toContain(
    "暂时无法确认工作状态",
  );
});

it("announces a readable table from the HUD while the discussion is closed", async () => {
  const current = task("current", "running", {
    products: [
      {
        label: "区间比较",
        artifact_category: "table",
        target: { kind: "code", id: "run", artifact_name: "intervals" },
      },
    ],
  });
  const options = props({ task: current, tasks: [current] });
  const view = render(
    <ResearchWorkStatus {...options} />,
  );
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toBe("1 张数表可查看");
  fireEvent.click(screen.getByRole("button", { name: "打开对应讨论" }));
  expect(options.onOpenTask).toHaveBeenCalled();
  view.rerender(<ResearchWorkStatus {...options} visibleDiscussionId={current.id} />);
  expect(screen.queryByText("1 张数表可查看")).toBeNull();
});

it("keeps remaining work distinct from a readable stage and opens that stage's exact table", async () => {
  const onOpenProduct = vi.fn();
  const values = props({ visibleDiscussionId: "current", onOpenProduct });
  values.study.server.delegations = [delegation({ requested_outputs: ["table", "report"] })];
  const table = { kind: "code", id: "original", artifact_name: "counts.csv" };
  const stage = {
    id: 1, generation: 1, at: "2026-11-19T07:45:00Z", kind: "progress",
    data: {
      disposition: "continue", text: "[先看表](E1.table1)",
      reply_links: { "E1.table1": { kind: "evidence", id: table.id, location: table } },
    },
  };
  const view = render(<ResearchWorkStatus {...values} activity={{ ...values.activity, events: [stage] }} />);
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toBe("阶段答复已发，研究报告待交付");
  expect(screen.queryByText("本轮处理中")).toBeNull();
  const details = openDetails();
  fireEvent.click(details.getByRole("button", { name: /先看表/ }));
  expect(onOpenProduct).toHaveBeenCalledWith(table);
  expect(screen.queryByRole("region", { name: "工作状态" })).toBeNull();
  view.rerender(<ResearchWorkStatus {...values}
    activity={{ ...values.activity, events: [{ ...stage, generation: 2 }] }} />);
  expect(screen.queryByText(/阶段答复已发/)).toBeNull();
});

it("keeps the last research receipt distinct from repeated model heartbeats and rereads", async () => {
  const t = Date.parse("2026-10-24T10:00:00Z");
  const time = (sec: number) => new Date(t + sec * 1000).toISOString();
  readAt(time(860));
  const values = props({ visibleDiscussionId: "current" });
  const sample = {
    id: 1, generation: 1, at: time(2), kind: "tool_completed",
    data: { tool: "data.connections", status: "ok",
      common_sample: { count: 12, unit: "original_society", sample_ref: "sample:people" } },
  };
  const events = [
    sample,
    { id: 2, generation: 1, at: time(10), kind: "code_work", data: { status: "succeeded" } },
    { ...sample, id: 3, at: time(12) },
    ...Array.from({ length: 28 }, (_, i) => ({
      id: i + 4, generation: 1, kind: "model_progress", at: time(40 + 30 * i), data: { state: "responding" },
    })),
  ];
  const view = render(<ResearchWorkStatus {...values} activity={{ ...values.activity, events }} />);
  await act(async () => {});
  expect(screen.getByText(/完成计算$/).querySelector("time")?.dateTime).toBe(time(10));
  const details = openDetails();
  expect(details.getByText(/^完成计算/).querySelector("time")?.dateTime).toBe(time(10));
  expect(details.getByText(/最近连接记录/).querySelector("time")?.dateTime).toBe(time(850));
  expect(details.queryByText(/暂时没有新进展/)).toBeNull();
  view.rerender(<ResearchWorkStatus {...values} activity={{ ...values.activity, events: [...events,
    { id: 32, generation: 1, at: time(857), kind: "tool_started", data: { tool: "chart.save" } },
    { id: 33, generation: 1, at: time(858), kind: "tool_completed", data: { status: "error", tool: "chart.save" } },
    { id: 34, generation: 0, at: time(859), kind: "tool_completed", data: { status: "ok", tool: "chart.save" } },
  ] }} />);
  expect(details.getByText(/^完成计算/).querySelector("time")?.dateTime).toBe(time(10));
});

it("keeps the source population reachable from work details when the conversation is closed", async () => {
  const onOpenProduct = vi.fn();
  const values = props({ onOpenProduct });
  const events = [
    { id: 1, generation: 1, at: "2026-10-24T10:00:00Z", kind: "tool_completed",
      data: { status: "ok", tool: "exploration.sample", common_sample: {
        count: 12, unit: "original_society", sample_ref: "sample:societies",
      } } },
    { id: 2, generation: 1, at: "2026-10-24T10:00:03Z", kind: "work_intent",
      data: { scope: "step", text: "需要核对记录的年份能否直接比较。" } },
  ];
  render(<ResearchWorkStatus {...values} activity={{ ...values.activity, events }} />);
  await act(async () => {});
  const details = openDetails();
  expect(details.getByText("需要核对记录的年份能否直接比较。")).toBeTruthy();
  fireEvent.click(details.getByRole("button", { name: /查看样本，共同样本有 12 条社会记录/ }));
  expect(onOpenProduct).toHaveBeenCalledWith({ kind: "common_sample", id: "sample:societies" });
  expect(screen.queryByRole("region", { name: "工作状态" })).toBeNull();
});

it("stops announcing ongoing work as soon as the final event reaches the HUD", async () => {
  const values = props({ visibleDiscussionId: "current" });
  const events = [
    { id: 1, generation: 1, at: "2026-10-24T10:00:00Z", kind: "progress", data: { disposition: "continue", text: "已完成取样。" } },
    { id: 2, generation: 1, at: "2026-10-24T10:00:03Z", kind: "result",
      data: { disposition: "deliver", text: "还需排除同一社会的重复记录。", stage_revision: { event_id: 1, reason: "存在重复记录。" } } },
  ];
  render(<ResearchWorkStatus {...values} activity={{ ...values.activity, events }} />);
  await act(async () => {});
  expect(screen.queryByText(/正在继续研究|等待下一步进展/)).toBeNull();
  expect(screen.getByRole("status").textContent).toContain("本阶段已完成");
  const details = openDetails();
  expect(details.queryByText("已完成取样。")).toBeNull();
  expect(details.getByText("还需排除同一社会的重复记录。")).toBeTruthy();
});

it("distinguishes a quiet connection and a readable interrupted result in the HUD", async () => {
  const current = task("current", "running", {
    products: [{ label: "成员", artifact_category: "table", target: {kind: "code", id: "run", artifact_name: "members.csv"} }],
  });
  const values = props({ task: current, tasks: [current] });
  values.study.server.delegations = [];
  readAt("2026-11-19T07:47:00Z");
  const event = {
    id: 1, generation: 1, at: "2026-11-19T07:45:00Z",
    kind: "model_progress", data: { state: "retrying", code: "provider_connection" },
  };
  const view = render(<ResearchWorkStatus {...values} activity={{ ...values.activity, events: [event] }} />);
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toContain("尚未恢复响应");
  expect(screen.getByRole("region", { name: "当前研究工作" }).dataset.state).toBe("waiting");
  const interrupted = { ...current, status: "interrupted" as const };
  view.rerender(<ResearchWorkStatus {...values} task={interrupted} tasks={[interrupted]} />);
  expect(screen.getByRole("status").textContent).toContain("本轮已中断，1 张数表仍可查看");
});

it("shows confirmed model retry and script edit in the HUD with the discussion closed", async () => {
  const current = task("current", "running", {
    products: [
      {
        label: "区间比较",
        target: { kind: "code", id: "run", artifact_name: "intervals.csv" },
      },
    ],
  });
  const values = props({ task: current, tasks: [current] });
  const at = "2026-11-19T07:45:00Z";
  readAt(at);
  const retry = {
    id: 1,
    generation: 1,
    at,
    kind: "model_progress",
    data: { state: "retrying", code: "provider_connection" },
  };
  const edit = {
    id: 2,
    generation: 1,
    at,
    kind: "tool_started",
    data: { tool: "code.edit", arguments: { name: "analysis.py" } },
  };
  const view = render(
    <ResearchWorkStatus
      {...values}
      activity={{ ...values.activity, events: [retry] }}
    />,
  );
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toBe(
    "模型连接中断，正在自动重试",
  );
  view.rerender(
    <ResearchWorkStatus
      {...values}
      activity={{ ...values.activity, events: [retry, edit] }}
    />,
  );
  expect(screen.getByRole("status").textContent).toBe(
    "编辑研究脚本（analysis.py）",
  );
});

it("resumes the stopped research delegation from the HUD", async () => {
  const stopped = task("current", "stopped", {
    generation: 2,
    delegation_id: "delegation",
    background_delivery: true,
  });
  const onContinueTask = vi.fn();
  const onResumeDelegation = vi.fn().mockResolvedValue(undefined);
  const config = props({
    task: stopped,
    tasks: [stopped],
    onContinueTask,
    onResumeDelegation,
  });
  config.study.server.delegations = [delegation({ status: "stopped" })];
  render(<ResearchWorkStatus {...config} />);
  await act(async () =>
    fireEvent.click(screen.getByRole("button", { name: "继续" })),
  );
  expect(onResumeDelegation).toHaveBeenCalledExactlyOnceWith("delegation");
  expect(onContinueTask).not.toHaveBeenCalled();
});

it("leaves the live phase to the visible discussion and retains controls and unresolved states", async () => {
  const view = render(
    <ResearchWorkStatus {...props({ visibleDiscussionId: "current" })} />,
  );
  await act(async () => {});
  const hud = within(screen.getByRole("region", { name: "当前研究工作" }));
  expect(hud.getByText("本轮处理中")).toBeTruthy();
  expect(hud.getByText(/发起$/).getAttribute("datetime")).toBe("2026-10-24T10:00:00Z");
  expect(hud.queryByRole("status")).toBeNull();
  expect(hud.queryByText("核对实际材料并解释")).toBeNull();
  expect(hud.getByRole("button", { name: "工作详情" })).toBeTruthy();
  expect(hud.queryByRole("button", { name: "打开对应讨论" })).toBeNull();
  view.rerender(
    <ResearchWorkStatus
      {...props({
        visibleDiscussionId: "current",
        task: task("current", "failed", { error: "Calculation failed" }),
      })}
    />,
  );
  expect(screen.getByText("任务失败")).toBeTruthy();
  expect(screen.getByRole("button", { name: "工作详情" })).toBeTruthy();
  view.rerender(
    <ResearchWorkStatus
      {...props({
        visibleDiscussionId: "current",
        task: task("current", "waiting_for_input"),
      })}
    />,
  );
  expect(screen.getByText("等待补充回答")).toBeTruthy();
});

it("pairs the blocking question with its answer control without a second announcement", async () => {
  const current = task("original", "waiting_for_input", { generation: 2 });
  questions.mockResolvedValue([question()]);
  render(<ResearchWorkStatus {...props({ task: current, tasks: [current], visibleDiscussionId: current.id })} />);
  await screen.findByRole("button", { name: "有 1 项待回答" });
  expect(screen.getByText(question().question)).toBeTruthy();
  expect(screen.queryByRole("status")).toBeNull();
});

it("keeps the failed discussion primary while its worker continues", async () => {
  const failed = task("current", "failed", { error: "数据库暂时繁忙" });
  const worker = task("review", "running", {
    parent_id: failed.id,
    worker: { title: "独立核查", parent_task_id: failed.id },
  });
  render(
    <ResearchWorkStatus
      {...props({
        task: failed,
        tasks: [failed],
        workerTasks: [worker],
      })}
    />,
  );
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toBe("任务失败");
  expect(screen.getByText("研究子任务进行中")).toBeTruthy();
});

it("selects the active continuation instead of a stopped predecessor or an old failed discussion", () => {
  const predecessor = task("old", "stopped", {
    delegation_id: "delegation",
    updated_at: "2026-10-24T12:00:00Z",
  });
  const current = task("current", "running", {
    parent_id: "old",
    delegation_id: "delegation",
    created_at: "2026-10-24T11:00:00Z",
  });
  expect(selectCurrentTask([predecessor, current], [delegation()])).toBe(
    current,
  );
  expect(
    selectCurrentTask([task("failed", "failed"), current], [delegation()]),
  ).toBe(current);
});

it("does not revive a superseded active parent when the newer continuation completed", () => {
  const parent = task("old", "waiting_for_input");
  const current = task("current", "succeeded", {
    parent_id: parent.id,
    created_at: "2026-10-24T11:00:00Z",
  });
  expect(selectCurrentTask([current, parent], [])).toBe(current);
  expect(selectCurrentTask([], [])).toBeUndefined();
});

it("keeps work status and original discussion without listing internal tool operations", async () => {
  readAt("2026-10-24T10:01:10Z");
  const values = props({
    activity: {
      events: [
        {
          id: 1,
          generation: 1,
          kind: "model_completed",
          at: "2026-10-24T10:01:00Z",
          data: {
            messages: ["先读定义。", "已完成定义核对，接下来检查覆盖。"],
            response: { reasoning: "PRIVATE" },
          },
        },
        {
          id: 2,
          generation: 1,
          kind: "tool_started",
          at: "2026-10-24T10:01:10Z",
          data: { tool: "variables.read", arguments: { ids: ["db:one"] } },
        },
      ],
      error: false,
      retry: vi.fn(),
    },
  });
  const view = render(<ResearchWorkStatus {...values} />);
  await act(async () => {});
  expect(screen.queryByText("已完成定义核对，接下来检查覆盖。")).toBeNull();
  expect(screen.queryByText("研究进展")).toBeNull();
  expect(screen.getByRole("status").textContent).toBe("核查测量定义");
  const details = openDetails();
  expect(details.getByText("已完成定义核对，接下来检查覆盖。")).toBeTruthy();
  expect(screen.queryByText("先读定义。")).toBeNull();
  expect(details.getByText("核查测量定义")).toBeTruthy();
  expect(
    view.container.querySelector(".research-work-line")?.textContent,
  ).toContain("核查测量定义");
  expect(screen.queryByText(/PRIVATE/)).toBeNull();
  expect(screen.queryByText(/操作记录/)).toBeNull();
  expect(screen.queryByText("研究社会环境与语言结构")).toBeNull();
  expect(screen.queryByLabelText("需留意的操作")).toBeNull();
  expect(screen.getAllByRole("button", { name: "打开对应讨论" })).toHaveLength(
    1,
  );
  expect(details.queryByRole("button", { name: "打开对应讨论" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "打开对应讨论" }));
  expect(values.onOpenTask).toHaveBeenCalledWith("current");
});

it("shows the committed report wait before the task list refreshes and switches on continuation", async () => {
  readAt("2026-11-19T07:45:00Z");
  const values = props({ onStopTask: vi.fn() });
  const at = "2026-11-19T07:45:00Z";
  const view = render(
    <ResearchWorkStatus
      {...values}
      activity={{
        ...values.activity,
        events: [
          {
            id: 1,
            generation: 1,
            at,
            kind: "result",
            data: {
              disposition: "wait_background",
              report_review_wait: {
                report_id: "draft",
                worker_ids: ["review"],
              },
            },
          },
        ],
      }}
    />,
  );
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toBe(
    "报告草稿已保存，等待独立审阅",
  );
  expect(screen.queryByRole("button", { name: "停止" })).toBeNull();
  view.rerender(
    <ResearchWorkStatus
      {...values}
      task={task("continuation", "running", { origin: "host_continuation" })}
      activity={{
        ...values.activity,
        events: [
          {
            id: 2,
            generation: 1,
            at,
            kind: "tool_started",
            data: {
              tool: "research.worker.read",
            },
          },
        ],
      }}
    />,
  );
  expect(screen.getByRole("status").textContent).toBe("查看分项研究进展");
  expect(screen.queryByText("报告草稿已保存，等待独立审阅")).toBeNull();
});

it("renders a shared task and delegation failure reason once", async () => {
  const values = props({
    task: task("current", "failed", {
      delegation_id: "delegation",
      error: "保存操作记录失败",
    }),
    study: {
      server: {
        id: "research",
        version: 2,
        delegations: [
          delegation({ status: "failed", feedback: " 保存操作记录失败 " }),
        ],
      },
    } as unknown as Study,
  });
  render(<ResearchWorkStatus {...values} />);
  await act(async () => {});
  expect(screen.getByText("任务失败")).toBeTruthy();
  expect(
    screen
      .getAllByRole("button")
      .map((button) => button.getAttribute("aria-label") ?? button.textContent),
  ).toEqual(["收起工作状态", "打开对应讨论", "工作详情"]);
  const details = openDetails();
  expect(details.getAllByRole("alert")).toHaveLength(1);
  expect(details.getByRole("alert").textContent).toBe("保存操作记录失败");
});

it("retries a failed task beside the HUD status and preserves a rejected recovery", async () => {
  const failed = task("current", "failed", { error: "保存操作记录失败" });
  const onContinueTask = vi.fn().mockRejectedValueOnce(new Error("稍后再试"));
  const view = render(
    <ResearchWorkStatus {...props({ task: failed, onContinueTask })} />,
  );
  await act(async () => {});
  const statusRow = screen.getByRole("status").parentElement!;
  const retry = within(statusRow).getByRole("button", { name: "重试" });
  fireEvent.click(retry);
  expect(retry).toHaveProperty("disabled", true);
  fireEvent.click(retry);
  await act(async () => {});
  expect(onContinueTask).toHaveBeenCalledExactlyOnceWith(failed);
  expect(screen.getByRole("alert").textContent).toBe("重试失败");
  expect(openDetails().getByText("重试失败。稍后再试")).toBeTruthy();
  const stopped = task("current", "stopped", { generation: 2 });
  view.rerender(
    <ResearchWorkStatus {...props({ task: stopped, onContinueTask })} />,
  );
  fireEvent.click(within(statusRow).getByRole("button", { name: "继续" }));
  await act(async () => {});
  expect(onContinueTask).toHaveBeenLastCalledWith(stopped);
});

it("shows task failure alongside ready original inputs without pretending to wait for a scientific answer", async () => {
  const values = props({
    task: task("current", "failed", {
      delegation_id: "delegation",
      error: "保存操作记录失败",
    }),
    study: {
      server: {
        id: "research",
        version: 2,
        delegations: [
          delegation({
            status: "failed",
          }),
        ],
      },
    } as unknown as Study,
    codeRuns: [run("original", "succeeded")],
  });
  render(<ResearchWorkStatus {...values} />);
  await act(async () => {});
  const details = openDetails();
  expect(details.getByRole("status").textContent).toBe(
    "研究任务失败，尚未完成",
  );
  expect(details.getByRole("alert").textContent).toContain("保存操作记录失败");
  expect(screen.queryByText("助手正在等后台结果")).toBeNull();
  expect(screen.queryByText(/等待补充回答/)).toBeNull();
  expect(screen.queryByRole("button", { name: "回答此问题" })).toBeNull();
});

it("shows both completed calculations from a waiting turn without borrowing other saved results", async () => {
  const current = task("current", "succeeded", { result: waiting("a", "b") });
  render(
    <ResearchWorkStatus
      {...props({
        task: current,
        tasks: [current],
        codeRuns: [
          run("a", "succeeded", "第一组"),
          run("b", "succeeded", "第二组"),
          run("third", "failed", "无关失败"),
        ],
      })}
    />,
  );
  await act(async () => {});
  const details = openDetails();
  const linked = details.getByLabelText("本次等待的计算结果");
  expect(linked.children).toHaveLength(2);
  expect(linked.textContent).toContain("第一组");
  expect(linked.textContent).toContain("第二组");
  expect(details.queryByText(/无关失败/)).toBeNull();
  expect(details.getByRole("status").textContent).toBe("本轮等待的计算已完成，等待助手继续");
});
it("opens the original task and exact pending question, including a different discussion", async () => {
  questions.mockResolvedValue([question()]);
  const values = props();
  render(<ResearchWorkStatus {...values} />);
  await act(async () => {});
  openDetails();
  expect(screen.getByLabelText("待回答的研究问题").textContent).toContain(
    "原缺失记录",
  );
  fireEvent.click(screen.getByRole("button", { name: "回答此问题" }));
  expect(values.onOpenTask).toHaveBeenCalledWith("original", "question");
  expect(questions).toHaveBeenCalledWith("research", expect.any(AbortSignal));
});

it("does not let historical code failures or failed delegation feedback override an active continuation", async () => {
  const values = props({
    study: {
      server: {
        id: "research",
        version: 1,
        delegations: [
          delegation({ status: "failed", feedback: "过往代码失败" }),
        ],
      },
    } as unknown as Study,
    codeRuns: [
      { id: "old", status: "failed", error: "历史失败", title: "旧分析" },
    ] as ResearchWorkStatusProps["codeRuns"],
  });
  render(<ResearchWorkStatus {...values} />);
  await act(async () => {});
  expect(screen.getAllByRole("status")[0].textContent).toBe("正在处理当前讨论");
  expect(screen.queryByText(/历史失败|过往代码失败/)).toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("does not carry stale failure feedback into a task now waiting for a reply", async () => {
  questions.mockResolvedValue([question("question", "research")]);
  const p = props({
    task: task("current", "waiting_for_input"),
    study: {
      server: {
        id: "research",
        version: 1,
        materials: [],
        delegations: [
          delegation({ status: "failed", feedback: "之前的保存失败" }),
        ],
      },
    } as unknown as Study,
  });
  render(<ResearchWorkStatus {...p} />);
  await screen.findByRole("button", { name: "有 1 项待回答" });
  openDetails();
  expect(screen.queryByText("之前的保存失败")).toBeNull();
  expect(
    within(screen.getByRole("region", { name: "工作状态" })).getByRole("status")
      .textContent,
  ).toContain("等待补充回答");
});

it("keeps failed reads explicit, preserves received messages, and allows a read-only retry", async () => {
  questions.mockRejectedValueOnce(new Error("offline"));
  const retry = vi.fn();
  const values = props({
    task: task("current", "succeeded", {
      result: { text: "已保存描述与图形。" } as Task["result"],
    }),
    activity: {
      events: [],
      error: true,
      lastUpdatedAt: "2026-10-24T10:01:00Z",
      retry,
    },
  });
  render(<ResearchWorkStatus {...values} />);
  await act(async () => {});
  expect(screen.queryByText("已保存描述与图形。")).toBeNull();
  expect(screen.getByText("待答状态待确认")).toBeTruthy();
  const status = screen.getByText(/暂时无法确认工作状态/);
  expect(status.textContent).toContain("上次更新");
  expect(status.querySelector("time")?.dateTime).toBe("2026-10-24T10:01:00Z");
  const details = openDetails();
  expect(details.getByText("已保存描述与图形。")).toBeTruthy();
  expect(details.getAllByRole("alert")).toHaveLength(2);
  expect(screen.getByText(/不能确认是否仍有未答问题/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "重试读取进展" }));
  expect(retry).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button", { name: "重试读取问题" }));
  await act(async () => {});
  expect(questions).toHaveBeenCalledTimes(2);
  expect(screen.queryByText(/不能确认是否仍有未答问题/)).toBeNull();
});

it("does not reuse a failed calculation from another task or research", async () => {
  const current = task("current", "succeeded", {
    generation: 2,
    result: waiting("new"),
  });
  render(
    <ResearchWorkStatus
      {...props({
        task: current,
        tasks: [current],
        codeRuns: [
          run("prior", "failed"),
          { ...run("new", "failed"), research_id: "other" },
        ],
      })}
    />,
  );
  await act(async () => {});
  const details = openDetails();
  expect(details.queryByLabelText("本次等待的计算结果")).toBeNull();
  expect(details.getByRole("status").textContent).toBe("助手正在等后台结果");
});
it("discards late questions from the previous research and refreshes pending questions on saved changes", async () => {
  let resolve!: (value: ResearchQuestion[]) => void;
  questions.mockImplementationOnce(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  const values = props();
  const view = render(<ResearchWorkStatus {...values} />);
  view.rerender(
    <ResearchWorkStatus
      {...values}
      study={
        {
          server: { id: "other", version: 1, delegations: [] },
        } as unknown as Study
      }
      task={undefined}
      tasks={[]}
    />,
  );
  await act(async () => resolve([question()]));
  expect(screen.queryByText(/原缺失记录/)).toBeNull();
  expect(
    screen.queryByRole("button", {
      name: "回答此问题",
    }),
  ).toBeNull();
  view.rerender(
    <ResearchWorkStatus
      {...values}
      study={
        {
          server: { id: "other", version: 2, delegations: [] },
        } as unknown as Study
      }
      task={undefined}
      tasks={[]}
    />,
  );
  await act(async () => {});
  expect(questions).toHaveBeenCalledTimes(3);
});

it("keeps multiple questions and full messages out of the bar while preserving every original question entry", async () => {
  const first = question("first");
  const second = {
    ...question("second"),
    origin: { ...first.origin, task_id: "another", generation: 1 },
    question: "另一项需要确认的范围？",
  };
  questions.mockResolvedValue([first, second]);
  const values = props({
    codeRuns: [run("run", "running")],
    activity: {
      events: [
        {
          id: 1,
          generation: 1,
          kind: "model_completed",
          at: "2026-10-24T10:01:00Z",
          data: { messages: ["完整说明".repeat(100)] },
        },
      ],
      error: false,
      retry: vi.fn(),
    },
  });
  values.onOpenTask = vi.fn(() => {
    expect(screen.queryByRole("region", { name: "工作状态" })).toBeNull();
  });
  render(<ResearchWorkStatus {...values} />);
  await screen.findByText("有 2 项待回答");
  expect(
    screen
      .getAllByRole("button")
      .map((button) => button.getAttribute("aria-label") ?? button.textContent),
  ).toEqual(["收起工作状态", "有 2 项待回答", "打开对应讨论", "工作详情"]);
  expect(screen.getByText("后台 1 项")).toBeTruthy();
  expect(screen.queryByText(first.question)).toBeNull();
  expect(screen.queryByLabelText("最新助手说明")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "有 2 项待回答" }));
  const details = within(screen.getByRole("region", { name: "工作状态" }));
  expect(details.getByLabelText("最新助手说明").textContent).toBe(
    "完整说明".repeat(100),
  );
  const entries = details.getByRole("group", { name: "待回答的研究问题" });
  fireEvent.click(
    within(entries).getByRole("button", {
      name: "回答此问题",
      description: second.question,
    }),
  );
  expect(values.onOpenTask).toHaveBeenCalledWith("another", "second");
  expect(screen.queryByRole("region", { name: "工作状态" })).toBeNull();
  openDetails();
  fireEvent.click(
    within(screen.getByRole("region", { name: "工作状态" })).getAllByRole(
      "button",
      {
        name: "回答此问题",
      },
    )[0],
  );
  expect(values.onOpenTask).toHaveBeenCalledWith("original", "first");
});

it.each([
  ["failed", "失败", "原计算无法读取保存输入"],
  ["timed_out", "已超时", "Code execution exceeded its time limit"],
] as const)("flags %s on a bound background run and keeps the full reason in details", async (status, label, reason) => {
  const current = task("current", "succeeded", {
    delegation_id: "delegation",
    result: waiting("run"),
  });
  questions.mockResolvedValue([question()]);
  const values = props({
    task: current,
    tasks: [current],
    study: {
      server: {
        id: "research",
        version: 1,
        delegations: [delegation({ status: "waiting" })],
      },
    } as unknown as Study,
    codeRuns: [run("run", status, "样本核查", reason)],
  });
  render(<ResearchWorkStatus {...values} />);
  await screen.findByRole("button", { name: "有 1 项待回答" });
  expect(screen.queryByText((text) => text.includes(reason))).toBeNull();
  expect(screen.getByText("后台计算未成功")).toBeTruthy();
  expect(
    screen
      .getAllByRole("button")
      .map((button) => button.getAttribute("aria-label") ?? button.textContent),
  ).toEqual(["收起工作状态", "有 1 项待回答", "打开对应讨论", "工作详情"]);
  const details = openDetails();
  const results = within(details.getByLabelText("本次等待的计算结果"));
  expect(results.getByText("样本核查")).toBeTruthy();
  expect(results.getByText(`${label}。${reason}`)).toBeTruthy();
  expect(screen.queryByText("助手正在等后台结果")).toBeNull();
});

it("keeps a stopped calculation and a separate pending question visible together", async () => {
  const current = task("current", "succeeded", {
    delegation_id: "delegation",
    result: waiting("run"),
  });
  questions.mockResolvedValue([question()]);
  const values = props({
    task: current,
    tasks: [current],
    visibleDiscussionId: "current",
    study: {
      server: {
        id: "research",
        version: 1,
        delegations: [delegation({ status: "waiting" })],
      },
    } as unknown as Study,
    codeRuns: [run("run", "stopped")],
  });
  render(<ResearchWorkStatus {...values} />);
  await screen.findByRole("button", { name: "有 1 项待回答" });
  expect(screen.getByText("后台计算已停止")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "后台计算已停止" })).toBeNull();
  const dialog = openDetails();
  expect(dialog.getByRole("status").textContent).toBe("后台计算已停止");
  expect(dialog.queryByText("助手正在等后台结果")).toBeNull();
  fireEvent.click(dialog.getByRole("button", { name: "回答此问题" }));
  expect(values.onOpenTask).toHaveBeenCalledWith("original", "question");
});

it("shows queued code while the loop is waiting and never calls it completed", async () => {
  const current = task("current", "succeeded", {
    delegation_id: "delegation",
    result: {
      disposition: "wait_background",
      text: "计算已排队。",
    } as Task["result"],
  });
  render(
    <ResearchWorkStatus
      {...props({
        task: current,
        tasks: [current],
        codeRuns: [run("code", "queued")],
      })}
    />,
  );
  expect(await screen.findByText("计算排队中")).toBeTruthy();
  const dialog = openDetails();
  expect(dialog.getByLabelText("后台工作").textContent).toMatch(/样本检查\s*计算排队中/);
});

it("keeps a local answer separate from completing the unfinished research", async () => {
  const current = task("current", "succeeded", {
    delegation_id: "delegation",
    result: { disposition: "answer", text: "这是原来的图。" } as Task["result"],
  });
  render(
    <ResearchWorkStatus {...props({ task: current, tasks: [current] })} />,
  );
  expect(await screen.findByText("本次答复已完成，研究尚未结束")).toBeTruthy();
  expect(screen.queryByText("研究正在推进")).toBeNull();
  expect(screen.queryByText("研究已交付")).toBeNull();
});

it("lets an optional expert question remain visible while independent work continues", async () => {
  questions.mockResolvedValue([{ ...question(), blocking: false }]);
  render(<ResearchWorkStatus {...props()} />);
  await screen.findByText("有 1 项待回答");
  const dialog = openDetails();
  expect(dialog.getByText("正在处理当前讨论")).toBeTruthy();
  expect(
    dialog.getByRole("button", { name: "补充意见（可稍后）" }),
  ).toBeTruthy();
  expect(dialog.queryByText("等待补充回答")).toBeNull();
});

it("keeps a worker out of the main conversation and exposes its actual background state", async () => {
  const parent = task("main", "succeeded", {
    result: { disposition: "wait_background" },
  });
  const worker = task("worker", "running", {
    parent_id: parent.id,
    created_at: "2026-10-24T12:00:00Z",
    worker: { title: "核查测量定义", parent_task_id: parent.id },
  });
  expect(selectCurrentTask([parent, worker], [])).toBe(parent);
  const view = render(
    <ResearchWorkStatus
      {...props({
        task: parent,
        tasks: [parent],
        workerTasks: [worker],
        visibleDiscussionId: parent.id,
      })}
    />,
  );
  expect(screen.getByText("后台 1 项")).toBeTruthy();
  openDetails();
  fireEvent.click(screen.getByText("后台子任务"));
  fireEvent.click(screen.getByRole("button", { name: /核查测量定义 ·/ }));
  expect(screen.getByLabelText("研究子任务").textContent).toContain(
    "核查测量定义",
  );
  view.rerender(
    <ResearchWorkStatus
      {...props({
        task: parent,
        tasks: [parent],
        workerTasks: [
          { ...worker, status: "failed", error: "一份原文无法读取" },
        ],
        visibleDiscussionId: parent.id,
      })}
    />,
  );
  expect(screen.queryByText(/工作待核查/)).toBeNull();
  expect(screen.getByText("一份原文无法读取")).toBeTruthy();
  expect(screen.queryByText("任务失败")).toBeNull();
});

it("keeps unresolved scientific review visible and shows its actual treatment", () => {
  const parent = task("main", "succeeded", {
    result: { disposition: "answer" },
  });
  const reviewer = task("review", "succeeded", {
    worker: {
      title: "独立科学审阅",
      review: { nodes: { finding: "current" } },
    },
    reviewer_initial: { summary: "需要核对测量定义" },
    result: {
      disposition: "answer",
      worker_output: {
        summary: "定义限制解释范围。",
        review_concerns: [
          {
            question: "这里测量的是规范吗？",
            possible_answer_change: "结论只能指向规范。",
          },
        ],
      },
    },
  });
  const view = render(
    <ResearchWorkStatus
      {...props({
        task: parent,
        tasks: [parent],
        workerTasks: [
          reviewer,
          task("other-worker", "running", {
            worker: { title: "独立读取", parent_task_id: parent.id },
            parent_id: parent.id,
          }),
        ],
        visibleDiscussionId: parent.id,
      })}
    />,
  );
  expect(screen.getByText("后台 1 项")).toBeTruthy();
  expect(screen.queryByText(/工作待核查/)).toBeNull();
  expect(screen.getAllByRole("button", { name: "工作详情" })).toHaveLength(1);
  openDetails();
  expect(screen.getByLabelText("研究子任务")).toHaveProperty("open", false);
  expect(screen.queryByText("这里测量的是规范吗？")).toBeNull();
  fireEvent.click(screen.getByText("后台子任务"));
  fireEvent.click(screen.getByRole("button", { name: /独立科学审阅 ·/ }));
  expect(screen.getByText("这里测量的是规范吗？")).toBeTruthy();
  expect(screen.queryByText("任务失败")).toBeNull();
  view.rerender(
    <ResearchWorkStatus
      {...props({
        task: parent,
        tasks: [parent],
        workerTasks: [
          {
            ...reviewer,
            review_resolution: { summary: "已依据定义收窄结论。" },
          },
        ],
      })}
    />,
  );
  expect(screen.queryByText(/工作待核查/)).toBeNull();
  expect(screen.getByText("已处理：已依据定义收窄结论。")).toBeTruthy();
});

it("routes a single question immediately while keeping parallel work visible", async () => {
  questions.mockResolvedValue([question()]);
  const values = props({
    codeRuns: [run("parallel", "running")],
  });
  render(<ResearchWorkStatus {...values} />);
  fireEvent.click(await screen.findByRole("button", { name: "有 1 项待回答" }));
  expect(values.onOpenTask).toHaveBeenCalledWith("original", "question");
  expect(screen.queryByRole("region", { name: "工作状态" })).toBeNull();
  expect(screen.getByText("正在处理当前讨论")).toBeTruthy();
  expect(screen.getByText("后台 1 项")).toBeTruthy();
});

it("retires a failed review only through a successful explicit retry or actual resolution", async () => {
  const failed = task("failed-review", "failed", {
    worker: { title: "定义核查", review: {} },
    error: "原读取失败",
  });
  const unrelated = task("other", "succeeded", {
    worker: { title: "定义核查", review: {} },
  });
  const retry = task("retry", "succeeded", {
    worker: { title: "重新读取定义", review: { retry_of: failed.id } },
  });
  const values = props({ workerTasks: [failed, unrelated] });
  const view = render(<ResearchWorkStatus {...values} />);
  await act(async () => {});
  expect(screen.queryByText(/工作待核查/)).toBeNull();
  view.rerender(
    <ResearchWorkStatus {...values} workerTasks={[failed, unrelated, retry]} />,
  );
  expect(screen.queryByText(/工作待核查/)).toBeNull();
  const details = openDetails();
  fireEvent.click(details.getByText("后台子任务"));
  fireEvent.click(
    within(details.getByLabelText("历史工作与处理")).getByRole("button", {
      name: /定义核查 ·/,
    }),
  );
  expect(
    within(details.getByLabelText("历史工作与处理")).getByText("原读取失败"),
  ).toBeTruthy();
});

it("counts only the explicit worker continuation and keeps received work in history", async () => {
  const waiting = task("worker-start", "succeeded", {
    worker: { title: "样本核查", parent_task_id: "current" },
    result: { disposition: "wait_background" },
    worker_continuation_task_id: "worker-next",
  });
  const next = task("worker-next", "running", {
    worker: { title: "样本核查接续", parent_task_id: "current" },
  });
  const values = props({ workerTasks: [waiting, next] });
  const view = render(<ResearchWorkStatus {...values} />);
  await act(async () => {});
  expect(screen.getByText("后台 1 项")).toBeTruthy();
  const details = openDetails();
  fireEvent.click(details.getByText("后台子任务"));
  expect(
    within(details.getByLabelText("历史工作与处理")).getByText(
      /样本核查 · 已接续计算/,
    ),
  ).toBeTruthy();
  view.rerender(
    <ResearchWorkStatus
      {...values}
      workerTasks={[
        waiting,
        {
          ...next,
          status: "succeeded",
          worker_consumed_by: { task_id: "current", generation: 1 },
        },
      ]}
    />,
  );
  expect(screen.queryByText("后台 1 项")).toBeNull();
  expect(screen.getByText(/样本核查接续 · 助手已读取/)).toBeTruthy();
  expect(screen.queryByText(/已采用/)).toBeNull();
});

it("keeps submission, accepted queue and active task distinct", async () => {
  readAt("2026-10-24T10:00:00Z");
  const values = props({ task: undefined, tasks: [], submitting: true });
  const view = render(<ResearchWorkStatus {...values} />);
  expect(screen.getByRole("status").textContent).toBe("正在确认发送");
  const queued = task("new", "queued", { origin: "user" });
  view.rerender(
    <ResearchWorkStatus
      {...values}
      task={queued}
      tasks={[queued]}
      submitting={false}
    />,
  );
  expect(screen.getByRole("status").textContent).toBe("已收到请求，正在排队");
  const running = { ...queued, status: "running" } as Task;
  view.rerender(
    <ResearchWorkStatus
      {...values}
      task={running}
      tasks={[running]}
      submitting={false}
    />,
  );
  expect(screen.getByRole("status").textContent).toBe("正在处理当前讨论");
  await act(async () => {});
});

it("stops the exact current task and distinguishes failed acknowledgement, stopping and stopped", async () => {
  const onStopTask = vi.fn().mockRejectedValueOnce(new Error("停止回执未读到"));
  const values = props({ onStopTask, visibleDiscussionId: "current" });
  const view = render(<ResearchWorkStatus {...values} />);
  fireEvent.click(screen.getByRole("button", { name: "停止" }));
  expect(onStopTask).toHaveBeenCalledWith(values.task);
  expect(
    (screen.getByRole("button", { name: "正在确认停止" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "停止未确认",
  );
  const details = openDetails();
  expect(details.getByText("停止未确认。停止回执未读到")).toBeTruthy();
  fireEvent.click(details.getByRole("button", { name: "收起工作详情" }));
  const stopping = task("current", "stopping");
  view.rerender(
    <ResearchWorkStatus {...values} task={stopping} tasks={[stopping]} />,
  );
  expect(screen.getByRole("status").textContent).toBe("研究任务正在停止");
  expect(screen.queryByRole("button", { name: "停止" })).toBeNull();
  const stopped = task("current", "stopped", { generation: 2 });
  view.rerender(
    <ResearchWorkStatus {...values} task={stopped} tasks={[stopped]} />,
  );
  expect(screen.getByRole("status").textContent).toBe("研究任务已停止");
  expect(screen.queryByRole("alert")).toBeNull();
  await act(async () => {});
});

it("stops only the selected background run while the previous results are being read", async () => {
  const stop = vi.spyOn(codeApi, "stop").mockRejectedValueOnce(new Error("未确认"))
    .mockResolvedValue({status:"stopped"} as Awaited<ReturnType<typeof codeApi.stop>>);
  const current = task("current", "succeeded", { result: waiting("slow","other") });
  const onRefreshRuns = vi.fn();
  const values = props({ task: current, tasks:[current], onRefreshRuns, onStopTask:vi.fn(), codeRuns:[
    run("done", "succeeded", "上次结果"), run("slow", "running", "重复抽样"),
    run("other", "queued", "独立校验"), {...run("foreign", "running", "另一研究"), research_id:"other"},
  ]});
  try {
    render(<ResearchWorkStatus {...values} />);
    const details = openDetails();
    expect(details.queryByText(/另一研究/)).toBeNull();
    const buttons = details.getAllByRole("button", {name:/停止计算/});
    expect(buttons).toHaveLength(2);
    fireEvent.click(details.getByRole("button", {name:"停止计算《重复抽样》"}));
    expect(await details.findByText("未确认")).toBeTruthy();
    expect(onRefreshRuns).not.toHaveBeenCalled();
    await act(async () => fireEvent.click(buttons[0]));
    expect(stop.mock.calls).toEqual([["research","slow"],["research","slow"]]);
    expect(onRefreshRuns).toHaveBeenCalledOnce();
    expect(values.onStopTask).not.toHaveBeenCalled();
  } finally {
    stop.mockRestore();
  }
});
it("keeps completed predictions distinct from checks in progress and an independent question", async () => {
  questions.mockResolvedValue([question()]);
  const current = task("current", "succeeded", {
    result: waiting("pred", "check"),
  });
  const values = props({
    task: current,
    tasks: [current],
    codeRuns: [
      run("pred", "succeeded", "已保存预测"),
      run("check", "running", "后验预测检查"),
    ],
  });
  const view = render(<ResearchWorkStatus {...values} />);
  await screen.findByText("有 1 项待回答");
  expect(screen.getByRole("status").textContent).toBe("正在计算");
  const details = openDetails();
  expect(details.getByRole("status").textContent).toBe("本轮等待 2 项计算，已完成 1 项");
  expect(details.getByLabelText("后台工作").textContent).toContain(
    "后验预测检查",
  );
  expect(details.getByLabelText("本次等待的计算结果").textContent).toContain(
    "已保存预测",
  );
  view.rerender(
    <ResearchWorkStatus
      {...values}
      codeRuns={[
        run("pred", "succeeded", "已保存预测"),
        run("check", "succeeded", "后验预测检查"),
      ]}
    />,
  );
  expect(details.queryByLabelText("后台工作")).toBeNull();
  expect(details.getByLabelText("本次等待的计算结果").children).toHaveLength(2);
  expect(details.getByRole("status").textContent).toBe("本轮等待的计算已完成，等待助手继续");
});
it("opens the finished run while another promised calculation is still pending", async () => {
  const current = task("current", "succeeded", { result: waiting("fit", "check") });
  const onOpenProduct = vi.fn();
  const values = props({
    task: current, tasks: [current], onOpenProduct, onStopTask: vi.fn(),
    codeRuns: [
      run("fit", "succeeded", "两组比较"), run("check", "queued", "汇总结果"),
      run("other", "succeeded", "无关分析"),
    ],
  });
  render(<ResearchWorkStatus {...values} />);
  await act(async () => {});
  const details = openDetails();
  expect(details.queryByText("无关分析")).toBeNull();
  expect(details.queryByRole("button", { name: "查看计算结果《汇总结果》" })).toBeNull();
  fireEvent.click(details.getByRole("button", { name: "查看计算结果《两组比较》" }));
  expect(onOpenProduct).toHaveBeenCalledWith({kind: "code", id: "fit"});
  expect(values.onStopTask).not.toHaveBeenCalled();
});

it("keeps a confirmed pending question actionable while task status is disconnected", async () => {
  questions.mockResolvedValue([question()]);
  const values = props({ connectionError: "任务状态读取断开" });
  render(<ResearchWorkStatus {...values} />);
  const pending = await screen.findByRole("button", { name: "有 1 项待回答" });
  expect(screen.getByRole("status").textContent).toContain(
    "暂时无法确认工作状态",
  );
  expect(screen.queryByText("正在处理当前讨论")).toBeNull();
  fireEvent.click(pending);
  expect(values.onOpenTask).toHaveBeenCalledWith("original", "question");
});

it("keeps the last question available for reading when a later check cannot confirm it is still open", async () => {
  questions
    .mockResolvedValueOnce([question()])
    .mockRejectedValueOnce(new Error("offline"));
  const values = props();
  const view = render(<ResearchWorkStatus {...values} />);
  await screen.findByRole("button", { name: "有 1 项待回答" });
  view.rerender(
    <ResearchWorkStatus
      {...values}
      tasks={[task("current", "waiting_for_input")]}
    />,
  );
  await screen.findByText("待答状态待确认");
  expect(screen.queryByRole("button", { name: "有 1 项待回答" })).toBeNull();
  const details = openDetails();
  expect(details.getByText(question().question)).toBeTruthy();
  expect(details.queryByRole("button", { name: "回答此问题" })).toBeNull();
});

it("separates the original task control from the visible question, by study and attempt", async () => {
  const original = task("current", "running", { origin: "user" });
  const queued = task("followup", "queued", {
    origin: "user", interrupted_work: { task_id: original.id, generation: original.generation },
  });
  const stop = vi.fn().mockResolvedValue(undefined);
  const panel = (others: Task[], visibleDiscussionId = queued.id) => (
    <ResearchWorkStatus {...props({task: original, tasks: [original, ...others],
      visibleDiscussionId, onStopTask: stop})} />
  );
  const view = render(panel([queued]));
  await act(async () => {});
  expect(screen.getByRole("status").textContent).not.toContain("已排队");
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "停止原任务" })));
  expect(stop).toHaveBeenCalledExactlyOnceWith(original);
  view.rerender(panel([queued], original.id));
  expect(screen.getByRole("status").textContent).toBe("追问已排队");
  const stale = { ...queued, interrupted_work: {task_id: original.id, generation: 0} };
  view.rerender(panel([stale, { ...queued, research_id: "other" }]));
  expect(screen.getByRole("button", { name: "停止当前任务" })).toBeTruthy();
  view.rerender(panel([stale, { ...queued, id: "newer" }]));
  expect(screen.getByRole("button", { name: "停止原任务" })).toBeTruthy();
  expect(screen.getByRole("status").textContent).toContain("另有 2 条消息排队中");
});

it("shows the running fit explanation and the queued question in the same HUD line", async () => {
  const explaining = task("explanation", "running", {
    origin: "host_continuation",
    background_delivery: true,
    delegation_id: "fit",
  });
  const question = task("followup", "queued", {
    origin: "user",
    parent_id: explaining.id,
    created_at: "2026-11-18T12:00:00Z",
  });
  const tasks = [explaining, question];
  const delegations = [delegation({ id: "fit", task_id: explaining.id })];
  const selected = selectCurrentTask(tasks, delegations);
  const values = props({ tasks, task: selected });
  values.study.server.delegations = delegations;
  render(<ResearchWorkStatus {...values} />);
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toBe(
    "正在整理后台计算结果，下一条消息已排队",
  );
  const button = screen.getByRole("button", { name: "打开对应讨论" });
  openDetails();
  expect(screen.getByRole("button", { name: "打开对应讨论" })).toBe(button);
  fireEvent.click(button);
  expect(values.onOpenTask).toHaveBeenCalledWith(explaining.id);
});

it("keeps the provider failure visible and leaves retry to the researcher", async () => {
  const failed = task("current", "failed", { error: "模型服务请求受限，请稍后重试。" });
  const onContinueTask = vi.fn();
  render(<ResearchWorkStatus {...props({ task: failed, onContinueTask })} />);
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toContain("任务失败");
  expect(openDetails().getByText(failed.error!)).toBeTruthy();
  expect(onContinueTask).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "重试" }));
  await act(async () => {});
  expect(onContinueTask).toHaveBeenCalledExactlyOnceWith(failed);
});

it("shows the confirmed schema reading in the closed discussion HUD during the next model call", async () => {
  const options = props();
  const at = "2026-12-11T04:19:35Z";
  readAt(at);
  const events = [
    {
      id: 1,
      generation: 1,
      at,
      kind: "tool_started",
      data: { tool: "data.source_schema", arguments: { source: "wals" } },
    },
    {
      id: 2,
      generation: 1,
      at,
      kind: "tool_completed",
      data: { tool: "data.source_schema", status: "ok" },
    },
    {
      id: 3,
      generation: 1,
      at,
      kind: "model_progress",
      data: { state: "accepted" },
    },
  ];
  render(
    <ResearchWorkStatus
      {...options}
      activity={{ ...options.activity, events }}
    />,
  );
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toBe(
    "已读取 WALS 的表和字段目录，正在准备下一步",
  );
});
