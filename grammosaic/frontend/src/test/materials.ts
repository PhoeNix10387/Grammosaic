import type { components } from "../shared/api/generated";
type S = components["schemas"];
export function material(
  measurement: S["Measurement"],
  name = measurement.id,
): S["Material"] {
  return {
    id: `material:${measurement.id}:${measurement.sha256}`,
    measurement,
    name,
    scope: /^(grambank|wals):/.test(measurement.id)
      ? { kind: "language", family_roots: null, excluded_family_roots: [] }
      : { kind: "society", society_areas: null, excluded_society_areas: [] },
  };
}
export function draft(
  value: S["Material"],
): S["ResearchTrial"]["variables"][number] {
  return {
    ...value,
    adoption: value.adoption ?? null,
    included_codes: value.included_codes ?? null,
    id: `draft:${value.id}`,
    source_material_id: value.id,
  };
}
export const allScope: NonNullable<S["WorkspacePlan"]["scope"]> = {
  family_roots: null,
  society_areas: null,
  excluded_family_roots: [],
  excluded_society_areas: [],
  glottocodes: null,
};
