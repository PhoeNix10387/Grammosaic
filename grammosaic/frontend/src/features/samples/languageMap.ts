/** Geometry only. The displayed fifth-sector cap never replaces the true 1/n. */
export function sectorPath(fraction: number | null, radius = 5.5): string {
  if (fraction === null || fraction <= 0) return "";
  if (fraction >= 1)
    return `M${radius},0A${radius},${radius} 0 1,1 ${-radius},0A${radius},${radius} 0 1,1 ${radius},0`;
  const angle = fraction * Math.PI * 2 - Math.PI / 2;
  return `M0,0L0,${-radius}A${radius},${radius} 0 ${fraction > 0.5 ? 1 : 0},1 ${Math.cos(angle) * radius},${Math.sin(angle) * radius}Z`;
}
