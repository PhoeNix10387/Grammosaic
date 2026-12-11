// @vitest-environment jsdom
HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
HTMLDialogElement.prototype.close = function () {
  this.open = false;
};
import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "../../shared/api/generated";
import type { Study } from "../../shared/study";
import { filesApi } from "../../shared/api/files";
import { useResearchActions } from "./useResearchActions";
import { ResearchActions } from "./ResearchActions";
import type { Task } from "./taskState";

type Schema = components["schemas"];
const response = (value: unknown, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
const origin = {
  task_id: "task",
  generation: 1,
  research_version: 2,

  resources: {},
  view: { center: "analysis", inspector: "assistant" },
} as Schema["ActionOrigin"];
const task = {
  id: "task",
  research_id: "r",
  generation: 1,
  kind: "assistant",
  status: "waiting_for_input",
  input: { view: {} },
} as Task;
const question: Schema["QuestionOut"] = {
  version: "research-question-v1",
  blocking: true,
  id: "question",
  research_id: "r",
  origin,
  question: "怎样继续？",
  options: [
    {
      id: "read-original",
      label: "检查原来源",
      reason: "检查实际采用依据",
      gaps: ["来源尚待审阅"],
      consequence: "接续原资料讨论",
      action: "read",
      target: {},
    },
  ],
  evidence_refs: [],
  gaps: [],
  visual: null,
  free_response: true,
  allow_refusal: true,
  allow_defer: true,
  created_at: "now",
};
const state = (
  questions: Schema["QuestionOut"][] = [question],
): Schema["ActionState"] => ({
  applicable: true,
  questions,
  choices: [],
  receipts: [],
});
const choice = (body: Schema["UserChoice"]): Schema["ChoiceOut"] => ({
  version: "research-choice-v1",
  id: "choice",
  research_id: "r",
  origin,
  question_id: body.question_id,
  outcome: body.outcome,
  option_id: body.option_id ?? null,
  text: body.text,
  selected: body.option_id ? question.options[0] : null,
  continuation_task_id:
    body.outcome === "refuse" || body.outcome === "defer" ? null : "child",
  created_at: "now",
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("keeps a requested upload pending until the researcher submits that file to the question", async () => {
  const uploadQuestion: Schema["QuestionOut"] = {
    ...question,
    researcher_action: "upload_file",
    options: [],
  };
  const upload = vi.spyOn(filesApi, "upload").mockResolvedValue({
    id: "uploaded-dataset",
    filename: "data.csv",
  } as Schema["ResearchFile"]);
  const reply = vi.fn();
  const props = {
    study: {
      server: { id: "r" },
      flush: vi.fn().mockResolvedValue(undefined),
      refresh: vi.fn().mockResolvedValue(undefined),
    } as unknown as Study,
    task,
    onFollow: vi.fn(),
    onWriteReply: vi.fn(),
  };
  const { rerender } = render(
    <ResearchActions
      {...props}
      actions={{
        state: state([uploadQuestion, { ...question, id: "other", question: "如何检查来源？" }]),
        reply,
      } as never}
    />,
  );
  expect(screen.getByRole("region", { name: "待你处理" })).toBeTruthy();
  expect(screen.getAllByRole("button", { name: "上传文件" })).toHaveLength(1);
  const otherCard = screen.getAllByRole("region", { name: "助手的正式问题" }).find(
    (card) => within(card).queryByRole("heading", { name: "如何检查来源？" }),
  )!;
  fireEvent.click(within(otherCard).getByRole("button", { name: "填写回答" }));
  expect(props.onWriteReply).toHaveBeenCalledWith("other");
  fireEvent.change(screen.getByLabelText("选择上传文件"), {
    target: { files: [new File(["a\n1"], "data.csv")] },
  });
  fireEvent.click(screen.getByRole("button", { name: "确认上传" }));
  const submit = await screen.findByRole("button", { name: /提交文件作为回答/ });
  expect(upload).toHaveBeenCalledTimes(1);
  expect(reply).not.toHaveBeenCalled();
  fireEvent.click(submit);
  expect(reply).toHaveBeenCalledWith({
    outcome: "free_text",
    question_id: question.id,
    text: "已上传本问题所需文件：data.csv（文件 ID：uploaded-dataset）",
  });
  rerender(
    <ResearchActions
      {...props}
      actions={{
        state: {
          ...state([uploadQuestion]),
          choices: [choice(reply.mock.calls[0][0])],
        },
        reply,
      } as never}
    />,
  );
  expect(screen.queryByRole("region", { name: "待你处理" })).toBeNull();
  expect(screen.queryByRole("button", { name: "上传文件" })).toBeNull();
  expect(screen.getByRole("status").textContent).toContain("data.csv");
});

it("waits for a slow job read before polling and leaves failures for manual retry", async () => {
  vi.useFakeTimers();
  const job = {
    version: "owned-wide-relationship-job-v1",
    id: "run",
    research_id: "r",
    plan_id: "plan",
    revision: 1,
    kind: "run",
    status: "queued",
    generation: 4,
  };
  const receipt = {
    id: "receipt",
    origin,
    action: "execute",
    plan: {
      id: "plan",
      revision: 1,
      specification: {
        version: "wide-additive-binary-relationship-v3",
        y_id: "Y",
        y_codes: { present: 1, absent: 0 },
        terms: [{ variable_id: "X", kind: "nominal", levels: [] }],
      },
    },
    job,
  };
  const reads: { signal: AbortSignal; finish: (value: Response) => void }[] =
    [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init: RequestInit) => {
      if (path.endsWith("/context"))
        return response({ ...state([]), receipts: [receipt] });
      if (path.endsWith("/jobs/run"))
        return new Promise<Response>((finish) =>
          reads.push({ signal: init.signal as AbortSignal, finish }),
        );
      throw Error(path);
    }),
  );
  function View() {
    const actions = useResearchActions("r", task);
    return (
      <ResearchActions
        study={{ server: { id: "r" } } as Study}
        task={task}
        actions={actions}
        onFollow={vi.fn()}
      />
    );
  }
  await act(async () => {
    render(<View />);
  });
  expect(reads).toHaveLength(1);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(5000);
  });
  expect(reads).toHaveLength(1);
  expect(reads[0].signal.aborted).toBe(false);
  await act(async () => {
    reads[0].finish(response(job));
  });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1500);
  });
  expect(reads).toHaveLength(2);
  await act(async () => {
    reads[1].finish(response({ detail: "状态读取失败" }, 503));
  });
  expect(screen.getByRole("alert").textContent).toContain("状态读取失败");
  await act(async () => {
    await vi.advanceTimersByTimeAsync(6000);
  });
  expect(reads).toHaveLength(2);
  fireEvent.click(screen.getByRole("button", { name: "重试读取" }));
  expect(reads).toHaveLength(3);
});

