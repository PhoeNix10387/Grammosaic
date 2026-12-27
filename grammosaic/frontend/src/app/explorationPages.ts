import type {
  Material,
  ResearchObjectReference,
} from "../shared/api/workspace";
import { materialScopeText, sourceNumber, type MaterialReadingSummary } from "../shared/materials";
import type { ListTitle } from "./useMemberListTitles";

export type ExplorationReference = Extract<
  ResearchObjectReference,
  { kind: "exploration" }
>;

export function explorationTitle(reference: ExplorationReference, materials:Material[]) {
  const {variables,input_materials}=reference.query;
  const names=variables.map(id=>input_materials?.find(item=>item.id===id)?.name ??
    materials.find(item=>item.id===id)?.name ?? "未命名材料");
  const subject=names.length>2 ? names.slice(0,2).join("、")+"等 "+names.length+" 项" : names.join("、");
  return (reference.query.member_list_ref ? "名单内探索 " : "探索 ") + subject;
}

export function pinnedSubject({ query }: ExplorationReference) {
  const item = query.input_materials?.[0];
  return query.variables.length === 1 && query.input_materials?.length === 1 &&
    item?.adoption && item.id === query.variables[0] ? item : undefined;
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
  if (list && list.ref === reference.query.member_list_ref) {
    const inputs = reference.query.variables.map(id =>
      reference.query.input_materials?.find(item => item.id === id) ??
      materials.find(item => item.id === id),
    );
    const labels = inputs.map(item => item ? sourceNumber(item.measurement.id) ?? item.name : "未命名材料");
    const subject = labels.length > 2 ? labels.slice(0, 2).join("、") + "等 " + labels.length + " 项" : labels.join("、");
    const version = `第 ${list.edition} 版，${list.count} 条`;
    return {
      title: `名单${version}　${subject}　${list.title}`,
      tooltip: [`${list.title}（${version}）`, ...inputs.map((item, index) =>
        item ? `${item.name}（${materialScopeText(item, readingFor(item))}）` : labels[index],
      )].join("\n"),
    };
  }
  const saved = pinnedSubject(reference);
  if (saved?.adoption) {
    const labels = readingFor(saved);
    const range = materialScopeText(saved, labels, "compact");
    return {
      title: `${reference.query.member_list_ref ? "名单内 " : ""}${range}　${sourceNumber(saved.measurement.id) ?? saved.name}`,
      tooltip: `${saved.name}\n固定材料版本，${materialScopeText(saved, labels)}`,
    };
  }
  return {
    title: explorationTitle(reference, materials),
    tooltip: reference.query.variables.map(id =>
      reference.query.input_materials?.find(item => item.id === id)?.name ??
      materials.find(item => item.id === id)?.name ?? id,
    ).join("、"),
  };
}

// Reading modes and highlights belong to a page, not to its material identity.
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
    query.input_materials?.map(
      ({ id, measurement, adoption, scope, included_codes }) => [
        id,
        measurement.id,
        measurement.sha256,
        adoption?.digest,
        scope,
        included_codes,
      ],
    ) ?? null,
  ]);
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
  const byId = new Map(
    [...inputs, ...(reference.query.input_materials ?? [])].map((m) => [
      m.id,
      m,
    ]),
  );
  for (const item of added) {
    const found = byId.get(item.id);
    if (
      reference.query.variables.includes(item.id) &&
      found?.adoption?.digest !== item.adoption?.digest
    )
      throw new Error(
        "当前观察已有同一材料的另一版本。请另开探索或先移出原版本。",
      );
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
      ...(reference.query.input_materials != null ||
      added.some((m) => m.adoption)
        ? { input_materials: resolved }
        : {}),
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
