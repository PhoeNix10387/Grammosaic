import {
  ScientificTable,
  ScientificValue,
  ScientificFields,
} from "./ScientificTable";
import { useState } from "react";
import type { AdditiveResultValue } from "../analysis/relationshipModel";
import { formatNumber } from "../../shared/formatNumber";
import { effectColor, plotColors } from "../../shared/scientificVisuals";

export function DecompositionResult({
  value,
  variable,
}: {
  value: AdditiveResultValue;
  variable: string;
}) {
  const result = value.family_decomposition;
  const [selection, setSelection] = useState("");
  if (!result || result.focal_variable_id !== variable) return null;
  const ids = [...new Set(result.contrasts.map((item) => item.contrast_id))];
  const selected = ids.includes(selection) ? selection : ids[0];
  const term = value.input.terms.find((item) => item.variable_id === variable);
  const label = (id: string) =>
    term && term.kind !== "continuous"
      ? (term.levels.find((level) => level.code_id === id)?.label ?? id)
      : id;
  const contrastLabel = (id: string) =>
    id === "increment"
      ? "共同原单位增量"
      : id.split("→").map(label).join(" → ");
  const rows = result.contrasts.filter((item) => item.contrast_id === selected);
  const low = Math.min(0, ...rows.map((item) => item.log_odds.q025));
  const high = Math.max(0, ...rows.map((item) => item.log_odds.q975));
  const x = (v: number) => 10 + ((v - low) / (high - low || 1)) * 280;
  const layer = (estimand: string) =>
    estimand === "within_family"
      ? value.input.specification.family_heterogeneity?.coefficient
        ? "语系内部 · 总体平均关系"
        : "语系内部"
      : estimand === "between_family"
        ? "语系之间"
        : "层间差 · 之间 − 内部";
  return (
    <section className="research-visual-card" aria-label="语系两层关系">
      <h3>语系之间与语系内部</h3>
      <label>
        关系对比{" "}
        <select
          aria-label="两层关系对比"
          value={selected}
          onChange={(event) => setSelection(event.target.value)}
        >
          {ids.map((id) => (
            <option key={id} value={id}>
              {contrastLabel(id)}
            </option>
          ))}
        </select>
      </label>
      <table>
        <thead>
          <tr>
            <th>估计对象</th>
            <th>log-odds · 中位数与 95% 等尾区间（0 对应 OR＝1）</th>
            <th>OR</th>
            <th>观察信息</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((item) => {
            const median = item.log_odds.median;
            const fill = effectColor(median);
            const stroke = median === 0 ? plotColors.axis : fill;
            return (
              <tr key={item.estimand}>
                <th>{layer(item.estimand)}</th>
                <td>
                  <svg
                    viewBox="0 0 300 24"
                    width="240"
                    role="img"
                    aria-label={`${layer(item.estimand)}区间`}
                  >
                    <line
                      x1={x(0)}
                      x2={x(0)}
                      y1="0"
                      y2="24"
                      stroke={plotColors.axis}
                      strokeDasharray="4 4"
                    />
                    <line
                      x1={x(item.log_odds.q025)}
                      x2={x(item.log_odds.q975)}
                      y1="12"
                      y2="12"
                      stroke={stroke}
                      strokeWidth="3"
                    />
                    <circle
                      cx={x(median)}
                      cy="12"
                      r="4"
                      fill={fill}
                      stroke={stroke}
                    />
                  </svg>
                  <br />
                  {formatNumber(item.log_odds.median)} [
                  {formatNumber(item.log_odds.q025)},{" "}
                  {formatNumber(item.log_odds.q975)}]
                  {item.original_delta != null && (
                    <small>
                      {" "}
                      · 增加 {formatNumber(item.original_delta)} {item.unit}
                    </small>
                  )}
                </td>
                <td>
                  {item.estimand === "between_minus_within" && (
                    <small>OR 之比 · </small>
                  )}
                  {formatNumber(item.odds_ratio.median)} [
                  {formatNumber(item.odds_ratio.q025)},{" "}
                  {formatNumber(item.odds_ratio.q975)}]
                </td>
                <td>
                  {item.identified_by_design
                    ? "完整固定设计可识别"
                    : item.has_focal_direction_support
                      ? "焦点层有支持，调整后不可识别"
                      : "焦点层观察支持不足"}
                  {item.information_reason && ` · ${item.information_reason}`}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p>{result.conditioning}</p>
      <details>
        <summary>全部类别对比、原始类别系数与支持</summary>
        <p>
          类别系数为零和表示；两层差使用同一联合抽样。单位组成替换不代表实际观察到完整替换，区间含零不表示无关联。
        </p>
        <table>
          <thead>
            <tr>
              <th>原类别／参数</th>
              <th>估计对象</th>
              <th>系数与 95% 等尾区间</th>
            </tr>
          </thead>
          <tbody>
            {value.parameters
              .filter((item) => item.variable_id === variable)
              .map((item) => (
                <tr key={item.parameter}>
                  <td>{item.code_id ? label(item.code_id) : item.parameter}</td>
                  <td>{layer(item.estimand)}</td>
                  <td>
                    {formatNumber(item.posterior.median)} [
                    {formatNumber(item.posterior.q025)},{" "}
                    {formatNumber(item.posterior.q975)}
                    ]
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
        <ScientificTable
          caption="全部两层对比"
          rows={result.contrasts}
          columns={[
            { label: "对比", value: (item) => contrastLabel(item.contrast_id) },
            { label: "估计对象", value: (item) => layer(item.estimand) },
            {
              label: "对数优势差后验",
              value: (item) => <ScientificValue value={item.log_odds} />,
            },
            {
              label: "优势比后验",
              value: (item) => <ScientificValue value={item.odds_ratio} />,
            },
            {
              label: "完整固定设计",
              value: (item) =>
                item.identified_by_design
                  ? "可识别"
                  : (item.information_reason ?? "不足"),
            },
            {
              label: "焦点层方向支持",
              value: (item) =>
                item.has_focal_direction_support ? "有" : "不足",
            },
          ]}
        />
        <p>原参照语言 {result.reference_language_keys.length} 种。</p>
        <ScientificFields
          rows={[
            ["语系内设计秩", result.support.within_rank],
            ["语系间设计秩", result.support.between_rank],
            ["语系内信息限制", result.support.within_information_reason],
            ["语系间信息限制", result.support.between_information_reason],
            ["逐语系观察支持", result.support.family_support],
          ]}
        />
      </details>
    </section>
  );
}
