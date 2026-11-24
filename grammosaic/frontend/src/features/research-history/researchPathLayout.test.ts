import { describe, expect, it } from "vitest";
import type {
  ResearchPath,
  PathNode,
  PathEdge,
} from "../../shared/api/workspace";
import {
  layoutResearchPath,
  pathEdgeCurve,
  type PathPosition,
} from "./researchPathLayout";

const node = (
  id: string,
  kind: PathNode["kind"] = "work",
  title = id,
): PathNode => ({
  id,
  kind,
  role: kind === "work" ? "analysis" : kind,
  title,
  summary: "Saved description",
  status: "succeeded",
});
const edge = (
  source: string,
  target: string,
  kind: PathEdge["kind"] = "uses",
): PathEdge => ({
  id: `${source}:${target}:${kind}`,
  source,
  target,
  kind,
  label: kind,
  reason: "Original relationship",
});
const graph = (nodes: PathNode[], edges: PathEdge[] = []): ResearchPath => ({
  research_id: "research",
  title: "Research",
  activities: [],
  nodes,
  edges,
});
function noOverlap(positions: ReadonlyMap<string, PathPosition>) {
  const all = [...positions.values()];
  for (let i = 0; i < all.length; i++)
    for (let j = i + 1; j < all.length; j++) {
      const a = all[i],
        b = all[j];
      expect(
        a.x + a.width <= b.x ||
          b.x + b.width <= a.x ||
          a.y + a.height <= b.y ||
          b.y + b.height <= a.y,
      ).toBe(true);
    }
}
const center = (p: PathPosition) => p.y + p.height / 2;

