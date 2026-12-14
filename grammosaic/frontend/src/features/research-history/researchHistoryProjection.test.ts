import { expect, it, vi } from "vitest";
import { historyDateBounds, originalMessage, readableDate, productNode } from "./researchHistoryProjection";

it("reads only projected original prose and never expands native reasoning or calls", () => {
  expect(
    originalMessage({
      kind: "message",
      data: {
        text: "只关注fricatives",
        role: "user",
        references: [{ kind: "material", material_id: "old" }],
        response: { output: [{ type: "reasoning", text: "private" }] },
      },
    }),
  ).toEqual({
    text: "只关注fricatives",
    assistant: false,
    references: [{ kind: "material", material_id: "old" }],
  });
  expect(
    originalMessage({
      kind: "model_completed",
      data: {
        response: {
          output: [{ type: "message", content: [{ text: "unprojected" }] }],
        },
      },
    }).text,
  ).toBe("");
});

it("displays source dates on the same local calendar days used by date filtering", () => {
  vi.stubEnv("TZ", "Asia/Shanghai");
  try {
    const bounds = historyDateBounds("2026-11-02", "2026-11-02");
    const afterMidnight = "2026-11-01T16:30:00Z";
    const beforeMidnight = "2026-11-01T15:30:00Z";
    expect(readableDate(afterMidnight)).toContain("11月2日");
    expect(readableDate(beforeMidnight)).toContain("11月1日");
    expect(bounds).toEqual({
      after: "2026-11-01T15:59:59.999Z",
      before: "2026-11-02T16:00:00.000Z",
    });
    expect(afterMidnight > bounds.after! && afterMidnight < bounds.before!).toBe(true);
    expect(beforeMidnight > bounds.after!).toBe(false);
  } finally {
    vi.unstubAllEnvs();
  }
});

it("opens the exact working plan and does not route an unbound numerical definition into its editor", () => {
  const source = {
    ref: { kind: "plan" as const, id: "working" },
    title: "Main analysis",
    read: "original",
    activity_ids: [],
  };
  expect(productNode({ ...source, details: { plan_type: "working" } })?.target).toEqual({
    kind: "plan",
    id: "working",
  });
  expect(
    productNode({
      ...source,
      ref: { kind: "plan", id: "frozen" },
      details: { plan_type: "numerical", workspace_plan_id: "working" },
    })?.target,
  ).toEqual({ kind: "plan", id: "working" });
  expect(
    productNode({
      ...source,
      ref: { kind: "plan", id: "frozen" },
      details: { plan_type: "numerical" },
    }),
  ).toBeUndefined();
});

it("opens the timeline result returned for this run without consulting the full graph", () => {
  const source = {
    ref: { kind: "result" as const, id: "saved-result" },
    title: "比较结果",
    details: { job_id: "run" },
    activity_ids: [],
    read: "original",
  };
  expect(productNode(source)?.target).toEqual({ kind: "job", id: "run", result_id: "saved-result" });
});
