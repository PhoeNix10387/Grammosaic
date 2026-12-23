import { ActionHint } from "../../shared/ActionHint";
import type { ShowReference, ReadingCaption } from "../../shared/ResearchElement";
import { TraceButton } from "../evidence/EvidenceReader";
import { navigateRecordRows, rowNavigationHint } from "../../shared/ReadingTable";
import { SavedSampleDistribution, tableDistributionPath } from "../samples/SavedSampleDistribution";
import { formatNumericText, formatPoints } from "../../shared/formatNumber";
import { chartReading } from "./chartMeasure";
import type { NativeView } from "../../shared/api/code";
import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  ResearchElement,
  CiteSelection,
  requestResearchAttachment,
} from "../../shared/ResearchElement";
import { csvRows } from "./csvRows";
import { OriginalRow, readingColumns, summaryHeading } from "./RecordColumns";
import { originalRowLabel, type SampleSource, type SampleTable } from "../samples/sampleRecords";
import {focusRows, type BoundTable, type TableExploration, type FigureReference} from "./chartMemberTables";
export { csvRows } from "./csvRows";

// Limit DOM work only. Evidence references, filters and downloads use the full source.
const MAX_PAGE_ROWS = 250;

export function CodeArtifactPreview({
  name,
  mediaType,
  text,
  url,
  researchId,
  runId,
  rowIndices,
  rowCaption,
  onReference,
  onSelectReading,
  onExplore,
  locateSelection = false,
  visibleRowIndices,
  companion,
  groups,
  glottocodeColumn = "glottocode",
  languageKeyColumn,
  chartReference,
  compare,
  memberUnit,
  pairingCounts,
  renderTableActions,
  review,
}: {
  review?: { table: SampleTable; chart?: NativeView["chart"]; columnBasis?: number[] };
  renderTableActions?: (columns: string[], rows: string[][]) => ReactNode;
  pairingCounts?: Record<string, number> | null;
  name: string;
  mediaType: string;
  text?: string;
  url: string;
  researchId?: string;
  runId?: string;
  rowCaption?: ReadingCaption;
  rowIndices?: number[] | null;
  locateSelection?: boolean;
  visibleRowIndices?: number[];
  companion?: BoundTable;
  groups?: TableExploration["groups"];
  glottocodeColumn?: string | null;
  languageKeyColumn?: string;
  chartReference?: FigureReference;
  compare?: TableExploration["compare"];
  memberUnit?: string;
  onReference?: ShowReference;
  onSelectReading?: (position: FigureReference) => void;
  onExplore?: (sample: TableExploration, trigger: HTMLButtonElement) => void;
}) {
  const [selected, setSelected] = useState<number[]>(rowIndices ?? []);
  const [distribution, setDistribution] = useState<{path: string; rows?: number[]; subset: boolean}>();
  const userSelected = useRef(false);
  const toggleRow = useCallback((index: number, checked: boolean) => {
    userSelected.current = true;
    setSelected(current => checked
      ? [...current, index].sort((a, b) => a - b)
      : current.filter(value => value !== index));
  }, []);
  const [filter, setFilter] = useState("");
  const [full, setFull] = useState(false);
  const table = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => setFilter(""), [researchId, runId, name, url]);
  const selectionKey = JSON.stringify([rowIndices, visibleRowIndices]);
  useLayoutEffect(
    () => setSelected(rowIndices ?? []),
    [name, url, text, researchId, runId, selectionKey],
  );
  const csv = useMemo(() => {
    if (review) return review.table;
    if (mediaType !== "text/csv" || text == null) return;
    try {
      const [columns = [], ...rows] = csvRows(text);
      return { columns, rows };
    } catch (cause) {
      return cause instanceof Error ? cause : new Error("CSV 读取失败");
    }
  }, [mediaType, text, review?.table]);
  const focusColumns = useMemo(() => review && readingColumns(
    review.table.columns, review.table.rows, review.columnBasis ?? visibleRowIndices, review.chart),
    [review?.table, review?.chart, review?.columnBasis, selectionKey]);
  const original = useMemo(() => review && runId && researchId ? {researchId, runId, name} : undefined,
    [!!review, runId, researchId, name]);
  const invalidSelection = !!csv && !(csv instanceof Error) &&
    [...selected, ...(visibleRowIndices ?? [])].some(index =>
      !Number.isInteger(index) || index < 0 || index >= csv.rows.length);
  const visibleIndices = useMemo(() => {
    if (!pairingCounts || !filter || !csv || csv instanceof Error) return visibleRowIndices;
    const field = csv.columns.indexOf("pairing_status");
    return (visibleRowIndices ?? csv.rows.map((_, index) => index))
      .filter(index => csv.rows[index]?.[field] === filter);
  }, [csv, filter, !!pairingCounts, selectionKey]);
  const total = csv && !(csv instanceof Error) ? csv.rows.length : 0;
  const visibleKey = JSON.stringify(visibleIndices);
  const positions = useMemo(() => visibleIndices && [...new Set(visibleIndices)]
    .filter(index => Number.isInteger(index) && index >= 0 && index < total)
    .sort((a,b) => a - b), [total, visibleKey]);
  const count = positions?.length ?? total;
  const pageSize = csv && !(csv instanceof Error) && csv.columns.length > 16 ? 50 : MAX_PAGE_ROWS;
  const pages = Math.ceil(count / pageSize);
  const [page, setPage] = useState(0);
  const start = Math.max(0, Math.min(page, pages - 1)) * pageSize;
  const focusAt = useRef<number | null>(null);
  const outgoing = useRef<string | null>(null);
  useLayoutEffect(() => {
    const fromCheckbox = outgoing.current === selectionKey;
    outgoing.current = null;
    if (fromCheckbox) return;
    const first = rowIndices?.length ? rowIndices.reduce((a,b) => Math.min(a,b)) : 0;
    const at = positions ? positions.indexOf(first) : first;
    setPage(at > 0 && at < count ? Math.floor(at / pageSize) : 0);
  }, [researchId, runId, name, url, total, selectionKey, visibleKey, pageSize]);
  useLayoutEffect(() => {
    const frame = table.current;
    if (!frame) return;
    frame.scrollTop = 0;
    const at = focusAt.current;
    focusAt.current = null;
    if (at === null) return;
    const row = frame.querySelector<HTMLInputElement>(`[data-row-index="${at}"] input:enabled`);
    row?.focus({preventScroll: true});
    row?.scrollIntoView?.({block: "nearest", inline: "nearest"});
  }, [start, visibleKey]);
  useEffect(() => {
    if (!locateSelection && !rowIndices?.length) return;
    const first = rowIndices?.length ? rowIndices.reduce((a,b) => Math.min(a,b)) : null;
    const at = first === null ? 0 : positions ? positions.indexOf(first) : first;
    if (at < start || at >= start + pageSize) return;
    table.current?.querySelector(first === null ? "tbody tr" : `[data-row-index="${first}"]`)?.scrollIntoView?.({
      block: first === null ? "center" : "nearest", inline: "nearest",
    });
  }, [locateSelection, selectionKey, start, total, pageSize]);
  useLayoutEffect(() => {
    if (!userSelected.current) return;
    userSelected.current = false;
    if (!runId || !researchId || invalidSelection) return;
    if (onSelectReading) outgoing.current = JSON.stringify([selected.length ? selected : null, visibleRowIndices]);
    onSelectReading?.({kind: "code", run_id: runId, artifact_name: name,
      row_indices: selected.length ? selected : null});
  });
  // Publish the same selection the browser paints before the next input event.
  useLayoutEffect(() => {
    if (!researchId || !runId || !csv || distribution) return;
    const indices = selected.length ? selected : (visibleIndices ?? null);
    const visible = csv instanceof Error || invalidSelection || indices?.length === 0
      ? null : focusRows(chartReference,indices ?? []) ??
        { kind: "code" as const, run_id: runId, artifact_name: name, row_indices: indices };
    if (visible && rowCaption && rowIndices?.length && indices?.length === rowIndices.length &&
        rowIndices.every((row, index) => indices[index] === row))
      onReference?.(visible, rowCaption);
    else onReference?.(visible);
  }, [researchId, runId, name, csv, distribution, invalidSelection, selectionKey, JSON.stringify(chartReference), JSON.stringify(visibleIndices), JSON.stringify(selected), !!onReference, rowCaption?.label, rowCaption?.fixed]);
  if (mediaType === "text/html") return <p>HTML 文件可从原文件入口下载。</p>;
  if (mediaType.startsWith("image/"))
    return <img className="code-artifact-image" src={url} alt={name} />;
  if (csv instanceof Error) return <><p role="alert">{csv.message}</p><pre>{text}</pre></>;
  if (csv) {
    const { columns, rows } = csv;
    const shown = full ? undefined : focusColumns;
    const chart = shown ? review?.chart : undefined;
    const unit = chart && chartReading(chart).percentage;
    const heading = (cell: string) => {
      if (chart && cell === chart.y && unit) return unit === "%" ? "比例（%）" : "差值（百分点）";
      if (chart && cell === chart.x) return chart.x_label ?? cell;
      if (cell === chart?.group && cell === "group") return "图例分组";
      if (chart?.denominator_columns?.includes(cell))
        return cell === "denominator" ? "分母" : "分母（" + cell + "）";
      return shown ? summaryHeading(cell, columns) : cell;
    };
    const selectable = !!researchId && !!runId;
    const path = researchId && runId && ((glottocodeColumn && columns.includes(glottocodeColumn))
      || (languageKeyColumn && columns.includes(languageKeyColumn)))
      ? tableDistributionPath(researchId, runId, name, glottocodeColumn ?? undefined, languageKeyColumn) : null;
    if (path && distribution?.path === path) return <SavedSampleDistribution
      companion={distribution.subset ? undefined : companion} tableText={text}
      groups={distribution.subset || !groups?.length ? undefined : groups}
      origin="数表" title={name} path={path} source={{researchId: researchId!, runId: runId!, name}} onReference={onReference} rows={distribution.rows}
      chartReference={focusRows(chartReference, distribution.rows ?? [])} memberUnit={memberUnit} back={() => setDistribution(undefined)} />;
    const chosen = selected;
    const chosenRows = new Set(chosen);
    const wholeTable = focusRows(chartReference,visibleIndices ?? []) ?? { kind: "code", run_id: runId!, artifact_name: name,
      ...(visibleIndices ? { row_indices: visibleIndices } : {}) } as const;
    const selectedRows = focusRows(chartReference,chosen) ??
      {kind:"code" as const,run_id:runId!,artifact_name:name,row_indices:chosen};
    const visibleRows = visibleIndices && new Set(visibleIndices);
    const hiddenCount = visibleRows ? chosen.filter(index => !visibleRows.has(index)).length : 0;
    return (
      <>
        {renderTableActions?.(columns, rows)}
        {pairingCounts && <div className="code-table-selection" aria-label="配对范围">
          <button aria-pressed={!filter} onClick={() => setFilter("")}>全部 {rows.length}</button>
          {Object.entries(pairingCounts).filter(([,n]) => n > 0).map(([key,n]) =>
            <button key={key} aria-pressed={filter === key} onClick={() => setFilter(key)}>
              {pairingLabels[key] ?? key} {n}
            </button>)}
        </div>}
        {selectable && (
          <div className="code-table-selection" aria-label="数表对象选择">
            {focusColumns && <button type="button" aria-pressed={full} onClick={() => setFull(!full)}>
              {full ? "重点列" : "全部列"}
            </button>}
            {path && !invalidSelection && visibleIndices?.length !== 0 && (
              <button disabled={!!filter && !chosen.length}
                title={filter && !chosen.length ? "请先勾选要探索的记录" : undefined}
                onClick={(event) => {
                const rows = chosen.length ? [...chosen] : visibleRowIndices;
                if (onExplore) {
                  onExplore({
                    runId: runId!, name, rows, glottocodeColumn: glottocodeColumn ?? undefined, memberUnit,
                    chartReference:focusRows(chartReference,rows ?? []),languageKeyColumn,
                    compare:chosen.length ? undefined : compare,
                    tableText: text,
                    groups: chosen.length || !groups?.length ? undefined : groups,
                    companion: chosen.length ? undefined : companion,
                    label: chosen.length ? `已勾选 ${chosen.length} 条记录` : undefined,
                  }, event.currentTarget);
                } else setDistribution({path, rows, subset: !!chosen.length});
              }}>
                {chosen.length || filter ? "探索所选分布" : visibleRows ? "探索成员分布" : "探索整表分布"}
              </button>
            )}
            {!invalidSelection && (chosen.length > 0 || visibleIndices?.length !== 0) && <TraceButton research={researchId!} target={{
              kind:"code", id:runId!, artifact_name:name, ...(chosen.length ? {row_indices:chosen}
                : visibleIndices ? {row_indices:visibleIndices} : {}),
            }} />}
            {!locateSelection && (!visibleIndices || (!invalidSelection && visibleIndices.length > 0)) && (
              <ResearchElement
                researchId={researchId!}
                reference={wholeTable}
                label={visibleIndices ? "引用这些记录" : "整表加入讨论"}
                onOpen={() => requestResearchAttachment(researchId!, wholeTable)}
              />
            )}
            {invalidSelection && (
              <p role="alert">
                原选择中的记录不在这份数表中，请清除选择后重新勾选。
              </p>
            )}
            <div className="table-row-actions">
              {chosen.length ? <>
                {!invalidSelection && hiddenCount > 0 && <span className="table-selection-warning">有 {hiddenCount} 条已勾选记录在筛选范围外</span>}
                {!invalidSelection && (
                  <CiteSelection researchId={researchId!} reference={selectedRows} selectionLabel={originalRowLabel(csv, chosen)}
                    summary={`已勾选 ${chosen.length} 条`} />
                )}
                <button type="button" onClick={() => {userSelected.current = true; setSelected([]);}}>
                  清除选择
                </button>
              </> : (
                !review && <ActionHint name="数表">勾选原行后可引用所选记录</ActionHint>
              )}
            </div>
          </div>
        )}
        {pages > 1 && <nav className="code-record-pages" aria-label="数表分页">
          <span aria-live="polite">第 {start + 1}–{Math.min(count, start + pageSize)} 条，共 {count} 条</span>
          <button type="button" className="text-button" disabled={!start} onClick={() => setPage(page - 1)}>上一页</button>
          <label>第 <input type="number" min={1} max={pages} key={page}
            aria-label="数表页码" defaultValue={page + 1}
            onKeyDown={event => {
              if (event.key === "Enter") {
                event.preventDefault();
                event.currentTarget.blur();
              }
            }}
            onBlur={event => {
              const to = event.currentTarget.valueAsNumber;
              if (Number.isInteger(to) && to > 0 && to <= pages) setPage(to - 1);
              else event.currentTarget.value = String(page + 1);
            }} /> / {pages} 页</label>
          <button type="button" className="text-button" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>下一页</button>
        </nav>}
        <div className="code-artifact-table" ref={table} data-reading={shown ? "focus" : undefined}>
          <table aria-label={`数表：${name}`}>
            <thead>
              <tr>
                {selectable && (
                  <th scope="col" className="code-table-select-column">
                    原行
                  </th>
                )}
                {(shown?.map(i => columns[i]) ?? columns).map((cell, index) => (
                  <th scope="col" key={index}>
                    <span className="code-table-cell-value" title={cell}>
                      {(pairingCounts && pairingLabels[cell]) || heading(cell)}
                    </span>
                  </th>
                ))}
                {original && <th className="record-more" scope="col" aria-label="查看原行" />}
              </tr>
            </thead>
            <tbody onKeyDown={event => navigateRecordRows(event, {start, count, move: at => {
              focusAt.current = positions?.[at] ?? at;
              setPage(Math.floor(at / pageSize));
            }})}>
              {Array.from({length: Math.min(count - start, pageSize)}, (_, i) => positions?.[start + i] ?? start + i)
                .map(index => (
                <SourceRow key={index} index={index} row={rows[index]} columns={columns}
                  original={original} shown={shown} percentColumn={unit && chart?.y}
                  selected={chosenRows.has(index)} disabled={invalidSelection}
                  pairing={!!pairingCounts} onToggle={selectable ? toggleRow : undefined} />
              ))}
            </tbody>
          </table>
        </div>
      </>
    );
  }
  if (text != null) return <pre className="code-artifact-text">{text}</pre>;
  return <p>此文件可下载后查看。</p>;
}

