// @vitest-environment jsdom
HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
HTMLDialogElement.prototype.close = function () {
  this.open = false;
};
import { useState } from "react";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Assistant } from "./Assistant";
import { SelectionQuestion } from "./SelectionQuestion";
import {
  AssistantHome,
  ModalDiscussionContext,
  ModalAssistantProvider,
} from "../../shared/ModalAssistant";
import {
  ResearchElement,
  RESEARCH_ELEMENT_MIME,
  readResearchElementsDrop,
  type ResearchAttachment,
} from "../../shared/ResearchElement";
import type { PathTarget, ResearchObjectReference } from "../../shared/api/workspace";
import type { Study } from "../../shared/study";
import type { Assistance } from "./useAssistant";
import type { Task } from "./taskState";

vi.mock("./useResearchActions", () => ({
  useResearchActions: () => ({ busy: false, unknown: false }),
}));
afterEach(cleanup);
const original: ResearchObjectReference = {
  kind: "variable",
  measurement: { id: "GB:1", sha256: "original-source" },
  concept: "语言",
};
const dropped: ResearchObjectReference = {
kind:"code",run_id:"saved",artifact_name:"contrast.csv",row_indices:[2],
};
const send = vi.fn(),
  add = vi.fn();
function transfer(researchId = "r", reference: unknown = dropped) {
  const values: Record<string, string> = {
    [RESEARCH_ELEMENT_MIME]: JSON.stringify({
      researchId,
      references: Array.isArray(reference) ? reference : [reference],
    }),
  };
  return {
    types: Object.keys(values),
    getData: (key: string) => values[key] ?? "",
    setData: (key: string, value: string) => {
      values[key] = value;
    },
    effectAllowed: "none",
  } as unknown as DataTransfer;
}
function View({
  initialReferences = [original],
  attachmentRequest,
  questionHost,
}: {
  initialReferences?: ResearchObjectReference[];
  attachmentRequest?: ResearchAttachment;
  questionHost?: HTMLElement | null;
} = {}) {
  const [references, setReferences] =
    useState<ResearchObjectReference[]>(initialReferences);
  const [prompt, setPrompt] = useState("保留我的问题");
  return (
    <Assistant
      study={
        { server: { id: "r" }, context: {} } as unknown as Study
      }
      assistance={{ tasks: [], busy: false, send } as unknown as Assistance}
      prompt={prompt}
      quick={!!questionHost}
      questionHost={questionHost}
      setPrompt={setPrompt}
      openCard={vi.fn()}
      references={references}
      attachmentRequest={attachmentRequest}
      addReference={(value) => {
        add(value);
        setReferences((old) => [...old, value]);
      }}
      removeReference={(index) =>
        setReferences((old) => old.filter((_, i) => i !== index))
      }
    />
  );
}
it("appends the exact dropped reference without sending, retains text and removable attachments", () => {
  send.mockClear();
  add.mockClear();
  render(<View />);
  const input = screen.getByRole("textbox", {
    name: "助手消息",
  }) as HTMLTextAreaElement;
  fireEvent.drop(input, { dataTransfer: transfer() });
  expect(add).toHaveBeenCalledExactlyOnceWith(dropped);
  expect(screen.getByText("GB:1")).toBeTruthy();
  expect(screen.getByText("contrast.csv（第 3 条记录）")).toBeTruthy();
  expect(input.value).toBe("保留我的问题");
  expect(send).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "移除引用 2" }));
  expect(screen.queryByText("contrast.csv（第 3 条记录）")).toBeNull();
  expect(screen.getByText("GB:1")).toBeTruthy();
  fireEvent.change(input, { target: { value: "继续写问题" } });
  expect(input.value).toBe("继续写问题");
});
it("appends a click attachment and focuses the composer without sending the draft", async () => {
  send.mockClear();
  add.mockClear();
  const view = render(<View />);
  const input = screen.getByRole("textbox", { name: "助手消息" });
  const attachmentRequest = { researchId: "r", references: [dropped] };
  view.rerender(<View attachmentRequest={attachmentRequest} />);
  view.rerender(<View attachmentRequest={attachmentRequest} />);
  await waitFor(() => expect(document.activeElement).toBe(input));
  expect(add).toHaveBeenCalledExactlyOnceWith(dropped);
  expect(input).toHaveProperty("value", "保留我的问题");
  expect(send).not.toHaveBeenCalled();
});
it("keeps one editable draft and the exact selected rows while moving to and from a floating question", async () => {
  send.mockClear();
  add.mockClear();
  const selection: ResearchAttachment = { researchId: "r", references: [dropped], intent: "ask" };
  const dialog = document.createElement("dialog");
  const trigger = document.createElement("button");
  dialog.append(trigger);
  document.body.append(dialog);
  dialog.showModal();
  function Reader() {
    const [host, mount] = useState<HTMLDivElement | null>(null);
    const [open, setOpen] = useState(true);
    return <>
      <View initialReferences={[]} attachmentRequest={selection} questionHost={host}/>
      {open && <SelectionQuestion trigger={trigger} mount={mount}
        close={() => setOpen(false)} expand={() => setOpen(false)} />}
    </>;
  }
  const view = render(<Reader/>);
  try {
    const floating = within(dialog).getByRole("dialog", { name: "原位提问" });
    const input = within(floating).getByRole("textbox", { name: "助手消息" });
    await waitFor(() => expect(document.activeElement).toBe(input));
    expect(screen.getAllByRole("textbox", { name: "助手消息" })).toHaveLength(1);
    expect(input).toHaveProperty("value", "保留我的问题");
    fireEvent.change(input, { target: { value: "哪些语言没有记录？" } });
    fireEvent.click(within(floating).getByRole("button", { name: "收起提问" }));
    expect(screen.queryByRole("dialog", { name: "原位提问" })).toBeNull();
    expect(screen.getByRole("textbox", { name: "助手消息" })).toHaveProperty("value", "哪些语言没有记录？");
    expect(screen.getByText("contrast.csv（第 3 条记录）")).toBeTruthy();
    expect(add).toHaveBeenCalledExactlyOnceWith(dropped);
    expect(send).not.toHaveBeenCalled();
  } finally {
    view.unmount();
    dialog.remove();
  }
});
it("rejects another research and ignores malformed or unrelated drops", () => {
  add.mockClear();
  render(<View />);
  const input = screen.getByRole("textbox", { name: "助手消息" });
  fireEvent.drop(input, { dataTransfer: transfer("other") });
  expect(screen.getByRole("alert").textContent).toContain("另一项研究");
  fireEvent.drop(input, { dataTransfer: transfer("r", {kind:"code"}) });
  fireEvent.drop(input, {
    dataTransfer: { types: ["text/plain"], getData: () => "hello" },
  });
  expect(add).not.toHaveBeenCalled();
});
it("attaches a selected variable group without sending or changing the message", () => {
  add.mockClear();
  send.mockClear();
  render(<View />);
  const variable: ResearchObjectReference = {
    kind: "variable",
    measurement: { id: "dplace:X", sha256: "x-source" },
  };
  const input = screen.getByRole("textbox", {
    name: "助手消息",
  }) as HTMLTextAreaElement;
  fireEvent.drop(input, { dataTransfer: transfer("r", [variable, dropped]) });
  expect(add.mock.calls.map(([value]) => value)).toEqual([variable, dropped]);
  expect(input.value).toBe("保留我的问题");
  expect(send).not.toHaveBeenCalled();
});
it("exports the domain reference on drag and lets keyboard users open the object", () => {
  const open = vi.fn();
  const view = render(
    <ResearchElement
      researchId="r"
      reference={original}
      label="原变量"
      onOpen={open}
    />,
  );
  const dataTransfer = transfer();
  fireEvent.dragStart(screen.getByRole("button"), { dataTransfer });
  expect(readResearchElementsDrop(dataTransfer)).toEqual({
    researchId: "r",
    references: [original],
  });
  fireEvent.click(screen.getByRole("button"));
  expect(open).toHaveBeenCalledOnce();
  view.rerender(
    <ResearchElement researchId="r" reference={null} label="尚未保存" />,
  );
  expect(screen.getByText("尚未保存").draggable).toBe(false);
});
it("names derived attachments without replacing the submitted measurement identity", async () => {
  const derived: ResearchObjectReference = {
    kind: "variable",
    measurement: { id: "dplace:derived_saved", sha256: "saved-content" },
    concept: "生计",
  };
  const sendDerived = vi.fn().mockResolvedValue(undefined);
  render(
    <Assistant
      study={
        { server: { id: "r" }, context: {} } as unknown as Study
      }
      assistance={
        { tasks: [], busy: false, send: sendDerived } as unknown as Assistance
      }
      prompt="分析这项加工"
      setPrompt={vi.fn()}
      openCard={vi.fn()}
      references={[derived]}
      variableNames={{ "dplace:derived_saved@saved-content": "主要生计方式 · 合并农业类别" }}
    />,
  );
  const label = screen.getByText("主要生计方式 · 合并农业类别");
  expect(label.closest("span")?.title).toBe("dplace:derived_saved");
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  expect(sendDerived).toHaveBeenCalledWith("分析这项加工", {
    references: [derived],
    parentTaskId: null,
  });
});

