// @vitest-environment jsdom
import { useState } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useTurnDelivery } from "../../app/researchFollowing";
import type { components } from "../../shared/api/generated";
import type { Study } from "../../shared/study";
import type { ResearchObjectReference as DiscussionRequest } from "../../shared/api/workspace";
import { ModalDiscussionContext } from "../../shared/ModalAssistant";
import { readingKey } from "./DraftReading";
import {
  RESEARCH_ELEMENT_MIME,
  type ResearchAttachment,
} from "../../shared/ResearchElement";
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
const clearReferences = vi.fn();
const variable = (id: string): DiscussionRequest => ({
  kind: "variable",
  measurement: { id, sha256: "sha" },
  concept: null,
});
function View({
  workStatusManaged,
  discussion,
  attachmentRequest,
  tasks = [originalTask],
  loadingTasks = false,
  implicit,
  inquiryAtSend,
  unconfirmed,
  newDiscussion = false,
  requestedTask,
  deliveredTaskId,
  acceptedMessage,
  replaceMessage,
  openPair,
  resume,
}: {
  workStatusManaged?: boolean;
  openPair?: React.ComponentProps<typeof Assistant>["onOpenDelivery"];
  resume?: React.ComponentProps<typeof Assistant>["onResumePosition"];
  discussion?: DiscussionRequest;
  attachmentRequest?: ResearchAttachment;
  tasks?: Task[];
  loadingTasks?: boolean;
  implicit?: DiscussionRequest;
  inquiryAtSend?: string;
  unconfirmed?: Assistance["unconfirmed"];
  newDiscussion?: boolean;
  requestedTask?: { id: string; questionId?: string };
  deliveredTaskId?: string;
  acceptedMessage?: Assistance["acceptedMessage"];
  replaceMessage?: Assistance["replaceMessage"];
}) {
  const [prompt, setPrompt] = useState("未发送的普通消息");
  const [addedReferences, setAddedReferences] = useState<DiscussionRequest[]>([]);
  return (
    <ModalDiscussionContext.Provider value={implicit ?? null}>
      <Assistant
        workStatusManaged={workStatusManaged}
        onOpenDelivery={openPair}
        onResumePosition={resume}
        requestedTask={requestedTask}
        deliveredTaskId={deliveredTaskId}
        newDiscussion={newDiscussion}
        study={study}
        inquiryAtSend={inquiryAtSend}
        assistance={{ ...assistance, tasks, loadingTasks, acceptedMessage, replaceMessage, unconfirmed }}
        openCard={vi.fn()}
        prompt={prompt}
        setPrompt={setPrompt}
        references={discussion ? [discussion, ...addedReferences] : addedReferences}
        attachmentRequest={attachmentRequest}
        replaceReferences={setAddedReferences}
        removeReference={at => setAddedReferences(prev => prev.filter((_, index) => index !== at))}
        addReference={(reference) =>
          setAddedReferences((current) => [...current, structuredClone(reference)])
        }
        clearReferences={clearReferences}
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
  clearReferences.mockClear();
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

const fillAnswer = (card: HTMLElement = document.body) =>
  fireEvent.click(within(card).getByRole("button", { name: "填写回答" }));
const submitAnswer = () =>
  fireEvent.click(screen.getByRole("button", { name: "提交回答" }));
const exitAnswer = () =>
  fireEvent.click(screen.getByRole("button", { name: "退出回答" }));
const questionCard = (text: string) =>
  screen.getAllByRole("region", { name: "助手的正式问题" }).find(
    (card) => within(card).queryByRole("heading", { name: text }),
  )!;

it("locates the exact question from the research display and waits for an explicit answer", async () => {
  const other = { ...question, id: "q2", question: "比较哪两个类别？" };
  questions.push(other);
  render(<View requestedTask={{ id: originalTask.id, questionId: other.id }} />);
  const heading = await screen.findByRole("heading", { name: other.question });
  await waitFor(() => expect(document.activeElement).toBe(heading));
  expect(heading.closest("details")?.open).toBe(true);
  expect(message().value).toBe("未发送的普通消息");
  expect(screen.queryByRole("button", { name: "提交回答" })).toBeNull();
  expect(screen.queryByRole("combobox", { name: "回复哪项建议" })).toBeNull();
  fillAnswer(questionCard(other.question));
  expect(message().value).toBe("");
  fireEvent.change(message(), { target: { value: "从妻居与从夫居" } });
  submitAnswer();
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0]).toMatchObject({
    question_id: other.id,
    outcome: "free_text",
    text: "从妻居与从夫居",
  });
});

