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

/** Only a published source identifier doubles as a human-readable catalogue number. */
export function sourceNumber(id: string) {
  const [source, code, extra] = id.split(":");
  const database = databaseNames.get(source);
  return database && code && extra === undefined
    ? `${database} ${code}`
    : undefined;
}

export function restrictedScope(scope: Material["scope"]) {
  return scope.kind === "language"
    ? scope.family_roots != null || !!scope.excluded_family_roots?.length
    : scope.society_areas != null || !!scope.excluded_society_areas?.length;
}

export function materialLimits(material: Material) {
  const codes = material.included_codes;
  return [
    restrictedScope(material.scope) && "已限定范围",
    codes != null && `仅纳入 ${codes.length} 类`,
  ]
    .filter(Boolean)
    .join("，");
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
