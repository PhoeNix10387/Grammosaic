import type { NativeView } from "../../shared/api/code";

type Mark = NonNullable<NativeView["selections"]>[number];
type Scope = {label: string; rows: number[]};
export type BoundTable = { runId: string; name: string; rows: number[] };
export type TableExploration = {
  runId: string;
  name: string;
  rows?: number[];
  glottocodeColumn?: string;
  memberUnit?: string;
  groups?: (Scope & { color?: string })[];
  companion?: BoundTable;
  tableText?: string;
  label?: string;
};
type Proportion = {numerator?: number[]; denominator?: number[]};
type MemberTable = {
  key: string; identity: string; label: string; runId: string; name: string;
  companion?: BoundTable;
  memberUnit?: string | null; glottocodeColumn: string | null;
  rows: number[]; groups: Scope[]; proportion?: Proportion;
};

function originalRows(indices: Iterable<number>) {
  return [...new Set(indices)].sort((a, b) => a - b);
}

function tablesForMark(mark: Mark, figureRun: string, plot?: NativeView["chart"]["source"]): MemberTable[] {
  // Only a sibling binding on this exact mark can supply a comparison.
  // The file name or its position in the run's inventory proves nothing.
  const companions = mark.sources.filter(s =>
    plot && !s.sample_members && s.artifact_name.toLowerCase().endsWith(".csv") &&
    (s.artifact_name !== plot.artifact_name || (s.run_id ?? figureRun) !== (plot.run_id ?? figureRun))
  );
  const companion = companions.length === 1 ? companions[0] : undefined;
  const tables = new Map<string, typeof mark.sources>();
  for (const source of mark.sources) {
    if (!source.sample_members) continue;
    const identity = JSON.stringify([source.run_id ?? figureRun, source.artifact_name,
      source.glottocode_column ?? null, source.member_unit ?? null]);
    const sources = tables.get(identity) ?? [];
    sources.push(source);
    tables.set(identity, sources);
  }
  return [...tables].map(([identity, sources]) => {
    const first = sources[0];
    const groups = new Map<string, number[]>();
    const roles: Proportion = {};
    for (const {member_group, member_role, row_indices} of sources) {
      if (member_group) groups.set(member_group, [...(groups.get(member_group) ?? []), ...row_indices]);
      if (member_role) roles[member_role] = originalRows([...(roles[member_role] ?? []), ...row_indices]);
    }
    return {
      key: JSON.stringify([mark.id, identity]), identity, label: mark.label,
      companion: companion && companion.artifact_name !== first.artifact_name ? {
        runId: companion.run_id ?? figureRun, name: companion.artifact_name, rows: companion.row_indices,
      } : undefined,
      runId: first.run_id ?? figureRun, name: first.artifact_name,
      memberUnit: first.member_unit, glottocodeColumn: first.glottocode_column ?? null,
      rows: originalRows(sources.flatMap(source => source.row_indices)),
      groups: [...groups].map(([label, rows]) => ({label, rows: originalRows(rows)})),
      proportion: Object.keys(roles).length ? roles : undefined,
    };
  });
}

