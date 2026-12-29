import { expect, it } from "vitest";
import type { VisualizationPlotData } from "../../shared/api/visualizations";
import {
  availabilityColors,
  categoryColor,
  sequentialColor,
} from "../../shared/scientificVisuals";
import { classificationFixture } from "./__fixtures__/classification";
import {
  explorationSiteKey,
  type ExplorationSampleSite,
} from "./explorationMap";
import { spatialOverview } from "./spatialOverview";
import { treeMeasurement } from "./treeMeasurement";

const language = "original:L0";
const unpaired = "original:L1";

function observation(
  variable: string,
  key: string,
  value: string | number | null,
  overrides: Partial<VisualizationPlotData["observations"][number]> = {},
): VisualizationPlotData["observations"][number] {
  return {
    variable_id: variable,
    column_id: variable,
    object_key: key,
    object_id: key,
    name: key,
    unit:
      variable === "Y" ? "original_language_record" : "original_society_record",
    glottocode: null,
    family_root: null,
    family_name: null,
    latitude: -5,
    longitude: -10,
    value,
    status: value === null ? "null_value" : "usable",
    selection_eligible: true,
    unit_usable: value !== null,
    unit_observation_count: 1,
    ...overrides,
  };
}

function site(
  languageKey: string | null,
  societyKey: string | null,
  overrides: Partial<ExplorationSampleSite> = {},
): ExplorationSampleSite {
  return {
    language_key: languageKey,
    society_key: societyKey,
    object_keys: [languageKey, societyKey].filter(
      (key): key is string => key !== null,
    ),
    longitude: 20,
    latitude: 30,
    common_usable: true,
    complete_societies: 1,
    weight: 1,
    name: societyKey ?? languageKey ?? "",
    ...overrides,
  };
}

function fixture() {
  const sites = [
    site(language, "s:a"),
    site(language, "s:b", {
      longitude: 40,
      common_usable: false,
      weight: null,
      reasons: { X: "null_value" },
    }),
    site(language, "s:no-area", {
      longitude: 70,
      common_usable: null,
      weight: null,
    }),
    site(language, "s:unlocated", {
      longitude: null,
      common_usable: false,
      weight: null,
    }),
    site(unpaired, null, {
      longitude: 15,
      common_usable: false,
      weight: null,
      reasons: { __link__: "no_fixed_pair" },
    }),
    site("original:L2", "s:outside", {
      object_keys: ["s:outside"],
      common_usable: false,
      weight: null,
      reasons: { __link__: "fixed_language_outside_scope" },
    }),
  ];
  const data = {
    topology: classificationFixture(),
    variables: [
      { variable_id: "Y", unit: "original_language_record" },
      { variable_id: "X", unit: "original_society_record" },
      { variable_id: "Z", unit: "original_society_record" },
    ],
    observations: [
      observation("Y", language, "yes"),
      observation("Y", unpaired, "no"),
      observation("X", "s:a", "A", { society_area: "Area A" }),
      observation("X", "s:b", null, { society_area: "Area B" }),
      observation("X", "s:no-area", "B"),
      observation("X", "s:unlocated", null, { society_area: "Area B" }),
      observation("X", "s:outside", "A", { society_area: "Area A" }),
      observation("Z", "s:a", 5),
    ],
    descriptive: {
      basis: "language_equal_paired",
      sample_sites: sites,
      variables: [
        {
          variable_id: "Y",
          kind: "nominal",
          categories: [{ code: "yes", label: "Source yes" }],
        },
        {
          variable_id: "X",
          kind: "nominal",
          categories: [{ code: "A", label: "Source A" }],
        },
        {
          variable_id: "Z",
          kind: "continuous",
          numeric: { minimum: 0, maximum: 10 },
        },
      ],
    },
  } as unknown as VisualizationPlotData;
  return { data, sites };
}

it("places Y on fixed society sites while retaining the unpaired original language position", () => {
  const { data, sites } = fixture();
  const overview = spatialOverview(data, "Y", "value", [language, "s:b"]);
  const [a, b, noArea, orphan, outside] = overview.points;
  const color = categoryColor("yes", "Y");
  expect(a).toMatchObject({
    key: explorationSiteKey(sites[0]),
    role: "society",
    longitude: 20,
    latitude: 30,
    color,
    stateLabel: "Source yes · 固定配对份额 0.25",
    area: "Area A",
    areaRecordKey: language,
    sector: 0.25,
    areaWeight: 0.25,
    selected: false,
  });
  expect(b).toMatchObject({
    key: explorationSiteKey(sites[1]),
    longitude: 40,
    color,
    area: "Area B",
    areaWeight: 0.25,
    selected: true,
  });
  expect(overview.pointObjects.get(b.key)).toEqual([language, "s:b"]);
  expect(noArea.area).toBeUndefined();
  expect(orphan).toMatchObject({
    longitude: 15,
    role: "language",
    color: categoryColor("no", "Y"),
  });
  expect(orphan.area).toBeUndefined();
  expect(outside.area).toBeUndefined();
  expect(overview.pointObjects.get(outside.key)).toEqual(["s:outside"]);
  expect(overview.languageColorSegments.get("L0")).toEqual([
    { color, label: "Source yes" },
  ]);
  expect(overview.areaEnabled).toBe(true);
  expect(overview.areaUnitLabel).toBe("语言侧对象");
});

