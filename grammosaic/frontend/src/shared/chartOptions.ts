import { formatNumber } from "./formatNumber";
import { effectColor, plotColors, predictiveColors } from "./scientificVisuals";
import type { EChartsOption, CustomSeriesOption } from "echarts";

const blue = plotColors.estimate;
const text = plotColors.muted;
const axisLine = { lineStyle: { color: plotColors.axis } };
const splitLine = { lineStyle: { color: plotColors.grid } };
const plotStyle = {
  backgroundColor: plotColors.surface,
  textStyle: { fontFamily: "system-ui, sans-serif", color: plotColors.text },
};
const tooltip = {
  trigger: "item" as const,
  renderMode: "richText" as const,
  confine: true,
  valueFormatter: (value: unknown) =>
    typeof value === "number" ? formatNumber(value) : String(value),
  backgroundColor: plotColors.surface,
  borderColor: plotColors.grid,
  textStyle: {
    color: plotColors.text,
    fontFamily: plotStyle.textStyle.fontFamily,
  },
};
export function countBarOption(
  count: number,
  denominator: number,
): EChartsOption {
  return {
    grid: { left: 0, right: 0, top: 0, bottom: 0 },
    xAxis: { type: "value", min: 0, max: denominator, show: false },
    yAxis: { type: "category", data: [""], show: false },
    series: [
      {
        type: "bar",
        data: [count],
        barWidth: 14,
        showBackground: true,
        backgroundStyle: { color: "#eef1f2" },
        itemStyle: { color: blue, borderRadius: 3 },
        silent: true,
      },
    ],
  };
}
export function stackedBarOption(
  states: { name: string; count: number; color: string }[],
  denominator: number,
): EChartsOption {
  return {
    tooltip,
    grid: { left: 0, right: 0, top: 0, bottom: 0 },
    xAxis: { type: "value", min: 0, max: denominator, show: false },
    yAxis: { type: "category", data: ["原观察"], show: false },
    series: states.map((state) => ({
      name: state.name,
      type: "bar",
      data: [state.count],
      stack: "states",
      barWidth: 16,
      itemStyle: { color: state.color },
    })),
  };
}

