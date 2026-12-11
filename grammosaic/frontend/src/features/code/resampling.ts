import { csvRows } from "./CodeArtifactPreview";

export type Draw = {
  index: number;
  scheme: string;
  label: string;
  estimate: number | null;
  reason: string;
  members: number[];
};

export function readResampling(text: string, memberText: string) {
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
  if (!fields?.includes("glottocode"))
    throw new Error("成员表缺少语言标识列 glottocode。");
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
    return { index, scheme, label, estimate, reason, members };
  });
  return { quantity, baseline, neutral, draws, fields, frame };
}

export type SamplingResult = ReturnType<typeof readResampling>;

/** One scale across designs, with the upper endpoint included in the last bin. */
export function samplingScale(draws: Draw[], references: (number | null)[]) {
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