it("gives X segments the same colors and structural weights as its actual fixed sites", () => {
  const { data } = fixture();
  const { points, languageColorSegments } = spatialOverview(
    data,
    "X",
    "value",
    [],
  );
  const a = categoryColor("A", "X");
  expect(points[0]).toMatchObject({
    color: a,
    stateLabel: "Source A · 固定配对份额 0.25",
    areaWeight: 0.25,
  });
  expect(points[1]).toMatchObject({
    color: availabilityColors.unavailable,
    stateLabel: "空值 · 固定配对份额 0.25",
    areaWeight: 0.25,
  });
  expect(points[3]).toMatchObject({
    role: "language",
    color: availabilityColors.unresolved,
    stateLabel: "无固定配对",
  });
  expect(languageColorSegments.get("L0")).toEqual([
    { color: a, label: "Source A", weight: 0.25 },
    { color: availabilityColors.unavailable, label: "空值", weight: 0.25 },
    { color: categoryColor("B", "X"), label: "B", weight: 0.25 },
    { color: availabilityColors.unavailable, label: "空值", weight: 0.25 },
  ]);
  expect(languageColorSegments.get("L1")).toEqual([
    { color: points[3].color, label: points[3].stateLabel },
  ]);
});

it("keeps the common coverage geometry and uses the fixed-pair allocation only for composition", () => {
  const { data } = fixture();
  const { points, languageColorSegments } = spatialOverview(
    data,
    null,
    "availability",
    [],
  );
  expect(points[0]).toMatchObject({
    sector: 1,
    eligible: "yes",
    areaWeight: 0.25,
  });
  expect(points[0].stateLabel).toContain("有效社会 n=1 · 权重 1");
  expect(points[1]).toMatchObject({
    sector: 0,
    eligible: "no",
    areaWeight: 0.25,
  });
  expect(points[2]).toMatchObject({ sector: 1, eligible: "unknown" });
  expect(
    languageColorSegments
      .get("L0")
      ?.map(({ color, weight }) => [color, weight]),
  ).toEqual([
    [availabilityColors.usable, 0.25],
    [availabilityColors.unavailable, 0.25],
    [availabilityColors.unresolved, 0.25],
    [availabilityColors.unavailable, 0.25],
  ]);
  expect(languageColorSegments.get("L1")).toEqual([
    { color: points[3].color, label: "无固定配对" },
  ]);
});

it("leaves continuous values on their shared scale and enables Area composition for availability", () => {
  const { data } = fixture();
  const overview = spatialOverview(data, "Z", "value", []);
  expect(overview.areaEnabled).toBe(false);
  expect(overview.points[0].area).toBeUndefined();
  expect(overview.points[0].color).toBe(sequentialColor(5, 0, 10));
  expect(overview.languageColorSegments.get("L0")?.[0].color).toBe(
    overview.points[0].color,
  );
  expect(spatialOverview(data, "Z", "availability", []).areaEnabled).toBe(true);
});

it("deduplicates original locations without choosing a duplicate observation and counts each society once", () => {
  const { data } = fixture();
  data.descriptive.basis = "society_equal";
  data.observations.push(
    observation("X", "s:a", "Other", { society_area: "Area A" }),
    observation("X", "s:counted", "Other", { unit_observation_count: 3 }),
  );
  const overview = spatialOverview(data, "X", "value", ["s:a"]);
  const [a] = overview.points;
  expect(overview.points.filter(({ key }) => key === "s:a")).toHaveLength(1);
  expect(a).toMatchObject({
    key: "s:a",
    color: availabilityColors.unresolved,
    stateLabel: "未确定 · 多条原观察",
    areaWeight: 1,
    selected: true,
  });
  expect(overview.points.find(({ key }) => key === "s:counted")?.state).toBe(
    "unresolved",
  );
  expect(overview.pointObjects.get(a.key)).toEqual(["s:a"]);
});

it("keeps ambiguous language originals separate and gives a paired mark no chosen category", () => {
  const { data, sites } = fixture();
  const otherLanguage = "other:L0";
  data.observations.push(observation("Y", otherLanguage, "no"));
  sites[0].object_keys.push(otherLanguage);
  const overview = spatialOverview(data, "Y", "value", []);
  expect(overview.points[0]).toMatchObject({
    color: availabilityColors.unresolved,
    stateLabel: "语言身份不唯一 · 固定配对份额 0.25",
  });
  expect(overview.pointObjects.get(overview.points[0].key)).toEqual([
    language,
    "s:a",
    otherLanguage,
  ]);
  expect(overview.languageColorSegments.get("L0")?.[0].color).toBe(
    categoryColor("yes", "Y"),
  );
});

