import type { components } from "../shared/api/generated";
import type { Material } from "../shared/api/workspace";
import { request } from "../shared/api/client";
import {
  materialExploration,
  type ExplorationReference,
} from "./explorationPages";

export type SavedSample = components["schemas"]["SavedSample"];
export type PairingReference = components["schemas"]["PairingReference"];
export type TableDirectory = components["schemas"]["TableDirectory"];
export const pairingMime = "application/x-grammosaic-pairing";

export const loadTables = (study: string, signal?: AbortSignal) =>
  request<TableDirectory>(`/researches/${study}/materials/tables`, { signal });

export function applyPairing(
  sample: SavedSample,
  source: PairingReference,
  available: Material[],
  page?: ExplorationReference,
): ExplorationReference {
  const match = sample.matching;
  if (!match || source.sample_ref !== sample.sample_ref)
    throw new Error("请从原样本中选取一张配对表。");
  const registered = new Map(available.map((m) => [m.id, m]));
  const columns = page
    ? page.query.variables.map(
        (id) =>
          page.query.input_materials?.find((m) => m.id === id) ??
          registered.get(id),
      )
    : sample.columns.map((c) => c.material);
  const materials = columns.map((m) => {
    if (!m || !registered.has(m.id))
      throw new Error(
        "这份样本有尚未登记或已排除的测量。请先在探索中选择可用的测量，再沿用配对。",
      );
    return m;
  });
  if (
    !materials.some((m) => m.scope.kind === "society") ||
    !materials.some((m) => m.scope.kind === "language")
  )
    throw new Error("请为配对选择语言和社会两侧的测量。");
  const languages = materials
    .filter((m) => m.scope.kind === "language")
    .map((m) => m.measurement.id.split(":")[0]);
  if (
    languages.every((x) => x === "grambank" || x === "wals") &&
    !languages.includes(match.language_source)
  )
    throw new Error("当前观察不含这张表的语言参照库，请先加入对应的语言测量。");
  const base = materialExploration(materials.map((m) => m.id));
  return {
    ...base,
    query: {
      ...base.query,
      member_list_ref: page ? page.query.member_list_ref : sample.member_list_ref,
      input_materials: materials,
      pairing_from: source,
      matching_language_source: match.language_source,
      society_collection_id: match.society_collection_id,
    },
  };
}

export function describeSample(sample: SavedSample) {
  const pair = sample.matching;
  const noun = pair
    ? "对"
    : sample.unit === "original_language"
      ? "种语言"
      : "个社会";
  return (
    sample.count.toLocaleString() +
    " " +
    noun +
    (pair ? "，" + sample.language_count.toLocaleString() + " 种语言" : "")
  );
}
