// @vitest-environment jsdom
import { useState } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { components } from "../../shared/api/generated";
import type { Study } from "../../shared/study";
import type { ResearchObjectReference as DiscussionRequest } from "../../shared/api/workspace";
import { ModalDiscussionContext } from "../../shared/ModalAssistant";
import { Assistant } from "./Assistant";
import type { Task } from "./taskState";
import type { Assistance } from "./useAssistant";

type S = components["schemas"];
const origin = {
  task_id: "original-task",
  generation: 2,
  research_version: 1,

  resources: {},
  view: { center: "analysis", inspector: "assistant" },
} as S["ActionOrigin"];
const question: S["QuestionOut"] = {
  version: "research-question-v1",
  blocking: true,
  id: "q1",
  research_id: "r",
  origin,
  question: "先看哪份资料？",
  options: [
    {
      id: "source",
      label: "原始来源",
      action: "read",
      reason: "检查原始记录",
      consequence: "继续资料讨论",
      target: {},
      evidence_refs: [],
      gaps: [],
    },
  ],
  evidence_refs: [],
  gaps: [],
  visual: null,
  free_response: true,
  allow_refusal: true,
  allow_defer: true,
  created_at: "2026-10-15T01:00:00Z",
};
const originalTask = {
  references: [],
  id: "original-task",
  research_id: "r",
  kind: "assistant",
  status: "waiting_for_input",
  generation: 2,
  question: "如何继续这项研究？",
  result: {
    text: "先检查资料覆盖，再决定模型。",
    claims: [
      {
        basis: "inference",
        text: "这是资料认识的建议。",
        qualification: "尚未检查模型适用性。",
        evidence_refs: [],
        citation_status: "unresolved",
      },
    ],
  },
} as unknown as Task;
const study = {
  server: { id: "r", version: 1, evidence: null },
  draft: { question: "研究问题", measurements: [] },
  context: {},
  updateContext: vi.fn(),
  saveContinuity: vi.fn(),
  refresh: vi.fn(async () => {}),
} as unknown as Study;
let questions: S["QuestionOut"][],
  choices: S["ChoiceOut"][],
  applicable: boolean;
