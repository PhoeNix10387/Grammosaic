// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { memoryApi, type MemoryEntry } from "../../shared/api/memory";
import { ResearchRecordDetail } from "./ResearchRecordDetail";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
const record = (content: string): MemoryEntry => ({
  id: "record",
  kind: "evidence",
  scope_basis: "unspecified",
  text: "摘要",
  status: "active",
  content,
  qualification: "仅适用于原样本",
  limitations: ["未作因果判断"],
  origin: { actor: "assistant", task_id: "task", message_event_id: 12 },
});

it("reads the shared full record and retains it while refreshing a correction", async () => {
  let finish!: (entry: MemoryEntry) => void;
  const read = vi
    .spyOn(memoryApi, "record")
    .mockResolvedValueOnce(record("原完整判断"))
    .mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
  const { rerender } = render(
    <ResearchRecordDetail research="research" id="record" revision={1} />,
  );
  await screen.findByText("原完整判断");
  expect(screen.getByText("仅适用于原样本")).toBeTruthy();
  expect(screen.getByText("未作因果判断")).toBeTruthy();
  expect(screen.getByText("助手整理 · 当前记录")).toBeTruthy();
  rerender(
    <ResearchRecordDetail research="research" id="record" revision={2} />,
  );
  expect(screen.getByText("原完整判断")).toBeTruthy();
  finish(record("修正后的完整判断"));
  await screen.findByText("修正后的完整判断");
  expect(read).toHaveBeenCalledTimes(2);
});

it("shows failed refreshes with the current record and allows retry", async () => {
  vi.spyOn(memoryApi, "record")
    .mockResolvedValueOnce(record("已读说明"))
    .mockRejectedValueOnce(new Error("读取失败"));
  const { rerender } = render(
    <ResearchRecordDetail research="research" id="record" revision={1} />,
  );
  await screen.findByText("已读说明");
  rerender(
    <ResearchRecordDetail research="research" id="record" revision={2} />,
  );
  await waitFor(() =>
    expect(screen.getByRole("alert").textContent).toContain("读取失败"),
  );
  expect(screen.getByText("已读说明")).toBeTruthy();
  expect(screen.getByRole("button", { name: "重试" })).toBeTruthy();
});

it("reads the replacing record separately and preserves the original record", async () => {
  const original = {
    ...record("原始判断"),
    status: "superseded" as const,
    superseded_by: "correction",
  };
  const read = vi
    .spyOn(memoryApi, "record")
    .mockResolvedValueOnce(original)
    .mockResolvedValueOnce({
      ...record("修正判断"),
      id: "correction",
      title: "修正说明",
    })
    .mockResolvedValueOnce(original);
  render(<ResearchRecordDetail research="research" id="record" revision={1} />);
  await screen.findByText("原始判断");
  fireEvent.click(screen.getByRole("button", { name: "查看修正" }));
  await screen.findByText("修正判断");
  expect(read.mock.calls[1][1]).toBe("correction");
  fireEvent.click(screen.getByRole("button", { name: "返回原记录" }));
  await screen.findByText("原始判断");
});

it("labels an active retired record as withdrawn", async () => {
  vi.spyOn(memoryApi, "record").mockResolvedValue({
    ...record("撤回的原说明"),
    action: "retire",
  });
  render(<ResearchRecordDetail research="research" id="record" revision={1} />);
  await screen.findByText("撤回的原说明");
  expect(screen.getByText(/已撤回/)).toBeTruthy();
});

