import { geoCentroid, type GeoProjection } from "d3-geo";
import { availabilityColors } from "../../shared/scientificVisuals";
import type { RecordMapPoint } from "./FrozenRecordMap";

export const areaDetailZoom = 2.15;

type Position = [number, number];

export type AreaPortrait = {
  name: string;
  points: RecordMapPoint[];
  records: number;
  anchor: Position;
  position: Position;
  radius: number;
  lines: string[];
  showLabel: boolean;
  weighted: boolean;
  segments: { color: string; value: number }[];
};

function areaLabelLines(name: string) {
  const lines: string[] = [];
  for (const word of name.split(/\s+/)) {
    const last = lines.at(-1);
    if (last && last.length + word.length < 15)
      lines[lines.length - 1] = `${last} ${word}`;
    else lines.push(word);
  }
  return lines;
}

/** Geometry uses source Area members with actual positions. Repeated pairings at
 * one location do not move the anchor. Composition uses one basis across Areas. */
export function areaPortraits(
  points: RecordMapPoint[],
  projection: GeoProjection,
  width: number,
  height: number,
): AreaPortrait[] {
  const groups = new Map<string, RecordMapPoint[]>();
  for (const point of points) {
    const name = point.area;
    if (!name?.trim()) continue;
    const group = groups.get(name);
    if (group) group.push(point);
    else groups.set(name, [point]);
  }
  const weighted = [...groups.values()].every((group) =>
    group.every(
      ({ areaWeight }) =>
        areaWeight !== undefined &&
        Number.isFinite(areaWeight) &&
        areaWeight >= 0,
    ),
  );
  const portraits: AreaPortrait[] = [];
  for (const [name, members] of groups) {
    const coordinates = new Map<string, Position>();
    const recordColors = new Map<string, string>();
    const totals = new Map<string, number>();
    for (const member of members) {
      const { longitude, latitude } = member;
      const position: Position = [longitude, latitude];
      coordinates.set(position.join(","), position);
      const record = member.areaRecordKey ?? member.key;
      const color = member.color ?? availabilityColors.unresolved;
      const previous = recordColors.get(record);
      recordColors.set(
        record,
        previous === undefined || previous === color
          ? color
          : availabilityColors.unresolved,
      );
      if (weighted)
        totals.set(color, (totals.get(color) ?? 0) + member.areaWeight!);
    }
    if (!weighted) {
      for (const color of recordColors.values())
        totals.set(color, (totals.get(color) ?? 0) + 1);
    }
    const anchor = projection(
      geoCentroid({
        type: "MultiPoint",
        coordinates: [...coordinates.values()],
      }),
    );
    if (!anchor?.every(Number.isFinite)) continue;
    const records = recordColors.size;
    portraits.push({
      name,
      points: members,
      records,
      anchor,
      position: [...anchor],
      radius: 14 + Math.min(10, Math.sqrt(records)),
      lines: areaLabelLines(name),
      showLabel: true,
      weighted,
      segments: [...totals]
        .filter(([, value]) => value > 0)
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([color, value]) => ({ color, value })),
    });
  }

  // Keep placements stable across selection. Separation is display
  // geometry only and each displaced portrait points back to its own anchor.
  portraits.sort((a, b) => a.name.localeCompare(b.name));
  const widths = portraits.map(({ lines, radius }) =>
    Math.max(radius + 5, ...lines.map((line) => line.length * 3.25 + 4)),
  );
  const heights = portraits.map(
    ({ lines, radius }) => radius + 12 * lines.length + 8,
  );
  for (let iteration = 0; iteration < 140; iteration++) {
    portraits.forEach(({ position, anchor, radius }, i) => {
      position[0] += (anchor[0] - position[0]) * 0.02;
      position[1] += (anchor[1] - position[1]) * 0.02;
      for (let j = 0; j < i; j++) {
        const other = portraits[j];
        const dx = position[0] - other.position[0];
        const dy = position[1] - other.position[1];
        const pushX = widths[i] + widths[j] - Math.abs(dx);
        const pushY =
          (dy < 0 ? heights[i] + other.radius : radius + heights[j]) +
          5 -
          Math.abs(dy);
        if (pushX <= 0 || pushY <= 0) continue;
        const axis = pushX < pushY ? 0 : 1;
        const distance = axis === 0 ? pushX : pushY;
        const direction = (axis === 0 ? dx : dy) < 0 ? -1 : 1;
        position[axis] += distance * 0.46 * direction;
        other.position[axis] -= distance * 0.46 * direction;
      }
    });
    portraits.forEach(({ position, radius }, i) => {
      const margin = Math.min(width / 2, widths[i]);
      position[0] = Math.max(margin, Math.min(width - margin, position[0]));
      position[1] = Math.max(
        50 + radius,
        Math.min(height - heights[i] - 30, position[1]),
      );
    });
  }
  const labelBoxes: {
    left: number;
    top: number;
    right: number;
    bottom: number;
  }[] = [];
  portraits.forEach((portrait, i) => {
    const [x, y] = portrait.position;
    const box = {
      left: x - widths[i],
      right: x + widths[i],
      top: y + portrait.radius + 5,
      bottom: y + heights[i],
    };
    portrait.showLabel =
      !portraits.some((other) => {
        if (other === portrait) return false;
        const [ox, oy] = other.position;
        const r = other.radius + 4;
        return (
          ox + r > box.left &&
          ox - r < box.right &&
          oy + r > box.top &&
          oy - r < box.bottom
        );
      }) &&
      !labelBoxes.some(
        (other) =>
          other.right > box.left &&
          other.left < box.right &&
          other.bottom > box.top &&
          other.top < box.bottom,
      );
    if (portrait.showLabel) labelBoxes.push(box);
  });
  return portraits;
}

/** A donut sector, including the full-circle SVG special case. Angles are turns. */
export function areaRingSegment(radius: number, start: number, end: number) {
  const inner = radius - 7;
  if (end - start >= 1)
    return `M0,${-radius}A${radius},${radius} 0 1,1 0,${radius}A${radius},${radius} 0 1,1 0,${-radius}ZM0,${-inner}A${inner},${inner} 0 1,1 0,${inner}A${inner},${inner} 0 1,1 0,${-inner}Z`;
  const point = (r: number, t: number) => [
    r * Math.sin(t * 2 * Math.PI),
    -r * Math.cos(t * 2 * Math.PI),
  ];
  const large = end - start > 0.5 ? 1 : 0;
  return `M${point(radius, start)}A${radius},${radius} 0 ${large},1 ${point(radius, end)}L${point(inner, end)}A${inner},${inner} 0 ${large},0 ${point(inner, start)}Z`;
}
