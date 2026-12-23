import { expect, it } from "vitest";
import {
  categoryColor,
  categoryScale,
  sequentialColor,
  predictiveColors,
} from "./scientificVisuals";
import { oddsIntervalOption, predictionOption } from "./chartOptions";
import { effectColors, plotColors } from "./scientificVisuals";

it("keeps raw category identities stable across subsets, order and labels", () => {
  const original = ["1", "2", "3"].map((code) => ({
    code,
    color: categoryColor(code, "EA066"),
  }));
  for (const code of ["3", "1"])
    expect(categoryColor(code, "EA066")).toBe(
      original.find((row) => row.code === code)!.color,
    );
  expect(categoryColor("1", "EA066")).toBe("#c15d24");
  expect(categoryColor("2", "EA066")).toBe("#7660a8");
  expect(categoryColor("1", "EA042")).toBe("#217d73");
  // Same Unicode scalar hashing as Python report renderer.
  expect(categoryColor("汉字🧪")).toBe("#7660a8");
});

it("uses an explicit quantitative extent without scaling each selected subset", () => {
  expect(sequentialColor(10, 0, 20)).toBe("hsl(170 38% 58.5%)");
  expect(sequentialColor(-5, 0, 20)).toBe("hsl(170 38% 85%)");
  expect(sequentialColor(30, 0, 20)).toBe("hsl(170 38% 32%)");
  expect(sequentialColor(10, 10, 10)).toBe("hsl(170 38% 58.5%)");
});

it("uses OR=1 for effect direction and keeps an exact null estimate visible", () => {
  for (const [median, color] of [
    [0.7, effectColors.negative],
    [1, effectColors.zero],
    [1.3, effectColors.positive],
  ] as const) {
    const option = oddsIntervalOption(
      { q025: 0.2, median, q975: 2 },
      [0.1, 10],
      "Original contrast",
    );
    expect(option.series).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          name: "原 OR 中位数",
          itemStyle: { color, borderColor: plotColors.text, borderWidth: 1 },
        }),
      ]),
    );
  }
});

it("uses the same observed diamond and predicted point roles in the ECharts PPC", () => {
  const option = predictionOption({
    draws: [0.1, 0.5],
    interval: [0.1, 0.5],
    median: 0.3,
    observed: 0.4,
  });
  expect(option.series).toEqual(
    expect.arrayContaining([
      expect.objectContaining({
        name: "原观察",
        symbol: "diamond",
        itemStyle: { color: predictiveColors.observed },
      }),
      expect.objectContaining({
        name: "模拟中位数",
        itemStyle: { color: predictiveColors.predicted },
      }),
    ]),
  );
});

it("matches the report palette across reordered series and aliased identities", () => {
  const groups = ["原有记录", "只用政治层级", "政治层级加三项资料"];
  const expected = ["#263b79", "#a25f90", "#c3a019"];
  expect(groups.map(categoryScale(groups))).toEqual(expected);
  expect(groups.map(categoryScale([...groups].reverse()))).toEqual(expected);
  const aliases = { 观察: groups[0], 层级: groups[1], 同一方法: groups[1] };
  const scale = categoryScale([...Object.keys(aliases), groups[2]], "", aliases);
  expect(Object.keys(aliases).map(scale)).toEqual([expected[0], expected[1], expected[1]]);
  const labels = Array.from({ length: 12 }, (_, n) => String(n));
  expect(new Set(labels.map(categoryScale(labels))).size).toBe(12);
  expect(["1", "2"].map(categoryScale(["1", "2"], "EA066"))).toEqual(["#c15d24", "#7660a8"]);
});
