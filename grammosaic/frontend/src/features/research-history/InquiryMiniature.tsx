import { Fragment, useEffect, useState } from "react";
import { codeApi, type NativeView } from "../../shared/api/code";
import { categoryScale, plotColors } from "../../shared/scientificVisuals";
import { Icon } from "../../shared/Icon";
import { chartPercentUnit, formatNumber, formatPoints } from "../../shared/formatNumber";
import type { Analysis, Contrast, Fact, Visit } from "./inquiryLayout";

type Figure = NonNullable<Analysis["figures"]>[number];
type Props = { fact: Fact; visit: Visit };
const points = (n: number) => formatPoints(100 * n).replace(/^-/, "−");
const percent = (n: number) => points(n) + "%";

function Rates({ c, open }: { c: Contrast; open: () => void }) {
  const rows = c.reference ? [c.focal, c.reference] : [c.focal];
  const dots = !c.weighting && rows.every((g) => Number(g.denominator) <= 72);
  return (
    <button
      type="button"
      className="graph-rates"
      data-weighted={c.weighting ? true : undefined}
      onClick={open}
      data-evidence={"comparison/" + c.index}
      aria-label={c.outcome + "，查看" + c.scope + "的分子、分母与来源"}
      aria-description={rows
        .map((r) => r.label + " " + (c.weighting ? percent(r.rate) : r.numerator + "/" + r.denominator))
        .join("，")}
      title={c.scope + (c.weighting ? "，" + c.weighting : "")}
    >
      {rows.map((row) => (
        <span key={row.label} className="graph-rate">
          <span title={row.label}>{row.label}</span>
          {dots ? (
            <span
              className="graph-dots"
              aria-hidden="true"
              style={{
                gridTemplateColumns:
                  "repeat(" +
                  Math.min(
                    24,
                    Math.max(...rows.map((r) => Math.ceil(+r.denominator / Math.ceil(+r.denominator / 24)))),
                  ) +
                  ", 1fr)",
              }}
            >
              {Array.from({ length: +row.denominator }, (_, i) => (
                <i key={i} className={i < +row.numerator ? "yes" : ""} />
              ))}
            </span>
          ) : (
            <span className="graph-meter">
              <i style={{ width: 100 * row.rate + "%" }} />
            </span>
          )}
          <span title={percent(row.rate)}>
            {c.weighting ? percent(row.rate) : row.numerator + "/" + row.denominator}
          </span>
        </span>
      ))}
      <small>
        <i />
        {c.outcome}
        {dots && rows.some(r => Number(r.numerator) < Number(r.denominator)) && (
          <>
            <i className="graph-remainder" />
            其余
          </>
        )}
        {c.weighting && "（加权）"}
        <Icon name="chevron-right" size={14} />
      </small>
    </button>
  );
}

// Only compare contrasts with the same direction, outcome, and weighting.
// The badges describe signs of observed differences, never significance tests.
export function InquiryMiniature({ fact, visit }: Props) {
  const values = fact.comparisons ?? [];
  if (!values.length) return null;
  const first = values[0];
  function open(c: Contrast) {
    visit(
      {
        kind: "evidence",
        id: fact.id,
        location: {
          kind: "record",
          id: fact.id,
          pointer: "/key_comparisons/" + c.index,
        },
      },
      c.scope,
    );
  }
  const comparable = values.every(
    (c) =>
      c.reference &&
      c.difference != null &&
      c.outcome === first.outcome &&
      c.focal.label === first.focal.label &&
      c.reference?.label === first.reference?.label &&
      c.weighting === first.weighting,
  );
  if (!comparable || values.length === 1) return <Rates c={first} open={() => open(first)} />;
  const label = first.focal.label + "与" + first.reference!.label + "相差的百分点";
  if (values.length === 2)
    return (
      <div className="graph-shift">
        {values.map((c) => (
          <button
            type="button"
            key={c.index}
            data-evidence={fact.id + "/" + c.index}
            title={c.outcome + "，" + c.scope + "，" + label}
            onClick={() => open(c)}
          >
            <b>{points(c.difference!)}</b>
            <span>{c.scope}</span>
          </button>
        ))}
        <span className="graph-between">
          <Icon name="arrow-right" size={16} />
        </span>
        <small>
          {label}
          {first.weighting && "（加权）"}
        </small>
      </div>
    );
  const groups = [
    [1, "较高", "↑"],
    [0, "持平", "="],
    [-1, "较低", "↓"],
  ] as const;
  return (
    <div className="graph-signs">
      <div>
        {groups.map(([sign, name, icon]) => {
          const items = values.filter((c) => Math.sign(c.difference!) === sign);
          return (
            items.length > 0 && (
              <div key={name} style={{ flexGrow: items.length }}>
                {values.length <= 10 ? (
                  items.map((c) => (
                    <button
                      type="button"
                      key={c.index}
                      data-sign={sign}
                      data-evidence={fact.id + "/" + c.index}
                      title={c.scope + "，" + label + " " + points(c.difference!)}
                      aria-label={c.scope + "，" + first.focal.label + name + "，查看原始比较"}
                      onClick={() => open(c)}
                    >
                      {icon}
                    </button>
                  ))
                ) : (
                  <span data-sign={sign}>{icon}</span>
                )}
                <span>
                  {items.length} 组{name}
                </span>
              </div>
            )
          );
        })}
      </div>
      <small>
        {first.focal.label}相对{first.reference!.label}的{first.weighting && "加权"}比例
      </small>
    </div>
  );
}

