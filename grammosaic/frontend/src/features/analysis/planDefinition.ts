import type { components } from "../../shared/api/generated";
import {
  dependencyForm,
  familyForm,
  type SpecificationForm,
} from "./RelationshipSpecification";
type S = components["schemas"];
type Definition = S["WorkspacePlan"]["definition"];
export const defaultObjective = (): S["WorkspacePlan"]["objective"] => ({
  kind: "association",
  focus_variable_ids: [],
  detail: "",
});
export const defaultOutputs = (): S["WorkspacePlan"]["outputs"] => ({
  interpretation_scale: "probability",
  pairwise_contrasts: true,
  prior_predictive: false,
  posterior_predictive: true,
  ess: true,
});
export const emptyDefinition = (): Definition => ({
  family_heterogeneity: null,
  family_decomposition: null,
  y_id: null,
  y_codes: {},
  society_collection_id: null,
  terms: [],
  intercept_prior: null,
  parameters: { phylogeny: null, spatial: null },
});
const numeric = (value: unknown): number | null => {
  if (value == null || (typeof value === "string" && !value.trim()))
    return null;
  if (
    (typeof value === "number" || typeof value === "string") &&
    Number.isFinite(Number(value))
  )
    return Number(value);
  throw new Error("数值配置中有无效数字，请修正后保存方案。");
};
const record = (value: unknown): Record<string, unknown> =>
  value && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
