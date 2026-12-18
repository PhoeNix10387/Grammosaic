import { csvRows } from "./csvRows";

export type SamplingPlan = {
  scheme: string;
  target: string;
  design: {
    repeats: number;
    seed: number;
    replacement: boolean;
    shortfall: "fail" | "census" | "supplement";
    constraint?: string | null;
    max_attempts: number;
    allocation: {
      stratum: string[];
      population: number;
      requested: number;
      allocated: number;
      supplements: number;
      problem?: string | null;
    }[];
  };
  summary: {
    units: number;
    strata: number;
    attempts: number;
    estimated: number;
    accepted: number;
    not_estimable: number;
    rejected: number;
    without_sample: number;
    mandatory_in_proposal: number;
    zero_chance_in_proposal: number;
    never_in_accepted: number;
  };
  units: {
    unit: string;
    rows: number[];
    stratum: string[];
    proposal_status: "mandatory" | "excluded" | "variable" | "infeasible";
    proposal_inclusion: number | null;
    inclusion: number | null;
    accepted: number;
    selections: number;
  }[];
};

export type Draw = {
  state: "estimated" | "not_estimable" | "infeasible" | "rejected";
  index: number;
  scheme: string;
  label: string;
  estimate: number | null;
  reason: string;
  members: number[];
};

export function readResampling(
  text: string,
  memberText: string,
  designText?: string,
) {
  const [columns, ...records] = csvRows(text);
  const [fields, ...frame] = csvRows(memberText);
  const required = [
    "scheme",
    "draw",
    "estimate",
    "reason",
    "member_rows",
    "quantity",
  ];
  if (
    !records.length ||
    !columns ||
    required.some((key) => !columns.includes(key))
  )
    throw new Error("抽样表缺少轮次或必要的列。");
  if (!fields?.length) throw new Error("没有成员表表头。");
  function numeric(value: string) {
    if (!value.trim()) return null;
    const n = Number(value);
    if (!Number.isFinite(n)) throw new Error("估计值或参照值无法读取。");
    return n;
  }
  const quantity = records[0][columns.indexOf("quantity")];
  const valueAt = (row: string[], key: string) =>
    row[columns.indexOf(key)] ?? "";
  const baseline = numeric(valueAt(records[0], "baseline"));
  const neutral = numeric(valueAt(records[0], "neutral"));
  const identities = new Set<string>();
  const draws: Draw[] = records.map((record, index) => {
    const get = (key: string) => valueAt(record, key);
    if (
      !quantity ||
      get("quantity") !== quantity ||
      numeric(get("baseline")) !== baseline ||
      numeric(get("neutral")) !== neutral
    )
      throw new Error("同一张分布图需要一致的估计量和参照值。");
    const scheme = get("scheme"),
      label = get("draw");
    const id = JSON.stringify([scheme, label]);
    if (!scheme || !label || identities.has(id))
      throw new Error("每个方案内的轮次需要唯一标识。");
    identities.add(id);
    const members: unknown = JSON.parse(get("member_rows"));
    if (
      !Array.isArray(members) ||
      members.some((i) => !Number.isInteger(i) || i < 0 || i >= frame.length)
    )
      throw new Error("轮次中的行号无法对应到已保存的成员表。");
    const estimate = numeric(get("estimate")),
      reason = get("reason");
    if (estimate === null && !reason.trim())
      throw new Error("缺少估计的轮次需要说明原因。");
    const state =
      get("state") ||
      (estimate !== null
        ? "estimated"
        : members.length
          ? "not_estimable"
          : "infeasible");
    if (
      (state !== "estimated" &&
        state !== "not_estimable" &&
        state !== "infeasible" &&
        state !== "rejected") ||
      (state === "estimated") !== (estimate !== null)
    )
      throw new Error("抽样状态与本轮结果不一致。");
    const attempt = get("attempt");
    return {
      index,
      scheme,
      label: get("repeat")
        ? get("repeat") +
          (attempt && attempt !== "1" ? "（第 " + attempt + " 次尝试）" : "")
        : label,
      state,
      estimate,
      reason,
      members,
    };
  });
  const plans = new Map<string, SamplingPlan>();
  if (designText) {
    const { designs } = JSON.parse(designText) as { designs: SamplingPlan[] };
    for (const plan of designs) {
      const attempts = draws.filter((d) => d.scheme === plan.scheme);
      if (
        plans.has(plan.scheme) ||
        !plan.design.allocation ||
        plan.summary.attempts !== attempts.length ||
        plan.units.some(
          (u) =>
            !u.rows.length ||
            u.rows.some((i) => !Number.isInteger(i) || !frame[i]),
        )
      )
        throw new Error("抽样设计与所选轮次或原记录不对应。");
      plans.set(plan.scheme, plan);
    }
  }
  return { quantity, baseline, neutral, draws, fields, frame, plans };
}

export type SamplingResult = ReturnType<typeof readResampling>;

export const drawOutcome = {
  rejected: "未满足抽样条件",
  infeasible: "未取得样本",
  not_estimable: "已取样，无法估计",
  estimated: "得到估计",
} satisfies Record<Draw["state"], string>;

export function acceptedDraw(draw: Draw) {
  return draw.state === "estimated" || draw.state === "not_estimable";
}

/** One scale across designs, with the upper endpoint included in the last bin. */
export function samplingScale(draws: Pick<Draw, "estimate">[], references: (number | null)[]) {
  const values = references.filter((v): v is number => v !== null);
  let lo = values.length ? Math.min(...values) : Infinity;
  let hi = values.length ? Math.max(...values) : -Infinity;
  for (const draw of draws) {
    if (draw.estimate !== null) {
      lo = Math.min(lo, draw.estimate);
      hi = Math.max(hi, draw.estimate);
    }
  }
  if (!Number.isFinite(lo)) return null;
  if (lo === hi) {
    const pad = Math.abs(lo) * 0.05 || 0.5;
    lo -= pad;
    hi += pad;
  }
  const bins = 20;
  const position = (value: number) => (value - lo) / (hi - lo);
  return {
    lo,
    hi,
    bins,
    position,
    bin: (v: number) => Math.min(bins - 1, Math.floor(position(v) * bins)),
  };
}

export function inclusionCounts(draws: Draw[], frameSize: number) {
  const counts = new Array<number>(frameSize).fill(0);
  for (const draw of draws)
    for (const row of new Set(draw.members)) counts[row]++;
  return counts;
}
