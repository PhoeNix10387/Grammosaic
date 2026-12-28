// @vitest-environment jsdom
import { useState } from "react";
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError } from "../../shared/api/client";
import { workspaceApi, type InquiryItem, type InquiryOverview } from "../../shared/api/workspace";
import { InquiryEditor } from "./InquiryEditor";
import { useHistoryCatalog } from "./useHistoryCatalog";
import { useResearchGraph } from "./useResearchGraph";
import { InquiryMap } from "./InquiryMap";
import { graphChanges, useGraphChanges } from "./graphChanges";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const table = { run_id: "producer", artifact_name: "members.csv" };
const work = { id: "analysis", title: "Shared work", tables: [table] };
const common = { origin: { actor: "user" as const }, version: 1, updated_at: "2026-12-13T02:00:00Z" };
const concept: InquiryItem = { ...common, id: "one", content: { kind: "concept", name: "Contact", definition: "Interaction" } };
const question = (id: string, text: string, purpose: string): InquiryItem => ({
  ...common, id,
  content: { kind: "question", text, concept_ids: ["one", "two"], uses: [{ analysis_id: work.id, purpose, table }] },
});
const first = question("q1", "How large?", "Measure overall");
const second = question("q2", "Where?", "Compare within families");
const data: InquiryOverview = {
  interest: { text: "Original wording" }, analyses: [work], measurements: [],
  items: [concept, { ...concept, id: "two", content: { kind: "concept", name: "Contact", definition: "Borrowing" } }, first, second],
};

it("zooms only the graph, leaving ordinary wheel events and the current question alone", () => {
  const select = vi.fn();
  render(<InquiryMap overview={data} onSelect={select} onOpen={vi.fn()} onEdit={vi.fn()} />);
  const canvas = screen.getByRole("region", { name: "研究图画布" });
  const reset = screen.getByRole("button", { name: "恢复原始大小" });
  fireEvent.click(screen.getByRole("button", { name: "放大研究图" }));
  expect(reset.textContent).toBe("120%");
  expect(fireEvent.wheel(canvas, { deltaY: 100 })).toBe(true);
  expect(reset.textContent).toBe("120%");
  expect(fireEvent.wheel(canvas, { ctrlKey: true, deltaY: 100, cancelable: true })).toBe(false);
  expect(parseInt(reset.textContent!)).toBeLessThan(120);
  fireEvent.click(reset);
  expect(reset.textContent).toBe("100%");
  expect(select).not.toHaveBeenCalled();
});

it("opens a published reading and its actual conversation without inventing a scientific branch", () => {
  const open = vi.fn();
  const blank: InquiryOverview = {
    interest: { text: "只读上传的这一章。原文支持吗？" }, title: "未命名研究",
    items: [], analyses: [], measurements: [],
  };
  const edition = { id: "report", task_id: "writing", title: "这一限制适用于哪些语言？", passages_to_review: 0 };
  const ready = { ...blank, reports: [edition] };
  const turn = renderHook((value) => useGraphChanges("desk", value, "turn"), { initialProps: blank });
  turn.rerender(ready);
  expect(turn.result.current.changes).toEqual([
    { kind: "report", label: "报告已完成", report: "report", title: edition.title },
  ]);
  expect(graphChanges(ready, { ...ready })).toEqual([]);
  const reopened = renderHook(() => useGraphChanges("desk", ready));
  expect(reopened.result.current.changes).toEqual([]);
  render(<InquiryMap overview={ready} onSelect={vi.fn()} onOpen={open} onEdit={vi.fn()} />);
  expect(screen.getByText(blank.interest!.text)).toBeTruthy();
  expect(screen.queryByText(/处需复核/)).toBeNull();
  expect(screen.queryByText("未命名研究")).toBeNull();
  expect(screen.queryByLabelText("切换研究问题")).toBeNull();
  fireEvent.click(screen.getByText(edition.title));
  fireEvent.click(screen.getByText("查看相关讨论"));
  expect(open.mock.calls.map(([node]) => node.target)).toEqual([
    { kind: "report", id: "report" }, { kind: "task", id: "writing" },
  ]);
});

