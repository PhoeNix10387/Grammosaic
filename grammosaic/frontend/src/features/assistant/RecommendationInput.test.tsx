// @vitest-environment jsdom
import { useState } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Modal } from "../../shared/Modal";
import {
  AssistantHome,
  ModalAssistantProvider,
  RecallAssistantContext,
} from "../../shared/ModalAssistant";
import { RESEARCH_ELEMENT_MIME } from "../../shared/ResearchElement";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import type { ResearchQuestion } from "../../shared/api/researchActions";
import type { Study } from "../../shared/study";
import { Assistant, type RecommendationDraft } from "./Assistant";
import { RecommendationInput, type NextStep } from "./RecommendationInput";
import { PastDirections } from "./DiscussionSketch";
import type { Task } from "./taskState";
import type { Assistance } from "./useAssistant";

const focus = { kind: "report", report_id: "ambient" } as const;
const selected: ResearchObjectReference = {
  kind: "visualization",
  visualization_id: "saved-chart",
  object_keys: ["language:one", "language:two"],
  reading: "map",
  observation_material_id: "saved-material",
};
const explicit: ResearchObjectReference = {
  kind: "variable",
  measurement: { id: "manual-variable", sha256: "source-sha" },
};
const alternative: NextStep = {
  title: "核对原始定义",
  reason: "先明确原分类的适用范围。",
  message: "请核对原始定义与编码差异。",
  references: [],
};
const primary: NextStep = {
  title: "检查所选语言的资料覆盖",
  consequence: "如果多数语言缺乏记录，就先缩小比较范围。",
  reason: "确认两个对象是否有共同资料。",
  message: "请先检查这些语言的资料覆盖。",
  references: [selected],
};
const updated: NextStep = {
  title: "比较两个已有的分析结果",
  reason: "共同样本已经确定。",
  message: "请比较两份已保存的结果。",
  references: [],
};
const study = {
  server: { id: "r", materials: [] },
  context: {},
  refresh: vi.fn(async () => {}),
} as unknown as Study;
const first: Task = {
  background_delivery: false,
  id: "first",
  research_id: "r",
  kind: "assistant",
  origin: "initial_question",
  status: "succeeded",
  version: 3,
  generation: 1,
  question: "先了解这个研究兴趣",
  created_at: "2026-11-10T00:00:00Z",
  updated_at: "2026-11-10T00:00:00Z",
  input: study.server,
  references: [],
  result: {
    text: "可以先从资料覆盖入手。",
    next_steps: [primary, alternative],
  },
};
const next: Task = {
  ...first,
  id: "next",
  origin: "host_continuation",
  parent_id: first.id,
  created_at: "2026-11-10T00:02:00Z",
  result: { next_steps: [updated] },
};
const send = vi.fn(),
  command = vi.fn();

function View({
  tasks = [first],
  inquiryAtSend,
  reading = focus,
  onOpenDirection,
  initialPrompt = "",
  initialReferences = [],
  delegated = false,
}: {
  tasks?: Task[];
  inquiryAtSend?: string;
  reading?: ResearchObjectReference | null;
  onOpenDirection?: (id: string) => void;
  initialPrompt?: string;
  initialReferences?: ResearchObjectReference[];
  delegated?: boolean;
}) {
  const [prompt, setPrompt] = useState(initialPrompt);
  const [references, setReferences] = useState(initialReferences);
  const [recommendationDraft, setRecommendationDraft] =
    useState<RecommendationDraft | null>(null);
  const [modal, setModal] = useState(false);
  const currentStudy = delegated
    ? {
        ...study,
        server: {
          ...study.server,
          delegations: [
            { id: "delegated", status: "active" },
          ] as Study["server"]["delegations"],
        },
      }
    : study;
  const assistant = (
    <Assistant
      study={currentStudy}
      inquiryAtSend={inquiryAtSend}
      onOpenDirection={onOpenDirection}
      assistance={
        { tasks, send, command, busy: false } as unknown as Assistance
      }
      openCard={vi.fn()}
      prompt={prompt}
      setPrompt={setPrompt}
      references={references}
      replaceReferences={setReferences}
      addReference={(value) => setReferences((old) => [...old, value])}
      removeReference={(index) =>
        setReferences((old) => old.filter((_, at) => at !== index))
      }
      clearReferences={() => setReferences([])}
      recommendationDraft={recommendationDraft}
      setRecommendationDraft={setRecommendationDraft}
    />
  );
  return (
    <ModalAssistantProvider assistant={assistant}>
      <AssistantHome reference={reading} />
      <button onClick={() => setModal(true)}>打开材料窗口</button>
      {modal && (
        <Modal
          title="另一份材料"
          layout="reading"
          close={() => setModal(false)}
          discussionReference={{ kind: "report", report_id: "modal-focus" }}
        >
          <p>正在阅读另一份材料。</p>
        </Modal>
      )}
    </ModalAssistantProvider>
  );
}

