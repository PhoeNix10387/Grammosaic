import type { Research } from "./api/client";
import type { components } from "./api/generated";
import type { Material } from "./api/workspace";
import type { CardRef } from "./contracts";

export type MaterialReadingSummary = components["schemas"]["MaterialReadingSummary"];

export function materialCard(material: Material, cards: CardRef[]) {
  const { id, sha256 } = material.measurement;
  return cards.find(card => card.id === id && card.sha256 === sha256);
}

export function materialProduct(material: Material, research: Research) {
  const { id, sha256 } = material.measurement;
  return research.products?.find(product =>
    product.measurement.id === id && product.measurement.sha256 === sha256,
  );
}

export function materialReference(item: Material, concept?: string) {
  return {
    kind: "material" as const,
    material_id: item.id,
    ...(concept && { concept }),
    ...(item.adoption && { adoption_digest: item.adoption.digest }),
  };
}

export function readingLabel(reading?: MaterialReadingSummary) {
  if (!reading) return "";
  return reading.source_declaration ? "按来源定义判读" : reading.interpretation || "未指定判读";
}

export function materialScopeText(
  material: Material,
  reading?: Pick<MaterialReadingSummary, "included_labels" | "scope_labels">,
  style: "full" | "compact" = "full",
) {
  const {scope, included_codes: codes} = material;
  const language = scope.kind === "language";
  const include = language ? scope.family_roots : scope.society_areas;
  const exclude = language ? scope.excluded_family_roots : scope.excluded_society_areas;
  const compact = style === "compact";
  const labelFor = (raw: string, label?: string | null) =>
    !label || label === raw ? raw : compact ? label : `${label} (${raw})`;
  const group = (id: string) => {
    if (id === "__unknown__") return language ? "未知分类" : "未知地区";
    return labelFor(id, language ? reading?.scope_labels?.[id] : undefined);
  };
  const category = (value: unknown, index: number) => {
    const raw = typeof value === "string" ? value : JSON.stringify(value);
    return labelFor(raw, reading?.included_labels?.[index]);
  };
  const unrestricted = compact && (exclude?.length || codes != null)
    ? "" : language ? "全部语系" : "全部地区";
  return [
    include == null ? unrestricted :
      include.length ? include.map(group).join("、") : "未纳入任何范围",
    exclude?.length ? "排除 " + exclude.map(group).join("、") : "",
    codes == null ? "" : compact && codes.length > 2 ? `仅取 ${codes.length} 类` :
      codes.length ? "仅取 " + codes.map(category).join("、") : "不含任何类别",
  ].filter(Boolean).join("，");
}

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
    if (!material) throw new Error(`固定列表引用的材料不存在：${id}`);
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

export function materialExcluded(
  research: Pick<Research, "exclusions">,
  material: Material,
): boolean {
  return research.exclusions.some((item) =>
    item.kind === "material"
      ? item.id === material.id
      : item.id === material.measurement.id,
  );
}

/** A catalogue hit represents the source reading with no scope or code restrictions. */
export function sourceMaterialState(
  research: Pick<Research, "materials" | "bag" | "exclusions">,
  measurement: Material["measurement"],
  readings?: ReadonlyMap<string, MaterialReadingSummary>,
): "pinned" | "saved" | "excluded" | undefined {
  if (measurementExcluded(research, measurement.id)) return "excluded";
  let state: "saved" | "excluded" | undefined;
  for (const item of research.materials) {
    if (item.measurement.id !== measurement.id ||
        item.measurement.sha256 !== measurement.sha256 || item.included_codes != null ||
        restrictedScope(item.scope)) continue;
    if (item.adoption && !readings?.get(item.adoption.digest)?.source_declaration) continue;
    if (materialExcluded(research, item)) {
      state ??= "excluded";
    } else if (research.bag.includes(item.id)) {
      return "pinned";
    } else {
      state = "saved";
    }
  }
  return state;
}