it("reads a start receipt and follows its original continuation once", async () => {
  const job = {
    version: "owned-wide-relationship-job-v1",
    id: "input",
    research_id: "r",
    plan_id: "plan",
    revision: 1,
    kind: "input",
    status: "ready",
    generation: 4,
    run_requested: true,
  };
  const receipt = {
    id: "start-receipt",
    origin,
    action: "start",
    user_message_event_id: "original-user-message",
    continuation_task_id: "original-child",
    plan: {
      id: "plan",
      revision: 1,
      specification: {
        version: "wide-additive-binary-relationship-v3",
        y_id: "Y",
        y_codes: { present: 1, absent: 0 },
        terms: [{ variable_id: "X", kind: "nominal", levels: [] }],
      },
    },
    job: { ...job, status: "queued" },
  };
  const fetch = vi.fn(async (path: string) => {
    if (path.endsWith("/context"))
      return response({ ...state([]), receipts: [receipt] });
    if (path.endsWith("/jobs/input")) return response(job);
    throw Error(path);
  });
  vi.stubGlobal("fetch", fetch);
  const follow = vi.fn(async () => {}),
    openJob = vi.fn();
  const deliveryActions = document.createElement("div");
  document.body.append(deliveryActions);
  function View() {
    const actions = useResearchActions("r", task);
    return (
      <ResearchActions
        deliveryActions={deliveryActions}
        study={{ server: { id: "r" } } as Study}
        task={task}
        actions={actions}
        followTaskId={task.id}
        onFollow={follow}
        onOpenJob={openJob}
      />
    );
  }
  const view = render(<View />);
  await screen.findByText("分析已提交");
  const open = await screen.findByRole("button", { name: "查看此分析输入" });
  expect(deliveryActions.contains(open)).toBe(true);
  expect(view.container.contains(open)).toBe(false);
  fireEvent.click(open);
  expect(openJob).toHaveBeenCalledWith(job);
  await waitFor(() => expect(follow).toHaveBeenCalledWith("original-child"));
  view.rerender(<View />);
  expect(follow).toHaveBeenCalledTimes(1);
  expect(
    fetch.mock.calls.every(
      ([path]) => path.endsWith("/context") || path.endsWith("/jobs/input"),
    ),
  ).toBe(true);
  expect(screen.queryByRole("checkbox")).toBeNull();
  view.unmount();
  expect(deliveryActions.children).toHaveLength(0);
  deliveryActions.remove();
});