let questions: ResearchQuestion[];
const fetchRequests = vi.fn(async (url: string) => {
  if (url.includes("/events?")) return Response.json([]);
  if (url.endsWith("/actions/context"))
    return Response.json({
      applicable: true,
      questions,
      choices: [],
      proposals: [],
      authorizations: [],
      receipts: [],
    });
  throw new Error(`Unexpected request: ${url}`);
});
beforeEach(() => {
  questions = [];
  fetchRequests.mockClear();
  send.mockReset().mockResolvedValue(undefined);
  command.mockReset().mockResolvedValue(undefined);
  vi.stubGlobal("fetch", fetchRequests);
  Object.defineProperties(HTMLDialogElement.prototype, {
    showModal: {
      configurable: true,
      value(this: HTMLDialogElement) {
        this.open = true;
      },
    },
    close: {
      configurable: true,
      value(this: HTMLDialogElement) {
        this.open = false;
      },
    },
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const message = () =>
  screen.getByRole<HTMLTextAreaElement>("textbox", { name: "助手消息" });
const select = (step: NextStep) =>
  fireEvent.click(screen.getByRole("button", { name: `填入输入框：${step.title}` }));
const sendMessage = () => fireEvent.submit(message().closest("form")!);

it("presents the delivered order on a blank stage, only drafts on click and restores the original page", () => {
  const stage = { current: document.createElement("main") };
  document.body.appendChild(stage.current);
  const onUse = vi.fn();
  const steps = [
    {...primary, sketch: {scope: "所有记录", groups: ["都有", "缺一项"], preferred: false}},
    {...alternative, sketch: {scope: "限于都有的一组", preferred: true, from_group: "都有"}},
  ];
  const input = (page: string) => <RecommendationInput
    steps={steps} progressing={false} disabled={false} hasDraft={false}
    onUse={onUse} surface={{stage, page, blank: page === "overview"}} />;
  const {rerender} = render(input("overview"));
  const sketch = within(stage.current);
  expect(sketch.getAllByRole("heading", {level:3}).map(element => element.textContent))
    .toEqual([primary.title, alternative.title + "建议先看"]);
  expect(screen.queryByRole("button", { name: /^填入输入框/ })).toBeNull();
  expect(onUse).not.toHaveBeenCalled();
  fireEvent.click(sketch.getAllByRole("button", {name: /^起草提问/})[1]);
  expect(onUse).toHaveBeenCalledExactlyOnceWith(1);
  rerender(input("figure"));
  expect(stage.current.childNodes).toHaveLength(0);
  expect(screen.getAllByRole("button", { name: /^填入输入框/ })).toHaveLength(2);
  fireEvent.click(screen.getByRole("button", {name:"对比这两种思路"}));
  fireEvent.click(sketch.getByText("回到原处"));
  expect(stage.current.childNodes).toHaveLength(0);
  expect(document.activeElement?.textContent).toContain("对比这两种思路");
  stage.current.remove();
});

it("keeps draft buttons when there is no canvas or the assistant lives in another window", () => {
  const onUse = vi.fn();
  const input = (current: HTMLElement | null) => <RecommendationInput
    steps={[primary, alternative]} progressing={false} disabled={false} hasDraft={false}
    onUse={onUse} surface={{stage: { current }, page: "figure", blank: false}} />;
  const { rerender } = render(input(null));
  expect(screen.queryByRole("button", { name: "对比这两种思路" })).toBeNull();
  select(primary);
  expect(onUse).toHaveBeenCalledExactlyOnceWith(0);
  const stage = document.createElement("main");
  rerender(<RecallAssistantContext.Provider value={vi.fn()}>{input(stage)}</RecallAssistantContext.Provider>);
  fireEvent.click(screen.getByRole("button", { name: "对比这两种思路" }));
  expect(within(stage).getAllByRole("button", { name: /^起草提问/ })).toHaveLength(2);
  select(alternative);
  expect(onUse).toHaveBeenLastCalledWith(1);
});

it("keeps distinct scope and consequence once each in the suggestion, sketch and history", () => {
  const step = {
    ...primary, sketch: { scope: primary.reason, preferred: false },
    reason: " " + primary.reason,
  };
  const stage = document.createElement("main");
  const { rerender } = render(<RecommendationInput
    steps={[step, alternative]} progressing={false} disabled={false} hasDraft={false}
    onUse={vi.fn()} surface={{stage: {current: stage}, page: "figure", blank: false}} />);
  expect(screen.getAllByText(primary.reason)).toHaveLength(1);
  expect(screen.getAllByText(primary.consequence!)).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "对比这两种思路" }));
  expect(within(stage).getAllByText(primary.reason)).toHaveLength(1);
  expect(within(stage).getAllByText(primary.consequence!)).toHaveLength(1);
  rerender(<PastDirections steps={[step]} selected={[0]} />);
  expect(screen.getAllByText(primary.reason)).toHaveLength(1);
  expect(screen.getAllByText(primary.consequence!)).toHaveLength(1);
  expect(screen.getByText("曾据此提问")).toBeTruthy();
});

it.each([false, true])("handles a pending question with blocking=%s alongside a completed draft", async (blocking) => {
  questions = [{
    id: "question",
    version: "research-question-v1",
    research_id: first.research_id,
    origin: {
      task_id: first.id,
      generation: first.generation,
      research_version: 1,
      resources: {},
      view: {} as ResearchQuestion["origin"]["view"],
    },
    question: "如何解释这个分类？",
    options: [],
    gaps: [],
    evidence_refs: [],
    visual: null,
    free_response: true,
    allow_refusal: true,
    allow_defer: true,
    blocking,
    created_at: first.created_at,
  }];
  render(<View />);
  await screen.findByRole("region", { name: "待你处理" });
  if (blocking) {
    expect(screen.queryByRole("region", { name: "下一步建议" })).toBeNull();
    return;
  }
  expect(screen.getByText("也可以先做")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "填写回答" }));
  fireEvent.change(message(), { target: { value: "待提交的分类判断" } });
  fireEvent.click(screen.getByRole("button", { name: "退出回答" }));
  select(alternative);
  expect(message().value).toBe(alternative.message);
  fireEvent.click(screen.getByRole("button", { name: "填写回答" }));
  expect(message().value).toBe("待提交的分类判断");
  fireEvent.click(screen.getByRole("button", { name: "退出回答" }));
  expect(message().value).toBe(alternative.message);
  fireEvent.change(message(), { target: { value: "只核对原始定义" } });
  sendMessage();
  await waitFor(() =>
    expect(send).toHaveBeenCalledExactlyOnceWith("只核对原始定义", {
      parentTaskId: first.id,
      recommendationIndex: 1,
      references: [],
      viewing: focus,
    }),
  );
});

