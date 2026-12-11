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
    jobs: [],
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
afterEach(cleanup);

it("leaves the work surface clear before the first task and shows its first submission immediately", async () => {
  const empty = props({ task: undefined, tasks: [] });
  empty.study.server.delegations = [];
  const view = render(<ResearchWorkStatus {...empty} />);
  await act(async () => {});
  expect(screen.queryByRole("region", { name: "当前研究工作" })).toBeNull();
  view.rerender(<ResearchWorkStatus {...empty} submitting />);
  expect(screen.getByRole("status").textContent).toContain("正在确认发送");
  view.rerender(<ResearchWorkStatus {...empty} connectionError="连接中断" />);
  expect(screen.getByRole("status").textContent).toContain("暂时无法确认工作状态");
});

it("announces a readable table from the HUD while the discussion is closed", async () => {
  const current = task("current", "running", {products: [{
    label: "区间比较", artifact_category: "table", target: {kind: "code", id: "run", artifact_name: "intervals"},
  }]});
  const options = props({task: current, tasks: [current]});
  const view = render(<ResearchWorkStatus {...options} discussionVisible={false} />);
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toBe("1 张数表可查看");
  fireEvent.click(screen.getByRole("button", {name: "打开对应讨论"}));
  expect(options.onOpenTask).toHaveBeenCalled();
  view.rerender(<ResearchWorkStatus {...options} discussionVisible />);
  expect(screen.queryByText("1 张数表可查看")).toBeNull();
});

it("shows confirmed model retry and script edit in the HUD with the discussion closed", async () => {
  const current = task("current", "running", { products: [{
    label: "区间比较", target: { kind: "code", id: "run", artifact_name: "intervals.csv" },
  }] });
  const values = props({ task: current, tasks: [current] });
  const at = "2026-11-19T07:45:00Z";
  const retry = { id: 1, generation: 1, at, kind: "model_progress",
    data: { state: "retrying", code: "provider_connection" } };
  const edit = { id: 2, generation: 1, at, kind: "tool_started",
    data: { tool: "code.edit", arguments: { name: "analysis.py" } } };
  const view = render(<ResearchWorkStatus {...values} discussionVisible={false}
    activity={{ ...values.activity, events: [retry] }} />);
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toBe("模型连接中断，正在自动重试");
  view.rerender(<ResearchWorkStatus {...values} discussionVisible={false}
    activity={{ ...values.activity, events: [retry, edit] }} />);
  expect(screen.getByRole("status").textContent).toBe("编辑研究脚本 · analysis.py");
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
  config.study.server.delegations = [
    delegation({ deliverable: "research", status: "stopped" }),
  ];
  render(<ResearchWorkStatus {...config} />);
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "继续" })));
  expect(onResumeDelegation).toHaveBeenCalledExactlyOnceWith("delegation");
  expect(onContinueTask).not.toHaveBeenCalled();
});

it("keeps one primary status visible with the open discussion through running, failure and waiting", async () => {
  const view = render(
    <ResearchWorkStatus {...props({ discussionVisible: true })} />,
  );
  await act(async () => {});
  const hud = within(screen.getByRole("region", { name: "当前研究工作" }));
  expect(hud.getByRole("status").textContent).toBe("正在处理当前讨论");
  expect(hud.getByText("核对实际材料并解释")).toBeTruthy();
  expect(hud.queryByRole("button", { name: "打开对应讨论" })).toBeNull();
  view.rerender(
    <ResearchWorkStatus
      {...props({
        discussionVisible: true,
        task: task("current", "failed", { error: "Calculation failed" }),
      })}
    />,
  );
  expect(screen.getByText("任务失败")).toBeTruthy();
  expect(screen.getByRole("button", { name: "工作详情" })).toBeTruthy();
  view.rerender(
    <ResearchWorkStatus
      {...props({
        discussionVisible: true,
        task: task("current", "waiting_for_input"),
      })}
    />,
  );
  expect(screen.getByText("等待补充回答")).toBeTruthy();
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
  expect(screen.getAllByRole("button", { name: "打开对应讨论" })).toHaveLength(1);
  expect(details.queryByRole("button", { name: "打开对应讨论" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "打开对应讨论" }));
  expect(values.onOpenTask).toHaveBeenCalledWith("current");
});