export function ComparisonDirectory({ fact, visit }: Props) {
  if (!fact.comparisons?.length) return null;
  return (
    <div className="graph-measures">
      {fact.comparisons.map((c) => (
        <button
          type="button"
          key={c.index}
          data-evidence={fact.id + "/" + c.index}
          onClick={() =>
            visit(
              {
                kind: "evidence",
                id: fact.id,
                location: {
                  kind: "record",
                  id: fact.id,
                  pointer: "/key_comparisons/" + c.index,
                },
              },
              c.outcome,
            )
          }
        >
          <strong>
            {c.scope}　{c.outcome}
          </strong>
          {[c.focal, c.reference].map(
            (g) =>
              g && (
                <span key={g.label}>
                  {g.label}　{c.weighting ? "权重和 " : ""}
                  {g.numerator}/{g.denominator}（{percent(g.rate)}）
                </span>
              ),
          )}
          {c.weighting && <span>按权重和计算　{c.weighting}</span>}
          <Icon name="chevron-right" size={16} />
        </button>
      ))}
    </div>
  );
}

// The only valid mark match is through the original row identity. Counts, labels
// and display order can all coincide across different selections.
function figureMark(view: NativeView, run: string, index: number) {
  const source = view.chart.source;
  const hits = view.selections?.filter((mark) =>
    mark.sources.some(
      (s) =>
        !s.sample_members && !("upload" in s) &&
        s.artifact_name === source.artifact_name &&
        (s.run_id ?? run) === (source.run_id ?? run) &&
        s.row_indices.length === 1 &&
        s.row_indices[0] === view.row_indices[index],
    ),
  );
  return hits?.length === 1 ? hits[0] : undefined;
}

export function previewIntervals(view: NativeView, run: string) {
  const { chart, rows, columns, interval_guide: guide } = view;
  if (
    chart.kind !== "point_interval" ||
    chart.group ||
    !rows.length ||
    rows.length > 6 ||
    !chart.lower ||
    !chart.upper
  )
    return;
  const [x, y, l, h] = [chart.x, chart.y, chart.lower, chart.upper].map((k) => columns.indexOf(k));
  if ([x, y, l, h].some((i) => i < 0)) return;
  const items = rows.map((row, i) => {
    const [estimate, low, high] = [y, l, h].map((j) => (row[j]?.trim() ? Number(row[j]) : NaN));
    return {
      label: chart.category_labels?.[row[x]] || row[x],
      estimate,
      low,
      high,
      mark: figureMark(view, run, i),
    };
  });
  if (
    items.some((p) => !p.label || ![p.low, p.high, p.estimate].every(Number.isFinite) || p.high < p.low) ||
    new Set(items.map((p) => p.label)).size !== items.length
  )
    return;
  const values = items.flatMap((p) => [p.low, p.high, p.estimate]);
  if (guide?.equality != null) values.push(guide.equality);
  const left = Math.min(...values),
    right = Math.max(...values);
  const at = (n: number) => (left === right ? 50 : 4 + (92 * (n - left)) / (right - left));
  return { items, guide, at };
}

