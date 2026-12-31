import { KeepMembers, MemberListScope } from "../../shared/MemberLists";
import { readExplorationSelection } from "../../shared/explorationSelection";
import { MemberRelationships, type MemberSelection } from "./MemberRelationships";
import { columnMembers } from "./explorationMembers";
import { QuestionLink } from "../research-history/QuestionLink";
import { SpatialWorkbench } from "./SpatialWorkbench";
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
import { CiteSelection, dragSelectedMark, ResearchElement } from "../../shared/ResearchElement";
import { useObjectRead } from "../../shared/useObjectRead";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { FrozenRecordMap } from "./FrozenRecordMap";
import { readerPlaceKey, useReaderControls, useReaderPlace } from "../../shared/readerPlace";
import { useSpatialDisplay } from "./spatialPlace";
import { availabilityLabel } from "./sampleReasons";
import { CommonSampleDialog } from "./CommonSampleDialog";
import { ExplorationDescription, matrixOrientation } from "./ExplorationDescription";
import { coverageAmount, coverageSelectionLabel, selectedBucket, type GroupCoverageSelection } from "./coverageSelection";
import { selectedCoverageSites, selectedSampleReading, selectionObjects, spatialOverview } from "./spatialOverview";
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
  missingPatternLabel,
  commonSpatialCoverage,
  type SelectionOperation,
} from "./explorationMap";

type ExplorationReference = Extract<
  ResearchObjectReference,
  { kind: "exploration" }
>;
type Reading = NonNullable<ExplorationReference["reading"]>["view"];

function completeTable(result: ExplorationResult) {
  return result.offset === 0 && !result.has_more && result.observations.length === result.total;
}

// The saved reading supplies null for optional fields that a local gesture
// omits. Preserve column order and every actual restriction across that echo.
function observationQuery(query: ResearchExplorationQuery): ResearchExplorationQuery {
  return {
    variables: query.variables,
    sample_variables: query.sample_variables ?? null,
    input_materials: query.input_materials ?? undefined,
    pairing_from: query.pairing_from ?? undefined,
    member_list_ref: query.member_list_ref ?? undefined,
    society_collection_id: query.society_collection_id ?? undefined,
    matching_language_source: query.matching_language_source ?? undefined,
    offset: query.offset,
    limit: query.limit,
  };
}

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
  if (!completeTable(result))
    throw new Error("探索观察数量与完整范围不一致，请重新读取。");
  return result;
}

function auditRows(rows: ExplorationResult["observations"], keys: string[], term: string) {
  const member = new Set(keys);
  const search = term.trim().toLowerCase();
  return rows.filter(row => member.has(row.object_key) &&
    (!search || [row.name, row.object_key, row.observation_id, row.glottocode]
      .some(value => value?.toLowerCase().includes(search))));
}

const recordPageSize = 100;

