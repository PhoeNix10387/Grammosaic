import type { components } from "./generated";
import { readQuery } from "./readQuery";

type Schema = components["schemas"];
export type FrozenRead = Schema["FrozenRead"];
export type Preparation = Schema["PreparationOut"];
export type SupportReview = Schema["OwnedSupportReview"];

const preparationRoot = (research: string, preparation: string) =>
  `/researches/${encodeURIComponent(research)}/preparations/${encodeURIComponent(preparation)}`;
const relationshipRoot = (research: string) =>
  `/researches/${encodeURIComponent(research)}/relationships`;

export function frozenRead(preparation: Preparation): FrozenRead {
  if (preparation.status !== "ready" || !preparation.source_preparation_id)
    throw new Error("请先选择已完成的原冻结准备。");
  return {
    source_preparation_id: preparation.source_preparation_id,
    preparation_id: preparation.preparation_id,
    expected_generation: preparation.generation,
  };
}

export function actualSocietyCollection(
  preparation: Preparation,
): string | null {
  return preparation.frozen_binding_state === "verified" &&
    preparation.frozen_binding?.state === "verified"
    ? preparation.frozen_binding.actual_society_collection_id
    : null;
}

export const frozenReviewApi = {
  options: (
    research: string,
    preparation: string,
    body: Schema["OptionsRequest"],
    signal?: AbortSignal,
  ) =>
    readQuery<Schema["OwnedOptions"]>(
      `${preparationRoot(research, preparation)}/options`,
      body,
      signal,
    ),
  location: (
    research: string,
    preparation: string,
    body: Schema["SourceLocationRequest"],
    signal?: AbortSignal,
  ) =>
    readQuery<Schema["OwnedSourceLocation"]>(
      `${preparationRoot(research, preparation)}/source-location`,
      body,
      signal,
    ),
  support: (
    research: string,
    plan: string,
    body: Schema["SupportReviewRequest"],
    signal?: AbortSignal,
  ) =>
    readQuery<SupportReview>(
      `${relationshipRoot(research)}/plans/${encodeURIComponent(plan)}/support-review`,
      body,
      signal,
    ),
};
