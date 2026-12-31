// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { workspaceApi, type HistorySource, type HistoryTurn } from "../../shared/api/workspace";
import { ResearchHistoryView, type HistoryViewProps } from "./ResearchHistoryView";
import { historyDateBounds } from "./researchHistoryProjection";
import { adjacentAnalysis, matchTitle, turnParts, turnEvidence } from "./turnReading";
import type { Branch } from "./inquiryLayout";
import { ReplyReading } from "../assistant/ReplyReading";
import type { Task } from "../assistant/taskState";
import { OriginalContent } from "./HistoryOriginal";
import { useHistoryWindow } from "./useHistoryWindow";

it("binds a saved reply to its own generation only and preserves original precision", async () => {
  vi.spyOn(workspaceApi,"historySource").mockResolvedValue({
    task_id:"one", generation:2, kind:"result",
    data:{role:"assistant", text:"估计 0.12345678 [当时的表](R1)"},
  });
  const target = {kind:"code", id:"run", artifact_name:"input.csv"};
  const openTarget = vi.fn();
  const read = (generation: number) => <ReplyReading.Provider value={{
    research:"r", openTable:vi.fn(), openTarget,
    tasks:[{research_id:"r", id:"one", generation, reply_links:{R1:target}} as unknown as Task],
  }}><OriginalContent inline research="r" version="v" source={{kind:"message", id:"2"}} /></ReplyReading.Provider>;
  const panel = render(read(3));
  await screen.findByText(/0.12345678/);
  expect(screen.queryByRole("button",{name:"当时的表"})).toBeNull();
  panel.rerender(read(2));
  fireEvent.click(screen.getByRole("button",{name:"当时的表"}));
  expect(openTarget).toHaveBeenCalledWith(target);
});

