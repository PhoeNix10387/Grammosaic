import type { components } from "../../shared/api/generated";
import { formatNumber } from "../../shared/formatNumber";

type S = components["schemas"];
export type SampleReading = S["SampleReading"];
export type Proportion = NonNullable<S["CommonSampleRead"]["metric"]>;

const rates = {
  row_proportion: { label: "行内占比", total: "row_total" },
  column_proportion: { label: "列内占比", total: "column_total" },
  joint_proportion: { label: "全表占比", total: "total" },
} as const satisfies Record<
  Proportion,
  { label: string; total: keyof S["SelectedCell"] }
>;

export function proportion(
  metric: SampleReading["metric"],
): Proportion | undefined {
  return metric && Object.hasOwn(rates, metric)
    ? (metric as Proportion)
    : undefined;
}

export function sampleTitle(
  reading?: SampleReading | null,
  fallback = "共同样本",
) {
  if (reading?.audit)
    return reading.audit.complement ? "样本核查的其余记录" : "样本核查选区";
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
        language_to_dialect: "语言对应方言",
        dialect_to_language: "方言对应语言",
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
