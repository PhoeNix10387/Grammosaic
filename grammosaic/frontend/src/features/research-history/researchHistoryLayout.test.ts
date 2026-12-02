import { expect, it } from "vitest";
import type { PathPosition } from "./researchPathLayout";
import { activityGraph, analysisTracks } from "./researchHistoryProjection";
import { layoutActivityGraph } from "./researchHistoryLayout";
import { pluralityActivities } from "./researchHistoryLayout.fixtures";

function expectNoOverlap(positions: ReadonlyMap<string, PathPosition>) {
  const cards = [...positions.values()];
  for (let a = 0; a < cards.length; a++)
    for (let b = a + 1; b < cards.length; b++) {
      const first = cards[a],
        second = cards[b];
      expect(
        first.x + first.width <= second.x ||
          second.x + second.width <= first.x ||
          first.y + first.height <= second.y ||
          second.y + second.height <= first.y,
      ).toBe(true);
    }
}

it("expands the seven saved activities into real parallel work branches with space for their original prose", () => {
  const graph = activityGraph(pluralityActivities);
  const layout = layoutActivityGraph(graph);
  const root = layout.positions.get("question")!;
  const branches = pluralityActivities
    .slice(1)
    .map(({ id }) => layout.positions.get(id)!);
  expect(graph.value.nodes.every((node) => node.kind === "work")).toBe(true);
  expect(
    graph.value.nodes.map(({ title, summary }) => [title, summary]),
  ).toEqual(
    pluralityActivities.map(({ title, question }) => [title, question]),
  );
  expect(layout.positions.size).toBe(7);
  expect(new Set(branches.map(({ x }) => x)).size).toBe(1);
  expect(branches.every(({ x }) => x > root.x)).toBe(true);
  expect(new Set(branches.map(({ y }) => y)).size).toBe(6);
  const branchCenters = branches.map(
    (position) => position.y + position.height / 2,
  );
  expect(root.y + root.height / 2).toBeGreaterThan(Math.min(...branchCenters));
  expect(root.y + root.height / 2).toBeLessThan(Math.max(...branchCenters));
  const oneLineProseHeight = 15 * 1.55 + 12 * 1.6 + 26 + 8 + 2;
  expect(branches.every(({ height }) => height >= oneLineProseHeight)).toBe(
    true,
  );
  expect(branches.some(({ height }) => height < 120)).toBe(true);
  expect(new Set(branches.map(({ height }) => height)).size).toBeGreaterThan(1);
  expect(root.height).toBeGreaterThanOrEqual(oneLineProseHeight + 28);
  expectNoOverlap(layout.positions);
  expect(layout.paths.size).toBe(6);
  expect(graph.edges.map(({ kind }) => kind)).toEqual([
    "contrast",
    "contrast",
    "contrast",
    "progression",
    "progression",
    "progression",
  ]);
  expect(graph.edges.flatMap(({ relations }) => relations)).toHaveLength(6);
});

it("places a real child correction after its actual sibling source and leaves parallel comparisons beside their question", () => {
  const activities = pluralityActivities.map((activity) =>
    activity.id === "strategy"
      ? {
          ...activity,
          relations: [
            {
              target_id: "slavery",
              kind: "correction" as const,
              record_id: "expert-correction",
            },
          ],
        }
      : activity,
  );
  const graph = activityGraph(activities);
  expect(graph.orderingEdges).toContainEqual({
    source: "slavery",
    target: "strategy",
  });
  const layout = layoutActivityGraph(graph);
  const position = (id: string) => layout.positions.get(id)!;
  expect(position("strategy").x).toBeGreaterThan(position("slavery").x);
  expect(position("free").x).toBe(position("coding").x);
  expect(position("history").x).toBe(position("slavery").x);
  expect(graph.value.edges).toHaveLength(6);
  expectNoOverlap(layout.positions);
  const refreshed = layoutActivityGraph(
    activityGraph(activities),
    layout.positions,
  );
  expect(refreshed.positions).toEqual(layout.positions);
});

it("uses hierarchy only for placement and expands only the selected real group", () => {
  const activities = [
    ...pluralityActivities,
    { ...pluralityActivities[0], id: "other", title: "独立问题" },
    {
      ...pluralityActivities[1],
      id: "other-child",
      parent_id: "other",
      relations: [],
    },
  ];
  const graph = activityGraph(activities, new Map([["other", false]]));
  expect(graph.value.nodes.map(({ id }) => id)).not.toContain("other-child");
  expect(graph.value.nodes.map(({ id }) => id)).toContain("other");
  expect(graph.value.edges).toHaveLength(6);
  expectNoOverlap(layoutActivityGraph(graph).positions);
  const hierarchyOnly = activityGraph(
    activities.map((activity) => ({ ...activity, relations: [] })),
    new Map([["other", false]]),
  );
  expect(hierarchyOnly.value.edges).toHaveLength(0);
  const layout = layoutActivityGraph(hierarchyOnly);
  expect(layout.positions.get("free")!.x).toBeGreaterThan(
    layout.positions.get("question")!.x,
  );
  expect(layout.paths.size).toBe(0);
  expectNoOverlap(layout.positions);
});

