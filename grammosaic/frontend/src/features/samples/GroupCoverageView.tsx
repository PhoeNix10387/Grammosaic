import { explorationCoverageColumnId } from "./explorationColumns";
import { formatNumber } from "../../shared/formatNumber";
import {
  Fragment,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";
import type { ExplorationResult } from "../../shared/api/workspace";
import {
  coverageBucket,
  coverageStates,
  type GroupCoverageSelection,
} from "./coverageSelection";
import { availabilityColors, plotColors } from "../../shared/scientificVisuals";
import "./GroupCoverageView.css";

type Summary = NonNullable<ExplorationResult["descriptive"]>;
type Row = NonNullable<Summary["grouped_coverage"]>[number]["rows"][number];
type Metric = "count" | "proportion" | "candidate";
const rowsPerPage = 8;
export const completenessColors = {
  "--completeness-usable": availabilityColors.usable,
  "--completeness-missing-ink": availabilityColors.unavailableInk,
  "--completeness-missing": availabilityColors.unavailable,
  "--completeness-uncertain": availabilityColors.unresolved,
} as CSSProperties;

const percent = (n: number, total: number) =>
  total ? `${formatNumber((n / total) * 100)}%` : "—";

function orderGroups(rows: Row[], metric: Metric, ascending: boolean) {
  const score = (row: Row) => {
    if (metric === "candidate") return row.candidate_count;
    if (metric === "count") return row.common_count;
    return row.candidate_count ? row.common_count / row.candidate_count : 0;
  };
  return [...rows].sort(
    (a, b) =>
      (metric === "proportion"
        ? Number(b.candidate_count > 0) - Number(a.candidate_count > 0)
        : 0) ||
      (ascending ? 1 : -1) * (score(a) - score(b)) ||
      a.label.localeCompare(b.label),
  );
}

export function GroupCoverageView({
  value,
  name,
  mode = "coverage",
  selectedObjects = [],
  selectedCoverage,
  onSelection,
}: {
  value: Summary;
  name: (id: string) => string;
  mode?: "coverage" | "sample";
  selectedObjects?: string[];
  selectedCoverage?: GroupCoverageSelection | null;
  onSelection?: (keys: string[], selection: GroupCoverageSelection) => void;
}) {
  const [dimension, setDimension] = useState("family");
  const [metric, setMetric] = useState<Metric>("count");
  const [ascending, setAscending] = useState(false);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const [columnIndex, setColumnIndex] = useState(0);
  const container = useRef<HTMLElement>(null);
  const [columnCount, setColumnCount] = useState(3);
  const dimensions = value.grouped_coverage ?? [];
  const current =
    dimensions.find((item) => item.dimension === dimension) ?? dimensions[0];
  const hasGroups = Boolean(current);
  useEffect(() => {
    if (!container.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      setColumnCount(
        Math.max(1, Math.floor((entry.contentRect.width - 180) / 155) - 1),
      );
    });
    observer.observe(container.current);
    return () => observer.disconnect();
  }, [hasGroups]);
  const [detail, setDetail] = useState<Omit<
    GroupCoverageSelection,
    "status"
  > | null>(null);
  const details = useRef<HTMLDivElement>(null);
  const origin = useRef<HTMLButtonElement | null>(null);
  useLayoutEffect(() => {
    if (detail)
      details.current?.scrollIntoView?.({
        block: "nearest",
        inline: "nearest",
      });
  }, [detail]);
  const lastSelection = useRef<GroupCoverageSelection | null>(null);
  useEffect(() => {
    const previous = lastSelection.current;
    lastSelection.current = selectedCoverage ?? null;
    if (!selectedCoverage || (
      previous?.dimension === selectedCoverage.dimension &&
      previous.group_key === selectedCoverage.group_key &&
      explorationCoverageColumnId(previous) === explorationCoverageColumnId(selectedCoverage) &&
      previous.status === selectedCoverage.status
    ))
      return;
    const group = dimensions.find(
      (item) => item.dimension === selectedCoverage.dimension,
    );
    const rowIndex = orderGroups(group?.rows ?? [], "count", false).findIndex(
      (row) => row.key === selectedCoverage.group_key,
    );
    setDetail(selectedCoverage);
    setDimension(selectedCoverage.dimension);
    setPage(Math.floor(Math.max(0, rowIndex) / rowsPerPage));
    setMetric("count");
    setAscending(false);
    setColumnIndex(
      Math.max(
        0,
        (value.sample_column_ids ?? value.sample_variables).indexOf(
          explorationCoverageColumnId(selectedCoverage) ?? "",
        ),
      ),
    );
    setSearch("");
  }, [selectedCoverage]);
  if (!current)
    return <p className="group-coverage-caption">尚无组别覆盖资料。</p>;
  const unit = current.unit === "language" ? "语言侧对象" : "社会";
  const chosen = new Set(selectedObjects);
  const keys = (indices: number[]) => [
    ...new Set(
      indices.flatMap((index) => value.sample_sites![index].object_keys),
    ),
  ];
  const selected = (
    indices: number[],
    group_key: string | null,
    variable_id: string | null,
    status: GroupCoverageSelection["status"],
  ) => {
    if (selectedCoverage)
      return (
        selectedCoverage.dimension === current.dimension &&
        selectedCoverage.group_key === group_key &&
        explorationCoverageColumnId(selectedCoverage) === variable_id &&
        selectedCoverage.status === status
      );
    if (!chosen.size) return false;
    const objects = keys(indices);
    return objects.length > 0 && objects.every((key) => chosen.has(key));
  };
  const coordinate = (row: Row, cell: Row["cells"][number]) => ({
    dimension: current.dimension,
    group_key: row.key,
    variable_id: cell.variable_id ?? null,
    ...(cell.column_id ? { column_id: cell.column_id } : {}),
  });
  const select = (indices: number[], selection: GroupCoverageSelection) => {
    lastSelection.current = selection;
    onSelection?.(keys(indices), selection);
  };
  const term = search.trim().toLocaleLowerCase();
  const rows = orderGroups(
    current.rows.filter(
      (row) =>
        row.label.toLocaleLowerCase().includes(term) ||
        row.key?.toLocaleLowerCase().includes(term),
    ),
    metric,
    ascending,
  );
  const pages = Math.max(1, Math.ceil(rows.length / rowsPerPage));
  const effectivePage = Math.min(page, pages - 1);
  const variables = value.sample_column_ids ?? value.sample_variables;
  const columns = Math.max(1, Math.ceil(variables.length / columnCount));
  const effectiveColumn = Math.min(
    Math.floor(columnIndex / columnCount),
    columns - 1,
  );
  const visibleVariables = [
    ...variables.slice(
      effectiveColumn * columnCount,
      (effectiveColumn + 1) * columnCount,
    ),
    null,
  ];
  const detailRow =
    detail?.dimension === current.dimension &&
    visibleVariables.includes(explorationCoverageColumnId(detail))
      ? current.rows.find((row) => row.key === detail.group_key)
      : undefined;
  const detailCell = detailRow?.cells.find(
    (cell) =>
      explorationCoverageColumnId(cell) === explorationCoverageColumnId(detail),
  );
  const controls = (
    label: string,
    p: number,
    count: number,
    update: (n: number) => void,
  ) =>
    count > 1 && (
      <nav className="group-coverage-pages" aria-label={label}>
        <button
          aria-label={`${label}上一页`}
          disabled={p === 0}
          onClick={() => update(p - 1)}
        >
          ‹
        </button>
        <span>
          {p + 1} / {count}
        </span>
        <button
          aria-label={`${label}下一页`}
          disabled={p + 1 === count}
          onClick={() => update(p + 1)}
        >
          ›
        </button>
      </nav>
    );
  const bucketButton = (
    label: string,
    row: Row,
    cell: Row["cells"][number],
    status: GroupCoverageSelection["status"],
    track?: ReactNode,
  ) => {
    const { count, indices } = coverageBucket(row, cell, status);
    return (
      <button
        key={status}
        disabled={!onSelection}
        aria-pressed={selected(
          indices,
          row.key,
          explorationCoverageColumnId(cell),
          status,
        )}
        onClick={() => select(indices, { ...coordinate(row, cell), status })}
      >
        <span>
          {label} {formatNumber(count)}
        </span>
        {track}
      </button>
    );
  };
  const maxCandidate = Math.max(
    1,
    ...current.rows.map((row) => row.candidate_count),
  );
  const sampleBar = (count: number, kind: "candidate" | "common") => (
    <span className="group-coverage-sample-track" aria-hidden="true">
      <span
        className={`group-coverage-sample-${kind}`}
        style={{ width: `${(100 * count) / maxCandidate}%` }}
      />
    </span>
  );
  return (
    <section
      ref={container}
      className="group-coverage"
      style={completenessColors}
      aria-label={mode === "coverage" ? "组别变量覆盖" : "候选与共同样本"}
    >
      <div className="group-coverage-tools">
        <label>
          分组
          <select
            aria-label="覆盖分组"
            value={current.dimension}
            onChange={(event) => {
              setDimension(event.target.value);
              setPage(0);
              setDetail(null);
            }}
          >
            {dimensions.map((item) => (
              <option key={item.dimension} value={item.dimension}>
                {item.dimension === "family" ? "语系" : "Area"}
              </option>
            ))}
          </select>
        </label>
        <label>
          排序
          <select
            aria-label="覆盖排序"
            value={metric}
            onChange={(event) => {
              setMetric(event.target.value as Metric);
              setPage(0);
            }}
          >
            <option value="count">共同数量</option>
            <option value="proportion">共同比例</option>
            <option value="candidate">候选数量</option>
          </select>
        </label>
        <button
          aria-label="反转覆盖排序"
          onClick={() => setAscending(!ascending)}
        >
          {ascending ? "升序 ↑" : "降序 ↓"}
        </button>
        <label>
          查找组别
          <input
            aria-label="查找覆盖组别"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
              setPage(0);
            }}
          />
        </label>
      </div>
      <p className="group-coverage-caption">
        各组以候选{unit}数为分母。
        {current.unit === "language" && "同一对象可有多条来源记录，层级可能是语言、方言或语族。"}
        {mode === "sample" && "条长表示数量，点选可查看成员。"}
        {current.dimension === "area" &&
          "同一语言可能对应多个地区，需分别解读。"}
      </p>
      {mode === "coverage" && (
        <>
          <div className="group-coverage-legend">
            <span>
              <i className="group-coverage-available" />
              可用
            </span>
            <span>
              <i className="group-coverage-missing" />
              未可用
            </span>
            <span>
              <i className="group-coverage-uncertain" />
              未确定
            </span>
            <span>
              <i style={{ background: plotColors.axis }} />
              未纳入
            </span>
          </div>
          {controls("覆盖变量", effectiveColumn, columns, (next) =>
            setColumnIndex(next * columnCount),
          )}
        </>
      )}
      <div className="group-coverage-scroll">
        <table className="group-coverage-table">
          <thead>
            <tr>
              <th scope="col">
                {current.dimension === "family" ? "语系" : "Area"}
              </th>
              {mode === "coverage" ? (
                visibleVariables.map((id) => (
                  <th
                    key={id ?? "common"}
                    scope="col"
                    title={id ? name(id) : "全部变量共同可用"}
                  >
                    <span className="group-coverage-variable-name">
                      {id ? name(id) : "共同"}
                    </span>
                  </th>
                ))
              ) : (
                <th scope="col">候选与共同样本（{unit}）</th>
              )}
            </tr>
          </thead>
          <tbody>
            {rows
              .slice(
                effectivePage * rowsPerPage,
                (effectivePage + 1) * rowsPerPage,
              )
              .map((row) => {
                const common = row.cells.find(
                  (cell) => explorationCoverageColumnId(cell) === null,
                )!;
                return (
                  <Fragment key={row.key ?? "unknown"}>
                    <tr>
                      <th scope="row" title={row.label}>
                        {row.label}
                        <div className="group-coverage-caption">
                          {mode === "coverage"
                            ? `候选 ${formatNumber(row.candidate_count)}`
                            : `共同比例 ${percent(row.common_count, row.candidate_count)}`}
                        </div>
                      </th>
                      {mode === "coverage" ? (
                        visibleVariables.map((id) => {
                          const cell = row.cells.find(
                            (item) => explorationCoverageColumnId(item) === id,
                          )!;
                          return (
                            <td key={id ?? "common"}>
                              <button
                                className="group-coverage-cell"
                                aria-label={`${row.label} · ${id ? name(id) : "共同"}：可用 ${formatNumber(cell.usable_count)} / ${formatNumber(row.candidate_count)}`}
                                aria-pressed={
                                  selectedCoverage
                                    ? selectedCoverage.dimension ===
                                        current.dimension &&
                                      selectedCoverage.group_key === row.key &&
                                      explorationCoverageColumnId(
                                        selectedCoverage,
                                      ) === id
                                    : selected(
                                        cell.usable_site_indices,
                                        row.key,
                                        id,
                                        "usable",
                                      )
                                }
                                aria-expanded={
                                  detailRow === row && cell === detailCell
                                }
                                ref={
                                  detailRow === row && cell === detailCell
                                    ? origin
                                    : null
                                }
                                onClick={() => {
                                  const position = coordinate(row, cell);
                                  setDetail(position);
                                  select(cell.usable_site_indices, {
                                    ...position,
                                    status: "usable",
                                  });
                                }}
                              >
                                <span
                                  className="group-coverage-strip"
                                  aria-hidden="true"
                                >
                                  {(
                                    [
                                      ["available", cell.usable_count],
                                      ["missing", cell.unavailable_count],
                                      ["uncertain", cell.unresolved_count],
                                      [
                                        "excluded",
                                        cell.excluded_by_selection_count ?? 0,
                                      ],
                                    ] as const
                                  ).map(([kind, count]) => (
                                    <span
                                      key={kind}
                                      className={`group-coverage-${kind}`}
                                      style={{
                                        ...(kind === "excluded"
                                          ? { background: plotColors.axis }
                                          : {}),
                                        width: row.candidate_count
                                          ? `${(100 * count) / row.candidate_count}%`
                                          : "0%",
                                      }}
                                    />
                                  ))}
                                </span>
                                <span className="group-coverage-cell-reading">
                                  <span>
                                    {cell.usable_count} / {row.candidate_count}
                                  </span>
                                  <span>
                                    {percent(
                                      cell.usable_count,
                                      row.candidate_count,
                                    )}
                                  </span>
                                </span>
                              </button>
                            </td>
                          );
                        })
                      ) : (
                        <td>
                          <div className="group-coverage-sample-row">
                            <div className="group-coverage-sample-bars">
                              {bucketButton(
                                "候选",
                                row,
                                common,
                                "candidate",
                                sampleBar(row.candidate_count, "candidate"),
                              )}
                              {bucketButton(
                                "共同",
                                row,
                                common,
                                "usable",
                                sampleBar(row.common_count, "common"),
                              )}
                            </div>
                            <div className="group-coverage-sample-actions">
                              {bucketButton(
                                "未进入",
                                row,
                                common,
                                "not_common",
                              )}
                            </div>
                          </div>
                        </td>
                      )}
                    </tr>
                    {mode === "coverage" && detailRow === row && detailCell && (
                      <tr>
                        <td colSpan={1 + visibleVariables.length}>
                          <div
                            ref={details}
                            className="group-coverage-detail"
                            role="group"
                            aria-label={`${row.label}，${explorationCoverageColumnId(detailCell) ? name(explorationCoverageColumnId(detailCell)!) : "共同样本"}`}
                          >
                            {(
                              [
                                "usable",
                                "unavailable",
                                "unresolved",
                                "excluded_by_selection",
                              ] as const
                            ).map((status) =>
                              bucketButton(
                                coverageStates[status],
                                row,
                                detailCell,
                                status,
                              ),
                            )}
                            <button
                              type="button"
                              aria-label="关闭覆盖详情"
                              onClick={() => {
                                setDetail(null);
                                origin.current?.focus({ preventScroll: true });
                              }}
                            >
                              收起
                            </button>
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
          </tbody>
        </table>
      </div>
      {!rows.length && (
        <p className="group-coverage-caption">没有匹配的组别。</p>
      )}
      {controls("覆盖组别", effectivePage, pages, setPage)}
    </section>
  );
}
