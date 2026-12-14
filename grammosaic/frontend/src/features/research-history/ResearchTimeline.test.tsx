// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { workspaceApi, type HistorySource, type HistoryTurn } from "../../shared/api/workspace";
import { ResearchHistoryView, type HistoryViewProps } from "./ResearchHistoryView";
import { historyDateBounds } from "./researchHistoryProjection";
import { turnParts } from "./turnReading";
import type { Branch } from "./inquiryLayout";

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
const turn: HistoryTurn = {
  id: "message:1",
  at,
  question_ids: ["a"],
  sources: [
    message("1", "message"),
    message("2", "model_completed"),
    message("3", "result"),
    { ref: { kind: "code", id: "run" }, title: "语序比较", details: { analysis_id: "work" }, read: "/run" },
    { ref: { kind: "report", id: "delivered" }, title: "语序报告", read: "/report" },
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
    onDiscuss: vi.fn(),
    onOpen: vi.fn(),
    onLocate: vi.fn(),
    onOpenFinding: vi.fn(),
    catalog: {
      activities: [],
      analyses: [],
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
const current = () => within(screen.getByLabelText("本轮讨论"));
it("opens a whole turn, keeps the literal question, and continues from the exact chosen reply", async () => {
  const { view, originals } = fixture();
  render(<ResearchHistoryView {...view} />);
  await screen.findByLabelText("按讨论轮次阅读");
  await screen.findByLabelText("本轮讨论");
  expect(screen.queryByText("研究脉络")).toBeNull();
  expect(screen.queryByText("活动与成果")).toBeNull();
  expect((await current().findByText("**我的原话**")).tagName).toBe("P");
  expect((await current().findByText("强调")).tagName).toBe("STRONG");
  expect(originals.mock.calls.map((c) => c[2])).toEqual(["1", "3"]);
  expect(current().getByText(/先前的分类/)).toBeTruthy();
  expect(current().getByText("已不再采用")).toBeTruthy();
  expect(current().getByText("仍作依据")).toBeTruthy();
  fireEvent.click(
    within(current().getByLabelText("助手原回复")).getByRole("button", { name: "从这里继续讨论" }),
  );
  expect(view.onDiscuss).toHaveBeenCalledWith(
    { kind: "activity", source: { kind: "message", id: "3" }, activity_id: null },
    expect.stringContaining("助手原回复"),
  );
  fireEvent.click(current().getByText("过程说明"));
  await current().findByText("过程要点");
  expect(originals).toHaveBeenCalledTimes(3);
});
it("opens the original product and shared analysis under the chosen question without implicit redirection", async () => {
  const { view } = fixture();
  render(<ResearchHistoryView {...view} />);
  await screen.findByLabelText("本轮讨论");
  fireEvent.click(current().getByRole("button", { name: "成分顺序" }));
  expect(view.onOpen).toHaveBeenCalledWith(
    expect.objectContaining({ target: { kind: "code", id: "run", artifact_name: "native.json" } }),
  );
  fireEvent.click(current().getByRole("button", { name: "语序报告" }));
  expect(view.onOpen).toHaveBeenCalledWith(
    expect.objectContaining({ target: { kind: "report", id: "delivered" } }),
  );
  fireEvent.click(current().getByText("定位分析"));
  expect(view.onLocate).not.toHaveBeenCalled();
  const places = screen.getByText("定位分析").parentElement!;
  fireEvent.click(within(places).getByText("总体如何？"));
  expect(view.onLocate).toHaveBeenCalledWith("b", "work");
  fireEvent.click(current().getByText("在研究图中查看"));
  expect(view.onLocate).toHaveBeenLastCalledWith("a", undefined);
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
  await screen.findByLabelText("本轮讨论");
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
    fireEvent.click(within(screen.getByLabelText("讨论时间索引")).getByRole("button"));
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
  const notice = await screen.findByRole("button", { name: /1 轮讨论有更新/ });
  expect(screen.getByLabelText("本轮讨论")).toBe(article);
  expect(article.scrollTop).toBe(260);
  fireEvent.click(notice);
  expect(screen.getByLabelText("本轮讨论")).not.toBe(article);
  expect(screen.queryByRole("button", { name: /轮讨论有更新/ })).toBeNull();
});

it("keeps the last selected turn when a new head displaces it beyond the page boundary", async () => {
  const { view, history } = fixture();
  const page = render(<ResearchHistoryView {...view} />);
  const article = await screen.findByLabelText("本轮讨论");
  history
    .mockResolvedValueOnce({ total: 2, turns: [{ id: "extra", at, sources: [] }], next_offset: 1 })
    .mockResolvedValueOnce({ total: 2, turns: [turn] });
  page.rerender(<ResearchHistoryView {...view} version="2" />);
  await screen.findByRole("button", { name: /1 轮讨论有更新/ });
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
  fireEvent.click(await screen.findByRole("button", { name: /1 轮讨论有更新/ }));
  page.rerender(<ResearchHistoryView {...view} version="3" />);
  await waitFor(() => expect(history).toHaveBeenCalledTimes(3));
  expect(screen.queryByRole("button", { name: /轮讨论有更新/ })).toBeNull();
});
