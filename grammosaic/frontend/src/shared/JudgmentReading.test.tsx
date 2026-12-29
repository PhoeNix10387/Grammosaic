// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { JudgmentReading, JudgmentReviewContent } from "./JudgmentReading";
import { ResearchRecordContent } from "./ResearchRecordContent";
import type { MemoryEntry } from "./api/memory";

afterEach(cleanup);
const review = {
  reviewed_record_id: "original",
  trigger_record_ids: ["guidance:v2"],
  outcome: "revise" as const,
  reason: "总体模型不能单独回答语系内部的关联。",
};
it("keeps the correction rationale with its actual check and leaves further impacts open", () => {
  const open = vi.fn();
  render(
    <JudgmentReading
      entry={{
        id: "current",
        judgment_checks: [{ record_id: "check", judgment_review: review }],
        pending_impacts: [
          {
            trigger_record_id: "material:v3",
            kind: "material_adoption",
            reason: "语系范围已改变，需要核对原比较。",
          },
        ],
      }}
      onRecord={open}
    />,
  );
  expect(screen.getByText("语系范围已改变，需要核对原比较。")).toBeTruthy();
  expect(document.body.textContent).not.toContain("material:v3");
  fireEvent.click(screen.getAllByText("阅读检查依据")[0]);
  expect(open).toHaveBeenCalledWith("material:v3");
  fireEvent.click(screen.getByText("查看判断的核对理由"));
  expect(screen.getByText(review.reason)).toBeTruthy();
  fireEvent.click(screen.getAllByText("阅读检查依据")[1]);
  expect(open).toHaveBeenCalledWith("check");
});
it("reads the same current judgment and check reasons in the shared record detail", () => {
  const entry: MemoryEntry = {
    id: "current",
    kind: "evidence",
    scope_basis: "unspecified",
    text: "总体关联仍成立。",
    status: "active",
    judgment_checks: [{ record_id: "check", judgment_review: review }],
  };
  render(<ResearchRecordContent entry={entry} />);
  expect(screen.getByText(entry.text)).toBeTruthy();
  expect(screen.getByText(review.reason)).toBeTruthy();
  expect(screen.queryByText("语系范围已改变，需要核对原比较。")).toBeNull();
});
it("labels the applicable scope of each use independently of the saved observation", () => {
  const use = {
    record_id: "count", decision_id: "apply", decision: "apply",
    researcher_confirmed: false, origin: {actor: "assistant" as const}, reason: "按原表计数。",
  };
  render(<JudgmentReading entry={{
    id: "count",
    question_uses: [
      { ...use, question_id: "a", question: "原表有几对？", status: "current", scope_basis: "frozen" },
      { ...use, question_id: "b", question: "现在适用吗？", status: "current", scope_basis: "current" },
      { ...use, question_id: "c", question: "原件可查吗？", status: "pending", scope_basis: "current",
        causes: [{id: "file", kind: "fact", reason: "原件不可读。"}] },
      { ...use, question_id: "d", question: "先前的范围？", status: "history", scope_basis: "frozen" },
    ],
  }} />);
  const label = (question: string) => screen.getByText(question).parentElement?.textContent;
  expect(label("原表有几对？")).toContain("仅限原始范围");
  expect(label("现在适用吗？")).toContain("按当前条件解读");
  expect(label("原件可查吗？")).toMatch(/需复核$/);
  expect(screen.getByText("原件不可读。")).toBeTruthy();
  expect(label("先前的范围？")).toMatch(/仅作历史记录$/);
});

it("does not add check furniture to an unchecked record", () => {
  const { container } = render(<JudgmentReading entry={{ id: "empty" }} />);
  expect(container.textContent).toBe("");
});

it.each([
  ["retain", "核对后保留原判断"],
  ["revise", "核对后修订判断"],
  ["withdraw", "核对后撤回判断"],
  ["coexist", "不同条件下的判断并存"],
  ["pending", "仍待进一步核对"],
] as const)("preserves the scientific distinction for %s", (outcome, label) => {
  render(<JudgmentReviewContent review={{ ...review, outcome }} />);
  expect(screen.getByRole("heading", { name: label })).toBeTruthy();
});

it("shows a revised finding's own review only once", () => {
  render(
    <ResearchRecordContent
      entry={{
        id: "current",
        kind: "evidence",
        scope_basis: "unspecified",
        text: "总体关联仍成立。",
        status: "active",
        judgment_review: review,
        judgment_checks: [{ record_id: "current", judgment_review: review }],
      }}
    />,
  );
  expect(screen.getAllByText(review.reason)).toHaveLength(1);
  expect(screen.queryByText("查看判断的核对理由")).toBeNull();
});

it("keeps the sources of matching review reasons without repeating their text", () => {
  const open = vi.fn();
  const reason = "需重查原例句。";
  render(
    <JudgmentReading
      onRecord={open}
      entry={{
        id: "original",
        fact_checks: [{ id: "fact", kind: "fact", reason }],
        review_reasons: [reason],
        pending_impacts: ["first", "second"].map((id) => ({
          trigger_record_id: id,
          kind: "material_adoption",
          reason,
        })),
      }}
    />,
  );
  expect(screen.getAllByText(reason)).toHaveLength(1);
  fireEvent.click(screen.getByText("阅读检查依据 2"));
  expect(open).toHaveBeenCalledWith("second");
});
