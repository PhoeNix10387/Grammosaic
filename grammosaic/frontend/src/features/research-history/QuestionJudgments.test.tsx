// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as api from "../../shared/api/client";
import { QuestionJudgments } from "./QuestionJudgments";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const first = {
  record_id: "old",
  question_id: "q1",
  status: "pending",
  title: "先前范围",
  statement: "原样本共 24 种语言。",
  decision_id: "use-1",
  scope_basis: "current",
  causes: [
    { id: "condition", reason: "只用直接配对。", kind: "condition" },
    { id: "challenge", reason: "资料年代有差异。", kind: "objection" },
  ],
  evidence: [
    {
      kind: "code",
      id: "source",
      artifact_name: "members.csv",
      row_indices: [2, 4],
    },
  ],
};
const current = {
  ...first,
  record_id: "new",
  statement: "收窄后为 14 种语言。",
  decision_id: "use-2",
  status: "current",
  causes: [],
  qualification: "其中 3 种失去了对照。",
  evidence: [{ ...first.evidence[0], row_indices: [4] }],
};
const view = { answers: [first], question: "总体", has_judgment_changes: true };
const origin = { actor: "user" };
const events = [
  {
    id: "use-1",
    decision: { kind: "apply", record_id: "old" },
    origin,
    reason: "原条件下比较。",
    created_at: "2026-12-13T01:10:00Z",
  },
  {
    id: "condition",
    decision: {
      kind: "adopt",
      condition: "只用直接配对。",
      basis: current.evidence[0],
    },
    origin,
    reason: "排除近邻代替。",
    created_at: "2026-12-13T01:12:00Z",
  },
  {
    id: "use-2",
    decision: {
      kind: "revise",
      record_id: "old",
      resulting_record_id: "new",
      addressed: ["condition"],
    },
    origin,
    reason: "组合减少。",
    created_at: "2026-12-13T01:16:00Z",
  },
];
const full = {
  ...view,
  changes: events,
  answers: [{ ...first, status: "history" }, current],
  transitions: [
    { change_id: "use-1", after: { kind: "record", id: "old" } },
    { change_id: "condition", after: current.evidence[0] },
    {
      change_id: "use-2",
      before: { kind: "record", id: "old" },
      after: { kind: "record", id: "new" },
    },
  ],
};

it("opens the record chosen on the graph, keeping other answers and their review status discoverable", async () => {
  vi.spyOn(api, "request").mockResolvedValueOnce({
    ...view,
    answers: [first, { ...current, evidence: [
      { kind: "code", id: "run" },
      { kind: "code", id: "run", artifact_name: "chart.view.json" },
      { kind: "measurement", id: "measure" },
    ] }],
  });
  const { container } = render(<QuestionJudgments question="q1" research="study" record="new" />);
  await screen.findByText(current.statement);
  expect(container.querySelector(".judgment-statement")?.textContent).toContain(current.statement);
  expect(screen.getByText(/代码运行/)).toBeTruthy();
  expect(screen.getByText(/图表依据/)).toBeTruthy();
  expect(screen.getByText(/测量定义/)).toBeTruthy();
  const rest = screen.getByText("1 条需复核").closest("details")!;
  expect(rest.open).toBe(false);
  expect(rest.textContent).toContain(first.statement);
  fireEvent.click(rest.querySelector("summary")!);
  expect(rest.open).toBe(true);
});

it("never substitutes a different answer when the selected record has left this question", async () => {
  vi.spyOn(api, "request").mockResolvedValueOnce({ ...view, answers: [current] });
  render(<QuestionJudgments question="q1" research="study" record="old" />);
  expect(await screen.findByText(/当前判断中找不到所选记录/)).toBeTruthy();
  expect(screen.getByText(current.statement).closest("details")?.open).toBe(false);
});

it("shows why the observation is used for the current question", async () => {
  vi.spyOn(api, "request").mockResolvedValueOnce({
    ...view,
    answers: [{ ...current, decision: "apply", reason: "仅用于对照。" }],
  });
  render(<QuestionJudgments question="q1" research="study" onSaved={vi.fn()} />);
  expect(await screen.findByText(/用于本题的理由.*仅用于对照/)).toBeTruthy();
});