it("keeps an original quantitative finding usable for one question when another requires review", async () => {
  const judgment = {
    record_id: "record",
    scope_basis: "frozen" as const,
    decision_id: "choice",
    decision: "adopt",
    researcher_confirmed: true,
    origin: { actor: "user" as const },
    reason: "原始样本不变",
  };
  vi.spyOn(memoryApi, "record").mockResolvedValue({
    ...record("原判断仍然保留"),
    status: "needs_review",
    judgment_checks: [
      {
        record_id: "draft-check",
        judgment_review: {
          reviewed_record_id: "record",
          trigger_record_ids: ["material-change"],
          outcome: "pending",
          reason: "新选区尚未核对分母。",
        },
      },
    ],
    question_uses: [
      {
        ...judgment,
        question_id: "one",
        question: "原始样本怎样分布？",
        scope_limit: "仅限原表有效语言",
        status: "current",
      },
      {
        ...judgment,
        question_id: "two",
        question: "新选区怎样分布？",
        status: "pending",
        causes: [
          {
            id: "draft-check",
            kind: "support",
            reason: "新选区尚未核对分母。",
          },
        ],
      },
    ],
  });
  render(<ResearchRecordDetail research="research" id="record" revision={1} />);
  await screen.findByText("原判断仍然保留");
  expect(
    screen.getByText("原始样本怎样分布？").parentElement?.textContent,
  ).toContain("仍可沿用");
  expect(
    screen.getByText("新选区怎样分布？").parentElement?.textContent,
  ).toContain("需复核");
  expect(screen.getByText(/仅限原表有效语言/)).toBeTruthy();
  expect(screen.getAllByText("新选区尚未核对分母。")).toHaveLength(1);
  expect(screen.getAllByText("原始样本不变")).toHaveLength(1);
  expect(screen.queryByLabelText("待核实原因")).toBeNull();
});

it("shows concrete review reasons without technical binding names", async () => {
  vi.spyOn(memoryApi, "record").mockResolvedValue({
    ...record("待核实的原解释"),
    status: "needs_review",
    review_reasons: [
      "原判断的依据或适用条件记录不完整，需要核实。",
      "原文中尚未解决的特定问题",
    ],
  });
  render(<ResearchRecordDetail research="research" id="record" revision={1} />);
  await screen.findByText("待核实的原解释");
  expect(
    screen.getByText("原判断的依据或适用条件记录不完整，需要核实。"),
  ).toBeTruthy();
  expect(screen.getByText("原文中尚未解决的特定问题")).toBeTruthy();
  expect(screen.queryByText(/analysis_input_id/)).toBeNull();
});

it.each([
  ["open", "待处理"],
  ["addressed", "已处理"],
  ["unavailable", "暂无法解决"],
  ["not_applicable", "已不适用"],
] as const)(
  "keeps a %s concern separate from record validity",
  async (status, label) => {
    vi.spyOn(memoryApi, "record").mockResolvedValue({
      ...record("样本覆盖是否影响区域解释？"),
      status: "needs_review",
      concern: {
        question: "样本覆盖是否影响区域解释？",
        why_it_matters: "区域样本不均衡可能改变总体比较。",
        status,
        conclusion_impact: "当前结论仅能描述所观察样本。",
        next_step_or_reason: "需要核对区域覆盖。",
      },
    });
    render(
      <ResearchRecordDetail research="research" id="record" revision={1} />,
    );
    await screen.findByText(`研究疑点 · ${label}`);
    const detail = within(screen.getByLabelText("研究记录全文"));
    expect(detail.getAllByText("样本覆盖是否影响区域解释？")).toHaveLength(1);
    expect(detail.getByText("区域样本不均衡可能改变总体比较。")).toBeTruthy();
    expect(detail.getByText("当前结论仅能描述所观察样本。")).toBeTruthy();
    expect(detail.getByText("需要核对区域覆盖。")).toBeTruthy();
    expect(detail.getByText(/助手整理.*待核实/)).toBeTruthy();
    expect(detail.getByText("未作因果判断")).toBeTruthy();
  },
);

