import type {
  Material,
  ResearchObjectReference,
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
  const variables: Material[] = [];
  for (const id of page.material_ids) {
    const item = sources.find((material) => material.id === id);
    if (!item) return null;
    const scope =
      page.mode === "scope" ? page.draft?.scopes?.[item.scope.kind] : null;
    variables.push(scope ? { ...item, scope } : item);
  }
  const transform = page.draft?.transform;
  return {
    kind: "processing_draft",
    draft: {
      variables,
      focus: { variable_ids: page.material_ids, sample_variables: null },
      transform_draft:
        page.mode !== "scope" && transform
          ? { ...transform, input_variable_ids: page.material_ids }
          : null,
    },
  };
}

/** Reopen the inputs adopted when a result was produced. A later narrowing
 * changes the current material, never this recipe or its original denominator. */
export function productInputs(
  inputs: components["schemas"]["MaterialContent"][],
  materials: Material[],
): Material[] {
  return inputs.map((input) => {
    const adopted = input.adoption?.id;
    if (
      !adopted ||
      !materials.some(
        (item) =>
          item.id === adopted &&
          item.measurement.id === input.measurement.id &&
          item.measurement.sha256 === input.measurement.sha256,
      )
    )
      throw new Error("该产物采用的原材料已无法打开，未选用其他同名材料。");
    return { ...input, id: adopted };
  });
}
