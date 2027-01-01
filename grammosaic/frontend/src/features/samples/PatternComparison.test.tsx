// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { PatternComparison } from "./PatternComparison";
import { patternDimensions, patternFocus } from "./patternComparison";
import { selectedSampleReading, selectionObjects, spatialOverview } from "./spatialOverview";
import type { VisualizationPlotData } from "../../shared/api/visualizations";
import { classificationFixture } from "./__fixtures__/classification";

afterEach(cleanup);

const missing = { b: "no_observation" };
const sites = [
  {},
  missing,
  missing,
  { a: "source_missing" },
  { a: "no_observation", b: "unknown" },
].map((reasons, i) => ({
  language_key: "original:L" + i,
  society_key: null,
  object_keys: ["original:L" + i],
  common_usable: i === 0,
  name: "record" + i,
  reasons,
  latitude: i === 2 ? null : i,
  longitude: i,
}));
const data = {
  topology: classificationFixture(),
  observations: sites.flatMap((site, i) =>
    ["a", "b"].map((column_id) => ({
      object_key: site.language_key,
      object_id: site.language_key,
      column_id,
      variable_id: "origin:" + column_id,
      unit: "original_language_record",
      latitude: i === 2 ? null : i,
      longitude: i,
      unit_usable: true,
      value: "true",
      status: "usable",
      unit_observation_count: 1,
      source_groups: { "catalog.district": i === 2 ? "East" : "West" },
    })),
  ),
  variables: [],
  descriptive: {
    sample_sites: sites,
    sample_column_ids: ["a", "b"],
    sample_variables: ["origin:a", "origin:b"],
    variables: [],
    common_units: 1,
    candidate_units: 5,
    candidate_unit: "original_language",
    basis: "language_equal",
    missing_patterns: [
      { reasons: missing, units: 2 },
      { reasons: sites[3].reasons, units: 1 },
      { reasons: sites[4].reasons, units: 1 },
    ],
  },
} as unknown as VisualizationPlotData;

it("keeps the selected identities when switching bases and separates area count from percentage", () => {
  const change = vi.fn();
  const view = (base: "all" | "column", column_id?: string) => (
    <PatternComparison
      pattern={missing}
      name={(id) => id.toUpperCase()}
      value={data.descriptive}
      context={{
        observations: data.observations,
        scope: { base, column_id },
        change,
      }}
    />
  );
  const { rerender } = render(view("all"));
  fireEvent.change(screen.getByLabelText("缺失参照"), {
    target: { value: "col0" },
  });
  expect(change).toHaveBeenCalledWith(
    missing,
    expect.objectContaining({ base: "column", column_id: "a" }),
    ["original:L1", "original:L2"],
    expect.stringContaining("2 / 3"),
  );
  rerender(view("column", "a"));
  fireEvent.click(screen.getByRole("button", { name: /West，1 \/ 2/ }));
  expect(change.mock.calls.at(-1)?.[2]).toEqual(["original:L1"]);
  rerender(view("column", "b"));
  expect(screen.getByRole("status").textContent).toContain("在参照范围外");
  fireEvent.click(screen.getByText("回到全部候选"));
  expect(change.mock.calls.at(-1)?.[3]).toContain("2 / 5");
});

it("uses the same selected sites for original records, map and tree even without a point", () => {
  const scope = {
    base: "column" as const,
    column_id: "a",
    group: { dimension: "catalog.district", key: "West" },
  };
  const dims = patternDimensions(data.descriptive, data.observations);
  const { keys } = patternFocus(data.descriptive, dims, scope, missing, [
    "a",
    "b",
  ]);
  expect(keys).toEqual(["original:L1"]);
  expect(selectionObjects(data, {missing_pattern: missing, missing_scope: scope})).toEqual(keys);
  const audit = selectedSampleReading(data, {
    missing_pattern: missing, missing_scope: scope, object_keys: keys,
  }).audit;
  expect(audit).toEqual({ base: "candidates", base_scope: scope, site_indices: [1], complement: false });
  const outside = selectedSampleReading(data, {
    missing_pattern: missing, missing_scope: { ...scope, column_id: "b" },
  });
  expect(outside.outside).toBe(true);
  expect(outside.audit).toMatchObject({ base_scope: { base: "all", group: scope.group }, site_indices: [1] });
  const plot = spatialOverview(
    data,
    null,
    "availability",
    keys,
    false,
    undefined,
    scope,
  );
  expect(plot.points.flatMap((p) => plot.pointObjects.get(p.key))).toEqual([
    "original:L0",
    "original:L1",
  ]);
  expect(plot.topology.languages.map((l) => l.object_key)).toEqual([
    "original:L0",
    "original:L1",
  ]);
  const all = spatialOverview(
    data,
    null,
    "availability",
    ["original:L1", "original:L2"],
    false,
    undefined,
    { ...scope, group: null },
  );
  expect(all.scopeLabel).toContain("地图 1 / 2");
  expect(all.topology.languages).toHaveLength(3);
});

it("keeps the stable group key for selection and the displayed name for a follow-up", () => {
  const dims = patternDimensions(data.descriptive, data.observations);
  const west = dims.find(d => d.key === "catalog.district")!.groups.find(g => g.key === "West")!;
  const family = {key: "family", label: "Glottolog 语系",
    groups: [{ ...west, key: "fami1234", label: "Family name" }]};
  const scope = {base: "all" as const, group: { dimension: family.key, key: "fami1234" }};
  const { keys, label } = patternFocus(data.descriptive, [family], scope, missing, ["a", "b"]);
  expect(keys).toEqual(["original:L1"]);
  expect(label).toContain("Family name，");
  expect(label).not.toContain(scope.group.key);
  expect(patternFocus(data.descriptive, [], scope, missing, ["a", "b"]).keys).toEqual([]);
});