it("opens a discussion-only processing draft directly from the saved request", async () => {
  const draft = {
    variables: [{
      id: "material-one", name: "发送时的材料",
      measurement: { id: "grambank:GB059", sha256: "original" },
      scope: { kind: "language", family_roots: ["fami1234"] },
    }],
    focus: { variable_ids: ["material-one"], sample_variables: null },
    transform_draft: null,
  };
  vi.spyOn(workspaceApi, "historySource").mockResolvedValue({
    kind: "message", data: { role: "user", text: "讨论这份草稿", references: [{
      kind: "processing_draft", request: { kind: "processing_draft", draft }, read_query: null,
    }] },
  });
  render(<OriginalContent inline research="r" version="v" source={{ kind: "message", id: "3" }} />);
  fireEvent.click(await screen.findByText("查看当时引用的研究对象（1）"));
  expect(await screen.findByText(/发送时的材料/)).toBeTruthy();
  expect(screen.getByText("语系：fami1234")).toBeTruthy();
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
const at = "2026-12-13T10:00:00Z";
const message = (id: string, kind: string): HistorySource => ({
  ref: { kind: "message", id },
  created_at: at,
  details: { event_kind: kind },
  read: "/original",
  excerpt: kind === "message" ? "**我的原话**" : "原回答",
  title: "对话",
  task_id: "task",
});
it("identifies a batch by its full set rather than attributing the first material to every question", () => {
  const sources: HistorySource[] = ["基本语序", "介词位置", "居住方式"].map((title, i) => ({
    ref: { kind: "material", id: String(i) }, title, work_label: "保存材料", read: "/materials/" + i,
  }));
  const batch = { id: "materials", question_ids: ["a", "b"], sources };
  expect(turnParts(batch).title).toBe("一同保存的 3 项材料");
  expect(turnParts({ ...batch, sources: sources.slice(1, 2) }).title).toBe("介词位置");
  expect(turnParts({ ...batch, sources: [message("4", "message"), ...sources] }).title).toBe("**我的原话**");
});
const turn: HistoryTurn = {
  id: "message:1",
  at,
  question_ids: ["a"],
  sources: [
    message("1", "message"),
    message("2", "model_completed"),
    message("3", "result"),
    { ref: { kind: "code", id: "run" }, title: "语序比较", details: { analysis_id: "work" }, read: "/run" },
    { ref: { kind: "report", id: "delivered" }, title: "语序报告", read: "/report",
      edition: { work_id: "word-order", number: 2 } },
  ],
  later: [
    {
      kind: "clarify",
      id: "new-scope",
      text: "严格范围",
      previous: "原有范围",
      reason: "先前的分类包含了另一种标记方式。",
    },
  ],
  notes: [
    { kind: "reason", id: "why", text: "比较同一语系内的差异。" },
    {
      kind: "apply",
      id: "use",
      question_id: "a",
      question_at_time: "原有范围",
      record_id: "f",
      text: "当时按原始分类计数。",
      scopes: [
        { question_id: "a", status: "history", successor: "revised", reason: "只计词缀。" },
        { question_id: "b", status: "current", reason: "作为原始计数使用。" },
      ],
    },
  ],
};
const question = (id: string, text: string): Branch => ({
  id,
  version: 1,
  updated_at: at,
  origin: { actor: "user" },
  content: { kind: "question", text, uses: [{ analysis_id: "work", purpose: text, role: "check" }] },
});
function fixture() {
  const history = vi.spyOn(workspaceApi, "historyTurns").mockResolvedValue({ total: 1, turns: [turn] });
  const originals = vi
    .spyOn(workspaceApi, "historySource")
    .mockImplementation(async (_research, _kind, id) => ({
      kind: id === "1" ? "message" : "result",
      data: { text: id === "1" ? "**我的原话**" : id === "2" ? "过程要点" : "答复里有 **强调**。" },
    }));
  const view: HistoryViewProps = {
    research: "r",
    version: "1",
    onSelect: vi.fn(),
    onContinue: vi.fn(),
    onDiscuss: vi.fn(),
    onOpen: vi.fn(),
    onLocate: vi.fn(),
    onOpenFinding: vi.fn(),
    catalog: {
      activities: [],
runs:[],
      items: [
        {
          target: { kind: "code", id: "run", artifact_name: "native.json" },
          title: "成分顺序",
          artifact_category: "figure",
          activity_ids: [],
        },
      ],
      inquiry: {
        interest: { text: "初始提问" },
        items: [question("a", "只计词缀？"), question("b", "总体如何？")],
        measurements: [],
        analyses: [{ id: "work", title: "同一项分析", tables: [] }],
      },
    },
  };
  return { view, history, originals };
}
const current = () => within(screen.getByLabelText(/本轮讨论|研究工作详情/));
it("reopens a manual save and the exact original now cited from that material", async () => {
  const { view, history, originals } = fixture();
  const target = { kind: "material", id: "m", version: "original-adoption" } as const;
  const input = { kind: "material", id: "raw", version: "before-scope-change" } as const;
  const location = {
    kind: "observation",
    id: "frozen-sample",
    source_record: { column_id: "m", object_key: "language:eng", observation_id: "81A-eng", ordinal: 7 },
  } as const;
  const reading = { kind: "evidence", id: location.id, location } as const;
  history.mockResolvedValue({ total: 1, turns: [{
    id: "operation:save", at, sources: [{
      ref: { kind: "material", id: "m" }, target, work_label: "保存衍生测量", title: "81A 主宾动",
      read: "/saved", created_at: at, details: { operation_ref: "save" },
      base_materials: [{ title: "WALS 81A 原测量", target: input }],
      current_uses: [{
        question_id: "a", purpose: "核对例外", role: "challenge", reading, title: "英语的原始观察",
      }],
    }],
  }] });
  render(<ResearchHistoryView {...view} />);
  await screen.findByLabelText("研究工作详情");
  expect(screen.queryByLabelText("本轮讨论")).toBeNull();
  expect(current().getByText("保存衍生测量")).toBeTruthy();
  fireEvent.click(current().getByRole("button", { name: "WALS 81A 原测量" }));
  expect(view.onOpen).toHaveBeenLastCalledWith(expect.objectContaining({ target: input }));
  fireEvent.click(current().getByRole("button", { name: "81A 主宾动" }));
  expect(view.onOpen).toHaveBeenLastCalledWith(expect.objectContaining({ target }));
  fireEvent.click(current().getByRole("button", { name: "英语的原始观察" }));
  expect(view.onOpen).toHaveBeenLastCalledWith(expect.objectContaining({ target: reading }));
  fireEvent.click(current().getByRole("button", { name: "只计词缀？" }));
  expect(view.onLocate).toHaveBeenCalledWith("a", undefined);
  expect(originals).not.toHaveBeenCalled();
});

it("filters by a question, keeps a removed reading and distinguishes its remaining uses", async () => {
  const { view, history } = fixture();
  const { result } = renderHook(() => useHistoryWindow("r"));
  act(() => result.current.openQuestion("a"));
  expect(result.current.isOpen).toBe(true);
  const target = { kind: "code" as const, id: "run", artifact_name: "表.csv", row_indices: [3] };
  const edition = { kind: "inquiry" as const, id: "a", version: "4" };
  history.mockResolvedValue({ total: 1, turns: [{
    id: "a:4", at, notes: [{
      id: "a:4", kind: "organization", question_id: "a", text: "只计词缀？", edition,
      links: [{ removed: true, title: "表.csv", purpose: "检验例外", role: "challenge", target,
        current_uses: [{ question_id: "b", analysis_id: "work", purpose: "总体计算", role: "support" }],
      }],
    }],
  }] });
  render(<ResearchHistoryView {...view} reader={result.current.reader} />);
  await screen.findByLabelText("研究工作详情");
  expect(history.mock.lastCall?.[1]?.question_id).toEqual("a");
  expect(current().getByText("解除反例关联")).toBeTruthy();
  fireEvent.click(current().getByRole("button", { name: /表.csv/ }));
  expect(view.onOpen).toHaveBeenCalledWith(expect.objectContaining({ target }));
  fireEvent.click(current().getByRole("button", { name: "总体如何？" }));
  expect(view.onLocate).toHaveBeenCalledWith("b", "work");
  fireEvent.click(current().getByRole("button", { name: /查看当时的问题/ }));
  expect(view.onOpenFinding).toHaveBeenCalledWith({ kind: "evidence", target: edition });
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "检验例外" } });
  fireEvent.click(screen.getByRole("button", { name: "查找" }));
  await waitFor(() => expect(history.mock.lastCall?.[1]).toMatchObject({ query: "检验例外", question_id: "a" }));
  fireEvent.click(screen.getByRole("button", { name: "全部问题" }));
  await waitFor(() => expect(history.mock.lastCall?.[1]?.question_id).toBeUndefined());
  expect(history.mock.lastCall?.[1]?.query).toBe("检验例外");
});

