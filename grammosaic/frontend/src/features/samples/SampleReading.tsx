import { Icon } from "../../shared/Icon";
import { navigateRecordRows, rowNavigationHint } from "../../shared/ReadingTable";
import { useLayoutEffect, useMemo, useRef } from "react";
import { readerPlaceKey, useReaderControls, useReaderPlace } from "../../shared/readerPlace";
import { OriginalRow, readingColumns, summaryHeading } from "../code/RecordColumns";
import type { SamplePair, SampleSource, SampleTable } from "./sampleRecords";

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
export type RecordFilter = "selected" | "missing" | "incomplete" | "all";
export function RecordReading({
  placeKey,
  data,
  indices,
  source,
  selected,
  selectRows,
  missing,
  incomplete,
  classification,
  coordinate,
  initialFilter,
}: Omit<Selection, "file"> & {
  placeKey: string;
  source: SampleSource;
  data: SampleTable;
  indices: number[];
  missing: Set<number>;
  incomplete: Set<number>;
  classification: (index: number) => string;
  coordinate?: (index: number) => string;
  initialFilter: RecordFilter;
}) {
  const file = source.name;
  const key = placeKey + ":" + initialFilter;
  const [{ expanded, query, filter, page }, update] = useReaderControls(
    "sampleRows:" + key, { expanded: false, query: "", filter: initialFilter, page: 0 },
  );
  const [scroll, rememberScroll] = useReaderPlace<{ at: string; top: number; left: number }>(
    "sampleRowsScroll:" + key,
  );
  const preferred = useMemo(() => readingColumns(data.columns, data.rows, indices), [data, indices]);
  const columns = !expanded && preferred ? preferred : data.columns.map((_, i) => i);
  const list = useRef<HTMLDivElement>(null);
  const search = query.trim().toLocaleLowerCase();
  const current = filter === "selected" && !selected.size ? "all" : filter;
  useLayoutEffect(() => {
    if (!selected.size && filter === "selected") update({ filter: "all", page: 0 });
  }, [selected.size, filter]);
  const range = current === "all" ? null : { selected, missing, incomplete }[current];
  const matches = indices.filter(
    (i) =>
      (!range || range.has(i)) &&
      (!search || data.rows[i].some((cell) => cell.toLocaleLowerCase().includes(search))),
  );
  const count = Math.ceil(matches.length / pageSize);
  const index = Math.max(0, Math.min(count - 1, page));
  const slice = matches.slice(index * pageSize, (index + 1) * pageSize);
  const at = readerPlaceKey(current, search, index);
  useLayoutEffect(() => {
    if (!list.current) return;
    list.current.scrollTop = scroll?.at === at ? scroll.top : 0;
    list.current.scrollLeft = scroll?.at === at ? scroll.left : 0;
  }, [at]);
  const choose = (next: typeof filter) => {
    if (next !== current) update({ filter: next, page: 0 });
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
          {!!incomplete.size && (
            <button aria-pressed={current === "incomplete"} onClick={() => choose("incomplete")}>
              分类不全 {incomplete.size}
            </button>
          )}
        </div>
        <input
          type="search"
          placeholder="查找原行"
          aria-label="查找原行"
          value={query}
          onChange={(e) => {
            update({ query: e.target.value, page: 0 });
          }}
        />
        {preferred && <button type="button" aria-pressed={expanded} onClick={() => update({ expanded: !expanded })}>
          {expanded ? "重点列" : "全部列"}
        </button>}
        <div className="sample-matches">
          {search && <span role="status">匹配 {matches.length} 条</span>}
          {(search || current === "missing" || current === "incomplete") && !!matches.length && (
            <button className="text-button" onClick={() => selectRows(matches, "replace")}>
              选取筛选结果（{matches.length} 条）
            </button>
          )}
          <span title={file}>{file}</span>
        </div>
        {indices.length > pageSize && (
          <div className="sample-reading-pages">
            <button disabled={!index} aria-label="上一页记录" onClick={() => update({ page: index - 1 })}>
              ‹
            </button>
            {count ? index + 1 : 0} / {count}
            <button
              disabled={index + 1 >= count}
              aria-label="下一页记录"
              onClick={() => update({ page: index + 1 })}
            >
              ›
            </button>
          </div>
        )}
      </div>
      <div className="sample-records" ref={list} onScroll={({currentTarget}) =>
        rememberScroll({ at, top: currentTarget.scrollTop, left: currentTarget.scrollLeft })}>
        <table aria-label={`成员表 · ${file}`}>
          <thead>
            <tr>
              <th>原行</th>
              {coordinate && <th>地图位置</th>}
              {!!incomplete.size && <th>谱系分类</th>}
              {columns.map(i => (
                <th title={data.columns[i]} key={i}>
                  {preferred && !expanded ? summaryHeading(data.columns[i], data.columns) : data.columns[i]}
                </th>
              ))}
              <th aria-label="完整原行" />
            </tr>
          </thead>
          <tbody onKeyDown={navigateRecordRows}>
            {slice.map((i) => (
              <tr key={i} aria-selected={selected.has(i)} data-row-index={i}>
                <td>
                  <label>
                    <input
                      type="checkbox"
                      title={rowNavigationHint}
                      aria-label={`选择第 ${i + 1} 条记录`}
                      checked={selected.has(i)}
                      onChange={() => selectRows([i], "toggle")}
                    />
                    {i + 1}
                  </label>
                </td>
                {coordinate && <td>{coordinate(i)}</td>}
                {!!incomplete.size && <td>{classification(i)}</td>}
                {columns.map(j => (
                  <td key={j}>{data.rows[i][j]}</td>
                ))}
                <td><OriginalRow source={source} index={i} row={data.rows[i]} columns={data.columns}/></td>
              </tr>
            ))}
          </tbody>
        </table>
        {!slice.length && <p role="status">当前范围内没有匹配的原行。</p>}
      </div>
    </section>
  );
}
