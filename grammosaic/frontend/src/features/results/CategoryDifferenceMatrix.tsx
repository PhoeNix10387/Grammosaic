import { formatNumber } from "../../shared/formatNumber";
import { effectColor, effectColors } from "../../shared/scientificVisuals";
import { Fragment, useRef, useState, type CSSProperties, type PointerEvent } from "react";
import type { components } from "../../shared/api/generated";
import "./category-difference-matrix.css";

type Difference = components["schemas"]["CategoryProbabilityDifference"];
type Cell = components["schemas"]["CategoryDifferenceCell"];
type Level = { code_id: string; label: string };
const points = (value: number) => formatNumber(100 * value);
const cellKey = ({ from_code_id, to_code_id }: Cell) =>
  JSON.stringify([from_code_id, to_code_id]);
// Break at existing separators before splitting a source term mid-word.
function AxisLabel({ text }: { text: string }) {
  return <span title={text}>{text.split(/(?<=[/_])/u).map((part, i) =>
    <Fragment key={i}>{i > 0 && <wbr />}{part}</Fragment>
  )}</span>;
}
type Point = { x: number; y: number };
const pointer = (event: PointerEvent): Point => ({
  x: event.clientX,
  y: event.clientY,
});
const rectangle = (a: Point, b: Point) => ({
  left: Math.min(a.x, b.x),
  right: Math.max(a.x, b.x),
  top: Math.min(a.y, b.y),
  bottom: Math.max(a.y, b.y),
});

function moveBetweenCells(button: HTMLButtonElement, key: string) {
  const cell = button.closest("td");
  const row = cell?.parentElement as HTMLTableRowElement | null;
  const body = row?.parentElement as HTMLTableSectionElement | null;
  if (!cell || !row || !body) return;
  const rows = Array.from(body.rows);
  const vertical = key === "ArrowUp" || key === "ArrowDown";
  const line = vertical ? rows.map(item => item.cells[cell.cellIndex]) : Array.from(row.cells);
  const buttons = line.flatMap(item => {
    const candidate = item?.querySelector<HTMLButtonElement>("button[data-matrix-cell]");
    return candidate ? [candidate] : [];
  });
  const index = buttons.indexOf(button);
  const next = key === "Home" ? 0 : key === "End" ? buttons.length - 1 :
    index + (key === "ArrowUp" || key === "ArrowLeft" ? -1 : 1);
  buttons[next]?.focus();
}

