// Display geometry only: keep the saved estimates unchanged.
export function oddsRatioScale(values: number[]) {
  const logs = values
    .filter((value) => Number.isFinite(value) && value > 0)
    .map((value) => Math.log10(value));
  const low = Math.floor(Math.min(-1, ...logs));
  const high = Math.ceil(Math.max(1, ...logs));
  const step = Math.max(1, Math.ceil((high - low) / 4));
  const ticks: number[] = [];
  for (
    let exponent = Math.ceil(low / step) * step;
    exponent <= high;
    exponent += step
  )
    ticks.push(exponent);
  return {
    low,
    high,
    ticks,
    position: (exponent: number) =>
      48 + ((exponent - low) / (high - low)) * 464,
    x: (value: number) => 48 + ((Math.log10(value) - low) / (high - low)) * 464,
  };
}

export function oddsRatioTick(exponent: number) {
  return Math.abs(exponent) < 4 ? String(10 ** exponent) : `1e${exponent}`;
}
