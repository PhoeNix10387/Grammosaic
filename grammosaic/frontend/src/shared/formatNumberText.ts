import { formatNumericText, formatPoints } from "./formatNumber";

// Match decimal and scientific literals in generated prose. URLs and numbers
// embedded in identifiers, dotted versions, and clock times stay verbatim.
const decimalLiterals =
  /(?:https?:\/\/|mailto:|www\.)\S+|(?<![\w./#@+−-]|\d:)([+−-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)\.\d+(?:e[+-]?\d+)?|\.\d+(?:e[+-]?\d+)?|\d+e[+-]?\d+))(?![\w/#@]|\.\d)/gi;

export function formatNumberText(text: string, figure = false): string {
  return text.replace(decimalLiterals, (original, literal: string | undefined, offset: number) => {
    if (!literal) return original;
    const numeric = literal.replace(/^−/, "-");
    const explicitPoints = figure && /^\s*(?:[%％]|个?百分点)/.test(text.slice(offset + original.length));
    const value = Number(numeric.replaceAll(",", ""));
    const rounded = explicitPoints && Number.isFinite(value) && (value !== 0 || !/e/i.test(numeric))
      ? formatPoints(value) : formatNumericText(numeric);
    if (rounded === numeric) return original;
    // Endpoint precision may retain more than three fractional digits.
    // Restore separators only in the leading integer, never in decimals or exponents.
    const formatted = literal.includes(",")
      ? rounded.replace(/^[+-]?\d+/, integer => integer.replace(/\B(?=(\d{3})+$)/g, ","))
      : rounded;
    if (literal.startsWith("+") && !formatted.startsWith("+")) {
      return `+${formatted}`;
    }
    return literal.startsWith("−") ? formatted.replace(/^-/, "−") : formatted;
  });
}
