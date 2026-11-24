import { describe, expect, it } from "vitest";
import { formatNumber, formatNumericText } from "./formatNumber";

describe("display precision", () => {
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
