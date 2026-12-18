export function memberFile(name: string) {
  return name.endsWith(".draws.csv")
    ? name.slice(0, -".draws.csv".length) + ".members.csv"
    : null;
}

export function samplingTableTitle(
  name: string,
  files?: readonly { name: string }[] | null,
) {
  if (name.endsWith(".sampling.json")) return "抽样设计与入样机会";
  const members = memberFile(name);
  if (members && files?.some((item) => item.name === members))
    return "各轮抽样结果";
  if (
    name.endsWith(".members.csv") &&
    files?.some((item) => memberFile(item.name) === name)
  )
    return "抽样成员表";
  return undefined;
}

/** A pointer to one scheme may carry thousands of unit-level probabilities. */
export function samplingDesignText(
  file: string | null | undefined,
  value: unknown,
) {
  if (!file?.endsWith(".sampling.json") || typeof value !== "object" || !value)
    return;
  const p = value as Record<string, unknown>;
  if (
    typeof p.scheme !== "string" ||
    typeof p.target !== "string" ||
    !Array.isArray(p.units)
  )
    return;
  const d = p.design as Record<string, unknown> | undefined;
  const s = p.summary as Record<string, unknown> | undefined;
  if (
    !s ||
    !d ||
    ![
      s.units,
      s.strata,
      s.estimated,
      s.attempts,
      s.mandatory_in_proposal,
      s.zero_chance_in_proposal,
      s.never_in_accepted,
      d.repeats,
    ].every(Number.isInteger)
  )
    return;
  const mean =
    typeof s.mean_among_estimated === "number"
      ? "其中可估计的结果平均为 " +
        s.mean_among_estimated.toLocaleString("zh-CN", {
          maximumSignificantDigits: 5,
        }) +
        "。"
      : "";
  return [
    p.scheme,
    p.target,
    `从 ${s.units} 个对象、${s.strata} 组中${d.replacement ? "放回" : "不放回"}抽取。计划 ${d.repeats} 轮，实际尝试 ${s.attempts} 次，${s.estimated} 轮得到估计。${mean}`,
    `${d.constraint ? "额外筛选前，" : ""}${s.mandatory_in_proposal} 个对象每轮必选，${s.zero_chance_in_proposal} 个没有入样机会。实际取得的样本中，${s.never_in_accepted} 个对象从未出现。`,
  ].join("\n");
}
