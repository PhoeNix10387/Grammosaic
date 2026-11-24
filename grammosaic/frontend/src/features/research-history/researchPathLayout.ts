import type { ResearchPath, PathNode } from "../../shared/api/workspace";

export const pathNodeWidth = 320;
export const pathNodeHeight = 88;
const columnGap = 64;
const rowGap = 24;
const attachmentGap = 14;
const margin = 40;
export type PathPosition = {
  x: number;
  y: number;
  column: number;
  width: number;
  height: number;
};
export type PathLayout = {
  positions: Map<string, PathPosition>;
  width: number;
  height: number;
  paths: Map<string, string>;
  independentIds: ReadonlySet<string>;
};
export type PathLayoutOptions = {
  nodeSize?: (node: PathNode) => Pick<PathPosition, "width" | "height">;
  orderingEdges?: readonly { source: string; target: string }[];
  attachments?: ReadonlyMap<string, string>;
  anchorId?: string;
  localAnchor?: string;
};
type Link = { source: string; target: string };
type Block = { id: string; members: string[]; height: number; column: number };
type Point = { x: number; y: number };
const median = (values: number[]) => {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
};

function size(node: PathNode) {
  if (node.role === "reason") return { width: pathNodeWidth, height: 80 };
  // Approximate 15px text within the node’s padded content width, including wide CJK glyphs.
  // Status/count text has a reserved line and never affects geometry on refresh.
  const lines = (text: string) =>
    Math.max(
      1,
      text
        .split("\n")
        .reduce(
          (sum, line) =>
            sum +
            Math.max(
              1,
              Math.ceil(
                [...line].reduce(
                  (width, c) => width + (c.charCodeAt(0) > 255 ? 15 : 8),
                  0,
                ) / (pathNodeWidth - 32),
              ),
            ),
          0,
        ),
    );
  const displayTitle =
    node.kind === "finding" ? node.summary || node.title : node.title;
  const titleLines = Math.min(4, lines(displayTitle));
  const summaryVisible =
    node.kind !== "finding" &&
    !!node.summary &&
    !["代码运行及原产物", "原模型运行与保存产物", "原测量与保存范围"].includes(
      node.summary,
    );
  return {
    width: pathNodeWidth,
    height: Math.max(
      node.kind === "work" ? pathNodeHeight : 72,
      49 +
        titleLines * (node.kind === "finding" ? 20 : 21) +
        (summaryVisible ? 24 : 0),
    ),
  };
}

function inferredOrder(value: ResearchPath): Link[] {
  const work = new Set(
    value.nodes.filter((n) => n.kind === "work").map((n) => n.id),
  );
  const edges = value.edges;
  const result = edges.filter(
    (e) => work.has(e.source) && work.has(e.target) && e.kind !== "basis",
  );
  const links: Link[] = [...result];
  for (const edge of edges) {
    if (!work.has(edge.source) || work.has(edge.target)) continue;
    for (const next of edges) {
      if (next.source !== edge.target || !work.has(next.target)) continue;
      if (
        (edge.kind === "basis" && next.kind === "motivates") ||
        (edge.kind === "uses" && next.kind === "uses")
      )
        links.push({ source: edge.source, target: next.target });
    }
  }
  return links;
}

