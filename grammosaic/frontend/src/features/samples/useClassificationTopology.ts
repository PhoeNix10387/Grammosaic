import type { components } from "../../shared/api/generated";
import { wide } from "../../shared/api/wide";
import { frozenRead } from "../../shared/api/frozenReviews";
import { useRelationshipRead } from "../analysis/useRelationships";
import { checkFrozenIdentity } from "./useFrozenOptions";
import { classificationForest } from "./ClassificationForest";

type S = components["schemas"];
const group = (values?: string[] | null) =>
  values == null ? null : [...new Set(values)].sort();
/** A read of the original installed taxonomy, independent of map/member paging. */
export function useClassificationTopology(
  research: string,
  preparation: S["PreparationOut"],
  query: S["WideQuery-Output"],
  enabled: boolean,
  languageIds: string[] | null = null,
) {
  const body: S["ClassificationRequest"] = {
    ...frozenRead(preparation),
    query,
    language_ids: languageIds,
  };
  return useRelationshipRead(
    enabled
      ? JSON.stringify([
          research,
          preparation.id,
          body,
          preparation.frozen_binding,
        ])
      : null,
    async (signal) => {
      const response = await wide.classification(
        research,
        preparation.id,
        body,
        signal,
      );
      const value = response.value;
      checkFrozenIdentity(preparation, response, value.binding);
      const ids = group([
        preparation.input.response_variable_id,
        ...(query.variable_ids ?? preparation.input.variables),
      ]);
      if (
        value.version !== "glottolog-classification-topology-v1" ||
        JSON.stringify(group(value.query.variable_ids)) !==
          JSON.stringify(ids) ||
        JSON.stringify([
          group(value.query.scope?.family_roots),
          group(value.query.scope?.society_areas),
        ]) !==
          JSON.stringify([
            group(query.scope?.family_roots),
            group(query.scope?.society_areas),
          ]) ||
        JSON.stringify(group(value.language_ids)) !==
          JSON.stringify(group(languageIds))
      )
        throw new Error("分类拓扑与原准备查看范围不一致。");
      return { value, model: classificationForest(value) };
    },
  );
}
