import type { CSSProperties } from "react";
import type { components } from "../../shared/api/generated";
import { formatNumber } from "../../shared/formatNumber";
import { effectColor, effectColors } from "../../shared/scientificVisuals";

type Distribution = components["schemas"]["PredictiveDistribution"];
type Check = components["schemas"]["PredictiveCheck"];

const supportLabels: Record<string, string> = {
  lower: "区间下界",
  upper: "区间上界",
  transform: "X变换",
  unit: "X原单位",
  denominator: "原贡献权重和",
  denominator_a: "类别A贡献权重和",
  denominator_b: "类别B贡献权重和",
  language_count: "不同语言数",
  contribution_count: "社会贡献记录数",
  group_count: "组数",
  single_language_group_count: "单语言组数",
  single_language_group_fraction: "单语言组比例",
  area_source: "社会Area来源",
  pair_count: "不同语言配对数（非独立样本量）",
  pair_weight_sum: "配对权重和",
  distance_unit: "距离单位",
  missing_pair_weight: "遗漏配对权重",
  eligible_language_count: "可用语言数",
  excluded_language_count: "未纳入距离检查的语言数",
  borrowed_language_count: "借用谱系参考的语言数",
  grafted_language_count: "使用补充枝的语言数",
  coordinate_source: "社会坐标来源",
};
export function predictiveCheckLabel(check: Check) {
  if (check.kind === "group_dispersion")
    return `${check.check_id.endsWith(":family") ? "语系" : "社会Area"}组间率加权离散程度`;
  if (
    [
      "continuous_bin",
      "phylogenetic_disagreement",
      "spatial_disagreement",
    ].includes(check.kind)
  ) {
    const title =
      check.kind === "continuous_bin"
        ? `${check.variable_id ?? "X"} 观察范围事件率`
        : check.kind === "phylogenetic_disagreement"
          ? "模型谱系距离：响应不一致率"
          : "社会位置距离：响应不一致率";
    const support = check.support;
    return typeof support?.lower === "number" &&
      typeof support?.upper === "number"
      ? `${title} · ${formatNumber(support.lower)}–${formatNumber(support.upper)} ${support.distance_unit ?? support.unit ?? ""}`
      : title;
  }
  return check.label;
}

export const predictiveValue = (value: number, unit: string) =>
  unit === "weighted_rate_variance"
    ? formatNumber(value)
    : `${formatNumber(value * 100)}${unit === "rate_difference" ? " 百分点" : "%"}`;

export function PredictiveLegend({
  band50 = false,
  band95 = false,
  has50 = true,
}: {
  band50?: boolean;
  band95?: boolean;
  has50?: boolean;
}) {
  return (
    <ul className="predictive-legend" aria-label="预测检查图例">
      <li>
        <i className="predictive-key-observed" aria-hidden="true" />
        观察
      </li>
      <li>
        <i className="predictive-key-median" aria-hidden="true" />
        复制中位数
      </li>
      {has50 && (
        <li>
          <i
            className={
              band50 ? "predictive-key-band50" : "predictive-key-interval50"
            }
            aria-hidden="true"
          />
          50%预测区间
        </li>
      )}
      <li>
        <i
          className={
            band95 ? "predictive-key-band95" : "predictive-key-interval95"
          }
          aria-hidden="true"
        />
        95%预测区间
      </li>
    </ul>
  );
}

/** Only geometry and unit conversion; all statistics and intervals come from the saved result. */
export function PredictiveInterval({
  distribution: d,
  unit = "event_fraction",
  label,
  sharedAxis = false,
}: {
  distribution: Distribution;
  unit?: string;
  label: string;
  sharedAxis?: boolean;
}) {
  const low = unit === "rate_difference" ? -1 : 0;
  const high =
    unit === "weighted_rate_variance"
      ? Math.max(d.interval[1], d.observed ?? 0, 0.01)
      : 1;
  const position = (x: number) => `${(100 * (x - low)) / (high - low)}%`;
  const interval = (bounds: [number, number], className: string) => (
    <span
      className={className}
      style={{
        left: position(bounds[0]),
        width: `${(100 * (bounds[1] - bounds[0])) / (high - low)}%`,
      }}
    />
  );
  return (
    <span className={sharedAxis ? undefined : "predictive-saved-interval"}>
      <span
        className="predictive-group-plot"
        role="img"
        aria-label={`${label}：观察${d.observed == null ? "未提供" : predictiveValue(d.observed, unit)}；预测中位数 ${predictiveValue(d.median, unit)}；95%预测区间 ${d.interval.map((v) => predictiveValue(v, unit)).join(" 至 ")}${d.interval50 ? `；50%预测区间 ${d.interval50.map((v) => predictiveValue(v, unit)).join(" 至 ")}` : "；50%区间未保存"}`}
      >
        {[0, 50, 100].map((x) => (
          <span key={x} className="predictive-grid" style={{ left: `${x}%` }} />
        ))}
        {interval(d.interval, "predictive-interval")}
        {d.interval50 &&
          interval(d.interval50, "predictive-interval predictive-interval50")}
        <span
          className="predictive-median"
          style={{ left: position(d.median) }}
        />
        {d.observed != null && (
          <span
            className="predictive-observed"
            style={{ left: position(d.observed) }}
          />
        )}
      </span>
      {!sharedAxis && (
        <span className="predictive-axis">
          {[low, (low + high) / 2, high].map((v) => (
            <span key={v}>{predictiveValue(v, unit)}</span>
          ))}
        </span>
      )}
    </span>
  );
}