it("recovers an unknown choice from its original operation before any changed reply", async () => {
  let original!: Schema["UserChoice"];
  const posts: Schema["UserChoice"][] = [],
    reads: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init: RequestInit) => {
      if (path.endsWith("/context")) return response(state());
      if (path.endsWith("/choices")) {
        original = JSON.parse(String(init.body));
        posts.push(original);
        throw new TypeError("network unknown");
      }
      if (path.includes("/operations/")) {
        reads.push(path);
        return response(choice(original));
      }
      throw Error(path);
    }),
  );
  const { result } = renderHook(() => useResearchActions("r", task));
  await waitFor(() => expect(result.current.state).toBeDefined());
  await act(async () => {
    await expect(
      result.current.reply({
        question_id: "question",
        outcome: "free_text",
        text: "原回复\n我还未授权。",
      }),
    ).rejects.toThrow();
  });
  expect(result.current.unknown).toBe(true);
  await act(async () => {
    await expect(
      result.current.reply({
        question_id: "question",
        outcome: "free_text",
        text: "后来编辑",
      }),
    ).rejects.toThrow("本次编辑仍保留");
  });
  expect(posts).toHaveLength(1);
  expect(reads[0]).toContain(original.operation_id);
  expect(result.current.last).toMatchObject({
    text: "原回复\n我还未授权。",
  });
  expect(result.current.unknown).toBe(false);
});

it("retries an absent receipt with the identical body and blocks duplicate clicks", async () => {
  let finish!: (value: Response) => void;
  const posts: Schema["UserChoice"][] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init: RequestInit) => {
      if (path.endsWith("/context")) return response(state());
      if (path.includes("/operations/"))
        return response({ detail: "missing" }, 404);
      if (path.endsWith("/choices")) {
        const body = JSON.parse(String(init.body));
        posts.push(body);
        if (posts.length === 1) throw new TypeError("unknown");
        return new Promise((resolve) => {
          finish = resolve;
        });
      }
      throw Error(path);
    }),
  );
  const { result } = renderHook(() => useResearchActions("r", task));
  await waitFor(() => expect(result.current.state).toBeDefined());
  const body = {
    question_id: "question",
    outcome: "select" as const,
    option_id: "read-original",
    text: "保留原来源",
  };
  await act(async () => {
    await expect(result.current.reply(body)).rejects.toThrow();
  });
  let first!: Promise<unknown>;
  await act(async () => {
    first = result.current.retry();
    await Promise.resolve();
    await expect(result.current.retry()).rejects.toThrow("正在提交");
  });
  expect(posts).toHaveLength(2);
  expect(posts[1]).toEqual(posts[0]);
  await act(async () => {
    finish(response(choice(posts[0])));
    await first;
  });
  expect(result.current.last).toMatchObject({
    option_id: "read-original",
    continuation_task_id: "child",
  });
});

