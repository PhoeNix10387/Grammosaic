import { routeActivityEdges } from "./activityEdgeRoutes";
import {
  edgePaths,
  layoutResearchPath,
  pathNodeWidth,
  type PathPosition,
} from "./researchPathLayout";
import type { activityGraph } from "./researchHistoryProjection";

/** Adapt activity cards and hierarchy to the shared graph router, without adding visible edges. */
export function layoutActivityGraph(
  graph: ReturnType<typeof activityGraph>,
  previous: ReadonlyMap<string, PathPosition> = new Map(),
  workRows: ReadonlyMap<string, number> = new Map(),
  methods?: ReadonlyMap<string, readonly unknown[]>,
  compact = false,
  revisions: ReadonlySet<string> = new Set(),
  measured: ReadonlyMap<string, { width: number; height: number }> = new Map(),
) {
  const changes = new Map(graph.groups.flatMap(g => g.members.map(({activity}) => [activity.id, activity.reviewed_change] as const)));
  const ordering = new Map(
    [...graph.orderingEdges, ...graph.hierarchyEdges].map((edge) => [
      JSON.stringify([edge.source, edge.target]),
      edge,
    ]),
  );
  // Place cards using semantic ranks first; draw only after row order is settled.
  const layout = layoutResearchPath({ ...graph.value, edges: [] }, previous, {
    orderingEdges: [...ordering.values()],
    nodeSize(node) {
      const root = !graph.parentOf.has(node.id);
      const width = graph.value.nodes.length === 1 ? 526 : compact ? (root ? 368 : 374) : pathNodeWidth;
      const actual = measured.get(node.id);
      if (actual?.width === width) return { width, height: actual.height };
      const heading = root ? 25 : 17;
      const title = cardLines(node.title, heading) * heading * 1.5;
      const question = node.summary
        ? cardLines(node.summary, root ? 13 : 12, root ? 4 : 2) * (root ? 21 : 19.2) + 8
        : 0;
      const change = changes.get(node.id);
      const control = graph.childrenOf.has(node.id) || workRows.has(node.id) || change ? 28 : 0;
      const current = change ? cardLines(change.title, 14, 5) * 22 + 10 : question;
      const expanded = change && revisions.has(node.id) ? 96 + cardLines(change.previous_title || change.previous, 13, 4) * 21 : 0;
      const methodCount = methods?.get(node.id)?.length ?? 0;
      const methodRows = methodCount ? methodCount * 43 + 24 : 0;
      const work = workRows.has(node.id) ? workRows.get(node.id)! * 44 : 0;
      return {
        width,
        // Match the card's padding and border and allow for wrapping at word boundaries.
        height: Math.ceil(28 + title + current + control + work + methodRows + expanded + 2),
      };
    },
  });
  orderBranches(graph, layout.positions, previous);
  // Pack whole subtrees into separate lanes. A new result grows its own lane in place.
  if (compact) {
    let nextY = 40;
    const widths: number[] = [];
    for (const group of graph.groups) for (const { activity, depth } of group.members) {
      if (layout.positions.has(activity.id))
        widths[depth] = Math.max(widths[depth] ?? 0, layout.positions.get(activity.id)!.width);
    }
    const columnX: number[] = [40];
    for (const width of widths) columnX.push(columnX[columnX.length - 1] + width + 64);
    function place(id: string, depth: number): string[] {
      const box = layout.positions.get(id);
      if (!box) return [];
      const start = nextY;
      const descendants = (graph.childrenOf.get(id) ?? []).flatMap(child => place(child.id, depth + 1));
      const childrenHeight = descendants.length ? nextY - start - 36 : 0;
      const span = Math.max(box.height, childrenHeight);
      if (childrenHeight && box.height > childrenHeight) {
        for (const child of descendants) {
          const position = layout.positions.get(child)!;
          layout.positions.set(child, { ...position, y: position.y + (box.height - childrenHeight) / 2 });
        }
      }
      layout.positions.set(id, { ...box,
        x: columnX[depth], column: depth, y: start + (span - box.height) / 2 });
      nextY = start + span + 36;
      return [id, ...descendants];
    }
    for (const group of graph.groups) place(group.root.id, 0);
  }
  // Ownership gets a plain line only when no scientific relation already joins the endpoints.
  // Allocate both kinds together so they also share port spacing and obstacle avoidance.
  const scientific = graph.value.edges;
  const pair = (a: string, b: string) => JSON.stringify([a, b].sort());
  const linked = new Set(scientific.map(e => pair(e.source, e.target)));
  const continuedFromSibling = new Set(graph.edges.filter(({ kind, edge }) =>
    kind !== "contrast" && graph.parentOf.get(edge.source) === graph.parentOf.get(edge.target)
  ).map(({ edge }) => edge.target));
  const containment = graph.hierarchyEdges.filter(e => {
    if (linked.has(pair(e.source, e.target))) return false;
    // A later step already reached from a sibling needs no long wire back to the group heading.
    const span = Math.abs(layout.positions.get(e.target)!.column - layout.positions.get(e.source)!.column);
    return span <= 1 || !continuedFromSibling.has(e.target);
  })
    .map(e => ({ ...e, id: "contains:" + pair(e.source, e.target), kind: "uses" as const, label: "", reason: "" }));
  const edges = [...scientific, ...containment];
  const routes = routeActivityEdges(edges, layout.positions);
  const missing = edges.filter(e => !routes.has(e.id));
  if (missing.length) {
    for (const [id, path] of edgePaths({ ...graph.value, edges: missing }, layout.positions)) routes.set(id, path);
  }
  const pathsFor = (items: typeof scientific) => new Map(items.map(e => [e.id, routes.get(e.id)!]));
  const membershipPaths = pathsFor(containment);
  // Share a spine only in a free gutter. Other relations retain their negotiated ports.
  const stems = new Map(membershipPaths);
  const parents = new Set(containment.map(e => e.source));
  for (const id of parents) {
    const parent = layout.positions.get(id)!;
    const group = containment.filter(e => e.source === id && layout.positions.get(e.target)!.column === parent.column + 1);
    if (group.length < 2) continue;
    const members = new Set(group.map(e => e.id));
    const busyGutter = edges.some(e => {
      if (members.has(e.id)) return false;
      const a = layout.positions.get(e.source)!.column, b = layout.positions.get(e.target)!.column;
      return (Math.min(a, b) <= parent.column && Math.max(a, b) > parent.column) || (a === parent.column && b === a);
    });
    if (busyGutter) continue;
    const children = group.map(e => layout.positions.get(e.target)!);
    const right = parent.x + parent.width, left = children[0].x;
    const spine = (left + right) / 2;
    if ([...layout.positions.values()].some(n => n.column === parent.column && n.x + n.width >= spine)) continue;
    const y = parent.y + parent.height / 2;
    const rows = children.map(n => n.y + n.height / 2);
    const strokes = [
      `M ${right} ${y} H ${spine}`,
      `M ${spine} ${Math.min(y, ...rows)} V ${Math.max(y, ...rows)}`,
      ...rows.map(row => `M ${spine} ${row} H ${left}`),
    ];
    for (const e of group) stems.delete(e.id);
    stems.set("bracket:" + id, strokes.join(" "));
  }
  return { ...layout, paths: pathsFor(scientific), containment, membershipPaths, stems };

}