function intervalSeries(
  interval: readonly [number, number],
  median: number,
  y: number,
  color = plotColors.estimate,
): CustomSeriesOption {
  return {
    name: "保存区间",
    type: "custom",
    data: [[interval[0], interval[1], median, y]],
    encode: { x: [0, 1, 2], y: 3 },
    renderItem: (_params, api) => {
      const lo = api.coord([api.value(0), api.value(3)]),
        hi = api.coord([api.value(1), api.value(3)]);
      return {
        type: "group",
        children: [
          {
            type: "line",
            shape: { x1: lo[0], y1: lo[1], x2: hi[0], y2: hi[1] },
            style: { stroke: color, lineWidth: 3 },
          },
          {
            type: "line",
            shape: { x1: lo[0], y1: lo[1] - 5, x2: lo[0], y2: lo[1] + 5 },
            style: { stroke: color, lineWidth: 2 },
          },
          {
            type: "line",
            shape: { x1: hi[0], y1: hi[1] - 5, x2: hi[0], y2: hi[1] + 5 },
            style: { stroke: color, lineWidth: 2 },
          },
        ],
      };
    },
  };
}
export function oddsIntervalOption(
  odds: { median: number; q025: number; q975: number },
  domain: readonly [number, number],
  label: string,
): EChartsOption {
  const color = effectColor(odds.median, 1);
  return {
    ...plotStyle,
    tooltip: {
      ...tooltip,
      formatter: () =>
        `${label}\nOR ${formatNumber(odds.median)}\n95%区间 ${formatNumber(odds.q025)} 至 ${formatNumber(odds.q975)}`,
    },
    grid: { left: 35, right: 40, top: 22, bottom: 30 },
    xAxis: {
      type: "log",
      logBase: 10,
      min: domain[0],
      max: domain[1],
      axisLabel: {
        color: text,
        formatter: (value: number) => formatNumber(value),
      },
      axisLine,
      splitLine,
    },
    yAxis: { type: "value", min: -1, max: 1, show: false },
    series: [
      intervalSeries(
        [odds.q025, odds.q975],
        odds.median,
        0,
        odds.median === 1 ? plotColors.axis : color,
      ),
      {
        name: "原 OR 中位数",
        type: "scatter",
        data: [[odds.median, 0]],
        symbolSize: 9,
        itemStyle: { color, borderColor: plotColors.text, borderWidth: 1 },
        markLine: {
          silent: true,
          symbol: ["none", "none"],
          data: [{ xAxis: 1 }],
          label: { formatter: "OR = 1", color: text },
          lineStyle: { type: "dashed", color: text },
        },
      },
    ],
  };
}
export function predictionOption(d: {
  draws: number[];
  interval: readonly [number, number];
  median: number;
  observed?: number | null;
}): EChartsOption {
  return {
    ...plotStyle,
    tooltip: {
      ...tooltip,
      formatter: (params) => {
        const p = Array.isArray(params) ? params[0] : params;
        return p.seriesIndex === 0
          ? `模拟 ${p.dataIndex + 1}：${formatNumber(d.draws[p.dataIndex])}`
          : p.seriesIndex === 1
            ? `保存模拟区间：${formatNumber(d.interval[0])} 至 ${formatNumber(d.interval[1])}`
            : p.seriesIndex === 2
              ? `模拟中位数：${formatNumber(d.median)}`
              : `原观察：${formatNumber(d.observed)}`;
      },
    },
    grid: { left: 40, right: 24, top: 8, bottom: 28 },
    xAxis: {
      type: "value",
      min: 0,
      max: 1,
      interval: 0.25,
      axisLabel: {
        color: text,
        formatter: (value: number) => `${formatNumber(value * 100)}%`,
      },
      axisLine,
      splitLine,
    },
    yAxis: { type: "value", min: 0, max: 2, inverse: true, show: false },
    series: [
      {
        name: "原保存模拟",
        type: "scatter",
        data: d.draws.map((value, i) => ({
          value: [value, 0.2 + (i % 5) * 0.08],
          name: `模拟 ${i + 1}：${formatNumber(value)}`,
        })),
        symbol: "rect",
        symbolSize: [2, 6],
        itemStyle: { color: predictiveColors.predicted, opacity: 0.3 },
      },
      intervalSeries(d.interval, d.median, 1, predictiveColors.predicted),
      {
        name: "模拟中位数",
        type: "scatter",
        data: [[d.median, 1]],
        symbolSize: 9,
        itemStyle: { color: predictiveColors.predicted },
      },
      ...(d.observed == null
        ? []
        : [
            {
              name: "原观察",
              type: "scatter" as const,
              data: [[d.observed, 1.6]],
              symbol: "diamond",
              symbolSize: 12,
              itemStyle: { color: predictiveColors.observed },
            },
          ]),
    ],
  };
}
/** Rectangles follow the original bin edges. No re-binning or aggregation. */
export function savedHistogramOption(
  edges: number[],
  counts: number[],
): EChartsOption {
  return {
    ...plotStyle,
    tooltip: {
      ...tooltip,
      formatter: (params) => {
        const p = Array.isArray(params) ? params[0] : params;
        const i = p.dataIndex;
        return `${formatNumber(edges[i])}–${formatNumber(edges[i + 1])}：${formatNumber(counts[i])} 原语言`;
      },
    },
    grid: { left: 45, right: 20, top: 16, bottom: 30 },
    xAxis: {
      type: "value",
      min: 0,
      max: 1,
      interval: 0.25,
      axisLabel: {
        color: text,
        formatter: (value: number) => `${formatNumber(value * 100)}%`,
      },
      axisLine,
    },
    yAxis: {
      type: "value",
      min: 0,
      splitLine,
      axisLabel: {
        color: text,
        formatter: (value: number) => formatNumber(value),
      },
    },
    series: [
      {
        type: "custom",
        data: counts.map((count, i) => [edges[i], edges[i + 1], count]),
        encode: { x: [0, 1], y: 2 },
        renderItem: (_params, api) => {
          const lo = api.coord([api.value(0), 0]),
            hi = api.coord([api.value(1), api.value(2)]);
          return {
            type: "rect",
            shape: {
              x: lo[0],
              y: hi[1],
              width: Math.max(0, hi[0] - lo[0] - 1),
              height: lo[1] - hi[1],
            },
            style: { fill: blue },
          };
        },
      },
    ],
  };
}