it("can inspect an objection to an earlier version without changing this question's standing", async () => {
  vi.spyOn(api, "request").mockResolvedValueOnce({
    ...view,
    answers: [{ ...current, record_objections: [{
      record_id: "concern", summary: "两种编码可能转引同一例句。",
      challenges_record_ids: ["old"], origin,
    }] }],
  });
  render(<QuestionJudgments question="q1" research="study" />);
  const summary = await screen.findByText(/原判断中的未决异议/);
  expect(summary.closest("details")?.open).toBe(false);
  fireEvent.click(summary);
  expect(screen.getByText(/针对早期版本/)).toBeTruthy();
  expect(screen.getByText("查看异议原文")).toBeTruthy();
  expect(screen.getByText("两种编码可能转引同一例句。")).toBeTruthy();
  expect(screen.queryByText("需复核")).toBeNull();
});

it("keeps an earlier restriction visible alongside a later assessment", async () => {
  vi.spyOn(api, "request").mockResolvedValueOnce({
    ...view,
    answers: [
      {
        ...current,
        scope_basis: "frozen",
        scope_limit: "只作原范围的对照。",
        decision: "retain",
        reason: "配对已经核实。",
      },
    ],
  });
  render(<QuestionJudgments question="q1" research="study" />);
  expect(await screen.findByText("仅按原条件解读")).toBeTruthy();
  expect(screen.getAllByText("只作原范围的对照。")).toHaveLength(1);
  expect(screen.getByText(/保留理由.*配对已经核实/)).toBeTruthy();
});

it("shows the restriction once, at the decision that limited the original use", async () => {
  const limit = "只作原范围的对照。";
  const target = { kind: "record", id: "old" };
  const answer = { ...first, causes: [], status: "current", scope_limit: limit };
  vi.spyOn(api, "request")
    .mockResolvedValueOnce({ ...view, answers: [answer] })
    .mockResolvedValueOnce({
      ...view,
      answers: [answer],
      changes: [
        events[0],
        { ...events[2], decision: { kind: "narrow", record_id: "old" }, reason: limit },
      ],
      transitions: [{ change_id: "use-2", before: target, after: target }],
    });
  render(<QuestionJudgments question="q1" research="study" />);
  await screen.findByText(limit);
  fireEvent.click(screen.getByText("前后变化"));
  await screen.findByText("限定适用范围");
  expect(screen.getAllByText(limit)).toHaveLength(1);
  expect(screen.getByText(first.statement)).toBeTruthy();
});

it("can retain one issue without closing a second issue or changing another question", async () => {
  const request = vi
    .spyOn(api, "request")
    .mockResolvedValueOnce(view)
    .mockResolvedValueOnce(events[2]);
  const onSaved = vi.fn();
  render(<QuestionJudgments question="q1" research="study" onSaved={onSaved} />);
  fireEvent.click(await screen.findByText("复核这条判断"));
  fireEvent.click(screen.getByText("保留判断"));
  const confirm = screen.getByRole("button", {
    name: "确认保留判断",
  }) as HTMLButtonElement;
  expect(confirm.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("复核理由"), {
    target: { value: "原判断限于旧样本。" },
  });
  expect(confirm.disabled).toBe(true);
  fireEvent.click(screen.getByRole("checkbox", { name: "只用直接配对。" }));
  fireEvent.click(confirm);
  await waitFor(() => expect(onSaved).toHaveBeenCalledTimes(1));
  expect(request.mock.calls[1][0]).toBe("/researches/study/judgments");
  expect(JSON.parse(String(request.mock.calls[1][1]?.body))).toMatchObject({
    decision: {
      kind: "retain",
      question_id: "q1",
      record_id: "old",
      previous_id: "use-1",
      addressed: ["condition"],
    },
    reason: "原判断限于旧样本。",
  });
});

it("shows a distinct comparison, preserves original selections and reads the event history on demand", async () => {
  const request = vi
    .spyOn(api, "request")
    .mockResolvedValueOnce({ ...view, answers: [current] })
    .mockResolvedValueOnce(full)
    .mockResolvedValueOnce({ ...full, transitions: undefined });
  render(<QuestionJudgments question="q1" research="study" />);
  expect(await screen.findByText(current.statement)).toBeTruthy();
  expect(screen.queryByText(first.statement)).toBeNull();
  fireEvent.click(screen.getByText("前后变化"));
  await screen.findByText("此前");
  expect(screen.getByText("修订后")).toBeTruthy();
  expect(screen.getByText(current.qualification)).toBeTruthy();
  expect(screen.getByText("原表选区（2 行）")).toBeTruthy();
  expect(screen.getByText("原表第 5 行")).toBeTruthy();
  expect(screen.getByText("排除近邻代替。")).toBeTruthy();
  expect(screen.queryByText("原条件下比较。")).toBeNull();
  fireEvent.click(screen.getByText("历史记录"));
  const list = await screen.findByRole("list");
  expect(within(list).getAllByRole("listitem")).toHaveLength(3);
  expect(request.mock.calls.map(([url]) => url.split("=")[1])).toEqual([
    "current",
    "changes",
    "history",
  ]);
});