describe("research path layout", () => {
  it("recomputes ranks when a new dependency invalidates saved positions", () => {
    const initial = graph([node("a"), node("b")]);
    const previous = layoutResearchPath(initial).positions;
    const updated = layoutResearchPath(
      { ...initial, edges: [edge("b", "a")] },
      previous,
    );
    expect(updated.positions.get("a")!.column).toBeGreaterThan(
      updated.positions.get("b")!.column,
    );
    expect(updated.positions.get("a")!.x).toBeGreaterThan(
      updated.positions.get("b")!.x,
    );
    noOverlap(updated.positions);
  });

  it("places branches before the merge and compacts around their median rather than only downwards", () => {
    const value = graph(
      [
        node("root"),
        node("left"),
        node("right"),
        node("merge"),
        node("report"),
      ],
      [
        edge("root", "left"),
        edge("root", "right"),
        edge("left", "merge"),
        edge("right", "merge"),
        edge("merge", "report"),
      ],
    );
    const layout = layoutResearchPath(value);
    const p = (id: string) => layout.positions.get(id)!;
    expect(p("left").column).toBe(p("right").column);
    expect(p("merge").column).toBe(p("left").column + 1);
    expect(center(p("merge"))).toBeGreaterThan(
      Math.min(center(p("left")), center(p("right"))),
    );
    expect(center(p("merge"))).toBeLessThan(
      Math.max(center(p("left")), center(p("right"))),
    );
    expect(Math.abs(center(p("root")) - center(p("merge")))).toBeLessThan(2);
    noOverlap(layout.positions);
  });

  it("reserves variable-height attachment blocks without allocating a dependency stage for every finding", () => {
    const value = graph(
      [
        node("first"),
        node("second", "work", "保存原语言样本与模型条件的长标题".repeat(4)),
        node("reason", "finding"),
        node("material", "material"),
        node("parallel"),
      ],
      [
        edge("first", "reason", "basis"),
        edge("reason", "second", "motivates"),
        edge("material", "first"),
        edge("material", "second"),
      ],
    );
    const layout = layoutResearchPath(value, new Map(), {
      orderingEdges: [{ source: "first", target: "second" }],
      attachments: new Map([
        ["reason", "second"],
        ["material", "first"],
      ]),
    });
    const p = (id: string) => layout.positions.get(id)!;
    expect(p("second").column).toBe(p("first").column + 1);
    expect(p("reason").column).toBe(p("second").column);
    expect(p("material").column).toBe(p("first").column);
    expect(p("reason").y).toBeGreaterThanOrEqual(
      p("second").y + p("second").height,
    );
    expect(p("second").height).toBeGreaterThan(p("first").height);
    noOverlap(layout.positions);
    const inferred = layoutResearchPath(value);
    expect(inferred.positions.get("second")!.column).toBe(
      inferred.positions.get("first")!.column + 1,
    );
    noOverlap(inferred.positions);
  });

  it("keeps a real SCC in one local column and preserves every original directed route", () => {
    const value = graph(
      [node("before"), node("a"), node("b"), node("after")],
      [
        edge("before", "a"),
        edge("a", "b"),
        edge("b", "a"),
        edge("b", "after"),
        edge("a", "a"),
      ],
    );
    const snapshot = structuredClone(value);
    const layout = layoutResearchPath(value);
    expect(layout.positions.get("a")!.column).toBe(
      layout.positions.get("b")!.column,
    );
    expect(layout.positions.get("after")!.column).toBeGreaterThan(
      layout.positions.get("a")!.column,
    );
    expect(layout.paths.size).toBe(value.edges.length);
    expect(layout.paths.get("a:a:uses")).toContain("Q");
    noOverlap(layout.positions);
    expect(value).toEqual(snapshot);
  });

  it("does not reflow when only status changes or the response order changes", () => {
    const value = graph(
      [node("a"), node("b"), node("c")],
      [edge("a", "b"), edge("b", "c")],
    );
    const original = layoutResearchPath(value);
    const refreshed = layoutResearchPath(
      {
        ...value,
        nodes: [...value.nodes]
          .reverse()
          .map((n) => ({ ...n, status: "failed" })),
      },
      original.positions,
    );
    expect(refreshed.positions).toEqual(original.positions);
    expect(refreshed.paths).toEqual(original.paths);
  });

  it("inserts a local branch while retaining nonconflicting old blocks and the selected anchor", () => {
    const value = graph(
      [node("a"), node("b"), node("c")],
      [edge("a", "b"), edge("b", "c")],
    );
    const original = layoutResearchPath(value);
    const next = layoutResearchPath(
      {
        ...value,
        nodes: [...value.nodes, node("new")],
        edges: [...value.edges, edge("a", "new")],
      },
      original.positions,
      { anchorId: "b" },
    );
    for (const id of ["a", "b", "c"])
      expect(next.positions.get(id)).toEqual(original.positions.get(id));
    noOverlap(next.positions);
  });

  it("routes a cross-column edge through a free horizontal lane instead of a middle card", () => {
    const value = graph(
      [node("a"), node("middle"), node("z")],
      [edge("a", "middle"), edge("middle", "z"), edge("a", "z")],
    );
    const layout = layoutResearchPath(value);
    const middle = layout.positions.get("middle")!;
    const path = layout.paths.get("a:z:uses")!;
    const samples: { x: number; y: number }[] = [];
    let point = { x: 0, y: 0 };
    for (const command of path.match(/[MLQ][^MLQ]*/g) ?? []) {
      const numbers = command.slice(1).trim().split(/\s+/).map(Number);
      const end = { x: numbers.at(-2)!, y: numbers.at(-1)! };
      if (command[0] !== "M")
        for (let step = 1; step <= 24; step++) {
          const t = step / 24;
          samples.push(
            command[0] === "Q"
              ? {
                  x:
                    (1 - t) ** 2 * point.x +
                    2 * (1 - t) * t * numbers[0] +
                    t * t * end.x,
                  y:
                    (1 - t) ** 2 * point.y +
                    2 * (1 - t) * t * numbers[1] +
                    t * t * end.y,
                }
              : {
                  x: point.x + t * (end.x - point.x),
                  y: point.y + t * (end.y - point.y),
                },
          );
        }
      point = end;
    }
    const overCard = samples
      .filter((p) => p.x >= middle.x && p.x <= middle.x + middle.width)
      .map((p) => p.y);
    expect(overCard.length).toBeGreaterThan(0);
    expect(
      overCard.every((y) => y <= middle.y || y >= middle.y + middle.height),
    ).toBe(true);
    const source = { x: 20, y: 30, column: 0, width: 300, height: 140 };
    const target = { x: 500, y: 70, column: 1, width: 210, height: 100 };
    expect(pathEdgeCurve(source, target)).toMatch(/^M 320 100 /);
    expect(pathEdgeCurve(source, target)).toMatch(/500 120$/);
  });

  it("handles an empty graph and dangling endpoints without creating objects", () => {
    const empty = layoutResearchPath(graph([]));
    expect(empty.positions.size).toBe(0);
    const layout = layoutResearchPath(
      graph([node("only")], [edge("missing", "only")]),
    );
    expect([...layout.positions.keys()]).toEqual(["only"]);
    expect(layout.paths.size).toBe(0);
  });
});

