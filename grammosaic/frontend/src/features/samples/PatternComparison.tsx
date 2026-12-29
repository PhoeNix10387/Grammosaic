import { languageCountUnit } from "./sampleReasons";
import { useMemo, useState } from "react";
import type { ExplorationResult } from "../../shared/api/workspace";
import { matchesPattern } from "./explorationMap";
import {
  combinationName,
  fullScope,
  inside,
  labelColumns,
  n,
  patternDimensions,
  patternFocus,
  percentage,
  type MissingScope,
  type PatternContext,
} from "./patternComparison";
import "./pattern-comparison.css";

type Reasons = Record<string, string>;

function shortLabel(label: string) {
  return label.length > 22 ? label.slice(0, 22) + "…" : label;
}

function Strip({
  numerator,
  denominator,
  missing = false,
}: {
  numerator: number;
  denominator: number;
  missing?: boolean;
}) {
  return (
    <span className="pattern-strip" aria-hidden="true">
      <i
        style={{
          width: denominator ? (100 * numerator) / denominator + "%" : 0,
        }}
        data-gap={missing || undefined}
      />
    </span>
  );
}

export function PatternComparison({
  value,
  name,
  context,
  pattern,
}: {
  value: ExplorationResult["descriptive"];
  name: (id: string) => string;
  context: PatternContext;
  pattern?: Reasons | null;
}) {
  const scope = context.scope ?? fullScope;
  const [by, setBy] = useState<string>();
  const [metric, setMetric] = useState<"count" | "rate">("rate");
  const [query, setQuery] = useState("");
  const columns = value.sample_column_ids?.length
    ? value.sample_column_ids
    : value.sample_variables;
  const labels = labelColumns(value, name);
  const unit =
    value.candidate_unit === "original_language" ? languageCountUnit : "个社会";
  const dimensions = useMemo(
    () => patternDimensions(value, context.observations),
    [value, context.observations],
  );
  const dimension =
    dimensions.find((d) => d.key === (scope.group?.dimension ?? by)) ??
    dimensions[0];
  const possible = (p: Reasons) => inside(p, columns, scope);
  const rows = [
    { reasons: {}, units: value.common_units },
    ...value.missing_patterns,
  ];
  const base = rows.reduce(
    (sum, p) => sum + (possible(p.reasons) ? p.units : 0),
    0,
  );
  const lookingAt = pattern ?? {};
  const selected = rows.find(
    (row) =>
      Object.keys(row.reasons).length === Object.keys(lookingAt).length &&
      Object.keys(lookingAt).every((id) => row.reasons[id] === lookingAt[id]),
  );
  const outside = !possible(lookingAt);
  const describe = (p: Reasons) => combinationName(p, columns, labels);
  const select = (p: Reasons | null, next: MissingScope) => {
    if (!p) return context.change(null, next, []);
    const focus = patternFocus(value, dimensions, next, p, labels);
    context.change(p, next, focus.keys, focus.label);
  };
  const grouped = (dimension?.groups ?? [])
    .map((group) => ({
      ...group,
      total: group.sites.filter((s) => possible(s.reasons ?? {})).length,
      count: group.sites.filter((s) => matchesPattern(s, lookingAt)).length,
    }))
    .sort((a, b) => {
      const score = (r: typeof a) =>
        metric === "count" ? r.count : r.total ? r.count / r.total : -1;
      return (
        score(b) - score(a) ||
        b.count - a.count ||
        b.total - a.total ||
        a.label.localeCompare(b.label)
      );
    });
  const max = Math.max(...grouped.map((row) => row.count), 1);
  const groups = grouped.filter((g) =>
    g.label.toLowerCase().includes(query.trim().toLowerCase()),
  );
  const ref =
    scope.base === "column"
      ? "col" + columns.indexOf(scope.column_id!)
      : scope.base;
  const resetGroup = { ...scope, group: null };
  return (
    <section className="pattern-reading" aria-label="对照缺失组合与分组">
      <div className="pattern-standfirst">
        <h3>
          {columns.length === 2 ? "两项都可用" : "全部可用"}
          {base > 0 && <strong>{percentage(value.common_units, base)}</strong>}
          <span>
            {n(value.common_units)} / {n(base)} {unit}
          </span>
        </h3>
        <label>
          参照
          <select
            aria-label="缺失参照"
            value={ref}
            onChange={(e) => {
              const v = e.target.value;
              const next: MissingScope =
                v === "all" || v === "any"
                  ? { base: v }
                  : { base: "column", column_id: columns[Number(v.slice(3))] };
              select(pattern ?? null, { ...next, group: scope.group });
            }}
          >
            <option value="all">全部候选（{n(value.candidate_units)}）</option>
            <option value="any">至少一项可用</option>
            {columns.map((id, i) => (
              <option key={id} value={"col" + i} title={name(id)}>
                {shortLabel(labels[i])} 可用
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="pattern-panes">
        <div>
          <h4>
            记录组合<span>每个对象只计一次</span>
          </h4>
          <div className="pattern-scroll">
            {rows.map((row) => {
              const inBase = possible(row.reasons);
              return (
                <button
                  key={JSON.stringify(row.reasons)}
                  type="button"
                  aria-pressed={!!pattern && selected === row && !scope.group}
                  data-current={selected === row || undefined}
                  data-outside={!inBase || undefined}
                  disabled={!row.units}
                  title={columns
                    .map((id, i) => labels[i] + "　" + name(id))
                    .join("\n")}
                  onClick={() => select(row.reasons, resetGroup)}
                >
                  <span>{describe(row.reasons)}</span>
                  <span>
                    {n(row.units)}
                    {!inBase && <small>参照外</small>}
                  </span>
                  {inBase && (
                    <Strip
                      numerator={row.units}
                      denominator={base}
                      missing={!!Object.keys(row.reasons).length}
                    />
                  )}
                </button>
              );
            })}
          </div>
          <p>
            {labels.map((label, i) => (
              <span key={columns[i]}>
                {label === name(columns[i])
                  ? label
                  : label + "　" + name(columns[i])}
              </span>
            ))}
          </p>
        </div>
        {outside ? (
          <div className="pattern-return" role="status">
            <h4>
              所选的 {n(selected?.units ?? 0)} {unit}在参照范围外
            </h4>
            <p>原选区已保留，无法用当前分母计算占比。</p>
            <button
              type="button"
              className="text-button"
              onClick={() =>
                select(lookingAt, { ...fullScope, group: scope.group })
              }
            >
              回到全部候选
            </button>
          </div>
        ) : dimension ? (
          <div>
            <div className="pattern-mode">
              <select
                aria-label="缺失分组依据"
                value={dimension.key}
                onChange={(e) => {
                  setBy(e.target.value);
                  setQuery("");
                  if (scope.group) select(lookingAt, resetGroup);
                }}
              >
                {dimensions.map((d) => (
                  <option key={d.key} value={d.key}>
                    {d.label}
                  </option>
                ))}
              </select>
              <div className="view-segment" role="group" aria-label="分组排序">
                <button
                  type="button"
                  aria-pressed={metric === "rate"}
                  onClick={() => setMetric("rate")}
                >
                  组内比例
                </button>
                <button
                  type="button"
                  aria-pressed={metric === "count"}
                  onClick={() => setMetric("count")}
                >
                  数量
                </button>
              </div>
            </div>
            <h4>
              {describe(lookingAt)}
              <span>该组所选 / 该组参照</span>
            </h4>
            {grouped.length > 12 && (
              <input
                type="search"
                aria-label="查找分组"
                value={query}
                placeholder="查找分组"
                onChange={(e) => setQuery(e.target.value)}
              />
            )}
            <div
              className="pattern-scroll"
              key={dimension.key + metric + query}
            >
              {groups.map((group) => {
                const active =
                  scope.group?.key === group.key &&
                  scope.group.dimension === dimension.key;
                return (
                  <button
                    type="button"
                    key={JSON.stringify(group.key)}
                    disabled={!group.count}
                    aria-pressed={active}
                    aria-label={
                      group.label +
                      "，" +
                      group.count +
                      " / " +
                      group.total +
                      "，" +
                      percentage(group.count, group.total)
                    }
                    onClick={() =>
                      select(
                        lookingAt,
                        active
                          ? resetGroup
                          : {
                              ...scope,
                              group: {
                                key: group.key,
                                dimension: dimension.key,
                              },
                            },
                      )
                    }
                  >
                    <span>{group.label}</span>
                    <span>
                      {n(group.count)} / {n(group.total)}{" "}
                      <b>{percentage(group.count, group.total)}</b>
                    </span>
                    <Strip
                      numerator={group.count}
                      denominator={metric === "rate" ? group.total : max}
                    />
                  </button>
                );
              })}
              {!groups.length && <p>未找到相应的分组。</p>}
            </div>
            {scope.group && (
              <button
                type="button"
                className="text-button"
                onClick={() => select(lookingAt, resetGroup)}
              >
                返回所选组合的全部 {n(selected?.units ?? 0)} {unit}
              </button>
            )}
          </div>
        ) : (
          <p>该资料没有可核对的分组。可以点选组合，从原记录核查。</p>
        )}
      </div>
    </section>
  );
}
