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

// These two units are already on a scale of 100 in the plotting table.
// A probability in an unlabelled column must never be rescaled implicitly.
export function chartPercentUnit(label: string): "%" | "百分点" | undefined {
  const name = label.trim();
  // Axis annotations can include a source or a population before the unit.
  // A numeric percentage (e.g. the level of an interval) is not a unit.
  const unit = name.match(/[（(](?:[^()（）]*[,，、])?\s*([%％]|百分点)\s*[)）]$/)?.[1] ?? name;
  if (unit === "百分点") return unit;
  if (unit === "%" || unit === "％") return "%";
}

const tenths = new Intl.NumberFormat("en", {
  minimumFractionDigits: 1, maximumFractionDigits: 1, useGrouping: false,
});

/** Percentage or percentage points, never a fraction. Keep rare events distinct from zero. */
export function formatPoints(value: number): string {
  if (!Number.isFinite(value)) return "—";
  if (value === 0) return "0.0";
  if (Math.abs(value) < .05) return String(Number(value.toPrecision(3)));
  if (Math.abs(value) >= 99.95 && Math.abs(value) < 100)
    return value < 0 ? "<−99.9" : ">99.9";
  return tenths.format(value);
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
  if (!Number.isFinite(number)) return value;
  const display = formatNumber(number);
  // Show just enough decimals to keep an interval endpoint on its side of an integer.
  if (!Number.isInteger(number) && Number.isInteger(Number(display))) {
    const distance = Math.abs(number - Number(display));
    const digits = Math.ceil(-Math.log10(distance));
    return String(Number(number.toFixed(digits))) + match[2];
  }
  return display + match[2];
}