/** Longest-path ranks of the SCC condensation; actual arrows are never reversed. */
function dependencyRanks(ids: string[], links: Link[]) {
  const outgoing = new Map(ids.map((id) => [id, [] as string[]]));
  for (const e of links) outgoing.get(e.source)?.push(e.target);
  const index = new Map<string, number>(),
    low = new Map<string, number>();
  const stack: string[] = [],
    stacked = new Set<string>(),
    components: string[][] = [];
  let sequence = 0;
  function visit(id: string) {
    index.set(id, sequence);
    low.set(id, sequence++);
    stack.push(id);
    stacked.add(id);
    for (const next of [...(outgoing.get(id) ?? [])].sort()) {
      if (!index.has(next)) {
        visit(next);
        low.set(id, Math.min(low.get(id)!, low.get(next)!));
      } else if (stacked.has(next))
        low.set(id, Math.min(low.get(id)!, index.get(next)!));
    }
    if (low.get(id) !== index.get(id)) return;
    const members: string[] = [];
    let member: string;
    do {
      member = stack.pop()!;
      stacked.delete(member);
      members.push(member);
    } while (member !== id);
    components.push(members.sort());
  }
  ids.forEach((id) => {
    if (!index.has(id)) visit(id);
  });
  const component = new Map(
    components.flatMap((members, i) => members.map((id) => [id, i] as const)),
  );
  const parents = components.map(() => new Set<number>());
  for (const e of links) {
    const a = component.get(e.source)!,
      b = component.get(e.target)!;
    if (a !== b) parents[b].add(a);
  }
  const ranks = new Map<number, number>();
  function rank(c: number): number {
    if (!ranks.has(c))
      ranks.set(
        c,
        parents[c].size ? 1 + Math.max(...[...parents[c]].map(rank)) : 0,
      );
    return ranks.get(c)!;
  }
  return new Map(ids.map((id) => [id, rank(component.get(id)!)]));
}

/** Two-sided least-squares compaction subject to actual heights and the minimum gap. */
function compactColumn(blocks: Block[], centers: number[]) {
  let offset = 0;
  const offsets = blocks.map((b) => {
    const value = offset;
    offset += b.height + rowGap;
    return value;
  });
  const pools: { first: number; last: number; sum: number; count: number }[] =
    [];
  blocks.forEach((b, i) => {
    pools.push({
      first: i,
      last: i,
      sum: centers[i] - b.height / 2 - offsets[i],
      count: 1,
    });
    while (pools.length > 1) {
      const a = pools[pools.length - 2],
        z = pools[pools.length - 1];
      if (a.sum / a.count <= z.sum / z.count) break;
      pools.splice(-2, 2, {
        first: a.first,
        last: z.last,
        sum: a.sum + z.sum,
        count: a.count + z.count,
      });
    }
  });
  const positions = new Map<string, number>();
  for (const pool of pools)
    for (let i = pool.first; i <= pool.last; i++)
      positions.set(
        blocks[i].id,
        Math.max(margin, pool.sum / pool.count) + offsets[i],
      );
  return positions;
}

