import type { NativeView } from "../../shared/api/code";
import type { ResearchObjectReference } from "../../shared/api/workspace";

export type FigureReference = Extract<ResearchObjectReference, {kind:"code"}>;
type Focus = NonNullable<FigureReference["member_focus"]>;
export const scopeNames = {numerator:"这一档", remainder:"组内其余", denominator:"整组", records:"所选记录"};

export function memberReference(mark: FigureReference, table: {runId:string; name:string; proportion?: Proportion}, rows: number[],
  role: Focus["role"] = "records"): FigureReference {
  // The basis belongs to this mark (or the explicit union), never to the entire figure.
  const base = table.proportion?.denominator;
  return {...mark,member_focus:{
    run_id:table.runId, artifact_name:table.name, row_indices:rows, role,
    ...((role === "numerator" || role === "remainder") && base?.length && {reference_rows:base}),
  }};
}

export function focusRows(ref: FigureReference | undefined, rows: number[]) {
  const focus = ref?.member_focus;
  if (!focus || !rows.length) return;
  const allowed = new Set(focus.row_indices);
  if (!rows.every(row => allowed.has(row))) return;
  if (rows.length === allowed.size) return ref;
  return {...ref, member_focus:{
    ...focus, role:"records" as const, row_indices:rows,
    ...(focus.role === "denominator" && {reference_rows:focus.row_indices}),
  }};
}

type Mark = NonNullable<NativeView["selections"]>[number];
type Scope = {label: string; rows: number[]};
export type BoundTable = { runId: string; name: string; rows: number[] };
export type TableExploration = {
  runId: string;
  name: string;
  rows?: number[];
  glottocodeColumn?: string;
  languageKeyColumn?: string;
  chartReference?: FigureReference;
  compare?: {numerator: number[]; denominator: number[]};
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
  languageKeyColumn?: string | null;
  derived?: boolean;
  figureDenominators?: number[];
  rows: number[]; groups: Scope[]; proportion?: Proportion;
};

function originalRows(indices: Iterable<number>) {
  return [...new Set(indices)].sort((a, b) => a - b);
}

function plottingRows(mark: Mark, figureRun: string, plot: NativeView["chart"]["source"]) {
  return originalRows(mark.sources.filter(s => (s.run_id ?? figureRun) === (plot.run_id ?? figureRun)
    && s.artifact_name === plot.artifact_name).flatMap(s => s.row_indices));
}

/** Additional source rows are evidence, not automatically a list of subjects. */
export function relatedTables(marks: Mark[], figureRun: string, plot: NativeView["chart"]["source"]) {
  const result = new Map<string, BoundTable>();
  for (const mark of marks) for (const source of mark.sources) {
    const runId = source.run_id ?? figureRun, name = source.artifact_name;
    if (source.sample_members || !name.toLowerCase().endsWith(".csv") ||
        (name === plot.artifact_name && runId === (plot.run_id ?? figureRun))) continue;
    const key = JSON.stringify([runId, name]);
    const entry = result.get(key) ?? { runId, name, rows: [] };
    entry.rows.push(...source.row_indices);
    result.set(key, entry);
  }
  return [...result.values()].map(t => ({ ...t, rows: originalRows(t.rows) }));
}

function tablesForMark(mark: Mark, figureRun: string, plot?: NativeView["chart"]["source"]): MemberTable[] {
  // Only a sibling binding on this exact mark can supply a comparison.
  // The file name or its position in the run's inventory proves nothing.
  const companions = plot ? relatedTables([mark], figureRun, plot) : [];
  const companion = companions.length === 1 ? companions[0] : undefined;
  const tables = new Map<string, typeof mark.sources>();
  for (const source of mark.sources) {
    if (!source.sample_members) continue;
    const identity = JSON.stringify([source.run_id ?? figureRun, source.artifact_name,
      source.glottocode_column ?? null, source.member_unit ?? null, source.language_key_column ?? null]);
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
      companion: companion && (companion.name !== first.artifact_name ||
        companion.runId !== (first.run_id ?? figureRun)) ? companion : undefined,
      runId: first.run_id ?? figureRun, name: first.artifact_name,
      memberUnit: first.member_unit, glottocodeColumn: first.glottocode_column ?? null,
      languageKeyColumn: first.language_key_column,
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
    const positions = plottingRows(mark, figureRun, chart.source);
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
      byMark.set(mark, [{...member, derived:true, rows: population, proportion: {numerator: rows, denominator: population}}]);
    }
  }
  return byMark;
}