it("sends an ordinary follow-up under the current waiting discussion", async () => {
  render(<View />);
  await screen.findByRole("button", { name: "填写回答" });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() =>
    expect(assistance.send).toHaveBeenCalledExactlyOnceWith(
      "未发送的普通消息",
      { references: [], parentTaskId: originalTask.id },
    ),
  );
  expect(writes).toHaveLength(0);
  expect(assistance.command).not.toHaveBeenCalled();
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

it("opens the selected checklist reply and keeps the resolved question visible only once", async () => {
  const other = { ...question, id: "q2", question: "要比较哪些类别？" };
  questions.push(other);
  render(
    <View tasks={[{
      ...originalTask,
      result: { ...originalTask.result!, question: other.question },
    }]} />,
  );
  const checklist = await screen.findByRole("region", { name: "待你处理" });
  fillAnswer(questionCard(other.question));
  await waitFor(() => expect(document.activeElement).toBe(message()));
  fireEvent.change(message(), { target: { value: "先完成另一项判断" } });
  submitAnswer();
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0].question_id).toBe(other.id);
  await waitFor(() =>
    expect(within(checklist).queryByText(other.question)).toBeNull(),
  );
  expect(screen.getAllByText(other.question)).toHaveLength(1);
});

it("labels the exact historical reply in the draft without changing the submitted reference", async () => {
  const reference: DiscussionRequest = { kind: "activity", source: { kind: "message", id: "462" }, activity_id: null };
  const attachment: ResearchAttachment = {
    researchId: "r", intent: "ask", selectionLabel: "助手原回复　12月14日 00:04", references: [reference],
  };
  render(<View attachmentRequest={attachment} />);
  await screen.findByRole("button", { name: /助手原回复.*12月14日 00:04/ });
  expect(message().value).toBe("未发送的普通消息");
  expect(attachment.references).toEqual([reference]);
});

it("keeps the verified pair name in the draft when a different code selection is in view", async () => {
  const pair: DiscussionRequest = { kind: "code", run_id: "r1", artifact_name: "members.csv", row_indices: [2, 5] };
  const attachment: ResearchAttachment = {
    researchId: "r", intent: "ask", selectionLabel: "Family", references: [pair],
  };
  const { rerender } = render(<View attachmentRequest={attachment} />);
  await screen.findByRole("button", { name: "Family（2 条记录）" });
  rerender(<View attachmentRequest={attachment} implicit={{ ...pair, row_indices: [2] }} />);
  expect(screen.getByRole("button", { name: "Family（2 条记录）" })).toBeTruthy();
  expect(screen.getByText(/members.csv（第 3 条记录）/)).toBeTruthy();
  expect(attachment.references).toEqual([pair]);
});

it("replaces a single cited selection and can undo it without reverting newer text", async () => {
  questions = [];
  const first: DiscussionRequest = {kind:"code", run_id:"r1", artifact_name:"plot", selection_ids:["a"]};
  const second = {...first, selection_ids:["b"]};
  const a: ResearchAttachment = {researchId:"r", intent:"ask", selectionLabel:"甲组 30%", references:[first]};
  const {rerender} = render(<View tasks={[]} attachmentRequest={a} implicit={first}/>);
  await screen.findByRole("button", {name:"甲组 30%"});
  rerender(<View tasks={[]} attachmentRequest={a} implicit={second}/>);
  fireEvent.click(screen.getByRole("button", {name:"用当前选区替换引用 1"}));
  expect(screen.queryByRole("button", {name:"甲组 30%"})).toBeNull();
  fireEvent.change(message(), {target:{value:"继续写的话"}});
  fireEvent.click(screen.getByRole("button", {name:"撤销引用变更"}));
  expect(message().value).toBe("继续写的话");
  expect(screen.getByRole("button", {name:"甲组 30%"})).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: "移除引用 1"}));
  fireEvent.keyDown(message(),{ctrlKey:true,key:"Enter"});
  await waitFor(() => expect(assistance.send).toHaveBeenCalledWith("继续写的话", {
    parentTaskId:null, references:[], reading_cleared:true,
  }));
});

it("keeps an explicit selection question in the ordinary draft while a formal reply is in progress", async () => {
  const { rerender } = render(<View />);
  await screen.findByRole("button", { name: "填写回答" });
  fillAnswer();
  fireEvent.change(message(), { target: { value: "先核对资料" } });
  rerender(<View attachmentRequest={{ researchId: "r", intent: "ask", references: [variable("所选资料")] }} />);
  expect(message().value).toBe("未发送的普通消息");
  expect(screen.getByRole("button", { name: "所选资料" })).toBeTruthy();
  fillAnswer();
  expect(message().value).toBe("先核对资料");
  expect(screen.queryByRole("button", { name: "所选资料" })).toBeNull();
  expect(writes).toHaveLength(0);
});