it("keeps the original material adoption on a draft when a different scope replaces it", () => {
  const previous: ResearchObjectReference = {
    kind: "material", material_id: "same", adoption_digest: "a".repeat(64),
  };
  const sendDraft = vi.fn();
  const draft = (name: string, digest: string) => (
    <Assistant
      study={{
        server: { id: "r", materials: [{ id: "same", name, adoption: { digest } }] },
        context: {},
      } as unknown as Study}
      assistance={{ tasks: [], busy: false, send: sendDraft } as unknown as Assistance}
      prompt="这个范围有多少语言？"
      setPrompt={vi.fn()}
      references={[previous]}
    />
  );
  const { rerender } = render(draft("全部语言", "a".repeat(64)));
  expect(screen.getByText("全部语言")).toBeTruthy();
  rerender(draft("仅南岛语系", "b".repeat(64)));
  expect(screen.queryByText("仅南岛语系")).toBeNull();
  expect(screen.getByText("引用时的材料")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  expect(sendDraft).toHaveBeenCalledWith("这个范围有多少语言？", {
    references: [previous], parentTaskId: null,
  });
});

it("keeps attachment overflow in a window and preserves draft, exact objects and removal indices", () => {
  const refs: ResearchObjectReference[] = [
    original,
    dropped,
    { ...original, measurement: { id: "GB:3", sha256: "third" } },
    { ...dropped, row_indices:[4] },
  ];
  const remove = vi.fn(),
    openCard = vi.fn();
  render(
    <Assistant
      study={
        { server: { id: "r" }, context: {} } as unknown as Study
      }
      assistance={{ tasks: [], busy: false, send } as unknown as Assistance}
      prompt="保留附件草稿"
      setPrompt={vi.fn()}
      openCard={openCard}
      variableNames={{ "GB:3@third": "GB:3" }}
      references={refs}
      removeReference={remove}
    />,
  );
  expect(
    document.querySelectorAll(".workspace-reference-list > span"),
  ).toHaveLength(2);
  expect(screen.queryByLabelText("移除引用 3")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "另 2 项" }));
  const dialog = screen.getByRole("dialog", { name: "另 2 项" });
  expect(screen.queryByRole("button", { name: "原对象与技术身份" })).toBeNull();
  expect(dialog.textContent).toContain("GB:3");
  expect(within(dialog).queryByLabelText("移除引用 1")).toBeNull();
  fireEvent.click(screen.getByLabelText("移除引用 3"));
  expect(remove).toHaveBeenCalledWith(2);
  fireEvent.click(
    Array.from(dialog.querySelectorAll("button")).find(
      (button) => button.textContent === "查看原对象",
    )!,
  );
  fireEvent.click(screen.getByRole("button", { name: "查看变量定义" }));
  expect(openCard).toHaveBeenCalledWith({ id: "GB:3", sha256: "third" });
  expect((screen.getByLabelText("助手消息") as HTMLTextAreaElement).value).toBe(
    "保留附件草稿",
  );
  expect(send).not.toHaveBeenCalled();
});