/** Older charts can bind mutually exclusive outcomes on separate marks of a stratum. */
function groupedProportions(view: NativeView, figureRun: string, marks: Mark[], tables: Map<Mark, MemberTable[]>) {
  const byMark = new Map<Mark, MemberTable[]>();
  const {chart, columns} = view;
  if (chart.kind !== "bar" || !chart.group || chart.denominator_columns?.length !== 1) return byMark;
  const x = columns.indexOf(chart.x), group = columns.indexOf(chart.group);
  const y = columns.indexOf(chart.y), denominator = columns.indexOf(chart.denominator_columns[0]);
  const marksByRow = new Map<number, Mark | null>();
  for (const mark of marks) {
    const positions = originalRows(mark.sources.filter(s => (s.run_id ?? figureRun) === (chart.source.run_id ?? figureRun)
      && s.artifact_name === chart.source.artifact_name).flatMap(s => s.row_indices));
    // Multi-row objects and shared marks do not identify a unique plotted proportion.
    for (const index of positions) {
      marksByRow.set(index, positions.length === 1 && !marksByRow.has(index) ? mark : null);
    }
  }
  const strata = new Map<string, number[]>();
  view.rows.forEach((row, i) => {
    const indices = strata.get(row[x]) ?? [];
    indices.push(i);
    strata.set(row[x], indices);
  });
  for (const indices of strata.values()) {
    const total = Number(view.rows[indices[0]][denominator]);
    if (!Number.isSafeInteger(total) || total <= 0 || indices.length < 2) continue;
    const categories = new Set<string>();
    const seen = new Set<number>();
    const cells: {mark: Mark; table?: MemberTable; rows: number[]; value: number}[] = [];
    let origin: MemberTable | undefined;
    for (const i of indices) {
      const row = view.rows[i], rawGroup = row[group], value = Number(row[y]);
      const mark = marksByRow.get(view.row_indices[i]);
      if (!mark || categories.has(rawGroup) || Number(row[denominator]) !== total
          || !row[y]?.trim() || !Number.isFinite(value)) break;
      categories.add(rawGroup);
      const bound = tables.get(mark)!;
      if (bound.length > 1 || bound[0]?.proportion) break;
      const table = bound[0];
      if (table && origin && table.identity !== origin.identity) break;
      origin ??= table;
      const matching = table?.groups.filter(g => g.label === rawGroup || g.label === chart.group_labels?.[rawGroup]) ?? [];
      if (matching.length > 1 || (!matching.length && value !== 0)) break;
      const rows = matching[0]?.rows ?? [];
      if (rows.some(index => seen.has(index))) break;
      for (const index of rows) seen.add(index);
      cells.push({mark, table, rows, value});
    }
    if (!origin || cells.length !== indices.length || seen.size !== total) continue;
    // The same proportion scale must hold throughout, and every other bound row must belong to this population.
    if (![1, 100].some(scale => cells.every(cell => Math.abs(cell.value - scale * cell.rows.length / total) < 1e-7))
        || cells.some(cell => cell.table?.rows.some(index => !seen.has(index)))) continue;
    const population = originalRows(seen);
    for (const {mark, table, rows} of cells) {
      const member = table ?? {...origin, label: mark.label, key: JSON.stringify([mark.id, origin.identity]), groups: []};
      byMark.set(mark, [{...member, rows: population, proportion: {numerator: rows, denominator: population}}]);
    }
  }
  return byMark;
}

export function chartMemberTables(marks: Mark[], figureRun: string, view?: NativeView) {
  if (!marks.length) return [];
  const allMarks = view?.selections ?? marks;
  const tables = new Map(allMarks.map(mark => [mark, tablesForMark(mark, figureRun, view?.chart.source)]));
  const grouped = view && groupedProportions(view, figureRun, allMarks, tables);
  return marks.flatMap(mark => grouped?.get(mark) ?? tables.get(mark) ?? []);
}

export function memberScopes(table: MemberTable) {
  const scopes: {key: string; label: string; rows: number[]}[] = [];
  const add = (key: string, label: string, rows: number[] | undefined) => {
    if (rows) scopes.push({key, label, rows});
  };
  add("numerator", "分子", table.proportion?.numerator);
  add("denominator", "完整分母", table.proportion?.denominator);
  const alreadyListed = (rows: number[]) => scopes.some(scope =>
    scope.rows.length === rows.length && scope.rows.every((index, i) => index === rows[i]));
  if (!alreadyListed(table.rows)) add("all", "全部已绑定成员", table.rows);
  for (const group of table.groups) {
    if (!table.proportion || !alreadyListed(group.rows)) add("group:" + group.label, group.label, group.rows);
  }
  return scopes;
}
