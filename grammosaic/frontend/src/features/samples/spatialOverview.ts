import { selectedBucket, type GroupCoverageSelection } from "./coverageSelection";
import { explorationColumnId } from "./explorationColumns";
import type { VisualizationPlotData } from "../../shared/api/visualizations";
import { formatNumber } from "../../shared/formatNumber";
import { availabilityColors, plotColors } from "../../shared/scientificVisuals";
import type { ClassificationColorSegment } from "./ClassificationCrowns";
import {
  coordinates,
  explorationJointPoints,
  matchesPattern,
  selectionExcludedSite,
  explorationSiteKey,
  observationAvailability,
  selectedExplorationSites,
  spatialPointColor,
  spatialPointLabel,
  type ExplorationSampleSite,
} from "./explorationMap";
import type { RecordMapPoint } from "./FrozenRecordMap";
import { availabilityLabel, sampleReason } from "./sampleReasons";
import { inside, n, patternDimensions, scopeMembers, type MissingScope } from "./patternComparison";

type Observation = VisualizationPlotData["observations"][number];
type PointColor = Pick<RecordMapPoint, "state" | "stateLabel"> & {
  color: string;
};

type Selection = {
  site_indices?: number[] | null;
  object_keys?: string[] | null;
  missing_pattern?: Record<string, string> | null;
  missing_scope?: MissingScope | null;
  coverage?: GroupCoverageSelection | null;
};

/** Use the same saved sites for map highlights and the audit. Two sites can
 * share a language, so object membership alone cannot identify a pair. */
export function selectedCoverageSites(data: VisualizationPlotData, selection: Selection) {
  const {site_indices, object_keys, coverage, missing_pattern: pattern, missing_scope: scope} = selection;
  const sites = data.descriptive.sample_sites ?? [];
  if (site_indices?.length) return new Set(site_indices.flatMap(index => sites[index] ?? []));
  if (pattern != null) {
    if (scope?.group) return new Set(scopeMembers(data.descriptive, pattern, scope,
      patternDimensions(data.descriptive, data.observations)));
    return new Set(sites.filter(site => matchesPattern(site, pattern)));
  }
  if (coverage) {
    const indices = selectedBucket(data.descriptive, coverage)?.indices ?? [];
    return new Set(indices.flatMap(index => sites[index] ?? []));
  }
  if (object_keys?.length) return new Set(selectedExplorationSites(sites, object_keys));
}

/** A cited bucket can omit the expanded object list. Resolve it from the
 * same frozen sites, including the group and any exact correspondence slice. */
export function selectionObjects(data: VisualizationPlotData, reading: Selection) {
  if (reading.object_keys) return reading.object_keys;
  const sites = selectedCoverageSites(data, reading);
  return sites && [...new Set(Array.from(sites).flatMap(site => site.object_keys))];
}

export function selectedSampleReading(data: VisualizationPlotData, reading: Selection) {
  const selection = selectedCoverageSites(data, reading);
  const summary = data.descriptive;
  const sites = summary.sample_sites ?? [];
  const paired = summary.basis === "language_equal_paired";
  const { missing_pattern: pattern, missing_scope: scope } = reading;
  const columns = summary.sample_column_ids?.length ? summary.sample_column_ids : summary.sample_variables;
  // A retained pattern can be outside a newly chosen denominator. In that case
  // open its originals against the whole group, never as a fraction of that base.
  const outside = !!(pattern && scope && !inside(pattern, columns, scope));
  const reference: MissingScope | null | undefined = outside ? { base: "all", group: scope?.group } : scope;
  const population = !paired && reference && (reference.group || reference.base !== "all")
    ? reference : undefined;
  // Only a connected row of the paired matrix is counted against actual pairs.
  // A map selection or a row of unpaired endpoints retains the full frame.
  const corresponding = paired && pattern != null && !pattern.__link__;
  return {
    weighting: "members" as const,
    outside,
    audit: {base: corresponding ? "corresponding" as const : "candidates" as const, complement:false,
      ...(population && {base_scope: population}),
      ...(selection && {site_indices: sites.flatMap((site,index)=>selection.has(site)?[index]:[])})},
  };
}

