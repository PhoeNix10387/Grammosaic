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