let mode: "ok" | "conflict" | "network";
let writes: S["UserChoice"][], operations: string[];
const saved = (body: S["UserChoice"]): S["ChoiceOut"] => ({
  version: "research-choice-v1",
  id: "choice",
  research_id: "r",
  origin,
  question_id: body.question_id,
  outcome: body.outcome,
  option_id: body.option_id ?? null,
  text: body.text,
  selected: body.option_id
    ? questions
        .find((q) => q.id === body.question_id)!
        .options.find((o) => o.id === body.option_id)!
    : null,
  continuation_task_id: ["refuse", "defer"].includes(body.outcome)
    ? null
    : "original-child",
  created_at: "2026-10-15T01:01:00Z",
});
const json = (value: unknown, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
const assistance = {
  tasks: [originalTask],
  busy: false,
  error: "",
  connectionError: "",
  send: vi.fn(),
  command: vi.fn(),
  followContinuation: vi.fn(async () => "original-child"),
} as unknown as Assistance;
function View({
  discussion,
  tasks = [originalTask],
  implicit,
  newDiscussion = false,
  onNewDiscussionChange,
  requestedTask,
  acceptedMessage,
}: {
  discussion?: DiscussionRequest;
  tasks?: Task[];
  implicit?: DiscussionRequest;
  newDiscussion?: boolean;
  onNewDiscussionChange?: (value: boolean) => void;
  requestedTask?: { id: string; questionId?: string };
  acceptedMessage?: Assistance["acceptedMessage"];
}) {
  const [prompt, setPrompt] = useState("未发送的普通消息");
  return (
    <ModalDiscussionContext.Provider value={implicit ?? null}>
      <Assistant
        requestedTask={requestedTask}
        newDiscussion={newDiscussion}
        onNewDiscussionChange={onNewDiscussionChange}
        study={study}
        assistance={{ ...assistance, tasks, acceptedMessage }}
        openCard={vi.fn()}
        prompt={prompt}
        setPrompt={setPrompt}
        references={discussion ? [discussion] : []}
        clearReferences={vi.fn()}
      />
    </ModalDiscussionContext.Provider>
  );
}
beforeEach(() => {
  questions = [question];
  choices = [];
  applicable = true;
  mode = "ok";
  writes = [];
  operations = [];
  vi.mocked(assistance.send).mockReset();
  vi.mocked(assistance.command).mockReset();
  vi.mocked(assistance.followContinuation).mockClear();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/actions/context"))
        return json({
          applicable,
          questions,
          choices,
          proposals: [],
          authorizations: [],
          receipts: [],
        });
      if (url.includes("/events?")) return json([]);
      if (url.endsWith("/actions/choices")) {
        const body = JSON.parse(String(init?.body));
        writes.push(body);
        if (mode === "conflict") {
          applicable = false;
          return json({ detail: "原背景变化" }, 409);
        }
        if (mode === "network") throw new TypeError("network unknown");
        const value = saved(body);
        choices.push(value);
        return json(value);
      }
      if (url.includes("/actions/operations/")) {
        operations.push(url);
        const value = saved(writes[0]);
        choices.push(value);
        return json(value);
      }
      throw new Error(`Unexpected read: ${url}`);
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const message = () =>
  screen.getByRole("textbox", { name: "助手消息" }) as HTMLTextAreaElement;

it.each([false, true])(
  "clears only the original draft after a late send receipt (new draft: %s)",
  async (newDraft) => {
    const { rerender } = render(<View newDiscussion />);
    fireEvent.change(message(), { target: { value: "Original request" } });
    if (newDraft)
      fireEvent.change(message(), { target: { value: "Later draft" } });
    rerender(
      <View
        newDiscussion
        acceptedMessage={{
          operationId: "original-operation",
          question: "Original request",
          references: [],
          taskId: "late",
        }}
      />,
    );
    await waitFor(() =>
      expect(message().value).toBe(newDraft ? "Later draft" : ""),
    );
  },
);

it("opens and answers the exact question requested from the research display", async () => {
  questions.push({ ...question, id: "q2", question: "比较哪两个类别？" });
  render(<View requestedTask={{ id: originalTask.id, questionId: "q2" }} />);
  await screen.findByRole("combobox", { name: "回复哪项建议" });
  expect(document.activeElement).toBe(
    screen.getByRole("heading", { name: "比较哪两个类别？" }),
  );
  expect(
    (
      screen.getByRole("combobox", {
        name: "回复哪项建议",
      }) as HTMLSelectElement
    ).value,
  ).toBe("q2");
  fireEvent.change(message(), { target: { value: "从妻居与从夫居" } });
  fireEvent.submit(message().closest("form")!);
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0].question_id).toBe("q2");
});

it("puts the answer and its qualification before compact suggestions, with one message field", async () => {
  render(<View />);
  const option = await screen.findByRole("button", { name: "提交选择：原始来源" });
  const answer = screen.getByText("先检查资料覆盖，再决定模型。");
  expect(
    answer.compareDocumentPosition(option) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(
    screen.getByText("尚未检查模型适用性。").compareDocumentPosition(option) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(screen.queryByText(/引用待修复/)).toBeNull();
  expect(screen.getAllByRole("textbox")).toHaveLength(1);
  expect(message().closest("form")?.className).toBe("assistant-compose");
  expect(
    screen.getAllByRole("button", { name: "提交选择：原始来源" }),
  ).toHaveLength(1);
  expect(screen.queryByText("回复上方建议即可；新消息草稿保留。")).toBeNull();
});

it("keeps separate replies per question and restores the ordinary draft after defer", async () => {
  questions.push({ ...question, id: "q2", question: "比较哪两个类别？" });
  render(<View />);
  await screen.findByLabelText("回复哪项建议");
  fireEvent.change(message(), { target: { value: "先核查来源" } });
  fireEvent.change(screen.getByLabelText("回复哪项建议"), {
    target: { value: "q2" },
  });
  expect(message().value).toBe("");
  fireEvent.change(message(), { target: { value: "比较 A 与 B" } });
  fireEvent.change(screen.getByLabelText("回复哪项建议"), {
    target: { value: "q1" },
  });
  expect(message().value).toBe("先核查来源");
  fireEvent.click(screen.getByRole("button", { name: "暂缓" }));
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0]).toMatchObject({
    question_id: "q1",
    outcome: "defer",
    text: "先核查来源",
    option_id: null,
  });
  await waitFor(() => expect(message().value).toBe("比较 A 与 B"));
  fireEvent.click(screen.getByRole("button", { name: "暂缓" }));
  await waitFor(() => expect(message().value).toBe("未发送的普通消息"));
  expect(assistance.followContinuation).not.toHaveBeenCalled();
  expect(assistance.send).not.toHaveBeenCalled();
});

it("sends a formal free reply through the original choice and follows its actual continuation", async () => {
  render(<View />);
  await screen.findByRole("button", { name: "提交选择：原始来源" });
  fireEvent.change(message(), {
    target: { value: "先看原始来源；暂不运行。" },
  });
  fireEvent.keyDown(message(), { key: "Enter", ctrlKey: true });
  fireEvent.keyDown(message(), { key: "Enter", ctrlKey: true });
  await waitFor(() =>
    expect(assistance.followContinuation).toHaveBeenCalledWith(
      "original-child",
    ),
  );
  expect(writes).toHaveLength(1);
  expect(writes[0]).toMatchObject({
    question_id: "q1",
    outcome: "free_text",
    option_id: null,
    text: "先看原始来源；暂不运行。",
  });
  expect(assistance.command).not.toHaveBeenCalled();
  expect(assistance.send).not.toHaveBeenCalled();
  expect(screen.getAllByRole("textbox")).toHaveLength(1);
});

it("preserves the reply on a 409 and disables actions for the changed background", async () => {
  mode = "conflict";
  render(<View />);
  const option = await screen.findByRole("button", { name: "提交选择：原始来源" });
  fireEvent.change(message(), { target: { value: "保留这份未完成的回复" } });
  fireEvent.click(screen.getByRole("button", { name: "回复" }));
  await screen.findByRole("alert");
  await waitFor(() => expect(message().disabled).toBe(true));
  expect(message().value).toBe("保留这份未完成的回复");
  expect((option as HTMLButtonElement).disabled).toBe(true);
  expect(assistance.send).not.toHaveBeenCalled();
});

it("recovers the original receipt after network failure instead of creating another reply", async () => {
  mode = "network";
  render(<View />);
  await screen.findByRole("button", { name: "提交选择：原始来源" });
  fireEvent.change(message(), { target: { value: "原回复" } });
  fireEvent.click(screen.getByRole("button", { name: "回复" }));
  const retry = await screen.findByRole("button", { name: "重试上次提交" });
  expect(message().value).toBe("原回复");
  fireEvent.click(retry);
  await waitFor(() =>
    expect(assistance.followContinuation).toHaveBeenCalledWith(
      "original-child",
    ),
  );
  expect(writes).toHaveLength(1);
  expect(operations[0]).toContain(writes[0].operation_id);
});

it("keeps attachments in the original formal reply unless new discussion is explicit", async () => {
  const { rerender } = render(<View />);
  await screen.findByRole("button", { name: "提交选择：原始来源" });
  fireEvent.change(message(), { target: { value: "当前建议的草稿" } });
  const discussion = {
    kind: "wide",
    preparation_job_id: "original-preparation",
    read: {
      source_preparation_id: "original-source",
      expected_generation: 3,
      preparation_id: "original-source",
      offset: 50,
      limit: 20,
      query: {
        variable_ids: null,
        scope: { family_roots: null, society_areas: null },
      },
    },
  } as unknown as DiscussionRequest;
  rerender(<View discussion={discussion} />);
  expect(message().value).toBe("当前建议的草稿");
  fireEvent.click(screen.getByRole("button", { name: "回复" }));
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0]).toMatchObject({
    text: "当前建议的草稿",
    references: [discussion],
  });
  rerender(<View discussion={discussion} newDiscussion />);
  expect(message().value).toBe("未发送的普通消息");
  fireEvent.click(screen.getByRole("button", { name: "发送并讨论" }));
  await waitFor(() =>
    expect(assistance.send).toHaveBeenCalledWith("未发送的普通消息", {
      references: [discussion],
      parentTaskId: null,
    }),
  );
  expect(writes).toHaveLength(1);
});