it("fills one editable composer with the exact object selection and sends only the edited text", async () => {
  render(<View inquiryAtSend="different-path" />);
  const recommendation = screen.getByRole("region", { name: "下一步建议" });
  expect(within(recommendation).getAllByRole("listitem")).toHaveLength(2);
  expect(within(recommendation).getByText(primary.reason)).toBeTruthy();
  expect(within(recommendation).getByText(primary.consequence!)).toBeTruthy();
  expect(within(recommendation).getByText("点击填入，可再修改")).toBeTruthy();
  expect(within(recommendation).getByText(primary.title)).toBeTruthy();
  expect(message().value).toBe("");
  select(primary);
  expect(message().value).toBe(primary.message);
  expect(document.activeElement).toBe(message());
  expect(
    screen.getByRole("button", { name: "地图，所选原对象 2 个" }),
  ).toBeTruthy();
  expect(send).not.toHaveBeenCalled();
  expect(command).not.toHaveBeenCalled();
  fireEvent.change(message(), {
    target: { value: "只核对已选语言的编码覆盖。" },
  });
  sendMessage();
  await waitFor(() => expect(message().value).toBe(""));
  expect(send).toHaveBeenCalledExactlyOnceWith("只核对已选语言的编码覆盖。", {
    viewing: focus,
    parentTaskId: first.id,
    recommendationIndex: 0,
    references: [selected],
  });
});

