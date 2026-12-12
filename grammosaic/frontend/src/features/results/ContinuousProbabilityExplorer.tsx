import {
  ScientificTable,
  ScientificValue,
  ScientificFields,
} from "./ScientificTable";
import { useEffect, useState } from "react";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import { Modal } from "../../shared/Modal";
import type { RelationshipResult } from "../../shared/api/relationships";
import { formatNumber } from "../../shared/formatNumber";
import {
  ProbabilityDifference,
  probabilityDifferenceExtent,
} from "./ProbabilityDifference";

type SavedValue = RelationshipResult["value"];
const percent = (value: number) => `${formatNumber(100 * value)}%`;

/** Draw only saved grid summaries, in their original X units. */
export function ContinuousProbabilityExplorer({
  value,
  variable,
  discussionReference,
}: {
  value: SavedValue;
  variable: string;
  discussionReference?: ResearchObjectReference | null;
}) {
  const [plot, setPlot] = useState<SVGSVGElement | null>(null);
  const [axisFontSize, setAxisFontSize] = useState(24);
  useEffect(() => {
    if (!plot || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width > 0)
        setAxisFontSize((12 * 600) / entry.contentRect.width);
    });
    observer.observe(plot);
    return () => observer.disconnect();
  }, [plot]);
  const [details, setDetails] = useState(false);
  const [estimand, setEstimand] = useState("within_family");
  const probability = value.category_probabilities;
  if (!probability || probability.status !== "complete" || !probability.result)
    return (
      <p className="result-explorer-note">
        此原结果未计算连续概率曲线与概率差。{probability?.reason} 原保存 OR
        仍可查看。
      </p>
    );
  const result = probability.result;
  if (
    result.input_id !== value.input.input_id ||
    result.result_id !== value.result_id
  )
    return <p role="alert">概率产物与本结果身份不一致，无法展示。</p>;
  const curves = result.continuous.filter(
    (item) => item.variable_id === variable,
  );
  const curve = curves.find((item) => item.estimand === estimand) ?? curves[0];
  const measurementName = value.input.measurements?.find(
    (measurement) => measurement.variable_id === variable,
  )?.name;
  const layerLabel =
    curve?.estimand === "within_family"
      ? "语系内部 · X 相对语系均值的偏离"
      : curve?.estimand === "between_family"
        ? "语系之间 · 语系平均 X"
        : "X";
  if (!curve)
    return (
      <p className="result-explorer-note">
        此项测量尚无已保存的概率曲线。
        {(result.unavailable ?? [])
          .filter((item) => item.variable_id === variable)
          .map((item, index) => (
            <span key={index}>
              {String(item.estimand)}：{String(item.reason)}
            </span>
          ))}
      </p>
    );
  const axisLeft = Math.max(100, axisFontSize * 3 + 16);
  const sameObservedBound = curve.observed_max === curve.observed_min;
  const x = (v: number) =>
    sameObservedBound
      ? (axisLeft + 540) / 2
      : axisLeft +
        ((540 - axisLeft) * (v - curve.observed_min)) /
          (curve.observed_max - curve.observed_min);
  const y = (v: number) => 220 - 180 * v;
  const line = curve.points
    .map((point) => `${x(point.value)},${y(point.posterior.median)}`)
    .join(" ");
  const band = [
    ...curve.points.map(
      (point) => `${x(point.value)},${y(point.posterior.q975)}`,
    ),
    ...[...curve.points]
      .reverse()
      .map((point) => `${x(point.value)},${y(point.posterior.q025)}`),
  ].join(" ");
  const support = curve.contrast_support;
  const supportGroups = support
    ? [
        ...Object.entries(support.by_family).map(([name, item]) => ({
          scope: "语系",
          name,
          ...item,
        })),
        ...Object.entries(support.by_society_area).map(([name, item]) => ({
          scope: "社会 Area",
          name,
          ...item,
        })),
      ]
    : [];
  return (
    <section
      aria-label="原保存连续概率与概率差"
      className="continuous-probabilities"
    >
      <div className="continuous-curve-plot">
        <div className="result-plot-heading">
          <div>
            <h3>
              {measurementName || variable} · {curve.estimand === "within_family"
                ? "语系内部的预测概率"
                : curve.estimand === "between_family" ? "语系之间的预测概率" : "预测概率"}
            </h3>
            <p>
              中位数 · 95% 等尾后验区间{" "}
              <button
                type="button"
                className="text-button probability-reading-action"
                aria-haspopup="dialog"
                onClick={() => setDetails(true)}
              >
                参照与数值
              </button>
            </p>
          </div>
        </div>
        {curves.length > 1 && (
          <select
            aria-label="概率估计对象"
            value={curve.estimand}
            onChange={(event) => setEstimand(event.target.value)}
          >
            {curves.map((item) => (
              <option key={item.estimand} value={item.estimand}>
                {item.estimand === "within_family" ? "语系内部" : "语系之间"}
              </option>
            ))}
          </select>
        )}
        {(curve.estimand === "within_family" ||
          curve.estimand === "between_family") && (
          <p>
            {curve.fixed_conditions}{" "}
            两层增量不同，不能按概率差大小判断关联强弱。
          </p>
        )}
        <svg
          ref={setPlot}
          style={{ fontSize: axisFontSize }}
          className="continuous-probability-chart"
          role="img"
          aria-label={`原单位连续概率曲线，观察范围 ${formatNumber(curve.observed_min)} 至 ${formatNumber(curve.observed_max)} ${curve.unit}；纵轴为事件概率 0% 至 100%`}
          viewBox="0 0 600 255"
        >
          {[0, 0.5, 1].map((tick) => (
            <g key={tick}>
              <line
                x1={axisLeft}
                x2="540"
                y1={y(tick)}
                y2={y(tick)}
                className="probability-axis"
              />
              <text x={axisLeft - 10} y={y(tick) + 4} textAnchor="end">
                {percent(tick)}
              </text>
            </g>
          ))}
          <polygon points={band} className="continuous-probability-band" />
          <polyline points={line} className="continuous-probability-line" />
          {curve.points.map((point) => (
            <circle
              key={point.value}
              cx={x(point.value)}
              cy={y(point.posterior.median)}
              r="3"
              className="continuous-grid-point"
            >
              <title>
                {formatNumber(point.value)} {curve.unit}：
                {percent(point.posterior.median)} [
                {percent(point.posterior.q025)}, {percent(point.posterior.q975)}
                ]
              </title>
            </circle>
          ))}
          {(curve.q25 === curve.q75
            ? [{ name: "Q25 = Q75", value: curve.q25 }]
            : [
                { name: "Q25", value: curve.q25 },
                { name: "Q75", value: curve.q75 },
              ]
          ).map((quantile) => (
            <g key={quantile.name}>
              <line
                x1={x(quantile.value)}
                x2={x(quantile.value)}
                y1="40"
                y2="220"
                className="probability-quantile-guide"
              />
              <text
                x={x(quantile.value)}
                y="25"
                textAnchor={
                  curve.q25 === curve.q75
                    ? "middle"
                    : quantile.name === "Q25"
                      ? "end"
                      : "start"
                }
              >
                {quantile.name}
              </text>
            </g>
          ))}
          {curve.q25 !== curve.q75 && (
            <path
              d={`M ${x(curve.q25)} 222 V 228 H ${x(curve.q75)} V 222`}
              className="continuous-quantile-span"
            />
          )}
          <text
            x={x(curve.observed_min)}
            y="242"
            textAnchor={sameObservedBound ? "middle" : "start"}
          >
            {formatNumber(curve.observed_min)}
          </text>
          {!sameObservedBound && (
            <text x="540" y="242" textAnchor="end">
              {formatNumber(curve.observed_max)}
            </text>
          )}
        </svg>
        <p className="continuous-probability-axis-caption">
          {layerLabel} · {curve.unit}
        </p>
      </div>
      <div className="continuous-difference-card">
        <h3>从较低到较高取值，概率相差多少？</h3>
        <ProbabilityDifference
          posterior={curve.q25 !== curve.q75 ? curve.difference : null}
          target={{
            label: "Q75",
            detail: `${formatNumber(curve.q75)} ${curve.unit}`,
          }}
          reference={{
            label: "Q25",
            detail: `${formatNumber(curve.q25)} ${curve.unit}`,
          }}
          extent={probabilityDifferenceExtent(
            curves.map((item) => item.difference),
          )}
          statusLabel="Q25 至 Q75 概率差"
          chartLabel="Q25 至 Q75 概率差"
          unavailable={`未提供 Q25 → Q75 概率差：${curve.difference_reason ?? "两端分位点相同，不产生对比。"}`}
        />
        {support && (
          <section
            className="continuous-observation-support"
            aria-label="Q25 与 Q75 的观察支持"
          >
            <p>
              整体观察范围 {formatNumber(support.total.observed_min)} 至{" "}
              {formatNumber(support.total.observed_max)} {curve.unit} ·{" "}
              {support.total.languages} 种语言 · {support.total.observations} {support.observation_unit === "language" ? "条语言观察" : "条社会贡献"} · 权重和 {formatNumber(support.total.weight_sum)}。
              {
                supportGroups.filter(
                  (item) => !item.q25_in_range || !item.q75_in_range,
                ).length
              }{" "}
              个分组至少一端在组内范围外。
            </p>
            <details>
              <summary>Q25 与 Q75 的观察支持</summary>
              <p>{support.note}</p>
              <ScientificTable
                caption="各组的端点与观察范围"
                rows={supportGroups}
                columns={[
                  {
                    label: "分组",
                    value: (item) => `${item.scope} · ${item.name}`,
                  },
                  { label: "语言数", value: (item) => item.languages },
                  { label: support.observation_unit === "language" ? "语言观察数" : "社会贡献数", value: (item) => item.observations },
                  { label: "权重和", value: (item) => item.weight_sum },
                  {
                    label: `观察范围（${curve.unit}）`,
                    value: (item) =>
                      `${formatNumber(item.observed_min)} 至 ${formatNumber(item.observed_max)}`,
                  },
                  {
                    label: "Q25",
                    value: (item) => (item.q25_in_range ? "范围内" : "范围外"),
                  },
                  {
                    label: "Q75",
                    value: (item) => (item.q75_in_range ? "范围内" : "范围外"),
                  },
                ]}
              />
            </details>
          </section>
        )}
      </div>
      {details && (
        <Modal
          discussionReference={discussionReference}
          layout="reading"
          title="连续概率条件与保存数值"
          close={() => setDetails(false)}
        >
          {(curve.estimand === "within_family" ||
            curve.estimand === "between_family") && (
            <p>
              {curve.fixed_conditions} 本曲线使用 {curve.reference_language_keys?.length} 种参照语言。
            </p>
          )}
          <p>
            {curve.estimand !== "within_family" && curve.estimand !== "between_family" && (
              <>各点都使用同一批 {value.input.sample.languages} 种语言。</>
            )}
            模型只改变横轴所示的量，保留各语言原有的其他条件。每种语言先得到一个概率，再对这些概率等权取平均。
          </p>
          <p>
            曲线连接原保存网格的后验中位数，阴影为逐点 95%
            等尾后验区间。整体观察范围内的取值也可能超出某些组的支持。区间表示估计不确定性。
          </p>
          <p>
            {curve.estimand === "overall" ? "语言等权贡献分布" : layerLabel}
            ：Q25 = {formatNumber(curve.q25)} {curve.unit}；Q75 ={" "}
            {formatNumber(curve.q75)} {curve.unit}
            。两者分别是第 25 和第 75 百分位数。图中比较这两个位置的预测概率，差值以百分点计。
          </p>
          <ScientificFields
            rows={[
              ["观察最小值", curve.observed_min],
              ["观察最大值", curve.observed_max],
              ["Q25→Q75 概率差后验", curve.difference],
              ["差异读数限制", curve.difference_reason],
            ]}
          />
          <ScientificTable
            caption="原保存网格与概率"
            rows={curve.points}
            columns={[
              { label: curve.unit, value: (item) => item.value },
              {
                label: "概率后验",
                value: (item) => <ScientificValue value={item.posterior} />,
              },
            ]}
          />
          {curve.support && (
            <ScientificFields
              rows={[
                ["语系内设计秩", curve.support.within_rank],
                ["语系间设计秩", curve.support.between_rank],
                ["逐语系观察支持", curve.support.family_support],
                ["信息限制", curve.support.reason],
              ]}
            />
          )}
        </Modal>
      )}
    </section>
  );
}