it("keeps independent works distinct, and opens an older edition by its own id", () => {
  const open = vi.fn();
  const document = (id: string, work_id: string, number: number, day: number) => ({
    id, title: "同名报告", passages_to_review: 0,
    edition: { work_id, number, delivered_at: `2026-12-${day}T10:00:00Z` },
  });
  const first = document("first", "study", 1, 13);
  const second = document("revision", "study", 2, 15);
  const other = document("handout", "different", 1, 14);
  const overview: InquiryOverview = {
    interest: { text: "这批语言的语序如何？" }, items: [], analyses: [], measurements: [],
    reports: [first, other, second],
  };
  render(<InquiryMap overview={overview} onSelect={vi.fn()} onOpen={open} onEdit={vi.fn()} />);
  const cards = within(screen.getByRole("region", { name: "研究报告" })).getAllByRole("article");
  expect(cards.map(c => c.textContent)).toMatchObject([
    expect.stringMatching(/第 2 版/), expect.stringMatching(/旧版\s+第 1 版/),
    expect.stringMatching(/2026/),
  ]);
  expect(cards[2].textContent).not.toMatch(/旧版|第 1 版|最新报告|较早报告/);
  for (const card of cards) fireEvent.click(within(card).getByText("同名报告"));
  expect(open.mock.calls.map(([node]) => node.target.id)).toEqual(["revision", "first", "handout"]);
  expect(graphChanges({ ...overview, reports: [first, other] }, overview)).toEqual([
    expect.objectContaining({ report: "revision", title: expect.stringMatching(/第 2 版/) }),
  ]);
});

it("moves focus without replacing the shared work, opens one exact original and preserves homonyms", () => {
  const open = vi.fn();
  const save = vi.spyOn(workspaceApi, "saveInquiry");
  function Reader() {
    const [id, select] = useState<string>();
    return <InquiryMap overview={data} selected={id} onSelect={select} onOpen={open} onEdit={vi.fn()} />;
  }
  render(<Reader />);
  const card = screen.getByText("Shared work").closest("article");
  expect(screen.getByText("Original wording")).toBeTruthy();
  fireEvent.click(screen.getByText("打开原表"));
  fireEvent.click(screen.getByText("Where?"));
  expect(screen.getByText("Compare within families").closest("article")).toBe(card);
  expect(screen.queryByText("Measure overall")).toBeNull();
  fireEvent.click(screen.getByText("打开原表"));
  expect(open.mock.calls.map(([node]) => node.target)).toEqual([1, 2].map(() =>
    ({ kind: "code", id: "producer", artifact_name: "members.csv" })));
  const homonyms = screen.getAllByRole("button", { name: /Contact/ });
  expect(homonyms.length).toBe(2);
  fireEvent.click(homonyms[1]);
  expect(screen.getByText("Borrowing")).toBeTruthy();
  expect(screen.getByText("还没有关联测量。")).toBeTruthy();
  expect(save).not.toHaveBeenCalled();
});

it("never redirects to a file from another run and allows a question without work", () => {
  const overview = { ...data, analyses: [{ ...work, tables: [{ ...table, run_id: "other" }] }] };
  const props = { onOpen: vi.fn(), onSelect: vi.fn(), onEdit: vi.fn() };
  const page = render(<InquiryMap {...props} overview={overview} />);
  expect(screen.queryByText("打开原表")).toBeNull();
  expect(screen.getByText(/原表暂不可用/)).toBeTruthy();
  page.rerender(<InquiryMap {...props} overview={{ ...data, items: [
    { ...common, id: "q0", content: { kind: "question", text: "Still open?" } },
  ] }} />);
  expect(screen.getByText("这个问题还没有关联分析。")).toBeTruthy();
  expect(screen.queryByText("Shared work")).toBeNull();
  page.rerender(<InquiryMap {...props} overview={{ ...data, items: [concept] }} />);
  expect(screen.getByText("Contact")).toBeTruthy();
});