export function SourceExploration({
  study,
  reference,
  onReferenceChange,
  onPairReading,
  onReusePairing,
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
  onReusePairing?: (ref: import("./PairingReview").PairingReuse)=>void;
  onPairReading?: (next: ExplorationReference) => void;
  cards: CardRef[];
  toolbarTarget?: HTMLElement | null;
  initialMode?: "distribution" | "missing" | "map" | "table";
  active?: boolean;
  openMaterials: () => void;
  onScope?: () => void;
}) {
  const materialQuery = observationQuery(reference.query);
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
  const focusIdentity = JSON.stringify([
    study.server.id,
    materialQuery.variables,
    materialQuery.sample_variables ?? null,
    materialQuery.society_collection_id ?? null,
    materialQuery.matching_language_source ?? null,
    materialQuery.pairing_from ?? null,
    materialQuery.member_list_ref ?? null,
    selectedMaterials.map(m => [m.id, m.measurement.sha256, m.adoption?.digest, m.scope, m.included_codes]),
  ]);
  const currentFocus = useRef<string | null>(null);
  useLayoutEffect(() => {
    currentFocus.current = readingActive ? focusIdentity : null;
    return () => {
      currentFocus.current = null;
    };
  }, [readingActive, focusIdentity]);
  const publish = (next: ExplorationReference) => {
    if (currentFocus.current === focusIdentity) onReferenceChange(next);
  };
  // Resolve a live page on each research revision. Once a selection is made,
  // retain precisely the inputs read, including columns used only by the sample.
  const inputs = materialQuery.input_materials ?? selectedMaterials;
  const selectionQuery = { ...reference.query, input_materials: inputs };
  const publishSelection = (next: ExplorationReference) => {
    const selected = next.object_keys?.length || next.coverage || next.missing_pattern || next.missing_scope;
    publish(selected ? { ...next, query: selectionQuery } : next);
  };
  const materialFor = (id: string) =>
    selectedMaterials.find((item) => item.id === id) ??
    selectedMaterials.find((item) => item.measurement.id === id);
  const [sampleDialog, setSampleDialog] = useState<{ ref: string; axes?: string[]; paired: boolean; formation: boolean; focus?: ReturnType<typeof selectedSampleReading> }>();
  // The record list and the matrix can unmount while the map is open. Only
  // resume them for the same set of measurements and adopted interpretations.
  const materialKey = readerPlaceKey(focusIdentity);
  const recordsId = materialKey + ":" + materialQuery.offset;
  const [{ offset, matrixBase, recordSearch, selectedOnly }, updateTable] = useReaderControls(
    "records:" + recordsId,
    { offset: materialQuery.offset, matrixBase: "joint", recordSearch: "", selectedOnly: false },
  );
  const [scroll, saveScroll] = useReaderPlace<{top:number; left:number}>("recordScroll:" + recordsId);
  const setRecordSearch = (value:string) => updateTable({ recordSearch: value });
  const setSelectedOnly = (value:boolean) => updateTable({ selectedOnly: value });
  const recordScroll = useRef<HTMLDivElement>(null);
  const [expanded, setExpanded] = useState(false);
  const normalDisplay = useRef<HTMLDivElement>(null);
  const expandedDisplay = useRef<HTMLDivElement>(null);
  const [displayHost] = useState(() => {
    const element = document.createElement("div");
    element.className = "source-exploration-display";
    return element;
  });
  const [inspectedRow, setInspectedRow] = useState<
    ExplorationResult["observations"][number] | null
  >(null);
  const [relationship, setRelationship] = useState<MemberSelection>();
  const [lookup, setLookup] = useState<{column: string; code?: string; bin?: number}>();
  const [audit, setAudit] = useState<string[]>();
  const [auditSearch, setAuditSearch] = useState("");
  const [auditPage, setAuditPage] = useState(0);
  const openAudit = (keys: string[]) => {
    setAuditSearch("");
    setAuditPage(0);
    setAudit(keys);
  };
  const [error, setError] = useState("");
  const [active, setActive] = useState<string>();
  const selectedCoverage = reference.coverage;
  const selectedPattern = reference.missing_pattern;
  const missingScope = reference.missing_scope;
  const [inspectedLanguage, setInspectedLanguage] = useState<string | null>(
    null,
  );
  const colorVariable =
    reference.reading?.column_id ??
    reference.reading?.variable_id ??
    "__common__";
  const reading = reference.reading?.view ?? initialMode;
  const mode = reading === "phylogeny" ? "map" : reading;
  const map = mode === "map";
  const selectionMode = reference.object_keys?.length ? reference.selection_mode : null;
  // Joint cells already carry the contributing sample positions, including
  // when only the first page of original observations has been read.
  const matrixHighlight = reference.matrix_base && reference.site_indices?.length && !selectionMode;
  const fullReading = map || mode === "table" || mode === "missing" ||
    (!!reference.object_keys?.length && !matrixHighlight) || !!lookup;
  const [window, setWindow] = useState<
    "selection" | "records" | "selected" | "correspondence" | "encoding" | null
  >(null);
  const limit = mode === "table" ? recordPageSize : materialQuery.limit;
  const query = materialQuery.variables.length
    ? { ...materialQuery, input_materials: inputs, offset: Math.floor(offset / limit) * limit, limit }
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
  const scopeQuery = query ? { ...query, offset: 0, limit: 1000 } : null;
  // Both endpoints use the same adopted materials and sample. A first page
  // containing every row already supports inspection, mapping and selection.
  // Table scrolling changes local offsets only, never the identity of this page.
  const firstPage = query ? {...query, offset: materialQuery.offset, limit: materialQuery.limit} : null;
  const scope = useObjectRead<ExplorationResult>(
    readingActive && scopeQuery ? JSON.stringify([study.server.id, scopeQuery]) : null,
    (signal): Promise<ExplorationResult> => read.value && completeTable(read.value)
      ? Promise.resolve(read.value)
      : readExplorationMap(study.server.id, scopeQuery!, signal),
    undefined,
    { enabled: fullReading, reuseCompleted: true },
  );
  const read = useObjectRead<ExplorationResult>(
    readingActive && firstPage ? JSON.stringify([study.server.id, firstPage]) : null,
    (signal) => workspaceApi.explore(study.server.id, firstPage!, signal),
    undefined,
    { enabled: !fullReading && !scope.value, reuseCompleted: true },
  );
  const fullMap = !scope.value && read.value && completeTable(read.value) ? read : scope;
  const useWholePopulation = fullReading || !!fullMap.value;
  const pageRead = useWholePopulation ? fullMap : read;
  const turnPage = (offset: number) => {
    saveScroll({top: 0, left: recordScroll.current?.scrollLeft ?? 0});
    updateTable({ offset });
  };
  const loaded = query ? pageRead.value : undefined;
  // A restored page can carry positions from an earlier sample. The same
  // position, or even the same language, can now refer to a different pair.
  const sampleMismatch = !!loaded && (reference.common_sample_ref
    ? reference.common_sample_ref !== loaded.descriptive?.sample_ref
    : !!reference.site_indices?.length);
  const overview = sampleMismatch ? undefined : loaded;
  useLayoutEffect(() => {
    const target = expanded ? expandedDisplay.current : normalDisplay.current;
    target?.appendChild(displayHost);
  }, [expanded, displayHost, readingActive, focusIdentity, sampleMismatch]);
  useEffect(() => {
    setExpanded(false);
    setRelationship(undefined);
    setLookup(undefined);
    setAudit(undefined);
    setSampleDialog(undefined);
    setActive(undefined);
    setInspectedRow(null);
    setWindow(null);
    setInspectedLanguage(null);
  }, [focusIdentity, sampleMismatch]);
  const selectedObjects = reference.object_keys ?? (overview && selectionObjects(overview, reference)) ?? [];
  const comparisonBody = selectionMode && scopeQuery && overview?.descriptive ? {
    query: scopeQuery, object_keys: selectedObjects,
    common_sample_ref: reference.common_sample_ref ?? overview.descriptive.sample_ref,
    site_indices: reference.site_indices,
  } : null;
  const comparison = useObjectRead(
    comparisonBody && readingActive ? JSON.stringify([study.server.id, comparisonBody]) : null,
    signal => readExplorationSelection(study.server.id, comparisonBody!, signal),
    undefined, { reuseCompleted: true },
  );
  const sides = useMemo(() => {
    if (!selectionMode || !overview || !comparison.value?.selected) return [];
    const {selected, selected_objects, remainder, remainder_objects} = comparison.value;
    function part(label: string, descriptive: ExplorationResult["descriptive"], keys: string[]) {
      const objects = new Set(keys);
      const observations = overview!.observations.filter(row => objects.has(row.object_key));
      const data = {...overview!, observations, descriptive, total: observations.length};
      return {label, data, objects, members: columnMembers(data)};
    }
    return [part("选区", selected, selected_objects),
      ...(selectionMode === "compare" ? [part("其余", remainder, remainder_objects)] : [])];
  }, [selectionMode, overview, comparison.value]);
  const members = useMemo(() => overview ? columnMembers(overview) : undefined, [overview]);
  const rawValueLabel = (row: ExplorationResult["observations"][number]) => {
    if (row.raw_value == null) return "—";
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
  const [collectionMenu, setCollectionMenu] = useState<{
    key: string;
    options: NonNullable<typeof pageRead.collections>;
  }>();
  const collectionKey = JSON.stringify([
    materialQuery.variables,
    materialQuery.sample_variables ?? null,
    materialQuery.matching_language_source ?? null,
    materialQuery.pairing_from ?? null,
    materialQuery.member_list_ref ?? null,
  ]);
  const collections =
    pageRead.collections ??
    (collectionMenu?.key === collectionKey
      ? collectionMenu.options
      : undefined);
  const allMapRows = useWholePopulation ? overview?.observations : undefined;
  const selectedKeys = new Set(selectedObjects);
  const restrictRows = selectedOnly && selectedKeys.size > 0;
  const search = recordSearch.trim().toLowerCase();
  const tableRows = mode !== "table" ? [] : selectionMode === "selected"
    ? sides[0]?.data.observations ?? [] : allMapRows ?? [];
  const matches = search ? tableRows.filter((row) =>
    [row.name, row.object_id, row.glottocode, row.family_name, row.family_root,
      row.object_key, row.observation_id, row.variable_id, name(explorationColumnId(row))]
      .some((value) => value?.toLowerCase().includes(search))
  ) : tableRows;
  // A missing measurement still has a status row. Keep it beside the
  // object's other measurements, including repeated source observations.
  let matching = matches;
  if (mode === "table" && restrictRows) {
    const grouped = new Map<string, typeof matches>();
    for (const row of matches) {
      if (!selectedKeys.has(row.object_key)) continue;
      const group = grouped.get(row.object_key);
      if (group) group.push(row);
      else grouped.set(row.object_key, [row]);
    }
    matching = Array.from(grouped.values()).flat();
  }
  const firstRow = Math.min(query?.offset ?? 0, Math.max(0, Math.ceil(matching.length / limit) - 1) * limit);
  const rows = matching.slice(firstRow, firstRow + limit);
  useEffect(() => {
    if (selectedOnly && !selectedObjects.length && (!selectedPattern || overview))
      updateTable({selectedOnly:false});
  }, [selectedOnly, selectedObjects.length, selectedPattern, overview]);
  useLayoutEffect(() => {
    const frame = recordScroll.current;
    if (!frame || !readingActive || !allMapRows) return;
    const restore = () => {
      frame.scrollTop = scroll?.top ?? 0;
      frame.scrollLeft = scroll?.left ?? 0;
    };
    restore();
    // Native dialog layout is available after showModal.
    if (window === "records") {
      const id = requestAnimationFrame(restore);
      return () => cancelAnimationFrame(id);
    }
  }, [recordsId, firstRow, search, restrictRows, mode, readingActive, window === "records", !!allMapRows]);
  const mapRows = useMemo(() => [
    ...new Map(
      (allMapRows ?? []).map((row) => [
        `${explorationColumnId(row)}:${row.object_key}`,
        row,
      ]),
    ).values(),
  ], [allMapRows]);
  const groupAvailable = selectedPattern != null ||
    ((
      overview?.descriptive?.sample_column_ids ??
      overview?.descriptive?.sample_variables
    )?.length ?? 0) > 1;
  const displayedColumns =
    overview?.query.column_ids ?? overview?.query.variables ?? [];
  // A two-axis reading can retain a larger sample. The map returns rows
  // only for displayed columns, while a selected site names all endpoints.
  const hiddenColumns = scopeQuery?.sample_variables?.filter(id => !scopeQuery.variables.includes(id));
  const auditQuery = scopeQuery && hiddenColumns?.length
    ? {...scopeQuery, variables: hiddenColumns} : null;
  const auditRef = reference.common_sample_ref ?? overview?.descriptive?.sample_ref;
  const hiddenRows = useObjectRead(
    readingActive && !sampleMismatch && audit && auditQuery
      ? JSON.stringify([study.server.id, auditQuery, auditRef]) : null,
    async signal => {
      const data = await readExplorationMap(study.server.id, auditQuery!, signal);
      if (!auditRef || data.descriptive.sample_ref !== auditRef)
        throw new Error("补读的记录与当前样本版本不一致，请重新打开原表。");
      return data.observations;
    },
    undefined, {reuseCompleted: true},
  );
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
  const sampleKey = readerPlaceKey("exploration", materialKey, overview?.descriptive?.sample_ref);
  const [{ layout = "split" }, setLayout] = useReaderControls<{layout?: "map" | "tree" | "split"}>(
    "layout:" + sampleKey, {},
  );
  const { spatialId, usableOnly, colorMode, mapSelectionMode, setDisplay, linkSelection, revealCommon } =
    useSpatialDisplay(sampleKey, displayedVariable, missingScope, selectedObjects);
  // During a study change the previous page can still supply its reference.
  // Never carry that page's conditional denominator into the new study.
  const received = useRef({reference, recordsId});
  useLayoutEffect(() => {
    if (received.current.reference !== reference) received.current = {reference, recordsId};
  }, [reference, recordsId]);
  const {matrix_base, ...withoutMatrix} = reference;
  const savedBase = received.current.reference === reference && received.current.recordsId !== recordsId
    ? null : matrix_base;
  const pair = overview?.descriptive?.pair;
  const axes = useMemo(() => matrixOrientation(pair), [pair]);
  const displayBase = savedBase && pair ? axes.convert(savedBase) : matrixBase;
  useEffect(() => {
    if (savedBase && pair && displayBase !== matrixBase) updateTable({matrixBase: displayBase});
  }, [savedBase, pair, displayBase, matrixBase, updateTable]);
  const withReading = (next: NonNullable<ExplorationReference["reading"]>): ExplorationReference => ({
    ...withoutMatrix,
    reading: next,
    ...(next.view === "distribution" && !next.variable_id && !next.column_id &&
      pair?.kind === "category_category" ? {matrix_base: axes.convert(displayBase)} : {}),
  });
  const readingReference = withReading(readingFor(
    reading,
    map
      ? displayedVariable === "__common__" ? null : displayedVariable
      : (reference.reading?.column_id ?? reference.reading?.variable_id),
  ));
  const setMode = (view: Reading) => {
    if (view !== reading) publish(withReading({ ...readingReference.reading, view }));
  };
  const showSpatial = (view: "map" | "tree" | "split") => {
    setLayout({ layout: view });
    const next = view === "tree" ? "phylogeny" : "map";
    if (mode === "missing") {
      revealCommon();
      publish({
        ...readingReference,
        reading: { view: next, variable_id: null },
      });
    } else setMode(next);
  };
  const openSample = (formation = false, audit = false) => {
    const d = overview?.descriptive;
    if (!d?.sample_ref) return;
    setSampleDialog({ref: d.sample_ref, ...(audit && overview && {focus: selectedSampleReading(overview, readingReference)}), axes: d.pair?.kind === "category_category" ? d.pair.column_ids : undefined,
      paired: d.basis === "language_equal_paired", formation: formation || (d.sample_column_ids ?? d.sample_variables).length === 1});
  };
  const selectedSample = readingReference.common_sample_ref && selectedPattern && Object.keys(selectedPattern).length === 0
    ? {kind: "common_sample" as const, sample_ref: readingReference.common_sample_ref} : undefined;
  const selectCommonSample = () => selectObjects(
    explorationPatternObjects(overview?.descriptive?.sample_sites ?? [], {}),
    "replace", undefined, undefined, undefined, "共同有效样本", {},
  );
  const groupCoverage = displayedVariable === "__common__";
  const variableRows = mapRows.filter(
    (row) => explorationColumnId(row) === displayedVariable,
  );
  const variableInfo = overview?.variables.find(
    (item) => explorationColumnId(item) === displayedVariable,
  );
  const coverageName = displayedVariable ? name(displayedVariable) : "";
  const spatialData = selectionMode === "selected" ? sides[0]?.data : overview;
  const coverage = useMemo(() => {
    if (!map || !spatialData) return undefined;
    if (groupCoverage)
      return commonSpatialCoverage(
        spatialData.topology,
        spatialData.descriptive?.sample_sites ?? [],
      );
    if (displayedVariable && variableInfo?.unit === "original_language_record")
      return explorationCoverage(
        spatialData.observations.filter(
          (row) => explorationColumnId(row) === displayedVariable,
        ),
        coverageName,
        spatialData.topology.languages,
      );
    return undefined;
  }, [
    spatialData,
    displayedVariable,
    variableInfo?.unit,
    coverageName,
    groupCoverage,
    map,
  ]);
  const objects = useMemo(
    () => explorationRangeObjects(overview?.observations ?? [], overview?.topology),
    [overview],
  );
  const chosenObjects = objects.filter(row => selectedKeys.has(row.object_key));
  const chosenLanguages = chosenObjects.filter(
    (row) => row.unit === "original_language_record",
  );
  const linkedLanguageKeys = [
    ...new Set([
      ...chosenLanguages.map((item) => item.object_key),
      ...(overview?.descriptive?.sample_sites ?? [])
        .filter(
          (site) =>
            site.language_key &&
            site.society_key &&
            selectedKeys.has(site.society_key),
        )
        .map((site) => site.language_key!),
    ]),
  ];
  const selectObjects = (
    incoming: string[],
    operation: SelectionOperation,
    root?: string,
    coverageSelection?: GroupCoverageSelection,
    mapMode?: "dim" | "isolate",
    selectionName?: string,
    pattern?: Record<string, string>,
    exactIndices?: number[],
  ) => {
    const next = selectExplorationObjects(selectedObjects, incoming, operation);
    linkSelection(next, mapMode);
    const d = overview?.descriptive;
    const indices = exactIndices ?? (overview && (pattern || coverageSelection)
      ? selectedSampleReading(overview, {missing_pattern: pattern, coverage: coverageSelection}).audit.site_indices : undefined);
    const exact = d?.sample_ref && indices?.length && next.length ? indices : null;
    publishSelection({
      ...readingReference,
      object_keys: next.length ? next : null,
      ...(selectionMode ? {selection_mode: null} : {}),
      ...(exact || reference.site_indices ? {site_indices: exact} : {}),
      ...(missingScope ? { missing_scope: null } : {}),
      ...((next.length || pattern || coverageSelection) && d?.sample_ref
        ? { common_sample_ref: d.sample_ref }
        : readingReference.common_sample_ref ? { common_sample_ref: null } : {}),
      ...(pattern || readingReference.missing_pattern ? { missing_pattern: pattern ?? null } : {}),
      coverage: coverageSelection ?? null,
      selection_label: pattern != null ? missingPatternLabel(overview!.descriptive, pattern) : coverageSelection
        ? coverageSelectionLabel(d, coverageSelection, name)
        : explorationSelectionLabel(
            next,
            objects,
            operation === "replace" ? selectionName : undefined,
            overview?.descriptive?.sample_sites,
          ) ?? null,
    });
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
  useEffect(() => {
    if (!lookup || !allMapRows || !readingActive) return;
    const found = members?.get(lookup.column);
    const keys = lookup.code !== undefined ? found?.categories.get(lookup.code)
      : lookup.bin !== undefined ? found?.bins[lookup.bin] : found && [...found.valid];
    setLookup(undefined);
    if (keys?.length) selectObjects(keys, "replace");
    else setError("无法核对原记录与该读数的对应关系，请重新读取。");
  }, [lookup, allMapRows, members, readingActive]);
  const spatialProjection = useMemo(
    () =>
      map && overview
        ? spatialOverview(
            overview,
            groupCoverage ? null : (displayedVariable ?? null),
            groupCoverage ? "availability" : colorMode,
            selectedObjects, usableOnly,
            selectedCoverageSites(overview, readingReference),
            missingScope,
            selectionMode === "selected" ? sides[0]?.objects : undefined,
          )
        : undefined,
    [map, overview, reference.site_indices, selectionMode, sides, groupCoverage, displayedVariable, colorMode, selectedObjects, usableOnly, selectedPattern, selectedCoverage, missingScope],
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
  const detailColumn = detailRow && explorationColumnId(detailRow);
  const category = detailRow?.raw_code != null
    ? overview?.variables.find(item => explorationColumnId(item) === detailColumn)
      ?.measurement?.value_domain.categories?.find(item => item.code === detailRow.raw_code)
    : undefined;
  const categoryName = category && (category.label && !/^\d+$/.test(category.label)
    ? category.label : category.description || category.label);
  const detailValue = detailRow && [...new Set([rawValueLabel(detailRow), categoryName]
    .filter(Boolean))].join("　");
  // Only abbreviate a source code when it still identifies one column.
  const codes = displayedColumns.map((id) => materialFor(id)?.measurement.id.split(":").at(-1));
  const shortCodes = new Map(displayedColumns.map((id, i) => [
    id, codes.indexOf(codes[i]) === codes.lastIndexOf(codes[i]) ? codes[i] : undefined,
  ]));
  const observationGroup = mode === "table" && restrictRows && selectedCoverage
    ? selectedBucket(overview?.descriptive, selectedCoverage) : undefined;
  const records = mode === "table" && overview && (
    <section className="exploration-observations" aria-label="原观察表" data-restricted={restrictRows || undefined}>
      <div className="observation-heading">
        <span role="status">
          <strong>{matching.length.toLocaleString()}</strong>
          {restrictRows || search ? ` / ${tableRows.length.toLocaleString()}` : ""} 行
        </span>
        <input type="search" aria-label="查找原观察" placeholder="对象、语系、变量或编号"
          value={recordSearch} onChange={(event) => { setRecordSearch(event.target.value); turnPage(0); }} />
        <label>
          <input type="checkbox" disabled={!selectedKeys.size} checked={restrictRows} onChange={(event) => {
            setSelectedOnly(event.target.checked);
            turnPage(0);
          }} />
          仅所选对象（限本表）
        </label>
        {window !== "records" && <button className="text-button" onClick={() => setWindow("records")}>
          放大数据表
        </button>}
        <div className="observation-paging">
          <span className="muted">
            {rows.length ? firstRow + 1 : 0}–{firstRow + rows.length}
          </span>
          <button
            className="icon-button"
            aria-label="上一页"
            title="上一页"
            disabled={pageRead.pending || firstRow === 0}
            onClick={() => turnPage(Math.max(0, firstRow - limit))}
          >
            <Icon name="chevron-left" size={16} />
          </button>
          <button
            className="icon-button"
            aria-label="下一页"
            title="下一页"
            disabled={pageRead.pending || firstRow + limit >= matching.length}
            onClick={() => turnPage(firstRow + limit)}
          >
            <Icon name="chevron-right" size={16} />
          </button>
        </div>
      </div>
      {observationGroup && <span className="observation-unit-note">
        已选 {coverageAmount(observationGroup)}。不同变量和重复观察分行列出，“无原观察”也占一行。
      </span>}
      <div className="observation-table-scroll" ref={recordScroll}
        onScroll={event => {
          if (readingActive && allMapRows) saveScroll({
            top: event.currentTarget.scrollTop, left: event.currentTarget.scrollLeft,
          });
        }}>
        <table>
          <thead>
            <tr>
              {[
                "选择",
                "对象",
                ...(query && query.variables.length > 1 ? ["变量"] : []),
                "原值",
                "状态",
                "语言编码",
                "语系",
                "观察编号",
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
                aria-selected={selectedKeys.has(row.object_key)}
                data-group-end={restrictRows && rows[index + 1]?.object_key !== row.object_key || undefined}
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
                    checked={selectedKeys.has(row.object_key)}
                    onClick={(event) => event.stopPropagation()}
                    onChange={() => selectObjects([row.object_key], "toggle")}
                  />
                </td>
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
                {query && query.variables.length > 1 && (
                  <td className="observation-variable" title={name(explorationColumnId(row))}>
                    <span>{name(explorationColumnId(row))}</span>
                    {shortCodes.get(explorationColumnId(row)) && <code>{shortCodes.get(explorationColumnId(row))}</code>}
                  </td>
                )}
                <td className="observation-value" title={JSON.stringify(row.raw_value)}>{rawValueLabel(row)}</td>
                <td className="observation-status" data-gap={row.status === "no_observation" || undefined}>{availabilityLabel[row.status] ?? row.status}</td>
                <td className="observation-code">{row.glottocode ?? "—"}</td>
                <td>{row.family_name ?? row.family_root ?? "—"}</td>
                <td>{row.observation_id ?? "—"}</td>
                <td>
                  {row.latitude == null || row.longitude == null
                    ? "位置未知"
                    : `${formatNumber(row.latitude)}, ${formatNumber(row.longitude)}`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && <p role="status">{search || restrictRows
          ? "没有匹配的记录，请调整筛选条件。"
          : "当前范围没有观察记录。"}</p>}
      </div>
    </section>
  );
  const selectionBar = overview &&
    (selectedObjects.length > 0 || selectedCoverage || selectedPattern != null) && (
      <div
        className="exploration-selection-bar"
        role="toolbar"
        aria-label="所选对象与查看"
      >
        <ResearchElement
          researchId={study.server.id}
          reference={selectionMode ? readingReference : selectedSample ?? readingReference}
          label={
            readingReference.selection_label ??
            (selectedCoverage
              ? coverageSelectionLabel(overview.descriptive, selectedCoverage, name)
              : explorationSelectionLabel(
                  selectedObjects,
                  objects,
                  undefined,
                  overview.descriptive?.sample_sites,
                ) ??
                "所选原对象")
          }
          detail={!map && !readingReference.selection_label && selectedPattern == null ? "所选对象" : undefined}
          onOpen={() => setWindow("selected")}
        />
        <button
          className="icon-button"
          aria-label="清除对象高亮"
          title="清除对象高亮"
          onClick={() => selectObjects([], "replace")}
        >
          <Icon name="close" size={15} />
        </button>
        {!!selectedObjects.length && overview.descriptive?.sample_ref && <>
          <div className="view-segment exploration-statistics" aria-label="临时统计范围">
            {([["", "统计全体"], ["selected", "只看选区"], ["compare", "与其余比较"]] as const).map(([value, label]) =>
              <button key={label} title={!value ? "只高亮所选对象，统计范围保持不变" : undefined}
                aria-pressed={(selectionMode ?? "") === value} onClick={() => {
                  if ((selectionMode ?? "") === value) return;
                  publish({...readingReference, selection_mode: value || null,
                    common_sample_ref: reference.common_sample_ref ?? overview.descriptive.sample_ref});
                }}>{label}</button>)}
          </div>
          <KeepMembers source={{...readingReference, common_sample_ref: reference.common_sample_ref ?? overview.descriptive.sample_ref}} count={selectedObjects.length} />
        </>}
        {!!selectedObjects.length && !overview.descriptive?.sample_ref && !selectionMode && (mode === "distribution" || mode === "missing") &&
          <small>统计全体</small>}
        <div className="exploration-spatial-links">
          <CiteSelection researchId={study.server.id} reference={selectionMode ? readingReference : selectedSample ?? readingReference} />
          {mode !== "table" && selectedKeys.size > 0 && (
            <button className="text-button" onClick={() => {
              setRecordSearch("");
              setSelectedOnly(true);
              turnPage(0);
              setMode("table");
            }}>核对所选原行</button>
          )}
        </div>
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
  const description = (data: ExplorationResult, side?: typeof sides[number]) => {
    const inspect = (keys: string[]) => {
      if (side) openAudit(keys);
      else selectObjects(keys, "replace");
    };
    return (
        <ExplorationDescription
          key={JSON.stringify(data.query.variables)}
          value={data.descriptive}
          scoped={!!side}
          siteIndices={side ? undefined : reference.site_indices}
          frame={side ? overview?.descriptive : undefined}
          members={side?.members ?? members}
          lookup={!side && data.has_more ? setLookup : undefined}
          matrixBase={{
            value: displayBase,
            onChange: (value) => {
              updateTable({matrixBase: value});
              publish({...readingReference, matrix_base: axes.convert(value)});
            },
          }}
          mode={mode === "missing" ? "missing" : "distribution"}
          name={name}
          selectedPattern={side ? null : selectedPattern ?? null}
          patternContext={{
            observations: data.observations, scope: side ? null : missingScope,
            change: (pattern, scope, keys, label) => {
              if (side) { inspect(keys); return; }
              linkSelection([]);
              publishSelection({
                ...readingReference, missing_scope: scope, missing_pattern: pattern,
                object_keys: keys.length ? keys : null, selection_label: label ?? null,
                common_sample_ref: (keys.length || pattern) ? data.descriptive.sample_ref : null,
                site_indices: null, coverage: null, selection_mode: null,
              });
            },
          }}
          selectedObjects={side ? [] : selectedObjects}
          selectedCoverage={side ? null : selectedCoverage}
          variableId={
            reference.reading?.column_id ?? reference.reading?.variable_id
          }
          onVariableChange={(variable_id) =>
            publish(withReading(readingFor("distribution", variable_id)))
          }
          onObjectSelection={inspect}
          onPairSelection={(keys, exact) => {
            if (side) return inspect(keys);
            selectObjects(keys, "replace", undefined, undefined, undefined, undefined, undefined, exact);
          }}
          onCoverageSelection={(keys, selection) => {
            if (side) inspect(keys);
            else selectObjects(keys, "replace", undefined, selection);
          }}
          onCommonSelection={side ? () => inspect(explorationPatternObjects(data.descriptive.sample_sites ?? [], {})) : selectCommonSample}
          onOpenSample={side ? undefined : () => openSample()}
          onOpenMissing={() => setMode("missing")}
          onPatternSelection={(reasons) => {
            if (side) return inspect(explorationPatternObjects(data.descriptive.sample_sites ?? [], reasons));
            selectObjects(
              explorationPatternObjects(
                data.descriptive.sample_sites ?? [],
                reasons,
              ),
              "replace", undefined, undefined, undefined, "所选缺失组合", reasons,
            );
          }}
          sourceCategory={(id, code) =>
            data.variables.find(item => explorationColumnId(item) === id)
              ?.measurement?.value_domain.categories?.find(item => item.code === code || (typeof item.code === "number" && String(item.code) === code))
          }
          observationUnit={(id) =>
            data.variables.find((item) => explorationColumnId(item) === id)
              ?.unit
          }
          unit={(id) =>
            data.variables.find((item) => explorationColumnId(item) === id)
              ?.measurement?.value_domain.unit ?? undefined
          }
          onPair={(axes, retainedSample) => {
            const variables = axes.flatMap((axis) => {
              if (data.query.column_ids)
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
            (onPairReading ?? publish)({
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
    );
  };
  const audited = audit && overview && (!auditQuery || hiddenRows.value)
    ? auditRows(auditQuery ? overview.observations.concat(hiddenRows.value!) : overview.observations, audit, auditSearch)
    : [];
  const auditStart = auditPage * recordPageSize;
  const display = (
    <>
      {" "}
      {error && <p role="alert">{error}</p>}
      {!pageRead.collections && (
        <ReadFeedback label={map ? "完整范围地图" : "探索资料"} {...pageRead} />
      )}
      {selectionMode && (map || mode === "table") && !!sides.length &&
        <div className="exploration-side-summary">{sides.map(side => {
          const d = side.data.descriptive;
          const column = d.variables.find(v => explorationColumnId(v) === displayedVariable);
          return <span key={side.label}>{side.label} · {column
            ? `有效 ${column.valid_units} / ${column.valid_units + column.excluded_units}`
            : `共同有效 ${d.common_units} / ${d.candidate_units}`}</span>;
        })}</div>}
      {!!selectionMode && <ReadFeedback label="选区与其余成员" {...comparison} />}
      {selectionMode && !!comparison.value?.shared_objects?.length &&
        <small>两侧共有 {comparison.value.shared_objects.length} 个原对象。配对分别计入各侧，保留原权重。单变量分别按原记录计数。</small>}
      {!map && mode !== "table" && query && overview?.descriptive && (
        !selectionMode ? description(overview) : !!sides.length &&
          <div className="exploration-sides" data-compare={sides.length > 1 || undefined}>
            {sides.map(side => <section key={side.label} aria-label={side.label + "统计"}>
              <header><strong>{side.label}</strong>
                <span>{side.data.descriptive.candidate_units} 条候选</span>
                <button className="text-button" onClick={() => openAudit([...side.objects])}>核对原对象</button>
              </header>
              {description(side.data, side)}
            </section>)}
          </div>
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
      {map && overview && (selectionMode !== "selected" || !!sides.length) && (
        <SpatialWorkbench
          key={sampleKey}
          placeKey={sampleKey}
          view={reading === "phylogeny" ? "tree" : layout}
          onView={showSpatial}
          tree={overview.topology.languages.length > 0 && (
              <ExplorationTopology
                layoutKey={sampleKey}
                placeKey={spatialId}
                topology={spatialProjection?.topology ?? overview.topology}
                languageColorSegments={spatialProjection?.languageColorSegments}
                measurements={spatialData!}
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
                    selectedKeys.has(language.object_key),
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
          )}
          map={points.length > 0 && <FrozenRecordMap
              key={spatialId}
              placeKey={spatialId}
              points={points}
              selectionMode={selectionMode ? "dim" : mapSelectionMode}
              areaUnitLabel={spatialProjection?.areaUnitLabel}
              areaWeightLabel={spatialProjection?.areaWeightLabel}
              label="完整查询范围原始记录位置"
              onSelection={(keys, operation, area) => {
                const points = new Set(keys);
                const indices = operation === "replace" ? overview.descriptive.sample_sites?.flatMap(
                  (site, i) => points.has(explorationSiteKey(site)) ? [i] : [],
                ) : undefined;
                selectObjects(mapObjectKeys(keys), operation, undefined, undefined, undefined, area, undefined, indices);
              }}
              onChoose={(key) => {
                const site =
                  overview.descriptive?.basis === "language_equal_paired" ||
                  groupCoverage
                    ? overview.descriptive?.sample_sites?.find(
                        (item) => explorationSiteKey(item) === key,
                      )
                    : undefined;
                if (site) {
                  selectObjects(site.object_keys, "replace", undefined, undefined, undefined, undefined, undefined,
                    [overview.descriptive.sample_sites!.indexOf(site)]);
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
            />}
          selection={selectionBar || (
            <span className="spatial-population">
              {formatNumber(points.length)} 个地图点
              {!!overview.topology.languages.length &&
                `，谱系中有 ${formatNumber(spatialProjection?.mappedRecords ?? 0)} 条来源记录`}
            </span>
          )}
          controls={
            <div className="spatial-canvas-controls">
              {spatialProjection?.scopeLabel && <small>{spatialProjection.scopeLabel}</small>}
              <label className="spatial-usable-only" title="仅显示当前读法下可用的记录"><input type="checkbox" checked={usableOnly} onChange={event => setDisplay({ usableOnly: event.target.checked })} />隐藏缺失值</label>
              {(groupAvailable || displayedColumns.length > 1) && <select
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
              </select>}
              {!groupCoverage && (
                <div className="view-segment" aria-label="地图与谱系着色">
                  <button
                    aria-pressed={groupCoverage || colorMode === "availability"}
                    onClick={() => setDisplay({ colorMode: "availability" })}
                  >
                    覆盖
                  </button>
                  <button
                    aria-pressed={!groupCoverage && colorMode === "value"}
                    onClick={() => setDisplay({ colorMode: "value" })}
                  >
                    取值
                  </button>
                </div>
              )}
            </div>}
          legend={overview.descriptive && (
              <SpatialReadingLegend
                usableOnly={usableOnly}
                hasTree={!!overview.topology.languages.length}
                unlocatedSites={spatialProjection?.unlocatedSites}
                data={spatialData!}
                variableId={groupCoverage ? null : displayedVariable}
                mode={groupCoverage ? "availability" : colorMode}
              />
          )}
        />
      )}
      {mode === "table" && window !== "records" && records}
      {!map && selectionBar}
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
            onClick={() => {
              if (map) return;
              if (mode === "missing" && (selectedPattern != null || selectedCoverage || selectedObjects.length))
                showSpatial("split");
              else setMode("map");
            }}
          >
            <Icon name="map" size={16} />
            地图与谱系
          </button>
          <button aria-pressed={mode === "table"} onClick={() => setMode("table")}>
            <Icon name="table" size={16} />
            原观察表
          </button>
        </div>
      )}
      {mode === "missing" && overview?.descriptive?.sample_ref && (
        <>
          <button className="text-button" onClick={() => openSample(true)}>查看样本形成</button>
          <button className="text-button" onClick={() => openSample(false,true)}>
            {selectedPattern || selectedCoverage || selectedObjects.length ? "核查所选记录" : "核查缺口与分布"}
          </button>
        </>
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
      {collections && !materialQuery.pairing_from && (
        <select
          aria-label="社会集合"
          title="社会集合"
          className="exploration-collection"
          value={materialQuery.society_collection_id ?? ""}
          onChange={(event) => {
            setCollectionMenu({ key: collectionKey, options: collections });
            publish({
              ...withoutMatrix,
              query: {
                ...materialQuery,
                society_collection_id: event.target.value,
                offset: 0,
              },
              object_keys: null,
              selection_mode: null, common_sample_ref: null, site_indices: null,
              missing_pattern: null, missing_scope: null, selection_label: null,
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
  if (sampleMismatch) return (
    <section className="source-exploration" aria-label="独立变量探索">
      <div className="exploration-start">
        <p role="alert">无法确认原选区属于当前样本。请回到原表，或在当前样本中重新选择。</p>
        <button type="button" className="primary" onClick={() => publish({
          kind: "exploration", query: reference.query, reading: reference.reading,
        })}>清除选区并查看当前样本</button>
      </div>
    </section>
  );
  return (
    <section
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
            打开全部材料
          </button>
        </div>
      )}
      {toolbarTarget ? createPortal(toolbar, toolbarTarget) : toolbar}
      {overview?.member_list && (
        <MemberListScope reading={overview.member_list} usable={overview.descriptive.common_units}
          showTotals={mode !== "distribution" || !!selectionMode}
          candidates={overview.descriptive.candidate_units} />
      )}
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
                        selectedMaterials,
                      ])}
                      onSaved={() => {
                        pageRead.retry();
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
              query: selectionQuery,
              object_keys: selectedObjects.length
                ? selectedObjects
                : [inspectedLanguage],
            }}
          >
            <ResearchElement
              researchId={study.server.id}
              reference={{
                ...readingReference,
                query: selectionQuery,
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
      {sampleDialog && <CommonSampleDialog research={study.server.id} sampleRef={sampleDialog.ref}
        onReusePairing={onReusePairing ? ref => {setSampleDialog(undefined);onReusePairing(ref)} : undefined}
        focus={sampleDialog.focus} paired={sampleDialog.paired} axes={sampleDialog.axes ?? undefined} startWithFormation={sampleDialog.formation}
        close={() => setSampleDialog(undefined)} />}
      {audit && <Modal title={`核对 ${audit.length} 个原对象`} close={() => setAudit(undefined)} layout="reading">
        <div className="exploration-audit-actions">
          <input type="search" placeholder="查找名称或编号" aria-label="查找统计成员" value={auditSearch}
            onChange={event => {setAuditSearch(event.target.value); setAuditPage(0);}} />
          {audited.length > recordPageSize && <>
            <button className="icon-button" aria-label="成员上一页" disabled={!auditPage} onClick={() => setAuditPage(auditPage - 1)}>‹</button>
            <span>{auditStart + 1}–{Math.min(audited.length, auditStart + recordPageSize)} / {audited.length} 行</span>
            <button className="icon-button" aria-label="成员下一页" disabled={auditStart + recordPageSize >= audited.length}
              onClick={() => setAuditPage(auditPage + 1)}>›</button>
          </>}
          <button className="text-button" onClick={() => {
            setAudit(undefined);
            selectObjects(audit, "replace");
          }}>用这批对象替换选区</button>
        </div>
        <div className="exploration-audit-list">
          {auditQuery && <ReadFeedback label="共同样本的其他列" {...hiddenRows} />}
          {!audited.length && (!auditQuery || hiddenRows.value) && <p>没有匹配的原记录。</p>}
          {audited.slice(auditStart, auditStart + recordPageSize).map((row, i) =>
            <button key={i} onClick={() => {
              setInspectedRow(row);
              setWindow("selection");
            }}>
              <strong>{row.name ?? row.object_id}</strong>
              <code>{row.object_key}</code>
              <span>{shortCodes.get(explorationColumnId(row)) ?? name(explorationColumnId(row))}</span>
              <span>{rawValueLabel(row)}</span>
              <span>{availabilityLabel[row.status] ?? row.status}</span>
            </button>)}
        </div>
      </Modal>}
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
          className="research-detail-window source-exploration-expanded"
        >
          {records}
        </Modal>
      )}
      {relationship && <MemberRelationships research={study.server.id} selection={relationship}
        close={() => setRelationship(undefined)} />}
      {window === "selection" && detailRow && (
        <Modal
          discussionReference={{
            ...withoutMatrix,
            query: auditQuery && auditQuery.variables.includes(explorationColumnId(detailRow))
              ? auditQuery : selectionQuery,
            object_keys: [detailRow.object_key],
            selection_mode: null, site_indices: null, common_sample_ref: overview?.descriptive?.sample_ref, missing_scope: null,
            missing_pattern: null,
            coverage: null,
            selection_label: explorationSelectionLabel(
              [detailRow.object_key],
              [detailRow],
            ),
            reading: readingFor(reading, explorationColumnId(detailRow)),
          }}
          title={detailRow.name ?? detailRow.object_id}
          headingContent={overview?.descriptive?.sample_ref &&
            (detailRow.observation_id != null || detailRow.ordinal != null) && (
            <QuestionLink
              title={[detailRow.name ?? detailRow.object_id,
                shortCodes.get(explorationColumnId(detailRow)) || name(explorationColumnId(detailRow)),
                detailValue].join("　")}
              target={{
                kind: "observation", id: overview.descriptive.sample_ref,
                source_record: {
                  column_id: explorationColumnId(detailRow), object_key: detailRow.object_key,
                  observation_id: detailRow.observation_id, ordinal: detailRow.ordinal,
                },
              }}
              onVisit={() => setWindow(null)}
            />
          )}
          close={() => setWindow(null)}
          layout="reading"
          className="research-detail-window"
        >
          <p>
            {name(explorationColumnId(detailRow))}{"　"}
            {availabilityLabel[detailRow.status] ?? detailRow.status}
          </p>
          {detailRow.unit === "original_language_record" ? (
            <p>
              原语言　{detailRow.glottocode ?? "—"}　语系{"　"}
              {detailRow.family_name ?? detailRow.family_root ?? "—"}
            </p>
          ) : (
            <p>社会所在地区　{detailRow.society_area ?? "—"}</p>
          )}
          <p>
            原值　{detailValue}
          </p>
          <p>原观察：{detailRow.observation_id ?? "无观察"}</p>
          <p>来源　{detailRow.source} {detailRow.source_version}　<code>{detailRow.object_key}</code></p>
          {detailRow.raw_code != null && <p>原码　{JSON.stringify(detailRow.raw_code)}</p>}
          {detailRow.raw_record && <details><summary>原始列</summary>
            <dl className="observation-raw-record">{Object.entries(detailRow.raw_record).map(([key,value]) =>
              <div key={key}><dt>{key}</dt><dd>{JSON.stringify(value)}</dd></div>)}</dl>
          </details>}
          {detailRow.society_area && detailRow.unit === "original_language_record" &&
            <p>地区　{detailRow.society_area}</p>}
          {overview?.descriptive?.sample_ref && /^(wals|grambank|autotyp|dplace):/.test(detailRow.object_key) &&
            <button className="text-button" onClick={() => setRelationship({
              sampleRef: overview.descriptive.sample_ref!,
              endpoints: [{object_key: detailRow.object_key, column_id: explorationColumnId(detailRow)}],
            })}>地区与谱系依据</button>}
          <p>
            位置：
            {detailRow.latitude == null || detailRow.longitude == null
              ? "位置未知"
              : `${formatNumber(detailRow.latitude)}, ${formatNumber(detailRow.longitude)}`}
          </p>
          {displayedColumns.includes(explorationColumnId(detailRow)) && <button
            className="text-button"
            disabled={pageRead.pending}
            onClick={() => {
              if (!query || !fullMap.value) return;
              setWindow(null);
              setRecordSearch("");
              setSelectedOnly(false);
              setMode("table");
              setAudit(undefined);
              const visible = selectionMode === "selected" ? sides[0].data.observations : fullMap.value.observations;
              const index = visible.indexOf(detailRow);
              const target = index >= 0 ? index : visible.findIndex(
                (row) =>
                  explorationColumnId(row) === explorationColumnId(detailRow) &&
                  row.object_key === detailRow.object_key,
              );
              turnPage(Math.max(0, target));
              requestAnimationFrame(() => recordScroll.current?.querySelectorAll("tbody tr")[target % recordPageSize]?.scrollIntoView({ block: "center" }));
            }}
          >
            在原观察表中查看
          </button>}
        </Modal>
      )}
    </section>
  );
}
