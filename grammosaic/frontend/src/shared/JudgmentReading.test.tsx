// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { JudgmentReading } from "./JudgmentReading";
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
      checks={[{ record_id: "check", judgment_review: review }]}
      impacts={[
        {
          trigger_record_id: "material:v3",
          kind: "material_adoption",
          reason: "technical adoption hash",
        },
      ]}
      onRecord={open}
    />,
  );
  expect(
    screen.getByText("有关依据已发生变化，对这一判断的影响仍待核对。"),
  ).toBeTruthy();
  expect(screen.queryByText("technical adoption hash")).toBeNull();
  fireEvent.click(screen.getByText("查看判断的核对理由"));
  expect(screen.getByText(review.reason)).toBeTruthy();
  fireEvent.click(screen.getByText("阅读检查依据"));
  expect(open).toHaveBeenCalledWith("check");
});
it("reads the same current judgment and check reasons in the shared record detail", () => {
  const entry: MemoryEntry = {
    id: "current",
    kind: "evidence",
    scope_basis: "unspecified",
    text: "总体关联仍成立。",
    status: "active",
    applicability: "matches",
    judgment_checks: [{ record_id: "check", judgment_review: review }],
  };
  render(<ResearchRecordContent entry={entry} />);
  expect(screen.getByText(entry.text)).toBeTruthy();
  expect(screen.getByText(review.reason)).toBeTruthy();
  expect(
    screen.queryByText("有关依据已发生变化，对这一判断的影响仍待核对。"),
  ).toBeNull();
});
it("does not add check furniture to an unchecked record", () => {
  const { container } = render(<JudgmentReading />);
  expect(container.textContent).toBe("");
});

it.each([
  ["retain", "核对后保留原判断"],
  ["revise", "核对后修订判断"],
  ["withdraw", "核对后撤回判断"],
  ["coexist", "不同条件下的判断并存"],
  ["pending", "仍待进一步核对"],
] as const)("preserves the scientific distinction for %s", (outcome, label) => {
  render(
    <JudgmentReading
      checks={[{ record_id: "check", judgment_review: { ...review, outcome } }]}
    />,
  );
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
        applicability: "matches",
        judgment_review: review,
        judgment_checks: [{ record_id: "current", judgment_review: review }],
      }}
    />,
  );
  expect(screen.getAllByText(review.reason)).toHaveLength(1);
  expect(screen.queryByText("查看判断的核对理由")).toBeNull();
});
