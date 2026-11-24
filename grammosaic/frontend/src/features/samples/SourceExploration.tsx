import { explorationColumnId } from "./explorationColumns";
import {
  MeasurementInterpretation,
  interpretationMeaningLabels,
} from "./MeasurementInterpretation";
import { formatNumber } from "../../shared/formatNumber";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Modal } from "../../shared/Modal";
import { Icon } from "../../shared/Icon";
import "./source-exploration.css";
import type { Study } from "../../shared/study";
import type { CardRef } from "../../shared/contracts";
import {
  workspaceApi,
  type ExplorationQuery,
  type ResearchExplorationQuery,
  type ResearchObjectReference,
  type ExplorationResult,
} from "../../shared/api/workspace";
import { dragSelectedMark, ResearchElement } from "../../shared/ResearchElement";
import { useRelationshipRead } from "../analysis/useRelationships";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { FrozenRecordMap, worldViewport } from "./FrozenRecordMap";
import { availabilityLabel } from "./wideMap";
import { ExplorationDescription } from "./ExplorationDescription";
import type { GroupCoverageSelection } from "./GroupCoverageView";
import { spatialOverview } from "./spatialOverview";
import { ExplorationTopology } from "./ExplorationTopology";
import { CorrespondenceLens } from "./CorrespondenceLens";
import { SpatialReadingLegend } from "./SpatialReadingLegend";
import {
  explorationCoverage,
  explorationSiteKey,
  explorationRangeObjects,
  explorationSelectionLabel,
  selectExplorationObjects,
  explorationPatternObjects,
  commonSpatialCoverage,
  type SelectionOperation,
} from "./explorationMap";

type ExplorationReference = Extract<
  ResearchObjectReference,
  { kind: "exploration" }
>;
type Reading = NonNullable<ExplorationReference["reading"]>["view"];

/** Read one complete scope; never publish a partial map as the whole population. */
export async function readExplorationMap(
  research: string,
  query: ResearchExplorationQuery,
  signal: AbortSignal,
) {
  const result = await workspaceApi.exploreMap(
    research,
    { ...query, offset: 0 },
    signal,
  );
  signal.throwIfAborted();
  if (
    result.offset !== 0 ||
    result.has_more ||
    result.observations.length !== result.total
  )
    throw new Error("探索观察数量与完整范围不一致，请重新读取。");
  return result;
}

