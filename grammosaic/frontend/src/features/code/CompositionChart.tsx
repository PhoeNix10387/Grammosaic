import type { NativeView } from "../../shared/api/code";
import { formatPoints } from "../../shared/formatNumber";
import {
  categoryColor,
  plotColors as ink,
} from "../../shared/scientificVisuals";
import { headingWidth, labelLines } from "./chartLabels";

type Band = {
  index: number;
  group: string;
  label: string;
  count: number;
  total: number;
  left: number;
  right: number;
  top: number;
  bottom: number;
};
type Lane = { lines: string[]; total: number; center: number; start: number; indices:number[] };
type Button = {
  group: string;
  lines: string[];
  x: number;
  y: number;
  width: number;
  height: number;
};
export type BarChoice = { raw?: boolean; group?: string };

/** Keep the order chosen by the researcher even when the legend reorders marks. */
export function compositionComparison(
  view: NativeView,
  selectionByRow: Map<number, Set<string>>,
  ids: string[],
) {
  const { group_rates: composition, chart } = view;
  if (!composition?.partition || !chart.group || ids.length !== 2) return;
  const sides = ids.map(id => {
    const positions = view.row_indices.flatMap((row, i) =>
      selectionByRow.get(row)?.has(id) ? [i] : []);
    if (positions.length !== 1) return;
    const position = positions[0];
    const data = view.rows[position];
    const cell = composition.cells[position];
    if (!cell?.total) return;
    const xCode = data[view.columns.indexOf(chart.x)];
    const x = chart.category_labels?.[xCode] ?? xCode;
    const category = data[view.columns.indexOf(chart.group!)];
    const name = chart.group_labels?.[category] ?? category;
    return {xCode, x, category, name, count: cell.count, total: cell.total};
  });
  const [a,b] = sides;
  if (!a || !b || (a.xCode === b.xCode && a.category === b.category)) return;
  const gap = 100 * (a.count / a.total - b.count / b.total);
  const difference = Math.abs(gap) < 0.05 ? "不足 0.1" : Math.abs(gap).toFixed(1);
  const describe = (s: typeof a) => (
    (a.xCode === b.xCode ? s.name : a.category === b.category ? s.x : s.x + "，" + s.name)
    + " " + s.count + "/" + s.total
  );
  const lead = a.category === b.category ? a.name + "所占比例，" : a.xCode === b.xCode ? a.x + "中，" : "";
  return lead + describe(a) + (gap === 0 ? " 与 " + describe(b) + " 相同" :
    " 比 " + describe(b) + (gap > 0 ? " 高 " : " 低 ") + difference + " 个百分点");
}

export function compositionLayout(
  view: NativeView,
  width: number,
  choice: BarChoice,
) {
  const { group_rates: composition, chart, rows, columns } = view;
  if (!composition?.partition || choice.raw || !chart.group) return;
  const xi = columns.indexOf(chart.x),
    gi = columns.indexOf(chart.group);
  const groups = [
    ...new Set([...(chart.group_order ?? []), ...rows.map((row) => row[gi])]),
  ];
  const categories = [
    ...new Set([
      ...(chart.category_order ?? []),
      ...rows.map((row) => row[xi]),
    ]),
  ];
  const groupLabel = (g: string) => chart.group_labels?.[g] ?? g;
  const buttonList: Button[] = [];
  let bx = 3,
    by = 5,
    bh = 0;
  for (const key of ["", ...groups]) {
    const lines = labelLines(
      key ? groupLabel(key) : "全部构成",
      width - 70,
      headingWidth,
    );
    const w = Math.ceil(Math.max(...lines.map(headingWidth))) + (key ? 38 : 24);
    if (bx + w > width - 5 && bx > 3) {
      by += bh + 7;
      bh = 0;
      bx = 3;
    }
    const h = Math.max(30, 12 + 18 * lines.length);
    buttonList.push({ group: key, lines, x: bx, y: by, width: w, height: h });
    bh = Math.max(h, bh);
    bx += w + 6;
  }
  const names = categories.map((c) => chart.category_labels?.[c] ?? c);
  const left = Math.round(
    Math.min(
      width * 0.33,
      Math.max(
        118,
        ...[...names, chart.x_label || chart.x].map(
          (name) => headingWidth(name) + 20,
        ),
      ),
    ),
  );
  const right = width - (choice.group ? 94 : 77);
  const axis = labelLines(chart.x_label || chart.x, left - 12, headingWidth);
  const top = by + bh + 12 + 18 * axis.length + 14;
  let cursor = top;
  const bands: Band[] = [],
    lanes: Lane[] = [];
  const indices = new Map(
    categories.map((c) => [c, new Map<string, number>()]),
  );
  rows.forEach((row, i) => indices.get(row[xi])!.set(row[gi], i));
  for (const [n, c] of categories.entries()) {
    const lines = labelLines(names[n], left - 12, headingWidth);
    const height = Math.max(62, 18 * lines.length + 20);
    const center = cursor + height / 2;
    const members = indices.get(c)!;
    const total = composition.cells[members.get(groups[0])!].total;
    let offset = 0;
    for (const g of groups) {
      if (choice.group && choice.group !== g) continue;
      const index = members.get(g)!;
      const { count } = composition.cells[index];
      const start = left + ((right - left) * offset) / total;
      const end = left + ((right - left) * (offset + count)) / total;
      bands.push({
        index: view.row_indices[index],
        group: g,
        count,
        total,
        label:
          names[n] +
          "，" +
          groupLabel(g) +
          "，" +
          count +
          "/" +
          total +
          "（" +
          formatPoints((100 * count) / total) +
          "%）",
        left: start,
        right: end,
        top: center - 17,
        bottom: center + 17,
      });
      offset += count;
    }
    lanes.push({ lines, total, center, start: cursor, indices:groups.map(g=>view.row_indices[members.get(g)!]) });
    cursor += height;
  }
  return {
    left,
    right,
    top,
    bottom: cursor,
    width,
    height: cursor + 6,
    lanes,
    bands,
    axis,
    buttonList,
    group: choice.group,
    unit: composition.unit,
    color: (g: string) =>
      categoryColor(chart.group_keys?.[g] ?? g, chart.color_namespace),
  };
}