it.each([
  ["supported", "当前证据支持"],
  ["evidence_limited", "证据有限"],
  ["incomplete", "尚未完成"],
] as const)(
  "reads a %s closure after correction with uncertainty intact",
  async (outcome, label) => {
    vi.spyOn(memoryApi, "record")
      .mockResolvedValueOnce({
        ...record("原判断已被替代"),
        status: "superseded",
        superseded_by: "correction",
      })
      .mockResolvedValueOnce({
        ...record("目前只支持样本内关联。"),
        id: "correction",
        closure_review: {
          outcome,
          answer: "目前只支持样本内关联。",
          stop_reason: "现有资料已读完，尚无额外来源。",
          remaining_uncertainties: ["未作因果判断", "跨区域推广仍不确定。"],
        },
      });
    render(
      <ResearchRecordDetail research="research" id="record" revision={1} />,
    );
    await screen.findByText("原判断已被替代");
    fireEvent.click(screen.getByRole("button", { name: "查看修正" }));
    await screen.findByText(`本轮研究结论 · ${label}`);
    expect(screen.getAllByText("目前只支持样本内关联。")).toHaveLength(1);
    expect(screen.getByText("现有资料已读完，尚无额外来源。")).toBeTruthy();
    expect(screen.getByText("跨区域推广仍不确定。")).toBeTruthy();
    expect(
      within(screen.getByLabelText("修订后的判断")).getAllByText(
        "未作因果判断",
      ),
    ).toHaveLength(1);
    expect(
      within(screen.getByLabelText("修订后的判断")).getByText("仅适用于原样本"),
    ).toBeTruthy();
  },
);

it.each([
  ["hypothesis", "待检验解释"],
  ["observation", "资料／计算发现"],
  ["interpretation", "研究解释"],
] as const)(
  "reads %s as a saved judgment, not proof",
  async (judgment_kind, label) => {
    vi.spyOn(memoryApi, "record").mockResolvedValue({
      ...record("可能存在测量差异"),
      judgment_kind,
      research_question: "跨地区差异如何解释？",
      concern: {
        status: "open",
        question: "测量是否一致？",
        why_it_matters: "可能影响比较",
        conclusion_impact: "限制推广",
        next_step_or_reason: "核对原定义",
        expected_answer_change:
          "若定义不同则缩小比较范围；一致则保留当前范围。",
      },
    });
    render(
      <ResearchRecordDetail research="research" id="record" revision={1} />,
    );
    await screen.findByText(label);
    expect(screen.getByText("跨地区差异如何解释？")).toBeTruthy();
    expect(
      screen.getByText("若定义不同则缩小比较范围；一致则保留当前范围。"),
    ).toBeTruthy();
    expect(screen.getByText(/当前记录/)).toBeTruthy();
    expect(screen.queryByText("当前证据支持")).toBeNull();
  },
);

it("reads the exact challenged judgment before its successor without changing concern disposition", async () => {
  const original: MemoryEntry = {
    ...record("原疑点仍待处理"),
    challenges_record_ids: ["historical-judgment"],
    reconsider_when: "获得同范围的新材料时重新核对。",
    concern: {
      status: "open",
      question: "不同定义是否改变结论？",
      why_it_matters: "可能影响解释",
      conclusion_impact: "需限定适用范围",
      next_step_or_reason: "核对定义",
    },
  };
  const entries: Record<string, MemoryEntry> = {
    record: original,
    "historical-judgment": {
      ...record("实际受到质疑的历史判断"),
      id: "historical-judgment",
      title: "历史判断",
      status: "superseded",
      superseded_by: "successor",
    },
    successor: {
      ...record("后续修订的判断"),
      id: "successor",
      title: "修订判断",
    },
  };
  const read = vi
    .spyOn(memoryApi, "record")
    .mockImplementation(async (_research, id) => entries[id]);
  render(<ResearchRecordDetail research="research" id="record" revision={1} />);
  await screen.findByText("原疑点仍待处理");
  expect(screen.getByText("获得同范围的新材料时重新核对。")).toBeTruthy();
  expect(screen.getByText("研究疑点 · 待处理")).toBeTruthy();
  expect(screen.getByText(/当前记录/)).toBeTruthy();
  expect(screen.queryByText("historical-judgment")).toBeNull();
  fireEvent.click(
    within(screen.getByLabelText("所质疑的判断")).getByRole("button", {
      name: "读取判断 1",
    }),
  );
  await screen.findByText("实际受到质疑的历史判断");
  expect(read.mock.calls[1][1]).toBe("historical-judgment");
  expect(screen.queryByText("后续修订的判断")).toBeNull();
  expect(screen.queryByLabelText("何时重新评估")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "查看修正" }));
  await screen.findByText("后续修订的判断");
  expect(read.mock.calls[2][1]).toBe("successor");
  fireEvent.click(screen.getByRole("button", { name: "返回原记录" }));
  await screen.findByText("原疑点仍待处理");
  expect(screen.getByText("研究疑点 · 待处理")).toBeTruthy();
});