export function previewBars(view: NativeView, run: string) {
  const { chart, columns, rows } = view;
  if (chart.kind !== "bar" || !rows.length || rows.length > (chart.group ? 56 : 8)) return;
  const x = columns.indexOf(chart.x),
    y = columns.indexOf(chart.y);
  const g = chart.group ? columns.indexOf(chart.group) : -1;
  const bars = rows.map((row, i) => {
    const mark = figureMark(view, run, i);
    return {
      label: row[x],
      value: row[y]?.trim() ? Number(row[y]) : NaN,
      group: row[g],
      mark,
    };
  });
  if (bars.some((b) => !b.label || !Number.isFinite(b.value) || b.value < 0 || (chart.group && !b.group)))
    return;
  const labels = [...new Set([...(chart.category_order ?? []), ...bars.map((b) => b.label)])];
  const groups = [...new Set([...(chart.group_order ?? []), ...bars.map((b) => b.group)])];
  // A missing group is not a measured zero.
  if (
    (chart.group && groups.length !== 2 && (labels.length > 4 || groups.length > 4)) ||
    new Set(bars.map((b) => JSON.stringify([b.label, b.group]))).size !== bars.length ||
    bars.length !== labels.length * groups.length
  )
    return;
  bars.sort(
    (a, b) =>
      labels.indexOf(a.label) - labels.indexOf(b.label) || groups.indexOf(a.group) - groups.indexOf(b.group),
  );
  const scale =
    chart.measure?.unit === "percent" || chartPercentUnit(chart.y_label ?? "") === "%"
      ? 100
      : chart.measure?.unit === "fraction"
        ? 1
        : 0;
  return { bars, groups, labels, max: Math.max(scale, ...bars.map((b) => b.value)) };
}

