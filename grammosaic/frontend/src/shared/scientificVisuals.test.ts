import { expect, it } from "vitest";
import {
  categoryColor,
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