it("uses the installed Area of each original language position in language-only maps", () => {
  const { data } = fixture();
  data.descriptive.basis = "language_equal";
  data.observations = [
    observation("Y", language, "yes", { society_area: "Language Area A" }),
    observation("Y", unpaired, "no", { society_area: "Language Area B" }),
  ];
  data.descriptive.sample_sites = [
    site(language, null, { latitude: -5, longitude: -10 }),
    site(unpaired, null, { latitude: -5, longitude: -10 }),
  ];
  for (const variable of ["Y", null]) {
    const result = spatialOverview(data, variable, "availability", []);
    expect(result.areaUnitLabel).toBe(variable ? "语言记录" : "语言侧对象");
    expect(result.areaWeightLabel).toBe(variable ? "按语言记录计数" : "按语言侧对象计数");
    expect(
      result.points.map((point) => [point.role, point.area, point.areaWeight]),
    ).toEqual([
      ["language", "Language Area A", 1],
      ["language", "Language Area B", 1],
    ]);
  }
});

it("keeps parallel columns separate on maps and trees without duplicating original units", () => {
  const { data } = fixture();
  data.variables = ["original", "alternative"].map((column_id) => ({
    ...data.variables[0],
    column_id,
    variable_id: "Y",
  }));
  data.observations = [
    observation("Y", language, "yes", { column_id: "original" }),
    observation("Y", language, null, { column_id: "alternative" }),
  ];
  data.descriptive.variables = ["original", "alternative"].map((column_id) => ({
    ...data.descriptive.variables[0],
    column_id,
    variable_id: "Y",
  }));
  const original = spatialOverview(data, "original", "value", []);
  const alternative = spatialOverview(data, "alternative", "value", []);
  expect(original.points[0].state).toBe("usable");
  expect(alternative.points[0].state).toBe("unavailable");
  expect(original.points[0].stateLabel).toContain("Source yes");
  expect(original.pointObjects.get(original.points[0].key)).toEqual([
    language,
    "s:a",
  ]);
  const tree = treeMeasurement(data);
  const languageId = data.topology.languages.find(
    (item) => item.object_key === language,
  )!.language_id;
  expect(tree.summarize([languageId], "original").keys).toEqual([language]);
  expect(tree.summarize([languageId], "original").segments).toEqual([
    expect.objectContaining({ label: "Source yes", count: 1 }),
  ]);
  expect(tree.summarize([languageId], "alternative").segments).toEqual([
    expect.objectContaining({ label: "空值", count: 1 }),
  ]);
});

it("renders excluded categories neutrally in measurement maps and tree summaries", () => {
  const { data } = fixture();
  data.observations = data.observations.map((row) =>
    row.variable_id === "Y" ? { ...row, selection_eligible: false } : row,
  );
  const overview = spatialOverview(data, "Y", "value", []);
  expect(overview.points[0].state).toBe("excluded_by_selection");
  expect(overview.points[0].stateLabel).toContain("未纳入");
  const summary = treeMeasurement(data).summarize(["L0"], "Y", "value");
  expect(JSON.stringify(summary)).toContain("未纳入");
  expect(JSON.stringify(summary)).not.toContain("Source yes");
  data.descriptive.sample_sites![0] = {
    ...data.descriptive.sample_sites![0],
    common_usable: false,
    reasons: { Y: "outside_category_selection" },
    weight: null,
  };
  expect(
    spatialOverview(data, null, "availability", []).points[0],
  ).toMatchObject({
    state: "excluded_by_selection",
    stateLabel: expect.stringContaining("未纳入"),
  });
});

it("hides unavailable marks without reallocating the surviving share or excluding unlocated evidence from the forest", () => {
  const {data} = fixture();
  const complete = spatialOverview(data, "X", "value", []);
  const shown = spatialOverview(data, "X", "value", [], true);
  expect(shown.points).toEqual(complete.points.filter(p => p.state === "usable"));
  expect(shown.languageColorSegments.get("L0")?.map(s => s.weight)).toEqual([0.25, 0.25]);
  expect(shown.topology.languages.map(l => l.language_id)).toEqual(["L0"]);
  expect(complete.topology).toBe(data.topology);
});

it("separates unlocated sites from filtered points and from source rows", () => {
  const { data, sites } = fixture();
  const selected = [language, "s:a", "s:b", "s:unlocated"];
  const all = spatialOverview(data, null, "availability", selected);
  const usable = spatialOverview(data, null, "availability", selected, true);
  expect(all.points.filter(point => point.selected)).toHaveLength(2);
  expect(usable.points.filter(point => point.selected)).toHaveLength(1);
  expect(all.unlocatedSites).toBe(1);
  expect(usable.unlocatedSites).toBe(1);
  const subset = spatialOverview(data, null, "availability", selected, true, new Set([sites[1]]));
  expect(subset.unlocatedSites).toBe(0);
  expect(subset.points.some(point => point.selected)).toBe(false);
  expect(spatialOverview({ ...data, descriptive: { ...data.descriptive, basis: "language_equal" } },
    "Y", "value", selected).unlocatedSites).toBe(0);
});