it("keeps the study-wide search and source separate from question visits and Back", () => {
  const { result } = renderHook(() => useHistoryWindow("r"));
  const selection = { source: { kind: "message", id: "1" } } as const;
  const place = { filter: { query: "语序", after: "", before: "" }, count: 40, list: 82, turn: turn.id };
  act(() => result.current.open());
  act(() => result.current.select(selection));
  result.current.reader.capture = () => place;
  act(() => result.current.close());
  result.current.reader.capture = undefined;
  act(() => result.current.openQuestion("a"));
  const questionPlace = result.current.reader.place;
  expect(result.current.selection).toEqual({});
  act(() => result.current.close());
  act(() => result.current.open());
  expect(result.current.reader.place).toEqual(place);
  expect(result.current.selection).toEqual(selection);
  act(() => result.current.close());
  act(() => result.current.restore({ detail: false, selection: {}, place: questionPlace }));
  expect(result.current.reader.place?.filter?.questionId).toBe("a");
  act(() => result.current.close());
  act(() => result.current.open());
  expect(result.current.reader.place).toEqual(place);
});

it("opens all records after a first question visit, even when closed before loading", () => {
  const { result } = renderHook(() => useHistoryWindow("r"));
  act(() => result.current.openQuestion("a"));
  act(() => result.current.close());
  act(() => result.current.open());
  expect(result.current.reader.place).toBeUndefined();
  expect(result.current.selection).toEqual({});
});

it("commits All questions before its response arrives and ignores that response after reopening", async () => {
  const { view, history } = fixture();
  function Window() {
    const records = useHistoryWindow("r");
    return records.isOpen ? <>
      <button onClick={records.close}>关闭记录</button>
      <ResearchHistoryView {...view} reader={records.reader} selection={records.selection} onSelect={records.select} />
    </> : <>
      <button onClick={() => records.openQuestion("a")}>查看本题经过</button>
      <button onClick={records.open}>研究记录</button>
    </>;
  }
  render(<Window />);
  const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
  click("查看本题经过");
  await screen.findByLabelText("本轮讨论");
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "语序" } });
  click("查找");
  await screen.findByLabelText("本轮讨论");
  let finish!: () => void;
  history.mockImplementationOnce(() => new Promise(resolve => {
    finish = () => resolve({ total: 0, turns: [] });
  }));
  click("全部问题");
  click("关闭记录");
  click("研究记录");
  await screen.findByLabelText("本轮讨论");
  expect(history.mock.lastCall?.[1]?.question_id).toBeUndefined();
  expect(history.mock.lastCall?.[1]?.query).toBe("语序");
  await act(async () => finish());
  expect(screen.getByLabelText("本轮讨论")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "全部问题" })).toBeNull();
});

