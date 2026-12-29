import { languageCountUnit } from "./sampleReasons";
import { explorationColumnId } from "./explorationColumns";
import { formatNumber } from "../../shared/formatNumber";
import type { ExplorationQuery } from "../../shared/api/workspace";
import type { VisualizationPlotData as ExplorationResult } from "../../shared/api/visualizations";
import type { ClassificationCoverage } from "./ClassificationForest";
import type { RecordMapPoint } from "./FrozenRecordMap";
import {
  availabilityColors,
  plotColors,
  categoryColor,
  sequentialColor,
} from "../../shared/scientificVisuals";

export type ExplorationSampleSite = NonNullable<
  ExplorationResult["descriptive"]["sample_sites"]
>[number];

export const selectionExcludedSite = (site: ExplorationSampleSite) =>
  Object.values(site.reasons ?? {}).length > 0 &&
  Object.values(site.reasons ?? {}).every(
    (reason) => reason === "outside_category_selection",
  );

export const explorationSiteKey = (site: ExplorationSampleSite) =>
  JSON.stringify([site.language_key, site.society_key]);

/** A selected society identifies its actual connection. A language selected on
 * its own highlights all its connections; adding one society must not highlight
 * that language's other societies as if they shared the selected missing pattern. */
export function selectedExplorationSites(
  sites: ExplorationSampleSite[],
  selectedObjects: string[],
) {
  const selected = new Set(selectedObjects);
  const specificLanguages = new Set(
    sites
      .filter((site) => site.society_key && selected.has(site.society_key))
      .map((site) => site.language_key),
  );
  return sites.filter(
    (site) =>
      (site.society_key && selected.has(site.society_key)) ||
      (!specificLanguages.has(site.language_key) &&
        site.object_keys.some((key) => selected.has(key))),
  );
}

export function matchesPattern(site: ExplorationSampleSite, reasons: Record<string, string>) {
  const entries = Object.entries(reasons);
  if (!entries.length) return site.common_usable === true;
  return Object.keys(site.reasons ?? {}).length === entries.length &&
    entries.every(([id, reason]) => site.reasons?.[id] === reason);
}

export function missingPatternLabel(data: ExplorationResult["descriptive"], pattern: Record<string, string>) {
  const incomplete = Object.keys(pattern).length > 0;
  const title = incomplete ? "所选缺失组合" : "共同有效样本";
  const n = incomplete ? data.missing_patterns?.find(p =>
    Object.keys(pattern).length === Object.keys(p.reasons).length &&
    Object.entries(pattern).every(([id, reason]) => p.reasons[id] === reason)
  )?.units : data.common_units;
  const unit = incomplete ? data.missing_pattern_unit : data.candidate_unit;
  return n == null ? title : `${title} · ${n} ${unit === "original_language" ? languageCountUnit : unit === "original_society" ? "条社会记录" : "条候选记录"}`;
}

export function explorationPatternObjects(sites: ExplorationSampleSite[], reasons: Record<string, string>) {
  return [...new Set(sites.filter(site => matchesPattern(site, reasons)).flatMap(site => site.object_keys))];
}

/** Domain supplies complete, full-range joint labels and denominators; geometry
 * alone caps sectors at one fifth. No original values are re-evaluated here. */
export function coordinates({ latitude, longitude }: {
  latitude: number | null;
  longitude: number | null;
}) {
  if (latitude === null || longitude === null ||
      !Number.isFinite(latitude) || !Number.isFinite(longitude) ||
      Math.abs(latitude) > 90 || Math.abs(longitude) > 180)
    return undefined;
  return { latitude, longitude };
}

