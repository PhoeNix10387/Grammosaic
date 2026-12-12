import type { Research } from "./api/client";
import type { Material } from "./api/workspace";

const databaseNames = new Map([
  ["grambank", "Grambank"],
  ["wals", "WALS"],
  ["dplace", "D-PLACE"],
]);

export function databaseName(id: string) {
  return databaseNames.get(id) ?? id;
}

/** Resolve the shelf against the research's authoritative material catalogue. */
export function bagMaterials(
  research: Pick<Research, "bag" | "materials">,
): Material[] {
  const catalogue = new Map(research.materials.map((item) => [item.id, item]));
  return research.bag.map((id) => {
    const material = catalogue.get(id);
    if (!material) throw new Error(`材料架引用的材料不存在：${id}`);
    return material;
  });
}

export function measurementExcluded(
  research: Pick<Research, "exclusions">,
  id: string,
): boolean {
  return research.exclusions.some(
    (item) => item.kind === "measurement" && item.id === id,
  );
}
