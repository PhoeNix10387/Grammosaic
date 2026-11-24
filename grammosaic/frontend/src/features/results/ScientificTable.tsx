import type { ReactNode } from "react";
import { formatNumber, formatNumericText } from "../../shared/formatNumber";

export function ScientificTable<T>({
  rows,
  columns,
  caption,
}: {
  rows: T[];
  columns: { label: string; value: (row: T, index: number) => ReactNode }[];
  caption?: string;
}) {
  return (
    <div className="result-diagnostic-table">
      <table>
        {caption && <caption>{caption}</caption>}
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column.label}>{column.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index}>
              {columns.map((column) => {
                const value = column.value(row, index);
                return (
                  <td key={column.label}>
                    {typeof value === "number" ? formatNumber(value) : value}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ScientificFields({ rows }: { rows: [string, unknown][] }) {
  return (
    <dl>
      {rows
        .filter(([, value]) => value !== undefined)
        .map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>
              <ScientificValue value={value} />
            </dd>
          </div>
        ))}
    </dl>
  );
}

const object = (value: unknown): value is Record<string, unknown> =>
  !!value && typeof value === "object" && !Array.isArray(value);
// The source endpoints return a scalar, saved array, or a small scientific object.
// Only these domain fields are readable; artifact pointers and execution bindings
// are deliberately not a second field browser.
const fields: [string, string][] = [
  ["looic", "LOOIC"],
  ["elpd_loo", "ELPD_LOO"],
  ["p_loo", "有效参数数"],
  ["pareto_k", "Pareto k"],
  ["observations", "观察数"],
  ["pointwise", "逐语言读数"],
  ["points", "原保存点"],
  ["se", "标准误"],
  ["sd_multiplier", "标准差倍数"],
  ["text", "原定义文字"],
  ["family_root", "语系"],
  ["within_rank", "语系内设计秩"],
  ["between_rank", "语系间设计秩"],
  ["code", "原类别码"],
  ["code_id", "原类别码"],
  ["name", "名称"],
  ["label", "类别"],
  ["definition", "定义"],
  ["description", "说明"],
  ["value", "观察值"],
  ["raw_value", "原取值"],
  ["observed", "原观察"],
  ["y", "事件编码"],
  ["language_name", "语言"],
  ["society_name", "社会"],
  ["glottocode", "Glottocode"],
  ["family", "语系"],
  ["area", "地区"],
  ["unit", "单位"],
  ["status", "可用状态"],
  ["reason", "原因"],
  ["mean", "均值"],
  ["sd", "标准差"],
  ["median", "中位数"],
  ["q025", "2.5% 分位数"],
  ["q975", "97.5% 分位数"],
  ["min", "最小值"],
  ["max", "最大值"],
  ["q25", "Q25"],
  ["q75", "Q75"],
  ["n", "数量"],
  ["count", "数量"],
  ["languages", "语言数"],
  ["contributions", "贡献数"],
  ["weight", "原权重"],
  ["weight_sum", "权重和"],
  ["n_societies", "配对社会数"],
  ["societies", "社会数"],
  ["included", "已纳入"],
  ["probability", "概率"],
  ["estimate", "估计值"],
  ["sigma", "标准差阈值"],
  ["range_km", "范围阈值（km）"],
  ["range_probability", "范围下侧概率"],
  ["sigma_probability", "标准差超越概率"],
  ["mesh_globe", "全球网格参数"],
  ["reference", "参考值"],
  ["amount", "增量"],
  ["original_unit", "原单位"],
  ["original_delta", "原单位增量"],
  ["pairwise_log_odds_sd", "两两对数优势差先验标准差"],
  ["marginal_sd", "边际标准差"],
  ["dimension", "维数"],
  ["interval_probability", "区间概率"],
  ["tail_probability", "描述性尾部比例"],
  ["lower_tail_probability", "下侧尾部比例"],
  ["upper_tail_probability", "上侧尾部比例"],
  ["seed", "随机种子"],
  ["draws", "保存抽样"],
  ["interval", "区间"],
  ["posterior", "后验"],
];
export function ScientificValue({ value }: { value: unknown }): ReactNode {
  if (value == null) return "未提供";
  if (typeof value === "boolean") return value ? "是" : "否";
  if (typeof value === "number") return formatNumber(value);
  if (typeof value === "string") return value;
  if (Array.isArray(value)) {
    if (!value.length) return "无";
    return (
      <ScientificTable
        rows={value}
        columns={[
          { label: "序号", value: (_, i) => i + 1 },
          {
            label: "保存值",
            value: (item) => <ScientificValue value={item} />,
          },
        ]}
      />
    );
  }
  if (
    object(value) &&
    typeof value.median === "number" &&
    typeof value.q025 === "number" &&
    typeof value.q975 === "number"
  ) {
    return (
      <span>
        {formatNumber(value.median)} [{formatNumber(value.q025)},{" "}
        {formatNumber(value.q975)}]
        {typeof value.mean === "number"
          ? ` · 均值 ${formatNumber(value.mean)}`
          : ""}
        {typeof value.sd === "number"
          ? ` · 标准差 ${formatNumber(value.sd)}`
          : ""}
      </span>
    );
  }
  if (object(value)) {
    const rows: [string, unknown][] = fields
      .filter(([key]) => value[key] !== undefined)
      .map(([key, label]) => [
        label,
        key === "value" &&
        typeof value.numeric_value === "number" &&
        typeof value.value === "string"
          ? formatNumericText(value.value)
          : value[key],
      ]);
    if (rows.length) return <ScientificFields rows={rows} />;
  }
  return (
    <span role="status">
      此定位未提供可读科学字段，请查看对应的原输入或结果图表。
    </span>
  );
}