export function explorationJointPoints(
  descriptive: {
    basis: string;
    sample_sites: ExplorationSampleSite[];
  },
  selectedObjects: string[],
  exactSites?: Set<ExplorationSampleSite>,
): RecordMapPoint[] {
  const selected = exactSites ?? new Set(
    selectedExplorationSites(descriptive.sample_sites, selectedObjects),
  );
  const paired = descriptive.basis === "language_equal_paired";
  return descriptive.sample_sites.flatMap((site) => {
    const position = coordinates(site);
    if (!position) return [];
    const eligible =
      site.common_usable === true
        ? "yes"
        : site.common_usable === false
          ? "no"
          : "unknown";
    const excluded = selectionExcludedSite(site);
    const stateLabel = excluded
      ? "未纳入"
      : site.common_usable === true
        ? "共同可用"
        : site.common_usable === false
          ? "未共同可用"
          : "共同可用性未确定";
    const n = site.complete_societies;
    return [
      {
        key: explorationSiteKey(site),
        name: site.name,
        role: site.society_key !== null ? "society" : "language",
        ...position,
        state: excluded
          ? "excluded_by_selection"
          : eligible === "yes"
            ? "usable"
            : eligible === "no"
              ? "unavailable"
              : "unresolved",
        stateLabel: paired
          ? `${stateLabel} · ${site.society_key !== null ? "社会位置" : "语言位置（未配对）"} · 有效社会 n=${n ?? "未知"}${site.weight !== null ? ` · 权重 ${formatNumber(site.weight)}` : ""}`
          : stateLabel,
        selected: selected.has(site),
        muted: false,
        color: excluded
          ? plotColors.axis
          : eligible === "yes"
            ? availabilityColors.usable
            : eligible === "no"
              ? availabilityColors.unavailable
              : availabilityColors.unresolved,
        eligible,
        ...(paired
          ? {
              sector:
                site.common_usable === false
                  ? 0
                  : n !== null && n > 0
                    ? 1 / Math.min(n, 5)
                    : null,
            }
          : {}),
      },
    ];
  });
}

type Observation = ExplorationResult["observations"][number];
type RangeObject = Pick<
  Observation,
  | "object_key"
  | "object_id"
  | "name"
  | "unit"
  | "glottocode"
  | "family_root"
  | "family_name"
  | "society_area"
>;
export type SelectionOperation = "replace" | "toggle";

/** One display object per source identity. Original observations remain in the table. */
export function explorationObjects<T extends { object_key: string }>(
  rows: T[],
) {
  return [...new Map(rows.map((row) => [row.object_key, row])).values()];
}

/** Topology can include sample variables outside the displayed focus. Keep these languages selectable. */
export function explorationRangeObjects(
  rows: Observation[],
  topology?: ExplorationResult["topology"],
): RangeObject[] {
  const objects = new Map<string, RangeObject>(
    explorationObjects(rows).map((row) => [row.object_key, row]),
  );
  const nodes = new Map(topology?.nodes.map((node) => [node.id, node]));
  for (const language of topology?.languages ?? []) {
    if (objects.has(language.object_key)) continue;
    let ancestor = language.node_id ? nodes.get(language.node_id) : undefined;
    while (ancestor?.parent_id && nodes.has(ancestor.parent_id))
      ancestor = nodes.get(ancestor.parent_id);
    const root = ancestor?.parent_id === null ? ancestor : undefined;
    objects.set(language.object_key, {
      object_key: language.object_key,
      object_id: language.glottocode ?? language.language_id,
      name: language.name,
      unit: "original_language_record",
      glottocode: language.glottocode,
      family_root: root?.glottocode ?? null,
      family_name: root?.name ?? null,
      society_area: null,
    });
  }
  return [...objects.values()];
}

export function explorationSelectionLabel(
  keys: string[],
  objects: RangeObject[],
  groupName?: string,
  sites: ExplorationSampleSite[] = [],
): string | undefined {
  if (!keys.length) return undefined;
  const selected = new Set(keys);
  const members = objects.filter(({ object_key }) => selected.has(object_key));
  if (selected.size === 1 && members.length === 1 && !groupName) {
    const member = members[0];
    const unit =
      member.unit === "original_language_record" ? "原语言" : "原社会";
    return `${unit} · ${member.name ?? member.object_id ?? member.object_key}`;
  }
  const units = new Map(
    members.map(({ object_key, unit }) => [object_key, unit]),
  );
  for (const { language_key, society_key } of sites) {
    if (language_key && selected.has(language_key) && !units.has(language_key))
      units.set(language_key, "original_language_record");
    if (society_key && selected.has(society_key) && !units.has(society_key))
      units.set(society_key, "original_society_record");
  }
  const languages = [...units.values()].filter(
    (unit) => unit === "original_language_record",
  ).length;
  const societies = [...units.values()].filter(
    (unit) => unit === "original_society_record",
  ).length;
  const unknown = selected.size - languages - societies;
  return [
    groupName,
    languages ? `${languages} 条语言记录` : undefined,
    societies ? `${societies} 条社会记录` : undefined,
    unknown ? `${unknown} 个原对象` : undefined,
  ]
    .filter(Boolean)
    .join(" · ");
}

