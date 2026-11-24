import type { PathEdge } from "../../shared/api/workspace";
import {
  rounded,
  type PathPosition,
} from "./researchPathLayout";

type Point = { x: number; y: number };
type Segment = {
  horizontal: boolean;
  axis: number;
  start: number;
  end: number;
};
type Route = { points: Point[]; segments: Segment[]; cost: number };
type Side = "left" | "right" | "top" | "bottom";

const centerY = (box: PathPosition) => box.y + box.height / 2;
const centerX = (box: PathPosition) => box.x + box.width / 2;
const clearance = 7;

function candidate(points: Point[], boxes: PathPosition[]): Route | undefined {
  const corners: Point[] = [];
  for (const p of points) {
    const last = corners.at(-1);
    if (last?.x === p.x && last?.y === p.y) continue;
    const prior = corners.at(-2);
    if (
      prior &&
      last &&
      ((prior.x === last.x && last.x === p.x) ||
        (prior.y === last.y && last.y === p.y))
    ) {
      // Discard detours which retrace the same track.
      if (
        (last.x - prior.x) * (p.x - last.x) +
          (last.y - prior.y) * (p.y - last.y) <
        0
      )
        return;
      corners.pop();
    }
    corners.push(p);
  }
  const segments: Segment[] = [];
  let cost = Math.max(0, corners.length - 2) * 18;
  for (let i = 1; i < corners.length; i++) {
    const a = corners[i - 1],
      b = corners[i],
      horizontal = a.y === b.y;
    const axis = horizontal ? a.y : a.x;
    const start = horizontal ? Math.min(a.x, b.x) : Math.min(a.y, b.y);
    const end = horizontal ? Math.max(a.x, b.x) : Math.max(a.y, b.y);
    if (
      boxes.some((n) =>
        horizontal
          ? axis > n.y &&
            axis < n.y + n.height &&
            start < n.x + n.width &&
            end > n.x
          : axis > n.x &&
            axis < n.x + n.width &&
            start < n.y + n.height &&
            end > n.y,
      )
    )
      return;
    segments.push({ horizontal, axis, start, end });
    cost += end - start;
  }
  return { points: corners, segments, cost };
}

function interference(a: Segment, b: Segment) {
  if (a.horizontal === b.horizontal) {
    const gap = Math.abs(a.axis - b.axis);
    if (gap >= clearance) return 0;
    const shared = Math.max(
      0,
      Math.min(a.end, b.end) - Math.max(a.start, b.start),
    );
    return shared * (clearance - gap) * 4;
  }
  if (a.axis < b.start || a.axis > b.end || b.axis < a.start || b.axis > a.end)
    return 0;
  return 300;
}

