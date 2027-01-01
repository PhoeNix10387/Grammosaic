import type { components } from "../../shared/api/generated";
import { correspondence } from "./sampleReadings";

export const stageNames: Record<string, string> = {
  source_records: "来源记录",
  enumerated_population: "范围内对象",
  candidate_pairs: "候选总体",
  actual_correspondence: "实际对应",
  joint_usable: "联合可用",
};
export const unitNames: Record<string, string> = {
  source_observation_record: "条来源观察",
  original_language_record: "条语言记录",
  original_society_record: "条社会记录",
  external_record: "条外部记录",
  original_language: "条语言记录",
  original_society: "条社会记录",
  fixed_link_or_unlinked_original: "条记录（配对与未配对对象）",
  language_society_pair: "对语言与社会",
};

export const connectionLabel: Record<components["schemas"]["LossPattern"]["connection"], string> = {
  language_without_society: "语言没有对应社会",
  society_without_language: "社会没有对应语言",
  unresolved_correspondence: "对应关系未定",
  connected: "已有对应",
  single: "原始对象",
};

export function patternLabel(pattern: components["schemas"]["LossPattern"], name: (key: string) => string) {
  const losses = pattern.unavailable.map(name);
  const linked = ["single", "connected"].includes(pattern.connection);
  return linked
    ? losses.length
      ? losses.join("、") + " 不可用"
      : "全部可用"
    : connectionLabel[pattern.connection] +
        (losses.length ? "，且 " + losses.join("、") + " 不可用" : "，已有值");
}

type Audit = components["schemas"]["AuditPosition"];

export const conditionNames: Record<NonNullable<Audit["condition_state"]>, string> = {
  attested: "有观测",
  supported: "间接支持",
  not_applicable: "明确不适用",
  contrary: "间接相反",
  unknown: "条件未明",
  conflict: "存在冲突",
  outside_condition: "不满足该编码的必要条件",
  prerequisite_met: "满足必要条件，尚无确定取值",
  observed_negative: "已记录为否",
  outside_construction: "有编码但缺少所比较的构式",
  mixed_readings: "多条记录的含义不一",
  no_target: "该测量无可确定的范围内对象",
};
export function auditCodes(filters: Audit["codes"], name: (key: string) => string) {
  return filters?.map(({ column_id: id, codes }) =>
    name(id) + (codes.length > 6 ? ` 的 ${codes.length} 个编码` : " 取 " + codes.join("、")),
  ).join("，");
}

// A frozen chart group can narrow the reference. The breakdown requested
// in "by" and the outcome variable do not.
export function auditBasis(
  { base_codes, contrast, base_scope: scope }: Pick<Audit, "base_codes" | "contrast" | "base_scope">,
  name: (key: string) => string,
  matching?: components["schemas"]["SampleMatchingBinding"],
) {
  const filters = auditCodes(base_codes, name);
  const group = scope?.group;
  const dimension = group?.dimension === "wals.languages.macroarea" ? "WALS 大区 " : "";
  const scopeText = [
    group && (group.key == null ? "未分组或有分歧" : dimension + group.key),
    scope?.base === "any" && "至少一项可用",
    scope?.base === "column" && scope.column_id && name(scope.column_id) + " 可用",
  ].filter(Boolean).join("，");
  const reused = matching?.reused_from;
  return [
    matching && (reused?.scenario_ref
      ? "按这份样本沿用的改配方案计数。"
      : reused ? "按这份样本沿用的配对表计数。" : "按原配对表计数。"),
    scopeText && "参照范围为 " + scopeText + "。",
    filters && "先限定 " + filters + "。",
    contrast && `对照只计入 ${name(contrast.column_id)} 的 ${contrast.codes[0]}（参照）和 ${contrast.codes[1]}（比较）。`,
  ].filter(Boolean).join("");
}

export function auditFocus(
  selection: Audit,
  name: (key: string) => string,
  branch: (key: string) => string = key => key,
) {
  return [
    selection.pattern && patternLabel(selection.pattern, name),
    selection.group?.map(group => group ?? "分组未明").join("、"),
    selection.lineage && branch(selection.lineage),
    selection.site_indices && "图中所选 " + selection.site_indices.length + " 条记录",
    selection.members && "所选 " + selection.members.length + " 条记录",
    selection.condition_state && conditionNames[selection.condition_state],
    auditCodes(selection.codes, name),
  ].filter(Boolean).join("，");
}

export type AuditCounts = {
  units: number;
  languages: number;
  societies: number;
  joint: number;
  language_object_levels?: Record<string, number>;
};

export type PairingComparison = {
  scenario_ref: string;
  exact_only: boolean;
  changes: number;
  baseline: number;
  scenario: number;
  baseline_languages: number;
  scenario_languages: number;
  baseline_language_object_levels?: Record<string, number> | null;
  scenario_language_object_levels?: Record<string, number> | null;
};

export function pairingChangeLabel(option: PairingComparison) {
  return option.exact_only
    ? "只保留语言标识相同的配对"
    : `改动 ${option.changes} 个社会的对应`;
}

