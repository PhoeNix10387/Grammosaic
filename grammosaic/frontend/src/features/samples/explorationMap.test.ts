import { categoryColor } from "../../shared/scientificVisuals";
import { expect, it } from "vitest";
import type {
  ExplorationQuery,
  ExplorationResult,
} from "../../shared/api/workspace";
import { classificationFixture } from "./__fixtures__/classification";
import {
  commonSpatialCoverage,
  explorationCoverage,
  explorationJointPoints,
  explorationRangeObjects,
  observationAvailability,
  spatialPointColor,
  selectionRange,
  selectedExplorationSites,
  explorationPatternObjects,
} from "./explorationMap";

it("reads common coverage by original tip even when a site joins several databases", () => {
  const languages = ["a:1", "b:2", "a:3", "c:4"].map((key) => ({
    language_id: key, object_key: key, glottocode: "abcd1234",
  }));
  const sites = [
    {language_key:"abcd1234", society_key:"c:4", object_keys:["a:1","b:2","c:4"],
      common_usable:true, reasons:{}},
    {language_key:"abcd1234", society_key:null, object_keys:["a:3"], common_usable:false,
      reasons:{A:"null_value"}},
  ];
  const {byLanguage} = commonSpatialCoverage(
    {languages} as ExplorationResult["topology"],
    sites as unknown as NonNullable<ExplorationResult["descriptive"]["sample_sites"]>,
  );
  expect(Object.fromEntries(byLanguage)).toEqual({
    "a:1":"usable", "b:2":"usable", "a:3":"unavailable", "c:4":"unresolved",
  });
});

it("keeps a selected connection distinct from siblings sharing the same language", () => {
  const sites = [
    {
      language_key: "L",
      society_key: "S1",
      object_keys: ["L", "S1"],
      reasons: { X: "null_value" },
    },
    {
      language_key: "L",
      society_key: "S2",
      object_keys: ["L", "S2"],
      reasons: { Z: "null_value" },
    },
    {
      language_key: "U",
      society_key: null,
      object_keys: ["U"],
      reasons: { __link__: "no_fixed_pair" },
    },
  ] as unknown as NonNullable<ExplorationResult["descriptive"]["sample_sites"]>;
  expect(selectedExplorationSites(sites, ["L"])).toEqual(sites.slice(0, 2));
  expect(selectedExplorationSites(sites, ["L", "S1"])).toEqual([sites[0]]);
  expect(selectedExplorationSites(sites, ["L", "S1", "U"])).toEqual([
    sites[0],
    sites[2],
  ]);
  expect(explorationPatternObjects(sites, { X: "null_value" })).toEqual([
    "L",
    "S1",
  ]);
  expect(explorationPatternObjects(sites, {})).toEqual([]);
});

it("renders joint sites using domain labels and n while retaining single-source object geometry", () => {
  const site = {
    language_key: "language",
    society_key: "society",
    object_keys: ["language", "society"],
    common_usable: true,
    complete_societies: 8,
    weight: 1 / 8,
    longitude: 20,
    latitude: 10,
    name: "原地点",
  };
  const points = explorationJointPoints(
    {
      basis: "language_equal_paired",
      sample_sites: [
        site,
        { ...site, society_key: "missing", common_usable: false, weight: null },
        {
          ...site,
          society_key: "unknown",
          common_usable: null,
          complete_societies: null,
          weight: null,
        },
        { ...site, society_key: "unlocated", latitude: null },
      ],
    },
    ["language"],
  );
  expect(points).toHaveLength(3);
  expect(points[0]).toMatchObject({
    role: "society",
    sector: 1 / 5,
    eligible: "yes",
    selected: true,
  });
  expect(points[0].stateLabel).toContain("n=8");
  expect(points[0].stateLabel).toContain("0.125");
  expect(points[0].stateLabel).toContain("社会位置");
  expect(points[1]).toMatchObject({ sector: 0, eligible: "no" });
  expect(points[2]).toMatchObject({ sector: null, eligible: "unknown" });
  const original = explorationJointPoints(
    { basis: "society_equal", sample_sites: [site] },
    [],
  );
  expect(original[0].role).toBe("society");
  expect(original[0].sector).toBeUndefined();
  const unlinked = explorationJointPoints(
    {
      basis: "language_equal_paired",
      sample_sites: [
        { ...site, society_key: null, common_usable: false, weight: null },
      ],
    },
    [],
  );
  expect(unlinked[0].role).toBe("language");
  expect(unlinked[0].stateLabel).toContain("语言位置（未配对）");
});

