import type { components } from "../../shared/api/generated";
import { explorationColumnId } from "./explorationColumns";
import { matchesPattern } from "./explorationMap";
import { languageCountUnit, sampleReason } from "./sampleReasons";

export type MissingScope = components["schemas"]["MissingScope"];
type Summary = components["schemas"]["DescriptiveSummary"];
type Point = components["schemas"]["ExplorationPoint"];
type Site = components["schemas"]["DescriptiveSampleSite"];
type Reasons = Record<string, string>;
type Group = { key: string | null; label: string; sites: Site[] };
type Dimension = { key: string; label: string; groups: Group[] };
export interface PatternContext {
  observations: Point[];
  scope?: MissingScope | null;
  change: (
    pattern: Reasons | null,
    scope: MissingScope,
    keys: string[],
    label?: string,
  ) => void;
}

export const fullScope: MissingScope = { base: "all" };
export const n = (v: number) => v.toLocaleString("zh-CN");
export const percentage = (v: number, total: number) =>
  total ? ((100 * v) / total).toFixed(1) + "%" : "—";

export function inside(
  reasons: Reasons,
  columns: string[],
  scope: MissingScope,
) {
  switch (scope.base) {
    case "all":
      return true;
    case "any":
      return columns.some((id) => reasons[id] == null);
    case "column":
      return !!scope.column_id && reasons[scope.column_id] == null;
  }
}

export function labelColumns(value: Summary, name: (id: string) => string) {
  const ids = value.sample_column_ids?.length
    ? value.sample_column_ids
    : value.sample_variables;
  const codes = ids.map((id, i) =>
    (
      value.variables.find((v) => explorationColumnId(v) === id)?.variable_id ??
      value.sample_variables[i] ??
      ""
    )
      .split(":")
      .at(-1),
  );
  // A code identifies the reading only when no alternative reading shares it.
  return ids.map((id, i) =>
    codes[i] && codes.indexOf(codes[i]) === codes.lastIndexOf(codes[i])
      ? codes[i]!
      : name(id),
  );
}

export function combinationName(
  reasons: Reasons,
  ids: string[],
  names: string[],
) {
  const absent = Object.keys(reasons);
  if (!absent.length) return ids.length === 2 ? "两项都可用" : "全部可用";
  const onlyGaps = absent.every((id) => reasons[id] === "no_observation");
  if (ids.length === 2 && onlyGaps) {
    if (absent.length === 2) return "两项都无记录";
    return (
      "仅 " + names[ids.findIndex((id) => reasons[id] == null)] + " 有记录"
    );
  }
  return absent
    .map(
      (id) => (names[ids.indexOf(id)] ?? id) + " " + sampleReason(reasons[id]),
    )
    .join("，");
}

const groupsBySource: Record<string, string> = {
  "wals.languages.macroarea": "WALS 大区",
  "wals.languages.family": "WALS 语系",
  "wals.languages.genus": "WALS 语族",
};

export function patternDimensions(
  summary: Summary,
  observations: Point[],
): Dimension[] {
  const columns = new Set(
    summary.sample_column_ids?.length
      ? summary.sample_column_ids
      : summary.sample_variables,
  );
  const sites = summary.sample_sites ?? [];
  // Use publication assignments, never an inferred continent from map coordinates.
  const fields = new Map<string, Map<string, Set<string>>>();
  for (const row of observations) {
    if (!columns.has(explorationColumnId(row))) continue;
    for (const [key, value] of Object.entries(row.source_groups ?? {})) {
      if (!fields.has(key)) fields.set(key, new Map());
      const index = fields.get(key)!;
      if (!index.has(row.object_key)) index.set(row.object_key, new Set());
      index.get(row.object_key)!.add(value);
    }
  }
  const published = Array.from(fields, ([key, rows]) => {
    const memberships = new Map<string | null, Site[]>();
    for (const site of sites) {
      const values = new Set(
        site.object_keys.flatMap((id) => Array.from(rows.get(id) ?? [])),
      );
      const label = values.size === 1 ? [...values][0]! : null;
      if (!memberships.has(label)) memberships.set(label, []);
      memberships.get(label)!.push(site);
    }
    return {
      key,
      label: groupsBySource[key] ?? key,
      groups: Array.from(memberships, ([key, sites]) => ({
        key,
        label: key ?? "未分组或有分歧",
        sites,
      })),
    };
  });
  const grouped = (summary.grouped_coverage ?? []).map((d) => ({
    key: d.dimension,
    label: d.dimension === "family" ? "Glottolog 语系" : "社会所在地区",
    groups: d.rows.map((row) => ({
      key: row.key,
      label: row.label,
      sites: row.candidate_site_indices.map((i) => sites[i]),
    })),
  }));
  return [
    ...published.filter((d) => d.key.endsWith(".macroarea")),
    ...grouped,
    ...published.filter((d) => !d.key.endsWith(".macroarea")),
  ].filter((d) => d.groups.some((g) => g.key != null));
}

function scopeGroup(scope: MissingScope, dimensions: Dimension[]) {
  const group = scope.group;
  return group ? dimensions.find(d => d.key === group.dimension)
    ?.groups.find(entry => entry.key === group.key) : undefined;
}

export function scopeMembers(
  summary: Summary,
  pattern: Reasons,
  scope: MissingScope,
  dimensions: Dimension[],
) {
  const sites = scope.group ? scopeGroup(scope, dimensions)?.sites ?? [] : summary.sample_sites ?? [];
  return sites.filter((s) => matchesPattern(s, pattern));
}

export function patternFocus(
  summary: Summary,
  dimensions: Dimension[],
  scope: MissingScope,
  pattern: Reasons,
  names: string[],
) {
  const ids = summary.sample_column_ids?.length
    ? summary.sample_column_ids
    : summary.sample_variables;
  const group = scopeGroup(scope, dimensions);
  const base = scope.group ? group?.sites ?? [] : summary.sample_sites ?? [];
  const sites = base.filter((s) => matchesPattern(s, pattern));
  const denominator = base.filter((s) =>
    inside(s.reasons ?? {}, ids, scope),
  ).length;
  const title = combinationName(pattern, ids, names);
  const prefix = scope.group ? (group?.label || "未分组") + "，" : "";
  return {
    keys: Array.from(new Set(sites.flatMap((s) => s.object_keys))),
    label:
      prefix +
      title +
      "　" +
      n(sites.length) +
      (inside(pattern, ids, scope) ? " / " + n(denominator) : "（参照外）") +
      (summary.candidate_unit === "original_language" ? " " + languageCountUnit : " 个社会"),
  };
}
