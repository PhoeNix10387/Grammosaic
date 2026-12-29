import { languageCountUnit, languageEntries } from "./sampleReasons";
import { explorationSiteKey, selectedExplorationSites } from "./explorationMap";
import type { ColumnMembers } from "./explorationMembers";
import { explorationColumnId } from "./explorationColumns";
import { formatNumber, formatNumericText } from "../../shared/formatNumber";
import { categoryColor, plotColors, sequentialColor } from "../../shared/scientificVisuals";
import { Children, isValidElement, useState, type ReactNode } from "react";
import { Icon } from "../../shared/Icon";
import { Modal } from "../../shared/Modal";
import type { ExplorationResult } from "../../shared/api/workspace";
import "./ExplorationDescription.css";
import { MissingPatternView } from "./MissingPatternView";
import {
  completenessColors,
} from "./GroupCoverageView";
import { type GroupCoverageSelection } from "./coverageSelection";

function DetailWindow({
  children,
  className,
  label,
  windowTitle,
}: {
  children: ReactNode;
  className?: string;
  label?: ReactNode;
  windowTitle?: string;
}) {
  const [opened, setOpened] = useState(false);
  const parts = Children.toArray(children);
  const heading = parts.find(
    (child) => isValidElement(child) && child.type === "summary",
  );
  const title = isValidElement<{ children: ReactNode }>(heading)
    ? heading.props.children
    : "完整数值";
  return (
    <div className={className}>
      <button
        className="text-button"
        type="button"
        aria-haspopup="dialog"
        title={windowTitle ?? (typeof title === "string" ? title : undefined)}
        aria-label={
          windowTitle ?? (typeof title === "string" ? title : undefined)
        }
        onClick={() => setOpened(true)}
      >
        {label ?? title}
      </button>
      {opened && (
        <Modal
          title={
            windowTitle ?? (typeof title === "string" ? title : "描述详情")
          }
          close={() => setOpened(false)}
          layout="reading"
          className="research-detail-window"
        >
          {parts.filter((child) => child !== heading)}
        </Modal>
      )}
    </div>
  );
}

type Summary = NonNullable<ExplorationResult["descriptive"]>;
type MatrixBase = "joint" | "row" | "column";

// Apply the same swap when restoring a saved denominator and when citing a
// displayed one. Both sides of a comparison take their axes from the full pair.
export function matrixOrientation(pair: Summary["pair"]) {
  const rows = new Set<string>(), columns = new Set<string>();
  for (const cell of pair?.cells ?? []) {
    rows.add(cell.row);
    columns.add(cell.column);
  }
  const transpose = columns.size > rows.size && columns.size > 4;
  return {
    transpose,
    convert(base: string): MatrixBase {
      if (base === "row") return transpose ? "column" : "row";
      if (base === "column") return transpose ? "row" : "column";
      return "joint";
    },
  };
}
type Lookup = (request: {column: string; code?: string; bin?: number}) => void;
type Distribution = Summary["variables"][number];
const number = (value: number | null | undefined) =>
  value == null ? "不可计算" : formatNumber(value);
const numericCode = /^[-+]?\d+(?:\.\d+)?$/;
const proportion = (value: number | null | undefined) =>
  value == null ? "不可计算" : `${number(value * 100)}%`;
const unitLabel = (unit: string) =>
  unit === "original_language"
    ? "语言侧对象"
    : unit === "original_society"
      ? "社会记录"
      : "固定连接与未配对原记录";
const ticks = (low: number, high: number) =>
  low === high
    ? [low]
    : Array.from({ length: 5 }, (_, i) => low + ((high - low) * i) / 4);