it("lays out many ordinary findings as a three-column local grid below real thought relationships", () => {
  const anchor = node("analysis");
  const reason = { ...node("reason", "finding"), role: "reason" as const };
  const findings = Array.from({ length: 12 }, (_, i) => ({
    ...node(`finding-${String(i).padStart(2, "0")}`, "finding"),
    summary: "保留原对象和限定的具体研究判断。".repeat(12),
  }));
  const value = graph(
    [anchor, reason, node("followup"), node("comparison"), ...findings],
    [
      edge("analysis", "reason", "basis"),
      edge("reason", "followup", "motivates"),
      edge("analysis", "comparison"),
      edge("followup", "comparison"),
      ...findings.map((f) => edge("analysis", f.id, "basis")),
    ],
  );
  const options = {
    localAnchor: anchor.id,
    orderingEdges: [
      { source: "analysis", target: "followup" },
      { source: "followup", target: "comparison" },
    ],
    attachments: new Map([[reason.id, "followup"]]),
  };
  const layout = layoutResearchPath(value, new Map(), options);
  const grid = findings.map((f) => layout.positions.get(f.id)!);
  const core = ["analysis", "reason", "followup", "comparison"].map(
    (id) => layout.positions.get(id)!,
  );
  expect(new Set(grid.map((p) => p.x)).size).toBe(3);
  expect(new Set(grid.map((p) => p.y)).size).toBe(4);
  expect(Math.min(...grid.map((p) => p.y))).toBeGreaterThan(
    Math.max(...core.map((p) => p.y + p.height)),
  );
  // Three readable columns fit a regular desktop canvas.
  expect(layout.width).toBeLessThanOrEqual(1200);
  expect(layout.positions.get("followup")!.column).toBeGreaterThan(
    layout.positions.get("analysis")!.column,
  );
  expect(layout.positions.get("reason")!.column).toBe(
    layout.positions.get("followup")!.column,
  );
  expect([...layout.paths.keys()].sort()).toEqual(
    value.edges.map((e) => e.id).sort(),
  );
  noOverlap(layout.positions);
  const refreshed = layoutResearchPath(
    {
      ...value,
      nodes: [...value.nodes]
        .reverse()
        .map((n) => ({ ...n, status: "failed" })),
    },
    layout.positions,
    options,
  );
  expect(refreshed.positions).toEqual(layout.positions);
});

it("uses a two-column local grid for a few findings and measures their actual summary title up to four lines", () => {
  const findings = [
    {
      ...node("short", "finding", "不可见的内部标题".repeat(40)),
      summary: "简短判断",
    },
    { ...node("long", "finding"), summary: "原研究判断及限定".repeat(40) },
    { ...node("longer", "finding"), summary: "原研究判断及限定".repeat(100) },
    node("fourth", "finding"),
  ];
  const value = graph(
    [node("analysis", "work", "实际工作题目".repeat(60)), ...findings],
    findings.map((f) => edge("analysis", f.id, "basis")),
  );
  const layout = layoutResearchPath(value, new Map(), {
    localAnchor: "analysis",
  });
  const grid = findings.map((f) => layout.positions.get(f.id)!);
  expect(new Set(grid.map((p) => p.x)).size).toBe(2);
  expect(new Set(grid.map((p) => p.y)).size).toBe(2);
  expect(layout.positions.get("short")!.height).toBeLessThan(
    layout.positions.get("long")!.height,
  );
  expect(layout.positions.get("long")!.height).toBe(
    layout.positions.get("longer")!.height,
  );
  const longerWork = layoutResearchPath(
    graph([{ ...value.nodes[0], title: "实际工作题目".repeat(200) }]),
  );
  expect(layout.positions.get("analysis")!.height).toBe(
    longerWork.positions.get("analysis")!.height,
  );
  noOverlap(layout.positions);
});

it("keeps a reason as an 80px seamless note and accepts incoming basis on its left", () => {
  const reason = {
    ...node("reason", "finding"),
    role: "reason" as const,
    summary: "完整保存的方法理由".repeat(80),
  };
  const value = graph(
    [node("source"), node("analysis"), reason],
    [
      edge("source", "reason", "basis"),
      edge("reason", "analysis", "motivates"),
    ],
  );
  const layout = layoutResearchPath(value, new Map(), {
    orderingEdges: [{ source: "source", target: "analysis" }],
    attachments: new Map([["reason", "analysis"]]),
  });
  const owner = layout.positions.get("analysis")!,
    note = layout.positions.get("reason")!;
  expect(note.height).toBe(80);
  expect(note.x).toBe(owner.x);
  expect(note.y).toBe(owner.y + owner.height);
  expect(layout.paths.get("source:reason:basis")).toMatch(
    new RegExp(`${note.x} ${note.y + note.height / 2}$`),
  );
  expect(layout.paths.get("reason:analysis:motivates")).not.toMatch(/[QC]/);
  noOverlap(layout.positions);
});