export function PredictiveCheckDetail({ check }: { check: Check }) {
  return (
    <section
      className="prediction-group"
      aria-label={predictiveCheckLabel(check)}
    >
      <h4>{predictiveCheckLabel(check)}</h4>
      {check.status === "unavailable" || !check.statistic ? (
        <div>
          <p role="status">
            不可用：{check.unavailable_reason ?? "未保存此项统计"}
          </p>
          <dl>
            {Object.entries(check.support ?? {})
              .filter(([key]) => !!supportLabels[key])
              .map(([key, value]) => (
                <div key={key}>
                  <dt>{supportLabels[key]}</dt>
                  <dd>
                    {typeof value === "number"
                      ? formatNumber(value)
                      : String(value)}
                  </dd>
                </div>
              ))}
          </dl>
        </div>
      ) : (
        <>
          <PredictiveInterval
            distribution={check.statistic}
            unit={check.unit}
            label={predictiveCheckLabel(check)}
          />
          <PredictiveLegend has50={!!check.statistic.interval50} />
          <p className="prediction-key">
            {check.statistic.draws.length} 次复制 · 等尾预测区间
          </p>
          {check.unit === "weighted_rate_variance" && (
            <p className="prediction-key">
              单位：事件率平方；以组贡献权重加权，不是解释方差份额。单语言组保留。
            </p>
          )}
          <dl className="predictive-readout">
            <div>
              <dt>观察{check.kind === "category_contrast" ? "率差" : "值"}</dt>
              <dd>
                {check.statistic.observed == null
                  ? "未提供"
                  : predictiveValue(check.statistic.observed, check.unit)}
              </dd>
            </div>
            <div>
              <dt>复制中位数</dt>
              <dd>{predictiveValue(check.statistic.median, check.unit)}</dd>
            </div>
            <div>
              <dt>95%预测区间</dt>
              <dd>
                {check.statistic.interval
                  .map((v) => predictiveValue(v, check.unit))
                  .join(" 至 ")}
              </dd>
            </div>
            {check.statistic.interval50 && (
              <div>
                <dt>50%预测区间</dt>
                <dd>
                  {check.statistic.interval50
                    .map((v) => predictiveValue(v, check.unit))
                    .join(" 至 ")}
                </dd>
              </div>
            )}
          </dl>
          <details>
            <summary>原统计、支持与定义</summary>
            <p>{check.definition}</p>
            <dl>
              {Object.entries(check.support ?? {})
                .filter(([key]) => !!supportLabels[key])
                .map(([key, value]) => (
                  <div key={key}>
                    <dt>{supportLabels[key]}</dt>
                    <dd>
                      {typeof value === "object"
                        ? JSON.stringify(value)
                        : typeof value === "number"
                          ? formatNumber(value)
                          : String(value)}
                    </dd>
                  </div>
                ))}
            </dl>
            <p>
              包含等号的预测尾比例：≤观察{" "}
              {check.statistic.fraction_at_or_below_observed == null
                ? "未提供"
                : formatNumber(check.statistic.fraction_at_or_below_observed)}
              ；≥观察{" "}
              {check.statistic.fraction_at_or_above_observed == null
                ? "未提供"
                : formatNumber(check.statistic.fraction_at_or_above_observed)}
              。这是逐项描述性范围，不是参数区间、同时区间或校准 p 值。
            </p>
          </details>
        </>
      )}
    </section>
  );
}

