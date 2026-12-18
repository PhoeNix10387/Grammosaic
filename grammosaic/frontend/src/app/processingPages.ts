import type {
  Material,
  ResearchObjectReference,
  ResearchTrial,
} from "../shared/api/workspace";
import type { components } from "../shared/api/generated";

type ProcessingPage = components["schemas"]["ProcessingPage"];

export function processingReference(
  page: ProcessingPage,
  materials: Material[],
): ResearchObjectReference | null {
  if (page.mode === "transform" && page.draft?.output_material_id) {
    const id = page.draft.output_material_id;
    return materials.some((item) => item.id === id)
      ? { kind: "material", material_id: id }
      : null;
  }
  const sources = page.draft?.input_materials ?? materials;
  const inputs = page.material_ids.map((id) =>
    sources.find((item) => item.id === id),
  );
  if (inputs.some((input) => !input)) return null;
  const transform = page.draft?.transform;
  return {
    kind: "trial",
    draft: {
      variables: inputs.map((item) => {
        const scope =
          page.mode === "scope" ? page.draft?.scopes?.[item!.scope.kind] : null;
        return {
          ...item!,
          scope: scope ?? item!.scope,
          source_material_id: item!.id,
        };
      }),
      focus: { variable_ids: page.material_ids, sample_variables: null },
      transform_draft:
        page.mode !== "scope" && transform
          ? { ...transform, input_variable_ids: page.material_ids }
          : null,
    },
  };
}

// Recover actual unsaved work by exact measurement and side-local scope, never by a display name.
export function resumeMaterialIds(
  choices: ResearchTrial["variables"],
  ids: string[],
  materials: Material[],
): string[] {
  const scopeKey = (scope: Material["scope"]) => {
    const included =
      scope.kind === "language" ? scope.family_roots : scope.society_areas;
    const excluded =
      scope.kind === "language"
        ? scope.excluded_family_roots
        : scope.excluded_society_areas;
    return JSON.stringify([
      scope.kind,
      included == null ? null : [...new Set(included)].sort(),
      [...new Set(excluded ?? [])].sort(),
    ]);
  };
  const categoryKey = (codes: Material["included_codes"]) =>
    JSON.stringify(
      codes == null ? null : codes.map((code) => JSON.stringify(code)).sort(),
    );
  return ids.map((id) => {
    const input = choices.find((item) => item.id === id);
    const matches = input
      ? materials.filter(
          (item) =>
            item.measurement.id === input.measurement.id &&
            item.measurement.sha256 === input.measurement.sha256 &&
            categoryKey(item.included_codes) ===
              categoryKey(input.included_codes) &&
            scopeKey(item.scope) === scopeKey(input.scope),
        )
      : [];
    const saved =
      input &&
      (matches.find(
        (item) => item.id === input.source_material_id || item.id === input.id,
      ) ??
        (matches.length === 1 ? matches[0] : undefined));
    if (!saved) throw new Error("原加工输入尚未保存，无法恢复这份草稿。");
    return saved.id;
  });
}
