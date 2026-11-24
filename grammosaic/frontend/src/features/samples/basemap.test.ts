import { expect, it } from "vitest";
import { geoArea, geoContains, geoEquirectangular } from "d3-geo";
import asset from "../../../public/world-reference.topo.json";
import fixture from "./__fixtures__/reference-basemap.json";
import { basemapLabelZoom, basemapPaths, parseBasemap } from "./basemap";
it("decodes the named cartographic layers and published label positions without touching observations", () => {
  const value = parseBasemap(fixture);
  expect(value.land.features[0].geometry.type).toBe("Polygon");
  expect(value.rivers.features[0].geometry.type).toBe("LineString");
  expect(value.labels[0]).toEqual(fixture.labels[0]);
  const paths = basemapPaths(value, geoEquirectangular());
  expect(paths.land).toContain("M");
  expect(paths.land).not.toContain("NaN");
  expect(paths.lakes).toBe("");
  expect(basemapLabelZoom(1)).toBe(1);
  expect(basemapLabelZoom(4)).toBe(4);
});
it("rejects incomplete layers and invalid label coordinates instead of claiming an empty basemap", () => {
  expect(() => parseBasemap(null)).toThrow();
  expect(() =>
    parseBasemap({ ...fixture, objects: { ...fixture.objects, land: null } }),
  ).toThrow(/图层 land/);
  expect(() =>
    parseBasemap({
      ...fixture,
      labels: [{ ...fixture.labels[0], latitude: 91 }],
    }),
  ).toThrow(/地名/);
});

it("keeps a hole open in a polygon that crosses the antimeridian", () => {
  const land = {
    ...fixture.objects.land,
    geometries: [{ type: "Polygon", arcs: [[0], [1]] }],
  };
  const value = parseBasemap({
    ...fixture,
    objects: { ...fixture.objects, land },
    arcs: [
      [[170, -20], [-170, -20], [-170, 20], [170, 20], [170, -20]],
      [[175, -5], [175, 5], [-175, 5], [-175, -5], [175, -5]],
    ],
  });
  expect(geoContains(value.land, [179, 12])).toBe(true);
  expect(geoContains(value.land, [-179, 12])).toBe(true);
  expect(geoContains(value.land, [179, 0])).toBe(false);
  expect(geoContains(value.land, [0, 0])).toBe(false);
});

it("draws the installed land and lakes with small exteriors and reversed holes", () => {
  const value = parseBasemap(asset);
  const hemisphere = 2 * Math.PI;
  for (const layer of [value.land, value.lakes]) {
    const wrongWinding: number[] = [];
    for (const { geometry } of layer.features) {
      const polygons = geometry.type === "MultiPolygon"
        ? geometry.coordinates
        : geometry.type === "Polygon"
          ? [geometry.coordinates]
          : [];
      for (const polygon of polygons) {
        polygon.forEach((ring, index) => {
          const area = geoArea({ type: "Polygon", coordinates: [ring] });
          if (area !== 0 && (area > hemisphere) !== (index > 0))
            wrongWinding.push(area);
        });
      }
    }
    expect(wrongWinding).toEqual([]);
    expect(geoArea(layer)).toBeGreaterThan(0);
    expect(geoArea(layer)).toBeLessThan(hemisphere);
    expect(geoContains(layer, [-140, 0])).toBe(false);
  }
  expect(geoContains(value.land, [20, 0])).toBe(true);
});