export function observationAvailability(
  row: Observation,
): "usable" | "unavailable" | "unresolved" | "excluded_by_selection" {
  if (row.unit_observation_count > 1) return "unresolved";
  return row.unit_usable === true
    ? row.selection_eligible === false
      ? "excluded_by_selection"
      : "usable"
    : row.unit_usable === false
      ? "unavailable"
      : "unresolved";
}

export function explorationCoverage(
  rows: Observation[],
  label: string,
  languages: ExplorationResult["topology"]["languages"],
): ClassificationCoverage {
  const byObject = new Map(
    rows
      .filter((row) => row.unit === "original_language_record")
      .map((row) => [row.object_key, observationAvailability(row)]),
  );
  return {
    label,
    byLanguage: new Map(
      languages.flatMap((language) => {
        const state = byObject.get(language.object_key);
        return state ? [[language.language_id, state] as const] : [];
      }),
    ),
  };
}

/** Toggle a whole branch/box together; partially selected groups become fully selected. */
export function selectExplorationObjects(
  current: string[],
  incoming: string[],
  operation: SelectionOperation,
) {
  if (operation === "replace") return [...new Set(incoming)];
  const next = new Set(current);
  const remove = incoming.length > 0 && incoming.every((key) => next.has(key));
  for (const key of incoming) remove ? next.delete(key) : next.add(key);
  return [...next];
}

/** Translate an explicit range action to the existing query, without adopting a plan. */
export function selectionRange(
  query: ExplorationQuery,
  rows: RangeObject[],
  selected: string[],
  selectedRoots: string[],
  dimension: "language" | "area",
  action: "keep" | "exclude",
): ExplorationQuery {
  const selectedSet = new Set(selected);
  const objects = explorationObjects(rows);
  if (dimension === "area") {
    const societies = objects.filter(
      (row) =>
        row.unit === "original_society_record" &&
        selectedSet.has(row.object_key),
    );
    if (!societies.length)
      throw new Error("先选择社会对象，再按其所属 Area 调整范围。");
    if (societies.some((row) => row.society_area == null))
      throw new Error(
        "所选社会包含未知 Area；请先移除这些对象，或在范围窗口选择地区。",
      );
    const areas = [...new Set(societies.map((row) => row.society_area!))];
    return {
      ...query,
      offset: 0,
      society_areas:
        action === "keep"
          ? areas
          : (query.society_areas?.filter((area) => !areas.includes(area)) ??
            null),
      excluded_society_areas:
        action === "exclude"
          ? [...new Set([...(query.excluded_society_areas ?? []), ...areas])]
          : (query.excluded_society_areas?.filter(
              (area) => !areas.includes(area),
            ) ?? null),
    };
  }
  const languages = objects.filter(
    (row) => row.unit === "original_language_record",
  );
  const chosen = languages.filter((row) => selectedSet.has(row.object_key));
  if (!chosen.length) throw new Error("先选择语言或分类分支。");
  const roots = selectedRoots.filter((root) => {
    const members = languages.filter((row) => row.family_root === root);
    return (
      members.length > 0 &&
      members.every((row) => selectedSet.has(row.object_key))
    );
  });
  if (
    roots.length &&
    chosen.every((row) => row.family_root && roots.includes(row.family_root))
  ) {
    return {
      ...query,
      offset: 0,
      family_roots:
        action === "keep"
          ? roots
          : (query.family_roots?.filter((root) => !roots.includes(root)) ??
            null),
      excluded_family_roots:
        action === "exclude"
          ? [...new Set([...(query.excluded_family_roots ?? []), ...roots])]
          : (query.excluded_family_roots?.filter(
              (root) => !roots.includes(root),
            ) ?? null),
    };
  }
  const retained =
    action === "keep"
      ? chosen
      : languages.filter((row) => !selectedSet.has(row.object_key));
  if (retained.some((row) => row.glottocode == null))
    throw new Error(
      "要保留的范围含缺少语言编码的记录，无法保存为指定语言范围；可改按完整语系筛选。",
    );
  const codes = [...new Set(retained.map((row) => row.glottocode!))];
  // A source record is not interchangeable with another record sharing its Glottocode.
  const retainedKeys = new Set(retained.map((row) => row.object_key));
  const retainedCodes = new Set(codes);
  if (
    languages.some(
      (row) =>
        retainedCodes.has(row.glottocode!) !== retainedKeys.has(row.object_key),
    )
  )
    throw new Error(
      "不同原语言记录共用同一语言编码；请一起选择这些记录，或按语系筛选。",
    );
  return { ...query, offset: 0, glottocodes: codes };
}