it("locates a cited earlier answer across pages, independently of the last answer", async () => {
  const { view, history, originals } = fixture();
  history.mockResolvedValueOnce({
    total: 2, next_offset: 1, turns: [{ id: "new", at, sources: [message("8", "message")] }],
  }).mockResolvedValueOnce({
    total: 2,
    turns: [{ ...turn, sources: [message("1","message"), message("3","result"), message("4","result")] }],
  });
  render(<ResearchHistoryView {...view} reader={{place:{message:"3",count:0,list:0}}}/>);
  await screen.findByLabelText("本轮讨论");
  await waitFor(() => expect(document.activeElement?.getAttribute("data-turn-item")).toBe("message:3"));
  expect(history.mock.calls[1][1]?.offset).toBe(1);
  expect(originals.mock.calls.map(c=>c[2])).not.toContain("8");
  expect(document.activeElement?.closest("details")?.open).toBe(true);
});
it("reports a missing message instead of showing an unrelated turn",async()=>{
  const { view, originals } = fixture();
  render(<ResearchHistoryView {...view} reader={{place:{message:"5",count:0,list:0}}}/>);
  await screen.findByText(/未能在研究记录中定位这条原话/);
  expect(screen.queryByLabelText("本轮讨论")).toBeNull();
  expect(originals).not.toHaveBeenCalled();
});
it("keeps incomplete delivery visible while the earlier reply and its runs stay accessible", async () => {
  const {view,history,originals}=fixture();
  history.mockResolvedValue({total:1,turns:[{
    id:"one",at,sources:[
      message("1","message"),message("3","result"),message("4","result"),
      {ref:{kind:"code",id:"ok"},title:"第一张表",status:"succeeded",read:"/a"},
      {ref:{kind:"code",id:"ko"},title:"第二张表",status:"failed",read:"/b"}
    ],outcome:{status:"partial",reply_id:"4",outstanding:["比较两轮的计数"]},
  }]});
  render(<ResearchHistoryView {...view} />);
  await screen.findByLabelText("本轮讨论");
  const notice=current().getByText("部分交付").closest('[role="status"]')!;
  expect(notice.textContent).toContain("部分交付");
  expect(notice.textContent).toContain("比较两轮的计数");
  expect(notice.closest("details")).toBeNull();
  await current().findByText("强调");
  expect(originals.mock.calls.map(c=>c[2])).toEqual(["1","4"]);
  const log=current().getByText("2 次运行记录").closest("details")!;
  expect(log.open).toBe(false);
  fireEvent.click(current().getByText("此前的答复"));
  await waitFor(()=>expect(originals.mock.calls.map(c=>c[2])).toEqual(["1","4","3"]));
  fireEvent.click(log.querySelector("summary")!);
  expect(log.open).toBe(true);
  expect(log.textContent).toContain("未完成");
});

it("links by saved analysis, and identifies the cited picture by run plus artifact", () => {
  const {view}=fixture();
  const make=(id:string, analysis:string, cited=false): HistorySource=>({
    ref:{kind:"code",id},title:"同名分析",status:"succeeded",read:"/"+id,
    details:{analysis_id:analysis,cited_artifacts:cited?["same.view.json"]:[]},
  });
  const first:HistoryTurn={id:"first",sources:[make("old","x")]};
  const other:HistoryTurn={id:"other",sources:[make("other","y")]};
  const last:HistoryTurn={id:"last",sources:[make("run","x",true),make("retry","x")]};
  const ordered=[last,other,first];
  expect(adjacentAnalysis({...last},ordered)).toMatchObject({previous:first});
  expect(adjacentAnalysis(first,ordered)).toMatchObject({next:last});
  expect(adjacentAnalysis(other,ordered).previous).toBeUndefined();
  const catalog={...view.catalog!,items:["run","retry"].map(id=>({
    target:{kind:"code" as const,id,artifact_name:"same.view.json"},
    title:"同名结果",artifact_category:"figure" as const,activity_ids:[],
  }))};
  expect(turnEvidence(last,catalog).primary?.figure.run_id).toBe("run");
  const unmarked=turnEvidence({...last,sources:[make("run","x"),make("retry","x")]},catalog);
  expect(unmarked.primary).toBeUndefined();
  expect(unmarked.alternatives.map(x=>x.figure.run_id)).toEqual(["run","retry"]);
});