/** Work-first layout. Saved coordinates are preferences, never dependency authority. */
export function layoutResearchPath(
  value: ResearchPath,
  previous: ReadonlyMap<string, PathPosition> = new Map(),
  options: PathLayoutOptions = {},
): PathLayout {
  if (
    options.localAnchor &&
    value.nodes.some((n) => n.id === options.localAnchor)
  )
    return layoutLocal(value, previous, options);
  const byId = new Map(value.nodes.map((n) => [n.id, n]));
  const nodes = [...byId.values()].sort((a, b) => a.id.localeCompare(b.id));
  const attachment = new Map<string, string>();
  for (const [id, owner] of options.attachments ?? [])
    if (
      id !== owner &&
      byId.has(id) &&
      byId.get(owner)?.kind === "work" &&
      byId.get(id)?.kind !== "work"
    )
      attachment.set(id, owner);
  // Local findings and materials reserve room in a real work block. A shared
  // object has one location; it does not chain its consumers into a fake order.
  if (!options.attachments)
    for (const node of nodes) {
      if (node.kind === "work" || attachment.has(node.id)) continue;
      const relevant = value.edges.filter(
        (e) => e.source === node.id || e.target === node.id,
      );
      const motivated = relevant.find(
        (e) =>
          e.source === node.id &&
          e.kind === "motivates" &&
          byId.get(e.target)?.kind === "work",
      );
      const neighbors = [
        ...new Set(
          relevant.flatMap((e) => {
            const other = e.source === node.id ? e.target : e.source;
            return byId.get(other)?.kind === "work" ? [other] : [];
          }),
        ),
      ].sort();
      if (motivated || neighbors.length)
        attachment.set(node.id, motivated?.target ?? neighbors[0]);
    }
  const owners = nodes.filter((n) => !attachment.has(n.id)).map((n) => n.id);
  const ownerSet = new Set(owners);
  const links = (options.orderingEdges ?? inferredOrder(value)).filter(
    (e) => ownerSet.has(e.source) && ownerSet.has(e.target),
  );
  const ranks = dependencyRanks(owners, links);
  // A short terminal branch may join its actual successor immediately before
  // that successor. This is display alignment, never an inferred time relation.
  for (const id of [...owners].sort((a, b) => ranks.get(b)! - ranks.get(a)!)) {
    const next = [
      ...new Set(
        links
          .filter((e) => e.source === id && e.target !== id)
          .map((e) => e.target),
      ),
    ];
    if (next.length === 1 && ranks.get(next[0])! > ranks.get(id)! + 1)
      ranks.set(id, ranks.get(next[0])! - 1);
  }
  const connected = new Set(links.flatMap((e) => [e.source, e.target]));
  const gapBefore = (id: string) =>
    byId.get(id)?.role === "reason" ? 0 : attachmentGap;
  const sizes = new Map(nodes.map((n) => [n.id, (options.nodeSize ?? size)(n)]));
  const allBlocks = owners.map((id): Block => {
    const members = [
      id,
      ...[...attachment]
        .filter(([, owner]) => owner === id)
        .map(([child]) => child)
        .sort(),
    ];
    return {
      id,
      members,
      column: ranks.get(id)!,
      height: members.reduce(
        (sum, m, i) => sum + sizes.get(m)!.height + (i ? gapBefore(m) : 0),
        0,
      ),
    };
  });
  const blocks = allBlocks.filter((b) => connected.has(b.id));
  const independent = allBlocks.filter((b) => !connected.has(b.id));
  const independentIds = new Set(independent.map((b) => b.id));
  const blockMap = new Map(blocks.map((b) => [b.id, b]));
  const columns: Block[][] = [];
  for (const block of blocks) (columns[block.column] ??= []).push(block);
  const compare = (a: Block, b: Block) => {
    const pa = previous.get(a.id),
      pb = previous.get(b.id);
    if (pa?.column === a.column && pb?.column === b.column)
      return pa.y - pb.y || a.id.localeCompare(b.id);
    const na = byId.get(a.id)!,
      nb = byId.get(b.id)!;
    return (
      (na.created_at ?? "\uffff").localeCompare(nb.created_at ?? "\uffff") ||
      na.title.localeCompare(nb.title) ||
      a.id.localeCompare(b.id)
    );
  };
  columns.forEach((column) => column.sort(compare));
  const order = () =>
    new Map(
      columns.flatMap((column) => column.map((b, i) => [b.id, i] as const)),
    );
  function crossings() {
    const at = order();
    let count = 0;
    for (let i = 0; i < links.length; i++)
      for (let j = i + 1; j < links.length; j++) {
        const a = links[i],
          b = links[j];
        if (
          ranks.get(a.source) === ranks.get(b.source) &&
          ranks.get(a.target) === ranks.get(b.target) &&
          (at.get(a.source)! - at.get(b.source)!) *
            (at.get(a.target)! - at.get(b.target)!) <
            0
        )
          count++;
      }
    return count;
  }
  // Only strict crossing improvements justify swapping established branch order.
  for (let round = 0; round < 2; round++)
    for (const forward of [true, false]) {
      for (const column of forward ? columns : [...columns].reverse()) {
        const at = order();
        const desired = (id: string) => {
          const peers = links
            .filter((e) => (forward ? e.target === id : e.source === id))
            .map((e) => at.get(forward ? e.source : e.target)!)
            .filter(Number.isFinite);
          return peers.length ? median(peers) : at.get(id)!;
        };
        for (let i = 0; i + 1 < column.length; i++) {
          const a = column[i],
            b = column[i + 1];
          if (previous.has(a.id) && previous.has(b.id)) continue;
          if (desired(a.id) <= desired(b.id)) continue;
          const before = crossings();
          [column[i], column[i + 1]] = [b, a];
          if (crossings() >= before) [column[i], column[i + 1]] = [a, b];
        }
      }
    }
  const y = new Map<string, number>();
  for (const column of columns) {
    let top = margin;
    for (const b of column) {
      y.set(b.id, top);
      top += b.height + rowGap;
    }
  }
  const centersFor = (b: Block, forward: boolean) =>
    links
      .filter((e) => (forward ? e.target === b.id : e.source === b.id))
      .map((e) => blockMap.get(forward ? e.source : e.target)!)
      .filter((peer) => peer.column !== b.column)
      .map((peer) => y.get(peer.id)! + peer.height / 2);
  for (let round = 0; round < 2; round++)
    for (const forward of [true, false])
      for (const column of forward ? columns : [...columns].reverse()) {
        const compacted = compactColumn(
          column,
          column.map((b) => {
            const peers = centersFor(b, forward);
            return peers.length ? median(peers) : y.get(b.id)! + b.height / 2;
          }),
        );
        for (const [id, top] of compacted) y.set(id, top);
      }
  // Freeze nonconflicting existing blocks in valid new ranks. Insert new/moved
  // blocks into the nearest free gap, instead of shoving an entire lane down.
  if (previous.size)
    for (const column of columns) {
      const occupied: { top: number; bottom: number }[] = [];
      const retained = new Set<string>();
      const anchoredOwner = options.anchorId
        ? (attachment.get(options.anchorId) ?? options.anchorId)
        : undefined;
      const candidates = [...column].sort(
        (a, b) =>
          Number(b.id === anchoredOwner) - Number(a.id === anchoredOwner) ||
          compare(a, b),
      );
      for (const b of candidates) {
        const old = previous.get(b.id);
        if (!old || old.column !== b.column || old.y < margin) continue;
        const membersUnchanged = b.members.every((id, i) => {
          const p = previous.get(id);
          return (
            p &&
            p.column === b.column &&
            p.width === sizes.get(id)!.width &&
            p.height === sizes.get(id)!.height &&
            (i === 0 || p.y >= old.y)
          );
        });
        if (
          !membersUnchanged ||
          occupied.some(
            (p) =>
              old.y < p.bottom + rowGap && old.y + b.height + rowGap > p.top,
          )
        )
          continue;
        retained.add(b.id);
        y.set(b.id, old.y);
        occupied.push({ top: old.y, bottom: old.y + b.height });
      }
      for (const b of column.filter((item) => !retained.has(item.id))) {
        const prior = previous.get(b.id);
        const parents = centersFor(b, true);
        const preferred =
          prior?.y ??
          (parents.length ? median(parents) - b.height / 2 : y.get(b.id)!);
        const choices = [
          Math.max(margin, preferred),
          margin,
          ...occupied.flatMap((p) => [
            p.top - rowGap - b.height,
            p.bottom + rowGap,
          ]),
        ];
        const top = choices
          .filter(
            (p) =>
              p >= margin &&
              !occupied.some(
                (o) => p < o.bottom + rowGap && p + b.height + rowGap > o.top,
              ),
          )
          .sort(
            (a, z) =>
              Math.abs(a - preferred) - Math.abs(z - preferred) || a - z,
          )[0];
        y.set(b.id, top);
        occupied.push({ top, bottom: top + b.height });
      }
    }
  const positions = new Map<string, PathPosition>();
  let x = margin;
  columns.forEach((column, rank) => {
    for (const b of column) {
      let top = y.get(b.id)!;
      for (const [index, id] of b.members.entries()) {
        const dimensions = sizes.get(id)!;
        positions.set(id, { x, y: top, column: rank, ...dimensions });
        top +=
          dimensions.height +
          (index + 1 < b.members.length ? gapBefore(b.members[index + 1]) : 0);
      }
    }
    x +=
      Math.max(
        pathNodeWidth,
        ...column.flatMap((b) => b.members.map((id) => sizes.get(id)!.width)),
      ) + columnGap;
  });
  // Unrelated work gets a separate reading row below the connected route,
  // leaving 24px for the section label rather than occupying a fake first stage.
  independent.sort((a, b) => {
    const pa = previous.get(a.id),
      pb = previous.get(b.id);
    if (pa && pb) return pa.y - pb.y || pa.x - pb.x || compare(a, b);
    return Number(!!pb) - Number(!!pa) || compare(a, b);
  });
  const independentColumns = Math.min(3, independent.length);
  let independentTop = positions.size
    ? Math.max(...[...positions.values()].map((p) => p.y + p.height)) +
      rowGap +
      24
    : margin;
  for (
    let offset = 0;
    offset < independent.length;
    offset += independentColumns
  ) {
    const row = independent.slice(offset, offset + independentColumns);
    row.forEach((b, column) => {
      let top = independentTop;
      b.members.forEach((id, index) => {
        const dimensions = sizes.get(id)!;
        positions.set(id, {
          x: margin + column * (pathNodeWidth + columnGap),
          y: top,
          column,
          ...dimensions,
        });
        top +=
          dimensions.height +
          (index + 1 < b.members.length ? gapBefore(b.members[index + 1]) : 0);
      });
    });
    independentTop += Math.max(...row.map((b) => b.height)) + rowGap;
  }
  const paths = edgePaths(value, positions);
  return {
    positions,
    paths,
    independentIds,
    width: Math.max(
      400,
      ...[...positions.values()].map((p) => p.x + p.width + margin),
    ),
    height: Math.max(
      240,
      ...[...positions.values()].map((p) => p.y + p.height + margin),
    ),
  };
}