type Distribution = ExplorationResult["descriptive"]["variables"][number];

export function spatialNumericBounds(
  distribution: Distribution | undefined,
): [number, number] | undefined {
  const { minimum, maximum } =
    (distribution?.kind === "continuous" ? distribution.numeric : null) ?? {};
  return minimum != null && maximum != null ? [minimum, maximum] : undefined;
}

export function spatialPointColor(
  row: Observation,
  distribution: Distribution | undefined,
  mode: "value" | "availability",
  continuous = distribution?.kind === "continuous",
) {
  const state = observationAvailability(row);
  if (mode === "availability" || state !== "usable")
    return state === "excluded_by_selection"
      ? plotColors.axis
      : availabilityColors[state];
  if (continuous) {
    if (typeof row.value !== "number" || !Number.isFinite(row.value))
      return availabilityColors.unresolved;
    const [low, high] = spatialNumericBounds(distribution) ?? [
      row.value,
      row.value,
    ];
    return sequentialColor(row.value, low, high);
  }
  return categoryColor(String(row.value), explorationColumnId(row));
}

export function commonSpatialCoverage(
  topology: ExplorationResult["topology"],
  sites: NonNullable<ExplorationResult["descriptive"]["sample_sites"]>,
) {
  const byObject = new Map<
    string,
    ReturnType<typeof observationAvailability>
  >();
  const originals = new Set(topology.languages.map(language => language.object_key));
  for (const site of sites) {
    // A cross-source site can use a Glottocode as its join key. Tree tips
    // still describe individual database records, including distinct aliases.
    for (const key of site.object_keys) {
      if (!originals.has(key) || key === site.society_key) continue;
      const previous = byObject.get(key);
      if (previous === "usable") continue;
      byObject.set(
        key,
        site.common_usable === true
          ? "usable"
          : site.common_usable == null || previous === "unresolved"
            ? "unresolved"
            : !selectionExcludedSite(site) || previous === "unavailable"
              ? "unavailable"
              : "excluded_by_selection",
      );
    }
  }
  return {
    label: "整组共同可用",
    byLanguage: new Map(
      topology.languages.map((language) => [
        language.language_id,
        byObject.get(language.object_key) ?? "unresolved",
      ]),
    ),
  };
}

export function spatialPointLabel(
  row: Observation,
  distribution: Distribution | undefined,
  mode: "value" | "availability",
  stateLabel: string,
) {
  const state = observationAvailability(row);
  if (row.unit_observation_count > 1) return "未确定 · 多条原观察";
  if (state === "excluded_by_selection") return "未纳入";
  if (state === "unresolved")
    return row.status === "usable" ? "未确定" : `未确定 · ${stateLabel}`;
  if (mode === "availability" || state !== "usable") return stateLabel;
  if (distribution?.kind === "continuous" && typeof row.value === "number")
    return formatNumber(row.value);
  const code = String(row.value);
  return (
    distribution?.categories?.find((item) => item.code === code)?.label ?? code
  );
}