it("shows the committed report wait before the task list refreshes and switches on continuation", async () => {
  const values = props({ onStopTask: vi.fn() });
  const at = "2026-11-19T07:45:00Z";
  const view = render(<ResearchWorkStatus {...values} activity={{
    ...values.activity,
    events: [{ id: 1, generation: 1, at, kind: "result", data: {
      disposition: "wait_background",
      report_review_wait: { report_id: "draft", worker_ids: ["review"] },
    } }],
  }} />);
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toBe("报告草稿已保存，等待独立审阅");
  expect(screen.queryByRole("button", { name: "停止" })).toBeNull();
  view.rerender(<ResearchWorkStatus {...values}
    task={task("continuation", "running", { origin: "host_continuation" })}
    activity={{
      ...values.activity,
      events: [{ id: 2, generation: 1, at, kind: "tool_started", data: {
        tool: "research.worker.read",
      } }],
    }}
  />);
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
  ).toEqual(["收起工作状态", "工作详情", "打开对应讨论"]);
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
            waiting: { kind: "input", id: "input", generation: 3 },
          }),
        ],
      },
    } as unknown as Study,
    jobs: [
      { id: "input", generation: 3, status: "ready", kind: "input" },
    ] as ResearchWorkStatusProps["jobs"],
  });
  render(<ResearchWorkStatus {...values} />);
  await act(async () => {});
  const details = openDetails();
  expect(details.getByRole("status").textContent).toBe(
    "研究任务失败，尚未完成",
  );
  expect(details.getByRole("alert").textContent).toContain("保存操作记录失败");
  expect(screen.getByText("分析输入已就绪，等待研究接续")).toBeTruthy();
  expect(screen.queryByText(/等待补充回答/)).toBeNull();
  expect(screen.queryByRole("button", { name: "回答此问题" })).toBeNull();
});

