// Cartographic reference geometry only; never transform research point coordinates.
import { readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

function squaredDistance(point, start, end) {
  const dx = end[0] - start[0],
    dy = end[1] - start[1];
  const t =
    dx || dy
      ? Math.max(
          0,
          Math.min(
            1,
            ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) /
              (dx * dx + dy * dy),
          ),
        )
      : 0;
  return (
    (point[0] - start[0] - t * dx) ** 2 + (point[1] - start[1] - t * dy) ** 2
  );
}
function simplify(points, tolerance) {
  if (points.length <= 2) return points;
  const keep = new Set([0, points.length - 1]),
    stack = [[0, points.length - 1]];
  while (stack.length) {
    const [start, end] = stack.pop();
    let farthest = -1,
      distance = tolerance * tolerance;
    for (let i = start + 1; i < end; i++) {
      const d = squaredDistance(points[i], points[start], points[end]);
      if (d > distance) {
        distance = d;
        farthest = i;
      }
    }
    if (farthest >= 0) {
      keep.add(farthest);
      stack.push([start, farthest], [farthest, end]);
    }
  }
  return [...keep].sort((a, b) => a - b).map((i) => points[i]);
}
export function simplifyBasemap(value, tolerance = 0.12) {
  if (
    value.type !== "Topology" ||
    !value.transform ||
    !Array.isArray(value.arcs)
  )
    throw Error("Expected quantized reference TopoJSON");
  const { scale, translate } = value.transform;
  const arcs = value.arcs.map((arc) => {
    let x = 0,
      y = 0;
    const integer = arc.map(([dx, dy]) => [(x += dx), (y += dy)]);
    const points = integer.map(([x, y]) => [
      x * scale[0] + translate[0],
      y * scale[1] + translate[1],
    ]);
    const closed =
      points.length > 3 &&
      points[0][0] === points.at(-1)[0] &&
      points[0][1] === points.at(-1)[1];
    let chosen;
    if (closed) {
      let split = 1;
      for (let i = 2; i < points.length - 1; i++)
        if (
          squaredDistance(points[i], points[0], points[0]) >
          squaredDistance(points[split], points[0], points[0])
        )
          split = i;
      chosen = [
        ...simplify(points.slice(0, split + 1), tolerance).slice(0, -1),
        ...simplify(points.slice(split), tolerance),
      ];
      if (chosen.length < 4) chosen = points; // Preserve small closed rings rather than degenerate polygons.
    } else chosen = simplify(points, tolerance);
    x = 0;
    y = 0;
    return chosen.map(([px, py]) => {
      const nx = Math.round((px - translate[0]) / scale[0]),
        ny = Math.round((py - translate[1]) / scale[1]);
      const delta = [nx - x, ny - y];
      x = nx;
      y = ny;
      return delta;
    });
  });
  return {
    ...value,
    arcs,
    simplification: {
      method: "Douglas-Peucker per shared arc",
      tolerance_degrees: tolerance,
      closed_rings: "preserve at least three original vertices",
      purpose: "cartographic reference only",
    },
  };
}
if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(resolve(process.argv[1])).href
) {
  const [input, output] = process.argv.slice(2);
  if (!input || !output)
    throw Error(
      "Usage: node simplify-basemap.mjs <input-topojson> <output-topojson>",
    );
  const source = await readFile(input, "utf8");
  const result = JSON.stringify(simplifyBasemap(JSON.parse(source))) + "\n";
  await writeFile(output, result);
  process.stdout.write(
    JSON.stringify({
      input_bytes: Buffer.byteLength(source),
      output_bytes: Buffer.byteLength(result),
    }) + "\n",
  );
}