type Layout = NonNullable<ReturnType<typeof compositionLayout>>;

function countInk(color: string) {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const u = parseInt(color.slice(i, i + 2), 16) / 255;
    return u < 0.04045 ? u / 12.92 : ((u + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.22 ? ink.surface : "#101922";
}

function Segment({
  band,
  layout,
  ids,
  selected,
  emphasis,
  toggle,
}: {
  band: Band;
  layout: Layout;
  ids: string[];
  selected: Set<string>;
  emphasis: Set<string>;
  toggle: (ids: string[], extend: boolean) => void;
}) {
  const { left, right, top, label, count, total } = band;
  const active = ids.some((id) => selected.has(id));
  const highlighted = ids.some((id) => emphasis.has(id));
  const fill = layout.color(band.group);
  const size = right - left;
  const digits = layout.group ? count + "/" + total : String(count);
  const fits = size >= digits.length * 9 + 16;
  return (
    <g
      data-source-row={band.index}
      data-finding-emphasis={highlighted || undefined}
      role="button"
      tabIndex={0}
      aria-label={label}
      aria-pressed={active}
      style={{ cursor: active ? "grab" : "pointer" }}
      onClick={(e) => toggle(ids, e.shiftKey || e.ctrlKey || e.metaKey)}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          toggle(ids, e.shiftKey || e.ctrlKey || e.metaKey);
        }
      }}
    >
      <title>{label}</title>
      <rect x={left} y={top} width={size} height={34} fill={fill} />
      {size === 0 && (
        <path
          d={"M" + left + " " + top + "v34"}
          stroke={fill}
          strokeWidth={1.5}
          strokeDasharray="2 3"
        />
      )}
      {(active || highlighted) && (
        <g pointerEvents="none">
          {[5, 2.7].map((stroke, i) => (
            <rect
              key={i}
              x={left - 2}
              y={top - 3}
              width={size + 4}
              height={40}
              rx={2}
              fill="none"
              strokeWidth={stroke}
              stroke={i ? ink.selection : ink.surface}
            />
          ))}
        </g>
      )}
      {(fits || layout.group) && (
        <text
          x={fits ? (left + right) / 2 : right + 8}
          y={top + 22}
          fontSize={15}
          fontWeight={600}
          textAnchor={fits ? "middle" : "start"}
          fill={fits ? countInk(fill) : ink.text}
        >
          {digits}
        </text>
      )}
      {layout.group && (
        <text
          x={layout.width - 4}
          y={top + 22}
          fontSize={16}
          fontWeight={600}
          textAnchor="end"
        >
          {formatPoints((100 * count) / total)}%
        </text>
      )}
    </g>
  );
}