it("shows both original prepared comparison inputs while the research task failed", async () => {
  const values = props({
    task: task("current", "failed", {
      delegation_id: "delegation",
      error: "操作记录保存失败",
    }),
    study: {
      server: {
        id: "research",
        version: 2,
        delegations: [
          delegation({
            status: "failed",
            preparation_job_id: "original-preparation",
          }),
        ],
      },
    } as unknown as Study,
    preparations: [
      {
        id: "original-preparation",
        generation: 1,
        status: "ready",
        comparison_input_job_ids: ["first-input", "second-input"],
      },
    ] as ResearchWorkStatusProps["preparations"],
    jobs: [
      { id: "first-input", kind: "input", status: "ready" },
      { id: "second-input", kind: "input", status: "ready" },
      { id: "other-input", kind: "input", status: "ready" },
    ] as ResearchWorkStatusProps["jobs"],
  });
  render(<ResearchWorkStatus {...values} />);
  await act(async () => {});
  const details = openDetails();
  expect(details.getByText("当前准备的分析输入：2 项已就绪。")).toBeTruthy();
  expect(details.getByRole("status").textContent).toContain("研究任务失败");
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

it("does not reuse background state from another generation", async () => {
  const values = props({
    task: task("current", "succeeded", { delegation_id: "delegation" }),
    study: {
      server: {
        id: "research",
        version: 1,
        delegations: [
          delegation({
            status: "waiting",
            waiting: { kind: "input", id: "input", generation: 2 },
          }),
        ],
      },
    } as unknown as Study,
    jobs: [
      { id: "input", generation: 1, status: "ready", kind: "input" },
    ] as ResearchWorkStatusProps["jobs"],
  });
  render(<ResearchWorkStatus {...values} />);
  await act(async () => {});
  openDetails();
  expect(screen.getByText("分析输入状态尚未读取，尚不能确认完成")).toBeTruthy();
  expect(screen.queryByText(/已就绪/)).toBeNull();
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
    jobs: [
      { id: "run", kind: "run", status: "running" },
    ] as ResearchWorkStatusProps["jobs"],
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
  ).toEqual(["收起工作状态", "有 2 项待回答", "工作详情", "打开对应讨论"]);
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

it("flags a failed bound background operation and exposes its full reason without expanding the bar", async () => {
  const current = task("current", "succeeded", {
    delegation_id: "delegation",
    result: { disposition: "wait_background" } as Task["result"],
  });
  questions.mockResolvedValue([question()]);
  const values = props({
    task: current,
    tasks: [current],
    study: {
      server: {
        id: "research",
        version: 1,
        delegations: [
          delegation({ waiting: { kind: "run", id: "run", generation: 2 } }),
        ],
      },
    } as unknown as Study,
    jobs: [
      {
        id: "run",
        kind: "run",
        generation: 2,
        status: "failed",
        error: "原计算无法读取保存输入",
      },
    ] as ResearchWorkStatusProps["jobs"],
  });
  render(<ResearchWorkStatus {...values} />);
  await screen.findByRole("button", { name: "有 1 项待回答" });
  expect(screen.queryByText(/原计算无法读取保存输入/)).toBeNull();
  expect(screen.getByText("后台分析计算失败")).toBeTruthy();
  expect(
    screen
      .getAllByRole("button")
      .map((button) => button.getAttribute("aria-label") ?? button.textContent),
  ).toEqual(["收起工作状态", "有 1 项待回答", "工作详情", "打开对应讨论"]);
  const details = openDetails();
  expect(
    details.getByText(/后台分析计算失败：原计算无法读取保存输入/),
  ).toBeTruthy();
  expect(screen.queryByText("等待后台反馈接续")).toBeNull();
});

it("keeps a stopped calculation and a separate pending question visible together", async () => {
  const current = task("current", "succeeded", {
    delegation_id: "delegation",
    result: { disposition: "wait_background" } as Task["result"],
  });
  questions.mockResolvedValue([question()]);
  const values = props({
    task: current,
    tasks: [current],
    discussionVisible: true,
    study: {
      server: {
        id: "research",
        version: 1,
        delegations: [
          delegation({ waiting: { kind: "run", id: "run", generation: 2 } }),
        ],
      },
    } as unknown as Study,
    jobs: [
      { id: "run", kind: "run", generation: 2, status: "stopped" },
    ] as ResearchWorkStatusProps["jobs"],
  });
  render(<ResearchWorkStatus {...values} />);
  await screen.findByRole("button", { name: "有 1 项待回答" });
  expect(screen.getByText("后台分析计算已停止")).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: "后台分析计算已停止" }),
  ).toBeNull();
  const dialog = openDetails();
  expect(dialog.getByRole("status").textContent).toBe("后台分析计算已停止");
  expect(dialog.queryByText("等待后台反馈接续")).toBeNull();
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
        codeRuns: [
          { id: "code", title: "样本检查", status: "queued" },
        ] as ResearchWorkStatusProps["codeRuns"],
      })}
    />,
  );
  expect(await screen.findByText("代码排队中")).toBeTruthy();
  const dialog = openDetails();
  expect(dialog.getByText("样本检查 · 代码排队中")).toBeTruthy();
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
    result: { disposition: "wait_background", fit_executed: false },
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
        discussionVisible: true,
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
        discussionVisible: true,
      })}
    />,
  );
  expect(screen.queryByText(/工作待核查/)).toBeNull();
  expect(screen.getByText("一份原文无法读取")).toBeTruthy();
  expect(screen.queryByText("任务失败")).toBeNull();
});

