import { ActionHint } from "../../shared/ActionHint";
import type { ShowReference, ReadingCaption } from "../../shared/ResearchElement";
import { TraceButton } from "../evidence/EvidenceReader";
import { OriginalValue, type LoadOriginal } from "../evidence/OriginalValue";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { codeTarget } from "../evidence/codeLocator";
import { useReaderPlace } from "../../shared/readerPlace";
import { navigateRecordRows, rowNavigationHint } from "../../shared/ReadingTable";
import { SavedSampleDistribution, tableDistributionPath } from "../samples/SavedSampleDistribution";
import { formatNumericText, formatPoints } from "../../shared/formatNumber";
import { chartReading } from "./chartMeasure";
import { artifactImageSource } from "./ArtifactCover";
import type { CodeArtifact, NativeView } from "../../shared/api/code";
import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  ResearchElement,
  CiteSelection,
  requestResearchAttachment,
} from "../../shared/ResearchElement";
import { csvRows } from "./csvRows";
import { CsvSessionNotice } from "./CsvSessionNotice";
import { CsvSourceDownload } from "./CsvSourceDownload";
import { ExportColumns, RecordSearch } from "./TableControls";
import { PAGE_ROWS, useTablePage } from "./useTablePage";
import { OriginalRow, readingColumns, summaryHeading } from "./RecordColumns";
import { originalRowLabel, type SampleSource, type SampleTable } from "../samples/sampleRecords";
import {focusRows, uploadReference, type SourceRows, type BoundTable, type TableExploration, type FigureReference} from "./chartMemberTables";
export { csvRows } from "./csvRows";

// Limit DOM work only. Evidence references, filters and downloads use the full source.
const MAX_PAGE_ROWS = 250;

function citationPage(indices?: number[] | null, scope?: number[]) {
  if (!indices?.length) return 0;
  const first = indices.reduce((a, b) => Math.min(a, b));
  const at = scope ? scope.indexOf(first) : first;
  return Number.isSafeInteger(at) && at > 0 ? Math.floor(at / PAGE_ROWS) : 0;
}

type Order = { column: number; direction: "ascending" | "descending" };
type TablePlace = {
  selection: string;
  checked?: number[];
  filter: string;
  search: string;
  full: boolean;
  order?: Order;
  page: number;
  top: number;
  left: number;
};

type PreviewProps = {
  review?: { artifact?: CodeArtifact; table?: SampleTable; chart?: NativeView["chart"]; columnBasis?: number[] };
  paged?: boolean;
  upload?: SourceRows["upload"];
  onVerified?: (ok: boolean) => void;
  onTotal?: (count: number) => void;
  renderTableActions?: (columns: string[], rows: string[][]) => ReactNode;
  pairingCounts?: Record<string, number> | null;
  name: string;
  mediaType: string;
  text?: string;
  url: string;
  sha256?: string | null;
  researchId?: string;
  runId?: string;
  rowCaption?: ReadingCaption;
  rowIndices?: number[] | null;
  locateSelection?: boolean;
  keepChecks?: boolean;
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
};

export function CodeArtifactPreview(props: PreviewProps) {
  const { researchId, runId, name, sha256, review, url } = props;
  const identity = JSON.stringify(["table", researchId, runId, props.upload, name, sha256 ?? review?.artifact?.sha256 ?? url]);
  return <ArtifactContent key={identity} placeKey={identity} {...props} />;
}

