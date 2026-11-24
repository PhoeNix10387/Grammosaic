/** Presentation only: never use the returned string as a calculation or saved input. */
export function formatNumber(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return "—";
  if (value === 0) return "0";
  const rounded = value.toFixed(3);
  if (Number(rounded) === 0) {
    const [mantissa, exponent] = value.toExponential(3).split("e");
    return `${Number(mantissa)}e${exponent}`;
  }
  return Number(rounded).toString();
}

/** Numeric cells may arrive as CSV strings. Preserve identifiers and nonnumeric text. */
export function formatNumericText(value: string): string {
  const text = value.trim();
  const match = text.match(
    /^([+-]?(?:(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?)([%‰]?)$/i,
  );
  if (!match) return value;
  // Integer strings include category codes and identifiers, and need no rounding.
  if (!/[.e]/i.test(text)) return value;
  const number = Number(match[1].replaceAll(",", ""));
  if (number === 0 && /e/i.test(match[1])) {
    const [base, exponent] = match[1].split(/e/i);
    const coefficient = Number(base.replaceAll(",", ""));
    if (coefficient !== 0 && Number.isFinite(coefficient)) {
      const [mantissa, order] = coefficient.toExponential(3).split("e");
      return `${Number(mantissa)}e${Number(exponent) + Number(order)}${match[2]}`;
    }
  }
  return Number.isFinite(number) ? formatNumber(number) + match[2] : value;
}