/** Presentation of saved directed differences; never subtract marginal summaries. */
export function CategoryDifferenceMatrix({
  levels,
  differences,
  current,
  selectedCells,
  onSelectCells,
}: {
  levels: Level[];
  differences: Difference[];
  current?: Difference;
  selectedCells?: Cell[];
  onSelectCells: (cells: Cell[]) => void;
}) {
  const visibleIds = new Set(levels.map(level => level.code_id));
  const lookup = new Map(differences
    .filter(item => item.from_code_id !== item.to_code_id && visibleIds.has(item.from_code_id) && visibleIds.has(item.to_code_id))
    .map(item => [cellKey(item), item]));
  const gesture = useRef<{
    id: number;
    start: Point;
    mode: "replace" | "add" | "toggle";
  }>(undefined);
  const suppressClick = useRef(false);
  const [box, setBox] = useState<ReturnType<typeof rectangle>>();
  const mode = (event: {
    shiftKey: boolean;
    ctrlKey: boolean;
    metaKey: boolean;
  }) =>
    event.ctrlKey || event.metaKey
      ? "toggle"
      : event.shiftKey
        ? "add"
        : "replace";
  const select = (cells: Cell[], operation: ReturnType<typeof mode>) => {
    const selection = new Map(
      (operation === "replace" ? [] : (selectedCells ?? [])).map((cell) => [
        cellKey(cell),
        cell,
      ]),
    );
    for (const cell of cells) {
      const key = cellKey(cell);
      if (operation === "toggle" && selection.has(key)) selection.delete(key);
      else
        selection.set(key, {
          from_code_id: cell.from_code_id,
          to_code_id: cell.to_code_id,
        });
    }
    onSelectCells([...selection.values()]);
  };
  const move = (event: PointerEvent<HTMLDivElement>) => {
    if (gesture.current?.id !== event.pointerId) return;
    const current = pointer(event);
    const start = gesture.current.start;
    if (
      !suppressClick.current &&
      Math.hypot(current.x - start.x, current.y - start.y) < 5
    )
      return;
    suppressClick.current = true;
    setBox(rectangle(start, current));
  };
  const finish = (event: PointerEvent<HTMLDivElement>) => {
    if (gesture.current?.id !== event.pointerId) return;
    const { start, mode } = gesture.current;
    gesture.current = undefined;
    setBox(undefined);
    const end = pointer(event);
    if (
      !suppressClick.current &&
      Math.hypot(end.x - start.x, end.y - start.y) < 5
    )
      return;
    suppressClick.current = true;
    const area = rectangle(start, end);
    const viewport = event.currentTarget.getBoundingClientRect();
    const rowHeader = event.currentTarget
      .querySelector("tbody th")
      ?.getBoundingClientRect();
    const columnHeader = event.currentTarget
      .querySelector("thead th")
      ?.getBoundingClientRect();
    const cells = Array.from(
      event.currentTarget.querySelectorAll<HTMLButtonElement>(
        "[data-matrix-cell]",
      ),
    ).flatMap((button) => {
      const cell = button.getBoundingClientRect();
      const left = Math.max(
        cell.left,
        viewport.left,
        rowHeader?.right ?? viewport.left,
      );
      const top = Math.max(
        cell.top,
        viewport.top,
        columnHeader?.bottom ?? viewport.top,
      );
      const right = Math.min(cell.right, viewport.right);
      const bottom = Math.min(cell.bottom, viewport.bottom);
      const item = lookup.get(button.dataset.matrixCell ?? "");
      return item &&
        left < right &&
        top < bottom &&
        right >= area.left &&
        left <= area.right &&
        bottom >= area.top &&
        top <= area.bottom
        ? [item]
        : [];
    });
    select(cells, mode);
  };
  const [keyboardCell, setKeyboardCell] = useState<string>();
  const preview = keyboardCell && lookup.get(keyboardCell);
  const axisLabel = (code: string) => levels.find((level) => level.code_id === code)?.label ?? code;
  const tabTarget = [keyboardCell, current && cellKey(current)].find(key => key && lookup.has(key))
    ?? lookup.keys().next().value;
  const selectionKeys = selectedCells && new Set(selectedCells.map(cellKey));
  const extent = Math.max(
    0.01,
    ...differences.map((item) => Math.abs(item.posterior.median)),
  );
  const missing = levels.some((row) =>
    levels.some(
      (column) =>
        row.code_id !== column.code_id &&
        !lookup.has(JSON.stringify([row.code_id, column.code_id])),
    ),
  );
  const pairs = levels.flatMap((to, i) =>
    levels.slice(0, i).flatMap((from) => {
      const saved =
        lookup.get(JSON.stringify([from.code_id, to.code_id])) ??
        lookup.get(JSON.stringify([to.code_id, from.code_id]));
      return saved ? [saved.posterior] : [];
    }),
  );
  const directional = pairs.filter((p) => p.q025 > 0 || p.q975 < 0).length;
  return (
    <section className="category-difference-matrix" aria-label="类别概率差比较">
      <div
        className="category-matrix-reading"
        role="group"
        aria-label="全部类别概率差矩阵"
      >
        <div className="category-reading-heading">
          <h3>类别间概率差</h3>
          <span>
            每格是列类别减去行类别的预测概率差，单位为百分点。
          </span>
        </div>
        {pairs.length > 0 && (
          <p className="matrix-finding">
            {directional
              ? `已估计的 ${pairs.length} 对类别中，${directional} 对的逐项 95% 后验区间落在零的一侧。`
              : `已估计的 ${pairs.length} 对类别差异，其逐项 95% 后验区间均包含零，方向仍不确定。`}
          </p>
        )}
        <div className="matrix-keyboard-hint">
          {preview && <span aria-hidden="true" className="matrix-preview">
            {axisLabel(preview.to_code_id)} − {axisLabel(preview.from_code_id)} · {points(preview.posterior.median)} 个百分点
            {" "}· 95% 区间 [{points(preview.posterior.q025)}, {points(preview.posterior.q975)}] 个百分点
          </span>}
          <span className="matrix-shortcuts">方向键逐格预览 · Enter 选定 · Shift + Enter 加选</span>
        </div>
        <div
          className="category-matrix-scroll"
          aria-label="浏览完整概率差矩阵"
          onPointerDown={(event) => {
            if (event.button !== 0 || !(event.target instanceof Element))
              return;
            const cell = event.target.closest("tbody td");
            if (!cell) return;
            suppressClick.current = false;
            if (event.pointerType === "touch") return;
            gesture.current = {
              id: event.pointerId,
              start: pointer(event),
              mode: mode(event),
            };
            event.target.setPointerCapture?.(event.pointerId);
          }}
          onPointerMove={move}
          onPointerUp={finish}
          onPointerCancel={() => {
            gesture.current = undefined;
            setBox(undefined);
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape" && selectedCells?.length) {
              event.stopPropagation();
              select([], "replace");
              return;
            }
            const button = event.target;
            if (!(button instanceof HTMLButtonElement) || !button.dataset.matrixCell) return;
            if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key) &&
                !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
              event.preventDefault();
              moveBetweenCells(button, event.key);
            } else if ((event.key === "Enter" || event.key === " ") &&
                (event.shiftKey || event.ctrlKey || event.metaKey) && !event.altKey) {
              const entry = lookup.get(button.dataset.matrixCell);
              if (entry) {
                event.preventDefault();
                select([entry], mode(event));
              }
            }
          }}
        >
          {box && (
            <div
              className="category-matrix-marquee"
              aria-hidden="true"
              style={{
                left: box.left,
                top: box.top,
                width: box.right - box.left,
                height: box.bottom - box.top,
              }}
            />
          )}
          <table style={{ "--category-count": levels.length } as CSSProperties}>
            <caption className="sr-only">后验中位数 · 圆点表示逐项95%等尾后验区间不包含0</caption>
            <thead>
              <tr>
                <th scope="col">行：参照 / 列：目标</th>
                {levels.map((level) => (
                  <th
                    scope="col"
                    key={level.code_id}
                    className={
                      current?.to_code_id === level.code_id
                        ? "category-matrix-active-header"
                        : undefined
                    }
                  >
                    <AxisLabel text={level.label} />
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {levels.map((row) => (
                <tr key={row.code_id}>
                  <th
                    scope="row"
                    className={
                      current?.from_code_id === row.code_id
                        ? "category-matrix-active-header"
                        : undefined
                    }
                  >
                    <AxisLabel text={row.label} />
                  </th>
                  {levels.map((column) => {
                    if (row.code_id === column.code_id)
                      return (
                        <td
                          key={column.code_id}
                          className="category-matrix-diagonal"
                          title="相同类别，不作比较"
                        >
                          —
                        </td>
                      );
                    const item = lookup.get(
                      JSON.stringify([row.code_id, column.code_id]),
                    );
                    if (!item)
                      return (
                        <td
                          key={column.code_id}
                          className="category-matrix-missing"
                          title="此方向未保存概率差"
                        >
                          未保存
                        </td>
                      );
                    const { median, q025, q975 } = item.posterior;
                    const excludesZero = q025 > 0 || q975 < 0;
                    const description = `${column.label} − ${row.label}：${points(median)} 个百分点；95%等尾后验区间 [${points(q025)}, ${points(q975)}] 个百分点；区间${excludesZero ? "不包含" : "包含"}0`;
                    const strength = Math.abs(median) / extent;
                    const key = cellKey(item);
                    const selected =
                      selectionKeys?.has(key) ??
                      (current != null && cellKey(current) === key);
                    return (
                      <td key={column.code_id}>
                        <button
                          type="button"
                          aria-label={description}
                          title={description}
                          aria-pressed={selected}
                          tabIndex={key === tabTarget ? 0 : -1}
                          onFocus={() => setKeyboardCell(key)}
                          data-matrix-cell={key}
                          style={
                            {
                              "--matrix-fill": effectColor(median),
                              "--matrix-strength": `${100 * strength}%`,
                              "--matrix-zero": effectColors.zero,
                            } as CSSProperties
                          }
                          onClick={(event) => {
                            if (event.detail !== 0 && suppressClick.current)
                              return;
                            select([item], mode(event));
                          }}
                        >
                          {median > 0 ? "+" : ""}
                          {points(median)}
                          {excludesZero && (
                            <span
                              className="category-matrix-dot"
                              aria-hidden="true"
                            >
                              ●
                            </span>
                          )}
                        </button>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="category-matrix-key">
          <div
            className="category-matrix-legend"
            role="group"
            aria-label="概率差颜色范围（百分点）"
          >
            <span
              className="category-matrix-gradient"
              style={
                {
                  "--matrix-negative": effectColors.negative,
                  "--matrix-zero": effectColors.zero,
                  "--matrix-positive": effectColors.positive,
                } as CSSProperties
              }
              aria-hidden="true"
            />
            <span>−{points(extent)}</span>
            <span>0</span>
            <span>+{points(extent)}</span>
          </div>
          <p className="category-matrix-note">
            ● 逐项 95% 后验区间不含零
          </p>
          {selectedCells && selectedCells.length > 1 && (
            <button
              type="button"
              className="text-button probability-reading-action"
              onClick={() => select([selectedCells[0]], "replace")}
            >
              仅看当前比较
            </button>
          )}
        </div>
        {missing && (
          <p className="category-matrix-note">
            部分方向未保存。空缺不由类别概率相减补算。
          </p>
        )}
      </div>
    </section>
  );
}
