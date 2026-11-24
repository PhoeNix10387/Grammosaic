import { expect, it } from "vitest";
import { init } from "echarts/core";
import "./echartsRuntime";
import { plotColors } from "./scientificVisuals";
import {
  countBarOption,
  oddsIntervalOption,
  predictionOption,
  savedHistogramOption,
} from "./chartOptions";

it("renders original OR endpoints on an ECharts log axis without deriving another estimate", () => {
  const odds = { q025: 0.0123456789, median: 0.123456789, q975: 1.23456789 };
  const option = oddsIntervalOption(odds, [0.01, 10], "原方向");
  expect(option).toMatchObject({
    xAxis: { type: "log", min: 0.01, max: 10 },
    series: [
      { data: [[odds.q025, odds.q975, odds.median, 0]] },
      { data: [[odds.median, 0]] },
    ],
  });
  const chart = init(null, undefined, {
    renderer: "svg",
    ssr: true,
    width: 640,
    height: 150,
  });
  try {
    chart.setOption({ ...option, animation: false });
    const svg = chart.renderToSVGString();
    expect(svg).toContain("<svg");
    expect(svg).toContain("OR = 1");
    expect(svg).not.toContain("NaN");
  } finally {
    chart.dispose();
  }
});

it("retains saved draws and omits an unprovided observation", () => {
  const option = predictionOption({
    draws: [0.1, 0.25, 0.8],
    interval: [0.1, 0.8],
    median: 0.25,
  });
  expect(option).toMatchObject({
    series: [
      {
        data: [
          { value: [0.1, 0.2] },
          { value: [0.25, 0.28] },
          { value: [0.8, 0.36] },
        ],
      },
      { data: [[0.1, 0.8, 0.25, 1]] },
      { data: [[0.25, 1]] },
    ],
  });
  expect((option.series as unknown[]).length).toBe(3);
});

it("uses saved unequal-width histogram bins without re-binning", () => {
  const option = savedHistogramOption([0, 0.15, 0.2, 1], [7, 11, 2]);
  expect(option).toMatchObject({
    series: [
      {
        data: [
          [0, 0.15, 7],
          [0.15, 0.2, 11],
          [0.2, 1, 2],
        ],
      },
    ],
  });
  const chart = init(null, undefined, {
    renderer: "svg",
    ssr: true,
    width: 640,
    height: 210,
  });
  try {
    chart.setOption({ ...option, animation: false });
    expect(chart.renderToSVGString()).not.toContain("NaN");
  } finally {
    chart.dispose();
  }
});

it("renders count bars against the supplied denominator, including known zero", () => {
  expect(countBarOption(0, 20)).toMatchObject({
    xAxis: { max: 20 },
    series: [{ data: [0] }],
  });
  const chart = init(null, undefined, {
    renderer: "svg",
    ssr: true,
    width: 160,
    height: 18,
  });
  try {
    chart.setOption({ ...countBarOption(7, 20), animation: false });
    expect(chart.renderToSVGString()).toContain(plotColors.estimate);
  } finally {
    chart.dispose();
  }
});

it("formats tooltip numbers without rounding the chart's scientific values", () => {
  const odds = { median: 1.234567, q025: 0.0000123456, q975: 2.345678 };
  const option = oddsIntervalOption(odds, [0.00001, 10], "原方向");
  const tip = (option.tooltip as { formatter: () => string }).formatter();
  expect(tip).toBe("原方向\nOR 1.235\n95%区间 1.235e-5 至 2.346");
  expect(option.series).toMatchObject([
    { data: [[odds.q025, odds.q975, odds.median, 0]] },
    { data: [[odds.median, 0]] },
  ]);
});