/** Negotiate separate tracks for real edges in the gaps of the existing layout. */
export function routeActivityEdges(
  edges: PathEdge[],
  positions: ReadonlyMap<string, PathPosition>,
) {
  const boxes = [...positions.values()];
  const sidePorts = new Map<string, { id: string; destination: number }[]>();
  const sides = new Map<string, [Side, Side]>();
  const key = (id: string, side: Side) => JSON.stringify([id, side]);
  for (const e of edges) {
    const a = positions.get(e.source)!,
      b = positions.get(e.target)!;
    const same = a.column === b.column;
    const between =
      same &&
      boxes.some(
        (n) =>
          n.column === a.column &&
          n.y > Math.min(a.y, b.y) &&
          n.y < Math.max(a.y, b.y),
      );
    const ports: [Side, Side] = same
      ? between
        ? ["right", "right"]
        : a.y < b.y
          ? ["bottom", "top"]
          : ["top", "bottom"]
      : a.x < b.x
        ? ["right", "left"]
        : ["left", "right"];
    sides.set(e.id, ports);
    for (const [id, side, other] of [
      [e.source, ports[0], b],
      [e.target, ports[1], a],
    ] as const) {
      const k = key(id, side);
      if (!sidePorts.has(k)) sidePorts.set(k, []);
      sidePorts.get(k)!.push({
        id: e.id,
        destination:
          side === "left" || side === "right" ? centerY(other) : centerX(other),
      });
    }
  }
  for (const ports of sidePorts.values())
    ports.sort(
      (a, b) => a.destination - b.destination || a.id.localeCompare(b.id),
    );
  function port(id: string, side: Side, edgeId: string): Point {
    const n = positions.get(id)!,
      ports = sidePorts.get(key(id, side))!;
    const f =
      (ports.findIndex((p) => p.id === edgeId) + 1) / (ports.length + 1);
    if (side === "top" || side === "bottom")
      return {
        x: n.x + n.width * f,
        y: n.y + (side === "bottom" ? n.height : 0),
      };
    return { x: n.x + (side === "right" ? n.width : 0), y: n.y + n.height * f };
  }
  const options = new Map<string, Route[]>();
  for (const e of edges) {
    const [aSide, bSide] = sides.get(e.id)!;
    const a = port(e.source, aSide, e.id),
      b = port(e.target, bSide, e.id);
    const routes: Route[] = [];
    const add = (points: Point[]) => {
      const r = candidate(points, boxes);
      if (r) routes.push(r);
    };
    if (aSide === "top" || aSide === "bottom") {
      const y = (a.y + b.y) / 2;
      add([a, { x: a.x, y }, { x: b.x, y }, b]);
    } else {
      const aSign = aSide === "right" ? 1 : -1,
        bSign = bSide === "right" ? 1 : -1;
      // Five equally spaced tracks fit the shared 64px inter-column gutter.
      const offsets = [16, 24, 32, 40, 48];
      const near = aSign !== bSign && Math.abs(a.x - b.x) <= 64.01;
      if (aSide === bSide || near) {
        for (const off of offsets) {
          const x = a.x + aSign * off;
          add([a, { x, y: a.y }, { x, y: b.y }, b]);
        }
      } else {
        const lanes = new Set([a.y, b.y, (a.y + b.y) / 2]);
        const left = Math.min(a.x, b.x),
          right = Math.max(a.x, b.x);
        for (const n of boxes)
          if (n.x + n.width > left && n.x < right) {
            lanes.add(n.y - 9);
            lanes.add(n.y + n.height + 9);
          }
        for (const y of lanes)
          for (const da of [16, 32, 48])
            for (const db of [16, 32, 48]) {
              const x1 = a.x + aSign * da,
                x2 = b.x + bSign * db;
              add([
                a,
                { x: x1, y: a.y },
                { x: x1, y },
                { x: x2, y },
                { x: x2, y: b.y },
                b,
              ]);
            }
      }
    }
    if (routes.length)
      options.set(
        e.id,
        routes.sort((a, b) => a.cost - b.cost),
      );
  }

  // Lay short, constrained connections first. Revisit earlier choices against
  // the now occupied channels; ties retain the current path.
  const order = [...options.keys()].sort(
    (a, b) =>
      options.get(a)![0].cost - options.get(b)![0].cost || a.localeCompare(b),
  );
  function allocate(order: string[]) {
    const routes = new Map<string, Route>();
    for (let pass = 0; pass < 4; pass++) {
      let changed = false;
      for (const id of pass % 2 ? [...order].reverse() : order) {
        const occupied = [...routes]
          .filter(([key]) => key !== id)
          .flatMap(([, r]) => r.segments);
        function score(r: Route, best = Infinity) {
          let s = r.cost;
          for (const leg of r.segments) {
            for (const other of occupied) s += interference(leg, other);
            if (s >= best) break;
          }
          return s;
        }
        const current = routes.get(id);
        let best = current ?? options.get(id)![0],
          bestCost = score(best);
        for (const r of options.get(id)!) {
          if (r.cost >= bestCost) break;
          const cost = score(r, bestCost);
          if (cost < bestCost) {
            best = r;
            bestCost = cost;
          }
        }
        if (best !== current) {
          routes.set(id, best);
          changed = true;
        }
      }
      if (!changed) break;
    }
    let total = 0;
    const drawn: Segment[] = [];
    for (const r of routes.values()) {
      total += r.cost;
      for (const leg of r.segments)
        for (const other of drawn) total += interference(leg, other);
      drawn.push(...r.segments);
    }
    return { total, routes };
  }
  const shortFirst = allocate(order),
    longFirst = allocate([...order].reverse());
  const best = shortFirst.total <= longFirst.total ? shortFirst : longFirst;
  return new Map([...best.routes].map(([id, r]) => [id, rounded(r.points)]));
}