it("preserves the ordinary draft and each formal draft when switching questions or exiting", async () => {
  const other = { ...question, id: "q2", question: "比较哪两个类别？" };
  questions.push(other);
  const ordinaryReference = variable("普通草稿资料");
  const firstReference = variable("第一题资料");
  const secondReference = variable("第二题资料");
  const { rerender } = render(<View discussion={ordinaryReference} />);
  await screen.findByRole("heading", { name: other.question });
  fillAnswer(questionCard(question.question));
  expect(screen.queryByRole("button", { name: "普通草稿资料" })).toBeNull();
  fireEvent.change(message(), { target: { value: "先核查来源" } });
  const request = { researchId: "r", references: [firstReference] };
  rerender(<View discussion={ordinaryReference} attachmentRequest={request} />);
  expect(screen.getByRole("button", { name: "第一题资料" })).toBeTruthy();
  const form = within(message().closest("form")!);
  expect(form.queryByRole("button", { name: "拒绝" })).toBeNull();
  expect(form.queryByRole("button", { name: "暂缓" })).toBeNull();

  fillAnswer(questionCard(other.question));
  expect(message().value).toBe("");
  expect(screen.queryByRole("button", { name: "第一题资料" })).toBeNull();
  fireEvent.change(message(), { target: { value: "比较 A 与 B" } });
  const dropped = JSON.stringify({ researchId: "r", references: [secondReference] });
  fireEvent.drop(message(), {
    dataTransfer: {
      types: [RESEARCH_ELEMENT_MIME],
      getData: (type: string) => type === RESEARCH_ELEMENT_MIME ? dropped : "",
    },
  });
  expect(screen.getByRole("button", { name: "第二题资料" })).toBeTruthy();
  exitAnswer();
  expect(message().value).toBe("未发送的普通消息");
  expect(screen.getByRole("button", { name: "普通草稿资料" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "第一题资料" })).toBeNull();
  expect(screen.queryByRole("button", { name: "第二题资料" })).toBeNull();

  fillAnswer(questionCard(question.question));
  expect(message().value).toBe("先核查来源");
  expect(screen.getByRole("button", { name: "第一题资料" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "第二题资料" })).toBeNull();
  fillAnswer(questionCard(other.question));
  expect(message().value).toBe("比较 A 与 B");
  expect(screen.getByRole("button", { name: "第二题资料" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "第一题资料" })).toBeNull();
  expect(writes).toHaveLength(0);
  expect(assistance.send).not.toHaveBeenCalled();
});

it("sends a formal free reply through the original choice and follows its actual continuation", async () => {
  render(<View />);
  await screen.findByRole("button", { name: "提交选择：原始来源" });
  fillAnswer();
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
  fillAnswer();
  fireEvent.change(message(), { target: { value: "保留这份未完成的回复" } });
  submitAnswer();
  await screen.findByRole("alert");
  await waitFor(() => expect(message().readOnly).toBe(true));
  expect(message().value).toBe("保留这份未完成的回复");
  expect(screen.queryByRole("region", { name: "待你处理" })).toBeNull();
  expect((screen.getByRole("button", { name: "提交回答" }) as HTMLButtonElement).disabled).toBe(true);
  exitAnswer();
  expect(message().value).toBe("未发送的普通消息");
  expect((option as HTMLButtonElement).disabled).toBe(true);
  expect(assistance.send).not.toHaveBeenCalled();
});

it("recovers the original receipt after network failure instead of creating another reply", async () => {
  mode = "network";
  render(<View />);
  await screen.findByRole("button", { name: "提交选择：原始来源" });
  fillAnswer();
  fireEvent.change(message(), { target: { value: "原回复" } });
  submitAnswer();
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

it("submits only formal attachments and preserves ordinary attachments for a new discussion", async () => {
  const ordinaryReference = variable("普通草稿资料");
  const { rerender } = render(<View discussion={ordinaryReference} />);
  await screen.findByRole("button", { name: "提交选择：原始来源" });
  fillAnswer();
  fireEvent.change(message(), { target: { value: "当前建议的草稿" } });
  const discussion = {
kind:"code",run_id:"original",artifact_name:"inputs.csv",row_indices:[50,51]} satisfies DiscussionRequest;
  rerender(
    <View
      discussion={ordinaryReference}
      attachmentRequest={{ researchId: "r", references: [discussion] }}
    />,
  );
  expect(message().value).toBe("当前建议的草稿");
  submitAnswer();
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0]).toMatchObject({
    text: "当前建议的草稿",
    references: [discussion],
  });
  expect(clearReferences).not.toHaveBeenCalled();
  rerender(<View discussion={ordinaryReference} newDiscussion />);
  expect(message().value).toBe("未发送的普通消息");
  fireEvent.click(screen.getByRole("button", { name: "发送并讨论" }));
  await waitFor(() =>
    expect(assistance.send).toHaveBeenCalledWith("未发送的普通消息", {
      references: [ordinaryReference],
      parentTaskId: null,
    }),
  );
  expect(writes).toHaveLength(1);
});