/** Compare order at each layer boundary, including long links through intermediate layers.
 * Never permute established rows when the live graph grows. */
function orderBranches(
  graph: ReturnType<typeof activityGraph>,
  positions: Map<string, PathPosition>,
  previous: ReadonlyMap<string, PathPosition>,
) {
  const columns = new Map<number, string[]>();
  for (const [id, p] of positions) {
    if (!columns.has(p.column)) columns.set(p.column, []);
    columns.get(p.column)!.push(id);
  }
  for (const ids of columns.values())
    ids.sort((a, b) => positions.get(a)!.y - positions.get(b)!.y);
  const center = (id: string) => {
    const p = positions.get(id)!;
    return p.y + p.height / 2;
  };
  function cost() {
    const gutters = new Map<number, { start: number; end: number }[]>();
    let score = 0;
    for (const { edge } of graph.edges) {
      const a = positions.get(edge.source)!,
        b = positions.get(edge.target)!;
      const ay = center(edge.source),
        by = center(edge.target);
      const span = b.column - a.column;
      score += Math.abs(ay - by) * 0.001;
      if (!span) {
        // A same-layer comparison can run directly between adjacent cards.
        const ids = columns.get(a.column)!;
        score += Math.max(
          0,
          Math.abs(ids.indexOf(edge.source) - ids.indexOf(edge.target)) - 1,
        );
        continue;
      }
      const yAt = (k: number) => ay + ((by - ay) * (k - a.column)) / span;
      for (
        let c = Math.min(a.column, b.column);
        c < Math.max(a.column, b.column);
        c++
      ) {
        const start = yAt(c),
          end = yAt(c + 1);
        const links = gutters.get(c) ?? [];
        for (const prev of links)
          if ((prev.start - start) * (prev.end - end) < 0) score++;
        links.push({ start, end });
        gutters.set(c, links);
      }
    }
    return score;
  }
  let best = cost();
  for (let sweep = 0; sweep < 4; sweep++) {
    let improved = false;
    for (const ids of sweep % 2
      ? [...columns.values()].reverse()
      : columns.values()) {
      for (let i = 0; i + 1 < ids.length; i++) {
        const pair = ids.slice(i, i + 2);
        const original = pair.map((id) => positions.get(id)!);
        if (pair.some((id) => previous.has(id))) continue;
        const [first, second] = original;
        const gap = second.y - first.y - first.height;
        if (gap < 0 || gap > 25) continue;
        [ids[i], ids[i + 1]] = [ids[i + 1], ids[i]];
        positions.set(pair[1], { ...second, y: first.y });
        positions.set(pair[0], { ...first, y: first.y + second.height + gap });
        const next = cost();
        if (next < best) {
          best = next;
          improved = true;
        } else {
          [ids[i], ids[i + 1]] = pair;
          pair.forEach((id, index) => positions.set(id, original[index]));
        }
      }
    }
    if (!improved) break;
  }
}

function cardLines(text: string, fontSize: number, limit = 2) {
  const availableWidth = pathNodeWidth - 34;
  const width = [...text].reduce(
    (total, character) =>
      total + fontSize * (character.charCodeAt(0) > 255 ? 1 : 0.6),
    0,
  );
  return Math.max(1, Math.min(limit, Math.ceil(width / availableWidth)));
}
