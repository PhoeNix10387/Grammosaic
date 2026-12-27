import type { ReactNode } from "react";
import type { ScientificReading, ResultSource } from "../../shared/api/code";
import { formatNumericText } from "../../shared/formatNumber";
import "./scientific-reading.css";
import { estimateText } from "./CompletionComparison";
import { AuxiliaryReading, isAuxiliary } from "./AuxiliaryReading";

type Item = ScientificReading["items"][number];
const impact: Record<string, string> = {
  interval: "区间",
  point: "点估计",
  calculation: "计算",
  membership: "样本",
  prediction: "预测",
  unknown: "范围待核对",
};
const valueLabels: Record<string, string> = {
  point: "估计",
  denominator: "分母",
  numerator_weight: "分子权重和",
  denominator_weight: "分母权重和",
  fit_count: "用于拟合",
  average_count: "用于平均",
  numerator: "分子",
  unit_count: "观察数",
  members: "实际成员",
  eligible: "符合条件",
  contributors: "提供对照",
  weight: "权重",
  se: "标准误",
  p: "p 值",
  groups: "分组数",
  clusters: "计算误差时用的组数",
};
const pointLimits: Record<string, string> = {
  not_estimable: "无法估计",
  no_finite_estimate: "没有有限估计",
  not_converged: "计算未收敛",
  unknown: "估计是否可用尚不明确",
};
function showValue(value: Item["values"][string]) {
  if (value == null || value === "") return "未记录";
  return formatNumericText(String(value));
}

function endpoints(item: Item) {
  const prefix = ["range_", "range_conditional_", "range_seen_"].find(
    (p) => item.values[p + "lower"] != null || item.values[p + "upper"] != null,
  );
  if (!prefix || item.kind !== "identification") return;
  const low = item.values[prefix + "lower"],
    high = item.values[prefix + "upper"];
  if (typeof low !== "number" || typeof high !== "number") return;
  return { low, high, prefix };
}

export function rangeScale(items: Item[]) {
  if (
    !items.length ||
    items.some(
      (i) =>
        i.kind !== "identification" ||
        i.unit !== items[0].unit ||
        i.target !== items[0].target,
    )
  )
    return;
  const points = items.flatMap((item) => {
    const pair = endpoints(item);
    return pair ? [pair.low, pair.high] : [];
  });
  if (!points.length) return;
  const start = Math.min(...points),
    end = Math.max(...points);
  if (start === end) return;
  return (x: number) => (100 * (x - start)) / (end - start) + "%";
}

export function ResultNumbers({
  item,
  scale,
  summary = false,
}: {
  item: Item;
  scale?: ReturnType<typeof rangeScale>;
  summary?: boolean;
}) {
  if (
    item.kind === "diagnostic" && !Object.keys(item.values).length &&
    item.diagnostics.some(d => d.affects === "calculation" && d.severity === "error")
  ) {
    // The detail already shows the reason and its source.
    return summary ? <div className="scientific-numbers"><strong>计算失败</strong></div> : null;
  }
  const completion = item.kind === "society_completion";
  const number = (val: Item["values"][string]) =>
    typeof val === "number" && (completion || item.kind === "identification")
      ? estimateText(val, item.unit)
      : showValue(val);
  if (item.kind === "identification") {
    const pair = endpoints(item);
    return (
      <div className="scientific-numbers">
        <span>{showValue(item.values.range_status)}</span>
        {pair && (
          <strong title={pair.low + " — " + pair.high}>
            {pair.low === pair.high
              ? number(pair.low)
              : number(pair.low) + " 至 " + number(pair.high)}
            {!scale && item.unit && !number(pair.low).endsWith("%")
              ? " " + item.unit
              : ""}
          </strong>
        )}
        {scale && pair && (
          <div aria-hidden="true" className="scientific-range">
            {parseFloat(scale(0)) >= 0 && parseFloat(scale(0)) <= 100 && (
              <i className="scientific-range-zero" style={{ left: scale(0) }} />
            )}
            <i
              className="scientific-range-ends"
              data-sampled={pair.prefix === "range_seen_"}
              style={{
                left: scale(pair.low),
                right: `calc(100% - ${scale(pair.high)})`,
              }}
            />
          </div>
        )}
      </div>
    );
  }
  const value = item.values;
  const limit = pointLimits[item.point_status ?? ""];
  return (
    <div className="scientific-numbers">
      {limit ? (
        <strong>{limit}</strong>
      ) : (
        value.point != null && (
          <strong title={String(value.point)}>{number(value.point)}</strong>
        )
      )}
      {item.interval_status === "reported" ? (
        <span
          title={[item.interval_method, value.lower, value.upper]
            .filter((v) => v != null)
            .join("　")}
        >
          {completion &&
            (typeof value.mass === "number"
              ? Number((value.mass * 100).toFixed(2)) + "% 区间　"
              : "区间　")}
          {number(value.lower)} 至 {number(value.upper)}
        </span>
      ) : item.interval_status === "unsupported" ? (
        <span>区间依据不足</span>
      ) : item.interval_status && item.interval_status !== "not_requested" ? (
        <span>区间不可用</span>
      ) : null}
    </div>
  );
}

