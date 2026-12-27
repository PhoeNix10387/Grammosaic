import type { components } from "./api/generated";
import { readQuery } from "./api/readQuery";

type Schemas = components["schemas"];

export function readExplorationSelection(
  research: string,
  body: Schemas["ReadSelectedSites"],
  signal?: AbortSignal,
) {
  return readQuery<Schemas["SelectionComparison"]>(
    `/researches/${encodeURIComponent(research)}/exploration/selection`,
    body,
    signal,
  );
}
