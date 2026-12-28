import type { components } from "../../shared/api/generated";
import { formatNumber } from "../../shared/formatNumber";

type S = components["schemas"];
export type SampleReading = S["SampleReading"];
export type Proportion = NonNullable<S["CommonSampleRead"]["metric"]>;

export const contributionNames: Record<S["EstimatePosition"]["part"], string> =
  {
    compared: "两组比较",
    reference: "参照组分母",
    comparison: "比较组分母",
    reference_event: "参照组分子",
    comparison_event: "比较组分子",
    other_group: "其他组",
    removed: "退出的配对",
    reweighted: "重分后权重改变的配对",
  };

const rates = {
  row_proportion: { label: "行内占比", total: "row_total" },
  column_proportion: { label: "列内占比", total: "column_total" },
  joint_proportion: { label: "全表占比", total: "total" },
} as const satisfies Record<
  Proportion,
  { label: string; total: keyof S["SelectedCell"] }
>;

export function contributionWeight(weight: number, denominator?: unknown) {
  const parts = denominator == null ? Math.round(1 / weight) : Number(denominator);
  return Number.isInteger(parts) && parts > 1 && Math.abs(weight - 1 / parts) < Number.EPSILON
    ? "1/" + parts
    : formatNumber(weight);
}

export function proportion(
  metric: SampleReading["metric"],
): Proportion | undefined {
  return metric && Object.hasOwn(rates, metric)
    ? (metric as Proportion)
    : undefined;
}

export function locatedSampleTitle(
  sampleRef: string,
  reading?: SampleReading | null,
  fallback = "共同样本",
) {
  const title = sampleTitle(reading, fallback);
  if (!sampleRef.endsWith("/exact_glottocode")) return title;
  return reading ? "仅精确匹配　" + title : "精确匹配的" + title;
}

export function selectedCellTitle(sample: S["CommonSampleView"], reading: SampleReading) {
  const point = sample.selected_cell;
  if (!point || !reading.cell) return;
  const rate = denominators(point).find((r) => r.metric === reading.metric);
  const paired = sample.unit === "language_society_pair";
  const scope = sample.sample_ref.endsWith("/exact_glottocode")
    ? "仅精确匹配"
    : paired ? "全部已配对" : "";
  return [
    rate?.fraction,
    scope,
    sampleTitle(reading),
    point.row_label + " × " + point.column_label,
  ].filter(Boolean).join("　");
}

export function sampleTitle(
  reading?: SampleReading | null,
  fallback = "共同样本",
) {
  if (reading?.audit)
    return reading.audit.complement ? "样本核查的其余记录" : "样本核查选区";
  if (reading?.estimate) {
    const spec = reading.estimate;
    const rule = {
      members: "逐条计数",
      equal_language: "全样本语言等权",
      equal_language_within_group: "组内语言等权",
    }[reading.weighting];
    const details = [
      rule,
      spec.retain_parent_weights && "沿用原权重",
      spec.search && "查找 " + spec.search,
      spec.parent_index != null && `原表第 ${spec.parent_index + 1} 条`,
    ];
    return (
      contributionNames[spec.part] +
      "（" +
      details.filter(Boolean).join("，") +
      "）"
    );
  }
  const rate = proportion(reading?.metric);
  const name = reading?.cell
    ? rate
      ? rates[rate].label
      : "交叉表选格"
    : reading?.member_index != null
      ? `样本第 ${reading.member_index + 1} 条`
      : fallback;
  return (
    name + (reading?.weighting === "equal_language" ? "（每种语言等权）" : "")
  );
}

export function correspondence(reason: string) {
  return (
    (
      {
        exact_glottocode: "语言标识相同",
        language_to_dialect: "社会资料记方言，语言资料记所属语言",
        dialect_to_language: "社会资料记语言，语言资料记下属方言",
      } as Record<string, string>
    )[reason] ?? reason
  );
}

export function denominators(cell: S["SelectedCell"]) {
  const groups = {
    row_proportion: "行内　" + cell.row_label,
    column_proportion: "列内　" + cell.column_label,
    joint_proportion: "全部共同观察",
  };
  return (Object.keys(rates) as Proportion[]).map((metric) => {
    const { label, total } = rates[metric];
    const value = cell[metric];
    return {
      metric,
      label,
      total,
      group: groups[metric],
      fraction: formatNumber(cell.weight) + " / " + formatNumber(cell[total]),
      percent: value == null ? "无法计算" : (value * 100).toFixed(1) + "%",
      value,
    };
  });
}