it("opens a whole turn, keeps the literal question, and continues from the exact chosen reply", async () => {
  const { view, originals } = fixture();
  render(<ResearchHistoryView {...view} />);
  await screen.findByLabelText("按时间阅读研究记录");
  await screen.findByLabelText("本轮讨论");
  expect(screen.queryByText("研究脉络")).toBeNull();
  expect(screen.queryByText("活动与成果")).toBeNull();
  expect((await current().findByText("**我的原话**")).tagName).toBe("P");
  expect((await current().findByText("强调")).tagName).toBe("STRONG");
  expect(originals.mock.calls.map((c) => c[2])).toEqual(["1", "3"]);
  const basis = current().getByText("本轮依据").closest("details")!;
  expect(basis.open).toBe(false);
  expect(basis.contains(current().getByLabelText("助手原回复"))).toBe(false);
  expect(basis.querySelector("summary")?.textContent).toContain("有判断已不再采用");
  fireEvent.click(current().getByText("本轮依据"));
  expect(basis.open).toBe(true);
  expect(originals).toHaveBeenCalledTimes(2);
  expect(current().getByText(/先前的分类/)).toBeTruthy();
  expect(current().getByText("已不再采用")).toBeTruthy();
  expect(current().getByText("仍作依据")).toBeTruthy();
  fireEvent.click(
    within(current().getByLabelText("助手原回复")).getByRole("button", { name: "引用这句话" }),
  );
  expect(view.onDiscuss).toHaveBeenCalledWith(
    { kind: "activity", source: { kind: "message", id: "3" } }, expect.stringMatching(/^助手原话/),
  );
  expect(view.onContinue).not.toHaveBeenCalled();
  fireEvent.click(within(current().getByLabelText("助手原回复")).getByRole("button", { name: "接着这轮问" }));
  expect(view.onContinue).toHaveBeenCalledExactlyOnceWith("task", 3);
  expect(view.onDiscuss).toHaveBeenCalledOnce();
  fireEvent.click(current().getByText("过程说明"));
  await current().findByText("过程要点");
  expect(originals).toHaveBeenCalledTimes(3);
});
it("keeps the same hypothesis visibly untested in its current use and withdrawn for the other question", async () => {
  const { view } = fixture();
  view.catalog!.inquiry!.findings = [{
    id: "f", title: "假设", statement: "两组比例不同。", judgment_kind: "hypothesis",
    positions: [], analysis_ids: [], cited_analysis_ids: [], cited_records: [], readings: [],
  }];
  render(<ResearchHistoryView {...view} />);
  await screen.findByLabelText("本轮讨论");
  expect(current().getByText("假设待检验")).toBeTruthy();
  expect(current().getByText("已不再采用")).toBeTruthy();
  expect(current().queryByText("仍作依据")).toBeNull();
});
it("only flags the affected question and reveals matching reasons without loading process messages", async () => {
  const { view, history, originals } = fixture();
  const notes = [
    turn.notes![0],
    { ...turn.notes![1], scopes: [
      { question_id: "a", status: "current" as const },
      { question_id: "b", status: "pending" as const, reason: "需核对另一问题的范围。" },
    ] },
  ];
  const local = { ...turn, notes, later: [] };
  expect(turnParts(local).alert).toBe(false);
  expect(turnParts({ ...local, notes: [{ ...notes[1], question_id: "b" }] }).pending).toBe(true);
  history.mockResolvedValue({ total: 1, turns: [local] });
  render(<ResearchHistoryView {...view} />);
  await screen.findByLabelText("本轮讨论");
  expect(current().getByText("本轮依据").closest("details")?.open).toBe(false);
  expect(current().queryByText("有判断待复核")).toBeNull();
  history.mockResolvedValue({ total: 1, turns: [{ ...local, matches: ["why"] }] });
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "同一语系" } });
  fireEvent.submit(screen.getByRole("search"));
  await waitFor(() => expect(current().getByText("本轮依据").closest("details")?.open).toBe(true));
  expect(current().getByText("比较同一语系内的差异。")).toBeTruthy();
  expect(originals.mock.calls.map(c => c[2])).not.toContain("2");
});

it("keeps an unreadable original visible in the summary after retaining the judgment", async () => {
  const { view, history } = fixture();
  const retained = {
    ...turn.notes![1], kind: "retain" as const,
    scopes: [
      { question_id: "a", status: "pending" as const, reason: "原件暂时无法读取。" },
      { question_id: "b", status: "current" as const },
    ],
  };
  const local = { ...turn, notes: [retained], later: [] };
  expect(turnParts({ ...local, notes: [{ ...retained, question_id: "b" }] }).alert).toBe(false);
  history.mockResolvedValue({ total: 1, turns: [local] });
  render(<ResearchHistoryView {...view} />);
  await screen.findByLabelText("本轮讨论");
  const summary = current().getByText("本轮依据");
  expect(summary.textContent).toContain("复核后保留、有判断待复核");
  fireEvent.click(summary);
  expect(current().getByText("原件暂时无法读取。")).toBeTruthy();
});

it("keeps a common wording once, and reveals the actual earlier wording in a search", async () => {
  const { view, history } = fixture();
  const notes: NonNullable<HistoryTurn["notes"]> = [
    {
      kind: "clarify", id: "n", question_id: "a", text: "只计词缀？",
      previous: "是否计入附着词？", reason: "两者分开统计。",
    },
    ...["一", "二"].map((text) => ({
      kind: "apply" as const, id: text, text, question_id: "a", question_at_time: "只计词缀？",
      scopes: [{ question_id: "a", status: "current" as const }],
    })),
  ];
  const corrected = { ...turn, later: [], notes, matches: ["n"] };
  history.mockResolvedValue({ total: 1, turns: [corrected] });
  render(<ResearchHistoryView {...view} />);
  await screen.findByLabelText("本轮讨论");
  const basis = current().getByText("本轮依据").closest("details")!;
  fireEvent.click(basis.querySelector("summary")!);
  expect(basis.querySelectorAll(".turn-shared-subject")).toHaveLength(1);
  expect(basis.querySelectorAll(".turn-note .turn-subject")).toHaveLength(0);
  expect(current().getAllByText("仍作依据")).toHaveLength(2);
  expect(matchTitle(corrected, "附着词")?.text).toContain("附着词");
  expect(matchTitle(corrected, "分开")?.text).toContain("分开");
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "附着词" } });
  fireEvent.submit(screen.getByRole("search"));
  await waitFor(() => {
    const prior = current().getByText(/是否计入附着词/);
    expect(prior.closest("details")?.open).toBe(true);
    expect(prior.closest(".turn-basis")?.hasAttribute("open")).toBe(true);
  });
});