function predictionScore(item: Item) {
  const { baseline_paired: baseline, loss_paired: loss, point } = item.values;
  // A bar relative to zero is meaningful only for a saved comparable loss difference.
  if (item.kind === "validation" && typeof point === "number" &&
      typeof baseline === "number" && typeof loss === "number" &&
      !pointLimits[item.point_status ?? ""] && Number.isFinite(point) &&
      Math.abs(baseline - loss - point) < 1e-9) return point;
}

export function predictionAxis(items: Item[]) {
  const first = items[0];
  if (!first?.unit || !first.target || items.length < 2 ||
    !items.every(row => row.kind === "validation" && row.unit === first.unit &&
      row.target === first.target && row.contrast === first.contrast && row.method === first.method &&
      row.focal === first.focal && row.reference === first.reference && row.weighting === first.weighting)) return;
  const points = items.map(predictionScore).filter((n): n is number => n != null);
  if (points.length < 2) return;
  const limit = Math.max(...points.map(Math.abs));
  return { unit: first.unit, limit };
}

export function PredictionComparison({item, limit}: {item: Item; limit: number}) {
  const score = predictionScore(item);
  const length = score != null && limit ? 50 * Math.abs(score) / limit : 0;
  return <>
    <span className="prediction-track" aria-hidden="true">
      {score != null && <i style={{left: (score < 0 ? 50 - length : 50) + "%", width: length + "%"}}/>}
    </span>
    <ResultNumbers item={item}/>
  </>;
}

function PredictionReading({item, open}: {item: Item; open?: (source: ResultSource) => void}) {
  const {units, supported, not_tested, baseline_paired, loss_paired, failed_folds} = item.values;
  const score = predictionScore(item);
  const members = (count: number, role: "denominator" | "untested", name: string) => {
    const sources = item.relations.filter(source => source.role === role);
    const amount = <strong>{count.toLocaleString()} 个</strong>;
    if (!open || !count || sources.length !== 1 || sources[0].row_indices?.length !== count) return amount;
    return <button type="button" aria-label={`查看${name}的 ${count} 条原始记录`}
      onClick={() => open(sources[0])}>{amount}</button>;
  };
  return <div className="prediction-explanation">
    {score != null && <p>
      可比对象上的平均误差从 <strong>{showValue(baseline_paired)}</strong> 变为 <strong>{showValue(loss_paired)}</strong>，
      {score === 0 ? "两种方法相同" : <>误差{score > 0 ? "减少" : "增加"} <strong title={String(score)}>{showValue(Math.abs(score))}</strong></>}。
    </p>}
    {typeof supported === "number" && typeof units === "number" &&
      <p>{units.toLocaleString()} 个目标中，{members(supported, "denominator", "两种方法均可比较")}可用两种方法直接比较。
        {typeof not_tested === "number" && not_tested > 0 &&
          <>{members(not_tested, "untested", "未参与检验")}未被留出检验。</>}
      </p>}
    {typeof failed_folds === "number" && failed_folds > 0 &&
      !item.diagnostics.some(issue => issue.affects === "calculation") &&
      <p className="scientific-limitation">有 {failed_folds} 次划分未能完成计算。</p>}
  </div>;
}

function RosterLimits({item}: {item: Item}) {
  const {observed, observed_events, observed_share, possible_min, possible_max,
    threshold, to_reach, to_exceed} = item.values;
  const share = (value: number) => estimateText(value, "比例");
  return <div className="completion-limits">
    {typeof observed_events === "number" && typeof observed === "number" &&
      <p>实测　有记录的社会中，<strong>{observed_events} / {observed}</strong> 符合条件
        {typeof observed_share === "number" && <>（{share(observed_share)}）</>}。</p>}
    {typeof possible_min === "number" && typeof possible_max === "number" &&
      <p>固定名单　只改变缺值，比例可在 <strong>{share(possible_min)} 至 {share(possible_max)}</strong> 之间。</p>}
    {typeof threshold === "number" && <p>
      以 <strong title={String(threshold)}>{threshold.toLocaleString("en-US", {style:"percent", minimumFractionDigits:2, maximumFractionDigits:12})}</strong> 为界
      {typeof to_reach === "number" && <>，达到该比例还需 <strong>{to_reach} 例</strong></>}
      {typeof to_exceed === "number" && <>，严格超过则还需 <strong>{to_exceed} 例</strong></>}。
    </p>}
  </div>;
}

