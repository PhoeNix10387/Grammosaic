import { expect, it, vi } from "vitest";
import type { PathNode, ResearchPath } from "../../shared/api/workspace";
import {
  activityGroups,
  activityGraph,
  historyDateBounds,
  originalMessage,
  readableDate,
  savedWorkProjection,
  productNode,
  type Activity,
} from "./researchHistoryProjection";
import { layoutResearchPath } from "./researchPathLayout";

const activity = (
  id: string,
  parent_id?: string,
  relations?: Activity["relations"],
): Activity => ({
  id,
  title: id,
  parent_id,
  question: "",
  created_at: "2026-01-01",
  updated_at: "2026-01-01",
  relations,
});
const node = (
  id: string,
  role: PathNode["role"],
  kind: PathNode["kind"] = "work",
): PathNode => ({ id, title: id, role, kind, summary: "", status: "saved" });

it("uses only real parent membership and keeps independent directions independent", () => {
  const values = [
    activity("case", "question"),
    activity("question"),
    activity("word-order"),
    activity("baseline", "word-order", [
      { target_id: "word-order", kind: "contrast", record_id: "reason" },
    ]),
    activity("local-check", "baseline"),
  ];
  const groups = activityGroups(values);
  expect(groups.map((group) => group.root.id)).toEqual([
    "question",
    "word-order",
  ]);
  expect(
    groups[0].members.map(({ activity, depth }) => [activity.id, depth]),
  ).toEqual([
    ["question", 0],
    ["case", 1],
  ]);
  expect(
    groups[1].members.map(({ activity, depth }) => [activity.id, depth]),
  ).toEqual([
    ["word-order", 0],
    ["baseline", 1],
    ["local-check", 2],
  ]);
  expect(
    groups.flatMap((group) => group.members).map(({ activity }) => activity.id),
  ).toHaveLength(values.length);
  expect(values.find((item) => item.id === "case")?.relations).toBeUndefined();
});

it("retains the recorded motivation and comparison convergence without time or common-material arrows", () => {
  const path: ResearchPath = {
    research_id: "r",
    title: "study",
    activities: [],
    nodes: [
      node("case", "analysis"),
      node("order", "analysis"),
      node("check", "reason", "finding"),
      node("baseline", "analysis"),
      node("comparison", "comparison"),
      node("input", "material", "material"),
      node("internal-review", "review"),
    ],
    edges: [
      {
        id: "common-a",
        source: "input",
        target: "case",
        kind: "uses",
        label: "",
        reason: "",
      },
      {
        id: "common-b",
        source: "input",
        target: "order",
        kind: "uses",
        label: "",
        reason: "",
      },
      {
        id: "check-basis",
        source: "order",
        target: "check",
        kind: "basis",
        label: "",
        reason: "Algic",
      },
      {
        id: "motivates",
        source: "check",
        target: "baseline",
        kind: "motivates",
        label: "开展理由",
        reason: "Algic预测不足",
      },
      {
        id: "comparison-a",
        source: "order",
        target: "comparison",
        kind: "uses",
        label: "",
        reason: "明确保存的对照",
      },
      {
        id: "comparison-b",
        source: "baseline",
        target: "comparison",
        kind: "uses",
        label: "",
        reason: "明确保存的对照",
      },
    ],
  };
  const projected = savedWorkProjection(path);
  expect(projected.nodes.map((item) => item.id)).toEqual([
    "case",
    "order",
    "baseline",
    "comparison",
  ]);
  expect(projected.edges.map(({ source, target }) => [source, target])).toEqual(
    [
      ["order", "baseline"],
      ["order", "comparison"],
      ["baseline", "comparison"],
    ],
  );
  expect(projected.edges[0].reason).toBe("Algic预测不足");
  expect(
    projected.edges.some(
      (edge) => edge.source === "case" || edge.target === "case",
    ),
  ).toBe(false);
});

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

it("draws only explicit activity relations with their correct direction and keeps contrast parallel", () => {
  const values = [
    activity("case"),
    activity("order"),
    activity("baseline", undefined, [
      { target_id: "order", kind: "correction", record_id: "exact-reason" },
    ]),
    activity("comparison", undefined, [
      { target_id: "order", kind: "contrast", record_id: "contrast" },
      {
        target_id: "baseline",
        kind: "progression",
        record_id: "compare-reason",
      },
    ]),
  ];
  const graph = activityGraph(values);
  expect(
    graph.edges.map(({ edge, kind }) => [edge.source, edge.target, kind]),
  ).toEqual([
    ["order", "baseline", "correction"],
    ["order", "comparison", "contrast"],
    ["baseline", "comparison", "progression"],
  ]);
  expect(graph.orderingEdges).toEqual([
    { source: "order", target: "baseline" },
    { source: "baseline", target: "comparison" },
  ]);
  expect(
    graph.edges.some(
      ({ edge }) => edge.source === "case" || edge.target === "case",
    ),
  ).toBe(false);
});

