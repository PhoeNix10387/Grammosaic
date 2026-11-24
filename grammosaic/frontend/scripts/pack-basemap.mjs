// Cartographic assets only. Source files are pinned Natural Earth v5.1.2 GeoJSON;
// no research observations, preparation assets or model inputs are read.
import { readFile, writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { resolve } from "node:path";
import { topology } from "topojson-server";
import { simplifyBasemap } from "./simplify-basemap.mjs";
const input = process.argv[2];
const output = process.argv[3];
if (!input || !output)
  throw Error(
    "Usage: node pack-basemap.mjs <download-directory> <output-topojson>",
  );
const source = "f1890d9f152c896d250a77557a5751a93d494776";
const sources = [];
async function read(name) {
  const blob = await readFile(resolve(input, `${name}.geojson`));
  const value = JSON.parse(blob);
  if (value.type !== "FeatureCollection" || !Array.isArray(value.features))
    throw Error(`Invalid ${name}`);
  sources.push({
    name,
    sha256: createHash("sha256").update(blob).digest("hex"),
  });
  return value;
}
const land = await read("ne_10m_land");
const lakes = await read("ne_10m_lakes");
const rivers = await read("ne_10m_rivers_lake_centerlines");
const boundaries = await read("ne_10m_admin_0_boundary_lines_land");
const countries = await read("ne_10m_admin_0_countries");
function layer(value, rank = Infinity) {
  return {
    type: "FeatureCollection",
    features: value.features
      .filter((f) => (f.properties.scalerank ?? 0) <= rank)
      .map((f) => ({ type: "Feature", properties: {}, geometry: f.geometry })),
  };
}
const labels = countries.features.flatMap(({ properties: p }) => {
  if (
    !Number.isFinite(p.LABEL_X) ||
    !Number.isFinite(p.LABEL_Y) ||
    !Number.isFinite(p.LABELRANK)
  )
    return [];
  return [
    {
      key: String(p.NE_ID),
      name: p.NAME_ZH || p.NAME_EN || p.NAME,
      longitude: p.LABEL_X,
      latitude: p.LABEL_Y,
      rank: p.LABELRANK,
    },
  ];
});
// Only cartographic reference geometry is quantized. Research coordinates stay exact.
const value = {
  ...topology(
    {
      land: layer(land),
      lakes: layer(lakes, 5),
      rivers: layer(rivers, 4),
      boundaries: layer(boundaries),
    },
    1e6,
  ),
  version: "natural-earth-reference-v1",
  source,
  sources,
  labels,
};
const blob = JSON.stringify(simplifyBasemap(value));
await writeFile(output, blob + "\n");
console.log(
  JSON.stringify({
    bytes: Buffer.byteLength(blob),
    layers: Object.fromEntries(
      Object.entries(value.objects).map(([k, v]) => [k, v.geometries.length]),
    ),
    labels: labels.length,
    sha256: createHash("sha256")
      .update(blob + "\n")
      .digest("hex"),
  }),
);