it("previews the visible answer beside the ordinary draft while preserving the unsubmitted formal reply", async () => {
  const ordinaryReference = variable("普通草稿资料");
  const formalReference = variable("正式回答资料");
  const { rerender } = render(<View discussion={ordinaryReference} />);
  await screen.findByRole("button", { name: "提交选择：原始来源" });
  fillAnswer();
  fireEvent.change(message(), { target: { value: "未提交的正式回答" } });
  rerender(
    <View
      discussion={ordinaryReference}
      attachmentRequest={{ researchId: "r", references: [formalReference] }}
    />,
  );
  const answer = screen.getByText("先检查资料覆盖，再决定模型。");
  fireEvent.click(
    within(answer.closest<HTMLElement>(".assistant-message")!).getByRole(
      "button",
      { name: "从这里继续讨论" },
    ),
  );
  expect(message().value).toBe("未发送的普通消息");
  const composer = within(message().closest("form")!);
  expect(composer.getAllByText("先检查资料覆盖，再决定模型。")).toHaveLength(1);
  expect(screen.getByRole("button", { name: "普通草稿资料" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "正式回答资料" })).toBeNull();
  expect(writes).toHaveLength(0);
  expect(assistance.send).not.toHaveBeenCalled();
  fillAnswer();
  expect(message().value).toBe("未提交的正式回答");
  expect(composer.queryByRole("group", { name: "正在回复" })).toBeNull();
  exitAnswer();
  expect(message().value).toBe("未发送的普通消息");
  expect(composer.getByRole("group", { name: "正在回复" }).textContent).toContain("先检查资料覆盖，再决定模型。");
  fireEvent.click(composer.getByRole("button", { name: "取消引用" }));
  expect(composer.queryByText("先检查资料覆盖，再决定模型。")).toBeNull();
  fillAnswer();
  expect(message().value).toBe("未提交的正式回答");
  expect(screen.getByRole("button", { name: "正式回答资料" })).toBeTruthy();
});

it.each(["click", "Escape"])("restores the composer draft and editing focus after %s cancellation", async (gesture) => {
  questions = [];
  const editable = {
    ...originalTask,
    status: "succeeded",
    editable_message: { event_id: 1, text: "已发送的消息", references: [] },
  } as Task;
  const replaceMessage = vi.fn(async () => editable);
  const ordinaryReference = variable("普通草稿资料");
  render(<View tasks={[editable]} discussion={ordinaryReference} replaceMessage={replaceMessage} />);
  fireEvent.click(await screen.findByRole("button", { name: "修改最近一条消息" }));
  const edit = screen.getByRole("textbox", { name: "修改消息" }) as HTMLTextAreaElement;
  expect(edit.value).toBe("已发送的消息");
  expect(screen.queryByRole("textbox", { name: "助手消息" })).toBeNull();
  expect(screen.queryByRole("button", { name: "普通草稿资料" })).toBeNull();
  fireEvent.change(edit, { target: { value: "修改后的消息" } });
  if (gesture === "Escape") fireEvent.keyDown(edit, { key: "Escape" });
  else fireEvent.click(screen.getByRole("button", { name: "取消" }));
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "修改最近一条消息" }));
  expect(screen.queryByRole("textbox", { name: "修改消息" })).toBeNull();
  expect(screen.getByText("已发送的消息")).toBeTruthy();
  expect(message().value).toBe("未发送的普通消息");
  expect(screen.getByRole("button", { name: "普通草稿资料" })).toBeTruthy();
  expect(replaceMessage).not.toHaveBeenCalled();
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
  fillAnswer();
  fireEvent.change(message(), { target: { value: "仍然回答原问题" } });
  submitAnswer();
  await waitFor(() => expect(writes).toHaveLength(1));
  expect(writes[0]).toMatchObject({ references: [], text: "仍然回答原问题" });
});

it("does not open the pending list or replace the discussion until the user asks to answer", async () => {
  questions = [{ ...question, blocking: false }];
  render(<View />);
  const list = await screen.findByRole("region", { name: "待你处理" });
  const details = list.querySelector("details")!;
  expect(details.open).toBe(false);
  expect(list.querySelector(".pending-reason")).toBeNull();
  fireEvent.click(within(list).getByText("1 项待回答，可稍后补充"));
  expect(details.open).toBe(true);
  expect(message().value).toBe("未发送的普通消息");
  fillAnswer(list);
  expect(message().value).toBe("");
  exitAnswer();
  expect(message().value).toBe("未发送的普通消息");
});

const rows = (indices: number[]): DiscussionRequest => ({
  kind: "code", run_id: "named", artifact_name: "members.csv", row_indices: indices,
});

it("keeps the draft on its selected row when a background answer completes the same discussion", async () => {
  questions = [];
  const original = { ...originalTask, status: "succeeded" as const };
  const delivered = { ...original, id: "notice", origin: "host_continuation" as const,
    parent_id: original.id, question: "internal-background-notification" };
  const { rerender } = render(<View tasks={[original]} implicit={rows([2])} />);
  fireEvent.change(message(), { target: { value: "这几种语言来自哪些语系？" } });
  rerender(<View tasks={[original, delivered]} implicit={rows([2])} requestedTask={{ id: delivered.id }} />);
  expect(screen.queryByText("草稿所指")).toBeNull();
  expect(message().value).toBe("这几种语言来自哪些语系？");
  rerender(<View tasks={[original, delivered]} implicit={rows([5])} requestedTask={{ id: delivered.id }} />);
  fireEvent.click(screen.getByRole("button", { name: "更换" }));
  expect(screen.queryByText(/internal-background-notification/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "保留原处" }));
  fireEvent.keyDown(message(), { key: "Enter", ctrlKey: true });
  await waitFor(() => expect(assistance.send).toHaveBeenCalledExactlyOnceWith("这几种语言来自哪些语系？", {
    parentTaskId: original.id, viewing: rows([2]), references: [],
  }));
});