it.each([false, true])("detaches a suggested question while keeping its text and selection (return: %s)", async back => {
  render(<View />);
  select(primary);
  fireEvent.click(screen.getByRole("button", {name: "单独提问"}));
  expect(message().value).toBe(primary.message);
  expect(screen.getByText(/仍共用本研究的资料和判断/)).toBeTruthy();
  if (back) fireEvent.click(screen.getByRole("button", {name: "接回当前讨论"}));
  sendMessage();
  await waitFor(() => expect(send).toHaveBeenCalledExactlyOnceWith(primary.message, {
    viewing: focus, references: [selected],
    ...(back ? {parentTaskId: first.id} : {parentTaskId: null, new_discussion: true}),
  }));
});

it("renders a single editable direction without an option list or repeated title", () => {
  const single = { ...updated, reason: updated.title };
  render(
    <View tasks={[{
      ...next,
      result: { ...next.result!, next_steps: [single] },
    }]} />,
  );
  const recommendation = screen.getByRole("region", { name: "下一步建议" });
  expect(within(recommendation).queryByRole("list")).toBeNull();
  expect(within(recommendation).getAllByText(single.title)).toHaveLength(1);
  select(single);
  expect(message().value).toBe(single.message);
  expect(send).not.toHaveBeenCalled();
});

it("keeps extra directions available with their original positions", async () => {
  render(
    <View tasks={[{
      ...first,
      result: { ...first.result!, next_steps: [primary, alternative, updated] },
    }]} />,
  );
  const more = screen.getByText("另有 1 个方向");
  expect(more.closest("details")?.open).toBe(false);
  fireEvent.click(more);
  select(updated);
  expect(message().value).toBe(updated.message);
  sendMessage();
  await waitFor(() => expect(send).toHaveBeenCalledWith(
    updated.message, expect.objectContaining({ recommendationIndex: 2 }),
  ));
});

it("protects existing text and explicit attachments, then appends a suggestion only on confirmation", async () => {
  const sameReferences: Task = {
    ...first,
    result: {
      next_steps: [{ ...primary, references: [] }, alternative],
    },
  };
  render(
    <View
      tasks={[sameReferences]}
      initialPrompt="我的未发送草稿"
      initialReferences={[explicit]}
    />,
  );
  select(primary);
  fireEvent.click(screen.getByRole("button", { name: "保留原稿" }));
  expect(message().value).toBe("我的未发送草稿");
  expect(screen.getByRole("button", { name: "manual-variable" })).toBeTruthy();
  expect(screen.getByText(alternative.reason)).toBeTruthy();
  select(alternative);
  expect(message().value).toBe("我的未发送草稿");
  fireEvent.click(screen.getByRole("button", { name: "加入草稿" }));
  expect(message().value).toBe("我的未发送草稿\n" + alternative.message);
  expect(screen.queryByRole("button", { name: "manual-variable" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "移除引用 1" })).toBeTruthy();
  expect(send).not.toHaveBeenCalled();
  fireEvent.change(message(), { target: { value: "继续" } });
  sendMessage();
  await waitFor(() => expect(message().value).toBe(""));
  expect(send).toHaveBeenCalledExactlyOnceWith("继续", {
    viewing: focus,
    parentTaskId: first.id,
    recommendationIndex: 1,
    references: [explicit],
  });
});

it("keeps the chosen rows and sends the researcher's narrower question without running the suggestion", async () => {
  const rows: ResearchObjectReference = {
    kind: "code", run_id: "run", artifact_name: "records.csv", row_indices: [8, 3],
  };
  const route: NextStep = {
    title: "这两组用的是同一种形式吗？",
    reason: "汇总比例无法区分形式，需要对照具体的记录。",
    message: "请按构式重新计算。",
    references: [rows, { ...rows, row_indices: [2] }],
  };
  render(<View tasks={[{ ...first, result: { ...first.result!, next_steps: [route] } }]} />);
  select(route);
  expect(send).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "移除引用 2" }));
  const text = "只讨论现有记录能说明什么，先不用算。";
  fireEvent.change(message(), { target: { value: text } });
  sendMessage();
  await waitFor(() => expect(message().value).toBe(""));
  expect(send).toHaveBeenCalledExactlyOnceWith(text, {
    parentTaskId: first.id, recommendationIndex: 0, references: [rows], viewing: focus,
  });
  expect(command).not.toHaveBeenCalled();
});