export function SourceExploration({
  study,
  reference,
  onReferenceChange,
  cards,
  toolbarTarget,
  initialMode = "distribution",
  active: readingActive = true,
  openMaterials,
  onScope,
}: {
  study: Study;
  reference: ExplorationReference;
  onReferenceChange: (reference: ExplorationReference) => void;
  cards: CardRef[];
  toolbarTarget?: HTMLElement | null;
  initialMode?: "distribution" | "missing" | "map" | "table";
  active?: boolean;
  openMaterials: () => void;
  onScope?: () => void;
}) {
  const materialQuery = reference.query;
  const focusIdentity = JSON.stringify([
    study.server.id,
    materialQuery.variables,
    materialQuery.sample_variables ?? null,
    materialQuery.society_collection_id ?? null,
    materialQuery.matching_language_source ?? null,
    materialQuery.input_materials ?? null,
  ]);
  const currentFocus = useRef<string | null>(null);
  useLayoutEffect(() => {
    currentFocus.current = readingActive ? focusIdentity : null;
    return () => {
      currentFocus.current = null;
    };
  }, [readingActive, focusIdentity]);
  const publish = (next: ExplorationReference) => {
    if (readingActive) onReferenceChange(next);
  };
  const pinnedMaterials = materialQuery.input_materials ?? [];
  const materials = [
    ...pinnedMaterials,
    ...study.server.materials.filter(
      (item) => !pinnedMaterials.some((pinned) => pinned.id === item.id),
    ),
  ];
  const materialIds = [
    ...new Set([
      ...materialQuery.variables,
      ...(materialQuery.sample_variables ?? []),
    ]),
  ];
  const selectedMaterials = materialIds.flatMap((id) => {
    const material = materials.find((item) => item.id === id);
    return material ? [material] : [];
  });
  const materialFor = (id: string) =>
    selectedMaterials.find((item) => item.id === id) ??
    selectedMaterials.find((item) => item.measurement.id === id);
  const [page, setPage] = useState<{ focus: string; offset: number }>();
  const [expanded, setExpanded] = useState(false);
  const normalDisplay = useRef<HTMLDivElement>(null);
  const expandedDisplay = useRef<HTMLDivElement>(null);
  const [displayHost] = useState(() => {
    const element = document.createElement("div");
    element.className = "source-exploration-display";
    return element;
  });
  useLayoutEffect(() => {
    const target = expanded ? expandedDisplay.current : normalDisplay.current;
    target?.appendChild(displayHost);
  }, [expanded, displayHost, readingActive, focusIdentity]);
  useEffect(() => {
    setExpanded(false);
    setActive(undefined);
    setInspectedRow(null);
    setWindow(null);
    setSelectedPattern(null);
    setInspectedLanguage(null);
    setMapSelectionMode(undefined);
  }, [focusIdentity]);
  const [inspectedRow, setInspectedRow] = useState<
    ExplorationResult["observations"][number] | null
  >(null);
  const [error, setError] = useState("");
  const [viewport, setViewport] = useState(worldViewport);
  const [usableOnly, setUsableOnly] = useState(false);
  const [mapSelectionMode, setMapSelectionMode] = useState<"dim" | "isolate">();
  const [active, setActive] = useState<string>();
  const selectedObjects = reference.object_keys ?? [];
  const selectedCoverage = reference.coverage;
  const [selectedPattern, setSelectedPattern] = useState<Record<
    string,
    string
  > | null>(null);
  const [inspectedLanguage, setInspectedLanguage] = useState<string | null>(
    null,
  );
  const colorVariable =
    reference.reading?.column_id ??
    reference.reading?.variable_id ??
    "__common__";
  const [colorMode, setColorMode] = useState<"availability" | "value">(
    "availability",
  );
  const [scopeDimension, setScopeDimension] = useState<"language" | "area">(
    "language",
  );
  const reading = reference.reading?.view ?? initialMode;
  const mode = reading === "phylogeny" ? "map" : reading;
  const map = mode === "map";
  const fullReading = map || mode === "table" || mode === "missing";
  const [window, setWindow] = useState<
    "selection" | "records" | "selected" | "correspondence" | "encoding" | null
  >(null);
  const [spatialView, setSpatialView] = useState<"map" | "tree" | "split">(
    "split",
  );
  const [narrow, setNarrow] = useState(false);
  const [tableRows, setTableRows] = useState<number | null>(null);
  const container = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!container.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      setNarrow(entry.contentRect.width < 720);
      if (entry.contentRect.height > 0)
        setTableRows(
          Math.max(1, Math.floor((entry.contentRect.height - 205) / 40)),
        );
    });
    observer.observe(container.current);
    return () => observer.disconnect();
  }, [readingActive]);
  const limit =
    mode === "table" && tableRows != null ? tableRows : materialQuery.limit;
  const offset =
    page?.focus === focusIdentity ? page.offset : materialQuery.offset;
  const query = materialQuery.variables.length
    ? { ...materialQuery, offset: Math.floor(offset / limit) * limit, limit }
    : null;
  const name = (id: string) =>
    id === "__common__"
      ? "整组共同可用"
      : (materials.find((item) => item.id === id)?.name ??
        selectedMaterials.find((item) => item.measurement.id === id)?.name ??
        materials.find(
          (item) =>
            study.server.bag.includes(item.id) && item.measurement.id === id,
        )?.name ??
        cards.find((card) => card.id === id)?.name ??
        id);
  const adoptedReadings = [
    ...(query?.variables ?? []),
    ...(query?.sample_variables ?? []),
  ].map((id) => [
    materials.find((item) => item.id === id),
    pinnedMaterials.some((item) => item.id === id)
      ? null
      : (study.server.measurement_readings?.[id] ?? null),
  ]);
  const read = useRelationshipRead(
    readingActive && !fullReading && query
      ? JSON.stringify([study.server.id, query, adoptedReadings])
      : null,
    (signal) => workspaceApi.explore(study.server.id, query!, signal),
  );
  const scopeQuery = query ? { ...query, offset: 0, limit: 1000 } : null;
  const fullMap = useRelationshipRead(
    readingActive && fullReading && scopeQuery
      ? JSON.stringify([study.server.id, scopeQuery, adoptedReadings])
      : null,
    (signal) => readExplorationMap(study.server.id, scopeQuery!, signal),
  );
  const turnPage = (offset: number) =>
    setPage({ focus: focusIdentity, offset });
  const overview = query
    ? fullReading
      ? fullMap.value
      : read.value
    : undefined;
  const layout =
    overview && overview.topology.languages.length === 0
      ? "map"
      : reading === "phylogeny"
        ? "tree"
        : narrow && spatialView === "split"
          ? "map"
          : spatialView;
  const rawValueLabel = (row: ExplorationResult["observations"][number]) => {
    if (typeof row.raw_value === "object") return JSON.stringify(row.raw_value);
    if (
      typeof row.raw_value === "number" &&
      overview?.variables.find(
        (item) => explorationColumnId(item) === explorationColumnId(row),
      )?.distribution_kind === "continuous"
    ) {
      return formatNumber(row.raw_value);
    }
    return String(row.raw_value ?? "—");
  };
  const domainQuery: Partial<ExplorationQuery> = overview?.query ?? {};
  const pageRead = fullReading ? fullMap : read;
  const [collectionMenu, setCollectionMenu] = useState<{
    key: string;
    options: NonNullable<typeof pageRead.collections>;
  }>();
  const collectionKey = JSON.stringify([
    materialQuery.variables,
    materialQuery.sample_variables ?? null,
    materialQuery.matching_language_source ?? null,
  ]);
  const collections =
    pageRead.collections ??
    (collectionMenu?.key === collectionKey
      ? collectionMenu.options
      : undefined);
  const rows =
    fullReading && query
      ? (fullMap.value?.observations.slice(
          query.offset,
          query.offset + query.limit,
        ) ?? [])
      : (read.value?.observations ?? []);
  const hasMore =
    fullReading && query
      ? query.offset + rows.length < (fullMap.value?.total ?? 0)
      : read.value?.has_more;
  const allMapRows = query ? (fullMap.value?.observations ?? []) : [];
  const mapRows = [
    ...new Map(
      allMapRows.map((row) => [
        `${explorationColumnId(row)}:${row.object_key}`,
        row,
      ]),
    ).values(),
  ];
  const groupAvailable =
    ((
      overview?.descriptive?.sample_column_ids ??
      overview?.descriptive?.sample_variables
    )?.length ?? 0) > 1;
  const displayedColumns =
    overview?.query.column_ids ?? overview?.query.variables ?? [];
  const readingFor = (view: Reading, column: string | null | undefined) => {
    const item = overview?.variables.find(
      (item) => explorationColumnId(item) === column,
    );
    return {
      view,
      variable_id:
        item?.variable_id ??
        materials.find((material) => material.id === column)?.measurement.id ??
        column ??
        null,
      ...(item?.column_id ? { column_id: item.column_id } : {}),
    };
  };
  const displayedVariable =
    colorVariable === "__common__" && groupAvailable
      ? "__common__"
      : displayedColumns.includes(colorVariable ?? "")
        ? colorVariable!
        : groupAvailable
          ? "__common__"
          : displayedColumns[0];
  const readingReference: ExplorationReference = {
    ...reference,
    reading: readingFor(
      reading,
      map
        ? displayedVariable === "__common__"
          ? null
          : displayedVariable
        : (reference.reading?.column_id ?? reference.reading?.variable_id),
    ),
  };
  const setMode = (view: Reading) =>
    publish({
      ...readingReference,
      reading: { ...readingReference.reading, view },
    });
  const showSpatial = (view: "map" | "tree" | "split") => {
    setSpatialView(view);
    const next = view === "tree" ? "phylogeny" : "map";
    if (mode === "missing") {
      publish({
        ...readingReference,
        reading: { view: next, variable_id: null },
      });
    } else if (next !== reading) setMode(next);
  };
  const selectCommonSample = () => {
    selectObjects(
      (overview?.descriptive?.sample_sites ?? [])
        .filter((site) => site.common_usable === true)
        .flatMap((site) => site.object_keys),
      "replace",
    );
    setSelectedPattern({});
  };
  const groupCoverage = displayedVariable === "__common__";
  const variableRows = mapRows.filter(
    (row) => explorationColumnId(row) === displayedVariable,
  );
  const variableInfo = overview?.variables.find(
    (item) => explorationColumnId(item) === displayedVariable,
  );
  const coverageName = displayedVariable ? name(displayedVariable) : "";
  const coverage = useMemo(() => {
    if (!overview) return undefined;
    if (groupCoverage)
      return commonSpatialCoverage(
        overview.topology,
        overview.descriptive?.sample_sites ?? [],
      );
    if (displayedVariable && variableInfo?.unit === "original_language_record")
      return explorationCoverage(
        overview.observations.filter(
          (row) => explorationColumnId(row) === displayedVariable,
        ),
        coverageName,
        overview.topology.languages,
      );
    return undefined;
  }, [
    overview,
    displayedVariable,
    variableInfo?.unit,
    coverageName,
    groupCoverage,
  ]);
  const objects = explorationRangeObjects(
    overview?.observations ?? [],
    overview?.topology,
  );
  const chosenObjects = objects.filter((row) =>
    selectedObjects.includes(row.object_key),
  );
  const chosenLanguages = chosenObjects.filter(
    (row) => row.unit === "original_language_record",
  );
  const chosenSocieties = chosenObjects.filter(
    (row) => row.unit === "original_society_record",
  );
  const linkedLanguageKeys = [
    ...new Set([
      ...chosenLanguages.map((item) => item.object_key),
      ...(overview?.descriptive?.sample_sites ?? [])
        .filter(
          (site) =>
            site.language_key &&
            site.society_key &&
            selectedObjects.includes(site.society_key),
        )
        .map((site) => site.language_key!),
    ]),
  ];
  const chosenAreas = [
    ...new Set(
      chosenSocieties.flatMap((row) =>
        row.society_area ? [row.society_area] : [],
      ),
    ),
  ];
  const selectedDimension =
    chosenLanguages.length && chosenSocieties.length
      ? scopeDimension
      : chosenSocieties.length
        ? "area"
        : "language";
  const selectObjects = (
    incoming: string[],
    operation: SelectionOperation,
    root?: string,
    coverageSelection?: GroupCoverageSelection,
    mapMode?: "dim" | "isolate",
    selectionName?: string,
    pattern?: Record<string, string>,
  ) => {
    const next = selectExplorationObjects(selectedObjects, incoming, operation);
    setMapSelectionMode(next.length ? mapMode : undefined);
    publish({
      ...readingReference,
      object_keys: next.length ? next : null,
      ...(pattern || readingReference.missing_pattern ? { missing_pattern: pattern ?? null } : {}),
      coverage: coverageSelection ?? null,
      selection_label: coverageSelection
        ? `${overview?.descriptive?.grouped_coverage?.find((d) => d.dimension === coverageSelection.dimension)?.rows.find((r) => r.key === coverageSelection.group_key)?.label ?? "所选组别"} · ${(coverageSelection.column_id ?? coverageSelection.variable_id) ? name((coverageSelection.column_id ?? coverageSelection.variable_id)!) : "共同样本"}`
        : explorationSelectionLabel(
            next,
            objects,
            operation === "replace" ? selectionName : undefined,
            overview?.descriptive?.sample_sites,
          ) ?? null,
    });
    setSelectedPattern(null);
    const last =
      incoming.length === 1 && !root && next.includes(incoming[0])
        ? incoming[0]
        : undefined;
    const row =
      mapRows.find(
        (item) =>
          item.object_key === last &&
          explorationColumnId(item) === displayedVariable,
      ) ?? mapRows.find((item) => item.object_key === last);
    setActive(
      row ? `${explorationColumnId(row)}:${row.object_key}` : undefined,
    );
  };
  const spatialProjection = useMemo(
    () =>
      overview
        ? spatialOverview(
            overview,
            groupCoverage ? null : (displayedVariable ?? null),
            groupCoverage ? "availability" : colorMode,
            selectedObjects, usableOnly,
          )
        : undefined,
    [overview, groupCoverage, displayedVariable, colorMode, selectedObjects, usableOnly],
  );
  const points = spatialProjection?.points ?? [];
  const mapObjectKeys = (keys: string[]) => [
    ...new Set(
      keys.flatMap((key) => spatialProjection?.pointObjects.get(key) ?? []),
    ),
  ];
  const selectedRow = mapRows.find(
    (row) => `${explorationColumnId(row)}:${row.object_key}` === active,
  );
  const detailRow = inspectedRow ?? selectedRow;
  const records = overview && (
    <section className="exploration-observations" aria-label="原观察表">
      <div className="observation-heading">
        <span>
          原观察 <strong>{overview.total.toLocaleString()}</strong>
        </span>
        <button className="text-button" onClick={() => setWindow("records")}>
          放大数据表
        </button>
        <span className="muted">
          {rows.length ? (query?.offset ?? 0) + 1 : 0}–
          {rows.length ? (query?.offset ?? 0) + rows.length : 0}
        </span>
        <button
          className="icon-button"
          aria-label="上一页"
          title="上一页"
          disabled={pageRead.pending || !query || query.offset === 0}
          onClick={() =>
            query && turnPage(Math.max(0, query.offset - query.limit))
          }
        >
          <Icon name="chevron-left" size={16} />
        </button>
        <button
          className="icon-button"
          aria-label="下一页"
          title="下一页"
          disabled={pageRead.pending || !hasMore}
          onClick={() => query && turnPage(query.offset + query.limit)}
        >
          <Icon name="chevron-right" size={16} />
        </button>
      </div>
      <div className="observation-table-scroll">
        <table>
          <thead>
            <tr>
              {[
                "选择",
                ...(query && query.variables.length > 1 ? ["变量"] : []),
                "对象",
                "语言编码",
                "语系",
                "原值",
                "状态",
                "原观察",
                "位置",
              ].map((label) => (
                <th key={label}>{label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr
                key={`${explorationColumnId(row)}:${row.object_key}:${row.observation_id}:${index}`}
                aria-selected={selectedObjects.includes(row.object_key)}
                onClick={(event) =>
                  selectObjects(
                    [row.object_key],
                    event.shiftKey || event.ctrlKey || event.metaKey
                      ? "toggle"
                      : "replace",
                  )
                }
              >
                <td>
                  <input
                    type="checkbox"
                    aria-label={`选择对象 ${row.name ?? row.object_id}`}
                    checked={selectedObjects.includes(row.object_key)}
                    onClick={(event) => event.stopPropagation()}
                    onChange={() => selectObjects([row.object_key], "toggle")}
                  />
                </td>
                {query && query.variables.length > 1 && (
                  <td>{name(explorationColumnId(row))}</td>
                )}
                <td>
                  <button
                    className="record-select"
                    onClick={(event) => {
                      event.stopPropagation();
                      setActive(
                        `${explorationColumnId(row)}:${row.object_key}`,
                      );
                      setInspectedRow(row);
                      setWindow("selection");
                    }}
                  >
                    {row.name ?? row.object_id}
                  </button>
                </td>
                <td>{row.glottocode ?? "—"}</td>
                <td>{row.family_name ?? row.family_root ?? "—"}</td>
                <td>{rawValueLabel(row)}</td>
                <td>{availabilityLabel[row.status] ?? row.status}</td>
                <td>{row.observation_id ?? "无观察"}</td>
                <td>
                  {row.latitude == null || row.longitude == null
                    ? "位置未知"
                    : `${formatNumber(row.latitude)}, ${formatNumber(row.longitude)}`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
  const selectionBar = overview &&
    (selectedObjects.length > 0 || selectedCoverage) && (
      <div
        className="exploration-selection-bar"
        role="toolbar"
        aria-label="所选对象与查看"
      >
        <ResearchElement
          researchId={study.server.id}
          reference={readingReference}
          label={
            readingReference.selection_label ??
            (selectedCoverage
              ? `${overview.descriptive?.grouped_coverage?.find((d) => d.dimension === selectedCoverage.dimension)?.rows.find((r) => r.key === selectedCoverage.group_key)?.label ?? "所选组别"} · ${(selectedCoverage.column_id ?? selectedCoverage.variable_id) ? name((selectedCoverage.column_id ?? selectedCoverage.variable_id)!) : "共同样本"}`
              : explorationSelectionLabel(
                  selectedObjects,
                  objects,
                  undefined,
                  overview.descriptive?.sample_sites,
                ) ??
                "所选原对象")
          }
          detail="所选对象"
          onOpen={() => setWindow("selected")}
        />
        {chosenLanguages.length > 0 && chosenSocieties.length > 0 && (
          <select
            aria-label="筛选维度"
            value={scopeDimension}
            onChange={(event) =>
              setScopeDimension(event.target.value as "language" | "area")
            }
          >
            <option value="language">语言范围</option>
            <option value="area">社会 Area</option>
          </select>
        )}
        {selectedDimension === "area" && (
          <span className="selected-area-names" title={chosenAreas.join("、")}>
            Area · {chosenAreas.join("、") || "未知"}
          </span>
        )}
        <button
          className="icon-button"
          aria-label="清除对象高亮"
          title="清除对象高亮"
          onClick={() => selectObjects([], "replace")}
        >
          <Icon name="close" size={15} />
        </button>
        {mode === "missing" && (
          <div
            className="exploration-spatial-links"
            role="group"
            aria-label="查看所选对象"
          >
            <button className="text-button" onClick={() => showSpatial("map")}>
              在地图中查看
            </button>
            {overview.topology.languages.length > 0 && <button className="text-button" onClick={() => showSpatial("tree")}>
              在谱系中查看
            </button>}
          </div>
        )}
        {fullReading &&
          fullMap.value &&
          overview.descriptive?.basis === "language_equal_paired" &&
          linkedLanguageKeys.length === 1 && (
            <button
              className="text-button"
              onClick={() => {
                setInspectedLanguage(linkedLanguageKeys[0]);
                setWindow("correspondence");
              }}
            >
              查看社会对应
            </button>
          )}
      </div>
    );
  const display = (
    <>
      {" "}
      {error && <p role="alert">{error}</p>}
      {!pageRead.collections && (
        <ReadFeedback label={map ? "完整范围地图" : "探索资料"} {...pageRead} />
      )}
      {!map && selectionBar}
      {!map && mode !== "table" && query && overview?.descriptive && (
        <ExplorationDescription
          key={JSON.stringify(query?.variables)}
          value={overview.descriptive}
          mode={mode}
          name={name}
          selectedPattern={reference.missing_pattern ?? selectedPattern}
          selectedObjects={selectedObjects}
          selectedCoverage={selectedCoverage}
          variableId={
            reference.reading?.column_id ?? reference.reading?.variable_id
          }
          onVariableChange={(variable_id) =>
            publish({
              ...readingReference,
              reading: readingFor("distribution", variable_id),
            })
          }
          onObjectSelection={(keys) => selectObjects(keys, "replace")}
          onCoverageSelection={(keys, selection) => {
            selectObjects(keys, "replace", undefined, selection);
          }}
          onCommonSelection={selectCommonSample}
          onPatternSelection={(reasons) => {
            selectObjects(
              explorationPatternObjects(
                overview.descriptive.sample_sites ?? [],
                reasons,
              ),
              "replace", undefined, undefined, undefined, "所选缺失组合", reasons,
            );
            setSelectedPattern(reasons);
          }}
          observationUnit={(id) =>
            overview.variables.find((item) => explorationColumnId(item) === id)
              ?.unit
          }
          unit={(id) =>
            overview.variables.find((item) => explorationColumnId(item) === id)
              ?.measurement?.value_domain.unit ?? undefined
          }
          onPair={(axes, retainedSample) => {
            const variables = axes.flatMap((axis) => {
              if (overview.query.column_ids)
                return materialQuery.variables.includes(axis) ? [axis] : [];
              const material = selectedMaterials.find(
                (item) => item.measurement.id === axis,
              );
              return material ? [material.id] : [];
            });
            if (variables.length !== axes.length) {
              setError("无法将分布变量对应到当前材料，请重新打开材料探索。");
              return;
            }
            publish({
              kind: "exploration",
              query: {
                ...materialQuery,
                variables,
                sample_variables: retainedSample
                  ? (materialQuery.sample_variables ?? materialQuery.variables)
                  : null,
                offset: 0,
              },
              reading: { view: "distribution", variable_id: null },
            });
          }}
        />
      )}
      {!map && mode === "missing" && !overview?.descriptive && overview && (
        <div className="exploration-coverage">
          {overview.variables.map((variable) => (
            <article key={explorationColumnId(variable)}>
              <h3>{name(explorationColumnId(variable))}</h3>
              <meter
                min={0}
                max={variable.coverage.units || 1}
                value={variable.coverage.units_with_usable_value}
              />
              <span>
                {variable.coverage.units_with_usable_value} /{" "}
                {variable.coverage.units}{" "}
                {variable.unit === "original_language_record"
                  ? "语言记录"
                  : "社会记录"}
              </span>
            </article>
          ))}
        </div>
      )}
      {map && overview && (
        <div className={`exploration-spatial-views spatial-${layout}`}>
          <div className="exploration-tree" hidden={layout === "map"}>
            <div className="exploration-tree-content">
              <ExplorationTopology
                topology={spatialProjection?.topology ?? overview.topology}
                languageColorSegments={spatialProjection?.languageColorSegments}
                measurements={overview}
                measurementId={
                  groupCoverage ? null : (displayedVariable ?? null)
                }
                measurementMode={groupCoverage ? "availability" : colorMode}
                selectedObjects={selectedObjects}
                onObjectSelection={selectObjects}
                name={name}
                onInspectLanguage={(key) => {
                  selectObjects([key], "replace");
                  setInspectedLanguage(key);
                  setWindow("correspondence");
                }}
                coverage={coverage}
                highlightedLanguageIds={overview.topology.languages
                  .filter((language) =>
                    selectedObjects.includes(language.object_key),
                  )
                  .map((language) => language.language_id)}
                selectedLanguage={
                  selectedRow?.unit === "original_language_record"
                    ? overview.topology.languages.find(
                        (language) =>
                          language.object_key === selectedRow.object_key,
                      )?.language_id
                    : undefined
                }
                onSelection={(selection, operation, mapMode) =>
                  selectObjects(
                    overview.topology.languages
                      .filter((language) =>
                        selection.languageIds.includes(language.language_id),
                      )
                      .map((language) => language.object_key),
                    operation,
                    selection.familyRoot,
                    undefined,
                    mapMode,
                    selection.label,
                  )
                }
              />
            </div>
          </div>
          <div className="exploration-map" hidden={layout === "tree"}>
            <FrozenRecordMap
              points={points}
              selectionMode={mapSelectionMode}
              areaUnitLabel={spatialProjection?.areaUnitLabel}
              areaWeightLabel={spatialProjection?.areaWeightLabel}
              label="完整查询范围原始记录位置"
              viewport={viewport}
              onViewport={setViewport}
              onSelection={(keys, operation) =>
                selectObjects(mapObjectKeys(keys), operation)
              }
              onChoose={(key) => {
                const site =
                  overview.descriptive?.basis === "language_equal_paired" ||
                  groupCoverage
                    ? overview.descriptive?.sample_sites?.find(
                        (item) => explorationSiteKey(item) === key,
                      )
                    : undefined;
                if (site) {
                  selectObjects(site.object_keys, "replace");
                  if (
                    site.language_key &&
                    overview.descriptive?.basis === "language_equal_paired"
                  ) {
                    setInspectedLanguage(site.language_key);
                    setWindow("correspondence");
                  }
                  return;
                }
                const object = mapObjectKeys([key])[0];
                setActive(`${displayedVariable}:${object}`);
                const row = mapRows.find(
                  (item) =>
                    item.object_key === object &&
                    explorationColumnId(item) === displayedVariable,
                );
                if (row) {
                  setInspectedRow(row);
                  setWindow("selection");
                }
              }}
            />
          </div>
          <div className="spatial-canvas-overlay">
            {selectionBar}
            <div className="spatial-canvas-controls">
              <label className="spatial-usable-only" title="仅显示当前读法下可用的记录"><input type="checkbox" checked={usableOnly} onChange={event => setUsableOnly(event.target.checked)} />隐藏缺失值</label>
              <select
                aria-label="地图着色变量"
                title={displayedVariable ? name(displayedVariable) : undefined}
                value={displayedVariable ?? ""}
                onChange={(event) =>
                  publish({
                    ...readingReference,
                    reading: readingFor(
                      reading,
                      event.target.value === "__common__"
                        ? null
                        : event.target.value,
                    ),
                  })
                }
              >
                {groupAvailable && (
                  <option value="__common__">整组共同可用</option>
                )}
                {displayedColumns.map((id) => (
                  <option key={id} value={id}>
                    {name(id)}
                  </option>
                ))}
              </select>
              {!groupCoverage && (
                <div className="view-segment" aria-label="地图与谱系着色">
                  <button
                    aria-pressed={groupCoverage || colorMode === "availability"}
                    onClick={() => setColorMode("availability")}
                  >
                    覆盖
                  </button>
                  <button
                    aria-pressed={!groupCoverage && colorMode === "value"}
                    onClick={() => setColorMode("value")}
                  >
                    取值
                  </button>
                </div>
              )}
              {overview.topology.languages.length > 0 && <div className="view-segment" aria-label="空间布局">
                <button
                  aria-pressed={layout === "map"}
                  onClick={() => showSpatial("map")}
                >
                  地图
                </button>
                <button
                  aria-pressed={layout === "tree"}
                  onClick={() => showSpatial("tree")}
                >
                  谱系
                </button>
                {!narrow && (
                  <button
                    aria-pressed={layout === "split"}
                    onClick={() => showSpatial("split")}
                  >
                    并列
                  </button>
                )}
              </div>}
            </div>
            {overview.descriptive && (
              <SpatialReadingLegend
              usableOnly={usableOnly}
                data={overview}
                variableId={groupCoverage ? null : displayedVariable}
                mode={groupCoverage ? "availability" : colorMode}
              />
            )}
          </div>
        </div>
      )}
      {mode === "table" && window !== "records" && records}
    </>
  );
  const showEncoding = mode === "distribution" &&
    overview?.variables.some((variable) => variable.measurement);
  const toolbar = query ? (
    <div className="exploration-toolbar">
      {query && (
        <div className="view-segment" aria-label="描述视图">
          <button
            aria-pressed={mode === "distribution"}
            onClick={() => setMode("distribution")}
          >
            <Icon name="chart" size={16} />
            分布
          </button>
          <button
            aria-label="覆盖与缺失"
            aria-pressed={mode === "missing"}
            onClick={() => setMode("missing")}
          >
            <Icon name="filter" size={16} />
            缺失
          </button>
          <button
            aria-label="地图与谱系"
            aria-pressed={mode === "map"}
            onClick={() => setMode("map")}
          >
            <Icon name="map" size={16} />
            地图与谱系
          </button>
        </div>
      )}
      {showEncoding && (
        <button type="button" className="icon-button" title="编码解释" aria-label="编码解释"
          onClick={() => setWindow("encoding")}>
          <Icon name="book" size={15} />
        </button>
      )}
      {query && onScope && (
        <button className="exploration-scope-action" onClick={onScope}>
          <Icon name="filter" size={15} />
          范围
        </button>
      )}
      {collections && (
        <select
          aria-label="社会集合"
          title="社会集合"
          className="exploration-collection"
          value={materialQuery.society_collection_id ?? ""}
          onChange={(event) => {
            setCollectionMenu({ key: collectionKey, options: collections });
            publish({
              ...readingReference,
              query: {
                ...materialQuery,
                society_collection_id: event.target.value,
                offset: 0,
              },
              object_keys: null,
              missing_pattern: null,
              coverage: null,
            });
          }}
        >
          <option value="" disabled>
            选择社会集合
          </option>
          {collections.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
      )}
      {overview && (
        <button
          className="icon-button"
          aria-label="放大当前图形并讨论"
          title="放大当前图形并讨论"
          onClick={() => setExpanded(true)}
        >
          <Icon name="expand" size={16} />
        </button>
      )}
    </div>
  ) : null;
  const hasScope =
    domainQuery.family_roots != null ||
    domainQuery.society_areas != null ||
    domainQuery.glottocodes != null ||
    !!domainQuery.excluded_family_roots?.length ||
    !!domainQuery.excluded_society_areas?.length;
  if (!readingActive) return null;
  return (
    <section
      ref={container}
      onMouseDownCapture={(e) =>
        dragSelectedMark(
          e,
          study.server.id,
          selectedObjects.length || selectedCoverage || selectedPattern
            ? readingReference
            : null,
        )
      }
      className="source-exploration"
      aria-label="独立变量探索"
    >
      {(!toolbarTarget || (query && hasScope)) && (
        <header className="exploration-heading">
          <div>
            {!toolbarTarget && (
              <h1 title={query?.variables.map(name).join(" × ")}>
                {query?.variables.length
                  ? query.variables.map(name).join(" × ")
                  : "选择研究材料"}
              </h1>
            )}
            {query && hasScope && (
              <div className="scope-trail">
                {domainQuery.family_roots != null && (
                  <span>
                    <Icon name="tree" size={14} />
                    {domainQuery.family_roots.length
                      ? domainQuery.family_roots
                          .map(
                            (id) =>
                              overview?.topology.nodes.find(
                                (node) => node.glottocode === id,
                              )?.name ?? id,
                          )
                          .join("、")
                      : "空语系范围"}
                  </span>
                )}
                {domainQuery.society_areas != null && (
                  <span>
                    <Icon name="map" size={14} />
                    {domainQuery.society_areas.length
                      ? domainQuery.society_areas.join("、")
                      : "空社会地区范围"}
                  </span>
                )}
                {domainQuery.glottocodes != null && (
                  <span>{domainQuery.glottocodes.length} 种指定语言</span>
                )}
                {!!domainQuery.excluded_family_roots?.length && (
                  <span>
                    排除 {domainQuery.excluded_family_roots.length} 个语系
                  </span>
                )}
                {!!domainQuery.excluded_society_areas?.length && (
                  <span>
                    排除 {domainQuery.excluded_society_areas.length} 个地区
                  </span>
                )}
              </div>
            )}
          </div>
        </header>
      )}
      {!query && (
        <div className="exploration-start">
          <div className="exploration-empty-glyph" aria-hidden="true">
            <Icon name="table" size={30} />
            <Icon name="arrow-right" size={21} />
            <Icon name="chart" size={40} />
          </div>
          <button className="primary" onClick={openMaterials}>
            <Icon name="library" size={17} />
            打开材料架
          </button>
        </div>
      )}
      {toolbarTarget ? createPortal(toolbar, toolbarTarget) : toolbar}
      {overview && showEncoding && window === "encoding" && (
        <Modal
          title="编码解释"
          close={() => setWindow(null)}
          layout="reading"
          className="research-detail-window"
          discussionReference={readingReference}
        >
          <div className="source-code-distribution">
            {overview.variables
              .filter((variable) => variable.measurement)
              .map((variable) => (
                <section key={explorationColumnId(variable)}>
                  <h3>{name(explorationColumnId(variable))}</h3>
                  <p>
                    {variable.measurement?.definition ??
                      "当前材料未提供测量定义"}
                  </p>
                  <table>
                    <thead>
                      <tr>
                        <th>原编码</th>
                        <th>观察数</th>
                        <th>含义</th>
                        <th>依据／限制</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(variable.source_code_counts ?? []).map(
                        (item, index) => (
                          <tr key={index}>
                            <td>
                              {JSON.stringify(item.code)} ·{" "}
                              {variable.measurement?.value_domain.categories?.find(
                                (category) =>
                                  JSON.stringify(category.code) ===
                                  JSON.stringify(item.code),
                              )?.label ?? ""}
                            </td>
                            <td>{String(item.count)}</td>
                            <td>
                              {interpretationMeaningLabels[
                                String(
                                  item.semantic,
                                ) as keyof typeof interpretationMeaningLabels
                              ] ?? String(item.semantic ?? "")}
                            </td>
                            <td>{String(item.reason ?? "")}</td>
                          </tr>
                        ),
                      )}
                    </tbody>
                  </table>
                  {materialFor(explorationColumnId(variable)) && (
                    <MeasurementInterpretation
                      key={JSON.stringify([
                        study.server.id,
                        materialFor(explorationColumnId(variable)),
                        adoptedReadings,
                      ])}
                      onSaved={() => {
                        read.retry();
                        fullMap.retry();
                        void study
                          .refresh()
                          .catch((reason) => setError(String(reason)));
                      }}
                      research={study.server.id}
                      material={materialFor(explorationColumnId(variable))!.id}
                    />
                  )}
                </section>
              ))}
          </div>
        </Modal>
      )}
      {window === "correspondence" &&
        inspectedLanguage &&
        fullMap.value &&
        query && (
          <Modal
            title="语言与社会对应"
            close={() => setWindow(null)}
            layout="reading"
            className="research-detail-window"
            discussionReference={{
              ...readingReference,
              object_keys: selectedObjects.length
                ? selectedObjects
                : [inspectedLanguage],
            }}
          >
            <ResearchElement
              researchId={study.server.id}
              reference={{
                ...readingReference,
                object_keys: selectedObjects.length
                  ? selectedObjects
                  : [inspectedLanguage],
              }}
              label={
                chosenObjects.map((r) => r.name ?? r.object_id).join(" · ") ||
                fullMap.value.observations.find(
                  (r) => r.object_key === inspectedLanguage,
                )?.name ||
                "当前语言对应"
              }
              detail="拖入讨论"
            />
            <CorrespondenceLens
              data={fullMap.value}
              languageKey={inspectedLanguage}
              selected={selectedObjects}
              onSelection={selectObjects}
              name={name}
            />
          </Modal>
        )}
      <div className="source-exploration-display-slot" ref={normalDisplay} />
      {createPortal(display, displayHost)}
      {expanded && query && (
        <Modal
          title="放大阅读与讨论"
          close={() => setExpanded(false)}
          layout="reading"
          className="research-detail-window source-exploration-expanded"
          discussionReference={readingReference}
        >
          <div
            className="source-exploration-display-slot"
            ref={expandedDisplay}
          />
        </Modal>
      )}
      {window === "selected" && (
        <Modal
          discussionReference={readingReference}
          title="所选对象"
          close={() => setWindow(null)}
          layout="reading"
        >
          <div className="exploration-selected-list">
            {selectedObjects.map((key) => {
              const row = chosenObjects.find(
                (object) => object.object_key === key,
              );
              return (
                <label key={key}>
                  <input
                    type="checkbox"
                    checked
                    onChange={() => selectObjects([key], "toggle")}
                  />
                  <span>{row?.name ?? row?.object_id ?? key}</span>
                  {row && (
                    <small>
                      {row.unit === "original_language_record"
                        ? (row.family_name ?? row.family_root ?? "语系未知")
                        : (row.society_area ?? "Area 未知")}
                    </small>
                  )}
                </label>
              );
            })}
          </div>
        </Modal>
      )}
      {mode === "table" && window === "records" && (
        <Modal
          discussionReference={readingReference}
          title="原观察表"
          close={() => setWindow(null)}
          layout="reading"
          className="research-detail-window"
        >
          {records}
        </Modal>
      )}
      {window === "selection" && detailRow && (
        <Modal
          discussionReference={{
            ...readingReference,
            object_keys: [detailRow.object_key],
            missing_pattern: null,
            coverage: null,
            selection_label: explorationSelectionLabel(
              [detailRow.object_key],
              [detailRow],
            ),
            reading: readingFor(reading, explorationColumnId(detailRow)),
          }}
          title={detailRow.name ?? detailRow.object_id}
          close={() => setWindow(null)}
          layout="reading"
          className="research-detail-window"
        >
          <p>
            {name(explorationColumnId(detailRow))} ·{" "}
            {availabilityLabel[detailRow.status] ?? detailRow.status}
          </p>
          {detailRow.unit === "original_language_record" ? (
            <p>
              原语言 · {detailRow.glottocode ?? "—"} · 语系：
              {detailRow.family_name ?? detailRow.family_root ?? "—"}
            </p>
          ) : (
            <p>原社会 · Area：{detailRow.society_area ?? "—"}</p>
          )}
          <p>
            原值：
            {rawValueLabel(detailRow)}
          </p>
          <p>原观察：{detailRow.observation_id ?? "无观察"}</p>
          <p>
            位置：
            {detailRow.latitude == null || detailRow.longitude == null
              ? "位置未知"
              : `${formatNumber(detailRow.latitude)}, ${formatNumber(detailRow.longitude)}`}
          </p>
          <button
            className="text-button"
            disabled={pageRead.pending}
            onClick={() => {
              if (!query || !fullMap.value) return;
              setWindow(null);
              setMode("table");
              const index = fullMap.value.observations.findIndex(
                (row) =>
                  explorationColumnId(row) === explorationColumnId(detailRow) &&
                  row.object_key === detailRow.object_key,
              );
              if (index >= 0)
                turnPage(Math.floor(index / query.limit) * query.limit);
            }}
          >
            在原观察表中查看
          </button>
        </Modal>
      )}
    </section>
  );
}