it("preserves exact members and parent when a separate discussion arrives while writing", async () => {
  questions = [];
  const original = { ...originalTask, status: "succeeded" as const };
  const another = { ...original, id: "later", question: "另一组语言的分布如何？" };
  const { rerender } = render(<View tasks={[original]} implicit={rows([685, 979])} />);
  fireEvent.change(message(), { target: { value: "这两种语言" } });
  rerender(<View tasks={[original, another]} implicit={rows([5, 7])} requestedTask={{ id: another.id }} />);
  fireEvent.change(message(), { target: { value: "这两种语言为什么在这里？" } });
  fireEvent.click(screen.getByRole("button", { name: "更换" }));
  expect(screen.getByText(/另一组语言的分布如何？/, { selector: ".assistant-draft-reading span" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "保留原处" }));
  fireEvent.keyDown(message(), { key: "Enter", ctrlKey: true });
  await waitFor(() => expect(assistance.send).toHaveBeenCalledExactlyOnceWith("这两种语言为什么在这里？", {
    parentTaskId: original.id, viewing: rows([685, 979]), references: [],
  }));
});

it("compares equally sized ranges and ignores a late receipt for the previous range", async () => {
  questions = [];
  const { rerender } = render(<View tasks={[]} implicit={rows([2, 9])} />);
  fireEvent.change(message(), { target: { value: "读这两条" } });
  rerender(<View tasks={[]} implicit={rows([2, 8])} />);
  fireEvent.click(screen.getByRole("button", { name: "更换" }));
  expect(screen.getByText(/原表第 3、10 条/)).toBeTruthy();
  expect(screen.getByText(/原表第 3、9 条/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "改用当前" }));
  expect(document.activeElement).toBe(message());
  rerender(<View tasks={[]} implicit={rows([2, 8])} acceptedMessage={{
    taskId: "late", operationId: "earlier", question: "读这两条", references: [],
    destinationKey: readingKey({ parentTaskId: null, viewing: rows([2, 9]) }),
  }} />);
  expect(message().value).toBe("读这两条");
  expect(screen.queryByText("草稿所指")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(assistance.send).toHaveBeenCalledWith("读这两条", {
    parentTaskId: null, viewing: rows([2, 8]), references: [],
  }));
});

it("retains a question on the research graph but releases the old target when the text is cleared", async () => {
  questions = [];
  const { rerender } = render(<View tasks={[]} implicit={rows([2, 9])} />);
  fireEvent.change(message(), { target: { value: "原文" } });
  fireEvent.change(message(), { target: { value: "  " } });
  rerender(<View tasks={[]} inquiryAtSend="original-inquiry" />);
  fireEvent.change(message(), { target: { value: "为什么？" } });
  rerender(<View tasks={[]} inquiryAtSend="another-inquiry" />);
  fireEvent.keyDown(message(), { key: "Enter", ctrlKey: true });
  await waitFor(() => expect(assistance.send).toHaveBeenCalledWith("为什么？", {
    parentTaskId: null, inquiry_id: "original-inquiry", references: [],
  }));
});

it("switches and undoes a report edition without undoing later text", async () => {
  questions = [];
  const old = { kind: "report", report_id: "r40" } as const;
  const latest = { ...old, report_id: "r37" };
  const { rerender } = render(<View tasks={[]} implicit={old} />);
  fireEvent.change(message(), { target: { value: "分母" } });
  rerender(<View tasks={[]} implicit={latest} />);
  fireEvent.click(screen.getByRole("button", { name: "更换" }));
  fireEvent.click(screen.getByRole("button", { name: "改用当前" }));
  fireEvent.change(message(), { target: { value: "分母为什么变了？" } });
  fireEvent.click(screen.getByRole("button", { name: "撤销引用变更" }));
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(assistance.send).toHaveBeenCalledWith("分母为什么变了？", {
    parentTaskId: null, viewing: old, references: [],
  }));
});

it("keeps the discussion but never brings back an explicitly dismissed reading", async () => {
  questions = [];
  const original = { ...originalTask, status: "succeeded" as const };
  const { rerender } = render(<View tasks={[original]} implicit={rows([1])} />);
  fireEvent.click(screen.getByRole("button", { name: "本条消息不带入当前查看的内容" }));
  rerender(<View tasks={[original]} implicit={rows([9])} />);
  fireEvent.change(message(), { target: { value: "这个问题还有哪些方向？" } });
  expect(screen.queryByText("草稿所指")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(assistance.send).toHaveBeenCalledWith("这个问题还有哪些方向？", {
    parentTaskId: original.id, references: [], reading_cleared: true,
  }));
});