export function definitionFromForm(
  form: SpecificationForm,
  previous?: Definition,
): Definition {
  const gaussian = (
    value: unknown,
  ): NonNullable<Definition["intercept_prior"]> | null => {
    const prior = record(value),
      center = numeric(prior.center),
      sd = numeric(prior.sd);
    return center !== null || sd !== null
      ? { version: "independent-gaussian-v1", center, sd }
      : null;
  };
  const familyPrior = (prior: { sigma: string; probability: string }) => {
    const sigma = numeric(prior.sigma),
      probability = numeric(prior.probability);
    if (
      sigma === null ||
      sigma <= 0 ||
      probability === null ||
      probability <= 0 ||
      probability >= 1
    )
      throw new Error("语系变化先验需要正的标准差阈值与 0 到 1 之间的概率。");
    return { sigma, probability };
  };
  const requiredNumber = (value: unknown): number => {
    const result = numeric(value);
    if (result === null) throw new Error("启用的模型块需要完整的数值参数。");
    return result;
  };
  const decomposition = form.familyDecomposition;
  const focal = (form.terms ?? [])
    .map(record)
    .find((term) => term.variable_id === decomposition?.focal_variable_id);
  const between = record(decomposition?.between_prior);
  return {
    family_decomposition:
      decomposition && focal
        ? {
            focal_variable_id: decomposition.focal_variable_id,
            between_prior:
              focal.kind === "continuous"
                ? {
                    version: "independent-gaussian-v1",
                    center: requiredNumber(between.center),
                    sd: requiredNumber(between.sd),
                  }
                : {
                    version: "symmetric-centered-index-gaussian-v1",
                    pairwise_log_odds_sd: requiredNumber(
                      between.pairwise_log_odds_sd,
                    ),
                  },
          }
        : null,
    family_heterogeneity:
      form.familyHeterogeneity &&
      (form.familyHeterogeneity.intercept_prior ||
        form.familyHeterogeneity.coefficient)
        ? {
            intercept_prior: form.familyHeterogeneity.intercept_prior
              ? familyPrior(form.familyHeterogeneity.intercept_prior)
              : null,
            coefficient: form.familyHeterogeneity.coefficient
              ? {
                  focal_variable_id:
                    form.familyHeterogeneity.coefficient.focal_variable_id,
                  prior: familyPrior(
                    form.familyHeterogeneity.coefficient.prior,
                  ),
                }
              : null,
          }
        : null,
    y_id: form.y || null,
    y_codes:
      previous &&
      form.y === previous.y_id &&
      form.event === definitionForm(previous).event &&
      form.complement === definitionForm(previous).complement
        ? previous.y_codes
        : {
            ...(form.event ? { [form.event]: 1 as const } : {}),
            ...(form.complement ? { [form.complement]: 0 as const } : {}),
          },
    society_collection_id: form.society_collection_id || null,
    parameters: {
      phylogeny:
        form.phylogenyEnabled === false
          ? null
          : {
              sigma: requiredNumber(form.parameters?.phylo_sigma),
              probability: requiredNumber(form.parameters?.phylo_probability),
            },
      spatial:
        form.spatialEnabled === false
          ? null
          : {
              range_km: requiredNumber(form.parameters?.spatial_range_km),
              range_probability: requiredNumber(
                form.parameters?.spatial_range_probability,
              ),
              sigma: requiredNumber(form.parameters?.spatial_sigma),
              sigma_probability: requiredNumber(
                form.parameters?.spatial_sigma_probability,
              ),
              mesh_globe: requiredNumber(form.parameters?.mesh_globe),
            },
    },
    intercept_prior: gaussian({
      center: form.interceptCenter,
      sd: form.interceptSd,
    }),
    terms: (form.terms ?? []).map((value) => {
      const term = record(value),
        prior = record(term.prior),
        scale = record(term.scale);
      const base = {
        variable_id: String(term.variable_id),
        representation_reason: String(term.representation_reason ?? ""),
      };
      if (term.kind === "continuous") {
        const reference = numeric(scale.reference),
          amount = numeric(scale.amount);
        return {
          ...base,
          kind: "continuous" as const,
          transform: "identity" as const,
          unit: typeof term.unit === "string" ? term.unit : null,
          prior: gaussian(prior),
          scale:
            scale.kind === "language_weighted_sd"
              ? { kind: "language_weighted_sd" as const }
              : scale.kind === "natural_unit"
                ? {
                    kind: "natural_unit" as const,
                    reference,
                    amount,
                    unit:
                      typeof scale.unit === "string" && scale.unit.trim()
                        ? scale.unit
                        : typeof term.unit === "string" && term.unit.trim()
                          ? term.unit
                          : null,
                  }
                : null,
        };
      }
      const sd = numeric(prior.pairwise_log_odds_sd);
      return {
        ...base,
        kind:
          term.kind === "ordinal" ? ("ordinal" as const) : ("nominal" as const),
        code_ids: Array.isArray(term.code_ids)
          ? term.code_ids.map(String)
          : Array.isArray(term.levels)
            ? term.levels.map((level) => String(record(level).code_id))
            : [],
        ordered_code_ids: Array.isArray(term.ordered_code_ids)
          ? term.ordered_code_ids.map(String)
          : null,
        prior:
          sd === null
            ? null
            : {
                version: "symmetric-centered-index-gaussian-v1" as const,
                pairwise_log_odds_sd: sd,
              },
      };
    }),
  };
}
export function definitionForm(definition: Definition): SpecificationForm {
  return {
    familyHeterogeneity: familyForm(definition.family_heterogeneity),
    familyDecomposition: definition.family_decomposition ?? undefined,
    phylogenyEnabled: !!definition.parameters.phylogeny,
    spatialEnabled: !!definition.parameters.spatial,
    y: definition.y_id ?? "",
    event:
      Object.entries(definition.y_codes).find(
        ([, value]) => value === 1,
      )?.[0] ?? "",
    complement:
      Object.entries(definition.y_codes).find(
        ([, value]) => value === 0,
      )?.[0] ?? "",
    society_collection_id: definition.society_collection_id ?? "",
    parameters: dependencyForm(definition.parameters),
    interceptCenter:
      definition.intercept_prior?.center != null
        ? String(definition.intercept_prior.center)
        : "",
    interceptSd:
      definition.intercept_prior?.sd != null
        ? String(definition.intercept_prior.sd)
        : "",
    terms: definition.terms,
  };
}
