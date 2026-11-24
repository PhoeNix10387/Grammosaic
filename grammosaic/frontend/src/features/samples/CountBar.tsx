import { formatNumber } from "../../shared/formatNumber";
import type { ReactNode } from "react";
import { EChart } from "../../shared/EChart";
import { countBarOption } from "../../shared/chartOptions";
import "./research-visuals.css";

export function CountBar({
  label,
  count,
  denominator,
  unit = "原观察",
  labelControl,
}: {
  label: string;
  count: number;
  denominator: number | null;
  unit?: string;
  labelControl?: ReactNode;
}) {
  const valid =
    Number.isFinite(count) &&
    Number.isFinite(denominator) &&
    count >= 0 &&
    denominator != null &&
    denominator > 0 &&
    count <= denominator;
  const countLabel = formatNumber(count);
  const denominatorLabel =
    denominator == null ? "未知" : formatNumber(denominator);
  return (
    <div className="research-count-row">
      <span>{labelControl ?? label}</span>
      {valid ? (
        <EChart
          height={18}
          label={`${label}：${countLabel}，${unit}分母 ${denominatorLabel}`}
          option={countBarOption(count, denominator!)}
        />
      ) : (
        <div
          className="research-count-empty"
          role="img"
          aria-label={`${label}：${countLabel}，${unit}分母 ${denominatorLabel}；没有可绘制的比例`}
        />
      )}
      <span className="research-count-value">
        {countLabel} / {denominatorLabel}
      </span>
    </div>
  );
}
