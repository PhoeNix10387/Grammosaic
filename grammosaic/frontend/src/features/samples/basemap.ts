import { feature } from "topojson-client";
import { geoArea, geoPath, type GeoProjection } from "d3-geo";
import type { FeatureCollection, Geometry, Polygon } from "geojson";
import type { Topology } from "topojson-specification";

export const basemapUrl = "/world-reference.topo.json";
const layers = ["land", "lakes", "rivers", "boundaries"] as const;
export type BasemapLabel = {
  key: string;
  name: string;
  longitude: number;
  latitude: number;
  rank: number;
};
export type Basemap = Record<
  (typeof layers)[number],
  FeatureCollection<Geometry>
> & { labels: BasemapLabel[] };

function orientBasemapPolygon(coordinates: Polygon["coordinates"]) {
  // Each landmass, lake, and hole in this asset covers less than a hemisphere.
  // D3 fills the spherical complement when an exterior ring winds the other way.
  return coordinates.map((ring, index) => {
    const area = geoArea({ type: "Polygon", coordinates: [ring] });
    const coversLargerSide = area > 2 * Math.PI;
    return area > 0 && coversLargerSide !== (index > 0)
      ? [...ring].reverse()
      : ring;
  });
}

/** A local cartographic asset reader; never an analytical geography or source assignment. */
export function parseBasemap(value: unknown): Basemap {
  const raw = value as {
    type?: string;
    version?: string;
    objects?: Record<
      string,
      { type?: string; geometries?: { type?: string }[] }
    >;
    arcs?: unknown[];
    labels?: BasemapLabel[];
  } | null;
  if (
    !raw ||
    raw.type !== "Topology" ||
    raw.version !== "natural-earth-reference-v1" ||
    !raw.objects ||
    !Array.isArray(raw.arcs) ||
    !Array.isArray(raw.labels)
  )
    throw new Error("底图资源格式不符合要求。");
  const result = {} as Basemap;
  for (const name of layers) {
    const object = raw.objects[name];
    const types =
      name === "land" || name === "lakes"
        ? ["Polygon", "MultiPolygon"]
        : ["LineString", "MultiLineString"];
    if (
      object?.type !== "GeometryCollection" ||
      !Array.isArray(object.geometries) ||
      object.geometries.some((g) => !g || !types.includes(g.type ?? ""))
    )
      throw new Error(`底图图层 ${name} 不完整。`);
    result[name] = feature(
      value as Topology,
      (value as Topology).objects[name],
    ) as FeatureCollection<Geometry>;
    for (const { geometry } of result[name].features) {
      if (geometry.type === "Polygon")
        geometry.coordinates = orientBasemapPolygon(geometry.coordinates);
      else if (geometry.type === "MultiPolygon")
        geometry.coordinates = geometry.coordinates.map(orientBasemapPolygon);
    }
  }
  const keys = new Set<string>();
  for (const label of raw.labels) {
    if (
      !label ||
      typeof label.key !== "string" ||
      keys.has(label.key) ||
      typeof label.name !== "string" ||
      !label.name.trim() ||
      !Number.isFinite(label.longitude) ||
      Math.abs(label.longitude) > 180 ||
      !Number.isFinite(label.latitude) ||
      Math.abs(label.latitude) > 90 ||
      !Number.isFinite(label.rank)
    )
      throw new Error("底图地名信息不完整。");
    keys.add(label.key);
  }
  return { ...result, labels: raw.labels };
}
export async function readBasemap(signal: AbortSignal): Promise<Basemap> {
  const response = await fetch(basemapUrl, { signal });
  if (!response.ok) throw new Error("底图读取失败。");
  return parseBasemap(await response.json());
}
export function basemapPaths(value: Basemap, projection: GeoProjection) {
  const path = geoPath(projection);
  return Object.fromEntries(
    layers.map((name) => [name, path(value[name]) ?? ""]),
  ) as Record<(typeof layers)[number], string>;
}
export const basemapLabelZoom = (rank: number) =>
  Math.min(16, 2 ** Math.max(0, rank - 2));

/** Cartographic label placement only; overlapping names return as the view expands. */
export function visibleBasemapLabels(
  value: Basemap,
  projection: GeoProjection,
  view: { x: number; y: number; k: number },
  width: number,
  height: number,
) {
  const boxes: { left: number; right: number; top: number; bottom: number }[] =
    [];
  const keys = new Set<string>();
  for (const label of [...value.labels].sort((a, b) => a.rank - b.rank)) {
    if (view.k < basemapLabelZoom(label.rank)) continue;
    const point = projection([label.longitude, label.latitude]);
    if (!point) continue;
    const x = point[0] * view.k + view.x,
      y = point[1] * view.k + view.y;
    const half =
      (Array.from(label.name).reduce(
        (n, c) => n + (c.charCodeAt(0) < 128 ? 6 : 11),
        0,
      ) +
        12) /
      2;
    const box = {
      left: x - half,
      right: x + half,
      top: y - 10,
      bottom: y + 10,
    };
    if (
      box.right < 0 ||
      box.left > width ||
      box.bottom < 0 ||
      box.top > height ||
      boxes.some(
        (b) =>
          box.left < b.right &&
          box.right > b.left &&
          box.top < b.bottom &&
          box.bottom > b.top,
      )
    )
      continue;
    boxes.push(box);
    keys.add(label.key);
  }
  return keys;
}