type Observation = ExplorationResult["observations"][number];
const language = (
  key: string,
  code: string | null,
  extra: Partial<Observation> = {},
): Observation => ({
  variable_id: "Y",
  column_id: "Y",
  source: "synthetic",
  source_version: null,
  object_key: key,
  object_id: key,
  name: key,
  unit: "original_language_record",
  glottocode: code,
  family_root: "root",
  family_name: "Family",
  classification_status: "available",
  latitude: 10,
  longitude: 20,
  observation_id: key,
  ordinal: 0,
  value_present: true,
  raw_value: 1,
  value: 1,
  status: "usable",
  selection_eligible: true,
  unit_usable: true,
  unit_observation_count: 1,
  raw_record: null,
  society_area: null,
  ...extra,
});
const query: ExplorationQuery = {
  variables: ["Y"],
  sample_variables: ["Y", "X"],
  family_roots: ["root"],
  glottocodes: null,
  society_areas: ["Africa", "Asia"],
  excluded_society_areas: ["Europe"],
  excluded_family_roots: ["other-root"],
  offset: 100,
  limit: 50,
};
it.each(["keep", "exclude"] as const)(
  "refuses to silently merge original records sharing a Glottocode when applying %s",
  (action) => {
    const rows = [
      language("source:a", "shared"),
      language("source:b", "shared"),
      language("source:c", "unique"),
    ];
    expect(() =>
      selectionRange(query, rows, ["source:a"], [], "language", action),
    ).toThrow("不同原语言记录共用同一语言编码");
    const result = selectionRange(
      query,
      rows,
      ["source:a", "source:b"],
      [],
      "language",
      action,
    );
    expect(result.glottocodes).toEqual(
      action === "keep" ? ["shared"] : ["unique"],
    );
    expect(result).toMatchObject({
      sample_variables: ["Y", "X"],
      society_areas: ["Africa", "Asia"],
      excluded_society_areas: ["Europe"],
      excluded_family_roots: ["other-root"],
      offset: 0,
      limit: 50,
    });
    expect(query.offset).toBe(100);
  },
);
it("keeps topology languages from non-displayed sample variables available to exact language and complete-family filtering", () => {
  const topology = { ...classificationFixture(), read_assets_id: "assets" };
  const rows = [language("original:L0", "branch")];
  const objects = explorationRangeObjects(rows, topology);
  expect(
    objects.filter((object) => object.object_key === "original:L0"),
  ).toHaveLength(1);
  expect(
    objects.find((object) => object.object_key === "original:L2"),
  ).toMatchObject({
    glottocode: "internal",
    family_root: "root",
    unit: "original_language_record",
  });
  expect(
    selectionRange(query, objects, ["original:L2"], [], "language", "keep")
      .glottocodes,
  ).toEqual(["internal"]);
  const allRootRecords = objects
    .filter((object) => object.family_root === "root")
    .map((object) => object.object_key);
  expect(
    selectionRange(
      query,
      objects,
      allRootRecords,
      ["root"],
      "language",
      "keep",
    ),
  ).toMatchObject({
    family_roots: ["root"],
    glottocodes: null,
    sample_variables: ["Y", "X"],
    society_areas: query.society_areas,
  });
});
it("uses supplied availability rather than raw values, and keeps original record identities distinct in coverage", () => {
  const uncertain = language("source:a", "shared", {
    selection_eligible: true,
    unit_usable: null,
    raw_value: 99,
    value: 99,
    status: "usable",
  });
  const unavailable = language("source:b", "shared", {
    selection_eligible: true,
    unit_usable: false,
    raw_value: 42,
  });
  const society = language("society:s", null, {
    unit: "original_society_record",
  });
  expect(observationAvailability(uncertain)).toBe("unresolved");
  expect(observationAvailability(unavailable)).toBe("unavailable");
  const coverage = explorationCoverage(
    [uncertain, unavailable, society],
    "原变量",
    [
      { language_id: "classification-a", object_key: "source:a" },
      { language_id: "classification-b", object_key: "source:b" },
    ] as ExplorationResult["topology"]["languages"],
  );
  expect([...coverage.byLanguage]).toEqual([
    ["classification-a", "unresolved"],
    ["classification-b", "unavailable"],
  ]);
  expect(coverage.label).toBe("原变量");
});
it("can exclude unmapped originals when the remaining language set is representable, including an explicit empty range", () => {
  const rows = [language("unknown", null), language("known", "code")];
  expect(
    selectionRange(query, rows, ["unknown"], [], "language", "exclude")
      .glottocodes,
  ).toEqual(["code"]);
  expect(
    selectionRange(query, rows, ["unknown", "known"], [], "language", "exclude")
      .glottocodes,
  ).toEqual([]);
  expect(() =>
    selectionRange(query, rows, ["unknown"], [], "language", "keep"),
  ).toThrow("缺少语言编码");
});
it.each(["keep", "exclude"] as const)(
  "changes only Area conditions during society %s and rejects missing Area identities",
  (action) => {
    const society = language("society:s", null, {
      unit: "original_society_record",
      society_area: "Africa",
    });
    const result = selectionRange(
      query,
      [society],
      [society.object_key],
      [],
      "area",
      action,
    );
    expect(result).toMatchObject({
      variables: query.variables,
      sample_variables: query.sample_variables,
      family_roots: query.family_roots,
      glottocodes: query.glottocodes,
      excluded_family_roots: query.excluded_family_roots,
      offset: 0,
    });
    expect(result.society_areas).toEqual(
      action === "keep" ? ["Africa"] : ["Asia"],
    );
    expect(result.excluded_society_areas).toEqual(
      action === "keep" ? ["Europe"] : ["Europe", "Africa"],
    );
    expect(() =>
      selectionRange(
        query,
        [{ ...society, society_area: null }],
        [society.object_key],
        [],
        "area",
        action,
      ),
    ).toThrow("所选社会包含未知 Area");
  },
);