export function FigurePreview({
  figure,
  heading,
  comparison,
  research,
  visit,
}: {
  figure: Figure;
  heading?: string;
  comparison?: Fact;
  research?: string;
  visit: Visit;
}) {
  const [value, set] = useState<NativeView | null>();
  const { run_id: id, artifact_name: name, title } = figure;
  const readable = !!research && name.endsWith(".view.json");
  const waiting = readable && value === undefined;
  useEffect(() => {
    if (!readable) return;
    const controller = new AbortController();
    codeApi
      .view(research, id, name, controller.signal)
      .then((v) => {
        if (!controller.signal.aborted) set(v);
      })
      .catch(() => {
        if (!controller.signal.aborted) set(null);
      });
    return () => controller.abort();
  }, [research, id, name, readable]);
  const preview = value && previewBars(value, id);
  const intervals = value && previewIntervals(value, id);
  const comparisonOnly = !waiting && !preview && !intervals && !!comparison?.comparisons?.length;
  const chart = value?.chart;
  const source = chart?.source;
  const sourceTable = source && {
    kind: "code" as const,
    id: source.run_id ?? id,
    artifact_name: source.artifact_name,
  };
  const matrix = preview && preview.labels.length <= 4;
  const open = (key?: string) =>
    visit(
      {
        kind: "code",
        id,
        artifact_name: name,
        ...(key ? { selection_ids: [key] } : {}),
      },
      title,
    );
  const color = categoryScale(preview?.groups ?? [], chart?.color_namespace, chart?.group_keys);
  const width = (v: number) => (preview?.max ? (100 * v) / preview.max : 0) + "%";
  const formatBar =
    chartPercentUnit(chart?.y_label || chart?.y || "") ||
    /[，,]\s*百分点[）)]$/.test(chart?.y_label ?? "") ||
    chart?.measure?.unit === "percentage_points" ||
    chart?.measure?.unit === "percent"
      ? formatPoints
      : formatNumber;
  return (
    <div className="graph-chart">
      {waiting && (
        <div className="graph-chart-wait" role="status">
          正在读取原图…
        </div>
      )}
      {comparisonOnly && <InquiryMiniature fact={comparison!} visit={visit} />}
      {preview && chart && !chart.group && (
        <div className="graph-bar-axes">
          <span>{chart.x_label || chart.x}</span>
          <span>{chart.y_label || chart.y}</span>
        </div>
      )}
      {intervals && chart && (
        <div className="graph-intervals">
          <strong>{chart.y_label || chart.y}</strong>
          {intervals.items.map((p) => (
            <button
              type="button"
              key={p.label}
              onClick={() => open(p.mark?.id)}
              title={p.label + "，" + p.estimate + "（" + p.low + " 至 " + p.high + "）"}
            >
              <span>{p.label}</span>
              <span>
                {formatBar(p.estimate)}{" "}
                <small>
                  （{formatBar(p.low)} 至 {formatBar(p.high)}）
                </small>
              </span>
              <i aria-hidden="true">
                {intervals.guide?.equality != null && (
                  <em style={{ left: intervals.at(intervals.guide.equality) + "%" }} />
                )}
                <i
                  style={{
                    left: intervals.at(p.low) + "%",
                    width: intervals.at(p.high) - intervals.at(p.low) + "%",
                  }}
                />
                <b style={{ left: intervals.at(p.estimate) + "%" }} />
              </i>
            </button>
          ))}
          <small>
            {intervals.guide
              ? "横线为" +
                intervals.guide.interval +
                (intervals.guide.equality != null ? "，虚线表示无差异" : "")
              : "点为估计值，横线为原图区间"}
          </small>
        </div>
      )}
      {preview &&
        chart &&
        (chart.group ? (
          <>
            <div
              className={matrix ? "graph-matrix" : "graph-paired"}
              style={
                matrix
                  ? {
                      gridTemplateColumns: `minmax(0, 1.5fr) repeat(${preview.groups.length}, minmax(0, 1fr))`,
                    }
                  : undefined
              }
            >
              {matrix && (
                <>
                  <span />
                  {preview.groups.map((g) => (
                    <span key={g} title={chart.group_labels?.[g] ?? g}>
                      {chart.group_labels?.[g] ?? g}
                    </span>
                  ))}
                </>
              )}
              {preview.bars.map((bar) => {
                const label =
                  (chart.category_labels?.[bar.label] ?? bar.label) +
                  "　" +
                  (chart.group_labels?.[bar.group] ?? bar.group) +
                  "　" +
                  (chart.y_label || chart.y) +
                  " " +
                  formatBar(bar.value);
                const row = chart.category_labels?.[bar.label] ?? bar.label;
                return (
                  <Fragment key={JSON.stringify([bar.group, bar.label])}>
                    {matrix && bar.group === preview.groups[0] && <span title={row}>{row}</span>}
                    <button
                      type="button"
                      data-evidence={JSON.stringify([id, name, bar.group, bar.label])}
                      aria-label={label}
                      title={label}
                      onClick={() => open(bar.mark?.id)}
                    >
                      {matrix && <span>{formatBar(bar.value)}</span>}
                      <i
                        style={{
                          [matrix ? "width" : "height"]: width(bar.value),
                          background: color(bar.group),
                        }}
                      />
                    </button>
                  </Fragment>
                );
              })}
            </div>
            {!matrix && (
              <div className="graph-key">
                {preview.groups.map((group) => (
                  <span key={group}>
                    <i style={{ background: color(group) }} />
                    {chart.group_labels?.[group] ?? group}
                  </span>
                ))}
              </div>
            )}
          </>
        ) : (
          preview.bars.map((bar) => {
            const label = chart.category_labels?.[bar.label] ?? bar.label;
            return (
              <button
                type="button"
                key={bar.label}
                className="graph-rate"
                data-evidence={JSON.stringify([id, name, bar.label])}
                title={bar.mark?.label ?? label}
                onClick={() => open(bar.mark?.id)}
              >
                <span>{label}</span>
                <span className="graph-meter">
                  <i
                    style={{
                      width: width(bar.value),
                      background: plotColors.estimate,
                    }}
                  />
                </span>
                <span>{formatBar(bar.value)}</span>
              </button>
            );
          })
        ))}
      <div className="graph-original-links">
        {preview && chart?.group && <span>{chart.y_label || chart.y}</span>}
        <button
          className="graph-chart-link"
          data-evidence={JSON.stringify([id, name])}
          type="button"
          title={title}
          onClick={() => open()}
        >
          <Icon name="chart" size={15} />
          <span>{preview || intervals || waiting || title === heading ? "打开原图" : title}</span>
          <Icon name="chevron-right" size={14} />
        </button>
        {sourceTable ? (
          <button
            type="button"
            className="graph-table"
            title={sourceTable.artifact_name}
            data-evidence={JSON.stringify(sourceTable)}
            onClick={() => visit(sourceTable, sourceTable.artifact_name)}
          >
            <Icon name="table" size={14} />
            打开原表
            <Icon name="chevron-right" size={13} />
          </button>
        ) : null}
      </div>
    </div>
  );
}
