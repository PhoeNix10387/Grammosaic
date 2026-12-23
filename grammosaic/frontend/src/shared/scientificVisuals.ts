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

/** Allocate against all raw groups, before filtering, translating or ordering the marks.
 * Mirrors category_scale in the SVG renderer. Explicit aliases keep one color. */
export function categoryScale(
  groups: readonly string[],
  namespace = "",
  keys: Record<string, string> = {},
) {
  const identity = (group: string) => Object.hasOwn(keys, group) ? keys[group] : group;
  const assigned = new Map<string, string>();
  const used = new Set<string>();
  const collisions: string[] = [];
  for (const key of [...new Set(groups.map(identity))].sort()) {
    const base = categoryColor(key, namespace);
    if (used.has(base)) collisions.push(key);
    else {
      assigned.set(key, base);
      used.add(base);
    }
  }
  const free = categoricalColors.filter((color) => !used.has(color));
  const separation = (color: string) => Math.min(...[...used].map((other) =>
    [1, 3, 5].reduce((sum, i) => sum + (
      parseInt(color.slice(i, i + 2), 16) - parseInt(other.slice(i, i + 2), 16)
    ) ** 2, 0),
  ));
  for (const key of collisions) {
    if (!free.length) break;
    const color = free.reduce((a, b) => separation(b) > separation(a) ? b : a);
    assigned.set(key, color);
    used.add(color);
    free.splice(free.indexOf(color), 1);
  }
  return (group: string) => assigned.get(identity(group)) ?? categoryColor(identity(group), namespace);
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
