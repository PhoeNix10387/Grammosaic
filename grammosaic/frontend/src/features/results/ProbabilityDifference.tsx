import type { ReactNode } from "react";
import { formatNumber } from "../../shared/formatNumber";
import { effectColor, plotColors } from "../../shared/scientificVisuals";

type DifferencePosterior = { median: number; q025: number; q975: number };
type Endpoint = { label: string; detail?: string };
const points = (value: number) => formatNumber(100 * value);

// Use the saved quantiles before display rounding. Touching zero is
// different from having probability differences on both sides of zero.
export function intervalPosition({ q025, q975 }: DifferencePosterior) {
  if (q025 > 0) return "区间在零以上";
  if (q975 < 0) return "区间在零以下";
  if (q025 === 0 && q975 === 0) return "区间两端均为零";
  if (q025 === 0 || q975 === 0) return "区间端点为零";
  return "区间跨零";
}

/** Choose one symmetric display scale in percentage points for all saved directions of this X. */
export function probabilityDifferenceExtent(
  posteriors: (DifferencePosterior | null | undefined)[],
) {
  const maximum =
    100 *
    posteriors.reduce(
      (extent, posterior) =>
        posterior
          ? Math.max(
              extent,
              Math.abs(posterior.q025),
              Math.abs(posterior.median),
              Math.abs(posterior.q975),
            )
          : extent,
      0,
    );
  if (maximum === 0) return 1;
  const step = 10 ** Math.floor(Math.log10(maximum));
  return step * ([1, 2, 5, 10].find((tick) => maximum <= step * tick) ?? 10);
}

export function DifferencePlot({ posterior, extent, chartLabel }: {
  posterior: DifferencePosterior;
  extent: number;
  chartLabel?: string;
}) {
  const fill = effectColor(posterior.median);
  const stroke = posterior.median === 0 ? plotColors.axis : fill;
  const x = (value: number) => `${50 + (48 * 100 * value) / extent}%`;
  return (
    <div className="probability-difference-chart" aria-hidden={!chartLabel || undefined}>
      <svg
        role="img"
        aria-label={chartLabel && `${chartLabel} ${points(posterior.median)} 个百分点，95% 等尾区间 ${points(posterior.q025)} 个百分点 至 ${points(posterior.q975)} 个百分点`}
        aria-description={`横轴 −${formatNumber(extent)} 至 +${formatNumber(extent)} 个百分点，零线居中`}
      >
        <line
          x1="2%"
          x2="98%"
          y1="18"
          y2="18"
          className="probability-axis"
        />
        <line
          x1="50%"
          x2="50%"
          y1="3"
          y2="32"
          className="probability-zero"
        />
        <g color={stroke}>
          <line
            x1={x(posterior.q025)}
            x2={x(posterior.q975)}
            y1="18"
            y2="18"
            className="probability-interval"
          />
          {[posterior.q025, posterior.q975].map((bound, index) => (
            <line
              key={index}
              x1={x(bound)}
              x2={x(bound)}
              y1="13"
              y2="23"
              className="probability-cap"
            />
          ))}
          <circle
            cx={x(posterior.median)}
            cy="18"
            r="4"
            style={{ fill, stroke }}
          />
        </g>
      </svg>
      <div className="probability-difference-ticks" aria-hidden="true">
        <span>−{formatNumber(extent)}</span>
        <span>0</span>
        <span>+{formatNumber(extent)}</span>
      </div>
    </div>
  );
}

export function ProbabilityDifference({
  posterior,
  target,
  reference,
  extent,
  statusLabel,
  chartLabel,
  unavailable,
  endpointAction,
  summary,
}: {
  posterior?: DifferencePosterior | null;
  target: Endpoint;
  reference: Endpoint;
  extent: number;
  statusLabel: string;
  chartLabel: string;
  unavailable?: string;
  endpointAction?: ReactNode;
  summary?: ReactNode;
}) {
  return (
    <div
      className={`probability-difference${summary ? " has-difference-summary" : ""}`}
      role="status"
      aria-label={statusLabel}
    >
      {summary && <p className="probability-difference-summary">{summary}</p>}
      <div className="probability-difference-endpoints">
        <dl>
          <dt>目标</dt>
          <dd>
            <strong>{target.label}</strong>
            {target.detail && <span>{target.detail}</span>}
          </dd>
        </dl>
        <span aria-hidden="true">−</span>
        <dl>
          <dt>参照</dt>
          <dd>
            <strong>{reference.label}</strong>
            {reference.detail && <span>{reference.detail}</span>}
          </dd>
        </dl>
        {endpointAction}
      </div>
      {posterior ? (
        <>
          {!summary && (
            <div className="probability-difference-estimate">
              <span className="probability-difference-caption">后验中位数</span>
              <div>
                <b className="probability-difference-value">
                  {points(posterior.median)}
                </b>{" "}
                <span className="probability-difference-unit">个百分点</span>
              </div>
            </div>
          )}
          <DifferencePlot posterior={posterior} extent={extent} chartLabel={chartLabel} />
          <p className="probability-difference-interval">
            {summary && (
              <>
                后验中位数 <b>{points(posterior.median)}</b> 个百分点 ·{" "}
              </>
            )}
            {summary ? "95% 等尾后验区间" : "95% 等尾区间"}{" "}
            <span>
              [{points(posterior.q025)}, {points(posterior.q975)}]
            </span>{" "}
            <span className="probability-difference-unit">个百分点</span>
            <span className="probability-zero-reading">{intervalPosition(posterior)}</span>
          </p>
        </>
      ) : (
        <p className="probability-difference-interval">{unavailable}</p>
      )}
    </div>
  );
}