it("uses a category’s original variable and code through ordering, filtering and label changes", () => {
  const row = language("source:a", "abcd", {
    value: "Y1-0",
    variable_id: "grambank:Y1",
    column_id: "grambank:Y1",
  });
  const distribution = {
    variable_id: row.variable_id,
    kind: "nominal",
    categories: [
      { code: "Y1-1", label: "Present" },
      { code: "Y1-0", label: "Absent" },
    ],
  } as ExplorationResult["descriptive"]["variables"][number];
  const filtered = {
    ...distribution,
    categories: [{ ...distribution.categories![1], label: "Renamed" }],
  };
  const color = spatialPointColor(row, distribution, "value");
  expect(color).toBe(categoryColor("Y1-0", "grambank:Y1"));
  expect(spatialPointColor(row, filtered, "value")).toBe(color);
  expect(spatialPointColor(row, undefined, "value")).toBe(color);
  expect(
    spatialPointColor(
      { ...row, variable_id: "wals:Y1", column_id: "wals:Y1" },
      undefined,
      "value",
    ),
  ).toBe(categoryColor("Y1-0", "wals:Y1"));
});

it("keeps category exclusions separate from missing values and duplicates", () => {
  const excluded = language("l1", "lang0001", {
    status: "usable",
    unit_usable: true,
    selection_eligible: false,
  });
  expect(observationAvailability(excluded)).toBe("excluded_by_selection");
  expect(spatialPointColor(excluded, undefined, "value")).not.toBe(
    spatialPointColor({ ...excluded, unit_usable: false }, undefined, "value"),
  );
  expect(observationAvailability({ ...excluded, unit_usable: false })).toBe(
    "unavailable",
  );
  expect(
    observationAvailability({ ...excluded, unit_observation_count: 2 }),
  ).toBe("unresolved");
  const points = explorationJointPoints(
    {
      basis: "language_equal",
      sample_sites: [
        {
          language_key: "l1",
          society_key: null,
          object_keys: ["l1"],
          longitude: 0,
          latitude: 0,
          name: "L",
          common_usable: false,
          weight: null,
          complete_societies: null,
          reasons: { Y: "outside_category_selection" },
        },
      ],
    },
    [],
  );
  expect(points[0].state).toBe("excluded_by_selection");
  expect(points[0].stateLabel).toBe("未纳入");
});
