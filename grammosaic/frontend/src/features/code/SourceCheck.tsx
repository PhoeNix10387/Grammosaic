import { useEffect, useState } from "react";
import {
  codeApi,
  type ResultSource,
  type ScientificReading,
} from "../../shared/api/code";
import { estimateText } from "./CompletionComparison";
import "./source-check.css";

type Item = ScientificReading["items"][number];
type Range = {
  lower: number | null;
  upper: number | null;
  direction: "above" | "below" | "equal" | "unresolved";
  undefined: number;
};
type Check = {
  name: string;
  keys: string[];
  group: string;
  access: string;
  cost: number;
};
type CheckDetails = {
  cost_unit: string;
  facts: { key: string; note: string; rows: number[] }[];
  detail: {
    checks: Check[];
    before: Range;
    threshold: number;
    trajectory: Range[];
    fixed_keys: string[];
    outcomes: (Range & {
      answer: Record<string, unknown>;
      probability?: number;
      explanations?: string[];
    })[];
    history: {
      facts: Record<string, unknown>;
      status: string;
      source: string;
      note: string;
      check: string;
    }[];
  };
};
const statusNames: Record<string, string> = {
  adopted: "已采用",
  proposed: "待确认",
  unavailable: "未取得",
  conflict: "有冲突",
  uncertain: "无法判定",
};
const verdict = {
  above: "高于",
  below: "低于",
  equal: "等于",
  unresolved: "尚不能确定",
};

function quantity(x: number, item: Item, change = false) {
  if (change && (item.unit === "比例" || item.unit === "proportion"))
    return estimateText(x * 100) + " 个百分点";
  const text = formatBound(x, item);
  return text.endsWith("%") ? text : text + (item.unit ? " " + item.unit : "");
}

function formatBound(x: number, item: Item) {
  if (item.unit === "个百分点" && Math.abs(x) >= 0.01)
    return Number(x.toFixed(2)).toString();
  return estimateText(x, item.unit);
}

export function CheckGain({ item }: { item: Item }) {
  const { gain, newly_decisive, answers } = item.values;
  return (
    <div className="scientific-numbers">
      <strong>
        {typeof gain === "number"
          ? "至少缩窄 " + quantity(gain, item, true)
          : "缩窄量未确定"}
      </strong>
      {typeof newly_decisive === "number" && typeof answers === "number" && (
        <span>
          {answers} 种回答中有 {newly_decisive} 种能让判断明确
        </span>
      )}
    </div>
  );
}

function describe(r: Range, item: Item) {
  if (r.lower == null || r.upper == null)
    return r.undefined + " 种情形无法计算";
  if (r.lower === r.upper) return quantity(r.lower, item);
  return formatBound(r.lower, item) + " 至 " + quantity(r.upper, item);
}

function readable(v: CheckDetails) {
  const d = v?.detail;
  const bound = (r: Range) =>
    r &&
    (r.lower == null || Number.isFinite(r.lower)) &&
    (r.upper == null || Number.isFinite(r.upper)) &&
    Object.hasOwn(verdict, r.direction);
  return (
    Array.isArray(d?.outcomes) &&
    bound(d.before) &&
    Number.isFinite(d.threshold) &&
    Array.isArray(d.checks) &&
    d.checks.every((c) => Array.isArray(c?.keys)) &&
    Array.isArray(v.facts) &&
    v.facts.every((f) => Array.isArray(f?.rows)) &&
    d.outcomes.every(
      (r) =>
        bound(r) &&
        r.answer &&
        (!r.explanations || Array.isArray(r.explanations)),
    ) &&
    Array.isArray(d.history) &&
    Array.isArray(d.trajectory) &&
    d.trajectory.every(bound) &&
    d.trajectory.length === d.history.length + 1
  );
}

