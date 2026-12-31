import { SpatialWorkbench, type SpatialLayout } from "./SpatialWorkbench";
import {AreaComparison} from "./AreaComparison";
import { useLayoutEffect, useMemo, useState } from "react";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import {
  CiteSelection,
} from "../../shared/ResearchElement";
import { availabilityColors, categoricalColors, plotColors } from "../../shared/scientificVisuals";
import { request } from "../../shared/api/client";
import {focusRows, type BoundTable, type TableExploration, type FigureReference} from "../code/chartMemberTables";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { Modal } from "../../shared/Modal";
import { Icon } from "../../shared/Icon";
import { PairReading, RecordReading, type RecordFilter } from "./SampleReading";
import { classificationStateLabel } from "./ClassificationForest";
import { useSamplePreview } from "./useSamplePreview";
import {
  rowLanguages,
  originalRowLabel,
  updateSelection,
  useSampleTable,
  verifiedPairs,
  type Sample,
  type SampleSource,
} from "./sampleRecords";
import { useObjectRead } from "../../shared/useObjectRead";
import { ExplorationTopology } from "./ExplorationTopology";
import { FrozenRecordMap } from "./FrozenRecordMap";
import { readerPlaceKey, useReaderControls } from "../../shared/readerPlace";
import "./saved-sample.css";

export function tableDistributionPath(
  research: string,
  run: string,
  name: string,
  glottocodeColumn = "glottocode",
  languageKeyColumn?: string,
) {
  const column =
    languageKeyColumn ? "?language_key_column=" + encodeURIComponent(languageKeyColumn) :
      glottocodeColumn === "glottocode" ? "" : `?glottocode_column=${encodeURIComponent(glottocodeColumn)}`;
  return `/researches/${encodeURIComponent(research)}/code-runs/${encodeURIComponent(run)}/distribution/${name.split("/").map(encodeURIComponent).join("/")}${column}`;
}

type Reading = "space" | "pairs" | "members" | "areas";
type Choice = { ids: string[]; rows?: number[] };
const groupColors = [
  availabilityColors.usable,
  categoricalColors[2],
  ...categoricalColors.filter((_, i) => i !== 2 && i !== 3),
];

type SampleGroup = { label: string; rows: number[]; color?: string };
const groupColor = (group: SampleGroup, index: number) =>
  group.color ?? groupColors[index % groupColors.length];

function selectionSummary(ids: number, rows: Set<number>, languages: Map<number, string>) {
  if (!rows.size) return `已选 ${ids} 种语言`;
  const count = `已选 ${rows.size} 条`;
  if (!ids) return `${count}，${rows.size > 1 ? "均" : ""}缺少语言标识`;
  const missing = [...rows].filter((index) => !languages.has(index)).length;
  return `${count}，${ids} 个不同的语言标识` + (missing ? `，${missing} 条缺少标识` : "");
}

export function SavedSampleDistribution(props: Parameters<typeof Distribution>[0]) {
  // A different bound population cannot inherit a selection or a camera.
  return (
    <Distribution
      key={JSON.stringify([props.path, props.rows, props.initialGroup, props.companion])}
      {...props}
    />
  );
}

