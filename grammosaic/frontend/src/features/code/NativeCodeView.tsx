import { KeepMembers } from "../../shared/MemberLists";
import { compareCharts, useChartOverlap } from "./ChartOverlap";
import { labelWidth, labelLines, headingWidth } from "./chartLabels";
import type { ShowReference } from "../../shared/ResearchElement";
import { TraceButton } from "../evidence/EvidenceReader";
import { codeTarget } from "../evidence/codeLocator";
import { useFigureTable } from "./figureComparison";
import { SavedSampleDistribution, tableDistributionPath } from "../samples/SavedSampleDistribution";
import { formatNumber, formatNumericText } from "../../shared/formatNumber";
import { chartReading } from "./chartMeasure";
import { pinChartLegend, revealSelectedMark } from "./pinChartLegend";
import { CompositionChart, compositionComparison, compositionLayout, type BarChoice } from "./CompositionChart";
import "./composition-reading.css";
import { barContrast, FigureCaption, figureReading, pairedBarReading } from "./FigureCaption";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type PointerEvent, type ReactNode } from "react";
import {
  codeApi,
  type CodeRunSummary,
  type CodeArtifact,
  type NativeView,
  type ObjectSelection,
} from "../../shared/api/code";
import { CiteSelection, dragSelectedMark } from "../../shared/ResearchElement";
import { MarkChooser, type MarkChoice } from "./MarkChooser";
import { NativeChartEditor, type ChartSaved } from "./NativeChartEditor";
import { PosteriorDraws } from "./PosteriorDraws";
import { calculationTables, chartMemberTables, jointMemberTable, matchesMemberFocus, memberFocusLabel, memberReference, distributionGroups, memberScopes, memberTableLabel, relatedTables, sameTable, scopeNames, type TableExploration, type FigureReference } from "./chartMemberTables";
import { NativeSourceTable } from "./NativeSourceTable";
import { ReaderPlaceProvider, useReaderPlaces, useVisitTable } from "../../shared/readerPlace";
import { LanguageContributions } from "./LanguageContributions";
import { FigureTitle, FigureTools } from "./FigureTools";
import { ActionHint } from "../../shared/ActionHint";
import { Icon } from "../../shared/Icon";
import { categoryScale, plotColors } from "../../shared/scientificVisuals";

type PlotPoint = { x: number; y: number };
type PlotBox = { left: number; right: number; top: number; bottom: number };

// Keep the author's category and the numeric column intact. A spoken label or
// citation needs the same numerator and denominator only once.
function countSuffix(count: string | undefined, category: string, group: string) {
  if (!count || [category, group].some(text =>
    text.endsWith(`（${count}）`) || text.endsWith(`(${count})`)
  )) return "";
  return `（${count}）`;
}
type BrushGesture = {
  pointer: number;
  start: PlotPoint;
  clientX: number;
  clientY: number;
  extend: boolean;
  moved: boolean;
};

function plotBox(a: PlotPoint, b: PlotPoint): PlotBox {
  return {
    left: Math.min(a.x, b.x),
    right: Math.max(a.x, b.x),
    top: Math.min(a.y, b.y),
    bottom: Math.max(a.y, b.y),
  };
}

function axisDomain(values: number[], zeroBaseline = false): [number, number] {
  if (!values.length) return [0, 1];
  let low = values[0];
  let high = low;
  for (const value of values) {
    low = Math.min(low, value);
    high = Math.max(high, value);
  }
  if (zeroBaseline) {
    return [Math.min(0, low), low === 0 && high === 0 ? 1 : Math.max(0, high)];
  }
  const padding =
    low === high ? (Math.abs(low) || 1) * 0.05 : high * 0.05 - low * 0.05;
  return [
    Math.max(-Number.MAX_VALUE, low - Math.max(Number.MIN_VALUE, padding)),
    Math.min(Number.MAX_VALUE, high + Math.max(Number.MIN_VALUE, padding)),
  ];
}

function axisScale([low, high]: [number, number], start: number, end: number) {
  // Halve first only when the difference of two finite endpoints overflows.
  const divisor = Number.isFinite(high - low) ? 1 : 2;
  const base = low / divisor;
  return (value: number) =>
    start +
    ((value / divisor - base) / (high / divisor - base)) * (end - start);
}

function axisTicks([low, high]: [number, number], divisions = 4) {
  // Place guides on round units within the observed domain. Keep extreme
  // floating-point intervals drawable even when tick indices overflow.
  const raw = high / divisions - low / divisions;
  const unit = 10 ** Math.floor(Math.log10(raw));
  const steps = [1, 2, 2.5, 5, 10].map((value) => value * unit);
  const step = steps.reduce((best, value) =>
    Math.abs(value - raw) < Math.abs(best - raw) ? value : best);
  const first = Math.ceil(low / step - 1e-10);
  const last = Math.floor(high / step + 1e-10);
  const values = Number.isSafeInteger(first) && Number.isSafeInteger(last) && first <= last
    ? Array.from({ length: last - first + 1 }, (_, i) => (first + i) * step)
    : [...new Set(Array.from({ length: divisions + 1 }, (_, i) =>
        low * (1 - i / divisions) + high * (i / divisions)))];
  const labels = values.map(formatNumber);
  const ticks = [...new Set(labels)].map((label) => ({
    label,
    value:
      values[
        Math.floor((labels.indexOf(label) + labels.lastIndexOf(label)) / 2)
      ],
  }));
  return {
    ticks,
    span:
      ticks.length < values.length
        ? `坐标轴跨度 ${formatNumber(high - low)}`
        : null,
  };
}

function lineSegments(
  records: { x: number | null; y: number | null }[],
): { x: number; y: number }[][] {
  const segments: { x: number; y: number }[][] = [];
  let sortable: { x: number; y: number | null }[] = [];
  const append = () => {
    let segment: { x: number; y: number }[] = [];
    for (const { x, y } of sortable.sort((a, b) => a.x - b.x)) {
      if (y === null) {
        if (segment.length > 1) segments.push(segment);
        segment = [];
      } else {
        segment.push({ x, y });
      }
    }
    if (segment.length > 1) segments.push(segment);
    sortable = [];
  };
  // Known X positions break the sorted line. Missing X positions separate
  // the surrounding records in source order, since they cannot be sorted.
  for (const { x, y } of records) {
    if (x === null) append();
    else sortable.push({ x, y });
  }
  append();
  return segments;
}