function ArtifactContent({
  placeKey,
  paged = false,
  upload,
  onVerified,
  onTotal,
  sha256,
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
  keepChecks = false,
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
}: PreviewProps & { placeKey: string }) {
  const selectionKey = JSON.stringify([rowIndices, visibleRowIndices, chartReference]);
  const [stored, remember] = useReaderPlace<TablePlace>(placeKey);
  const resume = useRef(stored?.selection === selectionKey ? stored : undefined);
  const priorSelection = useRef(selectionKey);
  const [selected, setSelected] = useState<number[]>(() =>
    (keepChecks ? resume.current?.checked : undefined) ?? rowIndices ?? []);
  const [distribution, setDistribution] = useState<{path: string; rows?: number[]; subset: boolean}>();
  const userSelected = useRef(false);
  const toggleRow = useCallback((index: number, checked: boolean) => {
    userSelected.current = true;
    setSelected(current => checked
      ? [...current, index].sort((a, b) => a - b)
      : current.filter(value => value !== index));
  }, []);
  const [filter, setFilter] = useState(resume.current?.filter ?? "");
  const [search, setSearch] = useState(resume.current?.search ?? "");
  const searchField = useRef<HTMLInputElement>(null);
  const returnToSearch = useRef(false);
  const [order, setOrder] = useState(resume.current?.order);
  const [full, setFull] = useState(resume.current?.full ?? false);
  const digest = upload?.sha256 ?? sha256 ?? review?.artifact?.sha256;
  const [page, setPage] = useState(() => resume.current?.page ??
    (paged ? citationPage(rowIndices, visibleRowIndices) : 0));
  const basis = review?.columnBasis ?? visibleRowIndices;
  const { read, page: remote, loaders } = useTablePage(researchId, runId, name,
    paged && digest && visibleRowIndices?.length !== 0 ? {
      sha256: digest,
      offset: page * PAGE_ROWS,
      limit: PAGE_ROWS,
      order,
      search,
      exact: false,
      pairing_status: filter || undefined,
      row_indices: visibleRowIndices,
      column_basis: review?.columnBasis?.length ? review.columnBasis : undefined,
    } : undefined, upload?.file_id);
  useLayoutEffect(() => {
    onVerified?.(!!remote);
    return () => onVerified?.(false);
  }, [remote]);
  useLayoutEffect(() => {
    if (remote) onTotal?.(remote.total_rows);
    if (remote && page > 0 && remote.count <= remote.offset)
      setPage(Math.max(0, Math.ceil(remote.count / PAGE_ROWS) - 1));
  }, [remote]);
  const table = useRef<HTMLDivElement>(null);
  useLayoutEffect(
    () => {
      if (keepChecks && resume.current?.selection === selectionKey) return;
      setSelected(rowIndices ?? []);
    },
    [name, url, text, researchId, runId, selectionKey],
  );
  const csv = useMemo(() => {
    if (paged) return remote;
    if (review) return review.table;
    if (mediaType !== "text/csv" || text == null) return;
    try {
      const [columns = [], ...rows] = csvRows(text);
      return { columns, rows };
    } catch (cause) {
      return cause instanceof Error ? cause : new Error("CSV 读取失败");
    }
  }, [mediaType, text, review?.table, paged, remote]);
  const focusColumns = useMemo(() => review && csv && !(csv instanceof Error) ? readingColumns(
    csv.columns, csv.rows, basis, review.chart, remote) : undefined,
    [csv, review?.chart, review?.columnBasis, selectionKey]);
  const original = useMemo(() => review && runId && researchId ? {researchId, runId, name} : undefined,
    [!!review, runId, researchId, name]);
  const total = remote?.total_rows ?? (csv && !(csv instanceof Error) ? csv.rows.length : 0);
  const invalidSelection = !!csv && !(csv instanceof Error) &&
    [...selected, ...(visibleRowIndices ?? [])].some(index =>
      !Number.isInteger(index) || index < 0 || index >= total);
  const visibleIndices = useMemo(() => {
    if (paged) return remote?.matches ?? visibleRowIndices;
    if ((!filter && !search) || !csv || csv instanceof Error) return visibleRowIndices;
    const field = csv.columns.indexOf("pairing_status");
    const needle = search.normalize().toLowerCase();
    return (visibleRowIndices ?? csv.rows.map((_, index) => index))
      .filter(index => (!filter || csv.rows[index]?.[field] === filter) &&
        (!needle || csv.rows[index]?.some(value => value.normalize().toLowerCase().includes(needle))));
  }, [csv, filter, search, selectionKey, paged, remote]);
  const visibleKey = JSON.stringify(visibleIndices);
  const positions = useMemo(() => {
    if (paged) return;
    // Linked positions are already in the order supplied by the calculation.
    // Only a deliberate column sort should change the reading order.
    const indices = visibleIndices && [...new Set(visibleIndices)]
      .filter(index => Number.isInteger(index) && index >= 0 && index < total);
    if (!order || !csv || csv instanceof Error) return indices;
    return sortPositions(indices ?? csv.rows.map((_, i) => i), csv.rows, order);
  }, [csv, order, total, visibleKey, paged]);
  const count = remote?.count ?? positions?.length ?? total;
  const pageSize = paged ? PAGE_ROWS : csv && !(csv instanceof Error) && csv.columns.length > 16 ? 50 : MAX_PAGE_ROWS;
  const pages = Math.ceil(count / pageSize);
  const start = paged ? page * pageSize : Math.max(0, Math.min(page, pages - 1)) * pageSize;
  const focusAt = useRef<number | null>(null);
  const outgoing = useRef<string | null>(null);
  const localChange = useRef<string | null>(null);
  useLayoutEffect(() => {
    const fromCheckbox = outgoing.current === selectionKey;
    outgoing.current = null;
    const changed = priorSelection.current !== selectionKey;
    priorSelection.current = selectionKey;
    if (changed) localChange.current = fromCheckbox ? selectionKey : null;
    if (fromCheckbox) {
      resume.current = undefined;
      return;
    }
    // An incoming citation has priority over a filter or order left on a
    // different reading of the same document. A checkbox echo is local.
    if (changed) {
      returnToSearch.current = false;
      resume.current = undefined;
      setFilter("");
      setSearch("");
      setOrder(undefined);
    }
    if (paged) {
      if (changed) setPage(citationPage(rowIndices, visibleRowIndices));
      return;
    }
    // Development StrictMode can repeat mount effects. Retire this cursor
    // only when its reading changes, not when an effect happens to run.
    if (resume.current?.filter === filter && resume.current.order === order && resume.current.search === search) return;
    resume.current = undefined;
    const first = rowIndices?.length ? rowIndices.reduce((a,b) => Math.min(a,b)) : null;
    const at = first === null ? 0 : positions ? positions.indexOf(first) : first;
    setPage(at > 0 && at < count ? Math.floor(at / pageSize) : 0);
  }, [paged ? undefined : total, selectionKey, paged ? undefined : visibleKey, pageSize, order, filter, search]);
  useLayoutEffect(() => {
    // A paged read replaces the controls. Never take focus back from another task.
    if (!returnToSearch.current || (!csv && !read.error)) return;
    returnToSearch.current = false;
    if (document.activeElement === document.body) searchField.current?.focus({preventScroll:true});
  }, [csv, search, page, read.error]);
  useLayoutEffect(() => {
    const frame = table.current;
    if (!frame) return;
    if (resume.current?.page !== page) resume.current = undefined;
    frame.scrollTop = resume.current?.top ?? 0;
    if (resume.current) frame.scrollLeft = resume.current.left;
    const at = focusAt.current;
    focusAt.current = null;
    if (at === null) return;
    const sourceRow = remote ? remote.row_indices[at - start] : positions?.[at] ?? at;
    const row = frame.querySelector<HTMLInputElement>(`[data-row-index="${sourceRow}"] input:enabled`);
    row?.focus({preventScroll: true});
    row?.scrollIntoView?.({block: "nearest", inline: "nearest"});
  }, [start, visibleKey, order, !!csv]);
  useEffect(() => {
    if (resume.current || localChange.current === selectionKey) return;
    if (!locateSelection && !rowIndices?.length) return;
    const first = rowIndices?.length ? rowIndices.reduce((a,b) => Math.min(a,b)) : null;
    const at = first === null ? 0 : remote ? start + remote.row_indices.indexOf(first)
      : positions ? positions.indexOf(first) : first;
    if (at < start || at >= start + pageSize) return;
    const frame = table.current;
    const row = frame?.querySelector(first === null ? "tbody tr" : `[data-row-index="${first}"]`);
    if (!frame || !row) return;
    const reveal = () => row.scrollIntoView?.({block: "center", inline: "nearest"});
    reveal();
    // The findings and table controls may arrive after the cited page. Only
    // keep the citation in view until the reader takes over.
    if (first === null || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      if (!row.isConnected) return;
      const target = row.getBoundingClientRect();
      const bounds = frame.getBoundingClientRect();
      const top = frame.querySelector("thead")?.getBoundingClientRect().bottom ?? bounds.top;
      if (target.top < top || target.bottom > bounds.bottom) reveal();
    });
    observer.observe(frame);
    const events = ["wheel", "pointerdown", "keydown", "touchstart"];
    function release() {
      observer.disconnect();
      for (const name of events) document.removeEventListener(name, release, true);
    }
    for (const name of events) document.addEventListener(name, release, true);
    return release;
  }, [locateSelection, selectionKey, start, total, pageSize, !!csv]);
  useLayoutEffect(() => {
    if (!userSelected.current) return;
    userSelected.current = false;
    if (!runId || !researchId || invalidSelection) return;
    if (onSelectReading) outgoing.current = JSON.stringify([selected.length ? selected : null, visibleRowIndices, chartReference]);
    onSelectReading?.({kind: "code", run_id: runId, artifact_name: name,
      row_indices: selected.length ? selected : null});
  });
  function savePlace(frame: HTMLDivElement) {
    remember({ selection: selectionKey, filter, search, full, order, page, top: frame.scrollTop, left: frame.scrollLeft,
      ...(keepChecks && selected !== rowIndices && { checked: selected }) });
  }
  useLayoutEffect(() => {
    if (table.current) savePlace(table.current);
  }, [remember, selectionKey, filter, search, full, order, page, !!csv, keepChecks ? selected : undefined]);
  // Publish the same selection the browser paints before the next input event.
  useLayoutEffect(() => {
    if (paged && !csv) {
      onReference?.(null);
      return;
    }
    if (!researchId || (!runId && !upload) || !csv || distribution) return;
    const indices = selected.length ? selected : (visibleIndices ?? null);
    const visible = csv instanceof Error || invalidSelection || indices?.length === 0
      ? null : focusRows(chartReference,indices ?? []) ??
        (upload ? uploadReference(upload, indices ?? []) :
          { kind: "code" as const, run_id: runId!, artifact_name: name, row_indices: indices });
    if (visible && rowCaption && rowIndices?.length && indices?.length === rowIndices.length &&
        rowIndices.every((row, index) => indices[index] === row))
      onReference?.(visible, rowCaption);
    else onReference?.(visible);
  }, [researchId, runId, name, csv, distribution, paged, read.error, invalidSelection, selectionKey, JSON.stringify(chartReference), JSON.stringify(visibleIndices), JSON.stringify(selected), !!onReference, rowCaption?.label, rowCaption?.fixed]);
  if (mediaType === "text/html") return <p>HTML 文件可从原文件入口下载。</p>;
  if (mediaType.startsWith("image/"))
    return <img className="code-artifact-image" src={artifactImageSource(url, mediaType)} alt={name} />;
  if (csv instanceof Error) return <><p role="alert">{csv.message}</p><pre>{text}</pre></>;
  if (paged && !csv) {
    if (!digest || !researchId || (!runId && !upload)) return <p role="alert">缺少原表版本，无法读取。</p>;
    if (visibleRowIndices?.length === 0) return <p>当前范围内没有记录。</p>;
    return <ReadFeedback label="数表" {...read} />;
  }
  if (csv) {
    const { columns, rows } = csv;
    const shown = full ? undefined : focusColumns;
    const chart = full ? undefined : review?.chart;
    const unit = shown && chart && chartReading(chart).percentage;
    const declared = [
      { role: "分子", key: "numerator", columns: chart?.numerator_columns ?? [] },
      { role: "分母", key: "denominator", columns: chart?.denominator_columns ?? [] },
    ].filter(binding => binding.columns.length);
    const weighting = chart?.measure?.weighting?.trim() ||
      (chart?.contributions?.weight && `成员权重列为 ${chart.contributions.weight}。`);
    const heading = (cell: string) => {
      if (!shown) return cell;
      if (chart && cell === chart.y && unit) return unit === "%" ? "比例（%）" : "差值（百分点）";
      if (chart && cell === chart.x) return chart.x_label ?? cell;
      if (cell === chart?.group && cell === "group") return "图例分组";
      const roles = declared.filter(binding => binding.columns.includes(cell));
      if (roles.length) {
        if (weighting || roles.length > 1) return cell;
        const [{ key, role }] = roles;
        return cell === key || cell === role ? role : `${role}（${cell}）`;
      }
      return summaryHeading(cell, columns);
    };
    const selectable = !!researchId && !!(runId || upload);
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
    const filtered = !!(filter || search);
    const choosePairing = (next: string) => {
      if (next === filter) return;
      setFilter(next);
      setPage(0);
    };
    const rangeLabel = filtered ? `引用筛选的 ${count} 条` : `引用这 ${count} 条`;
    const subset = !!chosen.length || filtered;
    const scopeLabel = chosen.length ? `已勾选 ${chosen.length} 条记录` : filtered ? `筛选的 ${count} 条记录` : undefined;
    return (
      <>
        {renderTableActions?.(columns, rows)}
        {pairingCounts && <div className="code-table-selection" aria-label="配对范围">
          <button aria-pressed={!filter} onClick={() => choosePairing("")}>全部 {total}</button>
          {Object.entries(pairingCounts).filter(([,n]) => n > 0).map(([key,n]) =>
            <button key={key} aria-pressed={filter === key} onClick={() => choosePairing(key)}>
              {pairingLabels[key] ?? key} {n}
            </button>)}
        </div>}
        {selectable && (
          <div className="code-table-selection" aria-label="数表对象选择">
            {review?.artifact && <CsvSessionNotice file={review.artifact} />}
            {review && <CsvSourceDownload file={{name, url}} label="整表连同来源下载" />}
            {upload && visibleRowIndices && <a href={url} download={name}>下载原文件</a>}
            {upload && !visibleRowIndices && !chosen.length && count > 0 &&
              <CiteSelection researchId={researchId!} label={visibleIndices ? rangeLabel : "引用整份文件"}
                reference={visibleIndices
                  ? uploadReference(upload, visibleIndices)
                  : {kind: "upload", file_id: upload.file_id, sha256: upload.sha256}} />}
            {digest && total > 0 && !invalidSelection && (chosen.length > 0 || count > 0) &&
              <ExportColumns researchId={researchId!} runId={runId} uploadId={upload?.file_id} name={name} sha256={digest}
                columns={columns} selected={chosen} visible={visibleIndices} filtered={filtered} total={total} />}
            {focusColumns && <button type="button" aria-pressed={full} onClick={() => setFull(!full)}>
              {full ? "重点列" : "全部列"}
            </button>}
            {path && !invalidSelection && (chosen.length > 0 || count > 0) && (
              <button onClick={(event) => {
                const rows = chosen.length ? [...chosen] : visibleIndices;
                if (onExplore) {
                  onExplore({
                    runId: runId!, name, rows, glottocodeColumn: glottocodeColumn ?? undefined, memberUnit,
                    chartReference:focusRows(chartReference,rows ?? []),languageKeyColumn,
                    compare:subset ? undefined : compare,
                    tableText: text,
                    groups: subset || !groups?.length ? undefined : groups,
                    companion: subset ? undefined : companion,
                    label: scopeLabel,
                  }, event.currentTarget);
                } else setDistribution({path, rows, subset});
              }}>
                {chosen.length ? "探索所选分布" : filtered ? "探索筛选结果" : visibleRows ? "探索成员分布" : "探索整表分布"}
              </button>
            )}
            {!upload && !invalidSelection && (chosen.length > 0 || visibleIndices?.length !== 0) && (
              <TraceButton research={researchId!} target={codeTarget(chosen.length ? selectedRows : wholeTable)} />
            )}
            {!upload && !locateSelection && (!visibleIndices || (!invalidSelection && visibleIndices.length > 0)) && (
              <ResearchElement
                researchId={researchId!}
                reference={wholeTable}
                label={visibleIndices ? rangeLabel : "引用整表"}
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
                {!invalidSelection && (
                  <CiteSelection researchId={researchId!}
                    reference={upload && !chartReference ? uploadReference(upload, chosen) : selectedRows}
                    selectionLabel={upload ? undefined : originalRowLabel(remote ? undefined : csv, chosen, name)}
                    summary={`已勾选 ${chosen.length} 条` + (hiddenCount ? `，${hiddenCount} 条在筛选外` : "")} />
                )}
                <button type="button" onClick={() => {userSelected.current = true; setSelected([]);}}>
                  清除选择
                </button>
              </> : !count && !invalidSelection ? (
                !search && <span>{total ? "当前范围内没有记录。" : "这张表没有数据行。"}</span>
              ) : (
                !review && <ActionHint name="数表">勾选原行后可引用所选记录</ActionHint>
              )}
            </div>
          </div>
        )}
        {(pages > 1 || search || count > 20 || (paged && !upload)) && <nav className="code-record-pages" aria-label="数表分页">
          <RecordSearch key={search} inputRef={searchField} value={search} apply={value => {
            returnToSearch.current = value !== search || page !== 0;
            setSearch(value);
            setPage(0);
          }} />
          <span aria-live="polite">{!count && search ? "没有匹配的记录" :
            (pages > 1 ? `第 ${start + 1}–${Math.min(count, start + pageSize)} 条，` : "") + `共 ${count} 条`}</span>
          {pages > 1 && <>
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
          </>}
        </nav>}
        <div className="code-artifact-table" ref={table} data-reading={shown ? "focus" : undefined}
          onScroll={e => savePlace(e.currentTarget)}>
          <table aria-label={`数表：${name}`}>
            {declared.length > 0 && <caption className="figure-weighting">
              制图时将 {declared.map(({ role, columns }) => columns.join("、") + " 标为" + role).join("，将 ")}
              {weighting ? <>，实际{declared.map(binding => binding.role).join("、")}需按计权规则核对。<span>{weighting}</span></> : "。"}
            </caption>}
            <thead>
              <tr>
                {selectable && (
                  <th scope="col" className="code-table-select-column">
                    原行
                  </th>
                )}
                {(shown?.map(i => columns[i]) ?? columns).map((cell, index) => {
                  const column = shown?.[index] ?? index;
                  const label = (pairingCounts && pairingLabels[cell]) || heading(cell);
                  const current = order?.column === column ? order.direction : undefined;
                  const next = current === "descending" ? undefined : current ? "descending" : "ascending";
                  return (
                    <th scope="col" key={column} aria-sort={current}>
                      {count > 1 ? <button type="button" className="text-button code-table-cell-value"
                        title={cell + "，" + (next === "ascending" ? "升序排列" : next ? "降序排列" : "恢复原行顺序")}
                        onClick={() => {
                          setOrder(next ? { column, direction: next } : undefined);
                          if (paged) setPage(0);
                        }}>
                        {label}{current && <span aria-hidden="true">{current === "ascending" ? " ↑" : " ↓"}</span>}
                      </button> : <span className="code-table-cell-value" title={cell}>{label}</span>}
                    </th>
                  );
                })}
                {original && <th className="record-more" scope="col" aria-label="查看原行" />}
              </tr>
            </thead>
            <tbody onKeyDown={event => navigateRecordRows(event, {start, count, move: at => {
              focusAt.current = at;
              setPage(Math.floor(at / pageSize));
            }})}>
              {(remote?.row_indices ?? Array.from({length: Math.min(count - start, pageSize)}, (_, i) =>
                positions?.[start + i] ?? start + i))
                .map((index, i) => (
                <SourceRow key={index} index={index} row={rows[remote ? i : index]} columns={columns}
                  uploaded={!!upload} loaders={loaders?.get(index)}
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

// Reorder only the displayed indices. Original row numbers, chart input and
// evidence references remain in source coordinates. Empty fields sort last.
function sortPositions(indices: number[], rows: string[][], { column, direction }: Order) {
  const collator = new Intl.Collator("zh", { numeric: true });
  const values = rows.map(row => row[column]?.trim() ?? "");
  const numeric = indices.every(i => !values[i] || Number.isFinite(Number(values[i])));
  const multiplier = direction === "ascending" ? 1 : -1;
  return indices.sort((i, j) => {
    const a = values[i], b = values[j];
    if (!a || !b) return Number(!a) - Number(!b);
    return multiplier * (numeric ? Number(a) - Number(b) : collator.compare(a, b));
  });
}

// Stable parsed rows keep a checkbox change local even in a full source table.
const SourceRow = memo(function SourceRow({
  index, row, columns, selected, disabled, pairing, onToggle, original, shown, percentColumn, loaders, uploaded,
}: {
  uploaded: boolean;
  loaders?: Map<number, LoadOriginal>;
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
            <input type="checkbox" disabled={disabled} title={rowNavigationHint} aria-label={uploaded ? `选择原表第 ${index + 2} 行` : `选择第 ${index + 1} 条记录`}
              checked={selected} onChange={event => onToggle(index, event.target.checked)} />
            <span>{index + (uploaded ? 2 : 1)}</span>
          </label>
        </td>
      )}
      {(shown ?? row).map((value, i) => {
        const column = shown ? shown[i] : i;
        const cell = typeof value === "number" ? row[value] ?? "" : value;
        const text = percentColumn && columns[column] === percentColumn && cell.trim() && Number.isFinite(+cell)
          ? formatPoints(+cell) : uploaded ? cell : displayCell(cell, columns[column]);
        return (
          <td key={column}>
            <OriginalValue value={cell} load={loaders?.get(column)}
              column={columns[column] || `第 ${column + 1} 列`} row={uploaded ? `原表第 ${index + 2} 行` : `数据第 ${index + 1} 行`}>
              <span className="code-table-cell-value" title={cell === text ? text : `原值 ${cell}`}>
                {pairing ? pairingCell(cell, columns[column]) ?? text : text}
              </span>
            </OriginalValue>
          </td>
        );
      })}
      {original && <td className="record-more">
        <OriginalRow source={original} index={index} columns={columns} row={row} loaders={loaders} />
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
