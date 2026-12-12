import { Icon } from "../../shared/Icon";
import { useLayoutEffect, useRef, useState } from "react";
import type { SamplePair, SampleTable } from "./sampleRecords";

type Selection = {
  selected: Set<number>;
  selectRows: (indices: number[], operation: "replace" | "toggle") => void;
  file: string;
};

export function PairReading({
  pairs,
  file,
  selected,
  selectRows,
  colors,
  direction,
  filter,
  onReadPair,
}: Selection & {
  pairs: SamplePair[];
  colors: Map<number, string>;
  direction: string;
  filter: (direction: string) => void;
  onReadPair: () => void;
}) {
  const directions = new Map<string, number>();
  for (const pair of pairs) {
    const key = pair.direction;
    if (key) directions.set(key, (directions.get(key) ?? 0) + 1);
  }
  const visible = direction ? pairs.filter((p) => p.direction === direction) : pairs;
  const chosen = selected.size === 2 && visible.find(pair =>
    pair.sides.every(side => selected.has(side.row)),
  );
  const list = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const selected = list.current?.querySelector<HTMLButtonElement>('[aria-pressed="true"]');
    selected?.scrollIntoView?.({ block: "nearest" });
  }, [direction]);
  return (
    <section className="sample-reading" aria-label="配对对照">
      <div className="sample-reading-bar">
        <div className="sample-filters" role="group" aria-label="按配对方向筛选">
          {[["", pairs.length], ...directions].map(([label, count]) => (
            <button
              type="button"
              key={label}
              aria-pressed={direction === label}
              onClick={() => filter(String(label))}
            >
              {label || "全部"} <strong>{count}</strong>
            </button>
          ))}
        </div>
        {chosen && (
          <button type="button" className="sample-pair-source" onClick={onReadPair}>
            <Icon name="table" size={14} /> 核对原行 {chosen.sides.map(side => side.row + 1).join("、")}
          </button>
        )}
        <span title={file}>配对依据 · {file}</span>
      </div>
      <div className="sample-pairs" ref={list}>
        <div className="sample-pair-heading" aria-hidden="true">
          <span>配对组</span>
          <span>{pairs[0].sides[0].role}</span>
          <span>配对方向</span>
          <span>{pairs[0].sides[1].role}</span>
        </div>
        {visible.map((pair) => {
          const [left, right] = pair.sides;
          const rows = [left.row, right.row];
          const count = rows.filter((index) => selected.has(index)).length;
          const end = (side: typeof left) => (
            <span className="sample-pair-side">
              <i style={{ background: colors.get(side.row) }} />
              <small>{side.role}</small>
              <span>{side.name}</span>
              <b>{side.value}</b>
            </span>
          );
          return (
            <button
              type="button"
              key={pair.index}
              className="sample-pair"
              title={`${file} · 第 ${pair.index + 1} 条配对，成员原行 ${left.row + 1}、${right.row + 1}`}
              aria-pressed={count === 2 ? true : count === 1 ? "mixed" : false}
              onClick={(event) =>
                selectRows(rows, event.shiftKey || event.metaKey || event.ctrlKey ? "toggle" : "replace")
              }
            >
              <strong>{pair.label}</strong>
              {end(left)}
              <span className="pair-direction" data-direction={pair.direction}>
                {pair.direction || "—"}
              </span>
              {end(right)}
            </button>
          );
        })}
      </div>
    </section>
  );
}

const pageSize = 100;
export function RecordReading({
  data,
  indices,
  file,
  selected,
  selectRows,
  missing,
  initialFilter,
}: Selection & {
  data: SampleTable;
  indices: number[];
  missing: Set<number>;
  initialFilter: "selected" | "missing" | "all";
}) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState(initialFilter);
  const [page, setPage] = useState(0);
  const list = useRef<HTMLDivElement>(null);
  const search = query.trim().toLocaleLowerCase();
  const current = filter === "selected" && !selected.size ? "all" : filter;
  useLayoutEffect(() => {
    if (!selected.size && filter === "selected") setFilter("all");
  }, [selected.size, filter]);
  const matches = indices.filter(
    (i) =>
      (current === "all" || (current === "selected" ? selected.has(i) : missing.has(i))) &&
      (!search || data.rows[i].some((cell) => cell.toLocaleLowerCase().includes(search))),
  );
  const count = Math.ceil(matches.length / pageSize);
  const index = Math.max(0, Math.min(count - 1, page));
  const slice = matches.slice(index * pageSize, (index + 1) * pageSize);
  useLayoutEffect(() => {
    if (list.current) list.current.scrollTop = 0;
  }, [current, search, index]);
  const choose = (next: typeof filter) => {
    setFilter(next);
    setPage(0);
  };
  return (
    <section className="sample-reading" aria-label="成员原行">
      <div className="sample-reading-bar">
        <div className="sample-filters" role="group" aria-label="筛选成员">
          <button aria-pressed={current === "all"} onClick={() => choose("all")}>
            全部 {indices.length}
          </button>
          <button
            aria-pressed={current === "selected"}
            disabled={!selected.size}
            onClick={() => choose("selected")}
          >
            已选 {selected.size}
          </button>
          {!!missing.size && (
            <button aria-pressed={current === "missing"} onClick={() => choose("missing")}>
              未定位 {missing.size}
            </button>
          )}
        </div>
        <input
          type="search"
          placeholder="查找原行"
          aria-label="查找原行"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setPage(0);
          }}
        />
        {search && <span role="status">匹配 {matches.length} 条</span>}
        <span title={file}>{file}</span>
        {count > 1 && (
          <div>
            <button disabled={!index} aria-label="上一页记录" onClick={() => setPage(index - 1)}>
              ‹
            </button>
            {index + 1} / {count}
            <button
              disabled={index + 1 === count}
              aria-label="下一页记录"
              onClick={() => setPage(index + 1)}
            >
              ›
            </button>
          </div>
        )}
      </div>
      <div className="sample-records" ref={list}>
        <table aria-label={`成员表 · ${file}`}>
          <thead>
            <tr>
              <th>原行</th>
              {data.columns.map((name, i) => (
                <th key={i}>{name}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {slice.map((i) => (
              <tr key={i} aria-selected={selected.has(i)} data-row-index={i}>
                <td>
                  <label>
                    <input
                      type="checkbox"
                      aria-label={`选择第 ${i + 1} 条记录`}
                      checked={selected.has(i)}
                      onChange={() => selectRows([i], "toggle")}
                    />
                    {i + 1}
                  </label>
                </td>
                {data.columns.map((_, j) => (
                  <td key={j}>{data.rows[i][j]}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {!slice.length && <p role="status">当前范围内没有匹配的原行。</p>}
      </div>
    </section>
  );
}