it("opens attachment reading beside the same assistant without remounting its draft", () => {
  const assistant = (
    <Assistant
      study={
        { server: { id: "r" }, context: {} } as unknown as Study
      }
      assistance={{ tasks: [], busy: false, send } as unknown as Assistance}
      prompt="同一份草稿"
      setPrompt={vi.fn()}
      openCard={vi.fn()}
      references={[original]}
    />
  );
  render(
    <ModalAssistantProvider assistant={assistant}>
      <AssistantHome />
    </ModalAssistantProvider>,
  );
  const composer = screen.getByLabelText("助手消息");
  const home = document.querySelector(".assistant-dock-home")!;
  expect(home.contains(composer)).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "GB:1" }));
  const dialog = screen.getByRole("dialog");
  expect(dialog.querySelector(".modal-assistant")?.contains(composer)).toBe(
    true,
  );
  expect(screen.getAllByLabelText("助手消息")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "关闭窗口" }));
  expect(home.contains(composer)).toBe(true);
  expect((composer as HTMLTextAreaElement).value).toBe("同一份草稿");
});

it("moves the live composer between documents and submits the original draft and references only once", async () => {
  send.mockReset();
  add.mockClear();
  const frame = document.createElement("iframe");
  document.body.append(frame);
  const slot = frame.contentDocument!.body;
  const renderAt = (windowSlot?: HTMLElement) => (
    <ModalAssistantProvider windowSlot={windowSlot} assistant={<View />}>
      <AssistantHome />
    </ModalAssistantProvider>
  );
  const view = render(renderAt());
  try {
    const field = screen.getByLabelText("助手消息") as HTMLTextAreaElement;
    view.rerender(renderAt(slot));
    expect(screen.queryByLabelText("助手消息")).toBeNull();
    expect(within(slot).getByLabelText("助手消息")).toBe(field);
    fireEvent.change(field, { target: { value: "对照选中的原行" } });
    fireEvent.drop(field, { dataTransfer: transfer("other") });
    expect(add).not.toHaveBeenCalled();
    fireEvent.drop(field, { dataTransfer: transfer() });
    fireEvent.keyDown(field, { key: "Enter", ctrlKey: true, isComposing: true });
    expect(send).not.toHaveBeenCalled();
    fireEvent.keyDown(field, { key: "Enter", ctrlKey: true });
    expect(send).toHaveBeenCalledExactlyOnceWith("对照选中的原行",
      expect.objectContaining({ references: [original, dropped] }));
    view.rerender(renderAt());
    expect(screen.getByLabelText("助手消息")).toBe(field);
    expect(slot.querySelector("form")).toBeNull();
    await waitFor(() => expect(field.value).toBe(""));
    expect(send).toHaveBeenCalledOnce();
  } finally {
    view.unmount();
    frame.remove();
  }
});