it("a late response from a closed research cannot unlock the next research action", async () => {
  const pending: {
    research: string;
    body: Schema["UserChoice"];
    finish: (value: Response) => void;
  }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init: RequestInit) => {
      if (path.endsWith("/context")) return response(state([]));
      if (path.endsWith("/choices"))
        return new Promise<Response>((finish) => {
          pending.push({
            research: path.includes("/researches/next/") ? "next" : "r",
            body: JSON.parse(String(init.body)),
            finish,
          });
        });
      throw Error(path);
    }),
  );
  const { result, rerender } = renderHook(
    ({ research }) =>
      useResearchActions(research, { ...task, research_id: research }),
    { initialProps: { research: "r" } },
  );
  await waitFor(() => expect(result.current.state).toBeDefined());
  let first!: ReturnType<typeof result.current.reply>;
  act(() => {
    first = result.current.reply({
      question_id: "q1",
      outcome: "defer",
      text: "旧研究",
    });
  });
  rerender({ research: "next" });
  await waitFor(() => expect(result.current.state).toBeDefined());
  let second!: ReturnType<typeof result.current.reply>;
  act(() => {
    second = result.current.reply({
      question_id: "q2",
      outcome: "defer",
      text: "新研究",
    });
  });
  await act(async () => {
    pending[0].finish(response(choice(pending[0].body)));
    await first;
  });
  expect(result.current.busy).toBe(true);
  expect(result.current.last).toBeUndefined();
  await act(async () => {
    await expect(
      result.current.reply({
        question_id: "q2",
        outcome: "defer",
        text: "重复",
      }),
    ).rejects.toThrow("正在提交");
  });
  expect(pending).toHaveLength(2);
  await act(async () => {
    pending[1].finish(
      response({ ...choice(pending[1].body), research_id: "next" }),
    );
    await second;
  });
  expect(result.current.busy).toBe(false);
  expect(result.current.last).toMatchObject({
    research_id: "next",
    text: "新研究",
  });
});

it("keeps original action context when the stopped source increments its generation", async () => {
  const contexts: unknown[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (_path: string, init: RequestInit) => {
      contexts.push(JSON.parse(String(init.body)));
      return response(state());
    }),
  );
  const { result, rerender } = renderHook(
    ({ current }) => useResearchActions("r", current),
    { initialProps: { current: task } },
  );
  await waitFor(() => expect(result.current.state).toBeDefined());
  rerender({ current: { ...task, generation: 2, status: "stopped" } });
  await act(async () => {
    await result.current.refresh();
  });
  expect(contexts.at(-1)).toEqual({ task_id: "task", generation: 1 });
});

it("reopens a stopped task using only generations present in its owned events", async () => {
  const contexts: number[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init: RequestInit) => {
      if (path.includes("/events?"))
        return response([
          { id: 1, generation: 2 },
          { id: 2, generation: 5 },
          { id: 3, generation: 7 },
        ]);
      const body = JSON.parse(String(init.body));
      contexts.push(body.generation);
      return response({
        ...state(
          body.generation === 5
            ? [{ ...question, origin: { ...origin, generation: 5 } }]
            : [],
        ),
        applicable: false,
      });
    }),
  );
  const { result } = renderHook(() =>
    useResearchActions("r", { ...task, generation: 7, status: "stopped" }),
  );
  await waitFor(() => expect(result.current.state?.questions).toHaveLength(1));
  expect(result.current.context?.generation).toBe(5);
  expect(contexts).toContain(7);
  expect(contexts).toContain(5);
  expect(contexts).not.toContain(6);
  expect(result.current.state?.applicable).toBe(false);
});

it.each(["free_text", "refuse", "defer"] as const)(
  "saves %s as formal user input without preparing or executing",
  async (outcome) => {
    const paths: string[] = [],
      posted: Schema["UserChoice"][] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string, init: RequestInit) => {
        paths.push(path);
        if (path.endsWith("/context")) return response(state());
        if (path.endsWith("/choices")) {
          const body = JSON.parse(String(init.body));
          posted.push(body);
          return response(choice(body));
        }
        throw Error(path);
      }),
    );
    const { result } = renderHook(() => useResearchActions("r", task));
    await waitFor(() => expect(result.current.state).toBeDefined());
    await act(async () => {
      await result.current.reply({
        question_id: question.id,
        outcome,
        text: "我希望先检查依据",
      });
    });
    expect(posted[0]).toMatchObject({ outcome, text: "我希望先检查依据" });
    expect(posted[0].option_id).toBeUndefined();
    expect(
      paths.some((path) =>
        /\/(adopt|prepare|execute|authorizations)$/.test(path),
      ),
    ).toBe(false);
  },
);

