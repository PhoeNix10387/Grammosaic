import type { components } from "../../shared/api/generated";

// The same source status is shown in sample formation, maps, derived measures and chart readings.
type ValueStatus = components["schemas"]["ValueAvailability"]["status"];
export const availabilityLabel = {
  missing: "缺失",
  outside_material_scope: "超出该材料选定的范围",
  outside_category_selection: "未纳入",
  source_missing: "来源缺失",
  no_observation: "无原观察",
  not_applicable: "不适用",
  transform_undefined: "加工后无法定义",
  null_value: "空值",
  empty_value: "空白值",
  unknown: "来源标为未知",
  uncertain: "来源标为不确定",
  mixed: "混合值",
  undetermined: "语义未定",
  no_pair: "无配对",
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
  not_in_frozen_model_sample: "未进入原模型样本",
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
} satisfies Record<ValueStatus, string> & Record<string, string>;

export function sampleReason(reason: string, fallback = reason): string {
  if (reason.startsWith("estimation_excluded:"))
    return `估计排除：${sampleReason(reason.slice("estimation_excluded:".length), "其他原因")}`;
  if (reason.startsWith("unavailable_input:"))
    return `原输入不可用：${sampleReason(reason.split(":").at(-1)!, "尚未确定")}`;
  if (reason.startsWith("unseen_category:")) return "估计样本未见此类别";
  return (availabilityLabel as Record<string, string>)[reason] ?? fallback;
}
