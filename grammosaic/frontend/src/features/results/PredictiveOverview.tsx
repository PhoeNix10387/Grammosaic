import { useId, type ReactNode } from "react";
import type { components } from "../../shared/api/generated";
import { PredictiveInterval, PredictiveLegend } from "./PredictiveStatistics";

type Schema = components["schemas"];
type Check = Schema["PredictiveCheck"];
type Group = Schema["PredictiveGroup"];
type Distribution = Schema["PredictiveDistribution"];

const choices = [
  ["overall", "总体比例"],
  ["relationship", "变量差异"],
  ["groups", "语系与地区"],
  ["structure", "距离结构"],
] as const;
export type PredictiveReading = (typeof choices)[number][0];
export function largestPredictionGroup(groups: Group[]) {
  return groups.reduce<Group | undefined>(
    (best, item) =>
      !best || item.denominator > best.denominator ? item : best,
    undefined,
  );
}

function PreviewInterval({
  label,
  distribution,
  unit,
}: {
  label: string;
  distribution: Distribution;
  unit?: string;
}) {
  return (
    <span className="predictive-preview-item">
      <span title={label}>{label}</span>
      <PredictiveInterval
        label={label}
        distribution={distribution}
        unit={unit}
      />
    </span>
  );
}

function PreviewCurve({ label, checks }: { label: string; checks: Check[] }) {
  const bins = checks.map((c) =>
    c.status === "available" ? c.statistic : null,
  );
  const available = bins.filter((d) => d != null).length;
  if (!available)
    return (
      <span className="predictive-preview-item">
        {label} · {checks.length ? "不可用" : "未保存"}
      </span>
    );

  // Order and values are saved. Geometry uses the same 0–100% scale for each series.
  const x = (i: number) =>
    bins.length === 1 ? 70 : 8 + (124 * i) / (bins.length - 1);
  const y = (v: number) => 28 - 24 * v;
  const trace = (value: (d: Distribution) => number | null | undefined) =>
    bins
      .map((d, i) => {
        const point = d && value(d);
        if (point == null) return "";
        const previous = bins[i - 1];
        return `${previous && value(previous) != null ? "L" : "M"}${x(i)},${y(point)}`;
      })
      .join(" ");

  return (
    <span className="predictive-preview-item">
      <span title={label}>
        {label} · {available} 个区间
        {available < bins.length && `，${bins.length - available} 个不可用`}
      </span>
      <svg
        viewBox="0 0 140 32"
        role="img"
        aria-label={`${label}，按保存区间顺序显示观察、复制中位数及95%预测区间，纵轴0至100%`}
      >
        {[4, 28].map((at) => (
          <path
            key={at}
            d={`M4,${at} H136`}
            className="predictive-curve-grid"
          />
        ))}
        <path
          d={trace((d) => d.median)}
          className="predictive-preview-median"
          fill="none"
        />
        <path
          d={trace((d) => d.observed)}
          className="predictive-preview-observed"
          fill="none"
        />
        {bins.map(
          (d, i) =>
            d && (
              <g key={checks[i].check_id}>
                <path
                  d={`M${x(i)},${y(d.interval[0])} V${y(d.interval[1])}`}
                  className="predictive-preview-median"
                />
                <circle
                  cx={x(i)}
                  cy={y(d.median)}
                  r="2.1"
                  fill="var(--ppc-replicated)"
                />
                {d.observed != null && (
                  <rect
                    x={x(i) - 1.7}
                    y={y(d.observed) - 1.7}
                    width="3.4"
                    height="3.4"
                    fill="var(--ppc-observed)"
                    transform={`rotate(45 ${x(i)} ${y(d.observed)})`}
                  />
                )}
              </g>
            ),
        )}
      </svg>
    </span>
  );
}

function LargestGroup({
  groups,
  title,
  label,
}: {
  groups: Group[];
  title: string;
  label: (group: Group) => string;
}) {
  const group = largestPredictionGroup(groups);
  return group ? (
    <PreviewInterval
      label={`${title} · ${groups.length === 1 ? "1 组" : `${groups.length} 组中分母最大`} · ${label(group)}`}
      distribution={group.event_fraction}
    />
  ) : (
    <span className="predictive-preview-item">{title} · 未保存分组事件率</span>
  );
}