it("aligns a terminal side branch before its successor and places unrelated work in a separate bottom row", () => {
  const value = graph(
    [
      node("start"),
      node("analysis"),
      node("comparison"),
      { ...node("report"), role: "report" },
      node("leaf"),
      node("unrelated-one"),
      node("unrelated-two"),
    ],
    [
      edge("start", "analysis"),
      edge("analysis", "comparison"),
      edge("comparison", "report"),
      edge("leaf", "report"),
    ],
  );
  const layout = layoutResearchPath(value);
  expect(layout.positions.get("leaf")!.column).toBe(
    layout.positions.get("report")!.column - 1,
  );
  expect([...layout.independentIds].sort()).toEqual([
    "unrelated-one",
    "unrelated-two",
  ]);
  const connectedBottom = Math.max(
    ...value.nodes
      .filter((n) => !layout.independentIds.has(n.id))
      .map((n) => {
        const p = layout.positions.get(n.id)!;
        return p.y + p.height;
      }),
  );
  expect(layout.positions.get("unrelated-one")!.y).toBeGreaterThanOrEqual(
    connectedBottom + 24,
  );
  expect(layout.positions.get("unrelated-one")!.y).toBe(
    layout.positions.get("unrelated-two")!.y,
  );
  expect(layout.positions.get("unrelated-one")!.x).not.toBe(
    layout.positions.get("unrelated-two")!.x,
  );
  noOverlap(layout.positions);
});

it("uses saved creation order to seed branches rather than opaque identity order", () => {
  const earlier = {
    ...node("zz-hash", "work", "Earlier analysis"),
    created_at: "2026-01-01",
  };
  const later = {
    ...node("aa-hash", "work", "Later analysis"),
    created_at: "2026-01-02",
  };
  const value = graph(
    [node("start"), later, earlier, node("merge")],
    [
      edge("start", earlier.id),
      edge("start", later.id),
      edge(earlier.id, "merge"),
      edge(later.id, "merge"),
    ],
  );
  const layout = layoutResearchPath(value);
  expect(layout.positions.get(earlier.id)!.y).toBeLessThan(
    layout.positions.get(later.id)!.y,
  );
  const reordered = layoutResearchPath({
    ...value,
    nodes: [...value.nodes].reverse(),
  });
  expect(reordered.positions).toEqual(layout.positions);
});

it("routes adjacent branch and merge edges directly through the middle gutter without enclosing boxes", () => {
  const value = graph(
    [node("start"), node("first"), node("second"), node("merge")],
    [
      edge("start", "first"),
      edge("start", "second"),
      edge("first", "merge"),
      edge("second", "merge"),
    ],
  );
  const layout = layoutResearchPath(value);
  for (const e of value.edges) {
    const p = layout.paths.get(e.id)!;
    const a = layout.positions.get(e.source)!,
      b = layout.positions.get(e.target)!;
    expect(p.match(/[A-Z]/g)).toEqual(["M", "C"]);
    const numbers = p.match(/-?\d+(?:\.\d+)?/g)!.map(Number);
    expect(numbers[0]).toBe(a.x + a.width);
    expect(numbers.at(-2)).toBe(b.x);
    expect(numbers[2]).toBe((a.x + a.width + b.x) / 2);
    expect(numbers[4]).toBe(numbers[2]);
    expect(numbers[3]).toBe(numbers[1]);
    expect(numbers[5]).toBe(numbers[7]);
  }
  expect(layout.paths.get("start:first:uses")!.split(" C")[0]).not.toBe(
    layout.paths.get("start:second:uses")!.split(" C")[0],
  );
});