it("opens the original product and shared analysis under the chosen question without implicit redirection", async () => {
  const { view } = fixture();
  render(<ResearchHistoryView {...view} />);
  await screen.findByLabelText("本轮讨论");
  fireEvent.click(current().getByRole("button", { name: "成分顺序" }));
  expect(view.onOpen).toHaveBeenCalledWith(
    expect.objectContaining({ target: { kind: "code", id: "run", artifact_name: "native.json" } }),
  );
  expect(current().getByText("第 2 版")).toBeTruthy();
  fireEvent.click(current().getByRole("button", { name: "语序报告" }));
  expect(view.onOpen).toHaveBeenCalledWith(
    expect.objectContaining({
      target: { kind: "report", id: "delivered" },
      edition: { work_id: "word-order", number: 2 },
    }),
  );
  fireEvent.click(current().getByText("定位分析"));
  expect(view.onLocate).not.toHaveBeenCalled();
  const places = screen.getByText("定位分析").parentElement!;
  fireEvent.click(within(places).getByText("总体如何？"));
  expect(view.onLocate).toHaveBeenCalledWith("b", "work");
  fireEvent.click(current().getByText("在研究图中查看"));
  expect(view.onLocate).toHaveBeenLastCalledWith("a", undefined);
});
it("returns from an empty search to the full record and leaves keyboard focus in the search field", async () => {
  const { view, history } = fixture();
  render(<ResearchHistoryView {...view} />);
  await screen.findByLabelText("本轮讨论");
  history.mockResolvedValueOnce({ turns: [], total: 0 });
  const search = screen.getByRole("searchbox");
  fireEvent.change(search, { target: { value: "无此项" } });
  fireEvent.submit(screen.getByRole("search"));
  fireEvent.click(await screen.findByRole("button", { name: "查看全部记录" }));
  await screen.findByLabelText("本轮讨论");
  expect(search).toHaveProperty("value", "");
  expect(document.activeElement).toBe(search);
  expect(history).toHaveBeenLastCalledWith("r", expect.objectContaining({ query: undefined }), expect.any(AbortSignal));
});
it("searches by dates and keyword, opens the matched process note, and appends complete older turns", async () => {
  const { view, history } = fixture();
  render(<ResearchHistoryView {...view} />);
  await screen.findByLabelText("本轮讨论");
  history
    .mockResolvedValueOnce({ turns: [{ ...turn, matches: ["message:2"] }], total: 2, next_offset: 1 })
    .mockResolvedValueOnce({
      turns: [{ id: "old", notes: [{ kind: "clarify", actor: "user", id: "fix", text: "另一条原话" }] }],
      total: 2,
    });
  fireEvent.click(screen.getByText("日期"));
  fireEvent.change(screen.getByLabelText("开始日期"), { target: { value: "2026-12-12" } });
  fireEvent.change(screen.getByLabelText("结束日期"), { target: { value: "2026-12-13" } });
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "过程" } });
  fireEvent.click(screen.getByText("应用日期"));
  await screen.findByText("过程要点");
  const args = { ...historyDateBounds("2026-12-12", "2026-12-13"), query: "过程" };
  expect(history).toHaveBeenLastCalledWith("r", expect.objectContaining(args), expect.any(AbortSignal));
  fireEvent.click(screen.getByText("查看更早的记录"));
  const correction = await screen.findByRole("button", { name: /专家纠正/ });
  expect(history).toHaveBeenLastCalledWith("r", { ...args, offset: 1 }, expect.any(AbortSignal));
  expect(current().getByText("过程要点")).toBeTruthy();
  fireEvent.click(correction);
  expect(current().getByText("另一条原话")).toBeTruthy();
});
it("keeps revisions, expert corrections and replacements distinct from the unaffected question", async () => {
  const { view, history } = fixture();
  const old = turn.notes![1];
  expect(turnParts({ id: "b", notes: [{ ...old, question_id: "b" }] }).alert).toBeFalsy();
  expect(turnParts({ id: "a", notes: [old] }).alert).toBeTruthy();
  const from = { kind: "code" as const, id: "a", artifact_name: "raw.csv", row_indices: [6] };
  const to = { ...from, row_indices: [7] };
  history.mockResolvedValue({
    total: 2,
    turns: [
      {
        id: "edit",
        notes: [
          {
            id: "event",
            kind: "correct_fact",
            actor: "user",
            basis: from,
            replacement: to,
            text: "修正一行",
          },
        ],
      },
      { id: "revision", notes: [{ id: "later", kind: "revise", text: "限制结论", previous: "初步结论" }] },
    ],
  });
  render(<ResearchHistoryView {...view} />);
  await screen.findByLabelText("研究工作详情");
  fireEvent.click(current().getByText("查看原始记录"));
  fireEvent.click(current().getByText("查看纠正后的记录"));
  expect(view.onOpenFinding).toHaveBeenNthCalledWith(1, { kind: "evidence", target: from });
  expect(view.onOpenFinding).toHaveBeenNthCalledWith(2, { kind: "evidence", target: to });
  fireEvent.click(screen.getByRole("button", { name: /修订判断/ }));
  expect(current().getByText(/初步结论/)).toBeTruthy();
  expect(current().getByText("限制结论")).toBeTruthy();
});
it("jumps to the clarification in its actual turn and offers only the view saved with that turn", async () => {
  const { view, history } = fixture();
  const target = {
    kind: "visualization" as const,
    id: "same",
    visualization_reading: {
      kind: "visualization" as const,
      visualization_id: "same",
      reading: "map" as const,
      object_keys: ["member"],
    },
  };
  view.catalog!.items.push({
    activity_ids: [],
    title: "另一轮的谱系",
    target: { ...target, visualization_reading: { ...target.visualization_reading, reading: "phylogeny" } },
  });
  history.mockResolvedValue({
    total: 2,
    turns: [
      turn,
      {
        id: "second",
        notes: turn.later,
        views: [{ label: "原地图", target }],
        sources: [{ ref: { kind: "visualization", id: "same" }, title: "样本", read: "/sample" }],
      },
    ],
  });
  render(<ResearchHistoryView {...view} />);
  fireEvent.click(await screen.findByText("回看这轮讨论"));
  expect(current().queryByText("另一轮的谱系")).toBeNull();
  fireEvent.click(current().getByRole("button", { name: "原地图" }));
  expect(view.onOpen).toHaveBeenCalledWith(expect.objectContaining({ target }));
});
it("prevents a slower, earlier search from reviving a withdrawn or unrelated turn", async () => {
  const { view, history } = fixture();
  history.mockImplementationOnce(() => new Promise(() => {}));
  render(<ResearchHistoryView {...view} />);
  await waitFor(() => expect(history).toHaveBeenCalledOnce());
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "新问题" } });
  fireEvent.submit(screen.getByRole("search"));
  await screen.findByLabelText("本轮讨论");
  expect(history.mock.calls[0][2]?.aborted).toBe(true);
});