export function SourceCheck({
  research,
  item,
  open,
}: {
  research: string;
  item: Item;
  open: (source: ResultSource) => void;
}) {
  const [data, setData] = useState<CheckDetails>();
  const [error, setError] = useState(false);
  const [page, setPage] = useState(0);
  const src = item.source;
  useEffect(() => {
    const controller = new AbortController();
    setError(false);
    setData(undefined);
    setPage(0);
    codeApi
      .part(
        research,
        src.run_id,
        src.artifact_name,
        src.pointer ?? "",
        controller.signal,
      )
      .then(({ value }) => {
        if (controller.signal.aborted) return;
        const v = value as CheckDetails;
        if (!readable(v)) throw new Error("Invalid verification record");
        setData(v);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError(true);
      });
    return () => controller.abort();
  }, [research, src]);
  if (error)
    return <p role="alert">无法读取查证方案。可打开下方原始结果核对。</p>;
  if (!data) return <p role="status">正在读取可能的回答…</p>;
  const d = data.detail;
  const origin = item.relations.find((s) => s.role === "uncertain");
  const t = d.threshold;
  const [lo, hi] = d.outcomes.reduce(
    ([a, b], r) => [Math.min(a, r.lower ?? t), Math.max(b, r.upper ?? t)],
    [Math.min(d.before.lower ?? t, t), Math.max(d.before.upper ?? t, t)],
  );
  const answers = (entries: Record<string, unknown>) =>
    Object.entries(entries)
      .map(([key, v]) => {
        const action = d.checks.find(
          (c) => c.keys.length === 1 && c.keys[0] === key,
        );
        return (action?.name ?? key) + " = " + String(v);
      })
      .join("，");
  const position = (x: number) =>
    (hi === lo ? 50 : (100 * (x - lo)) / (hi - lo)) + "%";
  const start = page * 8;
  return (
    <div className="source-check">
      <p>
        当前范围 <b>{describe(d.before, item)}</b>。判断阈值为{" "}
        {quantity(t, item)}。
      </p>
      {data.facts.map((f) => (
        <div className="check-fact" key={f.key}>
          <span>
            {f.note || f.key}
            {d.fixed_keys?.includes(f.key) && "（已采用）"}
          </span>
          {origin && f.rows.length > 0 && (
            <button
              type="button"
              className="text-button"
              onClick={() => open({ ...origin, row_indices: f.rows })}
            >
              查看原记录
            </button>
          )}
        </div>
      ))}
      <h5>如果取得明确回答</h5>
      <p className="check-guide">横线表示仍然可能的范围，竖线标出判断阈值。</p>
      {d.outcomes.slice(start, start + 8).map((r, i) => {
        const clear = r.direction !== "unresolved";
        return (
          <button
            type="button"
            className="check-option"
            key={i}
            onClick={() =>
              open({
                ...src,
                pointer:
                  (src.pointer ?? "") + "/detail/outcomes/" + (start + i),
              })
            }
          >
            <span>{answers(r.answer)}</span>
            <span className="check-outcome" data-resolved={clear}>
              {verdict[r.direction]}
              {clear && " " + estimateText(t, item.unit)}
            </span>
            {r.lower != null && r.upper != null && (
              <span className="check-range" aria-hidden="true">
                <i
                  style={{
                    left: position(r.lower),
                    right: "calc(100% - " + position(r.upper) + ")",
                  }}
                />
                <b style={{ left: position(t) }} />
              </span>
            )}
            <span>{describe(r, item)}</span>
            {r.probability != null && (
              <small>假设下概率 {estimateText(r.probability, "比例")}</small>
            )}
            {r.explanations && (
              <small>仍可能的解释为 {r.explanations.join("、")}</small>
            )}
          </button>
        );
      })}
      {d.outcomes.length > 8 && (
        <div className="scientific-toolbar">
          <button
            type="button"
            disabled={!page}
            onClick={() => setPage(page - 1)}
          >
            上一页
          </button>
          <span>
            第 {start + 1} 至 {Math.min(start + 8, d.outcomes.length)} 种，共{" "}
            {d.outcomes.length} 种
          </span>
          <button
            type="button"
            disabled={start + 8 >= d.outcomes.length}
            onClick={() => setPage(page + 1)}
          >
            下一页
          </button>
        </div>
      )}
      <h5>拟查来源</h5>
      {d.checks.map((c) => (
        <div className="check-source" key={c.name}>
          <strong>{c.name}</strong>
          <span>
            {[c.group, c.access, c.cost + " " + data.cost_unit]
              .filter(Boolean)
              .join("，")}
          </span>
        </div>
      ))}
      {d.history.length > 0 && (
        <>
          <h5>实际核查记录</h5>
          <ol>
            {d.history.map((h, i) => (
              <li key={i}>
                <b>{statusNames[h.status] ?? h.status}</b> {h.check}{" "}
                {/^https?:\/\//i.test(h.source) ? (
                  <a href={h.source} target="_blank" rel="noreferrer">
                    来源原件
                  </a>
                ) : (
                  h.source
                )}
                <div>{h.note}</div>
                {h.facts && Object.keys(h.facts).length > 0 && (
                  <div>{answers(h.facts)}</div>
                )}
                {h.status === "adopted" && d.trajectory[i + 1] ? (
                  <div>
                    {describe(d.trajectory[i], item)} →{" "}
                    {describe(d.trajectory[i + 1], item)}
                  </div>
                ) : (
                  <small>范围未变</small>
                )}
              </li>
            ))}
          </ol>
        </>
      )}
    </div>
  );
}
