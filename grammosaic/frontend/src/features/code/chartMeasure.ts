import type { NativeView } from "../../shared/api/code";
import {
  chartPercentUnit,
  formatNumber,
  formatPoints,
} from "../../shared/formatNumber";

type Chart = NativeView["chart"];

export function chartReading(chart: Chart) {
  const { measure, contributions } = chart;
  const percentage = measure
    ? measure.unit === "percentage_points"
      ? "百分点"
      : measure.unit === "percent"
        ? "%"
        : undefined
    : contributions
      ? contributions.scale === "percent"
        ? Object.keys(contributions.groups).length === 2
          ? "百分点"
          : "%"
        : undefined
      : chartPercentUnit(chart.y_label || chart.y);
  const label = chart.y_label || chart.y;
  const axis =
    percentage && chartPercentUnit(label) !== percentage
      ? label + "（" + percentage + "）"
      : label;
  const pair = contributions && Object.keys(contributions.groups);
  const focal =
    contributions?.focal && pair?.length === 2
      ? contributions.focal
      : undefined;
  const comparison =
    focal && contributions && pair
      ? [
          contributions.groups[focal],
          contributions.groups[pair.find((g) => g !== focal)!],
        ]
      : measure?.focal && measure.reference
        ? [measure.focal, measure.reference]
        : undefined;
  const title =
    comparison && !comparison.every((side) => axis.includes(side))
      ? comparison.join(measure?.unit === "ratio" ? " ÷ " : " − ") + "　" + axis
      : axis;
  const read = (value: number) => {
    if (!Number.isFinite(value)) return "—";
    // A tenth on a 0–1 axis spans ten percentage points. Give fractional
    // bars at least the same resolution as percent bars, in the saved unit.
    if (chart.kind === "bar" && measure?.unit === "fraction" &&
        (measure.decimals ?? 0) < 3 && value >= 0 && value <= 1) {
      const text = formatNumber(value);
      if (value < 1 && Number(text) === 1) return "<1";
      return text;
    }
    if (measure?.decimals == null)
      return percentage ? formatPoints(value) : formatNumber(value);
    const rounded = value.toFixed(measure.decimals);
    if (value && Number(rounded) === 0) return formatNumber(value);
    const limit =
      percentage === "%" ? 100 : measure.unit === "fraction" ? 1 : undefined;
    if (limit && value < limit && Number(rounded) === limit) return "<" + limit;
    return rounded;
  };
  const mark = (value: number) => read(value) + (percentage === "%" ? "%" : "");
  return { title, read, mark, percentage };
}