export function chartMemberTables(marks: Mark[], figureRun: string, view?: NativeView,
  emptyNumerators?: ReadonlyMap<number, number>) {
  if (!marks.length) return [];
  const allMarks = view?.selections ?? marks;
  const tables = new Map(allMarks.map(mark => [mark, tablesForMark(mark, figureRun, view?.chart.source)]));
  const grouped = view && groupedProportions(view, figureRun, allMarks, tables);
  const resolved = (mark: Mark) => grouped?.get(mark) ?? tables.get(mark) ?? [];
  const selected = marks.flatMap(resolved);
  // Only compare original row identities across complete, like-for-like bindings.
  // A row outside this union may have been excluded, or may concern a different study.
  if (view && selected[0]?.proportion?.denominator) {
    const all = allMarks.map(resolved);
    const covered = new Set(allMarks.flatMap(m => plottingRows(m, figureRun, view.chart.source)));
    if (covered.size === view.row_indices.length && view.row_indices.every(i => covered.has(i)) &&
        all.every(group => group.length === 1 && group[0].identity === selected[0].identity &&
          group[0].proportion?.denominator)) {
      const union = originalRows(all.flatMap(group => group[0].proportion!.denominator!));
      for (const table of selected) table.figureDenominators = union;
    }
  }
  if (emptyNumerators?.size && view) {
    for (const mark of marks) {
      const group = resolved(mark);
      const rows = plottingRows(mark, figureRun, view.chart.source);
      const role = group.length === 1 && group[0].proportion;
      if (role && rows.length === 1 && !role.numerator && role.denominator &&
          emptyNumerators.get(rows[0]) === role.denominator.length) role.numerator = [];
    }
  }
  if (view?.chart.contributions && view.contribution_readings?.length) {
    const spec = view.chart.contributions;
    const empty = new Map(view.contribution_readings.flatMap(row =>
      row.groups.length === 1 && !row.groups[0].positive
        ? [[row.plot_row, row.groups[0].row_indices] as const] : []));
    for (const mark of marks) {
      const rows = plottingRows(mark, figureRun, view.chart.source);
      const complete = rows.length === 1 && empty.get(rows[0]);
      if (!complete) continue;
      for (const table of resolved(mark)) {
        const role = table.proportion;
        if (role?.denominator && !role.numerator && table.name === spec.artifact_name &&
            table.runId === (spec.run_id ?? figureRun) && complete.length === role.denominator.length &&
            complete.every((index,i) => index === role.denominator![i])) role.numerator = [];
      }
    }
  }
  if (view?.group_rates?.partition) for (const table of selected) {
    if (table.proportion?.denominator && !table.proportion.numerator) table.proportion.numerator = [];
  }
  return selected;
}

/** Retain the ordered operands. Only pool like-for-like original member rows. */
export function jointMemberTable(tables: MemberTable[], count: number): MemberTable | undefined {
  if (count < 2 || tables.length !== count || !tables.every(t =>
    t.identity === tables[0].identity && !t.derived && t.proportion?.numerator && t.proportion?.denominator)) return;
  const numerator = originalRows(tables.flatMap(t => t.proportion!.numerator!));
  const denominator = originalRows(tables.flatMap(t => t.proportion!.denominator!));
  const same = tables.every(t => t.proportion!.denominator!.length === denominator.length);
  return {...tables[0], key: JSON.stringify(tables.map(t => t.key)), groups:[], companion:undefined,
    label: same ? "同组所选各档" : "合并所选各组", rows:denominator, proportion:{numerator,denominator}};
}

export function memberScopes(table: MemberTable) {
  const scopes: {key: string; label: string; rows: number[]}[] = [];
  const add = (key: string, label: string, rows: number[] | undefined) => {
    if (rows) scopes.push({key, label, rows});
  };
  const { numerator, denominator } = table.proportion ?? {};
  const same = numerator && denominator &&
    numerator.length === denominator.length && numerator.every((n,i) => n === denominator[i]);
  if (!same) add("numerator", scopeNames.numerator, numerator);
  if (numerator?.length && denominator && numerator.length < denominator.length) {
    const selected = new Set(numerator);
    if (denominator.filter(i => selected.has(i)).length === selected.size)
      add("remainder", scopeNames.remainder, denominator.filter(i => !selected.has(i)));
  }
  add("denominator", scopeNames.denominator, denominator);
  const alreadyListed = (rows: number[]) => scopes.some(scope =>
    scope.rows.length === rows.length && scope.rows.every((index, i) => index === rows[i]));
  // A single named set that covers the entire binding already names the population
  // (e.g. excluded records). Do not also present those rows as a second set.
  const named = !table.proportion && table.groups.length===1 && table.groups[0].rows.length===table.rows.length;
  if (!named && !alreadyListed(table.rows)) add("all", "全部成员", table.rows);
  for (const group of table.groups) {
    if (!alreadyListed(group.rows)) add("group:" + group.label, group.label, group.rows);
  }
  return scopes;
}

/** A parent and its subset are not two competing categories. Give each
 * original row one colour when the split follows directly from the binding. */
export function distributionGroups(table: MemberTable, scopeKey: string): Scope[] | undefined {
  const { numerator, denominator } = table.proportion ?? {};
  if (scopeKey === "denominator" && numerator?.length && denominator && numerator.length < denominator.length) {
    const included = new Set(numerator);
    if (denominator.filter(i => included.has(i)).length !== included.size) return;
    return [{ label: "计入分子", rows: numerator },
      { label: "仅计入分母", rows: denominator.filter(i => !included.has(i)) }];
  }
  if (scopeKey !== "all") return;
  const subsets = table.groups.filter(g => g.rows.length !== table.rows.length);
  if (subsets.length === 1) {
    const included = new Set(subsets[0].rows);
    return [{ label: "其余成员", rows: table.rows.filter(i => !included.has(i)) }, subsets[0]];
  }
  return subsets.length ? subsets : undefined;
}
