import type { Material, ResearchObjectReference } from "../../shared/api/workspace";
import type { MaterialReadingSummary } from "../../shared/materials";

/** Resolve the entire drop before changing the exploration. A reading pinned
 * in one question may differ from the current version of the same material. */
export function droppedMaterials(
  references: ResearchObjectReference[],
  available: Material[],
  readings?: ReadonlyMap<string, MaterialReadingSummary>,
): Material[] {
  const materials = new Map<string, Material>();
  for (const ref of references) {
    const saved = ref.kind === "material" && available.find(m => m.id === ref.material_id);
    if (!saved || ref.kind !== "material")
      throw new Error("请先保存这项测量，或从全部材料中恢复已排除的变量。");
    const digest = ref.adoption_digest;
    const exact = !digest || saved.adoption?.digest === digest
      ? saved
      : readings?.get(digest)?.material;
    if (!exact || exact.id !== saved.id || (digest && exact.adoption?.digest !== digest))
      throw new Error("所拖入的材料版本暂时不可读。请在原问题中重新选择。");
    const prior = materials.get(exact.id);
    if (prior && prior.adoption?.digest !== exact.adoption?.digest)
      throw new Error("请选择同一材料的一种判读，或将两种判读分别保存为独立材料。");
    materials.set(exact.id, exact);
  }
  return [...materials.values()];
}
