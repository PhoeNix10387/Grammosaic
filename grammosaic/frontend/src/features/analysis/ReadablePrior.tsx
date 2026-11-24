import { formatNumber } from "../../shared/formatNumber";
import type { ReactNode } from "react";

const number = (value: string | number) =>
  String(value).trim() === "" ? NaN : Number(value);
const fmt = (value: number) =>
  Number.isFinite(value) ? formatNumber(value) : "超出显示范围";
export function normalInterval(center: string | number, sd: string | number) {
  const m = number(center),
    s = number(sd);
  return Number.isFinite(m) && Number.isFinite(s) && s > 0
    ? ([m - 1.959963984540054 * s, m + 1.959963984540054 * s] as const)
    : null;
}
export function pcSigmaRate(
  sigma: string | number,
  probability: string | number,
) {
  const u = number(sigma),
    p = number(probability);
  return Number.isFinite(u) && u > 0 && p > 0 && p < 1
    ? -Math.log(p) / u
    : null;
}
function Curve({
  label,
  points,
  left,
  right,
}: {
  label: string;
  points: number[];
  left: string;
  right: string;
}) {
  const max = Math.max(...points);
  return (
    <figure style={{ margin: "8px 0", maxWidth: 360 }}>
      <svg
        viewBox="0 0 300 65"
        role="img"
        aria-label={label}
        style={{ width: "100%", height: 65 }}
      >
        <path
          d={`M 0 60 ${points.map((y, i) => `L ${(i * 300) / (points.length - 1)} ${60 - (y / max) * 54}`).join(" ")}`}
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
        />
        <path d="M 0 61 H 300" stroke="currentColor" opacity=".25" />
      </svg>
      <figcaption
        style={{
          display: "flex",
          justifyContent: "space-between",
          fontSize: ".8em",
        }}
      >
        <span>{left}</span>
        <span>{right}</span>
      </figcaption>
    </figure>
  );
}
export function PriorEditor({
  children,
  label = "精确设置",
}: {
  children: ReactNode;
  label?: string;
}) {
  return (
    <details>
      <summary>{label}</summary>
      <div className="relationship-fields">{children}</div>
    </details>
  );
}
export function NormalPriorPreview({
  center,
  sd,
  kind = "coefficient",
  increment,
}: {
  center: string | number;
  sd: string | number;
  kind?: "intercept" | "coefficient" | "pairwise";
  increment?: string;
}) {
  const interval = normalInterval(center, sd);
  if (!interval) return <p>填写有效的 Normal 均值与正标准差后显示先验范围。</p>;
  const [lo, hi] = interval;
  const logistic = (x: number) =>
    x >= 0 ? 1 / (1 + Math.exp(-x)) : Math.exp(x) / (1 + Math.exp(x));
  const description =
    kind === "intercept"
      ? `其余效应为零的参考条件下，基线概率的中央 95% 先验范围为 ${fmt(logistic(lo) * 100)}%–${fmt(logistic(hi) * 100)}%。这不是全样本事件率的先验。`
      : `${kind === "pairwise" ? "任意指定类别对" : increment || "X 增加一个共同尺度增量"}的 log-odds 变化中央 95% 先验范围为 ${fmt(lo)}–${fmt(hi)}，OR 为 ${fmt(Math.exp(lo))}–${fmt(Math.exp(hi))}。`;
  return (
    <div>
      <p>{description}</p>
      <Curve
        label={
          kind === "intercept"
            ? "共同截距的 Normal 先验密度（log-odds 轴）"
            : "关系变化的 Normal 先验密度（log-odds 轴）"
        }
        points={Array.from({ length: 81 }, (_, i) =>
          Math.exp(-0.5 * ((i - 40) / 10) ** 2),
        )}
        left={fmt(number(center) - 4 * number(sd))}
        right={fmt(number(center) + 4 * number(sd))}
      />
      {kind === "pairwise" && (
        <small>
          这是零和联合先验下的两两差异幅度；各类别效应不是独立先验。
        </small>
      )}
    </div>
  );
}
export function PcSigmaPriorPreview({
  sigma,
  probability,
  subject = "效应",
}: {
  sigma: string | number;
  probability: string | number;
  subject?: string;
}) {
  const rate = pcSigmaRate(sigma, probability);
  if (rate === null)
    return <p>填写正标准差阈值与 0–1 之间的尾概率后显示 PC 先验。</p>;
  return (
    <div>
      <p>
        {subject}的标准差超过 {formatNumber(number(sigma))} log-odds
        的先验概率为 {fmt(number(probability) * 100)}%；PC 先验向零收缩。
      </p>
      <Curve
        label={`${subject}标准差的 PC 先验密度`}
        points={Array.from({ length: 81 }, (_, i) => Math.exp((-i / 80) * 5))}
        left="SD = 0"
        right={`SD = ${fmt(5 / rate)}`}
      />
      <small>这里约束的是标准差，不是单个效应的区间。</small>
    </div>
  );
}
export function SpdeRangePriorPreview({
  rangeKm,
  probability,
}: {
  rangeKm: string | number;
  probability: string | number;
}) {
  const r = number(rangeKm),
    p = number(probability);
  if (!Number.isFinite(r) || r <= 0 || !(p > 0 && p < 1))
    return <p>填写正距离与 0–1 之间的尾概率后显示空间范围先验。</p>;
  const lambda = -r * Math.log(p),
    end = lambda * 5;
  return (
    <div>
      <p>
        空间相关的名义范围小于 {formatNumber(r)} km 的先验概率为 {fmt(p * 100)}
        %。范围描述相关延伸距离，不是硬性距离边界。
      </p>
      <Curve
        label="SPDE 名义范围的 PC 先验密度（km 轴）"
        points={Array.from({ length: 81 }, (_, i) => {
          const x = (end * i) / 80;
          return x === 0 ? 0 : (lambda / x ** 2) * Math.exp(-lambda / x);
        })}
        left="0 km"
        right={`${fmt(end)} km`}
      />
    </div>
  );
}