export function CompositionChart({
  layout,
  change,
  selections,
  selected,
  emphasis,
  toggle,
  selectLane,
}: {
  layout: Layout;
  selectLane?: (ids:string[])=>void;
  change: (value: BarChoice) => void;
  selections: Map<number, Set<string>>;
  selected: Set<string>;
  emphasis: Set<string>;
  toggle: (ids: string[], extend: boolean) => void;
}) {
  const {
    width,
    top,
    left,
    right,
    axis,
    lanes,
    bottom,
    bands,
    group,
    buttonList,
  } = layout;
  const ticks = right - left > 320 ? [0, 25, 50, 75, 100] : [0, 50, 100];
  return (
    <g data-chart-plot="" data-role="composition" data-aligned={group}>
      <g
        className="native-code-legend"
        role="group"
        aria-label="按类别对齐比较"
      >
        {buttonList.map(({ group: g, lines, x, y, width: w, height: h }) => {
          const chosen = (group ?? "") === g;
          const set = () => change({ group: g && !chosen ? g : undefined });
          return (
            <g
              key={g}
              role="button"
              aria-label={lines.join("")}
              aria-pressed={chosen}
              tabIndex={0}
              transform={`translate(${x},${y})`}
              onClick={set}
              style={{ cursor: "pointer" }}
              onKeyDown={(event) => {
                if (event.key === " " || event.key === "Enter") {
                  event.preventDefault();
                  set();
                }
              }}
            >
              <title>
                {g && !chosen ? "对齐比较各组中的这一类" : "查看各组完整构成"}
              </title>
              <rect
                width={w}
                height={h}
                rx={6}
                fill={chosen ? ink.estimate : ink.surface}
                fillOpacity={chosen ? 0.1 : 0}
                stroke={chosen ? ink.estimate : ink.grid}
                strokeOpacity={chosen ? 0.35 : 0.95}
              />
              {g && (
                <rect
                  x={10}
                  y={h / 2 - 5.5}
                  width={11}
                  height={11}
                  rx={2}
                  fill={layout.color(g)}
                />
              )}
              <text
                fontSize={14}
                fontWeight={chosen ? 650 : 450}
                fill={chosen ? ink.estimate : ink.text}
              >
                {lines.map((line, i) => (
                  <tspan x={g ? 28 : 12} y={20 + i * 18} key={i}>
                    {line}
                  </tspan>
                ))}
              </text>
            </g>
          );
        })}
      </g>
      <g fontSize={14} fill={ink.muted}>
        {axis.map((line, i) => (
          <text x={4} y={top - 14 - 18 * (axis.length - i - 1)} key={i}>
            {line}
          </text>
        ))}
        {ticks.map((p) => (
          <g
            key={p}
            transform={`translate(${left + ((right - left) * p) / 100},0)`}
          >
            <text
              y={top - 14}
              textAnchor={p === 0 ? "start" : p === 100 ? "end" : "middle"}
            >
              {p}%
            </text>
            {group && <line y1={top} y2={bottom} stroke={ink.grid} />}
          </g>
        ))}
        <text x={width - 4} y={top - 14} textAnchor="end">
          {group ? "组内占比" : "组内总数"}
        </text>
      </g>
      {lanes.map(({ lines, start, center, total, indices }, i) => {
        const open = () => selectLane?.(indices.flatMap(index=>[...(selections.get(index)??[])]));
        return <g key={i} fontSize={15}
          role={selectLane ? "button" : undefined} tabIndex={selectLane ? 0 : undefined}
          aria-label={selectLane ? "选中整组 " + lines.join("") : undefined}
          className="composition-head" style={{cursor:"pointer"}}
          onClick={event=>{event.stopPropagation();open();}}
          onKeyDown={event=>{if(event.key==="Enter"||event.key===" "){event.preventDefault();open()}}}>
          <path d={`M3 ${start}H${width - 3}`} stroke={ink.grid} />
          {lines.map((line, j) => (
            <text
              x={4}
              y={center + 5 + (j - (lines.length - 1) / 2) * 18}
              key={j}
            >
              {line}
            </text>
          ))}
          {!group && (
            <text x={width - 4} y={center + 5} textAnchor="end">
              {total}
            </text>
          )}
        </g>;
      })}
      <path d={`M3 ${bottom}H${width - 3}`} stroke={ink.grid} />
      {bands.map((band) => (
        <Segment
          key={band.index}
          band={band}
          layout={layout}
          ids={[...(selections.get(band.index) ?? [])]}
          selected={selected}
          emphasis={emphasis}
          toggle={toggle}
        />
      ))}
    </g>
  );
}