it("disables stale choices after a 409 without an inline reply form", async () => {
  let conflict = false;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string) => {
      if (path.endsWith("/context"))
        return response({ ...state(), applicable: !conflict });
      if (path.endsWith("/choices")) {
        conflict = true;
        return response({ detail: "old selection" }, 409);
      }
      throw Error(path);
    }),
  );
  function View() {
    const actions = useResearchActions("r", task);
    return (
      <ResearchActions
        study={{ server: { id: "r" } } as Study}
        task={task}
        actions={actions}
        onFollow={vi.fn()}
      />
    );
  }
  render(<View />);
  const option = await screen.findByRole("button", {
    name: "提交选择：检查原来源",
  });
  expect(option.textContent).toBe("提交选择：检查原来源");
  expect(screen.queryByRole("textbox")).toBeNull();
  fireEvent.click(option);
  await waitFor(() =>
    expect(screen.getByRole("alert").textContent).toContain("409"),
  );
  expect(
    (
      screen.getByRole("button", {
        name: "提交选择：检查原来源",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
  await waitFor(() =>
    expect(document.activeElement).toBe(screen.getByRole("alert")),
  );
});

it("uses the actual execute choice as one run request, follows once, and never asks for a second authorization", async () => {
  const option = {
    ...question.options[0],
    id: "run",
    label: "当前分析",
    action: "execute" as const,
    target: {
      workspace_plan_id: "workspace-plan",
      workspace_plan_version: 3,
    },
  };
  const executable = { ...question, options: [option] };
  const paths: string[] = [],
    bodies: Schema["UserChoice"][] = [];
  const saved: Schema["ChoiceOut"][] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init: RequestInit) => {
      paths.push(path);
      if (path.endsWith("/context"))
        return response({ ...state([executable]), choices: saved });
      if (path.endsWith("/choices")) {
        const body = JSON.parse(String(init.body));
        bodies.push(body);
        const actual = {
          ...choice(body),
          selected: option,
          execution_authorized: true,
          authorization_id: "grant-original",
        };
        saved.push(actual);
        return response(actual);
      }
      throw Error(path);
    }),
  );
  const follow = vi.fn(async () => {});
  function View() {
    const actions = useResearchActions("r", task);
    return (
      <ResearchActions
        study={{ server: { id: "r" } } as Study}
        task={task}
        actions={actions}
        onFollow={follow}
      />
    );
  }
  const view = render(<View />);
  const button = await screen.findByRole("button", {
    name: "开始分析：当前分析",
  });
  fireEvent.click(button);
  fireEvent.click(button);
  expect(await screen.findByText("已选择")).toBeTruthy();
  await waitFor(() => expect(follow).toHaveBeenCalledOnce());
  view.rerender(<View />);
  expect(follow).toHaveBeenCalledWith("child");
  expect(bodies).toHaveLength(1);
  expect(bodies[0]).toMatchObject({
    question_id: "question",
    outcome: "select",
    option_id: "run",
    text: "",
  });
  expect(
    screen.queryByRole("button", { name: "开始分析：当前分析" }),
  ).toBeNull();
  expect(screen.queryByRole("button", { name: /开始分析：/ })).toBeNull();
  expect(screen.queryByRole("button", { name: "原建议与选项" })).toBeNull();
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(screen.queryByLabelText("本次执行授权说明")).toBeNull();
  expect(paths.some((path) => /\/(authorizations|execute)$/.test(path))).toBe(
    false,
  );
});

it("keeps a named input discussion free of a separate authorization checklist", async () => {
  const reviewed = {
    ...task,
    input: {
      view: {
        center: "analysis",
        analysis_contract: "wide-additive-binary-relationship-v3",
        analysis_plan: "plan",
        analysis_revision: 3,
        analysis_input_job: "input-job",
        analysis_input_id: "input-original",
        analysis_result: null,
      },
    },
  } as unknown as Task;
  const paths: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string) => {
      paths.push(path);
      if (path.endsWith("/context")) return response(state([]));
      throw Error(path);
    }),
  );
  function View() {
    const actions = useResearchActions("r", reviewed);
    return (
      <ResearchActions
        study={{ server: { id: "r" } } as Study}
        task={reviewed}
        actions={actions}
        onFollow={vi.fn()}
      />
    );
  }
  render(<View />);
  await waitFor(() => expect(paths).toHaveLength(1));
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(
    screen.queryByRole("button", { name: "保存本次具名输入授权" }),
  ).toBeNull();
});