it("keeps unresolved scientific review visible and shows its actual treatment", () => {
  const parent = task("main", "succeeded", {
    result: { disposition: "answer", fit_executed: false },
  });
  const reviewer = task("review", "succeeded", {
    worker: {
      title: "独立科学审阅",
      review: { nodes: { finding: "current" } },
    },
    reviewer_initial: { summary: "需要核对测量定义" },
    result: {
      fit_executed: false,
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
        discussionVisible: true,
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
    jobs: [
      { id: "parallel", kind: "run", status: "running" },
    ] as ResearchWorkStatusProps["jobs"],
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
    result: { disposition: "wait_background", fit_executed: false },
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
  const values = props({ onStopTask, discussionVisible: true });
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

it("shows a saved fit and running predictive checks alongside an independent question", async () => {
  questions.mockResolvedValue([question()]);
  const current = task("current", "succeeded", {
    result: {
      disposition: "answer",
      text: "已保存模型。",
      fit_executed: false,
    },
  });
  const values = props({
    task: current,
    tasks: [current],
    jobs: [
      {
        id: "run",
        kind: "run",
        status: "running",
        result_handle: "fit",
        content_result_id: "result",
        input_id: "input",
        input_job_id: "input-job",
        postprocessing_stage: "probability",
      },
    ] as ResearchWorkStatusProps["jobs"],
  });
  const view = render(<ResearchWorkStatus {...values} />);
  expect(screen.getByRole("status").textContent).toBe(
    "拟合结果可读 · 正在计算类别概率",
  );
  const answer = await screen.findByRole("button", { name: "有 1 项待回答" });
  fireEvent.click(answer);
  expect(values.onOpenTask).toHaveBeenCalledWith("original", "question");
  view.rerender(
    <ResearchWorkStatus
      {...values}
      jobs={
        [
          {
            id: "run",
            kind: "run",
            status: "succeeded",
            result_handle: "fit",
            content_result_id: "result",
            input_id: "input",
            input_job_id: "input-job",
            predictive: { posterior: "running" },
          },
        ] as ResearchWorkStatusProps["jobs"]
      }
    />,
  );
  expect(screen.getByRole("status").textContent).toBe(
    "拟合结果可读 · 正在运行后验预测检查",
  );
  view.rerender(<ResearchWorkStatus {...values} jobs={[]} />);
  expect(screen.getByRole("status").textContent).toBe(
    "本次答复已完成，研究尚未结束",
  );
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


it("shows the running fit explanation and the queued question in the same HUD line", async () => {
  const explaining = task("explanation", "running", { origin: "host_continuation", background_delivery: true, delegation_id: "fit" });
  const question = task("followup", "queued", { origin: "user", parent_id: explaining.id, created_at: "2026-11-18T12:00:00Z" });
  const tasks = [explaining, question];
  const delegations = [delegation({ id: "fit", deliverable: "analysis_result", task_id: explaining.id })];
  const selected = selectCurrentTask(tasks, delegations);
  const values = props({ tasks, task: selected });
  values.study.server.delegations = delegations;
  render(<ResearchWorkStatus {...values} />);
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toBe("正在解释已保存的拟合结果 · 你的消息已收到，等待接续");
  const button = screen.getByRole("button", { name: "打开对应讨论" });
  openDetails();
  expect(screen.getByRole("button", { name: "打开对应讨论" })).toBe(button);
  fireEvent.click(button);
  expect(values.onOpenTask).toHaveBeenCalledWith(explaining.id);
});

it("shows a research-wide usage pause and offers no retry for a failed task", async () => {
  render(<ResearchWorkStatus {...props({task: task("current", "failed"), usagePaused: true, onContinueTask: vi.fn()})} />);
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toContain("助手已达用量上限");
  expect(screen.queryByRole("button", { name: "重试" })).toBeNull();
});

it("shows the confirmed schema reading in the closed discussion HUD during the next model call", async () => {
  const options = props();
  const at = "2026-12-11T04:19:35Z";
  const events = [
    { id: 1, generation: 1, at, kind: "tool_started", data: {tool: "data.source_schema", arguments: {source: "wals"}} },
    { id: 2, generation: 1, at, kind: "tool_completed", data: {tool: "data.source_schema", status: "ok"} },
    { id: 3, generation: 1, at, kind: "model_progress", data: {state: "accepted"} },
  ];
  render(<ResearchWorkStatus {...options} discussionVisible={false} activity={{...options.activity, events}} />);
  await act(async () => {});
  expect(screen.getByRole("status").textContent).toBe("已读取 WALS 的表和字段目录，正在准备下一步");
});
