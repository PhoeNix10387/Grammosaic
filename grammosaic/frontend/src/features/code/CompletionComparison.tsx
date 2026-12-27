import { type ScientificReading } from "../../shared/api/code";
import { formatNumber } from "../../shared/formatNumber";
import "./completion-comparison.css";

type Item = ScientificReading["items"][number];

function finite(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

// Conversion is only for explicitly fractional units. The stored values never change.
export function estimateText(n: number, unit?: string | null) {
  if (unit === "比例" || unit === "proportion") {
    const percent = n * 100;
    const short = percent.toFixed(2);
    if (Number(short) % 50 === 0 && percent !== Number(short))
      return (percent < Number(short) ? "<" : ">") + short + "%";
    return short + "%";
  }
  return Number(n.toPrecision(5)).toString();
}

function marks(item: Item) {
  const value = item.values;
  if (item.kind === "identification") {
    return {
      lo: value.range_lower,
      hi: value.range_upper,
      point: undefined,
      range: true,
    };
  }
  return {
    lo: item.interval_status === "reported" ? value.lower : undefined,
    hi: item.interval_status === "reported" ? value.upper : undefined,
    point: item.point_status === "reported" ? value.point : undefined,
    range: false,
  };
}

export function isCompletionComparison(items: Item[]) {
  return (
    items.some((row) => row.kind === "society_completion") &&
    items.every(
      (row) =>
        (row.kind === "society_completion" ||
          (row.kind === "identification" &&
            finite(row.values.range_lower) &&
            finite(row.values.range_upper))) &&
        row.target === items[0].target &&
        row.unit === items[0].unit,
    )
  );
}

export function CompletionComparison({
  items,
  filtered,
  active,
  onSelect,
  withIntervals,
  setWithIntervals,
}: {
  items: Item[];
  filtered: Item[];
  active?: Item;
  onSelect: (key: string) => void;
  withIntervals: boolean;
  setWithIntervals: (value: boolean) => void;
}) {
  const display = (n: number) => estimateText(n, items[0].unit);
  const canCompareIntervals = items.some(
    (i) => i.kind === "society_completion" && i.interval_status === "reported",
  );
  const values = items.flatMap((row) => {
    const { lo, hi, point, range } = marks(row);
    return (range || withIntervals ? [lo, hi, point] : [point]).filter(finite);
  });
  const start = Math.min(...values),
    end = Math.max(...values);
  const span = end - start;
  const position = (n: number) =>
    (span > 0 ? 4 + (92 * (n - start)) / span : 50) + "%";
  const hasRange = items.some((i) => i.kind === "identification");
  const estimates = items.filter(i => i.kind === "society_completion");
  const threshold = estimates[0]?.values.threshold;
  const marker = finite(threshold) && threshold >= start && threshold <= end &&
    estimates.every(i => i.values.threshold === threshold) ? threshold : undefined;
  const original = active?.kind === "society_completion" && finite(active.values.eligible)
    ? active : items.find((i) => i.kind === "society_completion");
  const { eligible, observed, missing, excluded } = original?.values ?? {};
  return (
    <div className="completion-comparison">
      {finite(eligible) && finite(observed) && finite(missing) && (
        <p className="completion-roster">
          {eligible} 个适用社会中，{observed} 个有记录，{missing} 个缺值。
          {finite(excluded) &&
            excluded > 0 &&
            "另有 " + excluded + " 个不在估计范围内。"}
        </p>
      )}
      {canCompareIntervals && (
        <div className="completion-switch" role="group" aria-label="显示范围">
          <button
            type="button"
            aria-pressed={!withIntervals}
            onClick={() => setWithIntervals(false)}
          >
            缺值的影响
          </button>
          <button
            type="button"
            aria-pressed={withIntervals}
            onClick={() => setWithIntervals(true)}
          >
            加入抽样区间
          </button>
        </div>
      )}
      {hasRange && (
        <p className="completion-explainer">
          {withIntervals
            ? "抽样区间还考虑样本变化带来的误差，可能超出固定名录的取值范围。"
            : "固定这份名录，只改变缺值的取值。斜纹表示在给定假设下可能达到的范围。"}
        </p>
      )}
      <div className="completion-key">
        <span>
          <i className={withIntervals ? undefined : "is-point"} />
          {withIntervals ? "估计与区间" : "估计"}
        </span>
        {hasRange && (
          <span>
            <i className="is-range" />
            缺口允许的范围
          </span>
        )}
        {marker != null && <span><i className="is-threshold"/>界值 {display(marker)}</span>}
        {items[0]?.unit && <span>{items[0].unit}</span>}
      </div>
      {values.length > 0 && span > 0 && (
        <div className="completion-axis" aria-hidden="true">
          <span>{display(start)}</span>
          <span>{display(start + span / 2)}</span>
          <span>{display(end)}</span>
        </div>
      )}
      <div className="scientific-list" aria-label="社会资料估计方案">
        {filtered.map((item) => {
          const { lo, hi, point, range } = marks(item);
          const { observed, eligible, unsupported, completed, mass } =
            item.values;
          const interval = finite(lo) && finite(hi);
          return (
            <button
              key={item.key}
              type="button"
              aria-pressed={item === active}
              onClick={() => onSelect(item.key)}
            >
              <span className="completion-row">
                <span>{item.label}</span>
                <strong title={finite(point) ? String(point) : undefined}>
                  {range && interval
                    ? display(lo) + " 至 " + display(hi)
                    : finite(point)
                      ? display(point)
                      : "无法估计"}
                </strong>
              </span>
              {(interval || finite(point)) && (
                <span className="completion-rail" aria-hidden="true">
                  {start < 0 && end > 0 && (
                    <i
                      className="completion-zero"
                      style={{ left: position(0) }}
                    />
                  )}
                  {interval && (range || withIntervals) && (
                    <i
                      className={
                        range ? "completion-bound" : "completion-interval"
                      }
                      style={{
                        left: position(lo),
                        right: "calc(100% - " + position(hi) + ")",
                      }}
                    />
                  )}
                  {marker != null && <i className="completion-threshold" style={{left: position(marker)}}/>}
                  {finite(point) && (
                    <i
                      className="completion-point"
                      style={{ left: position(point) }}
                    />
                  )}
                </span>
              )}
              <small>
                {range
                  ? "只改变缺失记录的取值"
                  : finite(unsupported) && unsupported > 0
                    ? unsupported +
                      " 个社会缺少支持" +
                      (finite(point) ? "，仅估计部分对象" : "")
                    : finite(completed) && completed > 0
                      ? "补值 " +
                        completed +
                        " 个社会" +
                        (finite(item.values.completed_sets)
                          ? "，共 " + item.values.completed_sets + " 份情景"
                          : "")
                      : finite(item.values.observed_weight_sum)
                        ? "实际记录 " +
                          observed +
                          " 个，权重合计 " +
                          formatNumber(item.values.observed_weight_sum)
                        : finite(item.values.possible_min) && finite(item.values.numerator)
                          ? "只用实测记录"
                          : finite(observed) && finite(eligible)
                            ? "已记录 " + observed + " / " + eligible
                            : ""}
                {!range && interval && withIntervals && (
                  <span>
                    {finite(mass) ? formatNumber(mass * 100) + "% " : ""}
                    {display(lo)} 至 {display(hi)}
                  </span>
                )}
                {!range && !interval && withIntervals && finite(point) && (
                  <span>区间依据不足</span>
                )}
              </small>
            </button>
          );
        })}
      </div>
    </div>
  );
}