function fixedPairLanguage(site: ExplorationSampleSite) {
  const {
    language_key: language,
    society_key: society,
    object_keys: objects,
  } = site;
  // A fixed assignment can point to a language outside the read scope.
  return language &&
    society &&
    objects.includes(language) &&
    objects.includes(society)
    ? language
    : undefined;
}

function unresolved(stateLabel: string): PointColor {
  return {
    state: "unresolved",
    stateLabel,
    color: availabilityColors.unresolved,
  };
}

function commonColor(site: ExplorationSampleSite): PointColor {
  if (selectionExcludedSite(site))
    return {
      state: "excluded_by_selection",
      stateLabel: "未纳入",
      color: plotColors.axis,
    };
  if (site.common_usable === true)
    return {
      state: "usable",
      stateLabel: "共同可用",
      color: availabilityColors.usable,
    };
  if (site.common_usable === false)
    return {
      state: "unavailable",
      stateLabel: "未共同可用",
      color: availabilityColors.unavailable,
    };
  return unresolved("共同可用性未确定");
}

export function spatialOverview(
  data: VisualizationPlotData,
  variableId: string | null,
  mode: "value" | "availability",
  selectedObjects: string[],
  usableOnly = false,
  exactSites?: Set<ExplorationSampleSite>,
  scope?: MissingScope | null,
  only?: Set<string>,
) {
  const { descriptive, topology } = data;
  const paired = descriptive.basis === "language_equal_paired";
  const bySite = new Map(
    (descriptive.sample_sites ?? []).map((site) => [
      explorationSiteKey(site),
      site,
    ]),
  );
  const sites = [...bySite.values()];
  const distribution = descriptive.variables.find(
    (item) => explorationColumnId(item) === variableId,
  );
  const canShowArea =
    variableId === null ||
    mode === "availability" ||
    distribution?.kind === "nominal" ||
    distribution?.kind === "ordinal";
  const social =
    data.variables.find((item) => explorationColumnId(item) === variableId)
      ?.unit === "original_society_record";
  const selected = new Set(selectedObjects);
  const selectedSites = exactSites ?? new Set(
    selectedExplorationSites(sites, selectedObjects),
  );
  const pointObjects = new Map<string, string[]>();
  const byObject = new Map<string, Observation[]>();
  const objectAreas = new Map<string, string | null>();
  const languagePositions = new Map<string, Observation>();
  for (const row of data.observations) {
    if (explorationColumnId(row) === variableId) {
      const rows = byObject.get(row.object_key);
      if (rows) rows.push(row);
      else byObject.set(row.object_key, [row]);
    }
    if (
      !paired &&
      variableId === null &&
      row.unit === "original_language_record"
    )
      languagePositions.set(row.object_key, row);
    if (!row.society_area?.trim()) continue;
    const area = objectAreas.get(row.object_key);
    objectAreas.set(
      row.object_key,
      area === undefined || area === row.society_area ? row.society_area : null,
    );
  }

  const measurement = (rows: Observation[] | undefined): PointColor => {
    if (!rows?.length) return unresolved("无观察");
    if (rows.length > 1) return unresolved(`未确定 · ${sampleReason("multiple_original_observations")}`);
    const row = rows[0];
    return {
      state: observationAvailability(row),
      stateLabel: spatialPointLabel(
        row,
        distribution,
        mode,
        availabilityLabel[row.status],
      ),
      color: spatialPointColor(row, distribution, mode),
    };
  };

  const linkSites = new Map<string, ExplorationSampleSite[]>();
  const unpairedSites = new Map<string, ExplorationSampleSite>();
  const pairCounts = new Map<string, number>();
  const languageObjects = new Set(
    topology.languages.map((language) => language.object_key),
  );
  for (const site of sites) {
    if (paired) {
      const language = fixedPairLanguage(site);
      if (!language) {
        if (site.society_key === null)
          for (const key of site.object_keys)
            if (languageObjects.has(key)) unpairedSites.set(key, site);
        continue;
      }
      pairCounts.set(language, (pairCounts.get(language) ?? 0) + 1);
    }
    for (const key of new Set(site.object_keys)) {
      if (!languageObjects.has(key)) continue;
      const links = linkSites.get(key);
      if (links) links.push(site);
      else linkSites.set(key, [site]);
    }
  }

  const areaFields = (
    object: string | null,
    recordKey: string | null | undefined,
    weight: number | undefined,
  ) => {
    if (!canShowArea || !object || !recordKey || weight === undefined)
      return {};
    const area = objectAreas.get(object);
    return area ? { area, areaRecordKey: recordKey, areaWeight: weight } : {};
  };
  // Allocate a language's display share over all its in-scope fixed pairs.
  // Common eligibility and the saved contribution weights serve a separate reading.
  const pairWeight = (site: ExplorationSampleSite) => {
    const language = fixedPairLanguage(site);
    const count = language ? pairCounts.get(language) : undefined;
    return count ? 1 / count : undefined;
  };

  const siteColor = (site: ExplorationSampleSite) => {
    if (variableId === null) return commonColor(site);
    if (social)
      return site.society_key
        ? measurement(byObject.get(site.society_key))
        : unresolved(sampleReason(site.reasons?.__link__ ?? "no_fixed_pair"));
    const rows = site.object_keys.flatMap((key) => byObject.get(key) ?? []);
    if (new Set(rows.map((row) => row.object_key)).size > 1)
      return unresolved(sampleReason("ambiguous_language_identity"));
    return measurement(rows);
  };
  const siteArea = (site: ExplorationSampleSite) => {
    if (paired)
      return areaFields(site.society_key, site.language_key, pairWeight(site));
    if (site.society_key)
      return areaFields(site.society_key, site.society_key, 1);
    // The joint language point uses an original record's coordinates. Keep its
    // installed Area and leave conflicting coincident source assignments ungrouped.
    const areas = new Set(
      site.object_keys.flatMap((key) => {
        const row = languagePositions.get(key);
        return row &&
          row.latitude === site.latitude &&
          row.longitude === site.longitude
          ? [objectAreas.get(key)]
          : [];
      }),
    );
    const [area] = areas;
    return canShowArea && area && areas.size === 1 && site.language_key
      ? { area, areaRecordKey: site.language_key, areaWeight: 1 }
      : {};
  };

  let points: RecordMapPoint[];
  if (variableId === null) {
    points = explorationJointPoints(
      { basis: descriptive.basis, sample_sites: sites },
      selectedObjects, selectedSites,
    ).map((point) => {
      const site = bySite.get(point.key)!;
      pointObjects.set(point.key, site.object_keys);
      return { ...point, ...siteArea(site) };
    });
  } else if (paired) {
    points = sites.flatMap((site) => {
      const position = coordinates(site);
      if (!position) return [];
      const key = explorationSiteKey(site);
      pointObjects.set(key, site.object_keys);
      const color = siteColor(site);
      const share = pairWeight(site);
      return [
        {
          ...position,
          ...color,
          stateLabel: `${color.stateLabel}${share !== undefined ? ` · 固定配对份额 ${formatNumber(share)}` : ""}`,
          ...siteArea(site),
          sector: share,
          key,
          name: site.name,
          role: site.society_key ? "society" : "language",
          selected: selectedSites.has(site),
          muted: false,
        },
      ];
    });
  } else {
    points = [...byObject].flatMap(([key, rows]) => {
      const row = rows.find((item) => coordinates(item)) ?? rows[0];
      const position = coordinates(row);
      if (!position) return [];
      const society = row.unit === "original_society_record";
      pointObjects.set(key, [key]);
      return [
        {
          ...position,
          ...measurement(rows),
          ...areaFields(key, key, 1),
          key,
          name: row.name ?? row.object_id,
          role: society ? "society" : "language",
          selected: selected.has(key),
          muted: false,
        },
      ];
    });
  }

  const languageColorSegments = new Map<string, ClassificationColorSegment[]>();
  for (const language of topology.languages) {
    const links = (linkSites.get(language.object_key) ?? [])
      .filter(site => !only || selectedSites.has(site));
    if (variableId !== null && !social) {
      const mark = measurement(byObject.get(language.object_key));
      if (!usableOnly || mark.state === "usable")
        languageColorSegments.set(language.language_id, [{ color: mark.color, label: mark.stateLabel }]);
    } else if (links.length) {
      const segments = links.flatMap(site => {
        const mark = siteColor(site);
        return usableOnly && mark.state !== "usable" ? [] : [{
          color: mark.color, label: mark.stateLabel,
          weight: paired ? pairWeight(site) : 1 / links.length,
        }];
      });
      if (segments.length) languageColorSegments.set(language.language_id, segments);
    } else if (!usableOnly) {
      const unpaired = unpairedSites.get(language.object_key);
      const color = unpaired
        ? siteColor(unpaired).color
        : availabilityColors.unresolved;
      languageColorSegments.set(language.language_id, [
        {
          color,
          label: unpaired
            ? sampleReason(unpaired.reasons?.__link__ ?? "no_fixed_pair")
            : paired
              ? "无配对"
              : "无观察",
        },
      ]);
    }
  }

  let visibleTopology = topology;
  let referenceKeys: Set<string> | undefined;
  let outside = false;
  if (scope && !paired && (scope.group || scope.base !== "all")) {
    const group = scope.group;
    const columns = descriptive.sample_column_ids?.length ? descriptive.sample_column_ids : descriptive.sample_variables;
    const population = group ? patternDimensions(descriptive, data.observations)
      .find(d => d.key === group.dimension)?.groups.find(g => g.key === group.key)?.sites ?? [] : sites;
    const keys = new Set(population.flatMap(site => inside(site.reasons ?? {}, columns, scope) ? site.object_keys : []));
    outside = selectedObjects.some(key => !keys.has(key));
    if (!outside) referenceKeys = keys;
  }
  if (only) {
    referenceKeys = only;
    const allowed = new Set([...selectedSites].map(explorationSiteKey));
    points = points.filter(point => !bySite.has(point.key) || allowed.has(point.key));
  }
  if (usableOnly || referenceKeys) {
    points = points.filter(point => (!usableOnly || point.state === "usable") &&
      (!referenceKeys || pointObjects.get(point.key)?.some(key => referenceKeys.has(key))));
    const languages = topology.languages.filter(language =>
      (!usableOnly || languageColorSegments.has(language.language_id)) &&
      (!referenceKeys || referenceKeys.has(language.object_key)));
    const parents = new Map(topology.edges.map(edge => [edge.child_id, edge.parent_id]));
    const ancestors = new Set<string>();
    for (const language of languages) {
      let node = language.node_id;
      while (node && !ancestors.has(node)) {
        ancestors.add(node);
        node = parents.get(node) ?? null;
      }
    }
    visibleTopology = {
      ...topology, languages, language_count: languages.length,
      unknown_language_count: languages.filter(language => language.state !== "mapped").length,
      nodes: topology.nodes.filter(node => ancestors.has(node.id)),
      edges: topology.edges.filter(edge => ancestors.has(edge.child_id)),
      display_root_ids: topology.display_root_ids.filter(id => ancestors.has(id)),
      missing_node_ids: [...new Set(languages.flatMap(language => language.missing_node_ids))],
    };
  }
  const mapped = visibleTopology.languages.filter(row => row.state === "mapped");
  const scopeLabel = !scope || paired ? undefined : [
    ...(outside ? ["原选区在参照外，按全部候选定位"] : []),
    "选中 / 可定位",
    "地图 " + n(points.filter(p => p.selected).length) + " / " + n(points.length),
    ...(topology.languages.length
      ? ["谱系 " + n(mapped.filter(l => selected.has(l.object_key)).length) + " / " + n(mapped.length)]
      : []),
  ].join("　");
  return {
    scopeLabel, points,
    mappedRecords: mapped.length,
    // A per-variable map without pairs uses source observations, not joint sites.
    unlocatedSites: variableId === null || paired
      ? [...selectedSites].filter(site => !coordinates(site)).length
      : 0,
    topology: visibleTopology,
    pointObjects,
    languageColorSegments,
    areaUnitLabel: descriptive.basis === "society_equal" ? "社会" :
      variableId === null || paired ? "语言侧对象" : "语言记录",
    areaWeightLabel: paired
      ? "语言等权 · 按全部固定配对分摊"
      : descriptive.basis === "society_equal"
        ? "按原社会记录计数"
        : variableId === null ? "按语言侧对象计数" : "按语言记录计数",
    areaEnabled: points.some((point) => Boolean(point.area)),
  };
}