it("routes reverse and parallel relations on distinct ports without changing their identity", () => {
  const base = pluralityActivities[0];
  const first = {
    ...base,
    id: "one",
    parent_id: null,
    relations: [
      { target_id: "two", kind: "correction" as const, record_id: "reason-a" },
    ],
  };
  const second = {
    ...base,
    id: "two",
    parent_id: null,
    relations: [
      { target_id: "one", kind: "progression" as const, record_id: "reason-b" },
      { target_id: "one", kind: "contrast" as const, record_id: "reason-c" },
    ],
  };
  const graph = activityGraph([first, second]);
  const layout = layoutActivityGraph(graph);
  expect(layout.paths.size).toBe(3);
  expect(new Set(layout.paths.values()).size).toBe(3);
  for (const { edge } of graph.edges) {
    const path = layout.paths.get(edge.id)!;
    const ends = path.match(
      /^M ([\d.\-]+) ([\d.\-]+).*L ([\d.\-]+) ([\d.\-]+)$/,
    )!;
    expect(ends).toBeTruthy();
    for (const [id, x, y] of [
      [edge.source, Number(ends[1]), Number(ends[2])],
      [edge.target, Number(ends[3]), Number(ends[4])],
    ] as const) {
      const n = layout.positions.get(id)!;
      expect(
        x >= n.x && x <= n.x + n.width && y >= n.y && y <= n.y + n.height,
      ).toBe(true);
      expect(
        x === n.x || x === n.x + n.width || y === n.y || y === n.y + n.height,
      ).toBe(true);
    }
  }
  expect(layoutActivityGraph(activityGraph([second, first])).paths).toEqual(
    layout.paths,
  );
});

it("reserves space for expanded work while retaining every relationship", () => {
  const graph = activityGraph(pluralityActivities);
  const collapsed = layoutActivityGraph(graph, new Map(), new Map([["strategy", 0]]));
  const expanded = layoutActivityGraph(graph, collapsed.positions, new Map([["strategy", 5]]));
  expect(expanded.positions.get("strategy")!.height).toBeGreaterThan(collapsed.positions.get("strategy")!.height);
  expectNoOverlap(expanded.positions);
  expect([...expanded.paths.keys()].sort()).toEqual([...collapsed.paths.keys()].sort());
});

it("keeps analyses on their saved branches while the second branch gains another method", () => {
  const items = pluralityActivities.slice(0, 4);
  const [a, b, c] = activityGraph(items).value.nodes;
  const view = (second: (typeof a)[]) => {
    const methods = new Map([[items[1].id, [a]], [items[2].id, second]]);
    const tracks = analysisTracks(items, methods, "unassigned")!;
    const graph = activityGraph(tracks.activities);
    return { tracks, layout: layoutActivityGraph(graph, new Map(), new Map(), methods, true) };
  };
  const before = view([b]), after = view([b, c]);
  expect(after.tracks.visible.has(items[3].id)).toBe(false);
  expect(after.layout.positions.get(items[1].id)).toEqual(before.layout.positions.get(items[1].id));
  expectNoOverlap(after.layout.positions);
});

it("routes hierarchy and scientific relations together and only draws each parent-child pair once", () => {
  const [parent, first, second] = pluralityActivities;
  const graph = activityGraph([parent, { ...first, relations: [] }, {
    ...second, relations: [{ kind: "progression", target_id: parent.id, record_id: "observed" }],
  }]);
  const layout = layoutActivityGraph(graph);
  expect(layout.containment.map(e => [e.source, e.target])).toEqual([[parent.id, first.id]]);
  const structural = [...layout.membershipPaths.values()][0];
  const scientific = [...layout.paths.values()][0];
  const port = (path: string) => path.split(/ [LQ] /)[0];
  expect(port(structural)).not.toBe(port(scientific));
});

it("keeps a full routing gutter after a wide root that contains a model", () => {
  const [root, child] = pluralityActivities;
  const graph = activityGraph([root, child]);
  const { positions } = layoutActivityGraph(graph, undefined, undefined, new Map([[root.id, [{}]]]), true);
  const a = positions.get(root.id)!, b = positions.get(child.id)!;
  expect(b.x - a.x - a.width).toBeGreaterThanOrEqual(64);
  expect(a.y + a.height / 2).toBeCloseTo(b.y + b.height / 2);
});

it("omits a redundant long membership line when the next step is reached from a sibling", () => {
  const [root, a, b] = pluralityActivities;
  const graph = activityGraph([root, { ...a, relations: [] }, {
    ...b, relations: [{ kind: "progression", target_id: a.id, record_id: "reason" }],
  }]);
  const layout = layoutActivityGraph(graph);
  expect(layout.containment.map(e => [e.source, e.target])).toEqual([[root.id, a.id]]);
  expect(layout.paths.size).toBe(1);
});

it("joins sibling membership lines once in a free gutter, keeping scientific arrows independently readable", () => {
  const [root, a, b] = pluralityActivities.map(activity => ({ ...activity, relations: [] }));
  const plain = layoutActivityGraph(activityGraph([root, a, b]));
  expect([...plain.stems.keys()]).toEqual(["bracket:" + root.id]);
  expect(plain.containment).toHaveLength(2);
  const mixed = layoutActivityGraph(activityGraph([root, a, {
    ...b, relations: [{ target_id: root.id, kind: "progression", record_id: "basis" }],
  }]));
  expect(mixed.stems.size).toBe(1);
  expect(mixed.stems.has("bracket:" + root.id)).toBe(false);
  expect(mixed.paths.size).toBe(1);
});