/** A local reading surface: thought relationships above, unordered findings below. */
function layoutLocal(
  value: ResearchPath,
  previous: ReadonlyMap<string, PathPosition>,
  options: PathLayoutOptions,
): PathLayout {
  const byId = new Map(value.nodes.map((n) => [n.id, n]));
  const grid = value.nodes.filter(
    (n) =>
      n.kind === "finding" &&
      n.role !== "reason" &&
      n.role !== "review" &&
      n.id !== options.localAnchor &&
      !["waiting_for_input", "waiting", "needs_input"].includes(n.status) &&
      !value.edges.some(
        (e) =>
          ((e.source === n.id || e.target === n.id) &&
            (byId.get(e.source)?.role === "review" ||
              byId.get(e.target)?.role === "review")) ||
          ((e.kind === "revises" || e.kind === "challenges") &&
            (e.source === n.id || e.target === n.id)) ||
          (e.source === n.id &&
            (e.kind === "motivates" ||
              (e.kind === "basis" && byId.get(e.target)?.role === "reason"))),
      ),
  );
  if (!grid.length)
    return layoutResearchPath(value, previous, {
      ...options,
      localAnchor: undefined,
    });
  const gridIds = new Set(grid.map((n) => n.id));
  const coreValue = {
    ...value,
    nodes: value.nodes.filter((n) => !gridIds.has(n.id)),
    edges: value.edges.filter(
      (e) => !gridIds.has(e.source) && !gridIds.has(e.target),
    ),
  };
  const core = layoutResearchPath(
    coreValue,
    new Map([...previous].filter(([id]) => !gridIds.has(id))),
    {
      ...options,
      localAnchor: undefined,
      attachments: options.attachments
        ? new Map(
            [...options.attachments].filter(
              ([id, owner]) => !gridIds.has(id) && !gridIds.has(owner),
            ),
          )
        : undefined,
    },
  );
  const columns = Math.min(grid.length, grid.length > 6 ? 3 : 2);
  const coreColumns = Math.max(
    1,
    ...[...core.positions.values()].map((p) => p.column + 1),
  );
  // Align both regions to the same column gutters, so selected basis lines can
  // reuse normal obstacle routing without descending through a grid card.
  const shift =
    Math.floor(Math.max(0, columns - coreColumns) / 2) *
    (pathNodeWidth + columnGap);
  const anchorColumn = core.positions.get(options.localAnchor!)?.column ?? 0;
  const gridStart = Math.max(
    0,
    Math.min(
      coreColumns - columns,
      Math.floor(anchorColumn - (columns - 1) / 2),
    ),
  );
  const left = margin + gridStart * (pathNodeWidth + columnGap);
  const positions = new Map(
    [...core.positions].map(([id, p]) => [id, { ...p, x: p.x + shift }]),
  );
  let top =
    Math.max(margin, ...[...positions.values()].map((p) => p.y + p.height)) +
    rowGap;
  grid.sort((a, b) => {
    const pa = previous.get(a.id),
      pb = previous.get(b.id);
    if (pa && pb) return pa.y - pb.y || pa.x - pb.x || a.id.localeCompare(b.id);
    return Number(!!pb) - Number(!!pa) || a.id.localeCompare(b.id);
  });
  for (let offset = 0; offset < grid.length; offset += columns) {
    const row = grid.slice(offset, offset + columns);
    let height = 0;
    row.forEach((n, column) => {
      const dimensions = (options.nodeSize ?? size)(n);
      positions.set(n.id, {
        x: left + column * (pathNodeWidth + columnGap),
        y: top,
        column: gridStart + column,
        ...dimensions,
      });
      height = Math.max(height, dimensions.height);
    });
    top += height + rowGap;
  }
  return {
    positions,
    paths: edgePaths(value, positions),
    independentIds: new Set(),
    width: Math.max(
      400,
      ...[...positions.values()].map((p) => p.x + p.width + margin),
    ),
    height: Math.max(
      240,
      ...[...positions.values()].map((p) => p.y + p.height + margin),
    ),
  };
}

