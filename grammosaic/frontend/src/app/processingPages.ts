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
        const { reference_only: _referenceOnly, ...draft } = item!;
        return {
          ...draft,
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
            (item.adoption?.digest ?? null) === (input.adoption?.digest ?? null) &&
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

/** Reopen the inputs adopted when a result was produced. A later narrowing
 * changes the current material, never this recipe or its original denominator. */
export function productInputs(
  inputs: components["schemas"]["MaterialContent"][],
  materials: Material[],
): Material[] {
  return inputs.map((input) => {
    const adopted = input.adoption?.id;
    if (adopted) {
      if (!materials.some(m => m.id === adopted &&
          m.measurement.id === input.measurement.id && m.measurement.sha256 === input.measurement.sha256))
        throw new Error("该产物采用的原材料已无法打开，未选用其他同名材料。");
      return {...input, id: adopted};
    }
    const [id] = resumeMaterialIds([{
      ...input, id: input.measurement.id, source_material_id: null, included_codes: input.included_codes ?? null,
      adoption: null,
    }], [input.measurement.id], materials);
    return {...input, id};
  });
}