it("browses more than three questions and keeps the same work when only the visible group changes", () => {
  function Reader() {
    const [id, select] = useState<string>();
    return <InquiryMap overview={{ ...data, items: [...data.items, question("q3","When?", "Time"),
      question("q4","Why?", "New interpretation")] }} selected={id} onSelect={select} onOpen={vi.fn()} onEdit={vi.fn()} />;
  }
  render(<Reader />);
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "q4" } });
  expect(screen.getByText("New interpretation")).toBeTruthy();
  expect(screen.getAllByText("Shared work")).toHaveLength(1);
});

it("returns keyboard focus to the same question without directing the next message to it", () => {
  function Reader() {
    const graph = useResearchGraph("study-a");
    return <>
      <InquiryMap overview={data} selected={graph.focus.questionId} explicit={graph.focus.explicit}
        reset={graph.focus.reset} onSelect={graph.focus.select} onOpen={vi.fn()} />
      <output>{graph.inquiryAtSend(true, data) ?? "all"}</output>
    </>;
  }
  const {container} = render(<Reader />);
  const branch = () => container.querySelector<HTMLButtonElement>('[data-port="q2"] .graph-branch-head')!;
  fireEvent.click(branch());
  expect(container.querySelector("output")?.textContent).toBe("q2");
  const back = screen.getByRole("button", {name: "回到全图"});
  back.focus();
  fireEvent.click(back);
  expect(document.activeElement).toBe(branch());
  expect(branch().getAttribute("aria-pressed")).toBe("false");
  expect(container.querySelector("output")?.textContent).toBe("all");
});

it("retains question focus while visiting evidence and clears it on switching studies", () => {
  const state = renderHook((research: string) => useResearchGraph(research),
    { initialProps: "study-a" });
  act(() => state.result.current.focus.select("q2"));
  act(() => state.result.current.leaveForEvidence());
  expect(state.result.current.inquiryAtSend(true, data)).toBe("q2");
  expect(state.result.current.inquiryAtSend(false, data)).toBeUndefined();
  expect(state.result.current.inquiryAtSend(true, { ...data, items: [first] })).toBeUndefined();
  state.result.current.reader.graph = { compact: true, origin: true };
  expect(state.result.current.focus.questionId).toBe("q2");
  state.rerender("study-b");
  expect(state.result.current.focus.questionId).toBeUndefined();
  expect(state.result.current.reader.graph).toBeUndefined();
  expect(state.result.current.inquiryAtSend(true, data)).toBeUndefined();
});

it("opens an incoming link at its source instead of recording a duplicate on the other question", async () => {
  const incoming: InquiryItem = { ...second, content: { kind: "question", text: "Where?", related_ids: ["q1"] } };
  const save = vi.spyOn(workspaceApi, "saveInquiry").mockResolvedValue(incoming);
  render(<InquiryEditor research="s" initial="q1" overview={{ ...data, items: [first, incoming] }}
    onSaved={vi.fn()} onRefresh={vi.fn()} onClose={vi.fn()} />);
  expect(screen.queryByRole("checkbox", { name: "Where?" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /Where.*前往修改/ }));
  const checked = screen.getByRole("checkbox", { name: "How large?" }) as HTMLInputElement;
  expect(checked.checked).toBe(true);
  fireEvent.click(checked);
  fireEvent.click(screen.getByText("保存"));
  await waitFor(() => expect(save).toHaveBeenCalledWith("s", expect.objectContaining({
    subject_id: "q2", expected_version: 1, content: { kind: "question", text: "Where?", related_ids: [] },
  })));
});