export function edgePaths(
  value: ResearchPath,
  positions: ReadonlyMap<string, PathPosition>,
) {
  const paths = new Map<string, string>();
  const visibleEdges = value.edges
    .filter((e) => positions.has(e.source) && positions.has(e.target))
    .sort((a, b) => a.id.localeCompare(b.id));
  const portFraction = (id: string, edgeId: string, outgoing: boolean) => {
    const incident = visibleEdges
      .filter((e) => (outgoing ? e.source : e.target) === id)
      .sort(
        (a, b) =>
          positions.get(outgoing ? a.target : a.source)!.y -
            positions.get(outgoing ? b.target : b.source)!.y ||
          a.id.localeCompare(b.id),
      );
    return (
      (incident.findIndex((e) => e.id === edgeId) + 1) / (incident.length + 1)
    );
  };
  const crossColumn = visibleEdges.filter((edge) => {
    const source = positions.get(edge.source)!,
      target = positions.get(edge.target)!;
    return target.x - source.x > pathNodeWidth + columnGap + 1;
  });
  const targetOffsets = new Map<string, number>();
  for (const x of new Set(
    crossColumn.map((edge) => positions.get(edge.target)!.x),
  )) {
    const incoming = crossColumn
      .filter((edge) => positions.get(edge.target)!.x === x)
      .sort(
        (a, b) =>
          positions.get(a.target)!.y - positions.get(b.target)!.y ||
          positions.get(a.source)!.y - positions.get(b.source)!.y ||
          a.id.localeCompare(b.id),
      );
    // Keep at least 12px between the closest lane and the card for the arrow.
    const span = Math.min(columnGap / 2 - 8 - 12, (incoming.length - 1) * 8);
    // Upper destinations leave the shared gutter nearer their own card, so
    // their exit does not cross the continuing lane to a lower destination.
    incoming.forEach((edge, index) =>
      targetOffsets.set(
        edge.id,
        incoming.length === 1
          ? 0
          : 8 + (1 - index / (incoming.length - 1)) * span,
      ),
    );
  }
  for (const edge of visibleEdges) {
    const source = positions.get(edge.source),
      target = positions.get(edge.target);
    if (source && target)
      paths.set(
        edge.id,
        route(
          source,
          target,
          [...positions.values()],
          edge.source === edge.target,
          portFraction(edge.source, edge.id, true),
          portFraction(edge.target, edge.id, false),
          targetOffsets.get(edge.id) ?? 0,
        ),
      );
  }
  return paths;
}