export function ScientificDetail({
  item,
  open,
  children,
  title,
  sources,
}: {
  title?: string;
  sources?: ReactNode;
  item: Item;
  open?: (source: ResultSource) => void;
  children?: ReactNode;
}) {
  const completion = item.kind === "society_completion";
  const limits = completion && typeof item.values.possible_min === "number" &&
    typeof item.values.possible_max === "number";
  const values = Object.entries(item.values).filter(
    ([k]) =>
      !["point", "lower", "upper"].includes(k) &&
      !(
        item.kind === "identification" &&
        (k === "range_status" || (endpoints(item) && k.startsWith("range_")))
      ),
  );
  const primary = new Set([
    "observed",
    "missing",
    "eligible",
    "numerator",
    "denominator",
    "unit_count",
    "completed",
    "completed_sets",
    "unsupported",
    "failed",
    "adjustable",
    "excluded",
    "extrapolated",
    "imputed_events",
    "observed_weight_sum",
    "observed_events",
  ]);
  const prediction = item.kind === "validation";
  const auxiliary = isAuxiliary(item);
  const main = values.filter(([key, v]) => {
    if (prediction || auxiliary) return false;
    if (item.kind === "source_check") return ["cost", "additional", "expected", "separated"].includes(key);
    if (limits && ["eligible", "observed", "missing", "excluded", "unit_count", "numerator",
      "denominator", "observed_events"].includes(key)) return false;
    if (completion) return primary.has(key) && (v !== 0 ||
      ["observed", "observed_events", "imputed_events", "numerator", "missing", "adjustable"].includes(key));
    if (item.kind === "identification" || item.kind === "holdout") return true;
    return values.length <= 4 || ["numerator", "denominator", "members", "unit_count", "weight"].includes(key) ||
      (v != null && v !== 0 && ["unsupported", "failed", "excluded", "extrapolated"].includes(key));
  });
  const more = values.filter(pair => !main.includes(pair) && !(auxiliary &&
    ["held_out", "paired", "units", "fallback", "unsupported", "no_selection", "baseline", "alternative"]
      .includes(pair[0])));
  const metrics = (entries: typeof main) =>
    !!entries.length && (
      <dl>
        {entries.map(([field, v]) => (
          <div key={field}>
            <dt>
              {item.labels?.[field] ??
                valueLabels[field] ??
                item.fields[field] ??
                field}
            </dt>
            <dd title={String(v)}>
              {item.kind === "source_check" &&
              [
                "additional",
                "expected",
                "gain",
                "before_lower",
                "before_upper",
                "threshold",
              ].includes(field) &&
              typeof v === "number"
                ? estimateText(v, item.unit)
                : showValue(v)}
            </dd>
          </div>
        ))}
      </dl>
    );
  const references = item.references.map((ref, i) => (
    <p key={i}>
      {/^https?:\/\//i.test(ref.url) ? (
        <a href={ref.url} target="_blank" rel="noreferrer">
          {ref.citation}
        </a>
      ) : (
        ref.citation
      )}{" "}
      {ref.supports}
    </p>
  ));
  return (
    <article className="scientific-detail">
      <h4>{item.label}</h4>
      {item.target && item.target !== title && <p>{item.target}</p>}
      {limits && <RosterLimits item={item}/>}
      {prediction && item.method && <p>{item.method}</p>}
      {item.contrast && item.contrast !== item.label && <p>{item.contrast}</p>}
      {(item.focal || item.reference) && (
        <p>{[item.focal && "考察" + item.focal, item.reference && "参照为" + item.reference].filter(Boolean).join("，")}</p>
      )}
      {item.weighting && <p>权重规则为{item.weighting}</p>}
      {prediction && <PredictionReading item={item} open={open}/>}
      {auxiliary && <AuxiliaryReading item={item} open={open}/>}
      {item.scope && <p>{item.scope}</p>}
      {!auxiliary && (!prediction || predictionScore(item) == null || item.interval_status) && <ResultNumbers item={item} />}
      {item.interval_status === "reported" && item.interval_method && <p>{item.interval_method}</p>}
      {item.diagnostics.map((d, i) => (
        <p className={d.severity === "note" ? "scientific-note" : "scientific-limitation"} key={i}>
          {impact[d.affects] && (
            <span className="issue-impact">{impact[d.affects]}　</span>
          )}
          {d.message}
          {open && d.source && (
            <button className="text-button" onClick={() => open(d.source!)}>
              查看核查依据
            </button>
          )}
        </p>
      ))}
      {metrics(main)}
      {children}
      {(sources || more.length > 0 || (!prediction && item.method) || (item.interval_method && item.interval_status !== "reported") || references.length > 0) && (
        <details className="scientific-check">
          <summary>{auxiliary ? "核查训练范围、资料来源与概率校准" : prediction ? "核查比较依据" : "核查计算依据"}</summary>
          {sources}
          {!prediction && item.method && <p>{item.method}</p>}
          {item.interval_method && item.interval_status !== "reported" && <p>{item.interval_method}</p>}
          {auxiliary && more.some(([key]) => key === "bias" || key === "base_bias") &&
            <p>比例误差为平均预测概率减去实测比例。正值表示高估，负值表示低估。</p>}
          {metrics(more)}
          {references}
        </details>
      )}
    </article>
  );
}