it.each(["start", "end"] as const)(
  "keeps a cross-column comparison on the clear %s level before considering a midpoint detour",
  (level) => {
    const original = { ...node("original"), created_at: "2026-01-01" };
    const reason = { ...node("reason", "finding"), role: "reason" as const };
    const value = graph(
      [
        original,
        { ...node("audit-a"), created_at: "2026-01-02" },
        { ...node("audit-b"), created_at: "2026-01-03" },
        node("followup"),
        { ...node("comparison"), role: "comparison" },
        reason,
      ],
      [
        edge("original", "reason", "basis"),
        edge("audit-a", "reason", "basis"),
        edge("audit-b", "reason", "basis"),
        edge("reason", "followup", "motivates"),
        edge("original", "comparison"),
        edge("followup", "comparison"),
      ],
    );
    const options = { attachments: new Map([["reason", "followup"]]) };
    const first = layoutResearchPath(value, new Map(), options);
    const previous = new Map(first.positions);
    {
      for (const [id, y] of (level === "end"
        ? [
            ["original", 300],
            ["audit-a", 40],
            ["audit-b", 162],
            ["followup", 250],
            ["reason", 250 + previous.get("followup")!.height],
            ["comparison", 40],
          ]
        : [
            ["original", 40],
            ["audit-a", 162],
            ["audit-b", 284],
            ["followup", 300],
            ["reason", 300 + previous.get("followup")!.height],
            ["comparison", 450],
          ]) as readonly (readonly [string, number])[])
        previous.set(id, { ...previous.get(id)!, y });
    }
    const layout = layoutResearchPath(value, previous, options);
    const middle = layout.positions.get("followup")!;
    const note = layout.positions.get("reason")!;
    const path = layout.paths.get("original:comparison:uses")!;
    const start = path
      .match(/^M ([\d.]+) ([\d.]+)/)!
      .slice(1)
      .map(Number);
    const end = path
      .match(/L ([\d.]+) ([\d.]+)$/)!
      .slice(1)
      .map(Number);
    if (level === "start") expect(start[1]).toBeLessThan(middle.y);
    else {
      expect(start[1]).toBeGreaterThan(middle.y);
      expect(start[1]).toBeLessThan(note.y + note.height);
      expect(end[1]).toBeLessThan(middle.y);
    }
    let current = { x: 0, y: 0 };
    let horizontal: number | undefined;
    for (const command of path.match(/[MLQ][^MLQ]*/g) ?? []) {
      const numbers = command.slice(1).trim().split(/\s+/).map(Number);
      const next = { x: numbers.at(-2)!, y: numbers.at(-1)! };
      if (
        command[0] === "L" &&
        current.y === next.y &&
        Math.min(current.x, next.x) < middle.x &&
        Math.max(current.x, next.x) > middle.x + middle.width
      )
        horizontal = next.y;
      current = next;
    }
    expect(horizontal).toBe(level === "start" ? start[1] : end[1]);
    noOverlap(layout.positions);
  },
);

it("separates cross-column destination gutters in endpoint order without sharing a vertical run", () => {
  const value = graph(
    [node("source"), node("middle"), node("upper"), node("lower")],
    [
      edge("source", "middle"),
      edge("middle", "upper"),
      edge("middle", "lower"),
      edge("source", "upper"),
      edge("source", "lower"),
    ],
  );
  const previous = new Map(layoutResearchPath(value).positions);
  for (const [id, y] of [
    ["source", 40],
    ["middle", 250],
    ["upper", 400],
    ["lower", 530],
  ] as const)
    previous.set(id, { ...previous.get(id)!, y });
  const layout = layoutResearchPath(value, previous);
  const gutter = (id: string) => {
    const path = layout.paths.get(`source:${id}:uses`)!;
    let current = { x: 0, y: 0 };
    const vertical: { x: number; length: number }[] = [];
    for (const command of path.match(/[MLQ][^MLQ]*/g) ?? []) {
      const values = command.slice(1).trim().split(/\s+/).map(Number);
      const next = { x: values.at(-2)!, y: values.at(-1)! };
      if (
        command[0] === "L" &&
        next.x === current.x &&
        next.x >
          layout.positions.get("middle")!.x +
            layout.positions.get("middle")!.width
      )
        vertical.push({ x: next.x, length: Math.abs(next.y - current.y) });
      current = next;
    }
    return vertical.sort((a, b) => b.length - a.length)[0].x;
  };
  const targets = ["upper", "lower"].sort(
    (a, b) => layout.positions.get(a)!.y - layout.positions.get(b)!.y,
  );
  expect(gutter(targets[0])).toBeGreaterThan(gutter(targets[1]));
  expect(gutter(targets[0]) - gutter(targets[1])).toBe(8);
  expect(
    layoutResearchPath(
      { ...value, edges: [...value.edges].reverse() },
      previous,
    ).paths,
  ).toEqual(layout.paths);
  noOverlap(layout.positions);
});