it.each(["replacement", turn.id])(
  "clears a displaced message when the refreshed turn is %s",
  async (id) => {
    const { view, history } = fixture();
    const ui = render(<ResearchHistoryView {...view} />);
    await screen.findByLabelText("本轮讨论");
    fireEvent.click(within(screen.getByLabelText("研究时间索引")).getByRole("button"));
    const selection = { source: turn.sources![0].ref };
    expect(view.onSelect).toHaveBeenLastCalledWith(expect.objectContaining(selection));
    history.mockResolvedValue({
      total: 1,
      turns: [{ ...turn, id, sources: [message("4", "message")] }],
    });
    ui.rerender(<ResearchHistoryView {...view} selection={selection} version="2" />);
    await waitFor(() => expect(view.onSelect).toHaveBeenLastCalledWith({}));
  },
);

it("keeps the original discussion and its scroll position until the reader requests a new turn", async () => {
  const { view, history } = fixture();
  const page = render(<ResearchHistoryView {...view} />);
  const article = await screen.findByLabelText("本轮讨论");
  await current().findByText("强调");
  article.scrollTop = 260;
  history.mockResolvedValue({
    total: 2,
    turns: [
      { id: "extra", at, notes: [{ kind: "reason", id: "other", text: "改用另一种分组。" }], sources: [] },
      turn,
    ],
  });
  page.rerender(<ResearchHistoryView {...view} version="2" replyKey="fresh" />);
  const notice = await screen.findByRole("button", { name: /1 条记录有更新/ });
  expect(screen.getByLabelText("本轮讨论")).toBe(article);
  expect(article.scrollTop).toBe(260);
  fireEvent.click(notice);
  expect(screen.getByLabelText("研究工作详情")).not.toBe(article);
  expect(screen.queryByRole("button", { name: /条记录有更新/ })).toBeNull();
});

it("keeps the last selected turn when a new head displaces it beyond the page boundary", async () => {
  const { view, history } = fixture();
  const page = render(<ResearchHistoryView {...view} />);
  const article = await screen.findByLabelText("本轮讨论");
  history
    .mockResolvedValueOnce({ total: 2, turns: [{ id: "extra", at, sources: [] }], next_offset: 1 })
    .mockResolvedValueOnce({ total: 2, turns: [turn] });
  page.rerender(<ResearchHistoryView {...view} version="2" />);
  await screen.findByRole("button", { name: /1 条记录有更新/ });
  expect(history.mock.calls.at(-1)?.[1]).toMatchObject({ offset: 1, limit: 1 });
  expect(screen.getByLabelText("本轮讨论")).toBe(article);
});

it("notices an additional answer in an existing turn only once", async () => {
  const { view, history } = fixture();
  const page = render(<ResearchHistoryView {...view} />);
  await screen.findByLabelText("本轮讨论");
  history.mockResolvedValue({
    total: 1,
    turns: [{ ...turn, sources: [...(turn.sources ?? []), message("12", "result")] }],
  });
  page.rerender(<ResearchHistoryView {...view} version="2" />);
  fireEvent.click(await screen.findByRole("button", { name: /1 条记录有更新/ }));
  page.rerender(<ResearchHistoryView {...view} version="3" />);
  await waitFor(() => expect(history).toHaveBeenCalledTimes(3));
  expect(screen.queryByRole("button", { name: /条记录有更新/ })).toBeNull();
});