function Distribution({
  path,
  title,
  origin,
  back,
  rows: initialRows,
  groups,
  initialGroup,
  source,
  onReference,
  scopeLabel,
  memberUnit,
  contextReference,
  chartReference,
  compare,
  companion,
  tableText,
}: {
  source?: SampleSource;
  companion?: BoundTable;
  tableText?: string;
  groups?: SampleGroup[];
  scopeLabel?: string;
  memberUnit?: string;
  contextReference?: ResearchObjectReference;
  chartReference?: FigureReference;
  compare?: TableExploration["compare"];
  initialGroup?: string;
  onReference?: (ref: ResearchObjectReference | null) => void;
  rows?: number[];
  path: string;
  title: string;
  origin: "图表" | "数表" | "结果";
  back: () => void;
}) {
  const sampleKey = readerPlaceKey("distribution", path, initialRows, initialGroup,
    source, chartReference, contextReference, groups, companion);
  const [{ group, catalogOnly }, changeSource] = useReaderControls("source:" + sampleKey, {
    group: initialGroup ?? "", catalogOnly: false,
  });
  const spatialId = readerPlaceKey(sampleKey, group, catalogOnly);
  const scope = group === "" ? undefined : groups?.[Number(group)];
  const rows = scope?.rows ?? initialRows;
  const [inspect, setInspect] = useState(false);
  const url = catalogOnly ? path + (path.includes("?") ? "&" : "?") + "glottolog_only=true" : path;
  const read = useObjectRead(JSON.stringify([url, rows]), (signal) =>
    request<Sample>(url, rows ? { signal, method: "POST", body: JSON.stringify(rows) } : { signal }),
  );
  const [choice, setChoice] = useState<Choice>({ ids: [] });
  const [{ view, reading, direction, recordsFilter }, changeView] = useReaderControls<{
    view: SpatialLayout; reading: Reading; direction: string; recordsFilter: RecordFilter;
  }>("distribution:" + spatialId, {
    view: "split", reading: "space", direction: "", recordsFilter: "all",
  });
  const setReading = (next: Reading) => changeView({ reading: next });
  const [visitedRecords, setVisitedRecords] = useState(false);
  const [mode, setMode] = useState<"dim" | "isolate">("dim");
  const sample = read.value;
  const sharedIdentifiers = Object.values(sample?.source_rows_by_language ?? {})
    .filter(indices => indices.length > 1);
  const preview = useSamplePreview(sample);
  const selectedTitle = rows ? (scope?.label ?? scopeLabel) : undefined;
  const sourceLabel = selectedTitle
    ? title
    : rows
      ? "当前查看的记录"
      : {
          结果: "冻结模型输入",
          数表: "保存的数表",
          图表: "图表原表",
        }[origin];
  const languages = useMemo(() => (sample ? rowLanguages(sample) : new Map<number, string>()), [sample]);
  const indices = useMemo(
    () => rows ?? Array.from({ length: sample?.records ?? 0 }, (_, i) => i),
    [rows, sample],
  );
  const selected = new Set(choice.ids);
  const hasSelection = selected.size > 0 || !!choice.rows?.length;
  const selectedRows = new Set(choice.rows);
  const memberRows = hasSelection ? choice.rows : rows;
  const reference: ResearchObjectReference | null =
    source && sample?.records && (memberRows == null ? !hasSelection : memberRows.length > 0)
      ? focusRows(chartReference,memberRows ?? []) ??
        { kind: "code", run_id: source.runId, artifact_name: source.name, row_indices: memberRows }
      : null;
  useLayoutEffect(() => {
    if (source) onReference?.(reference);
  }, [JSON.stringify(reference)]);
  const clear = () => {
    setMode("dim");
    setChoice({ ids: [] });
  };
  const changeGroup = (next: string) => {
    if (next === group) return;
    clear();
    changeSource({ group: next });
  };
  const selectRows = (
    items: number[],
    operation: "replace" | "toggle",
    mapMode: "dim" | "isolate" = "dim",
  ) => {
    const next = updateSelection(choice.rows ?? [], items, operation).sort((a, b) => a - b);
    const ids = new Set(next.flatMap((i) => languages.get(i) ?? []));
    setChoice({ rows: next, ids: [...ids] });
    setMode(mapMode);
  };
  const selectLanguages = (
    ids: string[],
    operation: "replace" | "toggle",
    mapMode: "dim" | "isolate" = "dim",
  ) => {
    const mapping = sample?.source_rows_by_language;
    if (mapping && ids.every((id) => mapping[id]?.length)) {
      selectRows(
        ids.flatMap((id) => mapping[id]),
        operation,
        mapMode,
      );
    } else {
      setChoice({ ids: updateSelection(choice.ids, ids, operation) });
      setMode(mapMode);
    }
  };
  const canCompare = !scope && !!companion && !!source;
  const table = useSampleTable(canCompare || reading === "members" || visitedRecords || (memberRows?.length === 1 && tableText !== undefined)
    ? source : undefined, tableText);
  const other = useSampleTable(canCompare ? { ...companion!, researchId: source!.researchId } : undefined);
  const valid =
    table.value &&
    indices.length === sample?.records &&
    indices.every((index) => !!table.value!.rows[index]);
  const pairs = useMemo(
    () =>
      valid && table.value && other.value && companion
        ? verifiedPairs(table.value, indices, other.value, companion)
        : undefined,
    [valid, table.value, indices, other.value, companion],
  );
  // One identifier can cover different sites. Only tree operations act on
  // the whole identifier. Map operations follow the recorded point membership.
  const rowsAtPoint = (p: Sample["points"][number]) =>
    p.row_indices ?? sample?.source_rows_by_language?.[p.language_id] ?? [];
  const mappedRows = new Set(sample?.points.flatMap(rowsAtPoint));
  const tablePositions = new Set(sample?.table_coordinate_rows);
  const catalogPositions = new Set(sample?.catalog_coordinate_rows);
  const catalogNames = Object.keys(sample?.language_sources ?? {}).map(name => name === "wals" ? "WALS" : "Grambank").join("、");
  const missing = new Set(sample?.source_rows_by_language
    ? indices.filter(index => !mappedRows.has(index))
    : []);
  // Position and classification are independent. Count original rows in both
  // filters, even when several rows share one language or a location.
  const classificationById = new Map(sample?.topology.languages.map(l => [l.language_id, l.state]));
  const stateAt = (i: number) => classificationById.get(languages.get(i) ?? "");
  const incomplete = new Set(sample?.source_rows_by_language
    ? indices.filter(i => stateAt(i) !== "mapped")
    : []);
  const classification = (i: number) => {
    const state = stateAt(i);
    if (!languages.has(i)) return "缺少语言标识";
    return state ? classificationStateLabel[state] : "无分类记录";
  };
  const coordinate = (index: number) => !languages.has(index) ? "缺少语言标识"
    : missing.has(index) ? "有标识，无坐标"
    : !catalogOnly && tablePositions.has(index) ? "原表坐标"
    : !catalogOnly && catalogPositions.has(index) ? catalogNames : "Glottolog";
  const choosePoints = (keys: string[], operation: "toggle" | "replace") => {
    const keySet = new Set(keys);
    const matches = sample?.points.filter(p => keySet.has(p.key)) ?? [];
    if (sample?.source_rows_by_language) selectRows(matches.flatMap(rowsAtPoint), operation);
    else selectLanguages(matches.map(p => p.language_id), operation);
  };
  const selectedPair =
    selectedRows.size === 2
      ? pairs?.find((p) => p.sides.every((side) => selectedRows.has(side.row)))
      : undefined;
  const groupIndex = useMemo(() => {
    const colors = new Map<number, string>();
    const labels = new Map<number, string>();
    groups?.forEach((g, i) => {
      for (const row of g.rows) {
        const mixed = labels.has(row) && labels.get(row) !== g.label;
        labels.set(row, mixed ? "多组" : g.label);
        colors.set(row, mixed ? plotColors.axis : groupColor(g, i));
      }
    });
    return { colors, labels };
  }, [groups]);
  const groupsForRows = (records: number[]) => {
    const colors = new Map<string, string>();
    for (const i of records) {
      colors.set(groupIndex.labels.get(i) ?? "纳入", groupIndex.colors.get(i) ?? availabilityColors.usable);
    }
    if (!colors.size) colors.set("纳入", availabilityColors.usable);
    return [...colors].map(([label, color]) => ({ label, color }));
  };
  const segments = new Map(
    (sample?.topology.languages ?? []).map(({ language_id: id }) => [
      id, groupsForRows(sample?.source_rows_by_language?.[id] ?? []),
    ]),
  );
  const points =
    sample?.points.map((point) => {
      const pointRows = rowsAtPoint(point);
      const groups = groupsForRows(pointRows);
      const linked = pointRows.length ? pointRows.some(i => selectedRows.has(i)) : selected.has(point.language_id);
      return {
        ...point,
        role: point.society ? "society" : "language",
        color:
          groups.length > 1 ? plotColors.axis : groups[0].color,
        state: "usable",
        stateLabel: groups.map((g) => g.label).join(" / "),
        selected: linked,
        muted: hasSelection && !linked,
      };
    }) ?? [];
  const openRecords = (filter: typeof recordsFilter) => {
    setVisitedRecords(true);
    changeView({ recordsFilter: filter, reading: "members" });
  };
  const detail =
    reading === "areas" && compare && chartReference && source ? (
      <AreaComparison source={source} chart={chartReference} comparison={compare} path={path}
        unit={memberUnit} selected={selectedRows}
        select={rows => {selectRows(rows,"replace");setReading("space");}}
        show={rows => {selectRows(rows,"replace");openRecords("selected");}}/>
    ) : reading === "pairs" && pairs && companion ? (
      <PairReading
        pairs={pairs}
        file={companion.name}
        selected={selectedRows}
        selectRows={selectRows}
        colors={groupIndex.colors}
        direction={direction}
        filter={(next) => changeView({ direction: next })}
        onReadPair={() => openRecords("selected")}
      />
    ) : reading === "members" && source ? (
      table.pending ? (
        <p role="status">正在读取成员原行…</p>
      ) : valid && table.value ? (
        <RecordReading
          key={spatialId + recordsFilter}
          placeKey={spatialId}
          data={table.value}
          indices={indices}
          source={source}
          selected={selectedRows}
          selectRows={selectRows}
          missing={missing}
          incomplete={incomplete}
          classification={classification}
          coordinate={sample.source_rows_by_language ? coordinate : undefined}
          initialFilter={recordsFilter}
        />
      ) : (
        <p role="alert">
          {table.error || "原表和保存的行号不一致。"} <button onClick={table.retry}>重新读取</button>
        </p>
      )
    ) : undefined;
  const inlineGroups = groups && groups.length <= 4 && groups.every(g => g.label.length <= 12);
  const total = initialRows?.length ?? (groups && new Set(groups.flatMap(g => g.rows)).size);
  const selectionText = hasSelection ? selectionSummary(selected.size, selectedRows, languages) : "";
  return (
    <section ref={preview.section} className="saved-sample" aria-label="样本分布">
      <header>
        <button autoFocus={origin === "数表"} onClick={back}>← 返回{origin}</button>
        <div className="saved-sample-heading">
          <h3>{selectedTitle || title}</h3>
          {sourceLabel !== (selectedTitle || title) && <span>{sourceLabel}</span>}
        </div>
        {!!groups?.length && (inlineGroups ? (
          <div className="sample-legend sample-group-picker" role="group" aria-label="分布范围">
            <button type="button" aria-pressed={!scope} onClick={() => changeGroup("")}>
              全部 <span>{total}</span>
            </button>
            {groups.map((g, i) => (
              <button key={i} type="button" aria-pressed={scope === g}
                onClick={() => changeGroup(String(i))}>
                <i aria-hidden="true" style={{ background: groupColor(g, i) }} />
                {g.label} <span>{g.rows.length}</span>
              </button>
            ))}
          </div>
        ) : (
          <select aria-label="分布范围" value={group} onChange={event => changeGroup(event.target.value)}>
            <option value="">
              {initialRows ? "全部所选成员" : "全部绘图记录"}（{total} 条）
            </option>
            {groups.map((g, i) => (
              <option key={i} value={i}>{g.label}（{g.rows.length} 条）</option>
            ))}
          </select>
        ))}
      </header>

      {read.pending && <p role="status">正在读取样本分布…</p>}
      {read.error && (
        <p role="alert">
          {read.error} <button onClick={read.retry}>重新读取</button>
          {catalogOnly && <button onClick={() => changeSource({ catalogOnly: false })}>恢复原表优先</button>}
        </p>
      )}
      {sample && (
        <>
          <div className="saved-sample-count">
            <span>
              {sample.records} 条{origin === "结果" ? "输入" : "原表"}记录{memberUnit && `（${memberUnit}）`}
              {sample.source_rows_by_language
                ? `中，${mappedRows.size} 条可定位，显示为 ${sample.points.length} 个地图点，${sample.records-incomplete.size} 条有完整谱系`
                : `中，涉及 ${sample.topology.language_count} 种语言`}
            </span>
            {sample.source_rows_by_language && (
              <button className="text-button" type="button" onClick={() => setInspect(true)}>核查位置</button>
            )}
            {inspect && <ModalAssistantContext.Provider value={null}><Modal title="地图位置与原表" close={() => setInspect(false)}>
              <div className="sample-location-check">
                <p>共 {sample.records} 条记录，有 {Object.keys(sample.source_rows_by_language ?? {}).length} 个不同的语言标识。
                  {sharedIdentifiers.length > 0 &&
                    `${sharedIdentifiers.reduce((n, group) => n + group.length, 0)} 条记录共用 ${sharedIdentifiers.length} 个标识。`}
                  同一标识在同一坐标的记录共用一个点。点选地图只取该点的原行，点选谱系会取该标识的全部原行。</p>
                <p>{!catalogOnly && tablePositions.size > 0 && `${tablePositions.size} 条使用原表坐标，`}
                  {!catalogOnly && catalogPositions.size > 0 && `${catalogPositions.size} 条来自 ${catalogNames}，`}
                  {mappedRows.size - (catalogOnly ? 0 : tablePositions.size+catalogPositions.size)} 条按语言标识使用 Glottolog 坐标。
                  {missing.size > 0 && `另有 ${sample.unidentified_records} 条缺少语言标识，${missing.size - sample.unidentified_records} 条有标识但没有坐标。未定位的记录仍在原表中。`}</p>
                {!!incomplete.size && <p>另按谱系核查，{incomplete.size} 条记录缺少标识、分类节点或完整的上级路径。
                  {missing.size > 0 && `其中 ${[...incomplete].filter(i => missing.has(i)).length} 条也未定位。`}
                  可在成员表逐条查看原因。</p>}
                {(!!tablePositions.size || !!catalogPositions.size || catalogOnly) && <label>坐标来源
                  <select aria-label="坐标来源" value={catalogOnly ? "catalog" : "table"}
                    onChange={e => { changeSource({ catalogOnly: e.target.value === "catalog" }); setInspect(false); }}>
                    <option value="table">优先原表{catalogNames && "与 " + catalogNames}，缺少时用 Glottolog</option>
                    <option value="catalog">仅用 Glottolog</option>
                  </select>
                </label>}
              </div>
            </Modal></ModalAssistantContext.Provider>}
            {catalogOnly && <span>仅用 Glottolog 坐标</span>}
            {source && reading !== "members" && !!missing.size && (
              <button
                className="text-button"
                onClick={() => openRecords("missing")}
                title="查看缺少语言标识或无法确定坐标的原行"
              >
                未定位 {missing.size} 条
              </button>
            )}
            {source && reading !== "members" && !!incomplete.size && (
              <button type="button" className="text-button" onClick={() => openRecords("incomplete")}>
                分类不全 {incomplete.size} 条
              </button>
            )}
            <span ref={preview.readout} className="sample-preview" aria-hidden="true" />
            {!inlineGroups && !!groups?.length && (
              <div className="sample-legend" role="group" aria-label="分组图例">
                {groups.map((g, i) => (!scope || scope === g) && (
                  <span key={i}>
                    <i aria-hidden="true" style={{ background: groupColor(g, i) }} />
                    {g.label} {g.rows.length}
                  </span>
                ))}
              </div>
            )}
          </div>
          <SpatialWorkbench
            key={spatialId}
            placeKey={spatialId}
            view={view}
            onView={(layout) => changeView({ reading: "space", view: layout })}
            reading={detail}
            controls={
              source && (
                <div className="sample-views" role="group" aria-label="核对原行">
                  {compare && chartReference && (catalogNames || Object.keys(sample.macroarea_by_row??{}).length>0) &&
                    <button type="button" aria-pressed={reading==="areas"} onClick={()=>setReading("areas")}>地区对照</button>}
                  {pairs && (
                    <button
                      type="button"
                      aria-pressed={reading === "pairs"}
                      onClick={() => setReading("pairs")}
                    >
                      配对 <b>{pairs.length}</b>
                    </button>
                  )}
                  <button
                    type="button"
                    aria-pressed={reading === "members"}
                    onClick={() => reading !== "members" && openRecords(selectedRows.size ? "selected" : "all")}
                  >
                    成员
                  </button>
                  {canCompare && !table.pending && !other.pending && !pairs && (
                    <span
                      title={other.error || table.error || "关联表无法与本组成员逐对核实，可在成员表查看原行。"}
                    >
                      {other.error || table.error ? "配对表读取失败" : "无法逐对确认"}
                    </span>
                  )}
                </div>
              )
            }
            selection={
              <div className="sample-selection" role="group" aria-label="样本选区">
                {hasSelection && (
                  <span role="status" title={[selectedPair?.label, selectionText].filter(Boolean).join("　")}>
                    {selectedPair && <strong>{selectedPair.label}　</strong>}
                    {selectionText}
                  </span>
                )}
                {source && reference && (hasSelection || rows) && (
                  <CiteSelection researchId={source.researchId} reference={reference}
                    selectionLabel={selectedPair?.label ?? originalRowLabel(table.value, memberRows)}
                    contextReferences={contextReference ? [contextReference] : undefined}
                    label={hasSelection || rows ? "就此提问" : "引用这组样本"} />
                )}
                {hasSelection && (
                  <button className="icon-button" title="清除选择" aria-label="清除选择" onClick={clear}>
                    <Icon name="close" size={14} />
                  </button>
                )}
              </div>
            }
            map={
              points.length > 0 && (
                <FrozenRecordMap
                  placeKey={spatialId}
                  groupNearby
                  label="样本地理分布"
                  points={points}
                  selectionMode={hasSelection ? mode : "dim"}
                  onSelection={choosePoints}
                  onChoose={(key) => choosePoints([key], "replace")}
                />
              )
            }
            tree={
              sample.topology.languages.length > 0 && (
                <ExplorationTopology
                  placeKey={spatialId}
                  sampleOverview
                  topology={sample.topology}
                  highlightedLanguageIds={selected.size ? choice.ids : null}
                  languageColorSegments={sample.topology.languages.length > 1 ? segments : undefined}
                  onSelection={({ languageIds }, operation, mapMode) =>
                    selectLanguages(languageIds, operation, mapMode)
                  }
                />
              )
            }
          />
        </>
      )}
    </section>
  );
}