it("lets the researcher cite the viewed selection alongside an attachment without changing the text", () => {
  const focus = {kind:"code" as const,run_id:"run",artifact_name:"chart-secret.view.json",selection_ids:["five"]};
  add.mockClear();
  send.mockClear();
  render(<ModalDiscussionContext.Provider value={focus}><View /></ModalDiscussionContext.Provider>);
  expect(screen.getByText("随消息发送")).toBeTruthy();
  fireEvent.click(screen.getByRole("button",{name:"一并引用"}));
  expect(screen.queryByText("一并引用")).toBeNull();
  expect(screen.queryByTitle(focus.artifact_name)).toBeNull();
  expect(add).toHaveBeenCalledExactlyOnceWith(focus);
  expect(send).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button",{name:"发送"}));
  expect(send).toHaveBeenCalledWith("保留我的问题",expect.objectContaining({references:[original,focus]}));
});

it("does not call the members being read a manual selection", () => {
  const rows = {kind:"code" as const, run_id:"run", artifact_name:"languages.csv", row_indices:[4, 8]};
  render(
    <ModalDiscussionContext.Provider value={rows}>
      <View initialReferences={[]} />
    </ModalDiscussionContext.Provider>,
  );
  expect(screen.getByText("当前查看").parentElement?.textContent).toContain("languages.csv（2 条记录）");
  expect(screen.queryByText(/选中 2 条记录/)).toBeNull();
});