it("contains expanded real children once and lays out cyclic research relations without overlaps", () => {
  const values = [
    activity("a", undefined, [
      { target_id: "b", kind: "progression", record_id: "ab" },
    ]),
    activity("b", undefined, [
      { target_id: "a", kind: "correction", record_id: "ba" },
    ]),
    activity("child", "a"),
  ];
  const collapsed = activityGraph(values, new Map([["a", false]]));
  expect(collapsed.value.nodes.map((node) => node.id)).toEqual(["a", "b"]);
  const graph = activityGraph(values);
  expect(graph.value.nodes.map((node) => node.id)).toEqual(["a", "b", "child"]);
  expect(graph.value.nodes.every((node) => node.kind === "work")).toBe(true);
  expect(graph.hierarchyEdges).toEqual([{ source: "a", target: "child" }]);
  expect(graph.edges).toHaveLength(2);
  const layout = layoutResearchPath(graph.value, undefined, {
    orderingEdges: graph.orderingEdges,
  });
  const positions = [...layout.positions.values()];
  expect(positions).toHaveLength(3);
  for (let i = 0; i < positions.length; i++)
    for (let j = i + 1; j < positions.length; j++) {
      const a = positions[i],
        b = positions[j];
      expect(
        a.x + a.width <= b.x ||
          b.x + b.width <= a.x ||
          a.y + a.height <= b.y ||
          b.y + b.height <= a.y,
      ).toBe(true);
    }
  expect(
    [...layout.paths.values()].every((path) => !path.includes("NaN")),
  ).toBe(true);
});

it("preserves every exact relation reason when collapsing routes and restores the original endpoints on expansion", () => {
  const values = [
    activity("initial"),
    activity("initial-branch", "initial"),
    activity("initial-a", "initial-branch"),
    activity("initial-b", "initial-branch"),
    activity("followup"),
    activity("followup-branch", "followup"),
    activity("followup-a", "followup-branch", [
      { target_id: "initial-a", kind: "correction", record_id: "expert-a" },
      {
        target_id: "initial-a",
        kind: "correction",
        record_id: "expert-a-later",
      },
    ]),
    activity("followup-b", "followup-branch", [
      { target_id: "initial-b", kind: "correction", record_id: "expert-b" },
      { target_id: "followup-a", kind: "progression", record_id: "internal" },
    ]),
  ];
  const snapshot = structuredClone(values);
  const collapsed = activityGraph(values);
  const merged = collapsed.edges.find(({ kind }) => kind === "correction")!;
  expect([merged.edge.source, merged.edge.target]).toEqual([
    "initial-branch",
    "followup-branch",
  ]);
  expect(merged.relations).toEqual([
    {
      activity_id: "followup-a",
      target_id: "initial-a",
      record_id: "expert-a",
    },
    {
      activity_id: "followup-a",
      target_id: "initial-a",
      record_id: "expert-a-later",
    },
    {
      activity_id: "followup-b",
      target_id: "initial-b",
      record_id: "expert-b",
    },
  ]);
  expect(collapsed.value.nodes.map(({ id }) => id)).toEqual([
    "initial",
    "initial-branch",
    "followup",
    "followup-branch",
  ]);
  expect(collapsed.edges.some(({ kind }) => kind === "progression")).toBe(
    false,
  );
  const oneBranch = activityGraph(values, new Map([["initial-branch", true]]));
  expect(oneBranch.value.nodes.map(({ id }) => id)).toEqual([
    "initial",
    "initial-branch",
    "initial-a",
    "initial-b",
    "followup",
    "followup-branch",
  ]);
  expect(oneBranch.visibleAncestor.get("followup-b")).toBe("followup-branch");
  const expanded = activityGraph(
    values,
    new Map([
      ["initial-branch", true],
      ["followup-branch", true],
    ]),
  );
  expect(expanded.edges.map(({ edge }) => [edge.source, edge.target])).toEqual([
    ["initial-a", "followup-a"],
    ["initial-b", "followup-b"],
    ["followup-a", "followup-b"],
  ]);
  expect(
    expanded.edges
      .filter(({ kind }) => kind === "correction")
      .flatMap(({ relations }) => relations),
  ).toEqual(collapsed.edges.flatMap(({ relations }) => relations));
  expect(values).toEqual(snapshot);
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
    expect(
      afterMidnight > bounds.after! && afterMidnight < bounds.before!,
    ).toBe(true);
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
  expect(
    productNode({ ...source, details: { plan_type: "working" } })?.target,
  ).toEqual({ kind: "plan", id: "working" });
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
  const source = { ref: { kind: "result" as const, id: "saved-result" }, title: "比较结果",
    details: { job_id: "run" }, activity_ids: [], read: "original" };
  expect(productNode(source)?.target).toEqual({kind: "job", id: "run", result_id: "saved-result"});
});