HTMLDialogElement.prototype.showModal = function () { this.open = true; };
HTMLDialogElement.prototype.close = function () { this.open = false; };

const cited = { id: "dplace:EA043", sha256: "a".repeat(64) };
const currentCard = { ...cited, sha256: "b".repeat(64) };
function edition(version: string, label: string) {
  return {
    measurement: {
      id: cited.id, name: "继嗣类型", definition: "按继嗣原则分类",
      observation_unit: "society", object_kind: "society",
      value_domain: { categories: [{ code: 1, label }] },
      bindings: [{
        source: { source: "dplace", version }, table: "observations",
        object_fields: ["id"], object_table: "societies", object_key_fields: ["id"], value_path: ["code"],
      }],
    },
    measurement_ref: { id: cited.id, digest: version.repeat(64) },
    interpretations: [], interpretation_refs: [],
  };
}

it.each([true, false])("compares a message attachment by its cited card in history (inline %s)", async inline => {
  const request = { kind: "variable", measurement: cited };
  vi.spyOn(workspaceApi, "historySource").mockResolvedValue({
    kind: "message", data: { role: "user", text: "原先的提问", references: [
      { kind: "variable", request, value: currentCard },
    ] },
  });
  const lookup = vi.spyOn(workspaceApi, "variableDefinition").mockResolvedValue({
    status: "changed", original: edition("1", "原类别"), current: edition("2", "新类别"), current_measurement: currentCard,
  });
  render(<OriginalContent inline={inline} research="r" version="v" source={{ kind: "message", id: "3" }} />);
  fireEvent.click(await screen.findByText("查看当时引用的研究对象（1）"));
  const open = await screen.findByRole("button", { name: "查看变量定义" });
  expect(lookup).not.toHaveBeenCalled();
  fireEvent.click(open);
  await screen.findByText(/变量定义已变更/);
  expect(lookup).toHaveBeenCalledExactlyOnceWith("r", { measurement: cited }, expect.any(AbortSignal));
  const dialog = within(screen.getByRole("dialog"));
  expect(within(dialog.getByRole("region", { name: "引用时的定义" })).getByText("原类别")).toBeTruthy();
  expect(within(dialog.getByRole("region", { name: "现库定义" })).getByText("新类别")).toBeTruthy();
  fireEvent.click(dialog.getByRole("button", { name: "关闭窗口" }));
  expect(screen.getByText("原先的提问")).toBeTruthy();
});

it("keeps the material adoption and definition together when reading a newer equivalent edition", async () => {
  const adoption = { id: "saved", digest: "d".repeat(64) };
  const original = edition("1", "原类别");
  vi.spyOn(workspaceApi, "historySource").mockResolvedValue({
    kind: "message", data: { role: "user", text: "当时的材料", references: [{
      kind: "material", request: {kind: "material", material_id: adoption.id},
      value: { id: adoption.id, name: "引用的材料", measurement: cited, adoption, scope: {kind: "society"} },
      measurement_reading: { measurement: original.measurement_ref },
    }] },
  });
  const lookup = vi.spyOn(workspaceApi, "variableDefinition")
    .mockRejectedValueOnce(new Error("暂时离线"))
    .mockResolvedValue({ status: "equivalent", original, current: edition("2", "原类别"), current_measurement: currentCard });
  const open = vi.fn();
  const currentVariable = vi.fn(() => open);
  render(<ReplyReading.Provider value={{research:"r", tasks:[], openTarget:vi.fn(), openTable:vi.fn(), currentVariable}}>
    <OriginalContent inline research="r" version="v" source={{ kind: "message", id: "5" }} />
  </ReplyReading.Provider>);
  fireEvent.click(await screen.findByText("查看当时引用的研究对象（1）"));
  fireEvent.click(await screen.findByRole("button", { name: "查看变量定义" }));
  fireEvent.click(await screen.findByRole("button", { name: "重试读取" }));
  await screen.findByText(/已核对两版定义一致/);
  expect(lookup).toHaveBeenLastCalledWith("r", {
    measurement: cited, adoption, definition: original.measurement_ref,
  }, expect.any(AbortSignal));
  expect(screen.getByText("D-PLACE 1")).toBeTruthy();
  expect(screen.getByText("D-PLACE 2")).toBeTruthy();
  expect(screen.getAllByText("原类别")).toHaveLength(2);
  expect(currentVariable).toHaveBeenCalledWith(currentCard);
  expect(open).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "打开现库变量卡" }));
  expect(open).toHaveBeenCalledOnce();
  expect(screen.queryByRole("dialog")).toBeNull();
});
