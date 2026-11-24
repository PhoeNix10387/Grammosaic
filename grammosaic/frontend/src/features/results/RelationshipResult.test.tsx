import { expect, it } from "vitest";
import { oddsRatioScale, oddsRatioTick } from "./oddsRatioScale";
it("positions even the smallest/largest finite positive values on a finite log axis using the original values", () => {
  const values = [Number.MIN_VALUE, 1e-7, 1, 1e308];
  const scale = oddsRatioScale(values);
  expect(scale.x(values[0])).toBeLessThan(scale.x(values[1]));
  expect(scale.x(1)).toBeLessThan(scale.x(values[3]));
  for (const value of values) {
    expect(Number.isFinite(scale.x(value))).toBe(true);
    expect(scale.x(value)).toBeGreaterThanOrEqual(48);
    expect(scale.x(value)).toBeLessThanOrEqual(512);
  }
  expect(scale.ticks).toContain(0);
  expect(scale.ticks.length).toBeLessThanOrEqual(5);
  expect(oddsRatioTick(-324)).toBe("1e-324");
  expect(oddsRatioTick(308)).toBe("1e308");
  expect(oddsRatioScale([0.1, 10]).ticks.map(oddsRatioTick)).toEqual([
    "0.1",
    "1",
    "10",
  ]);
});