it("lets the user explicitly remove or add references without restoring ambient focus", async () => {
  render(<View />);
  select(primary);
  fireEvent.click(screen.getByRole("button", { name: "移除引用 1" }));
  expect(screen.queryByRole("button", { name: "移除引用 1" })).toBeNull();
  const additions: ResearchObjectReference[] = [
    explicit,
    { ...selected, object_keys: ["language:three"] },
  ];
  fireEvent.drop(message(), {
    dataTransfer: {
      types: [RESEARCH_ELEMENT_MIME],
      getData: () => JSON.stringify({ researchId: "r", references: additions }),
    },
  });
  sendMessage();
  await waitFor(() => expect(message().value).toBe(""));
  expect(send).toHaveBeenCalledExactlyOnceWith(primary.message, {
    parentTaskId: first.id,
    recommendationIndex: 0,
    references: additions,
  });
});

it("only opens a comparison on request over the current reading and returns focus without closing it", () => {
  render(<View initialPrompt="在这里接着写。" />);
  fireEvent.click(screen.getByRole("button", { name: "打开材料窗口" }));
  const dialog = screen.getByRole("dialog", { name: "另一份材料" });
  const panel = within(dialog);
  const excerpt = panel.getByText("正在阅读另一份材料。");
  const compare = panel.getByRole("button", { name: "对比这两种思路" });
  expect(screen.queryByRole("region", { name: "讨论草图" })).toBeNull();
  fireEvent.click(compare);
  const sketch = panel.getByRole("region", { name: "讨论草图" });
  expect(sketch.parentElement).toBe(excerpt.closest(".modal-main"));
  expect(panel.queryByRole("button", { name: /^填入输入框/ })).toBeNull();
  fireEvent.click(within(sketch).getAllByRole("button", { name: /^起草提问/ })[0]);
  expect(panel.getAllByRole("button", { name: "加入草稿" })).toHaveLength(1);
  expect(fireEvent.keyDown(sketch, { key: "Escape" })).toBe(false);
  expect(panel.queryByRole("button", { name: "加入草稿" })).toBeNull();
  expect(fireEvent.keyDown(sketch, { key: "Escape" })).toBe(false);
  expect(panel.getByText("正在阅读另一份材料。")).toBe(excerpt);
  expect(document.activeElement).toBe(compare);
  expect(message().value).toBe("在这里接着写。");
  expect(send).not.toHaveBeenCalled();
});

it("shares the same draft and object binding from the reading modal back to the workspace", async () => {
  render(<View />);
  fireEvent.click(screen.getByRole("button", { name: "打开材料窗口" }));
  const dialog = screen.getByRole("dialog", { name: "另一份材料" });
  const input = within(dialog).getByRole("textbox", { name: "助手消息" });
  select(primary);
  fireEvent.change(input, { target: { value: "保留原图中两个语言的选择。" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "关闭窗口" }));
  expect(message()).toBe(input);
  expect(message().value).toBe("保留原图中两个语言的选择。");
  sendMessage();
  await waitFor(() => expect(message().value).toBe(""));
  expect(send).toHaveBeenCalledExactlyOnceWith("保留原图中两个语言的选择。", {
    viewing: { kind: "report", report_id: "modal-focus" },
    parentTaskId: first.id,
    recommendationIndex: 0,
    references: [selected],
  });
});

it("replaces the displayed recommendation after a background update and keeps the edited prior draft", async () => {
  const { rerender } = render(<View />);
  select(primary);
  fireEvent.change(message(), { target: { value: "原图的手写问题" } });
  select(primary);
  expect(screen.getByRole("button", { name: "加入草稿" })).toBeTruthy();
  rerender(<View tasks={[first, { ...next, status: "running" }]} />);
  expect(screen.queryByRole("region", { name: "下一步建议" })).toBeNull();
  rerender(<View tasks={[first, next]} />);
  expect(screen.getByRole("button", { name: `填入输入框：${updated.title}` })).toBeTruthy();
  expect(screen.queryByRole("button", { name: `填入输入框：${primary.title}` })).toBeNull();
  expect(screen.queryByRole("button", { name: "加入草稿" })).toBeNull();
  expect(message().value).toBe("原图的手写问题");
  expect(send).not.toHaveBeenCalled();
  sendMessage();
  await waitFor(() => expect(message().value).toBe(""));
  expect(send).toHaveBeenCalledExactlyOnceWith("原图的手写问题", {
    viewing: focus,
    parentTaskId: first.id,
    recommendationIndex: 0,
    references: [selected],
  });
});