export function rounded(points: Point[]) {
  const result = [`M ${points[0].x} ${points[0].y}`];
  for (let i = 1; i < points.length - 1; i++) {
    const a = points[i - 1],
      b = points[i],
      c = points[i + 1];
    const incoming = Math.hypot(b.x - a.x, b.y - a.y),
      outgoing = Math.hypot(c.x - b.x, c.y - b.y);
    if (!incoming || !outgoing) continue;
    const radius = Math.min(8, incoming / 2, outgoing / 2);
    result.push(
      `L ${b.x - ((b.x - a.x) / incoming) * radius} ${b.y - ((b.y - a.y) / incoming) * radius}`,
    );
    result.push(
      `Q ${b.x} ${b.y} ${b.x + ((c.x - b.x) / outgoing) * radius} ${b.y + ((c.y - b.y) / outgoing) * radius}`,
    );
  }
  result.push(`L ${points.at(-1)!.x} ${points.at(-1)!.y}`);
  return result.join(" ");
}

function route(
  source: PathPosition,
  target: PathPosition,
  obstacles: PathPosition[],
  self: boolean,
  sourceFraction = 0.5,
  targetFraction = 0.5,
  targetGutterOffset = 0,
) {
  const start = {
    x: source.x + source.width,
    y: source.y + source.height * sourceFraction,
  };
  const sameColumn = source.x === target.x;
  const end = {
    x: sameColumn ? target.x + target.width : target.x,
    y: target.y + target.height * targetFraction,
  };
  const sourceX =
    (sameColumn ? Math.max(start.x, end.x) : start.x) + columnGap / 2;
  if (self)
    return rounded([
      start,
      { x: sourceX, y: start.y },
      { x: sourceX, y: source.y - 16 },
      { x: source.x - 16, y: source.y - 16 },
      { x: source.x - 16, y: end.y },
      { x: source.x, y: end.y },
    ]);
  if (sameColumn) {
    // An owner and its reason form one card. Their internal relation has no
    // external hook; the View retains the original note as a selectable object.
    if (Math.abs(source.y + source.height - target.y) < 1)
      return `M ${source.x + source.width / 2} ${target.y} L ${target.x + target.width / 2} ${target.y}`;
    if (Math.abs(target.y + target.height - source.y) < 1)
      return `M ${source.x + source.width / 2} ${source.y} L ${target.x + target.width / 2} ${source.y}`;
    if (target.y > source.y)
      return rounded([
        start,
        { x: sourceX, y: start.y },
        { x: sourceX, y: target.y - 14 },
        { x: target.x + target.width / 2, y: target.y - 14 },
        { x: target.x + target.width / 2, y: target.y },
      ]);
    // Only a saved backward/cyclic relation needs a return lane.
    return rounded([
      start,
      { x: sourceX, y: start.y },
      { x: sourceX, y: target.y - 14 },
      { x: target.x - 16, y: target.y - 14 },
      { x: target.x - 16, y: end.y },
      { x: target.x, y: end.y },
    ]);
  }
  const intermediate = obstacles.filter(
    (p) =>
      p !== source &&
      p !== target &&
      p.x > Math.min(source.x, target.x) &&
      p.x < Math.max(source.x, target.x),
  );
  if (end.x > start.x && !intermediate.length) {
    const middle = (start.x + end.x) / 2;
    if (Math.abs(start.y - end.y) < 1)
      return `M ${start.x} ${start.y} L ${end.x} ${end.y}`;
    return `M ${start.x} ${start.y} C ${middle} ${start.y}, ${middle} ${end.y}, ${end.x} ${end.y}`;
  }
  const targetX = end.x - columnGap / 2 + targetGutterOffset;
  const left = Math.min(sourceX, targetX),
    right = Math.max(sourceX, targetX);
  const desired = (start.y + end.y) / 2;
  const lanes = [
    start.y,
    end.y,
    desired,
    ...obstacles.flatMap((p) => [p.y - 16, p.y + p.height + 16]),
  ];
  const clear = (lane: number) =>
    !obstacles.some(
      (p) =>
        left < p.x + p.width + 6 &&
        right > p.x - 6 &&
        lane > p.y - 6 &&
        lane < p.y + p.height + 6,
    );
  // A clear endpoint level removes a bend and avoids a gratuitous early
  // descent through sibling routes. Detour only when both endpoint levels
  // actually intersect a card; the midpoint is not itself a routing goal.
  const lane =
    [start.y, end.y].find(clear) ??
    lanes
      .filter(clear)
      .sort(
        (a, b) => Math.abs(a - desired) - Math.abs(b - desired) || a - b,
      )[0] ??
    margin / 2;
  return rounded([
    start,
    { x: sourceX, y: start.y },
    { x: sourceX, y: lane },
    { x: targetX, y: lane },
    { x: targetX, y: end.y },
    end,
  ]);
}

/** Compatibility fallback for callers without the complete obstacle-aware layout. */
export function pathEdgeCurve(
  source: PathPosition,
  target: PathPosition,
  self = false,
) {
  return route(source, target, [source, target], self);
}