export function PredictiveCheckList({
  checks,
  selected,
  onSelect,
}: {
  checks: Check[];
  selected?: string;
  onSelect: (check: Check) => void;
}) {
  const contrast = checks.filter((c) => c.kind === "category_contrast");
  const categories = [
    ...new Map(
      contrast.flatMap((c): [number, string][] => [
        [
          Number(c.support?.category_a_index),
          String(c.support?.category_a_label),
        ],
        [
          Number(c.support?.category_b_index),
          String(c.support?.category_b_label),
        ],
      ]),
    ).entries(),
  ].sort(([a], [b]) => a - b);
  // The stored comparison is A − B. Put A in the column and B in the row
  // so the matrix reads column − row and the saved check stays intact.
  const cells = new Map(
    contrast.map((c) => [
      `${c.support?.category_b_index}:${c.support?.category_a_index}`,
      c,
    ]),
  );
  const colorMaximum = Math.max(
    0,
    ...contrast.map((c) =>
      typeof c.support?.observed_minus_median === "number"
        ? Math.abs(c.support.observed_minus_median)
        : 0,
    ),
  );
  return (
    <>
      {contrast.length > 0 && (
        <div className="predictive-contrast-key">
          <p>
            按实际分组比较类别事件率。每格用观察率差减去模拟率差的中位数；
            正值表示观察率差更高，负值表示更低。
          </p>
          {colorMaximum > 0 && (
            <div
              className="predictive-contrast-scale"
              role="group"
              aria-label="冷色负偏离，暖色正偏离"
            >
              <span
                className="predictive-contrast-gradient"
                aria-hidden="true"
              />
              <span>{predictiveValue(-colorMaximum, "rate_difference")}</span>
              <span>0</span>
              <span>+{predictiveValue(colorMaximum, "rate_difference")}</span>
            </div>
          )}
        </div>
      )}
      {contrast.length > 0 ? (
        <div
          className="prediction-table"
          role="region"
          tabIndex={0}
          aria-label="浏览完整类别预测偏离矩阵"
        >
          <table
            className="predictive-contrast-matrix"
            style={
              { "--contrast-category-count": categories.length } as CSSProperties
            }
          >
            <caption>列类别 − 行类别 · 观察率差减模拟中位数（百分点）</caption>
            <thead>
              <tr>
                <th scope="col">行参照／列比较</th>
                {categories.map(([index, name]) => (
                  <th scope="col" key={index}>
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {categories.map(([i, name]) => (
                <tr key={i}>
                  <th scope="row">{name}</th>
                  {categories.map(([j]) => {
                    const c = cells.get(`${i}:${j}`);
                    if (!c) return <td key={j}>—</td>;
                    const deviation = c.support?.observed_minus_median;
                    return (
                      <td key={j}>
                        <button
                          type="button"
                          aria-label={predictiveCheckLabel(c)}
                          aria-pressed={selected === c.check_id}
                          style={
                            typeof deviation === "number"
                              ? {
                                  background:
                                    deviation === 0
                                      ? effectColors.zero
                                      : `color-mix(in srgb, ${effectColor(deviation)} ${100 * Math.abs(deviation) / colorMaximum}%, ${effectColors.zero})`,
                                }
                              : undefined
                          }
                          onClick={() => onSelect(c)}
                        >
                          {typeof deviation === "number"
                            ? predictiveValue(deviation, "rate_difference")
                            : "不可用"}
                        </button>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="predictive-check-list">
          {checks.map((check) => (
            <button
              key={check.check_id}
              type="button"
              aria-pressed={selected === check.check_id}
              onClick={() => onSelect(check)}
            >
              <span>{predictiveCheckLabel(check)}</span>
              <small>
                {check.status === "unavailable"
                  ? "不可用"
                  : check.statistic?.observed == null
                    ? "无观察值"
                    : predictiveValue(check.statistic.observed, check.unit)}
              </small>
            </button>
          ))}
        </div>
      )}
      {!checks.length && <p>此读法尚未保存统计检查。</p>}
    </>
  );
}

/** Ordered saved bin summaries; x positions follow saved bin order, never re-bin or combine data. */
export function PredictiveCurve({
  checks,
  selected,
  onSelect,
}: {
  checks: Check[];
  selected?: string;
  onSelect: (check: Check) => void;
}) {
  const available = checks.filter(
    (c) => c.status === "available" && c.statistic,
  );
  if (!available.length) return null;
  const band95 = available.length > 1;
  const band50 = band95 && available.every((c) => c.statistic!.interval50);
  const width = 640,
    height = 220;
  const x = (index: number) =>
    available.length === 1
      ? width / 2
      : 65 + (index * 510) / (available.length - 1);
  const y = (value: number) => 180 - value * 160;
  return (
    <div className="predictive-curve">
      <h4>{predictiveCheckLabel(available[0]).split(" · ")[0]}</h4>
      <p className="prediction-key">
        {available[0].kind === "continuous_bin"
          ? "事件率；X原单位 " +
            String(available[0].support?.unit ?? "见区间详情")
          : "响应不一致率；距离单位 " +
            String(available[0].support?.distance_unit ?? "见区间详情")}
      </p>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        role="group"
          aria-label={`${predictiveCheckLabel(available[0]).split(" · ")[0]}：沿保存区间的观察、复制中位数和预测区间`}
      >
        {[0, 0.5, 1].map((v) => (
          <g key={v}>
            <line
              x1="40"
              x2="600"
              y1={y(v)}
              y2={y(v)}
              className="predictive-curve-grid"
            />
            <text x="4" y={y(v)}>
              {formatNumber(v * 100)}%
            </text>
          </g>
        ))}
        {band95 && (
          <polygon
            className="predictive-band95"
            points={[
              ...available.map(
                (c, i) => `${x(i)},${y(c.statistic!.interval[1])}`,
              ),
              ...available
                .map((c, i) => `${x(i)},${y(c.statistic!.interval[0])}`)
                .reverse(),
            ].join(" ")}
          />
        )}
        {band50 && (
          <polygon
            className="predictive-band50"
            points={[
              ...available.map(
                (c, i) => `${x(i)},${y(c.statistic!.interval50![1])}`,
              ),
              ...available
                .map((c, i) => `${x(i)},${y(c.statistic!.interval50![0])}`)
                .reverse(),
            ].join(" ")}
          />
        )}
        <polyline
          fill="none"
          stroke="var(--ppc-replicated)"
          strokeDasharray="5 4"
          strokeWidth="1.75"
          points={available
            .map((c, i) => `${x(i)},${y(c.statistic!.median)}`)
            .join(" ")}
        />
        <path
          fill="none"
          stroke="var(--ppc-observed)"
          strokeWidth="2"
          d={available
            .map((c, i) => {
              const observation = c.statistic!.observed;
              if (observation == null) return "";
              const command =
                available[i - 1]?.statistic?.observed == null ? "M" : "L";
              return `${command}${x(i)},${y(observation)}`;
            })
            .join(" ")}
        />
        {available.map((c, i) => (
          <g
            key={c.check_id}
            role="button"
            tabIndex={0}
            aria-label={`查看 ${predictiveCheckLabel(c)}`}
            aria-pressed={selected === c.check_id}
            onClick={() => onSelect(c)}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                onSelect(c);
              }
            }}
          >
            <title>{predictiveCheckLabel(c)}</title>
            <rect
              className="predictive-curve-hit"
              x={x(i) - 15}
              y="12"
              width="30"
              height="203"
            />
            <line
              x1={x(i)}
              x2={x(i)}
              y1={y(c.statistic!.interval[0])}
              y2={y(c.statistic!.interval[1])}
              stroke="var(--ppc-replicated)"
              strokeWidth="2"
            />
            {c.statistic!.interval50 && (
              <line
                x1={x(i)}
                x2={x(i)}
                y1={y(c.statistic!.interval50[0])}
                y2={y(c.statistic!.interval50[1])}
                stroke="var(--ppc-replicated)"
                strokeWidth="6"
              />
            )}
            <circle
              cx={x(i)}
              cy={y(c.statistic!.median)}
              r="4"
              fill="var(--ppc-replicated)"
            />
            {c.statistic!.observed != null && (
              <path
                d="M0 -5 L5 0 L0 5 L-5 0 Z"
                transform={`translate(${x(i)},${y(c.statistic!.observed)})`}
                className="predictive-curve-observed"
              />
            )}
            <rect
              className="predictive-curve-selection"
              x={x(i) - 15}
              y="190"
              width="30"
              height="22"
              rx="4"
            />
            <text x={x(i)} y="205" textAnchor="middle" aria-hidden="true">
              {i + 1}
            </text>
          </g>
        ))}
      </svg>
      <PredictiveLegend
        band50={band50}
        band95={band95}
        has50={available.some((c) => !!c.statistic!.interval50)}
      />
      <p className="prediction-key">
        横轴按保存的可用区间等距编号。选中区间可查看实际边界、单位与支持。
      </p>
    </div>
  );
}