it("keeps an adoption reply unsent when current plan edits cannot be saved", async () => {
  const paths: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string) => {
      paths.push(path);
      if (path.endsWith("/context")) return response(state());
      throw Error(path);
    }),
  );
  const beforeReply = vi.fn(async () => {
    throw new Error("方案编辑尚未保存");
  });
  const { result } = renderHook(() =>
    useResearchActions("r", task, beforeReply),
  );
  await waitFor(() => expect(result.current.state).toBeDefined());
  await act(async () => {
    await expect(
      result.current.reply({
        question_id: question.id,
        outcome: "select",
        option_id: question.options[0].id,
        text: "",
      }),
    ).rejects.toThrow("方案编辑尚未保存");
  });
  expect(beforeReply).toHaveBeenCalledOnce();
  expect(result.current.error).toBe("方案编辑尚未保存");
  expect(result.current.unknown).toBe(false);
  expect(paths.some((path) => path.endsWith("/choices"))).toBe(false);
});
it("opens the current saved plan identified by the suggestion without adopting or executing it", async () => {
  const suggested = {
    ...question,
    options: [
      {
        ...question.options[0],
        gaps: [],
        target: { workspace_plan_id: "saved-plan", workspace_plan_version: 2 },
      },
    ],
  };
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, init?: RequestInit) => {
      calls.push(path);
      if (path.endsWith("/references/read")) {
        expect(JSON.parse(init!.body as string)).toEqual({
          kind: "plan",
          plan_id: "saved-plan",
        });
        return response({
          kind: "plan",
          request: { kind: "plan", plan_id: "saved-plan" },
          value: {
            title: "Current saved plan",
            question: "Current question",
            definition: { y_id: null, terms: [], y_codes: {}, parameters: {} },
            scope: {},
          },
        });
      }
      throw Error(path);
    }),
  );
  render(
    <ResearchActions
      study={{ server: { id: "r" } } as Study}
      task={task}
      actions={
        { state: state([suggested]), busy: false, unknown: false } as never
      }
      onFollow={vi.fn()}
    />,
  );
  expect(screen.queryByRole("button", { name: "原目标与版本" })).toBeNull();
  expect(screen.queryByRole("button", { name: /依据与详情/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "阅读当前保存方案" }));
  expect(
    await screen.findByRole("heading", { name: "Current saved plan" }),
  ).toBeTruthy();
  expect(calls).toHaveLength(1);
});

it("keeps the scientific question and answer without generic workflow explanations", () => {
  const asked = {
    ...question,
    rationale: "原资料没有区分规范与实际使用，需要你的领域判断。",
    affected_work: ["确定测量定义", "限定跨区域解释"],
    options: [
      { ...question.options[0], recommended_reason: "保留可核查的原始定义" },
    ],
  };
  const props = {
    study: { server: { id: "r" } } as Study,
    task,
    onFollow: vi.fn(),
  };
  const { rerender } = render(
    <ResearchActions {...props} actions={{ state: state([asked]) } as never} />,
  );
  expect(screen.getByText(asked.rationale)).toBeTruthy();
  expect(screen.getByLabelText("回答影响的工作").textContent).toContain(
    "限定跨区域解释",
  );
  expect(
    screen.queryByText("相关工作等待你的判断；不依赖此回答的工作可以继续。"),
  ).toBeNull();
  expect(screen.getByText("保留可核查的原始定义")).toBeTruthy();
  expect(screen.getByText("对后续工作的影响：接续原资料讨论")).toBeTruthy();
  rerender(
    <ResearchActions
      {...props}
      actions={{ state: state([{ ...asked, blocking: false }]) } as never}
    />,
  );
  expect(
    screen.queryByText("可稍后回答；不依赖此回答的工作继续推进。"),
  ).toBeNull();
  rerender(
    <ResearchActions
      {...props}
      actions={
        {
          state: {
            ...state([asked]),
            choices: [
              choice({
                operation_id: "expert-reply",
                question_id: question.id,
                outcome: "free_text",
                text: "只讨论实际使用",
              }),
            ],
          },
        } as never
      }
    />,
  );
  expect(screen.queryByRole("button", { name: /已回复的建议/ })).toBeNull();
  expect(screen.getByText("已提交回答")).toBeTruthy();
  expect(screen.getByText("只讨论实际使用")).toBeTruthy();
});

