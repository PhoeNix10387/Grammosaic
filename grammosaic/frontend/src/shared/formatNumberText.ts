import { formatNumericText } from "./formatNumber";

// Match decimal and scientific literals in generated prose. URLs and numbers
// embedded in identifiers, dotted versions, and clock times stay verbatim.
const decimalLiterals =
  /(?:https?:\/\/|mailto:|www\.)\S+|(?<![\w./#@+−-]|\d:)([+−-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)\.\d+(?:e[+-]?\d+)?|\.\d+(?:e[+-]?\d+)?|\d+e[+-]?\d+))(?![\w/#@]|\.\d)/gi;

export function formatNumberText(text: string): string {
  return text.replace(decimalLiterals, (original, literal?: string) => {
    if (!literal) return original;
    const numeric = literal.replace(/^−/, "-");
    const rounded = formatNumericText(numeric);
    if (rounded === numeric) return original;
    const formatted = literal.includes(",")
      ? rounded.replace(/\B(?=(\d{3})+(?:\.|$))/g, ",")
      : rounded;
    if (literal.startsWith("+") && !formatted.startsWith("+")) {
      return `+${formatted}`;
    }
    return literal.startsWith("−") ? formatted.replace(/^-/, "−") : formatted;
  });
}
