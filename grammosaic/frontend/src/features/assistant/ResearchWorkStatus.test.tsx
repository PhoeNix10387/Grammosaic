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
) => ({ id, status, research_id: "research", title, error, background: true }) as Run;
const savedTable = { name: "summary.csv", size: 12, media_type: "text/csv",
  sha256: "digest", url: "/api/original/summary.csv", origin: "execution" as const };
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

it("retires the status button after delivery without closing an open panel or hiding questions", async () => {
  const running = props();
  running.study.server.delegations = [];
  const view = render(<ResearchWorkStatus {...running} />);
  await act(async () => {});
  openDetails();
  const done = task("current", "succeeded");
  const finished = { ...running, task: done, tasks: [done], visibleDiscussionId: done.id };
  view.rerender(<ResearchWorkStatus {...finished} />);
  await act(async () => {});
  fireEvent.click(screen.getByRole("button", {name: "收起工作详情"}));
  expect(screen.queryByRole("button", {name: "工作详情"})).toBeNull();
  questions.mockResolvedValue([question()]);
  view.rerender(<ResearchWorkStatus {...finished} task={{...done, generation: 2}}
    tasks={[{...done, generation: 2}]} />);
  await act(async () => {});
  expect(openDetails().getByRole("button", {name: "回答此问题"})).toBeTruthy();
});

it("does not announce a saved answer as new when switching to its study", async () => {
  const empty = props({task: undefined, tasks: []});
  empty.study.server.delegations = [];
  const view = render(<ResearchWorkStatus {...empty} />);
  await act(async () => {});
  const done = task("earlier", "succeeded");
  view.rerender(<ResearchWorkStatus {...empty} task={done} tasks={[done]} />);
  await act(async () => {});
  expect(screen.queryByRole("button", {name: "工作详情"})).toBeNull();
  expect(screen.queryByRole("status")).toBeNull();
});

it("keeps only a short notice for an answer delivered away from the discussion", async () => {
  const running = props();
  running.study.server.delegations = [];
  const view = render(<ResearchWorkStatus {...running} />);
  await act(async () => {});
  const done = task("current", "succeeded");
  view.rerender(<ResearchWorkStatus {...running} task={done} tasks={[done]} />);
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toContain("本段已完成");
  expect(screen.queryByRole("button", {name: "工作详情"})).toBeNull();
  view.rerender(<ResearchWorkStatus {...running} task={done} tasks={[done]}
    codeRuns={[run("remaining", "running")]} />);
  expect(openDetails().getByLabelText("后台工作")).toBeTruthy();
});

