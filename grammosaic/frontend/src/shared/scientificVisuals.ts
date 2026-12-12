import style from "../../../grammosaic/research/visual_style.json";

// Scientific encodings are independent of the workbench UI theme.
export const plotColors = style.plot;
export const categoricalColors = style.categorical;
export const availabilityColors = style.availability;
export const effectColors = style.effect;
export const predictiveColors = style.predictive;

/** Direction only; evidence strength and interval exclusion are separate marks. */
export function effectColor(estimate: number, nullValue = 0): string {
  return estimate < nullValue
    ? effectColors.negative
    : estimate > nullValue
      ? effectColors.positive
      : effectColors.zero;
}

/** Stable raw identity, never the current position or translated display label. */
export function categoryColor(key: string, namespace = ""): string {
  let hash = 0;
  for (const char of JSON.stringify([namespace, key]))
    hash = (Math.imul(hash, 31) + char.codePointAt(0)!) >>> 0;
  return style.categorical[hash % style.categorical.length];
}

/** A quantitative scale requires the same explicit extent in all linked views. */
export function sequentialColor(
  value: number,
  low: number,
  high: number,
): string {
  const fraction =
    high === low ? 0.5 : Math.max(0, Math.min(1, (value - low) / (high - low)));
  const scale = style.sequential;
  const lightness =
    scale.lightnessLow + fraction * (scale.lightnessHigh - scale.lightnessLow);
  return `hsl(${scale.hue} ${scale.saturation}% ${Number(lightness.toFixed(6))}%)`;
}
