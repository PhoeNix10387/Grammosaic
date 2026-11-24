import type { components } from "./api/generated";

type MaterialScope = components["schemas"]["Material"]["scope"];
type PlanScope = NonNullable<components["schemas"]["WorkspacePlan"]["scope"]>;

/** Display the scopes of an edited material selection; the server validates execution. */
export function materialSelectionScope(
  materials: readonly components["schemas"]["Material"][],
): PlanScope | null {
  const sides = new Map<MaterialScope["kind"], MaterialScope>();
  const normalize = (values?: string[] | null) =>
    values == null ? null : [...new Set(values)].sort();
  const canonical = (scope: MaterialScope) =>
    JSON.stringify(
      scope.kind === "language"
        ? [
            normalize(scope.family_roots),
            normalize(scope.excluded_family_roots ?? []),
          ]
        : [
            normalize(scope.society_areas),
            normalize(scope.excluded_society_areas ?? []),
          ],
    );
  for (const material of materials) {
    const scope = material.scope;
    const previous = sides.get(scope.kind);
    if (previous && canonical(previous) !== canonical(scope)) return null;
    sides.set(scope.kind, scope);
  }
  const result: PlanScope = {
    family_roots: null,
    excluded_family_roots: null,
    society_areas: null,
    excluded_society_areas: null,
    glottocodes: null,
  };
  for (const scope of sides.values()) {
    if (scope.kind === "language") {
      result.family_roots = scope.family_roots ?? null;
      result.excluded_family_roots = scope.excluded_family_roots ?? [];
    } else {
      result.society_areas = scope.society_areas ?? null;
      result.excluded_society_areas = scope.excluded_society_areas ?? [];
    }
  }
  return result;
}