it("allows editing while awaiting confirmation but never posts a second question on Ctrl+Enter", async () => {
  questions = [];
  const reconcile = vi.fn().mockResolvedValue(undefined);
  render(<View tasks={[]} unconfirmed={{ question: "上一个问题", references: [rows([1])], reconcile }} />);
  expect(document.querySelector(".assistant-unconfirmed")?.textContent).toContain("第 2 条记录");
  fireEvent.change(message(), { target: { value: "新的草稿" } });
  fireEvent.keyDown(message(), { key: "Enter", ctrlKey: true });
  expect(assistance.send).not.toHaveBeenCalled();
  expect((screen.getByRole("button", { name: "发送" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "核对并补发" }));
  expect(reconcile).toHaveBeenCalledOnce();
  expect(message().value).toBe("新的草稿");
});

it("keeps an early draft attached to the restored discussion when the task list arrives", async () => {
  questions = [];
  const { rerender } = render(<View tasks={[]} loadingTasks />);
  fireEvent.change(message(), { target: { value: "继续解释刚才的表" } });
  expect((screen.getByRole("button", { name: "发送" }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.keyDown(message(), { key: "Enter", ctrlKey: true });
  expect(assistance.send).not.toHaveBeenCalled();
  rerender(<View tasks={[{ ...originalTask, status: "succeeded" }]} />);
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(assistance.send).toHaveBeenCalledWith(
    "继续解释刚才的表", expect.objectContaining({ parentTaskId: originalTask.id }),
  ));
});

it("cancels the selected queued message only, even after its original attempt ends", async () => {
  questions = [];
  const original = { ...originalTask, status: "running", result: null } as Task;
  const child = {
    ...original, id: "waiting", parent_id: original.id, question: "原来那张表能先看吗？",
    interrupted_work: { task_id: original.id, generation: original.generation },
    origin: "user", status: "queued",
  } as Task;
  const stop = vi.mocked(assistance.command).mockResolvedValue({ ...child, status: "stopped" });
  const view = render(<View workStatusManaged tasks={[original, child]} />);
  fireEvent.click(await screen.findByRole("button", { name: "停止这条追问" }));
  expect(stop).toHaveBeenCalledExactlyOnceWith(child, "stop");
  view.rerender(<View workStatusManaged tasks={[
    { ...original, generation: original.generation + 1 }, child,
  ]} />);
  expect(screen.queryByRole("button", { name: "停止这条追问" })).toBeNull();
  expect(screen.queryByText(/等助手处理完/)).toBeNull();
  fireEvent.click(await screen.findByRole("button", { name: "取消排队" }));
  expect(stop).toHaveBeenLastCalledWith(child, "stop");
});

it("sends a follow-up from an early artifact and links back to the resumed work", async () => {
  questions = [];
  const original = { ...originalTask, status: "running", result: null } as Task;
  const chart = { kind: "code", run_id: "code1", artifact_name: "plot.png" } as const;
  const attached = variable("group");
  const child = {
    ...original, id: "followup", parent_id: original.id, question: "图中比较了哪两组？",
    interrupted_work: { task_id: original.id, generation: original.generation },
    status: "queued",
  } as Task;
  const view = render(<View tasks={[original]} implicit={chart} discussion={attached} />);
  fireEvent.change(message(), { target: { value: child.question } });
  fireEvent.click(screen.getByRole("button", { name: "发送并讨论" }));
  await waitFor(() => expect(assistance.send).toHaveBeenCalledWith(child.question, {
    references: [attached], viewing: chart, parentTaskId: original.id,
  }));
  view.rerender(<View tasks={[original, child]} />);
  await screen.findByText("追问已排队，等助手处理完当前这一步");
  const answer = { ...child, status: "succeeded", result: { text: "南北两组。" } } as Task;
  view.rerender(<View tasks={[original, answer]} />);
  await screen.findByRole("button", { name: "原任务正在继续" });
  view.rerender(<View tasks={[{ ...original, status: "succeeded" }, answer]} />);
  fireEvent.click(await screen.findByRole("button", { name: "原任务已完成" }));
  await screen.findByText(original.question, {selector: ".user-question"});
});

it("keeps the follow-up readable and opens the answer from its actual background continuation", async () => {
  questions = [];
  const first = { ...originalTask, status: "succeeded", result: {
    text: "正在按语系重抽。", disposition: "wait_background",
  }} as Task;
  const origin = { task_id: first.id, generation: first.generation };
  const child = { ...first, id: "question", parent_id: first.id, question: "有几个语系？",
    interrupted_work: origin, result: { text: "142 个语系。" } } as Task;
  const resumed = { ...first, id: "delivery", origin: "host_continuation",
    parent_id: first.id, background_from: origin, question: "Internal notice",
    result: { text: "重抽完成，区间跨过了一。", disposition: "deliver" },
    products: ["样本表", "逐次结果"].map((label) => ({
      artifact_category: "table", label,
      target: { kind: "code", id: "fitted", artifact_name: label + ".csv" },
    })),
  } as Task;
  const stale = { ...resumed, background_from: { ...origin, generation: 1 } };
  const open = vi.fn();
  const show = (delivery: Task) => <View tasks={[first, child, delivery]} openPair={open} />;
  const view = render(show(stale));
  expect(screen.queryByText(/一起看成果/)).toBeNull();
  expect(screen.getByRole("button", {name: "查看原任务进展"})).toBeTruthy();
  fireEvent.change(message(), { target: { value: "我想细看这个结果" } });
  view.rerender(show(resumed));
  expect(screen.getByText("142 个语系。")).toBeTruthy();
  const reply = await screen.findByRole("button", { name: "查看原问题的答复" });
  fireEvent.click(reply);
  await screen.findByText("重抽完成，区间跨过了一。");
  expect(screen.queryByText("Internal notice")).toBeNull();
  expect(open).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole("button", { name: "返回刚才的追问" }));
  expect(message().value).toBe("我想细看这个结果");
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "查看原问题的答复" }));
});

