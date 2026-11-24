import { formatNumericText } from "../../shared/formatNumber";
import type { components } from "../../shared/api/generated";

type S = components["schemas"];
export type WideRow = S["WidePage"]["rows"][number];
export const wideText = (value: unknown) =>
  typeof value === "string" ? value : "";
export const availabilityLabel: Record<
  S["ValueAvailability"]["status"] | "transform_undefined",
  string
> = {
  usable: "可用",
  outside_category_selection: "未纳入",
  no_pair: "无社会连接",
  no_observation: "无观察",
  null_value: "空值",
  empty_value: "空内容",
  source_missing: "源缺失",
  unknown: "未知",
  not_applicable: "不适用",
  uncertain: "未确定",
  mixed: "混合",
  undetermined: "未确定",
  multiple_original_observations: "多个原观察，未确定",
  transform_undefined: "加工后无法定义",
};
export const languageInclusionLabel: Record<
  S["LanguageAvailability"]["inclusion"],
  string
> = {
  retained: "连接社会均为贡献候选",
  mixed: "仅部分社会为贡献候选",
  lost: "不属于贡献候选",
  unknown: "贡献资格未确定",
  not_applicable: "仅看 Y，贡献资格不适用",
};
export const pairKey = (language: string, society: string | null) =>
  JSON.stringify([language, society]);
export type WideSite = {
  key: string;
  languageId: string;
  societyId: string | null;
  rows: WideRow[];
  pair: S["PairAvailability"];
  language: S["LanguageAvailability"];
  completeSocieties: number | null;
  fraction: number | null;
};

/** Join saved rows to M's full-range flags. Count supplied common_usable labels for
 * marker geometry only; do not evaluate cell validity or contribution eligibility. */
export function wideSites(
  rows: WideRow[],
  review: S["ValueAvailabilityReview"],
): WideSite[] {
  const pairs = new Map(
    review.pairs.map((p) => [pairKey(p.language_id, p.society_id), p]),
  );
  const languages = new Map(review.languages.map((l) => [l.language_id, l]));
  const denominators = new Map<string, number | null>();
  for (const language of review.languages) {
    const paired = review.pairs.filter(
      (p) => p.language_id === language.language_id && p.society_id !== null,
    );
    denominators.set(
      language.language_id,
      paired.some((p) => p.common_usable === null)
        ? null
        : paired.filter((p) => p.common_usable === true).length,
    );
  }
  const grouped = new Map<string, WideRow[]>();
  for (const row of rows) {
    if (
      !wideText(row.row_id) ||
      !wideText(row.language_id) ||
      (row.society_id !== null && !wideText(row.society_id))
    )
      throw new Error("单宽表行身份不完整，未显示混合资料。");
    const key = pairKey(
      wideText(row.language_id),
      row.society_id === null ? null : wideText(row.society_id),
    );
    grouped.set(key, [...(grouped.get(key) ?? []), row]);
  }
  return [...grouped].map(([key, originals]) => {
    const pair = pairs.get(key),
      language = languages.get(wideText(originals[0].language_id));
    if (!pair || !language)
      throw new Error("行与原可用性身份不一致，未显示混合资料。");
    const completeSocieties = denominators.get(language.language_id) ?? null;
    return {
      key,
      languageId: pair.language_id,
      societyId: pair.society_id,
      rows: originals,
      pair,
      language,
      completeSocieties,
      fraction:
        pair.common_usable === false
          ? 0
          : pair.common_usable === true && completeSocieties
            ? 1 / Math.min(5, completeSocieties)
            : null,
    };
  });
}

export function wideSiteCoordinates(site: WideSite) {
  const prefix = site.societyId === null ? "language" : "society";
  const positions = site.rows.map((row) => [
    row[prefix + "_longitude"],
    row[prefix + "_latitude"],
  ]);
  const [longitude, latitude] = positions[0];
  if (
    typeof longitude !== "number" ||
    typeof latitude !== "number" ||
    !Number.isFinite(longitude) ||
    !Number.isFinite(latitude) ||
    Math.abs(longitude) > 180 ||
    Math.abs(latitude) > 90 ||
    positions.some(([x, y]) => x !== longitude || y !== latitude)
  )
    return undefined;
  return { longitude, latitude };
}

/** Preserve original categories and mixed/unknown flags; never average observations. */
export function wideSiteValue(
  site: WideSite,
  variable: string,
  codes: S["CodeOption"][],
  continuous: boolean,
) {
  const cell = site.pair.cells[variable];
  if (!cell || cell.usable !== true)
    return {
      state:
        cell?.usable === false
          ? ("unavailable" as const)
          : ("unresolved" as const),
      label: cell ? availabilityLabel[cell.status] : "未提供状态",
      value: undefined as number | undefined,
    };
  const values = [
    ...new Map(
      site.rows.map((row) => [JSON.stringify(row[variable]), row[variable]]),
    ).values(),
  ];
  if (values.length !== 1)
    return {
      state: "unresolved" as const,
      label: "多个原值",
      value: undefined,
    };
  const raw = values[0];
  return {
    state: "usable" as const,
    code: String(raw),
    label:
      codes.find((c) => c.variable_id === variable && c.code_id === String(raw))
        ?.label ?? (continuous ? formatNumericText(String(raw)) : String(raw)),
    value: typeof raw === "number" && Number.isFinite(raw) ? raw : undefined,
  };
}