// A language-side key can identify a dialect or a higher-level group.
export const languageCountUnit = "个语言侧对象";

export function languageEntries(total: number, levels?: AuditCounts["language_object_levels"] | null) {
  if (!total) return "0 " + languageCountUnit;
  if (levels?.language === total) return total + " 种语言";
  return auditObjects({ languages: total, societies: 0, language_object_levels: levels ?? undefined });
}

export function auditObjects(
  counts: Pick<AuditCounts, "languages" | "societies" | "language_object_levels">,
) {
  const levels = counts.language_object_levels;
  const detail = levels && [
    levels.language && "语言 " + levels.language,
    levels.dialect && "方言 " + levels.dialect,
    levels.family && "语族 " + levels.family,
    levels.unknown && "层级未明 " + levels.unknown,
  ].filter(Boolean).join("、");
  return [
    counts.languages && counts.languages + " " + languageCountUnit + (detail ? "（" + detail + "）" : ""),
    counts.societies && counts.societies + " 个社会",
  ].filter(Boolean).join("、");
}

// The same source status is shown in sample formation, maps, derived measures and chart readings.
export const availabilityLabel = {
  missing: "缺失",
  outside_material_scope: "超出该材料选定的范围",
  outside_category_selection: "未纳入",
  source_missing: "来源缺失",
  no_observation: "无原观察",
  no_corresponding_object: "没有对应对象",
  not_applicable: "不适用",
  transform_undefined: "加工后无法定义",
  null_value: "空值",
  empty_value: "空白值",
  unknown: "来源标为未知",
  uncertain: "来源标为不确定",
  mixed: "混合值",
  undetermined: "语义未定",
  no_pair: "无配对",
  outside_reused_pairing: "未列入原配对表，须复核",
  withheld_assignment: "方案中暂不配对",
  excluded_non_exact: "仅保留精确配对",
  outside_pairing_table: "未列入原配对表",
  no_fixed_pair: "无固定配对",
  missing_society_code: "社会缺少语言标识",
  no_eligible_candidate: "无合格配对",
  coordinate_unresolved: "配对地点未确定",
  fixed_language_outside_scope: "配对语言不在当前范围",
  fixed_society_outside_scope: "配对社会不在当前范围",
  matching_language_record_unavailable: "配对语言记录不可用",
  multiple_observations: "多条原观察",
  multiple_original_observations: "多条原观察",
  ambiguous_language_identity: "语言身份不唯一",
  usable: "有效",
  outside_candidate_population: "不在该样本候选中",
  different_fixed_pair: "采用了不同的固定配对",
  duplicate_observations: "重复观察",
  duplicate_observation: "重复观察",
  duplicate_status: "重复观察状态",
  ambiguous: "对应不明确",
  observed: "已观察",
  ambiguous_duplicate_inputs: "原输入存在重复观察",
  outside_saved_measurement_scope: "超出保存的测量范围",
  outside_common_sample: "不属共同样本",
  nonpositive_log_input: "原值非正，无法取对数",
  binary_inputs_required: "需要二值输入",
  nonfinite_result: "结果不是有限数值",
  nonfinite_projection: "投影得分不是有限数值",
  undefined_math: "数学运算未定义",
  fitted: "实际估计对象",
  estimation_candidates: "范围内候选对象",
  estimation_excluded: "估计排除",
  changed: "取值改变",
  invalid: "非法值",
  "Input category was not included in this material use": "原输入类别未纳入本次采用范围",
} satisfies Record<string, string>;

export function sampleReason(reason: string, fallback = reason): string {
  if (reason.startsWith("estimation_excluded:"))
    return `估计排除：${sampleReason(reason.slice("estimation_excluded:".length), "其他原因")}`;
  if (reason.startsWith("unavailable_input:"))
    return `原输入不可用：${sampleReason(reason.split(":").at(-1)!, "尚未确定")}`;
  if (reason.startsWith("unseen_category:")) return "估计样本未见此类别";
  return (availabilityLabel as Record<string, string>)[reason] ?? fallback;
}

const matchReasons: Record<string, string> = {
  no_fixed_decision: "无固定对应决定",
  outside_reused_pairing: "不在沿用的配对表中",
  excluded_non_exact: "仅保留同码配对，本项排除",
  withheld_assignment: "暂不配对",
  missing_glottocode: "缺少语言标识",
  unresolved_glottocode: "参照库未识别该标识",
  research_assignment: "研究另选",
  shared_language: "同一语言下不同方言",
  nested_dialect: "方言层级相连",
  coarse_group: "涉及上级分支",
  classification_unavailable: "分类关系未确定",
  selected_unique_eligible: "首选层级仅此一项",
  selected_nearest: "同层级中距离最近",
  selected_random_tie: "等距候选中抽取",
  not_selected_random_tie: "同距抽取未入选",
  lower_qualification: "有更优先的对应层级",
  farther: "同层级中距离较远",
  not_adopted: "未满足库内采用条件",
};

export function pairingReason(reason: string) {
  return matchReasons[reason] ?? sampleReason(reason, correspondence(reason));
}
