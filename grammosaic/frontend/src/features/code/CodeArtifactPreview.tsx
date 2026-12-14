import { TraceButton } from "../evidence/EvidenceReader";
import { SavedSampleDistribution, tableDistributionPath } from "../samples/SavedSampleDistribution";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import { formatNumericText } from "../../shared/formatNumber";
import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  ResearchElement,
  askAboutSelection,
  requestResearchAttachment,
} from "../../shared/ResearchElement";
import { csvRows } from "./csvRows";
import type { BoundTable, TableExploration } from "./chartMemberTables";
export { csvRows } from "./csvRows";

export function CodeArtifactPreview({
  name,
  mediaType,
  text,
  url,
  researchId,
  runId,
  rowIndices,
  onReference,
  onExplore,
  locateSelection = false,
  visibleRowIndices,
  companion,
  groups,
  glottocodeColumn = "glottocode",
  memberUnit,
  pairingCounts,
  renderTableActions,
}: {
  renderTableActions?: (columns: string[], rows: string[][]) => ReactNode;
  pairingCounts?: Record<string, number> | null;
  name: string;
  mediaType: string;
  text?: string;
  url: string;
  researchId?: string;
  runId?: string;
  rowIndices?: number[] | null;
  locateSelection?: boolean;
  visibleRowIndices?: number[];
  companion?: BoundTable;
  groups?: TableExploration["groups"];
  glottocodeColumn?: string | null;
  memberUnit?: string;
  onReference?: (reference: ResearchObjectReference | null) => void;
  onExplore?: (sample: TableExploration, trigger: HTMLButtonElement) => void;
}) {
  const [selected, setSelected] = useState<number[]>(rowIndices ?? []);
  const [distribution, setDistribution] = useState<{path: string; rows?: number[]; subset: boolean}>();
  const toggleRow = useCallback((index: number, checked: boolean) => {
    setSelected(current => checked
      ? [...current, index].sort((a, b) => a - b)
      : current.filter(value => value !== index));
  }, []);
  const [filter, setFilter] = useState("");
  const table = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => setFilter(""), [researchId, runId, name, url]);
  const selectionKey = JSON.stringify([rowIndices, visibleRowIndices]);
  useEffect(
    () => setSelected(rowIndices ?? []),
    [name, url, text, researchId, runId, selectionKey],
  );
  useEffect(() => {
    if (!locateSelection) return;
    // A member table is already filtered. Bring its first actual row above the findings pane.
    const index = rowIndices?.length ? rowIndices.reduce((first, row) => Math.min(first, row)) : null;
    table.current?.querySelector(index === null ? "tbody tr" : `[data-row-index="${index}"]`)?.scrollIntoView?.({
      block: index === null ? "center" : "nearest",
      inline: "nearest",
    });
  }, [locateSelection, selectionKey]);
  const csv = useMemo(() => {
    if (mediaType !== "text/csv" || text == null) return;
    try {
      const [columns = [], ...rows] = csvRows(text);
      return { columns, rows };
    } catch (cause) {
      return cause instanceof Error ? cause : new Error("CSV 读取失败");
    }
  }, [mediaType, text]);
  const invalidSelection = !!csv && !(csv instanceof Error) &&
    [...selected, ...(visibleRowIndices ?? [])].some(index =>
      !Number.isInteger(index) || index < 0 || index >= csv.rows.length);
  useEffect(() => {
    if (!researchId || !runId || !csv || distribution) return;
    const indices = selected.length ? selected : (visibleRowIndices ?? null);
    onReference?.(csv instanceof Error || invalidSelection || indices?.length === 0
      ? null
      : { kind: "code", run_id: runId, artifact_name: name, row_indices: indices });
  }, [researchId, runId, name, csv, distribution, invalidSelection, selectionKey, JSON.stringify(selected), !!onReference]);
  if (mediaType === "text/html") return <p>HTML 文件可从原文件入口下载。</p>;
  if (mediaType.startsWith("image/"))
    return <img className="code-artifact-image" src={url} alt={name} />;
  if (csv instanceof Error) return <><p role="alert">{csv.message}</p><pre>{text}</pre></>;
  if (csv) {
    const { columns, rows } = csv;
    const selectable = !!researchId && !!runId;
    const path = researchId && runId && glottocodeColumn && columns.includes(glottocodeColumn)
      ? tableDistributionPath(researchId, runId, name, glottocodeColumn) : null;
    if (path && distribution?.path === path) return <SavedSampleDistribution
      companion={distribution.subset ? undefined : companion} tableText={text}
      groups={distribution.subset || !groups?.length ? undefined : groups}
      origin="数表" title={name} path={path} source={{researchId: researchId!, runId: runId!, name}} onReference={onReference} rows={distribution.rows} memberUnit={memberUnit} back={() => setDistribution(undefined)} />;
    const chosen = selected;
    const chosenRows = new Set(chosen);
    const wholeTable = { kind: "code", run_id: runId!, artifact_name: name } as const;
    const selectedRows = { ...wholeTable, row_indices: chosen };
    const visibleRows = visibleRowIndices && new Set(visibleRowIndices);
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
            {path && !invalidSelection && (!filter || chosen.length > 0) && (
              <button onClick={(event) => {
                const rows = chosen.length ? [...chosen] : visibleRowIndices;
                if (onExplore) {
                  onExplore({
                    runId: runId!, name, rows, glottocodeColumn: glottocodeColumn!, memberUnit,
                    tableText: text,
                    groups: chosen.length || !groups?.length ? undefined : groups,
                    companion: chosen.length ? undefined : companion,
                    label: chosen.length ? `已勾选 ${chosen.length} 条记录` : undefined,
                  }, event.currentTarget);
                } else setDistribution({path, rows, subset: !!chosen.length});
              }}>
                {chosen.length ? "探索所选分布" : visibleRows ? "探索成员分布" : "探索整表分布"}
              </button>
            )}
            {!invalidSelection && <TraceButton research={researchId!} target={{
              kind:"code", id:runId!, artifact_name:name, ...(chosen.length ? {row_indices:chosen} : {}),
            }} />}
            {!locateSelection && (
              <ResearchElement
                researchId={researchId!}
                reference={wholeTable}
                label="整表加入讨论"
                onOpen={() => requestResearchAttachment(researchId!, wholeTable)}
              />
            )}
            {invalidSelection && (
              <p role="alert">
                原选择中的记录不在这份数表中，请清除选择后重新勾选。
              </p>
            )}
            {chosen.length ? (
              <>
                {!invalidSelection && (
                  <>
                    <ResearchElement
                      researchId={researchId!}
                      reference={selectedRows}
                      label={`已勾选 ${chosen.length} 条`}
                      detail="加入讨论"
                      onOpen={() => requestResearchAttachment(researchId!, selectedRows)}
                    />
                    <button type="button" className="ask-selection"
                      onClick={() => askAboutSelection(researchId!, selectedRows)}>
                      询问助手
                    </button>
                  </>
                )}
                <button type="button" onClick={() => setSelected([])}>
                  清除选择
                </button>
              </>
            ) : (
              <span className="code-table-hint">勾选原行后可询问助手</span>
            )}
          </div>
        )}
        <div className="code-artifact-table" ref={table}>
          <table aria-label={`数表：${name}`}>
            <thead>
              <tr>
                {selectable && (
                  <th scope="col" className="code-table-select-column">
                    原行
                  </th>
                )}
                {columns.map((cell, index) => (
                  <th scope="col" key={index}>
                    <span className="code-table-cell-value" title={cell}>
                      {(pairingCounts && pairingLabels[cell]) || cell}
                    </span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (visibleRows && !visibleRows.has(index)) ||
                  (pairingCounts && filter && row[columns.indexOf("pairing_status")] !== filter) ? null : (
                <SourceRow key={index} index={index} row={row} columns={columns}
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
  index, row, columns, selected, disabled, pairing, onToggle,
}: {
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
            <input type="checkbox" disabled={disabled} aria-label={`选择第 ${index + 1} 条记录`}
              checked={selected} onChange={event => onToggle(index, event.target.checked)} />
            <span>{index + 1}</span>
          </label>
        </td>
      )}
      {row.map((cell, column) => {
        const text = displayCell(cell, columns[column]);
        return (
          <td key={column}>
            <span className="code-table-cell-value" title={text}>
              {pairing ? pairingCell(cell, columns[column]) ?? text : text}
            </span>
          </td>
        );
      })}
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