it("delivers the answering follow-up and parents the next message to the discussion being read", async () => {
  questions = [];
  const original = {
    ...originalTask, id: "13c14", generation: 1, status: "running", result: null, origin: "initial_question",
    created_at: "2026-12-11T09:23:59.063751Z", question: "比较宾动次序和两类修饰语",
  } as Task;
  const child = {
    ...original, id: "e2143", origin: "user", created_at: "2026-12-11T09:26:49.234983Z",
    question: "请在语系内比较", parent_id: original.id,
    interrupted_work: { task_id: original.id, generation: original.generation },
  } as Task;
  const answer = {
    ...child, status: "succeeded", updated_at: "2026-12-11T09:28:41.363534Z",
    result: { text: "语系等权后，领属语前置差为 37.4 个百分点。", disposition: "answer" },
  } as Task;
  const closed = {
    ...original, status: "succeeded", updated_at: "2026-12-11T09:28:41.369258Z",
    work_resolution: { generation: original.generation, disposition: "fulfilled",
      by: { task_id: child.id, generation: child.generation } },
  } as Task;
  function Workbench({tasks, requestedTask}: {tasks: Task[]; requestedTask?: {id: string}}) {
    const {arrival} = useTurnDelivery("r", tasks);
    return <><output aria-label="本轮交付">{arrival?.taskId}</output>
      <View tasks={tasks} deliveredTaskId={arrival?.taskId} requestedTask={requestedTask} /></>;
  }
  const view = render(<Workbench tasks={[original, child]} />);
  view.rerender(<Workbench tasks={[closed, child]} />);
  expect(screen.getByLabelText("本轮交付").textContent).toBe("");
  view.rerender(<Workbench tasks={[closed, answer]} />);
  expect(screen.getByLabelText("本轮交付").textContent).toBe(child.id);
  await screen.findByText(answer.result!.text!);
  let acknowledge!: (task: Task) => void;
  vi.mocked(assistance.send).mockImplementationOnce(() => new Promise(resolve => { acknowledge = resolve; }));
  fireEvent.change(message(), {target: {value: "两边各至少两种语言呢？"}});
  fireEvent.click(screen.getByRole("button", {name: "发送"}));
  await waitFor(() => expect(assistance.send).toHaveBeenLastCalledWith(
    "两边各至少两种语言呢？", expect.objectContaining({ parentTaskId: child.id }),
  ));

  const next = { ...child, id: "74005", parent_id: child.id, interrupted_work: null,
    question: "两边各至少两种语言呢？", created_at: "2026-12-11T09:29:08.271607Z" } as Task;
  view.rerender(<Workbench tasks={[closed, answer, next]} />);
  await screen.findByText(next.question, {selector: ".user-question"});
  const history = {id: original.id};
  view.rerender(<Workbench tasks={[closed, answer, next]} requestedTask={history} />);
  await act(async () => acknowledge(next));
  const completed = {...next, status: "succeeded", result: {text: "门槛核查已完成。"},
    updated_at: "2026-12-11T09:30:43.988918Z"} as Task;
  view.rerender(<Workbench tasks={[closed, answer, completed]} requestedTask={history} />);
  expect(screen.getByLabelText("本轮交付").textContent).toBe(next.id);
  await screen.findByText(original.question, {selector: ".user-question"});
  fireEvent.change(message(), {target: {value: "回到最初的样本定义"}});
  fireEvent.click(screen.getByRole("button", {name: "发送"}));
  await waitFor(() => expect(assistance.send).toHaveBeenLastCalledWith(
    "回到最初的样本定义", expect.objectContaining({ parentTaskId: original.id }),
  ));
});

