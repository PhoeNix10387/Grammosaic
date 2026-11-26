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
) {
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
      const title = cardLines(node.title, 15) * 15 * 1.55;
      const question = node.summary
        ? cardLines(node.summary, 12) * 12 * 1.6 + 8
        : 0;
      const control = graph.childrenOf.has(node.id) ? 28 : 0;
      const work = workRows.has(node.id) ? 28 + workRows.get(node.id)! * 44 : 0;
      return {
        width: pathNodeWidth,
        // Match the card's padding and border and allow for wrapping at word boundaries.
        height: Math.ceil(28 + title + question + control + work + 2),
      };
    },
  });
  orderBranches(graph, layout.positions, previous);
  layout.paths = routeActivityEdges(graph.value.edges, layout.positions);
  if (layout.paths.size < graph.value.edges.length) {
    const remaining = graph.value.edges.filter(
      (edge) => !layout.paths.has(edge.id),
    );
    for (const [id, path] of edgePaths(
      { ...graph.value, edges: remaining },
      layout.positions,
    ))
      layout.paths.set(id, path);
  }
  return layout;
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

function cardLines(text: string, fontSize: number) {
  const availableWidth = pathNodeWidth - 34;
  const width = [...text].reduce(
    (total, character) =>
      total + fontSize * (character.charCodeAt(0) > 255 ? 1 : 0.6),
    0,
  );
  return width > availableWidth ? 2 : 1;
}
