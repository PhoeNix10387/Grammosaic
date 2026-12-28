import type { NativeView } from "../../shared/api/code";
import type { ResearchObjectReference } from "../../shared/api/workspace";

export type FigureReference = Extract<ResearchObjectReference, {kind:"code"}>;
type Focus = NonNullable<FigureReference["member_focus"]>;
type Upload = NonNullable<Focus["upload"]>;
type TableSource = {runId: string; name: string; upload?: never}
  | {upload: Upload; name: string; runId?: never};
export type SourceRows = TableSource & {rows: number[]};
export const scopeNames = {numerator:"这一档", remainder:"组内其余", denominator:"整组", excluded:"未纳入", records:"所选记录"};
const jointNames = {numerator:"所选档位", remainder:"其余记录", denominator:"全部参照", excluded:"未纳入", records:"所选记录"};
const uploadedNames = {...scopeNames, numerator:"分子", denominator:"完整分母", remainder:"分母中其余"};

// An upload may have the same name as a generated CSV, or another upload.
// Only generated CSVs can inherit the enclosing figure's run.
function tableSource(source: Pick<Focus, "upload" | "run_id" | "artifact_name">, figureRun?: string): TableSource | undefined {
  if (source.upload) {
    if (source.run_id != null || source.artifact_name != null) return;
    return {upload: source.upload, name: source.upload.filename};
  }
  const runId = source.run_id ?? figureRun;
  if (runId && source.artifact_name) return {runId, name: source.artifact_name};
}

function sourceKey(table: TableSource) {
  return table.upload
    ? ["upload", table.upload.file_id, table.upload.sha256, table.upload.filename]
    : ["code", table.runId, table.name];
}

export function sameTable(a: TableSource, b: TableSource) {
  return a.upload ? sameUpload(a.upload, b.upload) : a.name === b.name && a.runId === b.runId;
}

export function sameUpload(upload: Upload, other?: Upload | null) {
  return upload.file_id === other?.file_id && upload.sha256 === other.sha256 && upload.filename === other.filename;
}

export function uploadVersion(upload: Upload, tables: SourceRows[]) {
  const version = upload.sha256.slice(0, 8);
  // Two physical copies can have identical filenames and bytes.
  const duplicate = tables.some(t => t.name === upload.filename && t.upload?.sha256.startsWith(version) &&
    t.upload.file_id !== upload.file_id);
  return duplicate ? `${version} · ${upload.file_id}` : version;
}

export function uploadReference({file_id, sha256}: Upload, row_indices: number[]) {
  return {kind: "upload" as const, file_id, sha256, row_indices};
}

/** These are original row counts. A union need not count independent observations or weights. */
export function memberFocusLabel(focus: Focus, multiple = false) {
  const {role, row_indices: rows, reference_rows: base} = focus;
  const label = role === "records" && rows.length === 1
    ? `原表第 ${rows[0] + (focus.upload ? 2 : 1)} 行`
    : `${(multiple ? jointNames : focus.upload ? uploadedNames : scopeNames)[role]} ${rows.length} 行`;
  return base ? `${label}，参照 ${base.length} 行` : label;
}