export function NativeCodeView({
  run,
  artifact,
  navigation,
  figureToolbar,
  emphasizedIds,
  selectionIds,
  memberFocus,
  selectionRequest,
  linkedSelection,
  onObjects,
  onReference,
  onSelectReading,
  onSaved,
  relatedResults,
  draft,
  activeReader,
  showSelectionHint,
}: {
  onSaved?: ChartSaved;
  run: Pick<CodeRunSummary, "id" | "research_id">;
  artifact: Pick<CodeArtifact, "name" | "sha256">;
  draft?: NativeView;
  activeReader?: boolean;
  showSelectionHint?: boolean;
  navigation?: ReactNode;
  relatedResults?: ReactNode;
  figureToolbar?: HTMLElement | null;
  emphasizedIds?: readonly string[];
  selectionIds?: string[] | null;
  memberFocus?: FigureReference["member_focus"];
  selectionRequest?: object;
  linkedSelection?: ObjectSelection;
  onObjects?: (members: ObjectSelection[]) => void;
  onReference?: ShowReference;
  onSelectReading?: (position: FigureReference) => void;
}) {
  const [distribution, setDistribution] = useState<TableExploration & { key: string; initialGroup?: string }>();
  const distributionTrigger = useRef<HTMLButtonElement | SVGGElement>(null);
  const chartExploreButton = useRef<HTMLButtonElement>(null);
  type ScopeChoice = { table: string; scope: string };
  const [localMember, setMemberKey] = useState<string>();
  const [localScope, setScopeChoice] = useState<ScopeChoice>();
  const [pinChoice, setPinChoice] = useState<{ ids: string[]; member?: string; scope?: ScopeChoice }>();
  const [editing, setEditing] = useState(false);
  const [localTable, showTable] = useState({ open: false });
  const [showWeights,setShowWeights] = useState(false);
  const [barChoice, setBarChoice] = useState<BarChoice>({});
  const editButton = useRef<HTMLButtonElement>(null);
  const restoreEditFocus = useRef(false);
  const [storedValue, setValue] = useState<NativeView>();
  const value = draft ?? storedValue;
  const overlap = useChartOverlap(run.research_id, run.id, draft ? undefined : value);
  // Use the same row bindings for the interaction hint, keyboard affordances
  // and hit testing. A citation to a different table cannot select a bar.
  const selectionByRow = useMemo(() => {
    const rows = new Map<number, Set<string>>();
    if (!value || draft) return rows;
    const plot = value.chart.source;
    for (const selection of value.selections ?? []) {
      for (const source of selection.sources) {
        if ("upload" in source || (source.run_id ?? run.id) !== (plot.run_id ?? run.id) ||
            source.artifact_name !== plot.artifact_name) continue;
        for (const row of source.row_indices) {
          if (!rows.has(row)) rows.set(row, new Set());
          rows.get(row)!.add(selection.id);
        }
      }
    }
    return rows;
  }, [value, draft, run.id]);
  const canSelect = !!value?.row_indices.some(row => selectionByRow.has(row));
  const selectionLimit = draft || !value?.row_indices.length ? undefined
    : !canSelect ? "图形未关联到具体行，可查看原表。"
    : value.row_indices.some(row => !selectionByRow.has(row)) ? "仅关联到原表行的图形可选。" : undefined;
  const loadedArtifact = useRef<string | null>(null);
  const emphasis = new Set(emphasizedIds);
  const artifactKey = JSON.stringify([run.id, artifact.name, artifact.sha256]);
  const localPlaces = useReaderPlaces();
  const visitTable = useVisitTable();
  const journal = visitTable && !draft && (activeReader !== undefined || onSelectReading) ? localPlaces : undefined;
  const saved = journal?.figureTable;
  const panel = saved?.run === run.id && saved.file === artifact.name && saved.sha256 === artifact.sha256
    ? saved : undefined;
  const tableOpen = journal ? !!panel : localTable.open;
  const setTableOpen = (open: boolean) => {
    if (open === tableOpen) return;
    // Capture the departure before changing the mutable page cursor. A pinned
    // comparison has its own controls and never pushes a main-page visit.
    if (journal && visitTable) {
      if (open) {
        visitTable();
        journal.figureTable = { run: run.id, file: artifact.name, sha256: artifact.sha256 };
      } else {
        visitTable(false);
        delete journal.figureTable;
      }
    }
    showTable({ open });
  };
  const { paired: pairedTable, held, heldFocus, heldPlaces, fix } = useFigureTable(!!activeReader && tableOpen, run, artifact);
  // The pinned table and the live figure can refer to different subsets of
  // the same mark. Neither side's choices should silently replace the other.
  const heldChoice = pinChoice?.ids === held ? pinChoice : undefined;
  const memberKey = held ? heldChoice?.member : localMember;
  const scopeChoice = held ? heldChoice?.scope : localScope;
  const [error, setError] = useState("");
  const [selection, setSelection] = useState<{
    ids: string[];
    origin: "original" | "local";
  }>({ ids: selectionIds ?? [], origin: "original" });
  const selected = selection.ids;
  const basis = held ?? selected;
  const basisItems = useMemo(() => {
    const marks = new Map(value?.selections?.map(mark => [mark.id, mark]));
    return basis.flatMap(id => marks.get(id) ?? []);
  }, [value, basis]);
  const pairedReading = useMemo(() => value && pairedBarReading(value, run.id), [value, run.id]);
  const selectedMemberTables = useMemo(() => value
    ? chartMemberTables(basisItems, run.id, value, pairedReading?.emptyNumerators)
    : [], [basisItems, value, run.id, pairedReading]);
  const svg = useRef<SVGSVGElement>(null);
  const [legendPreview, setLegendPreview] = useState<string>();
  useEffect(() => setLegendPreview(undefined), [value, distribution, editing, tableOpen]);
  const [plotSize, setPlotSize] = useState<{width: number; available?: number}>({width: 800});
  useLayoutEffect(() => {
    if (!draft && !editing && !tableOpen && !distribution && !error && svg.current)
      return pinChartLegend(svg.current);
  }, [draft, editing, tableOpen, distribution, error, value, plotSize.width]);
  useEffect(() => {
    const element = svg.current;
    const view = element?.closest(".native-code-view");
    const reader = element?.closest(".code-runs-panel");
    const viewport = element?.closest(".code-artifact-viewport");
    const figure = pairedTable ? element?.closest("figure") : null;
    const caption = figure?.querySelector("figcaption");
    if (!element || typeof ResizeObserver === "undefined") return;
    const measure = () => {
      const width = Math.floor(element.clientWidth);
      if (!width) return;
      // Notes can take part of the reader. Only measure the inner viewport
      // when it scrolls independently, otherwise its height follows the SVG.
      const frame = viewport && getComputedStyle(viewport).overflowY === "auto" ? viewport : reader;
      // Subtract only what surrounds the SVG. Wrapped captions, tools and
      // titles change independently of the height of the plotting area.
      let available: number | undefined;
      if (figure) {
        // The grid fixes the height of the plot column. Its spare space
        // cannot be inferred by subtracting the SVG from the whole grid.
        const label = caption ? caption.getBoundingClientRect().height +
          parseFloat(getComputedStyle(caption).marginBottom) : 0;
        const surround = (element.parentElement?.getBoundingClientRect().height ?? 0)
          - element.getBoundingClientRect().height;
        available = Math.floor(figure.clientHeight - label - surround);
      } else if (frame && view) {
        const style = getComputedStyle(frame);
        const padding = (parseFloat(style.paddingTop) || 0) + (parseFloat(style.paddingBottom) || 0);
        const surrounding = view.getBoundingClientRect().height - element.getBoundingClientRect().height;
        available = Math.floor(frame.clientHeight - padding - surrounding);
      }
      setPlotSize(old => old.width === width && old.available === available ? old : {width, available});
    };
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    if (figure) observer.observe(figure);
    if (caption) observer.observe(caption);
    if (view) observer.observe(view);
    if (reader) observer.observe(reader);
    if (viewport) observer.observe(viewport);
    measure();
    return () => observer.disconnect();
  }, [value, distribution, editing, error, pairedTable]);
  const gesture = useRef<BrushGesture | null>(null);
  const ignoreClick = useRef(false);
  const [markChoice, setMarkChoice] = useState<MarkChoice>();
  const [brush, setBrush] = useState<(PlotBox & { extend: boolean }) | null>(null);
  const linkedMarks = useMemo(() => {
    const ids = new Set<string>();
    if (!linkedSelection) return ids;
    const keys = new Set(linkedSelection.keys);
    for (const mark of value?.selections ?? []) {
      if (mark.members?.some(m => m.visualization_id === linkedSelection.visualization_id &&
        m.keys.some(key => keys.has(key)))) ids.add(mark.id);
    }
    return ids;
  }, [linkedSelection, value]);
  useEffect(() => {
    if (draft) return;
    const controller = new AbortController();
    loadedArtifact.current = null;
    gesture.current = null;
    ignoreClick.current = false;
    setBrush(null);
    showTable({ open: false });
    setDistribution(undefined);
    setShowWeights(false);
    setMarkChoice(undefined);
    setBarChoice({});
    setPinChoice(undefined);
    setScopeChoice(undefined);
    setMemberKey(undefined);
    setValue(undefined);
    setError("");
    setSelection({ ids: selectionIds ?? [], origin: "original" });
    codeApi
      .view(run.research_id, run.id, artifact.name, controller.signal)
      .then((v) => {
        if (!controller.signal.aborted) {
          loadedArtifact.current = artifactKey;
          setValue(v);
        }
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [run.id, artifact.name, artifact.sha256]);
  const editOrigin = useRef<{ element: HTMLElement; top: number }[]>([]);
  useLayoutEffect(() => {
    if (!editing && restoreEditFocus.current) {
      restoreEditFocus.current = false;
      editButton.current?.focus({ preventScroll: true });
      for (const { element, top } of editOrigin.current) element.scrollTop = top;
      editOrigin.current = [];
    }
  }, [editing]);
  const originalIds = JSON.stringify([selectionIds ?? [], memberFocus]);
  const lastOriginal = useRef<string | null>(null);
  const lastRequest = useRef<object>(undefined);
  useLayoutEffect(() => {
    // Leaving a tab retires its navigation request. Only an incoming request
    // or an actual change of the cited IDs should replace a local selection.
    const requested = selectionRequest && selectionRequest !== lastRequest.current;
    lastRequest.current = selectionRequest;
    if (!requested && lastOriginal.current === originalIds) return;
    if (requested) {
      setDistribution(undefined);
      setBarChoice({});
      setMarkChoice(undefined);
      showTable({ open: false });
    }
    setScopeChoice(undefined);
    setMemberKey(undefined);
    lastOriginal.current = originalIds;
    setSelection({ ids: selectionIds ?? [], origin: "original" });
  }, [originalIds, selectionRequest]);
  const membersFor = (ids: string[]) => {
    const members = value?.selections?.flatMap((s) => s.members ?? []) ?? [];
    return [...new Set(members.map((m) => m.visualization_id))].map(
      (visualization_id) => ({
        visualization_id,
        keys: [
          ...new Set(
            value?.selections
              ?.filter((s) => ids.includes(s.id))
              .flatMap((s) => s.members ?? [])
              .filter((m) => m.visualization_id === visualization_id)
              .flatMap((m) => m.keys) ?? [],
          ),
        ],
      }),
    );
  };
  useEffect(() => {
    // A domain member can highlight an aggregate. Its other members are not
    // part of the domain selection unless the researcher selects the aggregate.
    if (
      value &&
      (selection.origin === "local" ||
        (selection.origin === "original" &&
          (!linkedSelection || selectionIds != null || selectionRequest)))
    )
      onObjects?.(membersFor(selected));
  }, [value, selection.origin, JSON.stringify(selected)]);
  const missingMark = basis.length !== basisItems.length;
  const marksAvailable = !missingMark;
  const members = marksAvailable ? selectedMemberTables : [];
  const joint = jointMemberTable(members, basis.length);
  const memberTables = joint ? [joint, ...members] : members;
  const previous = memberKey ? null : held ? heldFocus : selection.origin === "original" ? memberFocus : null;
  // A combined rate citation must be supported by every operand, even when
  // one bar happens to have exactly the rows named by the citation.
  const restoreTables = basis.length > 1 && previous && ["numerator", "denominator", "remainder"].includes(previous.role)
    ? (joint ? [joint] : []) : memberTables;
  const originalTable = previous ? restoreTables.find(table => matchesMemberFocus(table, previous)) : undefined;
  const missingMembers = !!previous && !originalTable;
  const invalid = missingMark || missingMembers;
  const canExploreSelection = marksAvailable && !missingMembers;
  const member = previous ? originalTable : memberTables.find(table => table.key === memberKey) ?? memberTables[0];
  // Keep the other marks highlighted so one can switch back to the union. A
  // single operand's reference, including a zero cell, belongs only to its mark.
  const operand = joint && member?.markId ? basisItems.find(mark => mark.id === member.markId) : undefined;
  const readingItems = operand ? [operand] : basisItems;
  const readingIds = operand ? [operand.id] : basis;
  const scopes = member ? memberScopes(member) : [];
  // Before the figure loads both tables are undefined. Only a matched table can restore a cited subset.
  const restored = originalTable && originalTable === member ? previous : null;
  // Navigation can carry the ordinary member list. Reuse its scope without
  // turning a cited intersection (with its own denominator) into a plain list.
  const restoredList = restored?.role === "records" && !restored.reference_rows
    ? scopes.find(s => (s.key === "all" || s.key.startsWith("group:")) &&
        s.rows.length === restored.row_indices.length && s.rows.every((row, i) => row === restored.row_indices[i]))
    : undefined;
  if (restored?.role === "excluded" && restored.row_indices.length !== member?.proportion?.excluded?.length) {
    scopes.unshift({key: "excluded:original", label: "所选记录（未纳入）", rows: restored.row_indices});
  } else if (restored?.role === "records" && !restoredList) scopes.unshift({
    key: "records", label: restored.reference_rows
      ? "所选记录（参照 " + restored.reference_rows.length + " 条）" : "所选记录",
    rows: restored.row_indices,
  });
  // A 100% cell has one row set but two possible roles. Keep an explicit
  // numerator citation even if the default view only offers the whole group.
  else if (restored && !restoredList && !scopes.some(s => s.key === restored.role))
    scopes.unshift({ key: restored.role, label: scopeNames[restored.role], rows: restored.row_indices });
  const scope = scopes.find(s => scopeChoice?.table === member?.key && s.key === scopeChoice?.scope)
    ?? restoredList ?? scopes.find(s => s.key === "excluded:original" || s.key === restored?.role) ?? scopes[0];
  const focusRole = scope?.key.startsWith("excluded") ? "excluded"
    : scope?.key === "numerator" || scope?.key === "remainder" || scope?.key === "denominator"
      ? scope.key : "records";
  const referenceFor = (ids: string[]): FigureReference => ({
    kind: "code", run_id: run.id, artifact_name: artifact.name, selection_ids: ids,
  });
  // A member focus names a file and row numbers. It cannot disambiguate two
  // different units or record-key columns in that same file on the same mark.
  const ambiguous = member && members.some(t => sameTable(t, member) &&
    t.identity !== member.identity && t.markId && readingIds.includes(t.markId));
  const role = ((readingIds.length > 1 && joint !== member) || !member?.proportion?.denominator?.length) &&
    focusRole !== "excluded" ? "records" : focusRole;
  const focused = ambiguous ? undefined : restored && scope.key === restored.role && restored.row_indices.length === scope.rows.length
    ? {...referenceFor(readingIds),member_focus:restored}
    : member && (scope.rows.length || role === "numerator")
    ? memberReference(referenceFor(readingIds), member, scope.rows, role)
    : undefined;
  const selectedReference = selected.length && !invalid
    ? (!held && focused) || referenceFor(selected) : null;
  const describeSelection = (caption: string) => {
    if (!selectedReference?.member_focus || !member) return caption;
    const { role, row_indices: rows, reference_rows: base } = selectedReference.member_focus;
    if (base && (role === "numerator" || role === "remainder")) {
      const fraction = `${role === "numerator" ? rows.length : base.length - rows.length}/${base.length}`;
      if (member.weights || readingIds.length > 1 ||
          (!caption.includes(`（${fraction}）`) && !caption.includes(`(${fraction})`)))
        return `${caption}，${memberFocusLabel(selectedReference.member_focus, readingIds.length > 1)}`;
      if (role === "numerator") return `${caption}，已选分子`;
    }
    return `${caption}，${scope.label} ${rows.length} 条记录`;
  };
  // A local gesture changes the saved reading. Loading, following a linked view
  // and restoring a cited position only publish the currently visible reference.
  const userSelected = useRef(false);
  useLayoutEffect(() => {
    if (!userSelected.current) return;
    userSelected.current = false;
    if (!onSelectReading || invalid || !value || held) return;
    const position = selectedReference ?? {
      kind: "code" as const, run_id: run.id, artifact_name: artifact.name, selection_ids: null,
    };
    // Echoing the same position through ViewState must not reset live filters.
    lastOriginal.current = JSON.stringify([position.selection_ids ?? [], position.member_focus]);
    onSelectReading(position);
  });
  const referenceKey = JSON.stringify([run.id, artifact.name, selectedReference]);
  let plottedCaption: string | undefined;
  useLayoutEffect(() => {
    const valid =
      loadedArtifact.current === artifactKey &&
      value &&
      !invalid;
    if (distribution?.key === artifactKey || (tableOpen && !invalid)) return;
    const ref = valid ? selectedReference ?? {
      kind: "code" as const, run_id: run.id, artifact_name: artifact.name,
      selection_ids: selected.length ? selected : null,
    } : null;
    const caption = activeReader && ref?.selection_ids?.length === 1 && plottedCaption;
    if (ref && caption) onReference?.(ref, { label: describeSelection(caption) });
    else onReference?.(ref);
  }, [referenceKey, value, distribution, tableOpen, activeReader, invalid]);
  const choose = (ids: string[]) => {
    userSelected.current = true;
    setScopeChoice(undefined);
    setMemberKey(undefined);
    setSelection({ ids, origin: "local" });
  };
  const returnToChart = () => {
    const target = svg.current?.querySelector<SVGElement>('[data-source-row][aria-pressed=true]') ?? svg.current;
    setTableOpen(false);
    requestAnimationFrame(() => {
      if (document.activeElement === document.body || target?.closest(".native-code-view")?.contains(document.activeElement))
        target?.focus({ preventScroll: true });
    });
  };
  const sourceOpen = useRef(false);
  useEffect(() => {
    const returned = sourceOpen.current && !tableOpen && !distribution;
    sourceOpen.current = tableOpen || !!distribution;
    if (!value || distribution || (tableOpen && !pairedTable) || !selection.ids.length ||
        (!returned && selection.origin !== "original") || !svg.current) return;
    const drawing = svg.current;
    const frame = requestAnimationFrame(() => revealSelectedMark(drawing));
    return () => cancelAnimationFrame(frame);
  }, [value, selection, tableOpen, pairedTable, distribution]);
  if (error) return <p role="alert">图形读取失败：{error}</p>;
  if (!value) return <p role="status">正在读取原生图形…</p>;
  const spatial = !draft && distribution?.key === artifactKey ? <SavedSampleDistribution
    title={value.title} origin={tableOpen ? "数表" : "图表"}
    path={tableDistributionPath(run.research_id, distribution.runId, distribution.name, distribution.glottocodeColumn, distribution.languageKeyColumn)}
    chartReference={distribution.chartReference} compare={distribution.compare}
    source={{researchId: run.research_id, runId: distribution.runId, name: distribution.name}}
    companion={distribution.companion}
    tableText={distribution.tableText}
    rows={distribution.rows} memberUnit={distribution.memberUnit} groups={distribution.groups} initialGroup={distribution.initialGroup} scopeLabel={distribution.label}
    onReference={onReference} back={() => {
      setDistribution(undefined);
      requestAnimationFrame(() => {
        (distributionTrigger.current ?? chartExploreButton.current ?? svg.current)?.focus({ preventScroll: true });
        distributionTrigger.current = null;
      });
    }} /> : null;
  const { chart, columns, rows } = value;
  const { title: measureTitle, read: readValue, mark: markValue, percentage: percentUnit } = chartReading(chart);
  const column = (name?: string | null) => (name ? columns.indexOf(name) : -1);
  const xi = column(chart.x),
    yi = column(chart.y),
    gi = column(chart.group);
  const lo = column(chart.lower),
    hi = column(chart.upper);
  const numeric = (cell: string | undefined) =>
    cell?.trim() && Number.isFinite(Number(cell)) ? Number(cell) : null;
  const bar = chart.kind === "bar";
  const categorical = chart.kind === "bar" || chart.kind === "point_interval";
  const categoryScatter = chart.kind === "scatter" && chart.x_scale === "category";
  const labels = chart.category_labels ?? {};
  const fractions = !draft && bar
    ? value.group_rates?.cells.map(cell => cell.count + "/" + cell.total)
    : undefined;
  const categoryLabel = (key: string) => {
    const label = Object.hasOwn(labels, key) ? labels[key] : key;
    // The readout column already gives the count for each bar.
    if (fractions) return label;
    const count = pairedReading?.counts.get(key);
    if (!count || label.endsWith(`（${count}）`) || label.endsWith(`(${count})`)) return label;
    return `${label}（${count}）`;
  };
  const pointKey = column(chart.point_key);
  const categories = categoryScatter
    ? (chart.category_order ?? [])
    : categorical
      ? [...new Set([...(chart.category_order ?? []), ...rows.map((r) => r[xi])])]
      : [];
  const centers = new Map(categories.map((key, index) => [key, index]));
  const groupFor = (row: string[]) => (gi < 0 ? "" : row[gi]);
  const records = rows.map((row, index) => {
    const center = centers.get(row[xi]);
    return {
      row,
      index,
      x: categoryScatter && center !== undefined
        ? center + (value.x_offsets?.[index] ?? 0)
        : categorical || categoryScatter ? null : numeric(row[xi]),
      y: numeric(row[yi]),
      lower: numeric(row[lo]),
      upper: numeric(row[hi]),
      group: groupFor(row),
    };
  });
  const points = records.filter(
    (p): p is (typeof records)[number] & { y: number } =>
      p.y !== null && (categorical || p.x !== null),
  );
  const groups = [
    ...new Set([...(chart.group_order ?? []), ...rows.map(groupFor)]),
  ];
  const byCategory = new Map(
    categories.map((category) => [category, [] as typeof points]),
  );
  for (const point of points) byCategory.get(point.row[xi])?.push(point);
  const groupOrder = new Map(groups.map((group, i) => [group, i]));
  const plottedGroups = new Set(points.map(point => point.group));
  const guide = !draft && chart.kind === "point_interval" ? value.interval_guide : undefined;
  const equality = guide?.equality;
  const plottedValues = points.flatMap((p) =>
      bar || p.lower === null || p.upper === null
        ? [p.y]
        : [p.y, p.lower, p.upper],
    );
  // Anchor a proportion to the full scale only when its meaning has been established.
  const barLimit = bar && (pairedReading || chart.measure?.unit === "percent")
    ? 100 : bar && chart.measure?.unit === "fraction" ? 1 : undefined;
  const yDomain: [number,number] = barLimit && plottedValues.every(v=>v >= 0 && v <= barLimit)
    ? [0,barLimit] : axisDomain(equality == null ? plottedValues : [...plottedValues,equality], bar);
  const xDomain: [number, number] = categoryScatter
    ? [-0.5, categories.length - 0.5]
    : categorical ? yDomain : axisDomain(points.map((p) => p.x!));
  const horizontalAxis = categoryScatter
    ? {
        ticks: categories.map((key, value) => ({
          value,
          label: categoryLabel(key),
        })),
        span: null,
      }
    : axisTicks(xDomain);
  const verticalAxis = categorical ? null : axisTicks(yDomain);
  let xTicks = horizontalAxis.ticks;
  if (barLimit && xDomain[1] === barLimit && xDomain[0] === 0)
    xTicks = [0,.25,.5,.75,1].map(part=>({value:part*barLimit,label:String(part*barLimit)}));
  const yTicks = verticalAxis?.ticks ?? [];
  const wide = categorical && plotSize.width >= 640;
  const groupSize = wide ? 15 : 14;
  const valueSize = wide ? 18 : 15;
  const tickSize = categorical ? 14 : 12;
  const groupLine = groupSize + 5;
  const groupWidth = (text: string) => labelWidth(text) * groupSize / 12;
  const longestXTick = categoryScatter
    ? 0
    : Math.ceil(tickSize * .6) * Math.max(...xTicks.map((tick) => tick.label.length));
  // Category names wrap into taller rows. Reserve space for the values even
  // when the original is read beside a dock or on a narrow screen.
  const categoryWidth = categorical
    ? categories.reduce((width, key) => Math.max(width, groupWidth(categoryLabel(key)) * 1.06),
        headingWidth(chart.x_label ?? chart.x))
    : 0;
  const left = categorical
    ? Math.max(112, Math.min(308, Math.round(plotSize.width * 0.41), Math.ceil(categoryWidth) + 36))
    : Math.max(
        80,
        8 + longestXTick / 2,
        16 + 7 * Math.max(...yTicks.map((tick) => tick.label.length)),
      );
  const rightMargin = categorical ? Math.min(52, Math.round(plotSize.width * 0.08)) : 52;
  // Leave long or unusually precise values in the tooltip if a readout
  // column would consume too much of the quantitative axis.
  const intervalNumbers = (i:number) => {
    const item = guide?.rows[i];
    return item ? item.estimate + "　" + item.endpoints : "";
  };
  const intervalWidth = guide ? points.reduce((w,p) =>
    Math.max(w, Math.ceil(labelWidth(intervalNumbers(p.index)) * 1.33) + 20),156) : 0;
  const valueWidth = bar ? points.reduce((width, p) =>
    Math.max(width, (wide ? 30 : 20) + Math.ceil(valueSize * .62) * markValue(p.y).length), 0) : intervalWidth;
  const fractionSize = wide ? 15 : 13;
  const fractionWidth = fractions?.reduce((w, text) =>
    Math.max(w, Math.ceil(text.length * fractionSize * .66) + 16), 0) ?? 0;
  // A report can reopen the very same bars in half a page. Keep the two
  // readings together, using a second line before sacrificing the scale.
  const space = plotSize.width - left;
  const stackedWidth = Math.max(valueWidth, fractionWidth);
  const showFractions = fractionWidth > 0 && space >= 90 + stackedWidth;
  const stackCounts = showFractions && space < 2 * (valueWidth + fractionWidth);
  const readoutWidth = stackCounts ? stackedWidth : valueWidth + (showFractions ? fractionWidth : 0);
  const showReadouts = showFractions || (readoutWidth > 0 &&
    space >= Math.max(140 + readoutWidth, (guide ? 2.15 : 3) * valueWidth));
  const right = plotSize.width - Math.max(rightMargin, 8 + longestXTick / 2, showReadouts ? readoutWidth : 0);
  // Keep an observation in its original category. Only the display wraps:
  // each strip uses the same vertical scale and the same category spacing.
  const slotWidth = categoryScatter
    ? Math.min(116, xTicks.reduce((w, tick) => Math.max(w, labelWidth(tick.label) + 16), 56))
    : 0;
  const capacity = categoryScatter ? Math.max(1, Math.floor((right - left) / slotWidth)) : 1;
  const panelCount = categoryScatter ? Math.max(1, Math.ceil(categories.length / capacity)) : 1;
  const wrapped = panelCount > 1;
  const slots = Math.max(1, Math.ceil(categories.length / panelCount));
  const x = axisScale(wrapped ? [-.5, slots - .5] : xDomain, left, right);
  if (longestXTick > (right - left) / 4) xTicks = axisTicks(xDomain, 2).ticks;
  const referenceValue = equality ?? 0;
  if ((bar || equality != null) && !xTicks.some((tick) => tick.value === referenceValue)) {
    const baseline = x(referenceValue);
    xTicks = [
      ...xTicks.filter(
        ({ value, label }) =>
          Math.abs(x(value) - baseline) > tickSize * .3 * label.length + 12,
      ),
      { value: referenceValue, label: String(referenceValue) },
    ].sort((a, b) => a.value - b.value);
  }
  const tickLines = xTicks.map(({label}) => categoryScatter
    ? labelLines(label, Math.max(10, (right - left) / slots - 12))
    : [label]);
  const headingLines = labelLines(
    categorical ? (chart.x_label ?? chart.x) : measureTitle,
    categorical ? left - 32 : right - left,
    categorical ? headingWidth : labelWidth,
  );
  if (verticalAxis?.span) headingLines.push(verticalAxis.span);
  const xLabelLines = labelLines(
    categorical ? measureTitle : (chart.x_label ?? chart.x),
    right - left,
    categorical ? headingWidth : labelWidth,
  );
  if (horizontalAxis.span) xLabelLines.push(horizontalAxis.span);
  const showLegend = gi >= 0 && (chart.show_legend ?? true);
  let legendX = 24;
  let legendHeight = 0;
  let legendRowHeight = 0;
  const legendItems = (showLegend ? groups : []).map((group) => {
    const lines = labelLines(chart.group_labels?.[group] ?? group, plotSize.width - 160);
    const width = 44 + Math.max(...lines.map(labelWidth));
    if (legendX > 24 && legendX + width > plotSize.width - 60) {
      legendHeight += legendRowHeight;
      legendRowHeight = 0;
      legendX = 24;
    }
    const item = { group, lines, x: legendX, y: legendHeight };
    legendX += width;
    legendRowHeight = Math.max(legendRowHeight, lines.length * 16 + 14);
    return item;
  });
  legendHeight += legendRowHeight;
  const headingY = 24 + (categorical ? legendHeight : 0);
  const top =
    headingY +
    (categorical
      ? Math.max(headingLines.length, xLabelLines.length) * 18 + 19
      : headingLines.length * 18 + 8);
  const tickDepth = (Math.max(1, ...tickLines.map(lines => lines.length)) - 1) * 16;
  const belowPlot = 46 + tickDepth + xLabelLines.length * 18 + 12 + (showLegend ? 22 + legendHeight : 0);
  const continuousHeight = wrapped ? 264 : plotSize.available === undefined ? 290 : Math.max(
    128, Math.min(560, Math.round(plotSize.width * 0.58), plotSize.available - top - belowPlot),
  );
  let bottom = categorical ? top : top + continuousHeight;
  const laneStep = guide ? (showReadouts ? 48 : 62) : stackCounts ? valueSize + fractionSize + 12 : 25;
  const categoryBlocks = categorical
    ? categories.map((category) => {
        const members = byCategory.get(category)!;
        members.sort(
          (a, b) => groupOrder.get(a.group)! - groupOrder.get(b.group)!,
        );
        const lines = labelLines(
          categoryLabel(category),
          left - 32,
          groupWidth,
        );
        const height = Math.max(lines.length * groupLine, members.length * laneStep, wide ? 34 : 26) + 12;
        const start = bottom;
        bottom += height;
        return {
          category,
          members,
          selectable: members.length > 1 ? members.filter(p => selectionByRow.has(value.row_indices[p.index])) : [],
          lines,
          start,
          height,
          center: start + height / 2,
        };
      })
    : [];
  const panelStep = continuousHeight + tickDepth + 60;
  const lastBottom = bottom + (panelCount - 1) * panelStep;
  const panels = Array.from({ length: panelCount }, (_, panel) => {
    const start = panel * slots;
    const items = wrapped ? xTicks.slice(start, start + slots) : xTicks;
    return {
      offset: panel * panelStep,
      edge: wrapped ? x(items.length - .5) : right,
      ticks: items.map(({ value }, i) => ({ value: value - start, lines: tickLines[start + i] })),
    };
  });
  const y = axisScale(yDomain, bottom, top);
  const stripFor = (point: (typeof points)[number]) =>
    wrapped ? Math.floor(centers.get(point.row[xi])! / slots) : 0;
  const ordinate = (point: (typeof points)[number], amount: number) =>
    y(amount) + panels[stripFor(point)].offset;
  const marks = categorical
    ? categoryBlocks.flatMap(({ members, center, height }) =>
        members.map((point, lane) => ({
          point,
          cx: x(point.y),
          cy: center + (lane - (members.length - 1) / 2) * laneStep - (guide ? 9 : 0),
          band: members.length === 1 ? height - 4 : laneStep - 1,
          hitStart: members.length === 1 ? 0 : left,
        })),
      )
    : points.map((point) => {
        const cx = x(point.x! - stripFor(point) * slots);
        const cy = ordinate(point, point.y);
        return { point, cx, cy, band: 0, hitStart: 0 };
      });
  const zeroReference =
    categorical && (bar || equality != null || (xDomain[0] <= 0 && xDomain[1] >= 0));
  const xLabelY = categorical
    ? headingY
    : lastBottom + 46 + tickDepth;
  const plotHeight = categorical
    ? bottom + 16
    : xLabelY + xLabelLines.length * 18 + 12;
  const legendY = categorical ? 22 : plotHeight + 18;
  const composition = !draft ? compositionLayout(value, plotSize.width, barChoice) : undefined;
  const compositionMode = composition ? (composition.group ? "aligned" : "full") : undefined;
  const caption = figureReading(value, compositionMode);
  const chartHeight = composition?.height ??
    (!categorical && showLegend ? legendY + legendHeight + 4 : plotHeight);
  const color = gi < 0
    ? () => plotColors.estimate
    : categoryScale(groups, chart.color_namespace, chart.group_keys);
  const selectedItems = (value.selections ?? []).filter((s) =>
    selected.includes(s.id),
  );
  const sourceRunId = chart.source.run_id ?? run.id;
  const contrast = barContrast(pairedReading, marks);
  const selectionLabels = new Map((value.selections ?? []).map(s => [s.id, s.label]));
  const pairComparison = composition
    ? compositionComparison(value, selectionByRow, selected) : undefined;
  const hiddenSelection = composition?.group && selected.some(id =>
    !composition.bands.some(band => selectionByRow.get(band.index)?.has(id)));
  const calculations = canExploreSelection ? calculationTables(readingItems, value.linked_rows) : [];
  const selectedSourceRowIndices = [...new Set(readingItems.flatMap((item) =>
    item.sources
      .filter((source) =>
        !("upload" in source) && (source.run_id ?? run.id) === sourceRunId && source.artifact_name === chart.source.artifact_name)
      .flatMap((source) => source.row_indices),
  ))].sort((a, b) => a - b);
  const compare = focusRole === "numerator" && member?.proportion?.denominator &&
    member.proportion.numerator?.length && readingIds.length === 1
    ? {numerator: member.proportion.numerator, denominator:member.proportion.denominator} : undefined;
  const groupsForScope = member && distributionGroups(member, scope.key);
  const canExplorePlot = canExploreSelection && !member && columns.includes("glottocode")
    && (!selected.length || selectedSourceRowIndices.length > 0);
  const plotGroupRows = new Map<string, number[]>();
  if (!selected.length && columns.includes("glottocode") && gi >= 0) {
    for (const point of points) {
      if (!plotGroupRows.has(point.group)) plotGroupRows.set(point.group, []);
      plotGroupRows.get(point.group)!.push(value.row_indices[point.index]);
    }
  }
  const namedPlotGroups = groups.filter(group => plotGroupRows.has(group));
  const spatialGroups = namedPlotGroups.length > 1 ? namedPlotGroups.map(group => ({
    label: chart.group_labels?.[group] ?? group, rows: plotGroupRows.get(group)!, color: color(group),
  })) : undefined;
  const openLegendGroup = (group: string, trigger: SVGGElement) => {
    distributionTrigger.current = trigger;
    setDistribution({
      key: artifactKey, runId: sourceRunId, name: chart.source.artifact_name,
      groups: spatialGroups, initialGroup: String(namedPlotGroups.indexOf(group)),
    });
  };
  const dimGroup = (group: string) =>
    legendPreview !== undefined && legendPreview !== group ? true : undefined;
  const generatedSelectionIds = new Set(value.generated_selection_ids);
  const markIds = (p: typeof points[number]) => [...(selectionByRow.get(value.row_indices[p.index]) ?? [])];
  const namesFor = (ids: string[]) => [...new Set(ids
    .filter(id => !generatedSelectionIds.has(id))
    .map(id => selectionLabels.get(id))
    .filter((label): label is string => !!label))];
  const markReading = (p: typeof points[number]) => {
    const category = categorical || categoryScatter ? categoryLabel(p.row[xi]) : formatNumericText(p.row[xi]);
    const group = gi < 0 ? "" : chart.group_labels?.[p.group] ?? p.group;
    const fraction = fractions?.[p.index];
    const names = categorical ? [] : namesFor(markIds(p));
    // The author may have named this point and described the observation.
    // The stable key remains on the mark and in its source record.
    if (categoryScatter && names.length) return {name: [...names, category, group].filter(Boolean).join("，")};
    const subject = pointKey >= 0 ? p.row[pointKey] : names.join("、");
    const measure = (guide?.rows[p.index]?.estimate ?? markValue(p.y)) +
      (percentUnit === "百分点" ? " 个百分点" : "") + countSuffix(fraction, category, group);
    return {name: [subject, category, group].filter(Boolean).join("，"), measure};
  };
  const markDescription = (p: typeof points[number]) => {
    const {name, measure} = markReading(p);
    return measure ? name + "　" + measure : name;
  };
  const selectFrom = (anchor: Element, title: string, candidates: typeof points, extend: boolean) => {
    if (candidates.length === 1) return toggleMarks(markIds(candidates[0]), extend);
    setMarkChoice({anchor, title, extend, rows: candidates.map(p => ({
      ids: markIds(p), row: value.row_indices[p.index], text: markDescription(p),
    }))});
  };
  const cited = !held && operand ? operand : selectedItems.length === 1 ? selectedItems[0] : undefined;
  const selectedPoints = cited && !composition
    ? points.filter(p => markIds(p).includes(cited.id)) : [];
  const selectedName = cited
    ? selectedPoints.length === 1 ? markDescription(selectedPoints[0])
      : cited.label + "（" + cited.unit + "）"
    : `已选 ${selectedItems.length} 个对象`;
  const selectedCaption = describeSelection(selectedName);
  const count = member?.proportion?.numerator && member.proportion.denominator?.length
    ? member.proportion.numerator.length + "/" + member.proportion.denominator.length : undefined;
  const reading = selectedPoints.length === 1 ? markReading(selectedPoints[0]) : undefined;
  const comparisonName = held ? member?.label : reading?.name || selectedName;
  const hasRecordKeys = !!(member?.languageKeyColumn || member?.societyKeyColumn);
  const cross = !draft && !editing ? compareCharts(overlap,
    focused && member && scope.rows.length && focusRole !== "excluded" ? {
      research: run.research_id, identity: member.identity, reference: focused, rows: scope.rows, hasRecordKeys,
      caption: "「" + (comparisonName || selectedName) + "」" +
        (scope.key === "records" && focused.member_focus?.reference_rows ? "原参照组" :
          scopes.length > 1 ? scope.label : ""),
      original: [reading?.name && reading.measure && "原图 " + reading.measure,
        count && !selectedName.includes(count) && "原行 " + count].filter(Boolean).join("，"),
    } : undefined) : undefined;
  if (!draft) plottedCaption = selectedName;
  const locate = (event: PointerEvent<SVGSVGElement>) => {
    const matrix = event.currentTarget.getScreenCTM?.();
    if (matrix && typeof DOMPoint !== "undefined") {
      const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse());
      return { x: point.x, y: point.y };
    }
    const rect = event.currentTarget.getBoundingClientRect();
    return {
      x: (event.clientX - rect.left) * plotSize.width / (rect.width || plotSize.width),
      y: (event.clientY - rect.top) * chartHeight / (rect.height || chartHeight),
    };
  };
  const startBrush = (event: PointerEvent<SVGSVGElement>) => {
    ignoreClick.current = false;
    if (event.button !== 0 || (event.target as Element).closest(".native-code-legend")) return;
    const extend = event.shiftKey || event.ctrlKey || event.metaKey;
    if (!extend && (event.target as Element).closest('[aria-pressed="true"]')) return;
    const start = locate(event);
    const limits = composition ?? { left, right, top, bottom: lastBottom };
    if (wrapped) {
      const strip = panels[Math.floor((start.y - top) / panelStep)];
      if (!strip || start.y > bottom + strip.offset || start.x > strip.edge) return;
    }
    if (start.x < limits.left || start.x > limits.right || start.y < limits.top || start.y > limits.bottom) return;
    gesture.current = {
      pointer: event.pointerId,
      start,
      clientX: event.clientX,
      clientY: event.clientY,
      extend,
      moved: false,
    };
  };
  const moveBrush = (event: PointerEvent<SVGSVGElement>) => {
    const current = gesture.current;
    if (!current || current.pointer !== event.pointerId) return;
    if (!current.moved) {
      if (Math.hypot(event.clientX - current.clientX, event.clientY - current.clientY) < 4) return;
      current.moved = true;
      event.currentTarget.setPointerCapture?.(event.pointerId);
    }
    setBrush({ ...plotBox(current.start, locate(event)), extend: current.extend });
  };
  const brushSelection = (bounds: PlotBox, extend: boolean) => {
    const ids = new Set(extend ? selected : []);
    if (composition) {
      for (const band of composition.bands) {
        if (band.left <= bounds.right && band.right >= bounds.left &&
            band.top <= bounds.bottom && band.bottom >= bounds.top)
          for (const id of selectionByRow.get(band.index) ?? []) ids.add(id);
      }
      return ids;
    }
    for (const { point, cx, cy } of marks) {
      const interval = point.lower !== null && point.upper !== null;
      const mark = bar
        ? plotBox({ x: x(0), y: cy - 6 }, { x: cx, y: cy + 6 })
        : interval && categorical
          ? plotBox({ x: x(point.lower!), y: cy - 4 }, { x: x(point.upper!), y: cy + 4 })
          : interval
            ? plotBox(
                { x: cx - 5, y: ordinate(point, point.lower!) },
                { x: cx + 5, y: ordinate(point, point.upper!) },
              )
            : { left: cx, right: cx, top: cy, bottom: cy };
      if (
        mark.right >= bounds.left && mark.left <= bounds.right &&
        mark.bottom >= bounds.top && mark.top <= bounds.bottom
      ) {
        for (const id of selectionByRow.get(value.row_indices[point.index]) ?? []) ids.add(id);
      }
    }
    return ids;
  };
  const visibleSelection = brush ? brushSelection(brush, brush.extend) : new Set(selected);
  const toggleMarks = (ids: string[], multi: boolean) => {
    // Re-activating a mark must not silently replace its chosen member scope.
    if (!multi && !invalid && ids.length === selected.length && ids.every(id => selected.includes(id))) return;
    choose(multi
      ? [...selected.filter(id => !ids.includes(id)), ...ids.filter(id => !selected.includes(id))]
      : ids);
  };
  // Only annotate a point if a single binding resolves to a single plotted
  // row. Never infer a sample size or an observation from the prose.
  const bound = value.selections?.filter(s => s.sources.some(source => source.sample_members));
  const annotated = selected.length ? selectedItems : emphasis.size
    ? value.selections?.filter(s => emphasis.has(s.id)) : bound;
  const named = !categorical && !categoryScatter && annotated?.length === 1 ? annotated[0] : undefined;
  const targets = named ? marks.filter(({point}) =>
    selectionByRow.get(value.row_indices[point.index])?.has(named.id)) : [];
  const target = targets.length === 1 ? targets[0] : undefined;
  const note = target && named && !brush ? (() => {
    const { cx, cy, point } = target;
    const subject = generatedSelectionIds.has(named.id) ? formatNumericText(named.label) : named.label;
    const text = `${subject}　${markValue(point.y)}`;
    const width = Math.ceil(labelWidth(text) * 1.12) + 22;
    if (width > right - left) return null;
    const positions = [width / 2, 22, width - 22].map(offset =>
      Math.max(left, Math.min(cx - offset, right - width)));
    const placement = [-53, 53, -86, 86].flatMap(offset =>
      positions.map(start => ({ start, center: cy + offset }))
    ).find(({ start, center }) => center - 16 > top && center + 16 < bottom &&
      !marks.some(p => Math.abs(p.cy - center) < 20 && p.cx >= start - 8 && p.cx <= start + width + 8));
    if (!placement) return null;
    const { start, center } = placement;
    return <g data-annotation="point" pointerEvents="none" aria-hidden="true">
      <line x1={cx} y1={cy} x2={cx} y2={center} stroke={plotColors.selection} strokeDasharray="3 3"/>
      <circle cx={cx} cy={cy} r="8" stroke={plotColors.selection} fill="none" strokeWidth="1.5"/>
      <rect x={start} y={center - 15} width={width} height="30" rx="5" fill={plotColors.surface} stroke={plotColors.selection}/>
      <text x={start + width / 2} y={center + 4} textAnchor="middle" fontSize="12" fontWeight="600">{text}</text>
    </g>;
  })() : null;
  const finishBrush = (event: PointerEvent<SVGSVGElement>) => {
    const current = gesture.current;
    if (!current || current.pointer !== event.pointerId) return;
    gesture.current = null;
    setBrush(null);
    if (!current.moved) return;
    ignoreClick.current = true;
    choose([...brushSelection(plotBox(current.start, locate(event)), current.extend)]);
  };
  const cancelBrush = () => {
    if (gesture.current?.moved) ignoreClick.current = true;
    gesture.current = null;
    setBrush(null);
  };
  const download = () => {
    if (!svg.current) return;
    const drawing = svg.current.cloneNode(true) as SVGSVGElement;
    // A standalone SVG has no surrounding HTML figcaption. Keep the text
    // visible there too, reserving enough space even for a long condition.
    const lines = caption ? caption.split(/\r?\n/).flatMap(line =>
      labelLines(line, plotSize.width - 12, headingWidth)) : [];
    lines.forEach((line, index) => {
      const note = document.createElementNS("http://www.w3.org/2000/svg", "text");
      note.setAttribute("x","4");
      note.setAttribute("y",String(chartHeight + 17 + index * 20));
      note.setAttribute("font-size","13");
      note.textContent = line;
      drawing.appendChild(note);
    });
    drawing.querySelector(".native-code-brush")?.remove();
    drawing.querySelector("[data-key-backdrop]")?.remove();
    drawing.querySelectorAll("[data-row-wash]").forEach(node => node.remove());
    drawing.querySelectorAll("[data-legend-muted]").forEach(node => node.removeAttribute("data-legend-muted"));
    // XMLSerializer writes the SVG namespace from the element itself.
    drawing.removeAttribute("xmlns");
    drawing.setAttribute("width", "800");
    const height = chartHeight + (lines.length ? 6 + lines.length * 20 : 0);
    drawing.setAttribute("viewBox", `0 0 ${plotSize.width} ${height}`);
    drawing.setAttribute("height", String(Math.round(height * 800 / plotSize.width)));
    drawing.style.width = "800px";
    drawing.style.background = plotColors.surface;
    const url = URL.createObjectURL(
      new Blob([new XMLSerializer().serializeToString(drawing)], {
        type: "image/svg+xml",
      }),
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = `${artifact.name}.svg`;
    a.click();
    URL.revokeObjectURL(url);
  };
  return (
    <>
    {spatial}
    <section hidden={!!spatial}
      className="native-code-view"
      data-paired={pairedTable || undefined}
      aria-label="原生研究图形"
      onKeyDown={(event) => {
        if (event.key !== "Escape" || editing || event.nativeEvent.isComposing || event.defaultPrevented ||
            (event.target as Element).closest("dialog")) return;
        if (tableOpen) {
          event.preventDefault();
          event.stopPropagation();
          returnToChart();
          return;
        }
        if (!selected.length && !gesture.current) return;
        // Dismiss the finding first, even when keyboard focus is on a selected mark.
        if (emphasis.size && !gesture.current) return;
        event.preventDefault();
        event.stopPropagation();
        cancelBrush();
        choose([]);
      }}
    >
      <header className="native-code-heading">
        <FigureTitle title={value.title} navigation={navigation} />
        {!draft && !spatial && <FigureTools slot={figureToolbar}>
          {!editing && !tableOpen && !!value.contribution_readings?.length &&
            (!selected.length || value.contribution_readings.some(g=>selectedSourceRowIndices.includes(g.plot_row))) &&
            <button onClick={()=>setShowWeights(true)}>语言贡献</button>}
          {!editing && !tableOpen && !member?.upload && (((member?.glottocodeColumn || member?.languageKeyColumn) && scope?.rows.length > 0) || canExplorePlot) && (
            <button ref={chartExploreButton} onClick={() => setDistribution(member ? {
              key: artifactKey, runId: member.runId, name: member.name,
              glottocodeColumn: member.glottocodeColumn ?? undefined, memberUnit: member.memberUnit ?? undefined,
              languageKeyColumn: member.languageKeyColumn ?? undefined, chartReference: focused, compare,
              rows: scope.rows, label: scope.key === "all" ? member.label : `${member.label}（${scope.label}）`,
              groups: groupsForScope,
              companion: scope.key === "all" || scopes.length === 1 ? member.companion : undefined,
            } : {
              key: artifactKey, runId: sourceRunId, name: chart.source.artifact_name,
              rows: selected.length ? selectedSourceRowIndices : undefined, groups: spatialGroups,
            })}>
              {member ? "探索选区分布" : selected.length ? "探索绘图记录分布" : "探索分布"}
            </button>
          )}
          {!editing && !tableOpen && relatedResults}
          {!editing && !tableOpen && !invalid && <TraceButton research={run.research_id} target={selectedReference
            ? codeTarget(selectedReference)
            : { kind:"code", id:run.id, artifact_name:artifact.name }} />}
          {value.group_rates?.partition && !editing && !tableOpen &&
            <button className="native-bar-mode" type="button" onClick={() => setBarChoice({raw: !barChoice.raw})}>
              {barChoice.raw ? "看组内构成" : "查看原图"}
            </button>}
          {onSaved && !editing && !tableOpen && (
            <button ref={editButton} type="button" className="native-code-edit" onClick={() => {
              restoreEditFocus.current = true;
              for (let node = svg.current?.parentElement; node; node = node.parentElement) {
                if (node.scrollTop) editOrigin.current.push({ element: node, top: node.scrollTop });
              }
              setEditing(true);
            }}>
              <Icon name="edit" size={16} />
              编辑图表
            </button>
          )}
          <button type="button" className={tableOpen ? "native-code-download" : "icon-button"} onClick={download}
            title="下载静态 SVG" aria-label="下载静态 SVG">
            <Icon name="download" size={16}/>{tableOpen && "下载图表"}
          </button>
        </FigureTools>}
      </header>
      {showWeights && !!value.contribution_readings?.length && <LanguageContributions
        view={value} research={run.research_id} selected={selectedSourceRowIndices}
        close={()=>setShowWeights(false)}/>}
      {editing && onSaved && (
        <NativeChartEditor
          researchId={run.research_id}
          runId={run.id}
          columns={columns}
          rows={rows}
          initialOffsets={value.x_offsets}
          initial={{
            title: value.title,
            description: value.description,
            chart: value.chart,
            key_comparisons: value.key_comparisons,
            comparison_refs: value.comparison_refs,
            selections: value.derived_selections ? [] :
              value.selections?.filter((item) => !generatedSelectionIds.has(item.id)).map(item => ({
                ...item,
                // member_links is the durable declaration. Resolve it again on the new chart.
                sources: item.sources.flatMap(source => {
                  if ("upload" in source || source.derived_from != null) return [];
                  const {derived_from, ...original} = source;
                  return [original];
                }),
              })),
            primary: value.primary,
            replaces: { run_id: run.id, artifact_name: artifact.name },
          }}
          onSaved={onSaved}
          close={() => setEditing(false)}
          renderPreview={(next) => <NativeChartPreview draft={next} />}
        />
      )}
      {!draft && !editing && <div className="native-code-source">
        <ReaderPlaceProvider value={heldPlaces ?? localPlaces}>
        <NativeSourceTable
          researchId={run.research_id}
          runId={sourceRunId}
          name={chart.source.artifact_name}
          rowIndices={selectedSourceRowIndices}
          plot={chart}
          overlap={cross?.reference}
          related={canExploreSelection ? [...relatedTables(readingItems, run.id, chart.source), ...calculations] : []}
          plotLabel={canExploreSelection && readingItems.length === 1 ? readingItems[0].label : undefined}
          fixedLabel={held && (readingItems.length === 1 ? readingItems[0].label : `${held.length} 个对象`)}
          onFix={fix && selectedReference && canExploreSelection ? () => fix(selectedReference) : undefined}
          unavailable={canExploreSelection && basis.length && !member
            ? calculations.length
              ? `数表可核对计算原行${calculations.length === 1 ? `（${calculations[0].rows.length} 条）` : ""}，图中未记录逐项成员。`
              : "可核对绘图原行，图中未记录逐项成员。"
            : undefined}
          plotGroups={spatialGroups}
          expanded={tableOpen}
          panel={heldPlaces ? undefined : panel}
          paired={pairedTable}
          onExpand={open => open ? setTableOpen(true) : returnToChart()}
          onExplore={(sample, trigger) => {
            distributionTrigger.current = trigger;
            setDistribution({ ...sample, key: artifactKey });
          }}
          onReference={spatial || invalid ? undefined : onReference}
          member={member && {...member, chartReference: focused, compare, groups: groupsForScope, key: JSON.stringify([member.key, scope.key]),
            rows: scope.rows, scopeLabel: scope.key === "all" ? undefined : scope.label,
            scopes, activeScope: scope.key, chooseScope: (next) => {
              const choice = {table: member.key, scope: next};
              if (held) setPinChoice({ids: held, member: memberKey, scope: choice});
              else {
                userSelected.current = true;
                setScopeChoice(choice);
              }
            }}}
        >
          {(invalid || selected.length > 0 || held) && (
            <div className="code-table-selection chart-object-tools">
              {invalid ? (
                <p role="alert">{missingMark ? "原选择包含未知对象，请清除后重新选择。"
                  : "无法核对这处引用的原始名单或参照范围。请清除选择后重新选取。"}</p>
              ) : selectedReference && !tableOpen ? (
                <CiteSelection researchId={run.research_id} reference={selectedReference}
                  summary={selectedName} selectionLabel={selectedCaption} />
              ) : null}
              {member && (memberTables.length > 1 ? (
                <label className="native-member-choice">查看成员
                  <select value={member.key} title={memberTableLabel(member, basisItems.length === 1, memberTables)} onChange={event => {
                    if (held) return setPinChoice({ids: held, member: event.target.value});
                    userSelected.current = true;
                    setScopeChoice(undefined);
                    setMemberKey(event.target.value);
                  }}>
                    {memberTables.map(table => (
                      <option key={table.key} value={table.key}>
                        {memberTableLabel(table, basisItems.length === 1, memberTables)}
                      </option>
                    ))}
                  </select>
                </label>
              ) : basisItems.length > 1 ? <span>可查成员来自{member.label}</span> : null)}
              {selected.length > 0 && (
                <button
                  className="icon-button"
                  title={tableOpen ? "清除图上选择并返回图表" : "清除选择"}
                  aria-label={tableOpen ? "清除图上选择并返回图表" : "清除选择"}
                  onClick={() => { returnToChart(); choose([]); }}
                >
                  <Icon name="close" />
                </button>
              )}
            </div>
          )}
          {!tableOpen && !selected.length && linkedMarks.size > 0 && <span className="native-code-hint">
            图中标出关联位置，点选后可核对原行。
          </span>}
          {!tableOpen && count && !selectedName.includes(count) && !member?.multipleBases && (
            <span className="native-code-hint">分子 / 完整分母　{count} 行</span>
          )}
          {!tableOpen && ambiguous && <span className="native-code-hint">
            这份表有多种成员定义。请打开名单，按原行引用。
          </span>}
          {!tableOpen && focused && scope.rows.length > 0 && hasRecordKeys && !cross?.reference && (
            <KeepMembers source={focused} count={scope.rows.length}/>
          )}
          {!tableOpen && cross?.tools}
          {!tableOpen && (member?.weights || member?.multipleBases) && (
            <div className="native-member-counts">
              <span>{member.multipleBases
                ? member.weights ? "名单按原表行计，同一种语言可能重复出现。" : "名单合并原表行，各组比例分别计算。"
                : "名单按原表行计。"}</span>
              {member.weights && (member.weights.length <= 2 && new Set(member.weights.map(w => w.label)).size === member.weights.length
                ? <div className="native-group-weights"><span>目标档权重 / 全组权重</span>{member.weights.map(w =>
                  <span key={w.label}>{w.label} <b>{formatNumber(w.positive)} / {formatNumber(w.total)}</b></span>)}</div>
                : <span>各组单独加权，切换到单组可查权重。</span>)}
            </div>
          )}
          {selectionLimit && !tableOpen && !selected.length && (
            <div className="native-code-hint"><p>{selectionLimit}</p></div>
          )}
          {!selectionLimit && canSelect && showSelectionHint && !tableOpen && !selected.length && !editing && (
            <div className="native-code-hint">
              <ActionHint name="图形">点选或框选图中对象，直接就此提问。</ActionHint>
            </div>
          )}
        </NativeSourceTable>
        </ReaderPlaceProvider>
      </div>}
      <figure className="native-code-figure" hidden={editing || (tableOpen && !pairedTable)}>
      <FigureCaption research={run.research_id} view={value} annotated={!!contrast} draft={!!draft} besideTable={pairedTable && !!pairedReading}
        selection={!held && canExploreSelection && selected.length ? {runId:run.id, rows:selectedSourceRowIndices} : undefined}
        showCalculation={pairedTable} composition={compositionMode} />
      <div className="native-code-chart" onMouseDownCapture={(event) => {
        // Keep pointer focus on the mark without letting the browser reveal
        // the entire focusable SVG. Keyboard navigation still scrolls normally.
        if (canSelect && event.button === 0) {
          const mark = (event.target as Element).closest<SVGElement>("[tabindex]");
          if (mark && svg.current?.contains(mark)) mark.focus({ preventScroll: true });
        }
        if (!event.shiftKey && !event.ctrlKey && !event.metaKey)
          dragSelectedMark(event, run.research_id, selectedReference, selectedCaption);
      }}>
        {/* Pin the measured height while a dock resizes. An intrinsic aspect
            ratio would briefly shrink the plot and clamp a long reader's scroll. */}
        <svg
          data-categorical={categorical || wrapped || undefined}
          ref={svg}
          xmlns="http://www.w3.org/2000/svg"
          width="100%"
          height={chartHeight}
          viewBox={`0 0 ${plotSize.width} ${chartHeight}`}
          role={draft ? "img" : "group"}
          tabIndex={canSelect ? 0 : undefined}
          aria-label={value.title}
          aria-description={selectionLimit ?? (canSelect ? "点选或框选图形对象，按 Shift 可多选，按 Esc 清除。选择后可就此提问，也可拖动所选对象加入讨论。" : undefined)}
          data-selectable={canSelect}
          onPointerDown={canSelect ? startBrush : undefined}
          onPointerMove={canSelect ? moveBrush : undefined}
          onPointerUp={canSelect ? finishBrush : undefined}
          onPointerCancel={canSelect ? cancelBrush : undefined}
          onLostPointerCapture={canSelect ? cancelBrush : undefined}
          onClickCapture={(event) => {
            if (!ignoreClick.current || event.detail === 0) return;
            ignoreClick.current = false;
            event.stopPropagation();
          }}
          onClick={draft ? undefined : (event) => {
            if (!event.shiftKey && !event.ctrlKey && !event.metaKey &&
              !(event.target as Element).closest("[data-source-row], .native-code-legend, [data-role=category]")) choose([]);
          }}
          fill={plotColors.text}
          fontFamily="var(--font-workbench, system-ui, sans-serif)"
          style={{ width: "100%" }}
        >
          <title>{value.title}</title>
          <desc>{[...new Set([caption, ...value.resolved_key_comparisons?.map(c => c.caption) ?? []])]
            .filter(Boolean).join(" ")}</desc>
          {composition ? <CompositionChart layout={composition} change={setBarChoice}
            selectLane={(ids)=>{
              choose(ids);
              if(!held){
                const tables=chartMemberTables(ids.flatMap(id=>value.selections?.find(m=>m.id===id)??[]),run.id,value);
                const entire=jointMemberTable(tables,ids.length);
                if(entire) setScopeChoice({table:entire.key,scope:"denominator"});
              }
            }}
            selections={selectionByRow} selected={visibleSelection} emphasis={new Set([...emphasis, ...overlap.highlights, ...linkedMarks])} toggle={toggleMarks}/> :
          <g data-chart-plot="">
            {categoryBlocks.map(
              ({ category, lines, start, height, center, selectable }) => (
                <g key={category}>
                  <path d={`M4 ${start + height}H${plotSize.width - 4}`}
                    stroke={plotColors.axis} strokeOpacity=".22" />
                  <text
                    x="6"
                    y={center - (lines.length - 1) * groupLine / 2 + 5}
                    fontSize={groupSize}
                    fill={plotColors.text}
                    data-role="category"
                    {...(selectable.length ? {
                      role: "button", tabIndex: 0, style: { cursor: "pointer" },
                      "aria-label": selectable.length === 1 ? "选择 " + markDescription(selectable[0]) : categoryLabel(category) + "，选择系列",
                      onClick: (event: React.MouseEvent<SVGTextElement>) =>
                        selectFrom(event.currentTarget, "选择系列", selectable, event.shiftKey || event.ctrlKey || event.metaKey),
                      onKeyDown: (event: React.KeyboardEvent<SVGTextElement>) => {
                        if (event.key !== "Enter" && event.key !== " ") return;
                        event.preventDefault();
                        selectFrom(event.currentTarget, "选择系列", selectable, event.shiftKey || event.ctrlKey || event.metaKey);
                      },
                    } : {})}
                  >
                    <title>{category}</title>
                    {lines.map((line, i) => (
                      <tspan key={i} x="6" dy={i ? groupLine : 0}>
                        {line}
                      </tspan>
                    ))}
                  </text>
                </g>
              ),
            )}
            {panels.map(({ offset, ticks, edge }, panel) => (
              <g key={panel} transform={offset ? `translate(0 ${offset})` : undefined}
                data-role={wrapped ? "category-panel" : undefined}>
                {wrapped && ticks.slice(1).map(({ value }) => (
                  <path key={value} d={`M${x(value - .5)} ${top}V${bottom}`}
                    stroke={plotColors.grid} strokeDasharray="3 4" />
                ))}
                {yTicks.map(({ value, label }) => (
                  <g key={value}>
                    <line
                      x1={left}
                      x2={edge}
                      y1={y(value)}
                      y2={y(value)}
                      stroke={plotColors.grid}
                    />
                    <text
                      x={left - 8}
                      y={y(value) + 4}
                      textAnchor="end"
                      fontSize="12"
                      fill={plotColors.muted}
                      data-role="y-tick"
                    >
                      {label}
                    </text>
                  </g>
                ))}
                {ticks.map(({ value, lines }) => (
                  <g key={value}>
                    {categorical && (
                      <line
                        x1={x(value)}
                        x2={x(value)}
                        y1={top}
                        y2={bottom}
                        stroke={plotColors.grid}
                      />
                    )}
                    <text
                      x={x(value)}
                      y={categorical ? top - 8 : bottom + 21}
                      textAnchor="middle"
                      fontSize={tickSize}
                      fill={plotColors.muted}
                      data-role="x-tick"
                    >
                      {lines.map((line, at) => (
                        <tspan key={at} x={x(value)} dy={at ? 16 : 0}>{line}</tspan>
                      ))}
                    </text>
                  </g>
                ))}
                <path
                  d={
                    categorical
                      ? `M${left} ${top}H${edge}`
                      : `M${left} ${top}V${bottom}H${edge}`
                  }
                  fill="none"
                  stroke={plotColors.axis}
                />
              </g>
            ))}
            {zeroReference && (
              <line
                x1={x(referenceValue)}
                x2={x(referenceValue)}
                y1={top}
                y2={bottom}
                stroke={plotColors.axis}
                strokeDasharray={bar ? undefined : "5 4"}
                data-role={referenceValue === 0 ? "zero-reference" : "equality-reference"}
              >
                <title>{equality == null ? "0" : "无差异 " + equality}</title>
              </line>
            )}
            {chart.kind === "line" &&
              groups.map((group) => (
                <g key={group} data-legend-muted={dimGroup(group)}>
                  {lineSegments(records.filter((p) => p.group === group)).map(
                    (segment, index) => (
                      <polyline
                        key={index}
                        fill="none"
                        stroke={color(group)}
                        strokeWidth="2"
                        points={segment
                          .map((p) => `${x(p.x)},${y(p.y)}`)
                          .join(" ")}
                      />
                    ),
                  )}
                </g>
              ))}
            {marks.map(({ point: p, cx, cy, band, hitStart }) => {
              const ids = markIds(p);
              const active = ids.some((id) => visibleSelection.has(id));
              const linked = ids.some(id => overlap.highlights.has(id) || linkedMarks.has(id));
              const emphasized = ids.some(id => emphasis.has(id));
              const fill = color(p.group);
              const category = categorical || categoryScatter ? categoryLabel(p.row[xi]) : p.row[xi];
              const group = gi < 0 ? "" : chart.group_labels?.[p.group] ?? p.group;
              const subjects = namesFor(ids);
              if (pointKey >= 0 && !subjects.length) subjects.push(p.row[pointKey]);
              const reading = guide?.rows[p.index];
              const fraction = fractions && fractions[p.index];
              const markName = `${categorical || categoryScatter ? category : formatNumericText(category)}${gi >= 0 ? "，" + group : ""}: ${reading?.estimate ?? markValue(p.y)}${percentUnit === "百分点" ? " 个百分点" : ""}` +
                countSuffix(fraction, category, group) +
                (reading && guide ? "，" + guide.interval + " " + reading.endpoints + (reading.population ? "，" + reading.population : "") : "");
              const tooltip = [
                ...subjects,
                `${chart.x_label || chart.x}：${categorical || categoryScatter ? category : formatNumericText(category)}`,
                `${measureTitle}：${readValue(p.y)}`,
                ...(group ? [group] : []),
                ...(lo >= 0 && hi >= 0 ? [`${chart.lower}–${chart.upper}：${formatNumericText(p.row[lo])}–${formatNumericText(p.row[hi])}`] : []),
              ].join("\n");
              const toggle = (multi: boolean) => toggleMarks(ids, multi);
              return (
                <g
                  key={p.index}
                  data-finding-emphasis={emphasized || undefined}
                  data-overlap={linked || undefined}
                  data-legend-muted={!active && !emphasized ? dimGroup(p.group) : undefined}
                  data-source-row={value.row_indices[p.index]}
                  data-object-key={pointKey < 0 ? undefined : p.row[pointKey]}
                  role={ids.length ? "button" : undefined}
                  tabIndex={ids.length ? 0 : undefined}
                  aria-label={categoryScatter && subjects.length ? `${subjects.join("、")}，${markName}` : markName}
                  aria-pressed={ids.length ? active : undefined}
                  onClick={
                    ids.length
                      ? (e) => {
                          const extend = e.shiftKey || e.ctrlKey || e.metaKey;
                          if (!categorical && e.detail) {
                            const cluster = marks.filter(mark => Math.hypot(cx - mark.cx, cy - mark.cy) < 6 &&
                              markIds(mark.point).length);
                            if (cluster.length > 1) {
                              selectFrom(e.currentTarget, "选择重合的点", cluster.map(mark => mark.point), extend);
                              return;
                            }
                          }
                          toggle(extend);
                        }
                      : undefined
                  }
                  onKeyDown={
                    ids.length
                      ? (e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            toggle(e.shiftKey || e.ctrlKey || e.metaKey);
                          }
                        }
                      : undefined
                  }
                  style={{ cursor: active ? "grab" : ids.length ? "pointer" : "default" }}
                >
                  <title>{tooltip}</title>
                  {reading && ids.length > 0 && (
                    <rect x={hitStart} y={cy-13} width={plotSize.width-hitStart}
                      height={laneStep-3} fill="transparent" data-role="estimate-hit-area" />
                  )}
                  {categorical && ids.length > 0 && (
                    <path data-row-wash="" pointerEvents="all" aria-hidden="true"
                      d={`M${hitStart} ${cy + (guide ? 9 : 0) - band / 2}H${plotSize.width}v${band}H${hitStart}Z`} />
                  )}
                  {(emphasized || linked) && (bar ? (
                    <rect x={Math.min(x(0), cx) - 3} y={cy - 9}
                      width={Math.abs(x(0) - cx) + 6} height="18"
                      fill="none" stroke={plotColors.selection} strokeWidth="2"
                      strokeDasharray="5 2" pointerEvents="none" />
                  ) : (
                    <circle cx={cx} cy={cy} r="11" fill="none" stroke={plotColors.selection}
                      strokeWidth="2" strokeDasharray="5 2" pointerEvents="none" />
                  ))}
                  {bar && active && (
                    <rect data-selection-outline="true"
                      x={Math.min(x(0), cx) - 2} y={cy - 8}
                      width={Math.abs(x(0) - cx) + 4} height="16"
                      fill="none" stroke={plotColors.selection} strokeWidth="1"
                      pointerEvents="none" />
                  )}
                  {bar && p.y === 0 ? (
                    <>
                      {ids.length > 0 && <rect x={cx - 6} y={cy - 8} width="12" height="16" fill="transparent" />}
                      <line x1={cx} x2={cx} y1={cy - 6} y2={cy + 6} stroke={fill} strokeWidth="2" />
                    </>
                  ) : bar ? (
                    <rect
                      x={Math.min(x(0), cx)}
                      y={cy - 6}
                      width={Math.abs(x(0) - cx)}
                      height="12"
                      fill={fill}
                      stroke="none"
                    />
                  ) : (
                    <>
                      {p.lower !== null && p.upper !== null && (
                        <path
                          d={
                            categorical
                              ? `M${x(p.lower)} ${cy}H${x(p.upper)}M${x(p.lower)} ${cy - 4}V${cy + 4}M${x(p.upper)} ${cy - 4}V${cy + 4}`
                              : `M${cx} ${ordinate(p, p.lower)}V${ordinate(p, p.upper)}M${cx - 5} ${ordinate(p, p.lower)}H${cx + 5}M${cx - 5} ${ordinate(p, p.upper)}H${cx + 5}`
                          }
                          fill="none"
                          stroke={fill}
                          strokeWidth="2"
                        />
                      )}
                      {active && (
                        <circle
                          cx={cx}
                          cy={cy}
                          r="8"
                          fill={plotColors.surface}
                          stroke={plotColors.selection}
                          strokeWidth="1.5"
                        />
                      )}
                      <circle
                        cx={cx}
                        cy={cy}
                        r="5"
                        fill={fill}
                        stroke={plotColors.surface}
                        strokeWidth="1"
                      />
                    </>
                  )}
                  {reading && (
                    <g pointerEvents="none" aria-hidden="true" fontVariant="tabular-nums">
                      <text data-role="interval-reading" fontSize={14} x={showReadouts ? plotSize.width-9 : left}
                        textAnchor={showReadouts ? "end" : "start"} y={cy + (showReadouts ? 5 : 20)}>
                        <tspan fontWeight={650}>{reading.estimate}</tspan>　{reading.endpoints}
                      </text>
                      {reading.population && <text x={left} y={cy + (showReadouts ? 22 : 37)}
                        data-role="interval-population" fontSize={13} fill={plotColors.muted}
                        stroke={plotColors.surface} strokeWidth="4" paintOrder="stroke">{reading.population}</text>}
                    </g>
                  )}
                  {showFractions && fraction &&
                    <text data-role="group-count" fontSize={fractionSize} textAnchor="end" aria-hidden="true"
                      x={plotSize.width - (stackCounts ? 8 : valueWidth)}
                      y={cy + (stackCounts ? fractionSize + 1 : 5)} fill={plotColors.muted}>
                      {fraction}
                    </text>}
                  {bar && showReadouts && (
                    <text
                      data-role="bar-value"
                      x={plotSize.width - 8}
                      y={cy + (stackCounts ? -3 : valueSize / 3)}
                      textAnchor="end"
                      fontSize={valueSize}
                      fontVariant="tabular-nums"
                      aria-hidden="true"
                    >{markValue(p.y)}</text>
                  )}
                </g>
              );
            })}
            {contrast}
            {guide && showReadouts && (
              <text x={plotSize.width-9} y={top-10} textAnchor="end" fontSize={13} fill={plotColors.muted}>
                估计值　{guide.interval}
              </text>
            )}
            <text
              x={(left + right) / 2}
              y={xLabelY}
              textAnchor="middle"
              fontSize="14"
              fontWeight="600"
              data-role="x-axis"
            >
              {xLabelLines.map((line, index) => (
                <tspan key={index} x={(left + right) / 2} dy={index ? 18 : 0}>
                  {line}
                </tspan>
              ))}
            </text>
            <text
              x={categorical ? 6 : left}
              y={headingY}
              fontSize="14"
              fontWeight="600"
              data-role={categorical ? "category-axis" : "y-axis"}
            >
              {headingLines.map((line, index) => (
                <tspan
                  key={index}
                  x={categorical ? 6 : left}
                  dy={index ? 18 : 0}
                >
                  {line}
                </tspan>
              ))}
            </text>
          </g>}
          {showLegend && !composition && (
            <g className="native-code-legend" role="group" aria-label="图例" data-height={legendHeight + 6}>
              {categorical && <rect data-key-backdrop="" y="-1" width="100%" height={legendHeight + 7}
                display="none" fill={plotColors.surface} />}
              {legendItems.map(({ group, lines, x: lx, y: ly }) => (
                <g key={group} transform={`translate(${lx},${legendY + ly})`}
                  {...(!draft && groups.length > 1 && plottedGroups.has(group) ? {
                    role: "group", tabIndex: 0, "aria-label": lines.join(""),
                    onPointerEnter: () => setLegendPreview(group),
                    onPointerLeave: () => setLegendPreview(undefined),
                    onFocus: () => setLegendPreview(group),
                    onBlur: () => setLegendPreview(undefined),
                  } : {})}
                  {...(!draft && spatialGroups && plotGroupRows.has(group) ? {
                    role: "button", tabIndex: 0, style: {cursor: "pointer"},
                    "aria-label": `查看${lines.join("")}的地理与谱系分布`,
                    onClick: (event: React.MouseEvent<SVGGElement>) => {
                      event.stopPropagation();
                      openLegendGroup(group, event.currentTarget);
                    },
                    onKeyDown: (event: React.KeyboardEvent<SVGGElement>) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        openLegendGroup(group, event.currentTarget);
                      }
                    },
                  } : {})}>
                  {!draft && spatialGroups && plotGroupRows.has(group) && <title>查看这组的地理与谱系分布</title>}
                  {chart.kind === "bar" ? (
                    <rect
                      x="4"
                      y="-9"
                      width="10"
                      height="8"
                      fill={color(group)}
                    />
                  ) : (
                    <>
                      {(chart.kind === "line" ||
                        chart.kind === "point_interval") && (
                        <path
                          d={
                            chart.kind === "line"
                              ? "M0 -5H18"
                              : "M1 -9V-1M1 -5H17M17 -9V-1"
                          }
                          stroke={color(group)}
                          strokeWidth="1.5"
                          fill="none"
                        />
                      )}
                      <circle cx="9" cy="-5" r="3.5" fill={color(group)} />
                    </>
                  )}
                  <text x="26" y="0" fill={plotColors.text} fontSize="12">
                    {lines.map((line, index) => (
                      <tspan key={index} x="26" dy={index ? 16 : 0}>
                        {line}
                      </tspan>
                    ))}
                  </text>
                </g>
              ))}
            </g>
          )}
          {note}
          {brush && (
            <rect
              className="native-code-brush"
              x={brush.left}
              y={brush.top}
              width={brush.right - brush.left}
              height={brush.bottom - brush.top}
              fill={plotColors.selection}
              fillOpacity="0.12"
              stroke={plotColors.selection}
              pointerEvents="none"
              aria-hidden="true"
            />
          )}
        </svg>
        {markChoice && <MarkChooser choice={markChoice} close={() => setMarkChoice(undefined)} select={toggleMarks} />}
      </div>
      {(pairComparison || hiddenSelection) && (
        <div className="composition-comparison" role="status">
          {pairComparison && <span>{pairComparison}</span>}
          {hiddenSelection && <button type="button" onClick={() => setBarChoice({})}>有选择在其他类别中，查看全部</button>}
        </div>
      )}
      {guide && <div className="interval-summary">
        <span>点为{guide.statistic}，线为{guide.interval}{equality != null && "，虚线 " + equality + " 表示无差异"}。</span>
        {chart.measure?.scope && <span>{chart.measure.scope}</span>}
        {selected.length > 0 && points.filter(p => [...(selectionByRow.get(value.row_indices[p.index]) ?? [])].some(id => selected.includes(id))).map(p =>
          <div key={p.index}><details><summary>{categoryLabel(p.row[xi])}
            {chart.group && "，" + (chart.group_labels?.[p.group] ?? p.group)}，查看原始精度</summary>
            <span>{guide.statistic} {p.row[yi]}，{guide.interval} {p.row[lo]} 至 {p.row[hi]}</span>
          </details>
          {chart.measure?.posterior_draws?.filter(series=>series.row_index===value.row_indices[p.index]).map(series=>
            <PosteriorDraws key={JSON.stringify([artifactKey,series])} source={series} measure={chart.measure!}
              research={run.research_id} figure={referenceFor([...(selectionByRow.get(value.row_indices[p.index])??[])].filter(id=>selected.includes(id)))}/>)}
          </div>)}
      </div>}
      </figure>
    </section>
    </>
  );
}

export function NativeChartPreview({ draft }: { draft: NativeView }) {
  return (
    <NativeCodeView
      draft={draft}
      run={{ id: "", research_id: "" }}
      artifact={{ name: "", sha256: "" }}
    />
  );
}