it("reports a failed challenged record read and retries the same target", async () => {
  const challenged: MemoryEntry = {
    ...record("质疑记录"),
    challenges_record_ids: ["challenged"],
  };
  const read = vi
    .spyOn(memoryApi, "record")
    .mockResolvedValueOnce(challenged)
    .mockRejectedValueOnce(new Error("目标记录无法读取"))
    .mockResolvedValueOnce({ ...record("目标判断原文"), id: "challenged" });
  render(<ResearchRecordDetail research="research" id="record" revision={1} />);
  await screen.findByText("质疑记录");
  fireEvent.click(screen.getByRole("button", { name: "读取判断 1" }));
  await screen.findByRole("alert");
  expect(screen.getByRole("alert").textContent).toContain("目标记录无法读取");
  fireEvent.click(screen.getByRole("button", { name: "重试" }));
  await screen.findByText("目标判断原文");
  expect(read.mock.calls.slice(1).map((call) => call[1])).toEqual([
    "challenged",
    "challenged",
  ]);
});

it.each(["needs_review", "superseded"] as const)(
  "keeps a %s closure attached to its original evidence time",
  async (status) => {
    vi.spyOn(memoryApi, "record").mockResolvedValue({
      ...record("保存时的原回答"),
      status,
      closure_review: {
        outcome: "supported",
        answer: "原材料支持有限关联",
        stop_reason: "当时已完成必要核查",
        remaining_uncertainties: ["仍不支持因果解释"],
      },
    });
    render(
      <ResearchRecordDetail research="research" id="record" revision={1} />,
    );
    await screen.findByText("保存时的研究结论 · 该轮证据支持");
    expect(screen.queryByText("本轮研究结论 · 当前证据支持")).toBeNull();
    expect(screen.getByText("原材料支持有限关联")).toBeTruthy();
    expect(screen.getByText("仍不支持因果解释")).toBeTruthy();
    if (status === "needs_review")
      expect(
        screen.getByText("该结论待重新评估；以下为保存时的判断。"),
      ).toBeTruthy();
  },
);

it("compares an explicit previous judgment without replacing the selected record", async () => {
  const read = vi
    .spyOn(memoryApi, "record")
    .mockImplementation(async (_research, id) =>
      id === "record"
        ? {
            ...record("当前的有限关联解释"),
            supersedes: "earlier",
            evidence_refs: ["result:original-result"],
            concern: {
              question: "语系内关系能否识别？",
              status: "addressed",
              why_it_matters: "总体关联不能替代语系内判断。",
              conclusion_impact: "仅保留总体条件关联。",
              next_step_or_reason: "原结果未单独识别语系内关系。",
            },
          }
        : {
            ...record("原来的广泛解释"),
            id: "earlier",
            status: "superseded",
            superseded_by: "record",
          },
    );
  render(<ResearchRecordDetail research="research" id="record" revision={1} />);
  await screen.findByText("当前的有限关联解释");
  expect(screen.queryByLabelText("修订前的判断")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "对照原判断" }));
  await screen.findByText("原来的广泛解释");
  expect(
    within(screen.getByLabelText("修订后的判断")).getByText(
      "当前的有限关联解释",
    ),
  ).toBeTruthy();
  expect(screen.getByText("原结果未单独识别语系内关系。")).toBeTruthy();
  expect(screen.queryByText("result:original-result")).toBeNull();
  expect(read.mock.calls.map((call) => call[1])).toEqual(["record", "earlier"]);
  fireEvent.click(screen.getByRole("button", { name: "返回原记录" }));
  expect(screen.queryByLabelText("修订前的判断")).toBeNull();
  expect(screen.getByText("当前的有限关联解释")).toBeTruthy();
});