export function memberReference(mark: FigureReference, table: TableSource & {proportion?: Proportion}, rows: number[],
  role: Focus["role"] = "records"): FigureReference {
  // The basis belongs to this mark (or the explicit union), never to the entire figure.
  const base = table.proportion?.denominator;
  return {...mark,member_focus:{
    ...(table.upload ? {upload: table.upload} : {run_id: table.runId, artifact_name: table.name}),
    row_indices:rows, role,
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
    ...focus, role:focus.role === "excluded" ? "excluded" as const : "records" as const, row_indices:rows,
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
type Proportion = {excluded?: number[]; numerator?: number[]; denominator?: number[]};
type GroupWeight = {label: string; positive: number; total: number};
type MemberTable = SourceRows & {
  key: string; identity: string; label: string;
  companion?: BoundTable;
  memberUnit?: string | null; glottocodeColumn: string | null;
  languageKeyColumn?: string | null;
  societyKeyColumn?: string | null;
  excludedGroups?: Scope[];
  markId?: string;
  multipleBases?: boolean;
  weights?: GroupWeight[];
  figureDenominators?: number[];
  groups: Scope[]; proportion?: Proportion;
};

function originalRows(indices: Iterable<number>) {
  return [...new Set(indices)].sort((a, b) => a - b);
}

function plottingRows(mark: Mark, figureRun: string, plot: NativeView["chart"]["source"]) {
  return originalRows(mark.sources.filter(s => !("upload" in s) && (s.run_id ?? figureRun) === (plot.run_id ?? figureRun)
    && s.artifact_name === plot.artifact_name).flatMap(s => s.row_indices));
}

/** Additional source rows are evidence, not automatically a list of subjects. */
export function relatedTables(marks: Mark[], figureRun: string, plot: NativeView["chart"]["source"]) {
  const result = new Map<string, BoundTable>();
  for (const mark of marks) for (const source of mark.sources) {
    if ("upload" in source) continue;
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

/** Calculation inputs can include exclusions or references. Keep them out of
 * both the member lists and the explicit companion bindings for each mark. */
export function calculationTables(marks: Mark[], links: NativeView["linked_rows"]) {
  const result = new Map<string, SourceRows & {sourceRowsColumn: string}>();
  if (!links) return [];
  for (const {id} of marks) {
    if (!Object.hasOwn(links, id)) continue;
    for (const link of links[id]) {
      const file = tableSource(link);
      if (!file) continue;
      const sourceRowsColumn = link.source_rows_column;
      const key = JSON.stringify([...sourceKey(file), sourceRowsColumn]);
      const table = result.get(key) ?? {...file, sourceRowsColumn, rows: []};
      for (const row of link.row_indices) table.rows.push(row);
      result.set(key, table);
    }
  }
  return [...result.values()].map(table => ({
    ...table, rows: [...new Set(table.rows)], calculation: true,
  }));
}

function tablesForMark(mark: Mark, figureRun: string, view?: NativeView): MemberTable[] {
  const plot = view?.chart.source;
  // Only a sibling binding on this exact mark can supply a comparison.
  // The file name or its position in the run's inventory proves nothing.
  const companions = plot ? relatedTables([mark], figureRun, plot) : [];
  const companion = companions.length === 1 ? companions[0] : undefined;
  // Only the resolver can distinguish an empty binding from an absent one.
  // Keep these empty sets local to the reader, outside editable mark sources.
  const empty = view?.empty_members;
  const bindings = empty && Object.hasOwn(empty, mark.id)
    ? [...mark.sources, ...empty[mark.id].map(link => ({...link, sample_members: true, row_indices: []}))]
    : mark.sources;
  const tables = new Map<string, {file: TableSource; sources: typeof bindings}>();
  for (const source of bindings) {
    if (!source.sample_members) continue;
    const file = tableSource(source, figureRun);
    if (!file) continue;
    const identity = JSON.stringify([...sourceKey(file),
      source.glottocode_column ?? null, source.member_unit ?? null, source.language_key_column ?? null, source.society_key_column ?? null]);
    const table = tables.get(identity) ?? {file, sources: []};
    table.sources.push(source);
    tables.set(identity, table);
  }
  return [...tables].map(([identity, {file, sources}]) => {
    const first = sources[0];
    const groups = new Map<string, number[]>();
    const excluded = new Map<string, number[]>();
    const roles: Proportion = {};
    for (const {member_group, member_role, row_indices} of sources) {
      const names = member_role === "excluded" ? excluded : groups;
      if (member_group) names.set(member_group, [...(names.get(member_group) ?? []), ...row_indices]);
      if (member_role) roles[member_role] = originalRows([...(roles[member_role] ?? []), ...row_indices]);
    }
    return {
      key: JSON.stringify([mark.id, identity]), identity, label: mark.label, markId: mark.id,
      ...file,
      companion: !file.upload && companion && !sameTable(file, companion) ? companion : undefined,
      memberUnit: first.member_unit, glottocodeColumn: first.glottocode_column ?? null,
      languageKeyColumn: first.language_key_column, societyKeyColumn: first.society_key_column,
      excludedGroups: [...excluded].map(([label, rows]) => ({label, rows: originalRows(rows)})),
      rows: originalRows(sources.filter(s => s.member_role !== "excluded").flatMap(source => source.row_indices)),
      groups: [...groups].map(([label, rows]) => ({label, rows: originalRows(rows)})),
      proportion: Object.keys(roles).length ? roles : undefined,
    };
  });
}

export function chartMemberTables(marks: Mark[], figureRun: string, view?: NativeView,
  emptyNumerators?: ReadonlyMap<number, number>) {
  if (!marks.length) return [];
  const allMarks = view?.selections ?? marks;
  const tables = new Map(allMarks.map(mark => [mark, tablesForMark(mark, figureRun, view)]));
  const resolved = (mark: Mark) => tables.get(mark) ?? [];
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
  // A rate belongs to one plotted row. A partition flag alone cannot
  // establish the numerator of every selected table.
  if (view && (emptyNumerators?.size || view.group_rates)) {
    const cells = new Map(view.row_indices.map((row, i) => [row, view.group_rates?.cells[i]]));
    for (const mark of marks) {
      const group = resolved(mark);
      const rows = plottingRows(mark, figureRun, view.chart.source);
      const role = group.length === 1 && group[0].proportion;
      if (!role || rows.length !== 1 || role.numerator || !role.denominator?.length) continue;
      const cell = cells.get(rows[0]);
      const verified = cell
        ? cell.count === 0 && cell.total === role.denominator.length &&
          (!view.group_rates?.unit || view.group_rates.unit === group[0].memberUnit)
        : emptyNumerators?.get(rows[0]) === role.denominator.length;
      if (verified) role.numerator = [];
    }
  }
  if (view?.chart.contributions && view.contribution_readings?.length) {
    const spec = view.chart.contributions;
    const shares = new Map(view.contribution_readings.flatMap(row =>
      row.groups.length === 1 ? [[row.plot_row, row.groups[0]] as const] : []));
    for (const mark of marks) {
      const rows = plottingRows(mark, figureRun, view.chart.source);
      const share = rows.length === 1 && shares.get(rows[0]);
      if (!share) continue;
      for (const table of resolved(mark)) {
        const role = table.proportion;
        const base = role?.denominator;
        if (!base || table.name !== spec.artifact_name || table.runId !== (spec.run_id ?? figureRun) ||
            share.row_indices.length !== base.length || !share.row_indices.every((index,i) => index === base[i])) continue;
        if (share.positive === 0 && !role.numerator) role.numerator = [];
        if (spec.weight && role.numerator?.length === share.positive) {
          table.weights = [{label: spec.groups[share.group], positive: share.positive_weight, total: share.weight_sum}];
        }
      }
    }
  }
  return selected;
}

/** Retain the ordered operands. Only pool like-for-like original member rows. */
export function jointMemberTable(tables: MemberTable[], count: number): MemberTable | undefined {
  if (count < 2 || tables.length !== count || !tables.every(t =>
    t.identity === tables[0].identity && t.proportion?.denominator?.length)) return;
  const numerator = tables.every(t => t.proportion?.numerator !== undefined)
    ? originalRows(tables.flatMap(t => t.proportion!.numerator!)) : undefined;
  const denominator = originalRows(tables.flatMap(t => t.proportion!.denominator!));
  const same = tables.every(t => t.proportion!.denominator!.length === denominator.length);
  return {...tables[0], key: JSON.stringify(tables.map(t => t.key)), groups:[], excludedGroups:[], companion:undefined,
    markId:undefined, multipleBases:!same,
    weights:tables.every(t => t.weights) ? tables.flatMap(t => t.weights!) : undefined,
    label: same ? "同组所选各档" : "合并所选各组", rows:denominator, proportion:{numerator,denominator}};
}

/** Row numbers can repeat across runs and across groups drawn from one file. */
export function matchesMemberFocus(table: MemberTable, focus: Focus) {
  const source = tableSource(focus);
  if (!source || !sameTable(table, source)) return false;
  const reference = new Set(focus.reference_rows);
  if (focus.reference_rows && (reference.size !== focus.reference_rows.length ||
    focus.row_indices.some(i => !reference.has(i)))) return false;
  const excluded = new Set(table.proportion?.excluded);
  if (focus.role === "excluded") return !focus.reference_rows && excluded.size > 0 &&
    focus.row_indices.length > 0 && focus.row_indices.every(i => excluded.has(i));
  const members = new Set(table.rows);
  if (!focus.row_indices.every(i => members.has(i)) ||
    focus.reference_rows?.some(i => !members.has(i))) return false;
  if (focus.role === "records") return focus.row_indices.length > 0;
  const { numerator, denominator } = table.proportion ?? {};
  if (!denominator?.length || (!numerator && focus.role !== "denominator")) return false;
  if (focus.role !== "denominator") {
    const base = new Set(denominator);
    if (numerator?.some(row => !base.has(row))) return false;
  }
  if (focus.reference_rows) {
    const base = new Set(denominator);
    if (base.size !== focus.reference_rows.length || focus.reference_rows.some(i => !base.delete(i))) return false;
  }
  const selected = new Set(numerator);
  const scope = focus.role === "denominator" ? denominator
    : focus.role === "numerator" ? numerator : denominator.filter(i => !selected.has(i));
  const same = new Set(scope);
  return same.size === focus.row_indices.length && focus.row_indices.every(i => same.delete(i));
}

/** A table may supply only excluded rows. The same row can have several
 * exclusion reasons, so count the resolved union rather than the groups. */
export function memberTableLabel(table: MemberTable, singleMark: boolean, tables: SourceRows[] = []) {
  const {memberUnit, glottocodeColumn, rows, proportion} = table;
  const name = table.upload ? `${table.name} · ${uploadVersion(table.upload, tables)}` : table.name;
  const column = glottocodeColumn && glottocodeColumn !== "glottocode"
    ? "语言列：" + glottocodeColumn : "";
  const excluded = proportion?.excluded;
  const counts = [
    rows.length || !excluded ? `计入 ${rows.length} 条` : "",
    excluded ? `未纳入 ${excluded.length} 条` : "",
  ].filter(Boolean).join("，");
  if (singleMark) {
    const source = [memberUnit, name, column].filter(Boolean).join("，");
    return `${counts}（${source}）`;
  }
  const details = [name, column, excluded ? counts : `${rows.length} 条记录`,
    memberUnit && "单位：" + memberUnit].filter(Boolean).join("，");
  return `${table.label}（${details}）`;
}

export function memberScopes(table: MemberTable) {
  const scopes: {key: string; label: string; rows: number[]}[] = [];
  const add = (key: string, label: string, rows: number[] | undefined) => {
    if (rows) scopes.push({key, label, rows});
  };
  const { numerator, denominator } = table.proportion ?? {};
  const same = numerator && denominator &&
    numerator.length === denominator.length && numerator.every((n,i) => n === denominator[i]);
  const names = table.multipleBases ? jointNames : table.upload ? uploadedNames : scopeNames;
  if (!same || table.upload) add("numerator", names.numerator, numerator);
  if (numerator?.length && denominator && numerator.length < denominator.length) {
    const selected = new Set(numerator);
    if (denominator.filter(i => selected.has(i)).length === selected.size)
      add("remainder", names.remainder, denominator.filter(i => !selected.has(i)));
  }
  add("denominator", names.denominator, denominator);
  const alreadyListed = (rows: number[]) => scopes.some(scope =>
    scope.rows.length === rows.length && scope.rows.every((index, i) => index === rows[i]));
  // A single named set that covers the entire binding already names the population
  // (e.g. excluded records). Do not also present those rows as a second set.
  const named = !table.proportion && table.groups.length===1 && table.groups[0].rows.length===table.rows.length;
  if ((table.rows.length || (!table.proportion && !table.groups.length)) && !named && !alreadyListed(table.rows)) add("all", "全部成员", table.rows);
  for (const group of table.groups) {
    if (!alreadyListed(group.rows)) add("group:" + group.label, group.label, group.rows);
  }
  const reason = table.excludedGroups?.length === 1 ? table.excludedGroups[0] : undefined;
  add("excluded", reason && reason.rows.length === table.proportion?.excluded?.length
    ? names.excluded + " · " + reason.label : names.excluded, table.proportion?.excluded);
  for (const group of table.excludedGroups ?? []) {
    if (!alreadyListed(group.rows)) add("excluded:" + group.label, "未纳入 · " + group.label, group.rows);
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