it("announces a readable table from the work status while the discussion is closed", async () => {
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
  openDetails();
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

it("keeps a nested review visible without counting its reply as the main assistant's", async () => {
  const time = (sec: number) => `2026-10-24T10:00:0${sec}Z`;
  readAt(time(5));
  const current = task("current", "running", {
    products: [{ label: "前一次计算", artifact_category: "table",
      target: { kind: "code", id: "run", artifact_name: "intervals" } }],
  });
  const values = props({ task: current, tasks: [current] });
  const events = [
    { id: 1, generation: 1, at: time(1), kind: "model_progress", data: { state: "responding" } },
    { id: 2, generation: 1, at: time(2), kind: "tool_started", data: { tool: "research.review" } },
    { id: 3, generation: 1, at: time(3), kind: "model_completed",
      data: { review_step: "initial", messages: ["private response"] } },
  ];
  const view = render(<ResearchWorkStatus {...values} activity={{ ...values.activity, events }} />);
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toContain("复核助手已回应");
  const details = openDetails();
  expect(details.getByText(/最近连接记录/).querySelector("time")?.dateTime).toBe(time(1));
  expect(details.queryByText(/private|收到复核意见/)).toBeNull();
  view.rerender(<ResearchWorkStatus {...values} activity={{ ...values.activity, events: [...events,
    { id: 4, generation: 1, at: time(4), kind: "tool_completed",
      data: { tool: "research.review", status: "ok", calculation_status: "failed" } },
  ] }} />);
  expect(details.getByText(/^收到复核意见/).querySelector("time")?.dateTime).toBe(time(4));
  expect(details.queryByText(/完成计算|后台工作/)).toBeNull();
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

it("stops announcing ongoing work as soon as the final event reaches the work status", async () => {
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

it("distinguishes a quiet connection and a readable interrupted result in the work status", async () => {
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

it("shows confirmed model retry and script edit in the work status with the discussion closed", async () => {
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

it("resumes the stopped research delegation from the work status", async () => {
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
  const panel = openDetails();
  fireEvent.click(panel.getByText("委托与交付"));
  await panel.findByText("研究社会环境与语言结构");
  expect(panel.queryByRole("button", { name: "继续研究" })).toBeNull();
  expect(panel.queryByRole("button", { name: "查看原工作与交付" })).toBeNull();
  await act(async () =>
    fireEvent.click(screen.getByRole("button", { name: "继续" })),
  );
  expect(onResumeDelegation).toHaveBeenCalledExactlyOnceWith("delegation");
  expect(onContinueTask).not.toHaveBeenCalled();
});

it("shows a single control per active delegation and keeps another discussion reachable", async () => {
  const values = props({ onStopTask: vi.fn() });
  values.study.server.delegations!.push(delegation({
    id: "other", task_id: "different", status: "waiting", request: "核查另一批语言",
  }));
  render(<ResearchWorkStatus {...values} />);
  const panel = openDetails();
  fireEvent.click(panel.getByText("委托与交付"));
  await panel.findByText("核查另一批语言");
  expect(panel.getByRole("button", { name: "停止" }).title).toContain("停止此委托及其后台计算");
  const other = panel.getByText("核查另一批语言").closest(".delegation-item") as HTMLElement;
  expect(panel.getByRole("button", { name: "停止此委托" })).toBe(within(other).getByRole("button", { name: "停止此委托" }));
  fireEvent.click(panel.getByRole("button", { name: "查看原工作与交付" }));
  expect(values.onOpenTask).toHaveBeenCalledExactlyOnceWith("different");
});

it("leaves the live phase to the visible discussion and retains controls and unresolved states", async () => {
  const view = render(
    <ResearchWorkStatus {...props({ visibleDiscussionId: "current" })} />,
  );
  await act(async () => {});
  const work = within(screen.getByRole("region", { name: "当前研究工作" }));
  expect(work.getByText("本轮处理中")).toBeTruthy();
  expect(work.queryByText(/发起$/)).toBeNull();
  expect(work.queryByRole("status")).toBeNull();
  expect(work.queryByText("核对实际材料并解释")).toBeNull();
  expect(work.getByRole("button", { name: "工作详情" })).toBeTruthy();
  expect(work.queryByRole("button", { name: "打开对应讨论" })).toBeNull();
  const details = openDetails();
  expect(details.getByText(/^发起/).querySelector("time")?.dateTime).toBe("2026-10-24T10:00:00Z");
  fireEvent.click(details.getByRole("button", {name: "收起工作详情"}));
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
  await screen.findByText("有 1 项待回答");
  expect(screen.queryByText(question().question)).toBeNull();
  const details = openDetails();
  expect(details.getByText(question().question)).toBeTruthy();
  expect(details.getByRole("button", { name: "回答此问题" })).toBeTruthy();
});

it("keeps a failed discussion primary while its calculation continues", async () => {
  const failed = task("current", "failed", { error: "回复中断" });
  render(
    <ResearchWorkStatus
      {...props({
        task: failed,
        tasks: [failed],
        codeRuns: [run("code", "running")],
      })}
    />,
  );
  expect(await screen.findByText("任务失败")).toBeTruthy();
  expect(screen.getByText("正在计算")).toBeTruthy();
  expect(openDetails().getByLabelText("后台工作").textContent).toContain("样本检查");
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
  expect(view.container.querySelector(".research-work-line")).toBeNull();

  expect(screen.queryByText(/PRIVATE/)).toBeNull();
  expect(screen.queryByText(/操作记录/)).toBeNull();
  expect(screen.queryByText("研究社会环境与语言结构")).toBeNull();
  expect(screen.queryByLabelText("需留意的操作")).toBeNull();
  expect(screen.getAllByRole("button", { name: "打开对应讨论" })).toHaveLength(
    1,
  );
  expect(details.getByRole("button", { name: "打开对应讨论" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "打开对应讨论" }));
  expect(values.onOpenTask).toHaveBeenCalledWith("current");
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
  ).toEqual(["工作详情"]);
  const details = openDetails();
  expect(details.getAllByRole("alert")).toHaveLength(1);
  expect(details.getByRole("alert").textContent).toBe("保存操作记录失败");
  fireEvent.click(details.getByText("委托与交付"));
  await details.findByText("研究社会环境与语言结构");
  expect(details.getAllByText("保存操作记录失败")).toHaveLength(1);
});

it("retries a failed task from work details and preserves a rejected recovery", async () => {
  const failed = task("current", "failed", { error: "保存操作记录失败" });
  const onContinueTask = vi.fn().mockRejectedValueOnce(new Error("稍后再试"));
  const view = render(
    <ResearchWorkStatus {...props({ task: failed, onContinueTask })} />,
  );
  await act(async () => {});
  const details = openDetails();
  const retry = details.getByRole("button", { name: "重试" });

  fireEvent.click(retry);
  expect(retry).toHaveProperty("disabled", true);
  fireEvent.click(retry);
  await act(async () => {});
  expect(onContinueTask).toHaveBeenCalledExactlyOnceWith(failed);
  expect(details.getByText("重试失败。稍后再试")).toBeTruthy();

  const stopped = task("current", "stopped", { generation: 2 });
  view.rerender(
    <ResearchWorkStatus {...props({ task: stopped, onContinueTask })} />,
  );
  fireEvent.click(details.getByRole("button", { name: "继续" }));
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
  await screen.findByText("有 1 项待回答");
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
  ).toEqual(["工作详情"]);
  expect(screen.getByText("后台 1 项")).toBeTruthy();
  expect(screen.queryByText(first.question)).toBeNull();
  expect(screen.queryByLabelText("最新助手说明")).toBeNull();
  openDetails();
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
  ["timed_out", "已超时", "计算超过了指定的运行时限。"],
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
  await screen.findByText("有 1 项待回答");
  expect(screen.queryByText((text) => text.includes(reason))).toBeNull();
  expect(screen.getByText("后台计算未成功")).toBeTruthy();
  expect(
    screen
      .getAllByRole("button")
      .map((button) => button.getAttribute("aria-label") ?? button.textContent),
  ).toEqual(["工作详情"]);
  const details = openDetails();
  const results = within(details.getByLabelText("本次等待的计算结果"));
  expect(results.getByText("样本核查")).toBeTruthy();
  expect(results.getByText(`${label}。${reason}`)).toBeTruthy();
  expect(screen.queryByText("助手正在等后台结果")).toBeNull();
});

it("keeps a stopped calculation and a separate pending question visible together", async () => {
  const current = task("current", "succeeded", {
    delegation_id: "delegation",
    result: { ...waiting("run"), text: "等脚本跑完后继续。" },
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
    codeRuns: [run("run", "stopped", "样本核查", "研究者已停止这项计算。")],
  });
  render(<ResearchWorkStatus {...values} />);
  await screen.findByText("有 1 项待回答");
  expect(screen.getByText("后台计算已停止")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "后台计算已停止" })).toBeNull();
  const dialog = openDetails();
  expect(dialog.getByRole("status").textContent).toBe("后台计算已停止");
  expect(dialog.getByText("研究者已停止这项计算。")).toBeTruthy();
  expect(dialog.queryByLabelText("最新助手说明")).toBeNull();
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

it("routes a single question immediately while keeping parallel work visible", async () => {
  questions.mockResolvedValue([question()]);
  const values = props({
    codeRuns: [run("parallel", "running")],
  });
  render(<ResearchWorkStatus {...values} />);
  await screen.findByText("有 1 项待回答");
  fireEvent.click(openDetails().getByRole("button", { name: "回答此问题" }));
  expect(values.onOpenTask).toHaveBeenCalledWith("original", "question");
  expect(screen.queryByRole("region", { name: "工作状态" })).toBeNull();
  expect(screen.getByText("正在处理当前讨论")).toBeTruthy();
  expect(screen.getByText("后台 1 项")).toBeTruthy();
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
  openDetails();
  fireEvent.click(screen.getByRole("button", { name: "停止" }));
  expect(onStopTask).toHaveBeenCalledWith(values.task);
  expect(
    (screen.getByRole("button", { name: "正在确认停止" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "停止未确认。停止回执未读到",
  );
  const details = within(screen.getByRole("region", { name: "工作状态" }));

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
it("keeps the preview and stop control on the same execution across the foreground handoff", async () => {
  const preview = { text: "初步有 18 组", name: "counts.txt", size: 15, sha256: "digest" };
  const calculation = { ...run("fit", "running", "重抽样"), background: false,
    progress: { phase: "running" as const, preview } };
  const values = props({ onRefreshRuns: vi.fn() });
  const page = render(<ResearchWorkStatus {...values} codeRuns={[calculation]} />);
  await act(async () => {});
  const details = openDetails();
  expect(details.queryByLabelText("后台工作")).toBeNull();
  fireEvent.click(details.getByText("查看中间结果"));
  const stop = details.getByRole("button", { name: "停止计算《重抽样》" });
  const afterwards = { ...calculation, auto_background: true, background: true };
  page.rerender(<ResearchWorkStatus {...values} codeRuns={[afterwards]} />);
  expect(details.getByLabelText("后台工作").textContent).toContain("已转入后台");
  expect(details.getByText("初步有 18 组").closest("details")?.open).toBe(true);
  expect(details.getByRole("button", { name: "停止计算《重抽样》" })).toBe(stop);
  expect(details.queryByText("查看结果")).toBeNull();
});

it("opens only published partial results and identifies a checkpoint as an interrupted record", async () => {
  const current = task("current", "succeeded", { result: waiting("fit") });
  const onOpenProduct = vi.fn();
  const values = props({ task: current, tasks: [current], onOpenProduct });
  const batch: Run = { ...run("fit", "failed", "重抽样"), artifacts: [savedTable], case_results: [
    { key: "one", status: "succeeded" }, { key: "two", status: "failed" },
  ] };
  const page = render(<ResearchWorkStatus {...values} codeRuns={[batch]} />);
  await act(async () => {});
  const details = openDetails();
  expect(details.getByRole("status").textContent).toBe("部分计算未完成，已有结果可查看");
  fireEvent.click(details.getByRole("button", { name: "查看计算结果《重抽样》" }));
  expect(onOpenProduct).toHaveBeenCalledWith({kind: "code", id: "fit"});
  const stopped: Run = { ...run("fit", "stopped"), interrupted_at: "running",
    recovery_state: "checkpoint", recovery_file_count: 1 };
  page.rerender(<ResearchWorkStatus {...values} codeRuns={[stopped]} />);
  const interrupted = openDetails();
  expect(interrupted.getByRole("status").textContent).toBe("后台计算已中断");
  expect(interrupted.queryByText("查看结果")).toBeNull();
  expect(interrupted.getByRole("button", { name: "查看运行记录《样本检查》" })).toBeTruthy();
});

it("opens the finished run while another promised calculation is still pending", async () => {
  const current = task("current", "succeeded", { result: waiting("fit", "check") });
  const onOpenProduct = vi.fn();
  const values = props({
    task: current, tasks: [current], onOpenProduct, onStopTask: vi.fn(),
    codeRuns: [
      { ...run("fit", "succeeded", "两组比较"), artifacts: [savedTable] }, run("check", "queued", "汇总结果"),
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

it("distinguishes an unavailable assistant from a reconnected calculation", async () => {
  const current = task("current", "succeeded", { result: waiting("fit") });
  const values = props({
    task: current, tasks: [current], connectionError: "正在重连助手。当前输入已保留。",
    codeRuns: [{ ...run("fit", "running"), recovery_state: "reconnected" }],
  });
  render(<ResearchWorkStatus {...values} />);
  await act(async () => {});
  const details = openDetails();
  expect(details.getByRole("status").textContent).toContain("暂时无法确认助手进度");
  expect(details.getByText("已接回原计算，正在计算")).toBeTruthy();
});

it("keeps a confirmed pending question actionable while task status is disconnected", async () => {
  questions.mockResolvedValue([question()]);
  const values = props({ connectionError: "任务状态读取断开" });
  render(<ResearchWorkStatus {...values} />);
  await screen.findByText("有 1 项待回答");
  expect(screen.getByRole("status").textContent).toContain(
    "暂时无法确认工作状态",
  );
  expect(screen.queryByText("正在处理当前讨论")).toBeNull();
  fireEvent.click(openDetails().getByRole("button", { name: "回答此问题" }));
  expect(values.onOpenTask).toHaveBeenCalledWith("original", "question");
});

it("keeps the last question available for reading when a later check cannot confirm it is still open", async () => {
  questions
    .mockResolvedValueOnce([question()])
    .mockRejectedValueOnce(new Error("offline"));
  const values = props();
  const view = render(<ResearchWorkStatus {...values} />);
  await screen.findByText("有 1 项待回答");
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
  openDetails();
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "停止原任务" })));
  expect(stop).toHaveBeenCalledExactlyOnceWith(original);
  fireEvent.keyDown(screen.getByRole("region", { name: "工作状态" }), { key: "Escape" });
  view.rerender(panel([queued], original.id));
  expect(screen.getByRole("status").textContent).toBe("追问已排队");
  const stale = { ...queued, interrupted_work: {task_id: original.id, generation: 0} };
  view.rerender(panel([stale, { ...queued, research_id: "other" }]));
  const details = openDetails();
  expect(details.getByRole("button", { name: "停止当前任务" })).toBeTruthy();
  view.rerender(panel([stale, { ...queued, id: "newer" }]));
  expect(screen.getByRole("button", { name: "停止原任务" })).toBeTruthy();
  fireEvent.click(details.getByRole("button", { name: "收起工作详情" }));
  expect(screen.getByRole("status").textContent).toContain("另有 2 条消息排队中");
});

it("shows the running fit explanation and the queued question in the same work status line", async () => {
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
  const button = openDetails().getByRole("button", { name: "打开对应讨论" });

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

it("shows the confirmed schema reading in the closed discussion work status during the next model call", async () => {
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

it("dismisses a transient result without losing access to work or storing layout", async () => {
  vi.useFakeTimers();
  try {
    const values = props();
    const view = render(<ResearchWorkStatus {...values} />);
    await act(async () => {});
    const button = screen.getByRole("button", { name: "工作详情" });
    const notice = () => view.container.querySelector(".research-work-notice");
    expect(notice()).toBeNull();
    const failed = task("current", "failed", { error: "无法继续" });
    view.rerender(<ResearchWorkStatus {...values} task={failed} tasks={[failed]} />);
    await act(async () => {});
    expect(notice()?.textContent).toContain("任务失败");
    act(() => vi.advanceTimersByTime(5000));
    expect(notice()).toBeNull();
    expect(button.title).toContain("任务失败");
    const panel = openDetails();
    expect(panel.getByText("无法继续")).toBeTruthy();
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(document.activeElement).toBe(button);
    expect(button.getAttribute("aria-expanded")).toBe("false");
    openDetails();
    fireEvent.pointerDown(document.body);
    expect(button.getAttribute("aria-expanded")).toBe("false");
    expect(localStorage.length).toBe(0);
  } finally {
    vi.useRealTimers();
  }
});