it("resets navigation for a different selected id or research and rejects late reads", async () => {
  let finish!: (entry: MemoryEntry) => void;
  const read = vi
    .spyOn(memoryApi, "record")
    .mockImplementation(async (research, id) => {
      if (research === "first")
        return new Promise((resolve) => {
          finish = resolve;
        });
      return { ...record("第二研究的实际判断"), id };
    });
  const { rerender } = render(
    <ResearchRecordDetail research="first" id="record" revision={1} />,
  );
  rerender(<ResearchRecordDetail research="second" id="other" revision={1} />);
  await screen.findByText("第二研究的实际判断");
  finish(record("迟到的第一研究判断"));
  await waitFor(() =>
    expect(screen.queryByText("迟到的第一研究判断")).toBeNull(),
  );
  expect(read.mock.calls.map((call) => call.slice(0, 2))).toEqual([
    ["first", "record"],
    ["second", "other"],
  ]);
  rerender(<ResearchRecordDetail research="second" id="third" revision={1} />);
  await waitFor(() => expect(read.mock.calls.at(-1)?.[1]).toBe("third"));
});

it("reports record navigation without reacting to callback identity changes", async () => {
  vi.spyOn(memoryApi, "record").mockImplementation(async (_research, id) => ({
    ...record(id === "record" ? "原阅读" : "修订阅读"),
    id,
    ...(id === "record" ? { superseded_by: "new" } : {}),
  }));
  const first = vi.fn();
  const next = vi.fn();
  const { rerender } = render(
    <ResearchRecordDetail
      research="research"
      id="record"
      revision={1}
      onReadingChange={first}
    />,
  );
  await screen.findByText("原阅读");
  expect(first).toHaveBeenCalledWith("record");
  rerender(
    <ResearchRecordDetail
      research="research"
      id="record"
      revision={1}
      onReadingChange={next}
    />,
  );
  expect(next).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "查看修正" }));
  await screen.findByText("修订阅读");
  expect(next.mock.calls).toEqual([["new"]]);
});

it("drops a comparison when a refreshed judgment no longer has that predecessor", async () => {
  const read = vi
    .spyOn(memoryApi, "record")
    .mockImplementation(async (_research, id) =>
      id === "record"
        ? { ...record("当前解释"), supersedes: "earlier" }
        : { ...record("原解释"), id: "earlier" },
    );
  const { rerender } = render(
    <ResearchRecordDetail research="research" id="record" revision={1} />,
  );
  await screen.findByText("当前解释");
  fireEvent.click(screen.getByRole("button", { name: "对照原判断" }));
  await screen.findByText("原解释");
  read.mockResolvedValueOnce({ ...record("新的独立解释") });
  rerender(
    <ResearchRecordDetail research="research" id="record" revision={2} />,
  );
  await screen.findByText("新的独立解释");
  expect(screen.queryByLabelText("修订前的判断")).toBeNull();
  expect(screen.queryByText("原解释")).toBeNull();
});