// Stable parsed rows keep a checkbox change local even in a full source table.
const SourceRow = memo(function SourceRow({
  index, row, columns, selected, disabled, pairing, onToggle, original, shown, percentColumn,
}: {
  percentColumn?: string;
  original?: SampleSource;
  shown?: number[];
  index: number;
  row: string[];
  columns: string[];
  selected: boolean;
  disabled: boolean;
  pairing: boolean;
  onToggle?: (index: number, checked: boolean) => void;
}) {
  return (
    <tr data-row-index={index} className={selected ? "code-table-row-selected" : undefined}
      aria-selected={onToggle ? selected : undefined}>
      {onToggle && (
        <td className="code-table-select-column">
          <label>
            <input type="checkbox" disabled={disabled} title={rowNavigationHint} aria-label={`选择第 ${index + 1} 条记录`}
              checked={selected} onChange={event => onToggle(index, event.target.checked)} />
            <span>{index + 1}</span>
          </label>
        </td>
      )}
      {(shown ?? row).map((value, i) => {
        const column = shown ? shown[i] : i;
        const cell = typeof value === "number" ? row[value] ?? "" : value;
        const text = percentColumn && columns[column] === percentColumn && cell.trim() && Number.isFinite(+cell)
          ? formatPoints(+cell) : displayCell(cell, columns[column]);
        return (
          <td key={column}>
            <span className="code-table-cell-value" title={text}>
              {pairing ? pairingCell(cell, columns[column]) ?? text : text}
            </span>
          </td>
        );
      })}
      {original && <td className="record-more">
        <OriginalRow source={original} index={index} columns={columns} row={row} />
      </td>}
    </tr>
  );
});

function pairingCell(value: string, column: string) {
  if (column === "pairing_status") return pairingLabels[value];
  if (column === "candidate_ids" || column === "candidate_values") {
    try {
      const parsed = JSON.parse(value);
      return column === "candidate_ids" ? parsed.join("、") :
        Object.entries(parsed).map(([id, v]) => id + " · " + (v == null ? "缺值" : formatNumericText(String(v)))).join("、");
    } catch { return value; }
  }
}

function displayCell(cell: string, column: string | undefined) {
  return /(?:^|[_\s])(id|code|key|version|date|time|year|doi|url)(?:$|[_\s])|编号|编码|标识|版本|日期|年份/i.test(
    column ?? "",
  )
    ? cell
    : formatNumericText(cell);
}

const pairingLabels: Record<string,string> = {
  source_id: "来源对象", candidate_ids: "候选对象", target_id: "采用对象", basis: "对应依据",
  value: "采用值", pairing_status: "状态", usable: "已取值", pending: "待判对应", candidate_values: "候选值",
  missing_value: "已对应但缺值", unmatched: "无候选",
};