export function PredictiveOverview({
  level,
  onSelect,
  groups,
  checks,
  variable,
  variableLabel,
  groupLabel,
  replicated,
}: {
  level: PredictiveReading;
  onSelect: (level: PredictiveReading) => void;
  groups: Group[];
  checks: Check[];
  variable?: string;
  variableLabel?: string;
  groupLabel: (group: Group) => string;
  replicated: boolean;
}) {
  const id = useId();
  const overall = groups.find((g) => g.dimension === "overall");
  const families = groups.filter((g) => g.dimension === "family");
  const areas = groups.filter((g) => g.dimension === "society_area");
  const relationship = checks.filter((c) => c.variable_id === variable);
  const bins = relationship.filter((c) => c.kind === "continuous_bin");
  const contrasts = relationship.filter((c) => c.kind === "category_contrast");
  const contrast = contrasts.find(
    (c) => c.status === "available" && c.statistic,
  );
  const contrastMissing = contrasts.filter(
    (c) => c.status === "unavailable" || !c.statistic,
  ).length;
  const variableGroups = groups.filter(
    (g) => g.dimension === "nominal_x" && g.variable_id === variable,
  );
  const phylogeny = checks.filter(
    (c) => c.kind === "phylogenetic_disagreement",
  );
  const spatial = checks.filter((c) => c.kind === "spatial_disagreement");
  const dispersions = checks.filter((c) => c.kind === "group_dispersion");
  const unavailableDispersions = dispersions.filter(
    (c) => c.status === "unavailable" || !c.statistic,
  ).length;
  const missing = replicated ? "未保存" : "尚未生成资料复制检查";
  const previews: Record<PredictiveReading, ReactNode> = {
    overall: overall ? (
      <PreviewInterval
        label="原语言事件率"
        distribution={overall.event_fraction}
      />
    ) : (
      missing
    ),
    relationship: bins.length ? (
      <PreviewCurve
        label={`${variableLabel ?? "变量"}事件率（0–100%）`}
        checks={bins}
      />
    ) : contrast?.statistic ? (
      <>
        <PreviewInterval
          label={`${variableLabel ? `${variableLabel} · ` : ""}${contrast.label}`}
          distribution={contrast.statistic}
          unit={contrast.unit}
        />
        {contrasts.length > 1 && (
          <small>
            首个可用类别差 · 共 {contrasts.length} 项
            {contrastMissing > 0 && `，${contrastMissing} 项不可用`}
          </small>
        )}
      </>
    ) : variableGroups.length ? (
      <>
        <LargestGroup
          groups={variableGroups}
          title="类别事件率"
          label={groupLabel}
        />
        <small>
          {contrasts.length > 0 ? "类别差不可用" : "类别差统计未保存"}
        </small>
      </>
    ) : contrasts.length ? (
      "类别差不可用"
    ) : (
      missing
    ),
    groups:
      families.length || areas.length || dispersions.length ? (
        <>
          <LargestGroup groups={families} title="语系" label={groupLabel} />
          <LargestGroup groups={areas} title="社会地区" label={groupLabel} />
          {!dispersions.length ? (
            <small>组间离散统计未保存</small>
          ) : unavailableDispersions > 0 ? (
            <small>{unavailableDispersions} 项组间离散统计不可用</small>
          ) : null}
        </>
      ) : (
        missing
      ),
    structure:
      phylogeny.length || spatial.length ? (
        <>
          <PreviewCurve label="谱系距离" checks={phylogeny} />
          <PreviewCurve label="社会位置距离" checks={spatial} />
          <small>响应不一致率 0–100% · 按保存区间顺序</small>
        </>
      ) : (
        missing
      ),
  };
  return (
    <section className="predictive-summary" aria-label="已保存预测检查概览">
      <div
        className="predictive-summary-choices"
        role="group"
        aria-label="预测检查读法"
      >
        {choices.map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-labelledby={`${id}-${key}`}
            aria-describedby={`${id}-${key}-preview`}
            aria-pressed={level === key}
            onClick={() => onSelect(key)}
          >
            <strong id={`${id}-${key}`}>{label}</strong>
            <span id={`${id}-${key}-preview`} className="predictive-preview">
              {previews[key]}
            </span>
          </button>
        ))}
      </div>
      {(groups.length > 0 ||
        checks.some(
          (check) => check.status === "available" && check.statistic,
        )) && (
        <PredictiveLegend
          has50={
            !!overall?.event_fraction.interval50 ||
            !!contrast?.statistic?.interval50 ||
            [...families, ...areas, ...variableGroups].some(
              (g) => !!g.event_fraction.interval50,
            )
          }
        />
      )}
    </section>
  );
}
