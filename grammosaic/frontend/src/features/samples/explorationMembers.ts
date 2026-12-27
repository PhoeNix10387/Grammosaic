import type { VisualizationPlotData as ExplorationResult } from "../../shared/api/visualizations";
import { explorationColumnId } from "./explorationColumns";

type Observation = ExplorationResult["observations"][number];
type Distribution = ExplorationResult["descriptive"]["variables"][number];

export type ColumnMembers = {
  valid: Set<string>;
  excluded: Set<string>;
  categories: Map<string, string[]>;
  bins: string[][];
  reasons: Map<string, string[]>;
};

function add(map: Map<string, string[]>, label: string, key: string) {
  const entries = map.get(label);
  if (entries) entries.push(key);
  else map.set(label, [key]);
}

// Each individual distribution counts original objects once. Never infer
// contributors from a partial observation page or a language identifier.
export function columnMembers(data: ExplorationResult) {
  const columns = new Map<string, ColumnMembers>();
  if (data.offset || data.has_more || data.total !== data.observations.length)
    return columns;
  const grouped = new Map<string, Map<string, Observation[]>>();
  for (const row of data.observations) {
    const column = explorationColumnId(row);
    let byKey = grouped.get(column);
    if (!byKey) grouped.set(column, (byKey = new Map()));
    const rows = byKey.get(row.object_key);
    if (rows) rows.push(row);
    else byKey.set(row.object_key, [row]);
  }
  for (const summary of data.descriptive?.variables ?? []) {
    const id = explorationColumnId(summary);
    const rows = grouped.get(id);
    if (!rows) continue;
    const members = verifyColumn(rows, summary);
    if (members) columns.set(id, members);
  }
  return columns;
}

function verifyColumn(
  groups: Map<string, Observation[]>,
  summary: Distribution,
) {
  const valid = new Set<string>(),
    excluded = new Set<string>();
  const categories = new Map<string, string[]>(),
    reasons = new Map<string, string[]>();
  const bins = (summary.histogram ?? []).map((): string[] => []);
  const low = summary.numeric?.minimum,
    high = summary.numeric?.maximum;
  for (const [key, rows] of groups) {
    const row = rows[0];
    if (
      rows.length !== 1 ||
      !row.unit_usable ||
      row.selection_eligible === false
    ) {
      excluded.add(key);
      add(
        reasons,
        rows.length !== 1
          ? "multiple_observations"
          : !row.unit_usable
            ? row.status
            : "outside_category_selection",
        key,
      );
    } else {
      valid.add(key);
      if (row.value == null) return;
      if (bins.length && low != null && high != null) {
        // Use the actual supplied extent and bin count, including the maximum.
        const width = (high - low) / bins.length;
        const index = width
          ? Math.min(
              bins.length - 1,
              Math.floor((Number(row.value) - low) / width),
            )
          : 0;
        if (!bins[index]) return;
        bins[index].push(key);
      } else add(categories, String(row.value), key);
    }
  }
  if (
    valid.size !== summary.valid_units ||
    excluded.size !== summary.excluded_units ||
    summary.categories?.some(
      (c) => (categories.get(c.code)?.length ?? 0) !== c.weight,
    ) ||
    summary.histogram?.some((b, i) => bins[i].length !== b.weight)
  )
    return;
  return { valid, excluded, categories, bins, reasons };
}