it("uses the visible completed discussion as the parent of an ordinary message", async () => {
  questions = [];
  const finished = {
    ...originalTask,
    id: "finished",
    status: "succeeded",
    question: "原来已完成的讨论",
  } as Task;
  render(
    <View
      tasks={[finished, originalTask]}
      requestedTask={{ id: finished.id }}
    />,
  );
  await screen.findByText(finished.question, { selector: ".user-question" });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() =>
    expect(assistance.send).toHaveBeenCalledWith("未发送的普通消息", {
      references: [],
      parentTaskId: finished.id,
    }),
  );
  expect(assistance.command).not.toHaveBeenCalled();
});

it("removes completed status lines and keeps the reading position when only status changes", async () => {
  questions = [];
  const running = { ...originalTask, status: "running" } as Task;
  const { rerender, container } = render(<View tasks={[running]} />);
  const output = container.querySelector(".assistant-output")!;
  output.scrollTop = 210;
  rerender(<View tasks={[{ ...running, status: "succeeded" } as Task]} />);
  await waitFor(() =>
    expect(container.querySelector(".assistant-progress")).toBeNull(),
  );
  expect(output.scrollTop).toBe(210);
  expect(screen.queryByText("回答已就绪")).toBeNull();
});

it("keeps window focus outside manual attachments and expert replies", async () => {
  const implicit = {
    kind: "variable",
    measurement: { id: "implicit", sha256: "sha" },
    concept: null,
  } as DiscussionRequest;
  const explicit = {
    kind: "variable",
    measurement: { id: "explicit", sha256: "sha" },
    concept: null,
  } as DiscussionRequest;
  const { rerender } = render(<View implicit={implicit} />);
  await screen.findByRole("button", { name: "提交选择：原始来源" });
  expect(screen.queryByRole("button", { name: "implicit" })).toBeNull();
  rerender(<View implicit={implicit} discussion={explicit} />);
  expect(screen.getByRole("button", { name: "explicit" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "implicit" })).toBeNull();
  rerender(<View implicit={implicit} />);
  expect(screen.queryByRole("button", { name: "移除引用 1" })).toBeNull();
  fireEvent.change(message(), { target: { value: "仍然回答原问题" } });
  fireEvent.click(screen.getByRole("button", { name: "回复" }));
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0]).toMatchObject({ references: [], text: "仍然回答原问题" });
});

it("offers an intentional branch while preserving the separate answer and discussion drafts", async () => {
  const change = vi.fn();
  const { rerender } = render(<View onNewDiscussionChange={change} />);
  await screen.findByRole("button", { name: "提交选择：原始来源" });
  fireEvent.change(message(), { target: { value: "原建议回答" } });
  fireEvent.click(screen.getByRole("button", { name: "另开讨论" }));
  expect(change).toHaveBeenLastCalledWith(true);
  rerender(<View newDiscussion onNewDiscussionChange={change} />);
  expect(message().value).toBe("未发送的普通消息");
  expect(screen.getByRole("button", { name: "发送并讨论" }).textContent).toBe(
    "发送并讨论",
  );
  fireEvent.click(screen.getByRole("button", { name: "返回回答" }));
  expect(change).toHaveBeenLastCalledWith(false);
  rerender(<View onNewDiscussionChange={change} />);
  expect(message().value).toBe("原建议回答");
});