it("sends current screen separately from explicit attachments", () => {
  const focus: ResearchObjectReference = {
    kind: "exploration",
    query: { variables: ["draft:y", "draft:x"], offset: 0, limit: 100 },
  };
  send.mockClear();
  const view = render(
    <ModalDiscussionContext.Provider value={focus}>
      <View initialReferences={[]} />
    </ModalDiscussionContext.Provider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  expect(send).toHaveBeenCalledWith(
    "保留我的问题",
    expect.objectContaining({ references: [], viewing: focus }),
  );
  view.unmount();
  send.mockClear();
  render(
    <ModalDiscussionContext.Provider value={focus}>
      <View />
    </ModalDiscussionContext.Provider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  expect(send).toHaveBeenCalledWith(
    "保留我的问题",
    expect.objectContaining({ references: [original], viewing: focus }),
  );
});

it("shows a quoted viewing object once and keeps both roles when sending", () => {
  send.mockClear();
  render(
    <ModalDiscussionContext.Provider value={original}>
      <View />
    </ModalDiscussionContext.Provider>,
  );
  expect(screen.queryByText("当前查看")).toBeNull();
  expect(screen.getByRole("button", { name: "移除引用 1" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  expect(send).toHaveBeenCalledWith("保留我的问题", expect.objectContaining({
    references: [original], viewing: original,
  }));
});

it("cites selected words without importing the old chart or changing the current discussion", () => {
  const chart = {
    kind: "code",
    run_id: "run",
    artifact_name: "contrast.view.json",
    selection_ids: ["a", "b"],
  } as const;
  const focus = {
    kind: "visualization",
    visualization_id: "current-view",
  } as const;
  const tasks = [1, 2, 3].map((id) => ({
    id: String(id), generation: 1, research_id: "r", origin: "user", status: "succeeded",
    assistant_message_event_id: id * 17, question: "第 " + id + " 轮问题", result: {
      text: id === 2 ? "第 2 轮原话，以及未选中的内容。" : `第 ${id} 轮原话`,
    },
    references: id === 2 ? [{ request: chart, label: "原对比图", kind: "code" }] : [],
  })) as unknown as Task[];
  const sendDraft = vi.fn(() => new Promise(() => {}));
  function Chat() {
    const [references, setReferences] = useState<ResearchObjectReference[]>([original]);
    const [prompt, setPrompt] = useState("正在起草的问题");
    return (
      <ModalDiscussionContext.Provider value={focus}>
        <Assistant
          study={{ server: { id: "r" }, context: {} } as unknown as Study}
          assistance={{ tasks, busy: false, send: sendDraft } as unknown as Assistance}
          prompt={prompt}
          setPrompt={setPrompt}
          openCard={vi.fn()}
          references={references}
          addReference={(value) => setReferences((previous) => [...previous, value])}
          removeReference={index => setReferences(old => old.filter((_, i) => index !== i))}
        />
      </ModalDiscussionContext.Provider>
    );
  }
  const { container } = render(<Chat />);
  const excerpt = "第 2 轮原话";
  const originalAnswer = "第 2 轮原话，以及未选中的内容。";
  expect(screen.getByText("第 3 轮原话")).toBeTruthy();
  expect(screen.queryByText(originalAnswer)).toBeNull();
  const current = container.querySelector<HTMLElement>(".assistant-current-message")!;
  const output = container.querySelector<HTMLElement>(".assistant-output")!;
  vi.spyOn(current, "getBoundingClientRect")
    .mockReturnValueOnce({ top: 50 } as DOMRect)
    .mockReturnValueOnce({ top: 220 } as DOMRect);
  fireEvent.wheel(output, { deltaY: -80 });
  expect(output.scrollTop).toBe(170);
  expect(screen.queryByText("第 1 轮原话")).toBeNull();
  const answer = screen.getByText(originalAnswer);
  const message = answer.closest<HTMLElement>(".assistant-message")!;
  const discuss = within(message).getByRole("button", { name: "引用这句话" });
  const quoteSelection = () => {
    const range = document.createRange();
    range.setStart(answer.firstChild!, 0);
    range.setEnd(answer.firstChild!, excerpt.length);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
    fireEvent.click(discuss);
    selection.removeAllRanges();
  };
  quoteSelection();
  const input = screen.getByRole("textbox", { name: "助手消息" }) as HTMLTextAreaElement;
  const composer = within(input.closest("form")!);
  expect(input.value).toBe("正在起草的问题");
  expect(composer.getByText(/^助手原话\s+第 2 轮原话$/)).toBeTruthy();
  expect(composer.queryByText(originalAnswer)).toBeNull();
  expect(composer.queryByText("图形（选中 2 项）")).toBeNull();
  expect(composer.getByText("GB:1")).toBeTruthy();
  expect(sendDraft).not.toHaveBeenCalled();
  fireEvent.click(composer.getByRole("button", { name: "移除引用 2" }));
  expect(composer.queryByText(/^助手原话\s+第 2 轮原话$/)).toBeNull();
  expect(composer.getByText("GB:1")).toBeTruthy();
  expect(input.value).toBe("正在起草的问题");
  quoteSelection();
  quoteSelection();
  expect(composer.getAllByText(/^助手原话\s+第 2 轮原话$/)).toHaveLength(1);
  fireEvent.change(input, { target: { value: "想追问原图的两个点" } });
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  expect(sendDraft).toHaveBeenCalledExactlyOnceWith(
    "想追问原图的两个点",
    { references: [original, {kind:"activity", source: {kind:"message", id:"34"}, excerpt}], parentTaskId: "3", viewing: focus },
  );
  fireEvent.click(screen.getByRole("button", { name: "查看上一轮" }));
  expect(screen.getByText("第 1 轮原话")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "查看上一轮" })).toBeNull();
});

it.each([
  ["map", "打开原地图选区"],
  ["phylogeny", "打开原谱系选区"],
] as const)("reopens the historical %s delivery after changing the selection and sending a newer turn", (reading, label) => {
  const originalReading = {
    kind: "visualization", visualization_id: "published", reading,
    object_keys: ["language:original"],
  } satisfies ResearchObjectReference;
  const newReading = { ...originalReading, object_keys: ["language:new"] };
  const delivery = {
    kind: "visualization", id: "published", visualization_reading: originalReading,
  } satisfies PathTarget;
  const open = vi.fn();
  const prior = {
    id: "first", research_id: "r", origin: "user", generation: 1,
    status: "succeeded", question: "原选区问题",
    result: { text: "原选区答复" },
    references: [], products: [{ label, target: delivery }],
  } as unknown as Task;
  const newer: Task = {
    ...prior, id: "second", question: "新选区问题",
    result: { text: "新选区答复" },
    products: [],
  };
  function Chat({ newTurn = false }: { newTurn?: boolean }) {
    return (
      <ModalDiscussionContext.Provider value={newTurn ? newReading : originalReading}>
        <Assistant
          study={{ server: { id: "r" }, context: {} } as unknown as Study}
          assistance={{ tasks: newTurn ? [prior, newer] : [prior], busy: false } as unknown as Assistance}
          prompt=""
          setPrompt={vi.fn()}
          openCard={vi.fn()}
          onOpenDelivery={open}
        />
      </ModalDiscussionContext.Provider>
    );
  }
  const view = render(<Chat />);
  expect(within(screen.getByRole("navigation", { name: "当前讨论页面" }))
    .getByRole("button", { name: label })).toBeTruthy();
  view.rerender(<Chat newTurn />);
  expect(screen.queryByRole("button", { name: label })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "查看上一轮" }));
  const history = screen.getByRole("region", { name: "此前讨论" });
  fireEvent.click(within(history).getByRole("button", { name: label }));
  expect(screen.getAllByRole("button", { name: label })).toHaveLength(1);
  expect(open).toHaveBeenCalledExactlyOnceWith(delivery);
});

it("labels selected CSV attachments with their record count without sending", () => {
  send.mockClear();
  add.mockClear();
  render(<View initialReferences={[]} />);
  const submit = screen.getByRole("button", { name: "发送" });
  const reference = {
    kind: "code",
    run_id: "run",
    artifact_name: "objects.csv",
    row_indices: [1, 3],
  };
  fireEvent.drop(screen.getByRole("textbox", { name: "助手消息" }), {
    dataTransfer: transfer("r", reference),
  });
  expect(screen.getByText("objects.csv（选中 2 条记录）")).toBeTruthy();
  expect(screen.getByRole("button", { name: "发送" })).toBe(submit);
  expect(add).toHaveBeenCalledExactlyOnceWith(reference);
  expect(send).not.toHaveBeenCalled();
});
it("identifies a single source row by the same record number shown in its table", () => {
  render(<View initialReferences={[{
    kind: "code", run_id: "run", artifact_name: "observations.csv", row_indices: [63],
  }]} />);
  expect(screen.getByTitle("observations.csv").textContent).toContain("第 64 条记录");
});
it("distinguishes a whole file attachment from its code run", () => {
  render(
    <View
      initialReferences={[
        { kind: "code", run_id: "run", artifact_name: "objects.csv" },
        { kind: "code", run_id: "run", artifact_name: null },
      ]}
    />,
  );
  expect(screen.getByText("objects.csv")).toBeTruthy();
  expect(screen.getByText("代码运行")).toBeTruthy();
});

it.each(["exploration", "visualization"] as const)(
  "keeps the %s selection name visible without changing its sent identity",
  (kind) => {
    send.mockClear();
    const reference = (
      kind === "exploration"
        ? {
            kind,
            query: { variables: ["draft:y"], offset: 0, limit: 100 },
            selection_label: "Austronesian · 323 种语言",
            object_keys: ["language:original"],
          }
        : {
            kind,
            visualization_id: "view",
            selection_label: "Austronesian · 323 种语言",
            object_keys: ["language:original"],
          }
    ) as ResearchObjectReference;
    render(<View initialReferences={[reference]} />);
    expect(
      screen.getByRole("button", { name: "Austronesian · 323 种语言" }),
    ).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "发送" }));
    expect(send).toHaveBeenCalledWith(
      "保留我的问题",
      expect.objectContaining({ references: [reference] }),
    );
  },
);

