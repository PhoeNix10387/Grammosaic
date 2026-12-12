import type { GeoProjection } from "d3-geo";
import { plotColors } from "../../shared/scientificVisuals";
import type { RecordMapPoint, RecordMapViewport } from "./FrozenRecordMap";

type Location = { x: number; y: number; points: RecordMapPoint[] };

// Cluster only the screen representation. The anchor is an original position,
// so a chain of close points cannot merge distant sites into a single marker.
export function sampleLocations(points: RecordMapPoint[], project: GeoProjection, k: number) {
  const locations: Location[] = [];
  const buckets = new Map<string, Location[]>();
  const radius = 26 / k;
  for (const point of points) {
    const [x, y] = project([point.longitude, point.latitude])!;
    const col = Math.floor(x / radius);
    const row = Math.floor(y / radius);
    let nearest: Location | undefined;
    let distance = radius;
    for (let i = col - 1; i <= col + 1; i++) {
      for (let j = row - 1; j <= row + 1; j++) {
        for (const anchor of buckets.get(i + "/" + j) ?? []) {
          const d = Math.hypot(x - anchor.x, y - anchor.y);
          if (d < distance) {
            nearest = anchor;
            distance = d;
          }
        }
      }
    }
    if (nearest) nearest.points.push(point);
    else {
      const anchor = { x, y, points: [point] };
      const key = col + "/" + row;
      locations.push(anchor);
      buckets.set(key, [...(buckets.get(key) ?? []), anchor]);
    }
  }
  return locations;
}

export function SampleMapMarks({
  locations,
  viewport,
  width,
  height,
  onOpen,
}: {
  locations: Location[];
  viewport: RecordMapViewport;
  width: number;
  height: number;
  onOpen: (keys: string[], trigger: SVGElement) => void;
}) {
  const anySelected = locations.some((s) => s.points.some((p) => p.selected));
  const { k } = viewport;
  const screen = locations.map(({ x, y }) => ({ x: x * k + viewport.x, y: y * k + viewport.y }));
  const boxes: { x: number; y: number; w: number }[] = [];
  return (
    <>
      {locations.map(({ x, y, points }, i) => {
        const group = points.length > 1;
        const selected = points.filter((p) => p.selected);
        if (!group && !selected.length) return null;
        const count = points.length;
        const colors = new Map<string, number>();
        for (const p of points) {
          const color = p.color ?? plotColors.axis;
          colors.set(color, (colors.get(color) ?? 0) + 1);
        }
        const open = (trigger: SVGElement) =>
          onOpen(
            points.map((p) => p.key),
            trigger,
          );
        const key = points[0].key;
        const radius = count >= 100 ? 12 : 10;
        let offset = 0;
        const names =
          selected.length && selected.length <= 3 ? selected.map((p) => p.name).join(" · ") : "";
        const w = [...names].reduce((n, c) => n + (c.charCodeAt(0) > 255 ? 13 : 7.5), 16);
        const anchor = screen[i];
        // Keep names off neighbouring markers, the map tools and earlier labels.
        const pos =
          names &&
          w <= width - 16 &&
          boxes.length < 6 &&
          anchor.x >= 0 &&
          anchor.x <= width &&
          anchor.y >= 0 &&
          anchor.y <= height
            ? [-33, 33, -60, 60]
                .map((dy) => ({
                  x: Math.max(w / 2 + 6, Math.min(anchor.x, width - w / 2 - 6)),
                  y: anchor.y + dy,
                  w,
                }))
                .find(
                  (b) =>
                    b.y > 48 &&
                    b.y < height - 25 &&
                    !boxes.some(
                      (prev) =>
                        Math.abs(prev.y - b.y) < 24 && Math.abs(prev.x - b.x) < (prev.w + w) / 2 + 2,
                    ) &&
                    !screen.some((p) => Math.abs(p.y - b.y) < 24 && Math.abs(p.x - b.x) < w / 2 + 12),
                )
            : undefined;
        if (pos) boxes.push(pos);
        return (
          <g key={key} transform={`translate(${x},${y})`}>
            <g className="sample-map-mark" transform={`scale(${1 / k})`}>
              {group && (
                <g
                  className="sample-map-cluster"
                  role="button"
                  tabIndex={-1}
                  aria-label={`展开附近 ${count} 个地图点`}
                  aria-pressed={!selected.length ? false : selected.length === count ? true : "mixed"}
                  data-language-ids={JSON.stringify(points.map((p) => p.language_id))}
                  opacity={anySelected && !selected.length ? 0.32 : 1}
                  onClick={(e) => open(e.currentTarget)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      e.stopPropagation();
                      open(e.currentTarget);
                    }
                  }}
                >
                  <title>{`${count} 个地图点 · 已选 ${selected.length} 个 · 点击核对`}</title>
                  <circle className="sample-cluster-base" r={radius + 3} fill={plotColors.surface} />
                  {[...colors].map(([color, n]) => {
                    const length = (100 * n) / count;
                    const start = offset;
                    offset += length;
                    return (
                      <circle
                        key={color}
                        r={radius}
                        stroke={color}
                        fill="none"
                        strokeWidth={3.5}
                        pathLength={100}
                        strokeDasharray={`${length} ${100 - length}`}
                        strokeDashoffset={-start}
                        transform="rotate(-90)"
                      />
                    );
                  })}
                  <text y={3.8} textAnchor="middle" fontSize={count >= 1000 ? 9 : 11} fontWeight="600">
                    {count}
                  </text>
                </g>
              )}
              {!!selected.length && (
                <g className="sample-map-label" pointerEvents="none" aria-hidden="true">
                  <circle
                    r={group ? radius + 5 : 8}
                    stroke={plotColors.selection}
                    strokeWidth={1.8}
                    fill="none"
                  />
                  {pos && (
                    <g transform={`translate(${pos.x - anchor.x},${pos.y - anchor.y})`}>
                      <line
                        y1={pos.y < anchor.y ? 10 : -10}
                        x2={anchor.x - pos.x}
                        y2={anchor.y - pos.y + (pos.y < anchor.y ? -1 : 1) * (group ? radius + 5 : 8)}
                        stroke={plotColors.selection}
                      />
                      <rect x={-w / 2} y={-11} width={w} height={22} rx={4} />
                      <text y={4} textAnchor="middle">
                        {names}
                      </text>
                    </g>
                  )}
                </g>
              )}
            </g>
          </g>
        );
      })}
    </>
  );
}