it("saves just the edited question at its base version; conflict keeps edits for comparison", async () => {
  const save = vi.spyOn(workspaceApi, "saveInquiry").mockRejectedValue(new ApiError(409, "已有新版本"));
  const props = { research: "s", initial: "q2", onSaved: vi.fn(), onRefresh: vi.fn(), onClose: vi.fn() };
  const ui = render(<InquiryEditor {...props} overview={data}/>);
  const form = within(screen.getByRole("region", { name: "整理问题与概念" }));
  fireEvent.click(form.getByRole("checkbox", { name: "Shared work" }));
  ui.rerender(<InquiryEditor {...props} overview={{ ...data, items: [first, { ...second, version: 2 }] }} />);
  fireEvent.click(form.getByText("保存"));
  await waitFor(() => expect(props.onRefresh).toHaveBeenCalledOnce());
  expect(save).toHaveBeenCalledWith("s", expect.objectContaining({
    subject_id: "q2", expected_version: 1, content: { ...second.content, uses: [] },
  }));
  expect(form.getByRole("alert").textContent).toContain("已有新版本");
  expect(props.onSaved).not.toHaveBeenCalled();
  expect((form.getByText("保存") as HTMLButtonElement).disabled).toBe(true);
});

it("uses the acknowledged question immediately and ignores earlier reads and replayed edits", async () => {
  const initial = { activities: [], items: [], runs: [], inquiry: data };
  const edited = { ...first, version: 2, content: { ...first.content, text: "Revised wording" } };
  const revised = { ...initial, inquiry: { ...data, items: data.items.map(i => i === first ? edited : i) } };
  let release!: (old: typeof initial) => void;
  const delayed = new Promise<typeof initial>(resolve => { release = resolve; });
  const read = vi.spyOn(workspaceApi, "activityWork")
    .mockResolvedValueOnce(initial)
    .mockReturnValueOnce(delayed)
    .mockResolvedValue(revised);
  const { result, rerender } = renderHook((v: string) => useHistoryCatalog("study", v, true), { initialProps: "v1" });
  await waitFor(() => expect(result.current.value).toEqual(initial));
  rerender("v2");
  await waitFor(() => expect(read).toHaveBeenCalledTimes(2));
  act(() => result.current.saved(edited));
  expect(result.current.value).toEqual(revised);
  expect(read.mock.calls[1][1]?.aborted).toBe(true);
  await act(async () => { release(initial); await delayed; });
  expect(result.current.value).toEqual(revised);
  act(() => result.current.saved(first));
  expect(result.current.value).toEqual(revised);
  expect(read).toHaveBeenCalledTimes(3);
});

it("separates a change of intent from wording and identifies just the affected branch", async () => {
  const overview = {...data, judgment_questions:["q1","q2"], pending_questions:["q2"]};
  const {unmount} = render(<InquiryMap overview={overview} onSelect={vi.fn()} onOpen={vi.fn()} />);
  expect(screen.getByText("需复核").closest("button")?.textContent).toContain("Where?");
  unmount();
  const save = vi.spyOn(workspaceApi, "saveInquiry").mockResolvedValue(second);
  const done = vi.fn();
  render(<InquiryEditor research="s" initial="q2" overview={overview}
    onClose={vi.fn()} onRefresh={vi.fn()} onSaved={done}/>);
  fireEvent.change(screen.getByLabelText("问题含义的变化（可选）"), {target:{value:"限于同语系中的差异"}});
  fireEvent.click(screen.getByText("保存"));
  await waitFor(()=>expect(done).toHaveBeenCalledOnce());
  expect(save).toHaveBeenCalledWith("s",expect.objectContaining({
    subject_id:"q2", content:second.content, clarification:"限于同语系中的差异",
  }));
});

it("follows the latest question on delivery until the reader chooses a path or visits its evidence", () => {
  const ui = renderHook((latest: string) => useResearchGraph("r", latest),
    { initialProps: "first" });
  ui.rerender("branch");
  expect(ui.result.current.focus.questionId).toBe("branch");
  expect(ui.result.current.inquiryAtSend(true, data)).toBeUndefined();
  act(() => ui.result.current.leaveForEvidence());
  ui.rerender("another");
  expect(ui.result.current.focus.questionId).toBe("branch");
  expect(ui.result.current.focus.explicit).toBe(false);
  expect(ui.result.current.inquiryAtSend(true, data)).toBeUndefined();
  act(() => ui.result.current.focus.select("first"));
  ui.rerender("later");
  expect(ui.result.current.focus.questionId).toBe("first");
});