it("retires the prior suggestion once its follow-up has been accepted", async () => {
  send.mockResolvedValueOnce({ ...next, status: "queued" });
  const { rerender } = render(<View />);
  select(primary);
  sendMessage();
  await waitFor(() => expect(message().value).toBe(""));
  expect(screen.queryByRole("region", { name: "下一步建议" })).toBeNull();
  rerender(<View tasks={[first, next]} />);
  expect(screen.getByRole("button", { name: `填入输入框：${updated.title}` })).toBeTruthy();
});

it("keeps an explicitly filled recommendation bound to its source when a newer task waits", async () => {
  const { rerender } = render(<View />);
  select(primary);
  const waiting: Task = {
    ...next,
    status: "waiting_for_input",
    origin: "user",
    result: { question: "哪一项是主要比较？" },
  };
  rerender(<View tasks={[first, waiting]} />);
  expect(message().disabled).toBe(false);
  expect(message().value).toBe(primary.message);
  expect(
    screen.getByRole("button", { name: "地图，所选原对象 2 个" }),
  ).toBeTruthy();
  expect(screen.queryByRole("button", { name: "提交回答" })).toBeNull();
  fireEvent.change(message(), { target: { value: "只检查明确列出的对象。" } });
  sendMessage();
  await waitFor(() =>
    expect(send).toHaveBeenCalledExactlyOnceWith("只检查明确列出的对象。", {
      parentTaskId: first.id,
      recommendationIndex: 0,
      references: [selected],
      viewing: focus,
    }),
  );
  expect(command).not.toHaveBeenCalled();
});

it("shows a continuing full delegation's next step as progress without a confirmation gate", () => {
  render(<View tasks={[{ ...first, delegation_id: "delegated" }]} delegated />);
  expect(
    within(screen.getByRole("region", { name: "研究接续" })).getByText(
      primary.title,
    ),
  ).toBeTruthy();
  expect(screen.queryByRole("button", { name: `填入输入框：${primary.title}` })).toBeNull();
  expect(message().value).toBe("");
  expect(send).not.toHaveBeenCalled();
  expect(command).not.toHaveBeenCalled();
});

it("locates the question of the displayed reply without sending, and preserves a manual choice on send", async () => {
  const open = vi.fn();
  const direction = { id: "branch", version: 2, text: "哪种人称对立发生变化？" };
  render(<View tasks={[{ ...first, result: { ...first.result!, direction } }]}
    reading={null} onOpenDirection={open} inquiryAtSend="other-question" />);
  fireEvent.click(screen.getByRole("button", { name: /在研究图中查看问题.*哪种人称对立发生变化/ }));
  expect(open).toHaveBeenCalledWith(direction.id);
  expect(send).not.toHaveBeenCalled();
  fireEvent.change(message(), { target: { value: "只谈样本。" } });
  sendMessage();
  await waitFor(() => expect(send).toHaveBeenCalledWith("只谈样本。",
    expect.objectContaining({ inquiry_id: "other-question" })));
});

it.each([false, true])("uses only the visible reading over a graph selection (modal: %s)", async (modal) => {
  render(<View inquiryAtSend="hidden-question" />);
  if (modal) fireEvent.click(screen.getByRole("button", { name: "打开材料窗口" }));
  fireEvent.change(message(), { target: { value: "这份报告呢？" } });
  sendMessage();
  await waitFor(() => expect(send).toHaveBeenCalledOnce());
  const [, request] = send.mock.calls[0];
  expect(request).not.toHaveProperty("inquiry_id");
  expect(request).toMatchObject({
    viewing: modal ? { kind: "report", report_id: "modal-focus" } : focus,
  });
});

it.each([
  ["message", "所选消息"],
  ["record", "所选记录原文"],
] as const)("identifies the selected %s and passes the exact source without the underlying graph", async (kind, label) => {
  const reading = { kind: "activity", source: { kind, id: "263" } } as const;
  render(<View reading={reading} inquiryAtSend="hidden-question" />);
  expect(await screen.findByText(label)).toBeTruthy();
  fireEvent.change(message(), { target: { value: "就看这条。" } });
  sendMessage();
  await waitFor(() => expect(send).toHaveBeenCalledOnce());
  const [, request] = send.mock.calls[0];
  expect(request).not.toHaveProperty("inquiry_id");
  expect(request).toMatchObject({ viewing: reading, references: [] });
});
