import type { NativeView } from "../../shared/api/code";
import { formatPoints } from "../../shared/formatNumber";

type Table = { columns: string[]; rows: string[][] };
export type Spec = NonNullable<NativeView["chart"]["contributions"]>;
export type Reading = NonNullable<NativeView["contribution_readings"]>[number];
export type Member = {
  group: string;
  name: string;
  key: string;
  stratum: string;
  partners: string;
  category: string;
  weight: number;
  share: number;
  row: number;
};

export function contributions(spec: Spec, reading: Reading, table: Table) {
  const at = (column?: string | null) =>
    column ? table.columns.indexOf(column) : -1;
  const key = at(spec.key),
    label = at(spec.label),
    partners = at(spec.partners);
  const weight = at(spec.weight),
    category = at(spec.category),
    stratum = at(spec.stratum);
  return reading.groups.map((group) => {
    const members: Member[] = group.row_indices.map((row) => {
      const cells = table.rows[row];
      const amount = weight === -1 ? 1 : Number(cells[weight]);
      return {
        row,
        group: group.group,
        key: cells[key],
        name: cells[label] || cells[key],
        partners: cells[partners] ?? "",
        category: cells[category],
        weight: amount,
        share: amount / group.weight_sum,
        stratum: spec.stratum ? cells[stratum] || "未分组" : "全部",
      };
    });
    return { ...group, members, label: spec.groups[group.group] };
  });
}

export function tiles(members: Member[], pixels: number, target: string) {
  const sorted = [...members].sort(
    (a, b) =>
      Number(b.category === target) - Number(a.category === target) ||
      a.category.localeCompare(b.category) ||
      b.share - a.share ||
      a.row - b.row,
  );
  const blocks: { members: Member[]; share: number }[] = [];
  for (const m of sorted) {
    const prev = blocks.at(-1);
    if (
      m.share * pixels < 4 &&
      prev &&
      prev.members[0].category === m.category &&
      prev.members[0].weight === m.weight
    ) {
      prev.members.push(m);
      prev.share += m.share;
    } else blocks.push({ members: [m], share: m.share });
  }
  return blocks;
}

export const percent = (fraction: number) =>
  (fraction && fraction < 0.0001
    ? Number((fraction * 100).toPrecision(3))
    : fraction < 1 && fraction > 0.99995
      ? ">99.99"
      : Number((fraction * 100).toFixed(2))) + "%";

export function fractionText(fraction: number) {
  const divisor = Math.round(1 / fraction);
  return divisor > 1 &&
    Number.isSafeInteger(divisor) &&
    Math.abs(fraction * divisor - 1) < 1e-9
    ? "1/" + divisor
    : "";
}

export function compareContributions(prior: Member[], next: Member[]) {
  const key = (m: Member) => JSON.stringify([m.group, m.key]);
  const previous = new Map(prior.map((m) => [key(m), m]));
  const retained = next.filter((m) => previous.has(key(m)));
  const before = new Set(prior.map((m) => m.key)),
    after = new Set(next.map((m) => m.key));
  const lost = [...before].filter((k) => !after.has(k)).length;
  const added = [...after].filter((k) => !before.has(k)).length;
  const changed = retained.filter(
    (m) => Math.abs(previous.get(key(m))!.share - m.share) > 1e-12,
  ).length;
  const recoded = retained.filter(
    (m) => previous.get(key(m))!.category !== m.category,
  ).length;
  const same = prior.length === next.length && next.length === retained.length;
  return [
    lost || added
      ? [
          lost && "少了 " + lost + " 种语言",
          added && "增加 " + added + " 种语言",
        ]
          .filter(Boolean)
          .join("，")
      : "仍是这 " + after.size + " 种语言",
    !same && !lost && !added && "组内成员有变化",
    changed > 0 &&
      (changed === retained.length
        ? "组内权重重新分配"
        : "保留的成员中有 " + changed + " 项权重改变"),
    recoded > 0 && recoded + " 项分类改变",
    same && !changed && !recoded && "组内成员、类别与权重相同",
  ]
    .filter(Boolean)
    .join("，");
}

export function headline(reading: Reading, spec: Spec) {
  const [a, b] = reading.groups;
  if (!b)
    return spec.groups[a.group] + "中占 " + formatPoints(a.rate * 100) + "%";
  const diff = (a.rate - b.rate) * 100;
  return diff
    ? spec.groups[a.group] +
        "比" +
        spec.groups[b.group] +
        (diff > 0 ? "高 " : "低 ") +
        formatPoints(Math.abs(diff)) +
        " 个百分点"
    : "两组占比相同";
}