it("ignores a late response from a previously selected question", async () => {
  let finish!: (value: unknown) => void;
  vi.spyOn(api, "request")
    .mockImplementationOnce(
      () =>
        new Promise((r) => {
          finish = r;
        }),
    )
    .mockResolvedValueOnce({
      ...view,
      answers: [current],
      has_judgment_changes: false,
    });
  const wrap = render(<QuestionJudgments research="r" question="q1" />);
  wrap.rerender(<QuestionJudgments research="r" question="q2" />);
  expect(await screen.findByText(current.statement)).toBeTruthy();
  finish(view);
  await new Promise((resolve) => setTimeout(resolve, 0));
  expect(screen.queryByText(first.statement)).toBeNull();
  expect(screen.queryByText("前后变化")).toBeNull();
});

const dispute = {
  role: "challenge",
  source: { ...first.evidence[0], column: "grammar_id", version: "v1" },
  reason: "两个库转录了同一条例句。",
  scope: "仅这两个库。",
  impact: "独立观察的次数可能高估。",
  distinguish_by: "核对所引语法书的页码和例句号。",
};

it("links the exact disputed selection once while preserving a different reading of the same table", async () => {
  const request = vi.spyOn(api, "request").mockResolvedValueOnce({
    ...view,
    answers: [{
      ...first,
      evidence: [dispute.source, current.evidence[0]],
      evidence_roles: [{ ...dispute, origin: { actor: "assistant" }, decision_id: "challenge" }],
    }],
  }).mockImplementationOnce(() => new Promise(() => {}));
  render(<QuestionJudgments research="study" question="q1" />);
  const summary = await screen.findByText(/本题的依据.*质疑/);
  expect(summary.closest("details")?.open).toBe(false);
  expect(screen.getByText("原表第 5 行")).toBeTruthy();
  fireEvent.click(summary);
  const details = summary.closest("details")!;
  for (const text of ["助手", dispute.reason, dispute.scope, dispute.impact, dispute.distinguish_by])
    expect(details.textContent).toContain(text);
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  fireEvent.click(screen.getByText("原表选区（2 行）"));
  await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
  expect(request.mock.calls[1][0]).toBe("/researches/study/evidence/trace");
  expect(JSON.parse(String(request.mock.calls[1][1]?.body))).toEqual(dispute.source);
});

it("shows the previous objection only at its own decision and credits a researcher's instruction", async () => {
  const instruction = "保留编码一致这个结论。";
  const support = { role: "support", source: dispute.source, reason: "两份编码相同。" };
  const changes = [
    { ...events[0], id: "challenge", origin: { actor: "assistant" },
      decision: { kind: "challenge", record_id: "old", evidence_roles: [dispute] } },
    { ...events[2], instruction, origin: { actor: "assistant" },
      decision: { kind: "retain", record_id: "old", addressed: ["challenge"], evidence_roles: [support] } },
  ];
  const answers = [{
    ...current, record_id: "old", evidence_roles: [{
      ...support, instruction, decision_id: "use-2", origin: { actor: "assistant" },
    }],
  }];
  const target = { kind: "record", id: "old" };
  vi.spyOn(api, "request").mockResolvedValue({
    ...view, answers, changes,
    transitions: changes.map(c => ({ change_id: c.id, before: target, after: target })),
  });
  render(<QuestionJudgments research="study" question="q1" record="old" />);
  expect((await screen.findByText(/本题的依据.*支持/)).closest("details")?.open).toBe(true);
  expect(screen.getByText(/助手按研究者指示记录/)).toBeTruthy();
  expect(screen.getByText(/研究者原话.*保留编码一致/)).toBeTruthy();
  expect(screen.queryByText(/质疑/)).toBeNull();
  for (const mode of ["前后变化", "历史记录"]) {
    fireEvent.click(screen.getByText(mode));
    const objection = await screen.findByText(/当时的依据.*质疑/);
    expect(objection.closest("article,li")?.textContent).toContain("提出异议");
    const retained = screen.getByText(/当时的依据.*支持/).closest("article,li")!;
    expect(retained.textContent).toContain("保留判断");
    expect(retained.textContent).not.toContain(dispute.reason);
  }
});
