import type { ResearchObjectReference } from "../shared/api/workspace";
import type { ViewState } from "../shared/api/client";

export type ExplorationReference = Extract<
  ResearchObjectReference,
  { kind: "exploration" }
>;

export function numberedExplorations(pages: NonNullable<ViewState["explorations"]>) {
  const used = new Set<number>();
  const reserved = new Set(pages.map((page) => explorationNumber(page.title)));
  let next = 1;
  return pages.map((page) => {
    let number = explorationNumber(page.title);
    if (!number || used.has(number)) {
      while (reserved.has(next)) next++;
      number = next++;
    }
    used.add(number);
    return { ...page, title: `变量探索 ${number}` };
  });
}

export function explorationNumber(title: string) {
  return Number(/^变量探索\s+(\d+)$/.exec(title)?.[1] ?? 0);
}

// Reading modes and highlights belong to a page, not to its material identity.
export function explorationIdentity(reference: ExplorationReference) {
  const query = reference.query;
  return JSON.stringify([
    query.variables,
    query.sample_variables ?? null,
    query.society_collection_id ?? null,
    query.matching_language_source ?? null,
    query.input_materials ?? null,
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