it.each([
  ["fulfilled", "这条答复已完成原请求"],
  ["stopped", "原任务已停止"],
  ["superseded", "原任务已由这次请求取代"],
] as const)("shows a saved %s decision after the original generation closes", async (decision, label) => {
  questions = [];
  const previous = {
    ...originalTask, status: decision === "fulfilled" ? "succeeded" : "stopped",
    generation: decision === "fulfilled" ? 2 : 3,
    work_resolution: { disposition: decision, generation: 2, by: { task_id: "child", generation: 2 } },
  } as Task;
  const child = {
    ...originalTask, id: "child", generation: 2, parent_id: originalTask.id,
    interrupted_work: { task_id: originalTask.id, generation: 2 },
    status: "succeeded", result: { text: "已按要求处理。", interrupted_work_disposition: decision },
  } as Task;
  const view = render(<View tasks={[previous, child]} />);
  await screen.findByText(label);
  expect(screen.queryByRole("button", { name: "原任务正在继续" })).toBeNull();
  if (decision === "fulfilled") {
    fireEvent.click(screen.getByRole("button", { name: "查看上一轮" }));
    fireEvent.click(await screen.findByRole("button", { name: "查看完成原请求的追问答复" }));
    expect(screen.queryByRole("region", { name: "此前讨论" })).toBeNull();
    expect(screen.getByText(label)).toBeTruthy();
  }
  view.rerender(<View tasks={[{ ...previous, status: "running", generation: 4, work_resolution: null }, child]} />);
  expect(screen.queryByText(label)).toBeNull();
});

it("keeps an unsent revision separate when another window replaces the message", async () => {
  questions = [];
  const task = (id: string, event_id: number, text: string) => ({
    ...originalTask, id, status: "succeeded", question: text,
    editable_message: { event_id, text, references: [] },
  } as Task);
  const replaceMessage = vi.fn();
  const view = render(<View tasks={[task("before", 31, "查所有语言")]} replaceMessage={replaceMessage} />);
  fireEvent.click(await screen.findByRole("button", { name: "修改最近一条消息" }));
  fireEvent.change(screen.getByLabelText("修改消息"), { target: { value: "我想先看分布" } });
  view.rerender(<View tasks={[task("after", 35, "只看有记录的语言")]} replaceMessage={replaceMessage} />);
  expect(await screen.findByText("只看有记录的语言")).toBeTruthy();
  expect(screen.getByLabelText("未发送的修改").textContent).toContain("我想先看分布");
  expect(screen.queryByText("替换并重新发送")).toBeNull();
  expect(message().value).toBe("未发送的普通消息");
  fireEvent.click(screen.getByText("放弃草稿"));
  expect(screen.queryByLabelText("未发送的修改")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "修改最近一条消息" }));
  expect((screen.getByLabelText("修改消息") as HTMLTextAreaElement).value).toBe("只看有记录的语言");
  expect(replaceMessage).not.toHaveBeenCalled();
});

it("opens the cited comparison with its answer, then restores the exact follow-up and keyboard focus", async () => {
  questions = [];
  const plot = (id: string, label: string) => ({
    artifact_category: "figure", label,
    target: { kind: "code", id, artifact_name: "same.view.json" },
  });
  const one = plot("old", "独立词"), two = plot("next", "专用形式");
  const previous = { ...originalTask, status: "running", products: [two, one], question: "同一批语言再比一次" } as Task;
  const ref = { kind: "code", run_id: "old", artifact_name: "same.view.json", selection_ids: ["a"],
    member_focus: { role: "numerator", row_indices: [5, 12] } };
  const child = { ...originalTask, id: "child", parent_id: previous.id, status: "succeeded",
    interrupted_work: { task_id: previous.id, generation: 2 }, question: "这两种呢？",
    references: [{ kind: "code", request: ref, label: "这两种" }], result: { text: "都在原表里" } } as unknown as Task;
  const open = vi.fn(), resume = vi.fn();
  const show = (original: Task) => <View tasks={[original, child]} openPair={open} resume={resume} />;
  const view = render(show(previous));
  fireEvent.change(message(), {target: {value: "确认分母"}});
  const done = {...previous, status: "succeeded"} as Task;
  view.rerender(show(done));
  expect(screen.getByText(/一起看成果（2）/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "查看原问题的答复" })).toBeTruthy();
  expect(open).not.toHaveBeenCalled();
  view.rerender(show({...done, reply_links:{a:two.target}} as Task));
  fireEvent.click(await screen.findByRole("button", {name:/一起看新图.*专用形式/}));
  expect(open).toHaveBeenCalledWith(two.target);
  const back = await screen.findByRole("button", {name:"返回追问和原选区"});
  expect(document.activeElement).toBe(back);
  expect(screen.getByText(previous.question, {selector:".user-question"})).toBeTruthy();
  fireEvent.click(back);
  expect(resume).toHaveBeenCalledWith(expect.objectContaining(ref));
  expect(document.activeElement).toBe(screen.getByRole("button", {name:/一起看新图/}));
  expect(message().value).toBe("确认分母");
  view.rerender(show({...done, generation:3}));
  expect(screen.queryByRole("button", {name:/一起看新图/})).toBeNull();
});
