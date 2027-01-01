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
import { BrowserDrafts, DraftContext, useBrowserDrafts } from "../../shared/browserDrafts";
import { readComposer } from "./composerDraft";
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
  assistant_message_event_id: 314,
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
  server: { id: "r", version: 1, evidence: null, web_search_enabled: false },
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
  files,
  discussion,
  attachmentRequest,
  tasks = [originalTask],
  loadingTasks = false,
  implicit,
  inquiryAtSend,
  unconfirmed,
  requestedTask,
  lastRead,
  deliveredTaskId,
  acceptedMessage,
  replaceMessage,
  openPair,
  resume,
}: {
  workStatusManaged?: boolean;
  files?: S["ResearchFile"][];
  openPair?: React.ComponentProps<typeof Assistant>["onOpenDelivery"];
  resume?: React.ComponentProps<typeof Assistant>["onResumePosition"];
  discussion?: DiscussionRequest;
  attachmentRequest?: ResearchAttachment;
  tasks?: Task[];
  loadingTasks?: boolean;
  implicit?: DiscussionRequest;
  inquiryAtSend?: string;
  unconfirmed?: Assistance["unconfirmed"];
  requestedTask?: { id: string; questionId?: string };
  lastRead?: Task;
  deliveredTaskId?: string;
  acceptedMessage?: Assistance["acceptedMessage"];
  replaceMessage?: Assistance["replaceMessage"];
}) {
  const { book } = useBrowserDrafts();
  const [prompt, setPrompt] = useState(() => book ? readComposer(book, "r")?.prompt ?? "" : "未发送的普通消息");
  const [addedReferences, setAddedReferences] = useState<DiscussionRequest[]>(() =>
    readComposer(book, "r")?.references ?? []);
  return (
    <ModalDiscussionContext.Provider value={implicit ?? null}>
      <Assistant
        workStatusManaged={workStatusManaged}
        onOpenDelivery={openPair}
        onResumePosition={resume}
        requestedTask={requestedTask}
        deliveredTaskId={deliveredTaskId}
        study={lastRead ? {
          ...study, context: { ...study.context, reading_place: {
            discussion: { task_id: lastRead.id, generation: lastRead.generation },
          } },
        } : files ? { ...study, server: { ...study.server, files } } : study}
        inquiryAtSend={inquiryAtSend}
        assistance={{ ...assistance, tasks, loadingTasks, acceptedMessage, replaceMessage, unconfirmed }}
        openCard={vi.fn()}
        prompt={prompt}
        setPrompt={setPrompt}
        references={discussion ? [discussion, ...addedReferences] : addedReferences}
        attachmentRequest={attachmentRequest}
        replaceReferences={setAddedReferences}
        removeReference={at => setAddedReferences(prev => prev.filter((_, index) => index !== at - (discussion ? 1 : 0)))}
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
const askSeparately = () => fireEvent.click(screen.getByRole("button", { name: "单独提问" }));

it.each([false, true])(
  "clears only the original draft after a late send receipt (new draft: %s)",
  async (newDraft) => {
    const { rerender } = render(<View />);
    askSeparately();
    fireEvent.change(message(), { target: { value: "Original request" } });
    if (newDraft)
      fireEvent.change(message(), { target: { value: "Later draft" } });
    rerender(
      <View
        acceptedMessage={{
          operationId: "original-operation",
          destinationKey: readingKey({parentTaskId: null, new_discussion: true}),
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

it("moves file selection to the active answer without mixing questions or the ordinary draft", async () => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  questions = [question, { ...question, id: "q2", question: "另一组记录呢？" }]
    .map(value => ({ ...value, options: [], researcher_action: "upload_file" }));
  const files = ["first", "second"].map((id, index) => ({
    id, filename: id + ".csv", created_at: "2026-12-17", size: 4, purpose: "data",
    sha256: String(index).repeat(64),
  } as S["ResearchFile"]));
  render(<View files={files} />);
  await screen.findByRole("heading", { name: question.question });
  const first = within(questionCard(question.question));
  const second = within(questionCard(questions[1].question));
  const choose = (filename: RegExp) => {
    fireEvent.click(screen.getByRole("checkbox", { name: filename }));
    fireEvent.click(screen.getByRole("button", { name: "附到回答" }));
  };
  fireEvent.click(first.getByRole("button", { name: "上传或选择文件" }));
  choose(/first\.csv/);
  expect(first.queryByRole("button", { name: "上传或选择文件" })).toBeNull();
  expect(second.getByRole("button", { name: "上传或选择文件" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "附文件" }));
  choose(/second\.csv/);
  exitAnswer();
  expect(message().value).toBe("未发送的普通消息");
  expect(screen.queryByRole("button", { name: /\.csv/ })).toBeNull();
  fillAnswer(questionCard(question.question));
  expect(screen.getByRole("button", { name: "first.csv" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "second.csv" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "附文件" }));
  expect(screen.getByRole("dialog", { name: "附文件" })).toBeTruthy();
  exitAnswer();
  askSeparately();
  expect(screen.queryByRole("dialog", { name: "附文件" })).toBeNull();
  expect(message().value).toBe("未发送的普通消息");
  expect(writes).toHaveLength(0);
  expect(assistance.send).not.toHaveBeenCalled();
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
  askSeparately();
  fillAnswer();
  expect(screen.queryByRole("button", {name: "接回当前讨论"})).toBeNull();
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
  await screen.findByRole("button", { name: "接回当前讨论" });
  expect(message().value).toBe("未发送的普通消息");
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() =>
    expect(assistance.send).toHaveBeenCalledWith("未发送的普通消息", {
      references: [ordinaryReference],
      parentTaskId: null,
      new_discussion: true,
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
      { name: "引用这句话" },
    ),
  );
  expect(message().value).toBe("未发送的普通消息");
  const composer = within(message().closest("form")!);
  expect(composer.getByText(/^助手原话/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "普通草稿资料" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "正式回答资料" })).toBeNull();
  expect(writes).toHaveLength(0);
  expect(assistance.send).not.toHaveBeenCalled();
  fillAnswer();
  expect(message().value).toBe("未提交的正式回答");
  expect(composer.queryByText(/^助手原话/)).toBeNull();
  exitAnswer();
  expect(message().value).toBe("未发送的普通消息");
  expect(composer.getByText(/^助手原话/)).toBeTruthy();
  fireEvent.click(composer.getByRole("button", { name: "移除引用 2" }));
  expect(composer.queryByText(/^助手原话/)).toBeNull();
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

it.each(["viewing", "attachment"])("keeps the original %s and selection when editing a message", async source => {
  questions = [];
  const input = {
    id: "material:original", name: "历史材料",
    measurement: { id: "grambank:GB059", sha256: "original" },
    adoption: { id: "material:original", digest: "a".repeat(64) },
    scope: { kind: "language" as const },
  };
  const frozen: DiscussionRequest = {
    kind: "exploration", object_keys: ["language:one"],
    query: { variables: [input.id], input_materials: [input], offset: 0, limit: 100 },
  };
  const current = { ...frozen, query: { ...frozen.query,
    input_materials: [{ ...input, included_codes: ["GB059-1"] }] } };
  const editable = {
    ...originalTask, status: "succeeded",
    viewing: source === "viewing" ? frozen : null,
    editable_message: { event_id: 1, text: "已发送的消息", references: source === "attachment" ? [frozen] : [] },
  } as Task;
  const replaceMessage = vi.fn(async () => editable);
  render(<View tasks={[editable]} implicit={current} replaceMessage={replaceMessage} />);
  fireEvent.click(await screen.findByRole("button", { name: "修改最近一条消息" }));
  fireEvent.change(screen.getByLabelText("修改消息"), { target: { value: "按当时范围说明" } });
  fireEvent.click(screen.getByRole("button", { name: "替换并重新发送" }));
  await waitFor(() => expect(replaceMessage).toHaveBeenCalledExactlyOnceWith(1, "按当时范围说明", [frozen]));
});

it("keeps the current pending discussion as parent while inspecting an older completed one", async () => {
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
      parentTaskId: originalTask.id,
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

const turns = ["核查英语编码", "另存修订表", "原表还计入度量单位"].map((text, i): Task => ({
  ...originalTask, id: "turn-" + (i + 1), status: "succeeded",
  question: text, result: { ...originalTask.result!, text: "答复 " + (i + 1) },
}));

const citation = {
  kind: "activity", source: {kind: "message", id:"104"}, excerpt:"英语改为「无」",
} as const;
const followUp = "那英语在这个口径下该怎么标？先别改表。";

it("quotes a formatted number in the current answer with the precision of the saved utterance", async () => {
  questions = [];
  const answer = "362 种（71.0%）";
  const task = {...turns[2], assistant_message_event_id: 329,
    result: {...turns[2].result!, text:"510 种语言中，**" + answer + "**进入了主比较。"}};
  render(<View tasks={[task]} />);
  const words = await screen.findByText(answer, { selector:"strong" });
  const range = document.createRange();
  range.selectNodeContents(words);
  const selection = window.getSelection()!;
  selection.removeAllRanges();
  selection.addRange(range);
  fireEvent.click(within(words.closest<HTMLElement>(".assistant-message")!).getByRole("button",{name:"引用这句话"}));
  selection.removeAllRanges();
  const text = "这一处百分比的分母是什么？";
  fireEvent.change(message(),{target:{value:text}});
  fireEvent.keyDown(message(),{key:"Enter",ctrlKey:true});
  await waitFor(() => expect(assistance.send).toHaveBeenCalledExactlyOnceWith(text, {
    parentTaskId:task.id, references:[{kind:"activity",source:{kind:"message",id:"329"},excerpt:answer}],
  }));
});

it.each(["both", "row", "quote"] as const)("keeps the user's words independent of the implicit row and quotation (%s)", async keep => {
  questions = [];
  const props = {tasks: turns, implicit: rows([0])};
  const {rerender} = render(<View {...props} />);
  fireEvent.change(message(), {target: {value: followUp}});
  rerender(<View {...props} attachmentRequest={{
    researchId:"r", intent:"ask", references:[citation], selectionLabel:"助手原话　英语改为「无」",
  }} />);
  expect(message().value).toBe(followUp);
  if (keep === "row") fireEvent.click(screen.getByRole("button", { name: "移除引用 1" }));
  if (keep === "quote") fireEvent.click(screen.getByRole("button", { name: "本条消息不带入当前查看的内容" }));
  rerender(<View {...props} implicit={rows([1])} />);
  fireEvent.keyDown(message(), {key:"Enter", ctrlKey:true});
  await waitFor(() => expect(assistance.send).toHaveBeenCalledExactlyOnceWith(followUp, {
    references: keep === "row" ? [] : [citation], parentTaskId: turns[2].id,
    ...(keep === "quote" ? {reading_cleared:true} : {viewing:rows([0])}),
  }));
});

it.each(["replace", "clear", "undo"] as const)("changes explicit evidence without changing a selected discussion (%s)", async action => {
  questions = [];
  const props = {tasks: turns, implicit: rows([0])};
  const {rerender} = render(<View {...props} attachmentRequest={{
    researchId:"r", intent:"ask", references:[rows([0]), citation],
  }} />);
  fireEvent.change(message(), {target: {value: followUp}});
  rerender(<View tasks={turns} implicit={rows([2])} />);
  if (action === "replace")
    fireEvent.click(screen.getByRole("button",{name:"用当前选区替换引用 1"}));
  else fireEvent.click(screen.getByRole("button",{name:"移除引用 1"}));
  rerender(<View tasks={turns} implicit={rows([2])} attachmentRequest={{
    researchId:"r", intent:"ask", references:[], continueFrom:{taskId: turns[0].id, eventId: 104},
  }} />);
  if (action === "undo") fireEvent.click(screen.getByRole("button", {name:"撤销引用变更"}));
  fireEvent.keyDown(message(), {key:"Enter", ctrlKey:true});
  await waitFor(() => expect(assistance.send).toHaveBeenCalledExactlyOnceWith(followUp, {
    parentTaskId: turns[0].id, parentEventId:104,
    references: action === "clear" ? [citation] : [rows([action === "replace" ? 2 : 0]),citation],
    ...(action === "clear" && {reading_cleared:true}),
  }));
});

it.each([false,true])("distinguishes an old message in the current task from its newer turn (return: %s)", async back => {
  questions = [];
  render(<View tasks={turns} inquiryAtSend="graph-question" attachmentRequest={{
    researchId:"r", intent:"ask", references:[], continueFrom:{taskId:turns[2].id,eventId:86},
  }} />);
  const origin = screen.getByRole("group",{name:"接续讨论"});
  expect(origin.textContent).not.toContain(turns[2].question);
  if (back) fireEvent.click(within(origin).getByRole("button", { name:"接回当前讨论" }));
  fireEvent.change(message(), {target:{value:followUp}});
  fireEvent.keyDown(message(), {key:"Enter",ctrlKey:true});
  await waitFor(() => expect(assistance.send).toHaveBeenCalledExactlyOnceWith(followUp, {
    parentTaskId: turns[2].id, references:[],
    ...(back ? {inquiry_id:"graph-question"} : {parentEventId:86}),
  }));
});

it.each(["restored", "returned", "new"] as const)(
  "keeps an ordinary follow-up on the latest discussion when reading an earlier reply (%s)",
  async mode => {
    questions = [];
    render(<View tasks={turns} lastRead={turns[0]} implicit={rows([3])} />);
    await screen.findByText(turns[0].question, {selector: ".user-question"});
    if (mode === "returned") {
      fireEvent.click(screen.getByRole("button", { name: "返回当前讨论" }));
      await screen.findByText(turns[2].question, {selector: ".user-question"});
    }
    fireEvent.change(message(), { target: { value: "这条记录为什么不同？" } });
    if (mode === "new") askSeparately();
    fireEvent.keyDown(message(), { key: "Enter", ctrlKey: true });
    await waitFor(() => expect(assistance.send).toHaveBeenCalledExactlyOnceWith("这条记录为什么不同？", {
      parentTaskId: mode === "new" ? null : turns[2].id,
      ...(mode === "new" && {new_discussion: true}),
      references: [], viewing: rows([3]),
    }));
  },
);

it("keeps quotes and explicit report references across reload while dropping the selected parent and graph question", async () => {
  questions = [];
  const book = new BrowserDrafts("separate-report");
  const report = {kind: "report", report_id: "edition-4"} as const;
  const input = (attachmentRequest?: ResearchAttachment) => (
    <DraftContext.Provider value={book}>
      <View tasks={turns} inquiryAtSend="prior" attachmentRequest={attachmentRequest} />
    </DraftContext.Provider>
  );
  const editor = render(input({researchId:"r", intent:"ask", references:[],
    continueFrom: {taskId:turns[0].id, eventId:104}}));
  fireEvent.change(message(), {target:{value:followUp}});
  editor.rerender(input({researchId:"r", intent:"ask", references:[citation]}));
  askSeparately();
  editor.rerender(input({researchId:"r", intent:"ask", references:[report]}));
  editor.unmount();
  render(input());
  expect(message().value).toBe(followUp);
  fireEvent.keyDown(message(), {key:"Enter", ctrlKey:true});
  await waitFor(() => expect(assistance.send).toHaveBeenCalledExactlyOnceWith(followUp, {
    parentTaskId:null, new_discussion:true, references:[citation,report],
  }));
  book.logout();
});

it.each(["queued", "running", "stopping"] as const)("holds an independent question while another task is %s", async status => {
  questions = [];
  const occupied = [...turns, { ...turns[2], id: "newer", status }];
  const editor = render(<View tasks={occupied} />);
  expect(screen.queryByRole("button", {name:"单独提问"})).toBeNull();
  editor.rerender(<View tasks={turns} />);
  askSeparately();
  editor.rerender(<View tasks={occupied} />);
  expect(screen.getByText(/请等当前任务结束后再发送/)).toBeTruthy();
  fireEvent.keyDown(message(), {key:"Enter", ctrlKey:true});
  expect(assistance.send).not.toHaveBeenCalled();
  editor.rerender(<View tasks={turns} />);
  fireEvent.keyDown(message(), {key:"Enter", ctrlKey:true});
  await waitFor(() => expect(assistance.send).toHaveBeenCalledExactlyOnceWith("未发送的普通消息", {
    parentTaskId:null, new_discussion:true, references:[],
  }));
});

it("restores a browser draft's own parent and table row independently of the reply being read", async () => {
  questions = [];
  const book = new BrowserDrafts("draft-owner");
  const view = render(
    <DraftContext.Provider value={book}>
      <View tasks={turns.slice(0, 1)} implicit={rows([3])} />
    </DraftContext.Provider>,
  );
  fireEvent.change(message(), { target: { value: "当时按哪一条标准判断？" } });
  view.unmount();
  const restored = new BrowserDrafts("draft-owner");
  expect(readComposer(restored, "r")?.reading).toMatchObject({parentTaskId: turns[0].id, viewing: rows([3])});
  expect(readComposer(new BrowserDrafts("different-owner"), "r")).toBeUndefined();
  render(
    <DraftContext.Provider value={restored}>
      <View tasks={turns} lastRead={turns[1]} implicit={rows([7])} />
    </DraftContext.Provider>,
  );
  await screen.findByText(turns[1].question, {selector: ".user-question"});
  expect(message().value).toBe("当时按哪一条标准判断？");
  fireEvent.keyDown(message(), { key: "Enter", ctrlKey: true });
  await waitFor(() => expect(assistance.send).toHaveBeenCalledExactlyOnceWith("当时按哪一条标准判断？", {
    parentTaskId: turns[0].id, references: [], viewing: rows([3]),
  }));
  restored.logout();
  expect(readComposer(new BrowserDrafts("draft-owner"), "r")).toBeUndefined();
});

it.each([false, true])("resolves only pending parents after reload (explicit independent discussion: %s)", async (fresh) => {
  questions = [];
  const owner = "early-" + fresh;
  const editor = render(
    <DraftContext.Provider value={new BrowserDrafts(owner)}>
      <View tasks={fresh ? turns : []} loadingTasks={!fresh} lastRead={turns[0]} implicit={rows([3])} />
    </DraftContext.Provider>,
  );
  if (fresh) askSeparately();
  else fireEvent.change(message(), { target: { value: "怎样解释这个编码？" } });
  editor.unmount();
  const book = new BrowserDrafts(owner);
  expect(!!readComposer(book, "r")?.reading?.pendingParent).toBe(!fresh);
  const restored = render(
    <DraftContext.Provider value={book}>
      <View tasks={[]} loadingTasks lastRead={turns[0]} implicit={rows([7])} />
    </DraftContext.Provider>,
  );
  if (fresh) fireEvent.change(message(), { target: { value: "怎样解释这个编码？" } });
  restored.rerender(
    <DraftContext.Provider value={book}>
      <View tasks={turns} lastRead={turns[0]} implicit={rows([7])} />
    </DraftContext.Provider>,
  );
  await screen.findByText(turns[0].question, {selector: ".user-question"});
  expect(readComposer(book, "r")?.reading?.pendingParent).toBeUndefined();
  fireEvent.keyDown(message(), { key: "Enter", ctrlKey: true });
  await waitFor(() => expect(assistance.send).toHaveBeenCalledExactlyOnceWith("怎样解释这个编码？", {
    parentTaskId: fresh ? null : turns[2].id, references: [], viewing: rows([3]),
    ...(fresh && {new_discussion:true}),
  }));
  book.logout();
});

it("labels a union as original and reference rows without implying an unweighted estimate", async () => {
  questions = [];
  const original = { ...originalTask, status: "succeeded" as const };
  const union: DiscussionRequest = {
    kind:"code", run_id:"chart", artifact_name:"rates.view.json", selection_ids:["b","a"],
    member_focus:{run_id:"named", artifact_name:"members.csv", role:"numerator",
      row_indices:[2,4], reference_rows:[0,1,2,3,4]},
  };
  render(<View tasks={[original]} implicit={union} />);
  expect(screen.getByText(/所选档位 2 行，参照 5 行/)).toBeTruthy();
  expect(screen.queryByText(/2\/5/)).toBeNull();
  fireEvent.change(message(), {target:{value:"两组有没有重复的语言？"}});
  fireEvent.keyDown(message(), {key:"Enter", ctrlKey:true});
  await waitFor(() => expect(assistance.send).toHaveBeenCalledWith("两组有没有重复的语言？",
    expect.objectContaining({viewing:union})));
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

it.each(["current", "previous"])("reopens the original user's selection from a %s background delivery without changing a draft", async when => {
  questions = [];
  const map = {
    kind: "visualization", visualization_id: "original", reading: "map", selection_mode: "compare",
    object_keys: ["language:one"], site_indices: [3], selection_label: "原问题的选区",
  } satisfies DiscussionRequest;
  const first = { ...originalTask, status: "succeeded", result: {
    text: "正在比较各语系。", disposition: "wait_background",
  }, viewing:map } as Task;
  const delivery = { ...first, id: "notice", origin: "host_continuation", parent_id: first.id,
    background_from: { task_id:first.id, generation:first.generation }, viewing:null,
    question: "Internal notice", result: { text: "比较已完成。", disposition: "deliver" },
  } as Task;
  const tasks = when === "current" ? [first, delivery] : [first, delivery, turns[2]];
  const resume = vi.fn();
  const originalRows = rows([6, 4]);
  const {rerender} = render(<View tasks={tasks} implicit={originalRows} resume={resume} />);
  fireEvent.change(message(), {target:{value:"这两行"}});
  if (when === "previous") fireEvent.click(screen.getByRole("button", {name:"查看上一轮"}));
  fireEvent.click(screen.getByRole("button", { name:/回到原图.*原问题的选区/ }));
  expect(resume).toHaveBeenCalledExactlyOnceWith({ ...map, scroll:0 });
  rerender(<View tasks={tasks} implicit={map} resume={resume} />);
  expect(message().value).toBe("这两行");
  expect(screen.getByText("草稿所指")).toBeTruthy();
  fireEvent.change(message(), {target:{value:"这两行来自同一个语系吗？"}});
  rerender(<View tasks={tasks} implicit={originalRows} resume={resume} />);
  expect(screen.queryByText("草稿所指")).toBeNull();
  fireEvent.keyDown(message(), {key:"Enter",ctrlKey:true});
  await waitFor(() => expect(assistance.send).toHaveBeenCalledExactlyOnceWith("这两行来自同一个语系吗？", {
    parentTaskId: tasks.at(-1)!.id, viewing: originalRows, references: [],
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
  expect(screen.getByLabelText("接续讨论").textContent).toContain(original.question);
  expect(screen.getByRole("button", { name: "接回当前讨论" }).title).toBe(another.question);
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
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(assistance.send).toHaveBeenCalledWith(child.question, {
    references: [attached], viewing: chart, parentTaskId: original.id,
  }));
  view.rerender(<View tasks={[original, child]} />);
  await screen.findByText("追问已排队，等助手处理完当前这一步");
  const answer = { ...child, status: "succeeded", result: { text: "南北两组。" } } as Task;
  view.rerender(<View tasks={[original, answer]} />);
  await screen.findByRole("button", { name: "原任务正在继续" });
  view.rerender(<View tasks={[{ ...original, status: "waiting_for_input" }, answer]} />);
  await screen.findByRole("button", { name: "原任务等待补充" });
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
  view.rerender(<View tasks={[{ ...first, products: resumed.products?.slice(0, 1) }, child, stale]} openPair={open} />);
  expect(screen.getByRole("button", {name: /一起看新表和原任务进展.*样本表/})).toBeTruthy();
  expect(screen.queryByRole("button", {name: /原问题的答复/})).toBeNull();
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

it("keeps the latest turn as parent even after reading the original interrupted question", async () => {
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
    "回到最初的样本定义", expect.objectContaining({ parentTaskId: completed.id }),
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

it("previews each saved sample cell in its original scope, including after removing the first", async () => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  const attachment = (exact: boolean): ResearchAttachment => ({
    researchId: "r",
    selectionLabel: exact ? "5 / 14　仅精确匹配" : "5 / 17　全部已配对",
    references: [{
      kind: "common_sample",
      sample_ref: exact ? "sample:x/exact_glottocode" : "sample:x",
      sample_reading: { axes: ["a", "b"], cell: ["absent", "Frequent"], metric: "row_proportion", weighting: "equal_language" },
    }],
  });
  const original = vi.mocked(fetch).getMockImplementation()!;
  vi.mocked(fetch).mockImplementation(async (url, init) => {
    if (!String(url).endsWith("/samples/read")) return original(url, init);
    const query = JSON.parse(String(init?.body));
    return json({
      sample_ref: query.sample_ref, columns: {}, unit: "language_society_pair", total_weight: 1,
      count: query.sample_ref === "sample:x" ? 74 : 62,
    });
  });
  const exact = attachment(true), all = attachment(false);
  const page = render(<View tasks={[]} attachmentRequest={exact} />);
  page.rerender(<View tasks={[]} attachmentRequest={all} />);
  for (const which of [all, exact, all]) {
    const card = screen.getByRole("button", { name: which === exact ? /5 \/ 14/ : /5 \/ 17/ });
    fireEvent.click(card);
    await screen.findByText(which === exact ? "62" : "74");
    const call = vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith("/samples/read")).at(-1);
    expect(JSON.parse(String(call?.[1]?.body))).toMatchObject({
      sample_ref: which === exact ? "sample:x/exact_glottocode" : "sample:x",
      column_ids: ["a", "b"], cell: ["absent", "Frequent"], weighting: "equal_language",
    });
    fireEvent.click(screen.getByRole("button", { name: "关闭窗口" }));
    if (which === exact) fireEvent.click(screen.getByRole("button", { name: "移除引用 1" }));
  }
  expect(screen.queryByRole("button", { name: /5 \/ 14/ })).toBeNull();
});
