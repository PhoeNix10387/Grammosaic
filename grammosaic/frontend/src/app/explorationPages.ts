import type {
  Material,
  ResearchObjectReference,
} from "../shared/api/workspace";
import type { ViewState } from "../shared/api/client";
import { materialScopeText, sourceNumber, type MaterialReadingSummary } from "../shared/materials";
import type { ListTitle } from "./useMemberListTitles";

export type ExplorationReference = Extract<
  ResearchObjectReference,
  { kind: "exploration" }
>;
export type ExplorationPage = NonNullable<ViewState["explorations"]>[number];

export function explorationTitle(reference: ExplorationReference, materials: Material[]) {
  const {variables, input_materials, member_list_ref} = reference.query;
  const inputs = input_materials ?? materials;
  const names = variables.map(id => {
    const item = inputs.find(m => m.id === id);
    if (!item) return "材料不可用";
    return (item.adoption && sourceNumber(item.measurement.id)) || item.name;
  });
  const subject = names.length > 2 ? names.slice(0, 2).join("、") + "等 " + names.length + " 项" : names.join("、");
  return (member_list_ref ? "名单内" : "") + (input_materials ? "固定 " : "探索 ") + subject;
}

export function explorationSubject({query}: ExplorationReference, materials: Material[]) {
  if (query.variables.length !== 1) return;
  return (query.input_materials ?? materials).find(item => item.id === query.variables[0]);
}

export function explorationLabel(
  reference: ExplorationReference, materials: Material[], readings: ReadonlyMap<string, MaterialReadingSummary>,
  list?: ListTitle,
) {
  const readingFor = (item: Material) => {
    const summary = item.adoption ? readings.get(item.adoption.digest) : undefined;
    // An exploratory copy can have a different subset or order of codes from its saved source.
    return summary && JSON.stringify(summary.material.included_codes ?? null) ===
      JSON.stringify(item.included_codes ?? null) ? summary : undefined;
  };
  const fixed = reference.query.input_materials;
  const mode = fixed ? "固定材料版本" : "跟随当前材料";
  if (list && list.ref === reference.query.member_list_ref) {
    const inputs = reference.query.variables.map(id => (fixed ?? materials).find(item => item.id === id));
    const labels = inputs.map(item => item ? sourceNumber(item.measurement.id) ?? item.name : "未命名材料");
    const subject = labels.length > 2 ? labels.slice(0, 2).join("、") + "等 " + labels.length + " 项" : labels.join("、");
    const version = `第 ${list.edition} 版，${list.count} 条`;
    return {
      title: `名单${version}　${subject}　${list.title}`,
      tooltip: [`${list.title}（${version}），${mode}`, ...inputs.map((item, index) =>
        item ? `${item.name}（${materialScopeText(item, readingFor(item))}）` : labels[index],
      )].join("\n"),
    };
  }
  const saved = explorationSubject(reference, materials);
  if (saved?.adoption) {
    const labels = readingFor(saved);
    const range = materialScopeText(saved, labels, "compact");
    return {
      title: `${explorationTitle(reference, materials)}　${range}`,
      tooltip: `${saved.name}\n${mode}，${materialScopeText(saved, labels)}`,
    };
  }
  return {
    title: explorationTitle(reference, materials),
    tooltip: [mode, ...explorationColumns(reference.query).map(id => {
      const item = (fixed ?? materials).find(m => m.id === id);
      return item ? `${item.name}（${materialScopeText(item, readingFor(item))}）` : "材料不可用";
    })].join("\n"),
  };
}

// A scope is a set of roots or areas. An ordered sequence of codes may carry
// measurement semantics. Names and the order of supplied copies carry neither.
function materialKey({id, measurement, adoption, scope, included_codes}: Material) {
  const include = scope.kind === "language" ? scope.family_roots : scope.society_areas;
  const exclude = scope.kind === "language" ? scope.excluded_family_roots : scope.excluded_society_areas;
  return JSON.stringify([
    id, measurement.id, measurement.sha256, adoption?.digest, scope.kind,
    include ? [...include].sort() : null, [...(exclude ?? [])].sort(), included_codes ?? null,
  ]);
}

export function sameMaterialInput(a: Material | undefined, b: Material) {
  return !!a && materialKey(a) === materialKey(b);
}

export function explorationColumns(query: ExplorationReference["query"]) {
  return [...new Set([...query.variables, ...(query.sample_variables ?? [])])];
}

// Match the backend's column lookup, including materials only used for sampling.
// Missing fixed inputs must never be filled in from the live registry.
function inputKeys(query: ExplorationReference["query"], inputs: Material[]) {
  const byId = new Map(inputs.map(m => [m.id, m]));
  return explorationColumns(query).map(id => {
    const item = byId.get(id);
    return item ? materialKey(item) : null;
  });
}

export function explorationIdentity(reference: ExplorationReference) {
  const query = reference.query;
  return JSON.stringify([
    query.variables,
    query.sample_variables ?? null,
    query.society_collection_id ?? null,
    query.matching_language_source ?? null,
    query.pairing_from?.sample_ref ?? null,
    query.pairing_from?.scenario_ref ?? null,
    query.member_list_ref ?? null,
    query.input_materials ? inputKeys(query, query.input_materials) : null,
  ]);
}