function PageControls({
  page,
  pages,
  change,
  label,
}: {
  page: number;
  pages: number;
  change: (page: number) => void;
  label: string;
}) {
  if (pages <= 1) return null;
  return (
    <nav className="description-pages" aria-label={label}>
      <button
        disabled={page === 0}
        onClick={() => change(page - 1)}
        aria-label={`${label}上一页`}
      >
        ‹
      </button>
      <span>
        {page + 1} / {pages}
      </span>
      <button
        disabled={page + 1 >= pages}
        onClick={() => change(page + 1)}
        aria-label={`${label}下一页`}
      >
        ›
      </button>
    </nav>
  );
}
function Bars({
  rows,
  percent = false,
  label,
  quantity,
}: {
  rows: {
    label: string;
    id?: string;
    code?: string;
    value: number | null;
    detail?: string;
    color?: string;
    unit?: string;
    highlight?: number;
    choose?: () => void;
  }[];
  percent?: boolean;
  label: string;
  quantity?: string;
}) {
  const [query, setQuery] = useState("");
  const searchable = rows.length > 20;
  const term = searchable ? query.trim().toLowerCase() : "";
  const visible = term
    ? rows.filter(row => `${row.label} ${row.code ?? ""}`.toLowerCase().includes(term))
    : rows;
  const maximum = percent ? 1 : Math.max(1, ...rows.map(row => row.value ?? 0));
  return (
    <div className="description-bars">
      {searchable && (
        <div className="description-bar-filter">
          <input
            type="search"
            aria-label={`查找${label}`}
            placeholder="筛选名称"
            value={query}
            onChange={event => setQuery(event.target.value)}
          />
        </div>
      )}
      {quantity && (
        <div className="distribution-bar-head" aria-hidden="true">
          <span>来源类别</span><span>有效值占比</span><span>{quantity}</span>
        </div>
      )}
      <ul className="description-bars-scroll" aria-label={label}>
        {visible.map(row => (
          <li className="description-bar-row" data-linked={!!row.highlight || undefined} key={row.id ?? row.code ?? row.label}>
            <span className="distribution-category" title={row.code ? `${row.code} · ${row.label}` : row.label}>
              {row.choose ? <button className="distribution-pick" onClick={row.choose}
                aria-label={`选择 ${row.label} 的原记录`}>{row.label}</button> : row.label}{row.code && row.code !== row.label && <small>{row.code}</small>}
            </span>
            <div className="description-bar-track" aria-hidden="true">
              <span style={{ width: `${100 * (row.value ?? 0) / maximum}%`, backgroundColor: row.color }} />
            </div>
            <strong>
              {percent ? proportion(row.value) : number(row.value)}
              {row.unit && ` ${row.unit}`}
            </strong>
            {row.detail && <small>{quantity && <span className="sr-only">{quantity} </span>}{row.detail}
              {!!row.highlight && <span className="distribution-highlight">高亮 {row.highlight}</span>}
            </small>}
          </li>
        ))}
      </ul>
      {term && visible.length === 0 && <p className="distribution-no-match" role="status">没有匹配的名称。</p>}
    </div>
  );
}
function HorizontalAxis({
  low,
  high,
  y,
  label,
}: {
  low: number;
  high: number;
  y: number;
  label: string;
}) {
  return (
    <g className="description-axis">
      <line x1={90} x2={550} y1={y} y2={y} />
      {ticks(low, high).map((tick) => (
        <g key={tick}>
          <line
            x1={90 + (460 * (tick - low)) / (high - low || 1)}
            x2={90 + (460 * (tick - low)) / (high - low || 1)}
            y1={y}
            y2={y + 5}
          />
          <text
            x={90 + (460 * (tick - low)) / (high - low || 1)}
            y={y + 20}
            textAnchor="middle"
          >
            {number(tick)}
          </text>
        </g>
      ))}
      <foreignObject x={12} y={y + 24} width={568} height={42}>
        <div className="distribution-axis-label" title={label}>{label}</div>
      </foreignObject>
    </g>
  );
}
function DistributionView({
  value,
  paired,
  unit,
  categoryLabel,
  categoryFrame,
  members,
  selected,
  choose,
  lookup,
}: {
  lookup?: Lookup;
  members?: ColumnMembers;
  selected?: Set<string>;
  choose?: (keys: string[]) => void;
  categoryFrame?: Distribution["categories"];
  categoryLabel?: (id: string, code: string) => string;
  value: Distribution;
  paired: boolean;
  unit?: string;
}) {
  // Align both sides on the original domain. An absent category can
  // contribute zero records, but a side without a denominator has no rate.
  const actual = new Map((value.categories ?? []).map(category => [category.code, category]));
  const categories = categoryFrame?.length ? categoryFrame.map(category =>
    actual.get(category.code) ?? {...category, weight: 0,
      proportion: value.valid_units ? 0 : null, cumulative_proportion: null})
    : value.categories;
  const cumulative = value.categories?.some(category => category.cumulative_proportion != null);
  const bins = value.histogram ?? [];
  const low = bins.length ? Math.min(...bins.map((bin) => bin.lower)) : 0;
  const high = bins.length ? Math.max(...bins.map((bin) => bin.upper)) : 1;
  const maximum = Math.max(...bins.map((bin) => bin.weight), 1);
  const quantity = paired ? "贡献量" : "原记录数";
  return (
    <div className="description-distribution">
      {!!categories?.length && (
        <Bars
          label="类别有效值比例"
          percent
          quantity={paired ? quantity : "原记录数 / 有效"}
          rows={categories.map((category) => ({
            label: categoryLabel?.(explorationColumnId(value), category.code) ?? category.label,
            code: category.code,
            highlight: members?.categories.get(category.code)?.filter(key => selected?.has(key)).length,
            choose: choose && members?.categories.has(category.code)
              ? () => choose(members.categories.get(category.code)!)
              : lookup ? () => lookup({column: explorationColumnId(value), code: category.code}) : undefined,
            value: category.proportion,
            color: categoryColor(category.code, explorationColumnId(value)),
            detail: `${number(category.weight)}${paired ? "" : " / " + number(value.valid_units)}${category.cumulative_proportion != null ? ` · 累计 ${proportion(category.cumulative_proportion)}` : ""}`,
          }))}
        />
      )}
      {!!bins.length && (
        <div className="description-plot-scroll">
          <svg
            className="description-plot"
            role="img"
            aria-label="连续变量直方图"
            viewBox="0 0 600 285"
          >
            <text x={90} y={18}>
              {quantity}
            </text>
            {(paired ? ticks(0, maximum) : [...new Set(ticks(0, maximum).map(Math.round))]).map((tick) => (
              <g className="description-axis" key={tick}>
                <line
                  x1={90}
                  x2={550}
                  y1={220 - (180 * tick) / maximum}
                  y2={220 - (180 * tick) / maximum}
                  opacity={0.18}
                />
                <text x={80} y={224 - (180 * tick) / maximum} textAnchor="end">
                  {number(tick)}
                </text>
              </g>
            ))}
            {bins.map((bin, index) => (
              <rect
                className="description-fill"
                role={lookup || choose && members?.bins[index]?.length ? "button" : undefined}
                tabIndex={lookup || choose && members?.bins[index]?.length ? 0 : undefined}
                onClick={() => lookup ? lookup({column: explorationColumnId(value), bin: index})
                  : members?.bins[index]?.length && choose?.(members.bins[index])}
                onKeyDown={event => {
                  if ((lookup || members?.bins[index]?.length) && (event.key === "Enter" || event.key === " ")) {
                    event.preventDefault();
                    if (lookup) lookup({column: explorationColumnId(value), bin: index});
                    else if (members) choose?.(members.bins[index]);
                  }
                }}
                data-linked={members?.bins[index]?.some(key => selected?.has(key)) || undefined}
                key={index}
                x={90 + (460 * (bin.lower - low)) / (high - low || 1)}
                y={220 - (180 * bin.weight) / maximum}
                width={Math.max(
                  1,
                  (460 * (bin.upper - bin.lower)) / (high - low || 1) - 1,
                )}
                height={(180 * bin.weight) / maximum}
              >
                <title>
                  {number(bin.lower)}—{number(bin.upper)}：{quantity}{" "}
                  {number(bin.weight)}
                </title>
              </rect>
            ))}
            {value.numeric?.q25 != null &&
              value.numeric.q75 != null &&
              value.numeric.median != null && (
                <g aria-label="中位数与四分位范围" stroke={plotColors.estimate}>
                  <title>
                    中位数 {number(value.numeric.median)}；四分位范围{" "}
                    {number(value.numeric.q25)}—{number(value.numeric.q75)}
                  </title>
                  <text x={550} y={18} textAnchor="end">
                    中位数 {number(value.numeric.median)} · 中间 50% {number(value.numeric.q25)}—{number(value.numeric.q75)}
                  </text>
                  <line
                    x1={
                      90 + (460 * (value.numeric.q25 - low)) / (high - low || 1)
                    }
                    x2={
                      90 + (460 * (value.numeric.q75 - low)) / (high - low || 1)
                    }
                    y1={29}
                    y2={29}
                    strokeWidth={4}
                  />
                  <line
                    x1={
                      90 +
                      (460 * (value.numeric.median - low)) / (high - low || 1)
                    }
                    x2={
                      90 +
                      (460 * (value.numeric.median - low)) / (high - low || 1)
                    }
                    y1={22}
                    y2={36}
                    strokeWidth={2}
                  />
                </g>
              )}
            <HorizontalAxis
              low={low}
              high={high}
              y={220}
              label={unit && unit.length < 36 ? `原测量值（${unit}）` : "原测量值"}
            />
          </svg>
          {unit && unit.length >= 36 && <small className="distribution-unit">{unit}</small>}
        </div>
      )}
      {value.kind === "continuous" && !bins.length && (
        <p>没有可绘制的连续分布。</p>
      )}
      {(value.numeric || value.kind === "ordinal") && (
        <DetailWindow>
          <summary>分布统计</summary>
          <div className="description-counts">
            <span>
              有效 <strong>{value.valid_units}</strong>
            </span>
            <span>
              排除 <strong>{value.excluded_units}</strong>
            </span>
            <span>
              {quantity} <strong>{number(value.weight)}</strong>
            </span>
          </div>
          {!!value.categories?.length && (
            <table>
              <thead>
                <tr>
                  <th>原码／类别</th>
                  <th>{quantity}</th>
                  <th>有效值比例</th>
                  {cumulative && <th>累计比例</th>}
                </tr>
              </thead>
              <tbody>
                {value.categories.map((category) => (
                  <tr key={category.code}>
                    <th>
                      {category.code} · {category.label}
                    </th>
                    <td>{number(category.weight)}</td>
                    <td>{proportion(category.proportion)}</td>
                    {cumulative && (
                      <td>{proportion(category.cumulative_proportion)}</td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {value.numeric && (
            <dl className="description-statistics">
              {(
                [
                  ["最小值", "minimum"],
                  ["Q25", "q25"],
                  ["中位数", "median"],
                  ["Q75", "q75"],
                  ["最大值", "maximum"],
                  ["均值", "mean"],
                  ["标准差", "standard_deviation"],
                ] as const
              ).map(([label, key]) => (
                <div key={key}>
                  <dt>{label}</dt>
                  <dd>{number(value.numeric![key])}</dd>
                </div>
              ))}
            </dl>
          )}
          {!!bins.length && (
            <table>
              <thead>
                <tr>
                  <th>下界</th>
                  <th>上界</th>
                  <th>{quantity}</th>
                </tr>
              </thead>
              <tbody>
                {bins.map((bin, index) => (
                  <tr key={index}>
                    <td>{number(bin.lower)}</td>
                    <td>{number(bin.upper)}</td>
                    <td>{number(bin.weight)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </DetailWindow>
      )}
    </div>
  );
}
function PairedReading({
  value, open, gaps,
}: { value: Summary; open?: () => void; gaps?: () => void }) {
  const coverage = value.pair_coverage;
  const n = value.common_units;
  const pairs = coverage?.pairs;
  const total = pairs != null && pairs > 0 ? pairs : null;
  const count = (v: number) => v.toLocaleString("zh-CN");
  const members = `${languageEntries(value.language_count)}，${count(value.society_count)} 个社会`;
  const label = total === null ? (pairs === 0 ? "范围内没有实际配对" : "共同可用")
    : `${count(total - n)} 对未纳入`;
  return (
    <div className="joint-reading" role="group" aria-label="本次配对">
      <div>
        {pairs !== 0 && (
          <span className="joint-size">
            可用 <strong>{count(n)}</strong>{total && <> / {count(total)}</>} 对
          </span>
        )}
        {open && value.sample_ref
          ? <button type="button" className="text-button" onClick={open}
              aria-label={`查看共同样本（${n} 条配对记录），${members}`}>{members} →</button>
          : <span>{members}</span>}
      </div>
      {coverage && (
        <div>
          {total && (
            <div className="description-sample-ratio" role="img"
              aria-label={`可用 ${count(n)} / ${count(total)} 对实际配对`}
              style={completenessColors}>
              <span style={{ width: `${100 * n / total}%` }} />
            </div>
          )}
          {gaps
            ? <button type="button" className="text-button" onClick={gaps}>{label}，查看缺失</button>
            : <span>{label}</span>}
        </div>
      )}
    </div>
  );
}

export function ExplorationDescription({
  value,
  matrixBase,
  name,
  sourceCategory,
  onPair,
  mode = "distribution",
  unit,
  observationUnit,
  onCommonSelection,
  onOpenSample,
  onOpenMissing,
  onPatternSelection,
  patternContext,
  selectedPattern,
  selectedObjects,
  selectedCoverage,
  onCoverageSelection,
  variableId,
  onVariableChange,
  onObjectSelection,
  members,
  scoped,
  frame,
  siteIndices,
  lookup,
  onPairSelection = onObjectSelection ? (keys: string[]) => onObjectSelection(keys) : undefined,
}: {
  onPairSelection?: (keys: string[], siteIndices?: number[]) => void;
  lookup?: Lookup;
  members?: Map<string, ColumnMembers>;
  scoped?: boolean;
  frame?: Summary;
  siteIndices?: number[] | null;
  value: Summary;
  matrixBase?: { value: string; onChange: (value: string) => void };
  name: (id: string) => string;
  sourceCategory?: (id: string, code: string) => { label?: string | null; description?: string | null } | undefined;
  onPair?: (ids: string[], sample: string[] | null) => void;
  variableId?: string | null;
  onVariableChange?: (variableId: string | null) => void;
  onObjectSelection?: (keys: string[]) => void;
  mode?: "distribution" | "missing";
  unit?: (id: string) => string | undefined;
  observationUnit?: (id: string) => string | undefined;
  onCommonSelection?: () => void;
  onOpenSample?: () => void;
  onOpenMissing?: () => void;
  onPatternSelection?: (reasons: Record<string, string>) => void;
  patternContext?: import("./patternComparison").PatternContext;
  selectedPattern?: Record<string, string> | null;
  selectedObjects?: string[];
  selectedCoverage?: GroupCoverageSelection | null;
  onCoverageSelection?: (
    keys: string[],
    selection: GroupCoverageSelection,
  ) => void;
}) {
  const selected = new Set(selectedObjects);
  const sites = value.sample_sites ?? [];
  const linkedSites = siteIndices?.length ? siteIndices.flatMap(index => sites[index] ?? [])
    : selectedExplorationSites(sites, selectedObjects ?? []);
  const linkedKeys = new Set(linkedSites.map(explorationSiteKey));
  const pointSelected = (point: NonNullable<Summary["pair"]>["points"][number]) =>
    sites.length && (point.language_key || point.society_key)
      ? linkedKeys.has(JSON.stringify([point.language_key, point.society_key]))
      : Object.values(point.object_keys).some(key => selected.has(key));
  const [localBase, setLocalBase] = useState("joint");
  const denominator = matrixBase?.value ?? localBase;
  const setDenominator = matrixBase?.onChange ?? setLocalBase;
  const [matrixPage, setMatrixPage] = useState(0);
  const [columnPage, setColumnPage] = useState(0);
  const [groupPage, setGroupPage] = useState(0);
  const [localReading, setReading] = useState("main");
  const [composition, setComposition] = useState("family");
  const [firstAxis, setFirstAxis] = useState<string | null>(null);
  const [retainSample, setRetainSample] = useState(true);
  const reading = onVariableChange
    ? variableId
      ? `variable:${variableId}`
      : localReading
    : localReading;
  const currentReading =
    reading.startsWith("variable:") &&
    !value.variables.some(
      (item) => `variable:${explorationColumnId(item)}` === reading,
    )
      ? "main"
      : reading;
  const paired = value.basis === "language_equal_paired";
  const sampleColumnCount = (value.sample_column_ids ?? value.sample_variables).length;
  const hasGroupSample = sampleColumnCount > 1;
  const pair = value.pair;
  // Joint points follow the jointly usable sites in order. Keep these
  // positions when a cell contains several links with shared endpoints.
  const usable = sites.flatMap((site, index) => site.common_usable ? [index] : []);
  type Point = NonNullable<Summary["pair"]>["points"][number];
  const originalSite = new Map<Point, number>();
  if (pair?.points && usable.length === pair.points.length) {
    pair.points.forEach((point, index) => originalSite.set(point, usable[index]));
  }
  const selectPoints = (points: Point[], keys: string[]) => {
    if (points.length && points.every(p => originalSite.has(p))) {
      onPairSelection?.(keys, points.map(p => originalSite.get(p)!));
    } else {
      onPairSelection?.(keys);
    }
  };
  const pairColumns = pair?.column_ids ?? pair?.variables ?? [];
  // Use all cells, including categories on other pages, for both the matrix and the bars.
  const rowTotals = new Map<string, number>();
  const columnTotals = new Map<string, number>();
  if (pair?.kind === "category_category") {
    for (const cell of pair.cells ?? []) {
      rowTotals.set(cell.row, (rowTotals.get(cell.row) ?? 0) + cell.weight);
      columnTotals.set(cell.column, (columnTotals.get(cell.column) ?? 0) + cell.weight);
    }
  }
  const {transpose} = matrixOrientation(frame?.pair ?? pair);
  const displayedRows = transpose ? columnTotals : rowTotals;
  const displayedColumns = transpose ? rowTotals : columnTotals;
  const allMatrixRows = [...displayedRows.keys()];
  const allMatrixColumns = [...displayedColumns.keys()];
  const matrixPages = Math.max(1, Math.ceil(allMatrixRows.length / 6));
  const columnPages = Math.max(1, Math.ceil(allMatrixColumns.length / 6));
  const effectiveMatrixPage = Math.min(matrixPage, matrixPages - 1);
  const effectiveColumnPage = Math.min(columnPage, columnPages - 1);
  const matrixRows = allMatrixRows.slice(
    effectiveMatrixPage * 6,
    (effectiveMatrixPage + 1) * 6,
  );
  const matrixColumns = allMatrixColumns.slice(
    effectiveColumnPage * 6,
    (effectiveColumnPage + 1) * 6,
  );
  const groupPages = Math.max(1, Math.ceil((pair?.groups?.length ?? 0) / 5));
  const effectiveGroupPage = Math.min(groupPage, groupPages - 1);
  const visibleGroups =
    pair?.groups?.slice(effectiveGroupPage * 5, (effectiveGroupPage + 1) * 5) ??
    [];
  const rowVariable = pairColumns[transpose ? 1 : 0] ?? "";
  const columnVariable = pairColumns[transpose ? 0 : 1] ?? "";
  const label = (id: string, code: string) => {
    const recorded = value.variables.find(item => explorationColumnId(item) === id)
      ?.categories?.find(item => item.code === code)?.label ?? code;
    if (recorded !== code && !numericCode.test(recorded.trim())) return recorded;
    const source = sourceCategory?.(id, code);
    const sourceName = source?.label?.trim();
    if (sourceName && !numericCode.test(sourceName)) return sourceName;
    return source?.description?.trim() || recorded;
  };
  const axisLabel = (id: string) =>
    `${name(id)}${unit?.(id) ? `（${unit(id)}）` : " · 原测量值"}`;
  const points =
    pair?.kind === "continuous_continuous"
      ? pair.points.filter((point) =>
          pairColumns.every(
            (id) =>
              String(point.values[id] ?? "").trim() !== "" &&
              Number.isFinite(Number(point.values[id])),
          ),
        )
      : [];
  const maximumPointWeight = Math.max(
    ...points.map((point) => point.weight),
    1,
  );
  const bounds =
    pair?.kind === "continuous_continuous" && points.length
      ? [
          Math.min(
            ...points.map((point) => Number(point.values[pairColumns[0]])),
          ),
          Math.max(
            ...points.map((point) => Number(point.values[pairColumns[0]])),
          ),
          Math.min(
            ...points.map((point) => Number(point.values[pairColumns[1]])),
          ),
          Math.max(
            ...points.map((point) => Number(point.values[pairColumns[1]])),
          ),
        ]
      : [0, 1, 0, 1];
  const groupBounds =
    pair?.kind === "category_continuous"
      ? (pair.groups ?? [])
          .flatMap((group) => [
            group.distribution.numeric?.minimum,
            group.distribution.numeric?.maximum,
          ])
          .filter((n): n is number => n != null && Number.isFinite(n))
      : [];
  const groupLow = groupBounds.length ? Math.min(...groupBounds) : 0,
    groupHigh = groupBounds.length ? Math.max(...groupBounds) : 1;
  const singleReading = currentReading.startsWith("variable:")
    ? value.variables.find(
        (item) => `variable:${explorationColumnId(item)}` === currentReading,
      )
    : !pair && value.variables.length === 1
      ? value.variables[0]
      : undefined;
  const recordUnit = (id: string) => {
    const actual = observationUnit?.(id);
    return actual === "original_language_record"
      ? "语言记录"
      : actual === "original_society_record"
        ? "社会记录"
        : value.variables.length === 1 &&
            value.candidate_unit !== "fixed_link_or_unlinked_original"
          ? (value.candidate_unit === "original_language" ? "语言记录" : "社会记录")
          : "原记录";
  };
  const singleMembers = singleReading && members?.get(explorationColumnId(singleReading));
  const allAbsent = singleReading && singleReading.excluded_units > 0 &&
    singleReading.exclusion_reasons?.no_observation === singleReading.excluded_units;
  const jointPairing = paired && !singleReading;
  const valid = singleReading?.valid_units ?? value.common_units;
  const total = singleReading
    ? singleReading.valid_units + singleReading.excluded_units
    : value.candidate_units;
  const unavailable = singleReading?.excluded_units ?? total - valid;
  const familyUnit = value.basis === "society_equal" ? "个社会" : languageCountUnit;
  const hasCoverage =
    !jointPairing && Number.isFinite(total) && total > 0 && total >= valid && valid >= 0;
  const content = (
    <section className="exploration-description" aria-label="描述性分析">
      <header
        className={`description-summary-row${mode === "missing" ? " is-missing" : ""}`}
      >
        {mode !== "missing" && (jointPairing ? (
          <PairedReading value={value} open={onOpenSample} gaps={onOpenMissing} />
        ) : (
          <span className="description-relevant-summary">
            {singleReading ? (
              <>
                {singleMembers && onObjectSelection && singleMembers.valid.size
                  ? <button className="text-button" title="选择完整有效分母" onClick={() => onObjectSelection([...singleMembers.valid])}>有效 <strong>{singleReading.valid_units}</strong></button>
                  : lookup && singleReading.valid_units
                    ? <button className="text-button" title="选择完整有效分母" onClick={() => lookup({column: explorationColumnId(singleReading)})}>有效 <strong>{singleReading.valid_units}</strong></button>
                    : <>有效 <strong>{singleReading.valid_units}</strong></>} /{" "}
                {singleReading.valid_units + singleReading.excluded_units}{" "}
                {recordUnit(explorationColumnId(singleReading))}
                {sampleColumnCount === 1 && value.sample_ref && onOpenSample && (
                  <>{" "}<button className="text-button" onClick={onOpenSample}>样本形成</button></>
                )}
              </>
            ) : onOpenSample && value.sample_ref ? (
              <button className="text-button" onClick={onOpenSample}>
                查看共同样本（{value.common_units} {value.candidate_unit === "original_language" ? languageCountUnit : "个社会"}） →
              </button>
            ) : (
              <>
                共同有效 <strong>{value.common_units}</strong>{" "}
                {value.candidate_unit === "original_language" ? languageCountUnit : "个社会"}
              </>
            )}
          </span>
        ))}
        {mode === "distribution" && hasCoverage && (
          <div className="description-coverage-meter">
            <div
              className="description-sample-ratio"
              style={completenessColors}
              role="img"
              aria-label={`有效 ${number(valid)} / ${number(total)}；未可用 ${number(unavailable)}`}
            >
              <span style={{ width: `${(100 * valid) / total}%` }} />
            </div>
            <small title="含缺失、排除与未确定，可在缺失页查看">
              {singleMembers && onObjectSelection && singleMembers.excluded.size
                ? <button className="text-button" onClick={() => onObjectSelection([...singleMembers.excluded])}>{allAbsent ? "无原观察" : "未可用"} {number(unavailable)}</button>
                : <>{allAbsent ? "无原观察" : "未可用"} {number(unavailable)}</>}
            </small>
          </div>
        )}
        {mode === "distribution" && value.variables.length > 1 && (
          <label className="description-reading-picker">
            显示
            <select
              aria-label="分布读法"
              value={currentReading}
              onChange={(event) => {
                const next = event.target.value;
                if (!onVariableChange) {
                  setReading(next);
                  return;
                }
                const individual = next.startsWith("variable:");
                setReading(individual ? "main" : next);
                onVariableChange(
                  individual ? next.slice("variable:".length) : null,
                );
              }}
            >
              <option value="main">
                {value.variables.length === 1
                  ? "变量分布"
                  : pair
                    ? "所选两变量的联合分布"
                    : "所选变量分别分布"}
              </option>
              {value.variables.length > 1 &&
                value.variables.map((item) => (
                  <option
                    key={explorationColumnId(item)}
                    value={`variable:${explorationColumnId(item)}`}
                  >
                    {name(explorationColumnId(item))}（单变量）
                  </option>
                ))}
            </select>
          </label>
        )}
        {mode !== "missing" && (
          <span className="description-counting-basis">
            {singleReading
              ? "原记录等权"
              : scoped && paired ? "保留原配对权重"
              : paired || value.basis === "language_equal"
                ? "语言等权"
                : "社会等权"}
          </span>
        )}
      </header>
      {firstAxis && value.variables.length > 2 && mode === "distribution" && (
        <div className="description-pair-controls">
          <strong>{name(firstAxis)}</strong><span>选择要与它联看的变量</span>
          <label>
          <input
            type="checkbox"
            checked={retainSample}
            onChange={(event) => setRetainSample(event.target.checked)}
          />
          保留本组共同样本
          </label>
        </div>
      )}
      {mode === "missing" && (
        <MissingPatternView
          value={value}
          name={name}
          unitLabel={unitLabel}
          recordUnit={recordUnit}
          onCommonSelection={onCommonSelection}
          onPatternSelection={onPatternSelection}
          patternContext={patternContext}
          selectedPattern={selectedPattern}
          selectedObjects={selectedObjects}
          members={members}
          scoped={scoped}
          linkedSites={linkedSites}
          onObjectSelection={onObjectSelection}
          selectedCoverage={selectedCoverage}
          onCoverageSelection={onCoverageSelection}
        />
      )}
      {mode === "distribution" && (
        <div className="description-reading-layout">
          <div
            className={`description-main${currentReading === "main" && value.variables.length > 2 && !pair ? " is-small-multiples" : ""}`}
          >
            {currentReading === "main" &&
              pair?.kind === "category_category" && (
                <div className="description-joint">
                  <h3>联合分布</h3>
                  <div className="description-matrix-axes">
                    <span title={name(rowVariable)}>
                      行 ↓ {name(rowVariable)}
                    </span>
                    <span title={name(columnVariable)}>
                      列 → {name(columnVariable)}
                    </span>
                  </div>
                  <label className="description-reading-picker">
                    比例分母
                    <select value={denominator} onChange={event => setDenominator(event.target.value)}>
                      <option value="joint">全部共同样本</option>
                      <option value="row">每一行内</option>
                      <option value="column">每一列内</option>
                    </select>
                  </label>
                  <p className="description-basis">
                    {paired
                      ? scoped ? "比例下方显示权重之比。每对保留它在完整样本中的权重。"
                        : "比例下方显示权重之比。每个语言侧对象的权重合计为 1，均分给与它配对且纳入比较的社会。"
                      : "比例下方显示该格记录数 / " + (denominator === "joint" ? "共同样本总数" : denominator === "row" ? "该行总数" : "该列总数") + "。"}
                    {!scoped && (selectedPattern || selectedCoverage || !!selectedObjects?.length) && "当前选区不改变本表的统计范围。"}
                  </p>
                  <PageControls
                    page={effectiveMatrixPage}
                    pages={matrixPages}
                    change={setMatrixPage}
                    label="矩阵行"
                  />
                  <PageControls
                    page={effectiveColumnPage}
                    pages={columnPages}
                    change={setColumnPage}
                    label="矩阵列"
                  />
                  <div className="description-table-scroll">
                    <table className="description-heatmap">
                      <thead>
                        <tr>
                          <th>行 ↓ / 列 →</th>
                          {matrixColumns.map((column) => (
                            <th key={column}>
                              {label(columnVariable, column)}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {matrixRows.map((row) => (
                          <tr key={row}>
                            <th>{label(rowVariable, row)}</th>
                            {matrixColumns.map((column) => {
                              const cell = pair.cells?.find((cell) =>
                                transpose
                                  ? cell.column === row && cell.row === column
                                  : cell.row === row && cell.column === column,
                              );
                              const fraction = denominator === "joint" ? cell?.joint_proportion
                                : (denominator === "row") !== transpose ? cell?.row_proportion : cell?.column_proportion;
                              const base = denominator === "joint" ? value.total_weight
                                : denominator === "row" ? displayedRows.get(row) : displayedColumns.get(column);
                              const contributors = cell && pair.points?.filter(point =>
                                String(point.values[rowVariable]) === row && String(point.values[columnVariable]) === column);
                              const keys = [...new Set(contributors?.flatMap(p => Object.values(p.object_keys)))];
                              const linked = contributors?.filter(pointSelected).length;
                              return (
                                <td
                                  key={column}
                                  data-linked={linked ? (linked === contributors?.length ? "all" : "part") : undefined}
                                  style={{
                                    background:
                                      fraction != null
                                        ? sequentialColor(fraction, 0, 1)
                                        : undefined,
                                    color: fraction != null && fraction > 0.91 ? "white" : "#000",
                                  }}
                                  title={
                                    cell
                                      ? `贡献量 ${number(cell.weight)}；行条件比例 ${proportion(transpose ? cell.column_proportion : cell.row_proportion)}；列条件比例 ${proportion(transpose ? cell.row_proportion : cell.column_proportion)}`
                                      : "未返回该组合"
                                  }
                                >
                                  {cell && keys.length && onPairSelection ?
                                    <button className="distribution-cell-pick" onClick={() => selectPoints(contributors ?? [], keys)}
                                      aria-pressed={linked ? (linked === contributors?.length ? true : "mixed") : false}
                                      aria-label={`选择 ${label(rowVariable, row)} × ${label(columnVariable, column)}`}>{proportion(fraction)}</button>
                                    : cell ? proportion(fraction) : "—"}
                                  {!!linked && linked !== contributors?.length && <small>其中高亮 {linked}</small>}
                                  {cell && fraction != null && base != null && base > 0 && (
                                    <small>{number(cell.weight)} / {number(base)}</small>
                                  )}
                                </td>
                              );
                            })}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <DetailWindow>
                    <summary>联合与条件比例数值</summary>
                    <table>
                      {transpose && <caption>下表按原变量顺序列出。图中的行对应表中的列，图中的列对应表中的行。</caption>}
                      <thead>
                        <tr>
                          <th>行类别 · {name(pairColumns[0])}</th>
                          <th>列类别 · {name(pairColumns[1])}</th>
                          <th>权重</th>
                          <th>联合比例</th>
                          <th>行条件比例 · {name(pairColumns[0])}</th>
                          <th>列条件比例 · {name(pairColumns[1])}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {pair.cells?.map((cell, index) => (
                          <tr key={index}>
                            <th>{cell.row}</th>
                            <th>{cell.column}</th>
                            <td>{number(cell.weight)}</td>
                            <td>{proportion(cell.joint_proportion)}</td>
                            <td>{proportion(cell.row_proportion)}</td>
                            <td>{proportion(cell.column_proportion)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </DetailWindow>
                </div>
              )}
            {currentReading === "main" &&
              pair?.kind === "category_continuous" && (
                <div>
                  <h3>{pairColumns.map(name).join(" × ")}</h3>
                  <div className="description-plot-scroll">
                    <svg
                      className="description-plot"
                      role="img"
                      aria-label="分组箱线图"
                      viewBox={`-130 0 715 ${Math.max(110, visibleGroups.length * 45 + 70)}`}
                    >
                      {visibleGroups.map((group, index) => {
                        const stats = group.distribution.numeric;
                        if (
                          !stats ||
                          stats.minimum == null ||
                          stats.maximum == null ||
                          stats.q25 == null ||
                          stats.q75 == null ||
                          stats.median == null
                        )
                          return null;
                        const x = (n: number) =>
                            90 +
                            (460 * (n - groupLow)) /
                              (groupHigh - groupLow || 1),
                          y = 25 + index * 45;
                        return (
                          <g key={group.category}>
                            <foreignObject x={-125} y={y - 19} width={202} height={40}>
                              <div className="distribution-group-label">
                                <span title={label(pairColumns.find(id => id !== explorationColumnId(group.distribution)) ?? "", group.category)}>
                                  {label(pairColumns.find(id => id !== explorationColumnId(group.distribution)) ?? "", group.category)}
                                </span>
                                <small>{paired ? "贡献记录" : "有效记录"} {group.distribution.valid_units}</small>
                              </div>
                            </foreignObject>
                            <line
                              className="description-whisker"
                              x1={x(stats.minimum)}
                              x2={x(stats.maximum)}
                              y1={y}
                              y2={y}
                            />
                            <line
                              className="description-whisker"
                              x1={x(stats.minimum)}
                              x2={x(stats.minimum)}
                              y1={y - 7}
                              y2={y + 7}
                            />
                            <line
                              className="description-whisker"
                              x1={x(stats.maximum)}
                              x2={x(stats.maximum)}
                              y1={y - 7}
                              y2={y + 7}
                            />
                            <rect
                              className="description-box"
                              x={x(stats.q25)}
                              y={y - 11}
                              width={Math.max(1, x(stats.q75) - x(stats.q25))}
                              height={22}
                            />
                            <line
                              className="description-median"
                              x1={x(stats.median)}
                              x2={x(stats.median)}
                              y1={y - 11}
                              y2={y + 11}
                            />
                            <title>
                              {group.category}：最小值 {number(stats.minimum)}
                              ；Q25 {number(stats.q25)}；中位数{" "}
                              {number(stats.median)}
                              ；Q75 {number(stats.q75)}；最大值{" "}
                              {number(stats.maximum)}
                              ；权重 {number(group.distribution.weight)}
                            </title>
                          </g>
                        );
                      })}
                      <HorizontalAxis
                        low={groupLow}
                        high={groupHigh}
                        y={Math.max(40, visibleGroups.length * 45 + 5)}
                        label={axisLabel(
                          (pair.groups?.[0]
                            ? explorationColumnId(pair.groups[0].distribution)
                            : undefined) ?? pairColumns[1],
                        )}
                      />
                    </svg>
                  </div>
                  <p className="description-basis">
                    线：最小值—最大值 · 箱：Q25—Q75 · 竖线：中位数 ·{" "}
                    {paired ? scoped ? "按原配对权重" : "语言等权贡献" : "原记录等权"}
                  </p>
                  <PageControls
                    page={effectiveGroupPage}
                    pages={groupPages}
                    change={setGroupPage}
                    label="箱线图类别"
                  />
                  <DetailWindow>
                    <summary>各组完整数值</summary>
                    {pair.groups?.map((group) => (
                      <div key={group.category}>
                        <h4>{group.category}</h4>
                        <DistributionView
                          value={group.distribution}
                          paired={paired}
                          unit={unit?.(explorationColumnId(group.distribution))}
                        />
                      </div>
                    ))}
                  </DetailWindow>
                </div>
              )}
            {currentReading === "main" &&
              pair?.kind === "continuous_continuous" && (
                <div>
                  <h3>{pairColumns.map(name).join(" × ")}</h3>
                  {points.length ? (
                    <div className="description-plot-scroll">
                      <svg
                        className="description-plot"
                        role={onObjectSelection ? "group" : "img"}
                        aria-label="连续变量散点图"
                        viewBox="0 0 600 340"
                      >
                        <title>{pairColumns.map(name).join(" × ")}</title>
                        {ticks(bounds[2], bounds[3]).map((tick) => (
                          <g className="description-axis" key={tick}>
                            <line
                              x1={90}
                              x2={550}
                              y1={
                                270 -
                                (230 * (tick - bounds[2])) /
                                  (bounds[3] - bounds[2] || 1)
                              }
                              y2={
                                270 -
                                (230 * (tick - bounds[2])) /
                                  (bounds[3] - bounds[2] || 1)
                              }
                              opacity={0.18}
                            />
                            <text
                              x={80}
                              y={
                                274 -
                                (230 * (tick - bounds[2])) /
                                  (bounds[3] - bounds[2] || 1)
                              }
                              textAnchor="end"
                            >
                              {number(tick)}
                            </text>
                          </g>
                        ))}
                        <foreignObject x={12} y={0} width={568} height={30}>
                          <div className="distribution-axis-label" title={axisLabel(pairColumns[1])}>{axisLabel(pairColumns[1])}</div>
                        </foreignObject>
                        <g
                          aria-label="共同样本坐标边际"
                          className="description-rugs"
                          stroke={plotColors.estimate}
                        >
                          {points.map((point, index) => {
                            const x =
                              90 +
                              (460 *
                                (Number(point.values[pairColumns[0]]) -
                                  bounds[0])) /
                                (bounds[1] - bounds[0] || 1);
                            const y =
                              270 -
                              (230 *
                                (Number(point.values[pairColumns[1]]) -
                                  bounds[2])) /
                                (bounds[3] - bounds[2] || 1);
                            const length =
                              (12 * point.weight) / maximumPointWeight;
                            return (
                              <g key={index}>
                                <title>
                                  边际原观察 · 权重 {number(point.weight)}
                                </title>
                                <line x1={x} x2={x} y1={32} y2={32 - length} />
                                <line
                                  x1={562}
                                  x2={562 + length}
                                  y1={y}
                                  y2={y}
                                />
                              </g>
                            );
                          })}
                        </g>
                        {points.map((point, index) => {
                          const keys = [
                            ...new Set(Object.values(point.object_keys)),
                          ];
                          const selected =
                            keys.length > 0 &&
                            pointSelected(point);
                          const choose =
                            onPairSelection && keys.length
                              ? () => selectPoints([point], keys)
                              : undefined;
                          return (
                            <circle
                              className="description-fill"
                              key={index}
                              cx={
                                90 +
                                (460 *
                                  (Number(point.values[pairColumns[0]]) -
                                    bounds[0])) /
                                  (bounds[1] - bounds[0] || 1)
                              }
                              cy={
                                270 -
                                (230 *
                                  (Number(point.values[pairColumns[1]]) -
                                    bounds[2])) /
                                  (bounds[3] - bounds[2] || 1)
                              }
                              r={selected ? 5 : 3.5}
                              opacity={selected ? 1 : 0.55}
                              role={choose ? "button" : undefined}
                              tabIndex={choose ? 0 : undefined}
                              aria-pressed={choose ? selected : undefined}
                              onClick={choose}
                              onKeyDown={
                                choose
                                  ? (event) => {
                                      if (
                                        event.key === "Enter" ||
                                        event.key === " "
                                      ) {
                                        event.preventDefault();
                                        choose();
                                      }
                                    }
                                  : undefined
                              }
                            >
                              <title>
                                {pairColumns
                                  .map(
                                    (id) =>
                                      `${name(id)} ${number(Number(point.values[id]))}`,
                                  )
                                  .join("；")}
                                ；权重 {number(point.weight)}；
                                {Object.values(point.object_keys).join("、")}
                              </title>
                            </circle>
                          );
                        })}
                        <HorizontalAxis
                          low={bounds[0]}
                          high={bounds[1]}
                          y={270}
                          label={axisLabel(pairColumns[0])}
                        />
                      </svg>
                    </div>
                  ) : (
                    <p>没有可绘制的数值配对。</p>
                  )}
                  <p className="description-basis">
                    每点为返回的原对象贡献，点大小不表示权重；上／右边缘短线为同一共同样本的坐标边际，长度表示原贡献权重。
                  </p>
                  {points.length !== pair.points.length && (
                    <p role="alert">
                      {pair.points.length - points.length}{" "}
                      条配对包含非数值，未绘制；保留在原记录明细中。
                    </p>
                  )}
                  <DetailWindow>
                    <summary>配对原记录与权重</summary>
                    <div className="description-table-scroll">
                      <table>
                        <thead>
                          <tr>
                            {pairColumns.map((id) => (
                              <th key={id}>{name(id)}</th>
                            ))}
                            <th>权重</th>
                            <th>原对象</th>
                          </tr>
                        </thead>
                        <tbody>
                          {pair.points.map((point, index) => (
                            <tr key={index}>
                              {pairColumns.map((id) => (
                                <td key={id}>
                                  {formatNumericText(String(point.values[id]))}
                                </td>
                              ))}
                              <td>{number(point.weight)}</td>
                              <td>
                                {Object.values(point.object_keys).join("、")}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </DetailWindow>
                </div>
              )}
            {pair?.kind === "category_category" &&
              currentReading === "main" && (
                <section
                  className="description-joint-marginals"
                  aria-label="共同样本边际分布"
                >
                  <h3>在同一批样本中分别看两个变量</h3>
                  <p className="description-basis">
                    {paired ? "每类的权重之和" : "每类的记录数"}，合计 {number(value.total_weight)}
                  </p>
                  <div className="description-marginal-columns">
                    {pairColumns.map((id, axis) => {
                      const totals = axis === 0 ? rowTotals : columnTotals;
                      return (
                        <div key={id}>
                          <h4>{name(id)}</h4>
                          <Bars
                            label={`${name(id)}边际权重`}
                            rows={[...totals].map(([code, weight]) => ({
                              id: code,
                              label: label(id, code),
                              value: weight,
                            }))}
                          />
                        </div>
                      );
                    })}
                  </div>
                </section>
              )}
            {value.variables
              .filter(
                (item) =>
                  currentReading === `variable:${explorationColumnId(item)}` ||
                  (currentReading === "main" && !pair),
              )
              .map((item) => (
                <div
                  className="description-variable"
                  key={explorationColumnId(item)}
                >
                  {value.variables.length > 1 && (
                    <h3>
                      {name(explorationColumnId(item))}
                      {value.variables.length > 2 && onPair && (
                        <button
                          className="text-button"
                          aria-pressed={firstAxis === explorationColumnId(item)}
                          onClick={() => {
                            const id = explorationColumnId(item);
                            if (firstAxis && firstAxis !== id) {
                              onPair(
                                [firstAxis, id],
                                retainSample
                                  ? (value.sample_column_ids ??
                                      value.sample_variables)
                                  : null,
                              );
                              setFirstAxis(null);
                            } else setFirstAxis(firstAxis === id ? null : id);
                          }}
                        >
                          {firstAxis === explorationColumnId(item)
                            ? "已选第一轴"
                            : firstAxis
                              ? "与此变量联看"
                              : "选作第一轴"}
                        </button>
                      )}
                    </h3>
                  )}
                  {value.variables.length > 1 && !singleReading && (
                    <p className="description-basis">
                      有效 {item.valid_units} /{" "}
                      {item.valid_units + item.excluded_units}{" "}
                      {recordUnit(explorationColumnId(item))}
                    </p>
                  )}
                  <DistributionView
                    value={item}
                    categoryFrame={frame?.variables.find(v => explorationColumnId(v) === explorationColumnId(item))?.categories}
                    members={members?.get(explorationColumnId(item))}
                    selected={selected}
                    choose={onObjectSelection}
                    lookup={lookup}
                    categoryLabel={label}
                    paired={false}
                    unit={unit?.(explorationColumnId(item))}
                  />
                </div>
              ))}
          </div>
          {(!singleReading || !hasGroupSample) && (
            <section
              className="description-context description-composition"
              aria-label="样本构成"
            >
              <div className="description-composition-heading">
                {(!!value.family_composition?.length ||
                  !!value.area_composition?.length) && (
                  <label className="description-reading-picker">
                    样本构成
                    <select
                      aria-label="样本构成维度"
                      value={
                        composition === "family" &&
                        !value.family_composition?.length
                          ? "area"
                          : composition
                      }
                      onChange={(event) => setComposition(event.target.value)}
                    >
                      {!!value.family_composition?.length && (
                        <option value="family">语系</option>
                      )}
                      {!!value.area_composition?.length && (
                        <option value="area">社会 Area</option>
                      )}
                    </select>
                  </label>
                )}
                <p className="description-basis">
                  {!hasGroupSample ? "有效样本" : "整组共同样本"} ·{" "}
                  {paired
                    ? scoped ? "按原配对权重" : "语言等权贡献量"
                    : value.basis === "language_equal"
                      ? "语言等权"
                      : "社会等权"}
                </p>
              </div>
              {composition === "family" &&
              !!value.family_composition?.length ? (
                <Bars
                  label={`${!hasGroupSample ? "有效样本" : "共同样本"}语系权重`}
                  rows={[...value.family_composition].sort((a, b) => b.weight - a.weight).map((group) => ({
                    id: group.root ?? undefined,
                    label: group.name ?? group.root ?? "未知语系",
                    value: group.weight,
                    unit: group.units === group.weight ? familyUnit : undefined,
                    detail:
                      group.units !== group.weight
                        ? `${group.units} ${familyUnit}`
                        : undefined,
                  }))}
                />
              ) : !!value.area_composition?.length ? (
                <Bars
                  label={`${!hasGroupSample ? "有效样本" : "共同样本"}社会区域权重`}
                  rows={[...value.area_composition].sort((a, b) => b.weight - a.weight).map((group) => ({
                    label: group.area ?? "未知 Area",
                    value: group.weight,
                    unit: group.units === group.weight ? "社会记录" : undefined,
                    detail:
                      group.units !== group.weight
                        ? `${group.units} 社会记录`
                        : undefined,
                  }))}
                />
              ) : (
                <p className="description-basis">未提供样本构成汇总</p>
              )}
            </section>
          )}
        </div>
      )}
    </section>
  );
  return <div className="description-display">{content}</div>;
}
