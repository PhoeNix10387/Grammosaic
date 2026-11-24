/** Keep unknown membership distinct from an explicitly empty population. */
export function estimationDescription(value: {
  estimation_status?: "estimated" | "not_applicable" | "not_declared";
  estimation_members?: string[] | null;
}) {
  if (value.estimation_status === "not_applicable")
    return "参数估计：不适用（固定规则）";
  if (value.estimation_status !== "estimated") return "参数估计：未提供";
  return `参数估计成员：${value.estimation_members?.length ?? "未提供"}`;
}

export function applicationDescription(members?: string[] | null) {
  return `应用对象：${members?.length ?? "未提供"}`;
}
