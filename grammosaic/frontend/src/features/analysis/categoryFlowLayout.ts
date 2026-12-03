type Link<Row> = { a: number; b: number; rows: Row[] };

/** Lay out the links for the displayed categories in their existing order. */
export function categoryFlowLayout<Row>(links: Link<Row>[], sources: number, targets: number, rowHeight: number) {
  const sourceTotals = Array<number>(sources).fill(0);
  const targetTotals = Array<number>(targets).fill(0);
  const weightedRow = Array<number>(targets).fill(0);
  for (const { a, b, rows } of links) {
    sourceTotals[a] += rows.length;
    targetTotals[b] += rows.length;
    weightedRow[b] += a * rows.length;
  }
  const rowCount = Math.max(sources, targets);
  let previous = -1;
  const targetSlots = targetTotals.map((count, i) => {
    const nearest = count ? Math.round(weightedRow[i] / count) : i;
    // Reserve one row per remaining target so even coincident labels remain readable.
    previous = Math.max(previous + 1, Math.min(nearest, rowCount - targets + i));
    return previous;
  });
  const scale = (rowHeight * .58) / Math.max(1, ...sourceTotals, ...targetTotals);
  const left = sourceTotals.map((count, i) => (i + .5) * rowHeight - count * scale / 2);
  const right = targetTotals.map((count, i) => (targetSlots[i] + .5) * rowHeight - count * scale / 2);
  const strokes = [...links].sort((one, two) => one.a - two.a || one.b - two.b).map(link => {
    const width = link.rows.length * scale;
    const from = left[link.a] + width / 2;
    const to = right[link.b] + width / 2;
    left[link.a] += width;
    right[link.b] += width;
    return { ...link, from, to, width };
  });
  return { targetSlots, strokes };
}