function matchesCurrent(reference: ExplorationReference, materials: Material[]) {
  const {query} = reference;
  if (!query.input_materials) return true;
  const saved = inputKeys(query, query.input_materials);
  const current = inputKeys(query, materials);
  return saved.every((value, i) => value != null && value === current[i]);
}

function withCurrentInputs(reference: ExplorationReference): ExplorationReference {
  const { input_materials: _inputs, ...query } = reference.query;
  return { ...reference, query };
}

// Only for resuming a page. Citations and computations always use page.reference.
export function explorationTarget(page: ExplorationPage, materials: Material[]) {
  return page.selection_snapshot && matchesCurrent(page.reference, materials)
    ? withCurrentInputs(page.reference)
    : page.reference;
}

export function findExploration(
  pages: ExplorationPage[], requested: ExplorationReference, materials: Material[],
  activeId?: string | null,
) {
  const key = explorationIdentity(requested);
  let match: ExplorationPage | undefined;
  for (const page of pages) {
    const target = explorationTarget(page, materials);
    const source = page.reference;
    if (requested.common_sample_ref && source.common_sample_ref &&
        requested.common_sample_ref !== source.common_sample_ref) continue;
    if (!source.query.input_materials && !requested.query.input_materials &&
        ((source.common_sample_ref ?? null) !== (requested.common_sample_ref ?? null) ||
          (!source.common_sample_ref && (source.site_indices || requested.site_indices)))) continue;
    if (explorationIdentity(target) !== key) continue;
    if (page.id === activeId) return page;
    match ??= page;
  }
  return match;
}

export function updateExplorationPage(
  page: ExplorationPage, next: ExplorationReference, materials: Material[],
): ExplorationPage {
  // A selection on a live page freezes its exact inputs for as long as it is
  // being read. An explicit edition stays fixed even when it is today's edition.
  const held = page.selection_snapshot && matchesCurrent(page.reference, materials);
  const selected = next.object_keys?.length || next.site_indices?.length || next.coverage ||
    next.missing_pattern || next.missing_scope || next.common_sample_ref;
  const snapshot = !!(selected && next.query.input_materials && (held || !page.reference.query.input_materials));
  const release = held && !selected && !next.query.pairing_from && matchesCurrent(next, materials);
  const reference = release ? withCurrentInputs(next) : next;
  return {
    id: page.id, reference, title: explorationTitle(snapshot ? withCurrentInputs(next) : reference, materials),
    ...(snapshot ? {selection_snapshot: true} : {}),
  };
}

export function materialExploration(ids: string[]): ExplorationReference {
  const variables = [...new Set(ids)];
  return {
    kind: "exploration",
    query: { variables, offset: 0, limit: 100 },
    reading: { view: variables.length > 1 ? "distribution" : "map" },
  };
}

// Clicking and dropping an already registered input make the same scientific change.
export function changeExplorationMaterials(
  reference: ExplorationReference,
  next: string[],
  inputs: Material[],
  added: Material[] = [],
): ExplorationReference {
  const current = new Map(inputs.map(m => [m.id, m]));
  const pinned = reference.query.input_materials;
  const byId = new Map((pinned ?? inputs).map(m => [m.id, m]));
  const retained = new Set(explorationColumns(reference.query));
  let fixed = !!pinned;
  for (const item of added) {
    if (retained.has(item.id) && !sameMaterialInput(byId.get(item.id), item))
      throw new Error(
        "当前观察已有同一材料的另一版本或范围。请另开探索或先移出原版本。",
      );
    fixed ||= !sameMaterialInput(current.get(item.id), item);
    retained.add(item.id);
    byId.set(item.id, item);
  }
  if (
    next.length === reference.query.variables.length &&
    next.every((id, i) => id === reference.query.variables[i])
  )
    return reference;
  const resolved = next.map((id) => {
    const material = byId.get(id);
    if (!material) throw new Error("所选材料的原版本暂时不可用。");
    return material;
  });
  const sources = new Set(resolved.map((m) => m.measurement.id.split(":")[0]));
  const anchor = reference.query.matching_language_source;
  const paired = reference.query.pairing_from;
  if (paired && (!anchor || !sources.has(anchor) ||
    !resolved.some(m => m.scope.kind === "society"))) {
    throw new Error("沿用配对时需要保留原参照库的语言测量和社会测量。可直接替换测量，也可先取消沿用。");
  }
  return {
    ...reference,
    query: {
      ...reference.query,
      variables: next,
      ...(fixed ? { input_materials: resolved } : {}),
      society_collection_id: paired ? reference.query.society_collection_id : null,
      matching_language_source:
        anchor && sources.has(anchor) && (paired || sources.has("dplace")) ? anchor : null,
      sample_variables: null,
      offset: 0,
    },
    object_keys: null,
    selection_mode: null,
    matrix_base: null,
    site_indices: null,
    coverage: null,
    common_sample_ref: null,
    missing_pattern: null,
    missing_scope: null,
    selection_label: null,
    reading: { view: "distribution" },
  };
}