it("attaches the same group in two views once each without rewriting the sent selection", () => {
  send.mockClear();
  const missing: ResearchObjectReference = {
    kind: "exploration",
    query: { variables: ["a", "b"], offset: 0, limit: 100 },
    selection_label: "南岛语系未进入共同样本",
    reading: { view: "missing" },
    object_keys: ["second", "first"], site_indices: [4, 1],
  };
  const map: ResearchObjectReference = { ...missing, reading: { view: "map" } };
  const original = structuredClone([missing, map]);
  const repeated = {
    ...map, selection_label: "同一组的另一个名字", object_keys: ["first", "second"], site_indices: [1, 4],
  };
  const { rerender } = render(<View initialReferences={[missing]} />);
  rerender(<View attachmentRequest={{ researchId: "r", references: [map, repeated] }} />);
  expect(screen.getByRole("button", { name: "缺失，南岛语系未进入共同样本" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "地图，南岛语系未进入共同样本" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  expect(send).toHaveBeenCalledWith("保留我的问题", expect.objectContaining({ references: original }));
});

it("repositions an open question when the domain toolbar moves into the map", async () => {
  const domain = document.createElement("section");
  domain.className = "domain-visualization";
  const bar = document.createElement("div");
  bar.className = "domain-selection";
  const trigger = document.createElement("button");
  bar.append(trigger);
  domain.append(bar);
  document.body.append(domain);
  bar.getBoundingClientRect = () => new DOMRect(80, 600, 420, 50);
  const view = render(<SelectionQuestion trigger={trigger} mount={() => {}} expand={() => {}} close={() => {}} />);
  try {
    const question = screen.getByRole("dialog", { name: "原位提问" });
    const before = question.style.top;
    const overlay = document.createElement("div");
    bar.getBoundingClientRect = () => new DOMRect(80, 40, 420, 50);
    overlay.append(bar);
    domain.append(overlay);
    await waitFor(() => expect(question.style.top).not.toBe(before));
    expect(parseFloat(question.style.top)).toBeGreaterThan(90);
  } finally {
    view.unmount();
    domain.remove();
  }
});
