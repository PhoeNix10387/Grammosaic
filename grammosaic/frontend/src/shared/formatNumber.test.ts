import { describe, expect, it } from "vitest";
import { chartPercentUnit, formatNumber, formatNumericText, formatPoints } from "./formatNumber";
import { formatNumberText } from "./formatNumberText";

describe("display precision", () => {
  it("formats only declared percentage scales and the corresponding figure prose", () => {
    expect(chartPercentUnit("比例（%）")).toBe("%");
    expect(chartPercentUnit("差异 (百分点)")).toBe("百分点");
    expect(chartPercentUnit("比例（全样本，％）")).toBe("%");
    expect(chartPercentUnit("差异 (paired, 百分点)")).toBe("百分点");
    expect(chartPercentUnit("区间（覆盖率，95%）")).toBeUndefined();
    expect(chartPercentUnit("比例")).toBeUndefined();
    expect(chartPercentUnit("95% 可信区间")).toBeUndefined();
    expect(formatPoints(4 / 13 * 100)).toBe("30.8");
    expect(formatPoints(0)).toBe("0.0");
    expect(formatPoints(-0.0002)).toBe("-0.0002");
    expect(formatPoints(99.999)).toBe(">99.9");
    const text = "4/13（30.76923%），差 44.2307 个百分点，v0.1289，https://example.org/1.2345";
    expect(formatNumberText(text, true)).toBe("4/13（30.8%），差 44.2 个百分点，v0.1289，https://example.org/1.2345");
    expect(formatNumberText(text)).toContain("30.769%");
  });

  it("keeps grouped endpoints on either side of the integer without grouping fractional digits", () => {
    const interval = "[1,999.99999, 2,000.00001]";
    expect(formatNumberText(interval)).toBe(interval);
    expect(formatNumberText("−1,234,567.000001")).toBe("−1,234,567.000001");
    expect(formatNumberText("+1,234.56789")).toBe("+1,234.568");
  });

  it.each([
    [1.234567, "1.235"],
    [-1.234567, "-1.235"],
    [12, "12"],
    [0, "0"],
    [-0, "0"],
    [0.00004, "4e-5"],
    [-0.00004, "-4e-5"],
    [0.000123456, "1.235e-4"],
    [0.00051, "0.001"],
    [null, "—"],
    [undefined, "—"],
    [Number.NaN, "—"],
  ])("formats %s as %s", (value, expected) =>
    expect(formatNumber(value)).toBe(expected),
  );

  it("formats numeric cells without rewriting codes, dates or URLs", () => {
    expect(formatNumericText("0.123456")).toBe("0.123");
    expect(formatNumericText("1.234567e-8")).toBe("1.235e-8");
    expect(formatNumericText("1.234567e-400")).toBe("1.235e-400");
    expect(formatNumericText("0.0000123456%")).toBe("1.235e-5%");
    expect(formatNumericText("1,234.56789")).toBe("1234.568");
    expect(formatNumericText("1.0000")).toBe("1");
    expect(formatNumericText("1.00000145")).toBe("1.000001");
    expect(formatNumericText("0.99992")).toBe("0.99992");
    expect(formatNumericText("-1.99999")).toBe("-1.99999");
    expect(formatNumericText("2.0001%")).toBe("2.0001%");
    for (const text of [
      "GB059",
      "001",
      "v1.23456",
      "2026-11-09",
      "https://x/1.23456",
      "A 0.123456",
    ]) {
      expect(formatNumericText(text)).toBe(text);
    }
  });
});