it("compares only adjacent judgments when following multiple saved revisions", async () => {
  const entries: Record<string, MemoryEntry> = {
    record: {
      ...record("最初判断"),
      superseded_by: "second",
      status: "superseded",
    },
    second: {
      ...record("中间判断"),
      id: "second",
      supersedes: "record",
      superseded_by: "third",
      status: "superseded",
    },
    third: { ...record("最新判断"), id: "third", supersedes: "second" },
  };
  vi.spyOn(memoryApi, "record").mockImplementation(
    async (_research, id) => entries[id],
  );
  render(<ResearchRecordDetail research="research" id="record" revision={1} />);
  await screen.findByText("最初判断");
  fireEvent.click(screen.getByRole("button", { name: "查看修正" }));
  await screen.findByText("中间判断");
  expect(
    within(screen.getByLabelText("修订前的判断")).getByText("最初判断"),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "查看修正" }));
  await screen.findByText("最新判断");
  expect(
    within(screen.getByLabelText("修订前的判断")).getByText("中间判断"),
  ).toBeTruthy();
  expect(screen.queryByText("最初判断")).toBeNull();
});

it("points discussion at the selected comparison column without navigating away", async () => {
  vi.spyOn(memoryApi, "record").mockImplementation(async (_research, id) =>
    id === "record"
      ? { ...record("当前判断"), supersedes: "previous" }
      : { ...record("原判断正文"), id: "previous" },
  );
  const selected = vi.fn();
  render(
    <ResearchRecordDetail
      research="research"
      id="record"
      revision={1}
      onReadingChange={selected}
    />,
  );
  await screen.findByText("当前判断");
  fireEvent.click(screen.getByRole("button", { name: "对照原判断" }));
  await screen.findByText("原判断正文");
  fireEvent.pointerDown(screen.getByLabelText("修订前的判断"));
  expect(selected).toHaveBeenLastCalledWith("previous");
  fireEvent.focus(screen.getByLabelText("修订后的判断"));
  expect(selected).toHaveBeenLastCalledWith("record");
  expect(screen.getByLabelText("修订前的判断")).toBeTruthy();
});

it("shows independent reasons, changed inputs and open checks once, with their sources", async () => {
  const read = vi
    .spyOn(memoryApi, "record")
    .mockResolvedValueOnce({
      ...record("当前有限判断"),
      status: "needs_review",
      pending_impacts: [
        {
          trigger_record_id: "private-material-change",
          kind: "material_adoption",
          reason: "类别含义有变，需要重读原例句。",
        },
      ],
      judgment_checks: [
        {
          record_id: "private-check",
          judgment_review: {
            reviewed_record_id: "record",
            outcome: "pending",
            trigger_record_ids: ["private-material-change"],
            reason: "两个语系的编码是否一致？",
          },
        },
      ],
      review_reasons: ["原材料无法读取。", "原材料无法读取。"],
    })
    .mockResolvedValueOnce({ ...record("原检查的资料"), id: "private-check" });
  render(<ResearchRecordDetail research="research" id="record" revision={1} />);
  await screen.findByText("当前有限判断");
  for (const text of [
    "类别含义有变，需要重读原例句。",
    "两个语系的编码是否一致？",
    "原材料无法读取。",
  ]) {
    expect(screen.getAllByText(text)).toHaveLength(1);
  }
  expect(document.body.textContent).not.toMatch(/private-/);
  fireEvent.click(screen.getAllByText("阅读检查依据")[1]);
  await screen.findByText("原检查的资料");
  expect(read.mock.calls[1][1]).toEqual("private-check");
});

it("does not invent a reason when a review has no further detail", async () => {
  vi.spyOn(memoryApi, "record").mockResolvedValue({
    ...record("仍需核对的判断"),
    status: "needs_review",
  });
  render(<ResearchRecordDetail research="research" id="record" revision={1} />);
  await screen.findByText("仍需核对的判断");
  expect(screen.getByText(/助手整理.*待核实/)).toBeTruthy();
  expect(screen.queryByLabelText("待核实原因")).toBeNull();
});