it("offers a refusal only for a single saved proposal and keeps skipped clarifications open", () => {
  const reply = vi.fn();
  const onWriteReply = vi.fn();
  const props = {
    study: { server: { id: "r" } } as Study,
    task,
    onFollow: vi.fn(),
    onWriteReply,
  };
  const proposal = {
    ...question.options[0],
    action: "adopt_proposal" as const,
    target: { proposal_id: "saved-proposal" },
  };
  const { rerender } = render(
    <ResearchActions {...props} actions={{ state: state(), reply } as never} />,
  );
  expect(screen.queryByRole("button", { name: "不采用此方案" })).toBeNull();
  expect(screen.queryByRole("button", { name: /跳过|暂缓/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "填写回答" }));
  expect(onWriteReply).toHaveBeenCalledWith(question.id);
  rerender(
    <ResearchActions
      {...props}
      answeringQuestionId={question.id}
      actions={{ state: state(), reply } as never}
    />,
  );
  expect(screen.queryByRole("button", { name: "填写回答" })).toBeNull();
  expect(reply).not.toHaveBeenCalled();
  rerender(
    <ResearchActions
      {...props}
      actions={{
        state: state([{ ...question, options: [proposal] }]),
        reply,
      } as never}
    />,
  );
  expect(screen.getByRole("button", { name: "填写回答" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "不采用此方案" }));
  expect(reply).toHaveBeenCalledExactlyOnceWith({
    question_id: question.id,
    text: "",
    outcome: "refuse",
  });
});

it("backs off completed action context reads and refreshes when task progress changes", async () => {
  vi.useFakeTimers();
  const fetch = vi.fn().mockImplementation(async () => response(state([])));
  vi.stubGlobal("fetch", fetch);
  const completed = {
    ...task,
    status: "succeeded",
    updated_at: "first",
  } as Task;
  const { rerender } = renderHook(
    ({ value }) => useResearchActions("r", value),
    { initialProps: { value: completed } },
  );
  await act(async () => {});
  await act(async () => {
    await vi.advanceTimersByTimeAsync(10000);
  });
  expect(fetch).toHaveBeenCalledTimes(1);
  rerender({ value: { ...completed, updated_at: "second" } });
  await act(async () => {});
  expect(fetch).toHaveBeenCalledTimes(2);
  rerender({ value: { ...completed, status: "running", updated_at: "third" } });
  await act(async () => {});
  expect(fetch).toHaveBeenCalledTimes(3);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1500);
  });
  expect(fetch).toHaveBeenCalledTimes(4);
});

it("retries an unavailable completed action context after five seconds", async () => {
  vi.useFakeTimers();
  const fetch = vi
    .fn()
    .mockRejectedValueOnce(new TypeError("offline"))
    .mockImplementation(async () => response(state([])));
  vi.stubGlobal("fetch", fetch);
  const { result } = renderHook(() =>
    useResearchActions("r", { ...task, status: "succeeded" }),
  );
  await act(async () => {});
  expect(result.current.readError).toBeTruthy();
  await act(async () => {
    await vi.advanceTimersByTimeAsync(5000);
  });
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(result.current.readError).toBe("");
});

it("reads action context again only when the observed database changes", async () => {
  vi.useFakeTimers();
  const fetch = vi.fn().mockImplementation(async () => response(state([])));
  vi.stubGlobal("fetch", fetch);
  const current = { ...task, status: "running" } as Task;
  const hook = renderHook(({ tag }) => useResearchActions("r", current, undefined, tag),
    { initialProps: { tag: "original" } });
  await act(async () => {});
  await act(async () => { await vi.advanceTimersByTimeAsync(6100); });
  expect(fetch).toHaveBeenCalledTimes(1);
  hook.rerender({ tag: "changed" });
  await act(async () => { await vi.advanceTimersByTimeAsync(1500); });
  expect(fetch).toHaveBeenCalledTimes(2);
  hook.unmount();
});
