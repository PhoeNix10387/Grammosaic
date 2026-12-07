export const sampleReason = (reason: string, fallback = reason) =>
  (
    ({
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
    }) as Record<string, string>
  )[reason] ?? fallback;

const reasons: Record<string, string> = {
  usable: "有效",
  no_observation: "无原观察",
  source_missing: "来源缺失",
  not_applicable: "不适用",
  transform_undefined: "加工后无法定义",
  duplicate_observations: "重复观察",
  multiple_observations: "重复观察",
  multiple_original_observations: "多个原观察，尚未确定",
  duplicate_status: "重复观察状态",
  ambiguous: "对应不明确",
  ambiguous_language_identity: "语言身份不明确",
  no_pair: "无对应",
  null_value: "空值",
  empty_value: "空白值",
  unknown: "未知",
  uncertain: "不确定",
  mixed: "混合状态",
  undetermined: "尚未确定",
  observed: "已观察",
  ambiguous_duplicate_inputs: "原输入存在重复观察",
  outside_saved_measurement_scope: "超出保存的测量范围",
  nonpositive_log_input: "原值非正，无法取对数",
  binary_inputs_required: "需要二值输入",
  nonfinite_result: "结果不是有限数值",
  undefined_math: "数学运算未定义",
};
export function savedMeasurementReason(reason: string) {
  if (reason.startsWith("unavailable_input:")) {
    const parts = reason.split(":");
    return `原输入不可用：${reasons[parts.at(-1)!] ?? sampleReason(parts.at(-1)!, "尚未确定")}`;
  }
  return reasons[reason] ?? sampleReason(reason);
}
