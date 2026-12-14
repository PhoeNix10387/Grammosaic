import { TraceButton } from "../evidence/EvidenceReader";
import { SavedSampleDistribution, tableDistributionPath } from "../samples/SavedSampleDistribution";
import { formatNumber, formatNumericText } from "../../shared/formatNumber";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import { useEffect, useMemo, useRef, useState, type PointerEvent, type ReactNode } from "react";
import {
  codeApi,
  type CodeRunSummary,
  type CodeArtifact,
  type NativeView,
  type ObjectSelection,
} from "../../shared/api/code";
import { askAboutSelection, dragSelectedMark, ResearchElement, requestResearchAttachment } from "../../shared/ResearchElement";
import { NativeChartEditor } from "./NativeChartEditor";
import { chartMemberTables, memberScopes, type TableExploration } from "./chartMemberTables";
import { NativeSourceTable } from "./NativeSourceTable";
import { FigureTitle, FigureTools } from "./FigureTools";
import { Icon } from "../../shared/Icon";
import { categoryColor, plotColors } from "../../shared/scientificVisuals";

type PlotPoint = { x: number; y: number };
type PlotBox = { left: number; right: number; top: number; bottom: number };
type BrushGesture = {
  pointer: number;
  start: PlotPoint;
  clientX: number;
  clientY: number;
  extend: boolean;
  moved: boolean;
};
const selectionHintKey = "grammosaic.native-chart-selection-hint";
let selectionHintSeen = false;

function plotBox(a: PlotPoint, b: PlotPoint): PlotBox {
  return {
    left: Math.min(a.x, b.x),
    right: Math.max(a.x, b.x),
    top: Math.min(a.y, b.y),
    bottom: Math.max(a.y, b.y),
  };
}

const labelWidth = (text: string) =>
    [...text].reduce(
      (sum, c) =>
        sum + (/\s/u.test(c) ? 3.5 : c.charCodeAt(0) > 255 ? 12 : 6.5),
      0,
    );

// The two bold, 14px categorical headings share a row above 12px tick labels.
const headingWidth = (text: string) => [...text].reduce(
  (sum, c) => sum + (/\s/u.test(c) ? 5 : c.charCodeAt(0) > 255 ? 14 : 11), 0,
);

// Keep short units and words together, wrapping long words/CJK by character.
function labelLines(text: string, width: number, measure = labelWidth): string[] {
  const lines: string[] = [];
  let line = "",
    used = 0;
  for (const token of text.match(
    /[（(][^（）()\n]{1,10}[）)]|[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)*|\s+|./gu,
  ) ?? []) {
    for (const part of measure(token) > width ? [...token] : [token]) {
      const length = measure(part);
      if (line && used + length > width) {
        lines.push(line.trimEnd());
        line = "";
        used = 0;
      }
      if (!line && !part.trim()) continue;
      line += part;
      used += length;
    }
  }
  if (line) lines.push(line.trimEnd());
  return lines.length ? lines : [""];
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
  selectionRequest,
  linkedSelection,
  onObjects,
  onReference,
  onSaved,
  draft,
  showSelectionHint,
}: {
  onSaved?: (artifact: CodeArtifact) => Promise<void> | void;
  run: Pick<CodeRunSummary, "id" | "research_id">;
  artifact: Pick<CodeArtifact, "name" | "sha256">;
  draft?: NativeView;
  showSelectionHint?: boolean;
  navigation?: ReactNode;
  figureToolbar?: HTMLElement | null;
  emphasizedIds?: readonly string[];
  selectionIds?: string[] | null;
  selectionRequest?: object;
  linkedSelection?: ObjectSelection;
  onObjects?: (members: ObjectSelection[]) => void;
  onReference?: (reference: ResearchObjectReference | null) => void;
}) {
  const [distribution, setDistribution] = useState<TableExploration & { key: string; initialGroup?: string }>();
  const distributionTrigger = useRef<HTMLButtonElement | SVGGElement>(null);
  const chartExploreButton = useRef<HTMLButtonElement>(null);
  const [memberKey, setMemberKey] = useState<string>();
  const [scopeChoice, setScopeChoice] = useState<{table: string; scope: string}>();
  const [editing, setEditing] = useState(false);
  const [tableOpen, setTableOpen] = useState(false);
  const editButton = useRef<HTMLButtonElement>(null);
  const restoreEditFocus = useRef(false);
  const [storedValue, setValue] = useState<NativeView>();
  const value = draft ?? storedValue;
  const [hint, setHint] = useState(false);
  const loadedArtifact = useRef<string | null>(null);
  const emphasis = new Set(emphasizedIds);
  const artifactKey = JSON.stringify([run.id, artifact.name, artifact.sha256]);
  const [error, setError] = useState("");
  const [selection, setSelection] = useState<{
    ids: string[];
    origin: "original" | "linked" | "local";
  }>({ ids: selectionIds ?? [], origin: "original" });
  const selected = selection.ids;
  const selectedMemberTables = useMemo(() => value
    ? chartMemberTables((value.selections ?? []).filter(mark => selected.includes(mark.id)), run.id, value)
    : [], [selected, value, run.id]);
  const svg = useRef<SVGSVGElement>(null);
  const [legendPreview, setLegendPreview] = useState<string>();
  useEffect(() => setLegendPreview(undefined), [value, distribution, editing, tableOpen]);
  const [plotSize, setPlotSize] = useState<{width: number; available?: number}>({width: 800});
  useEffect(() => {
    const element = svg.current;
    const view = element?.closest(".native-code-view");
    const reader = element?.closest(".code-runs-panel");
    const viewport = element?.closest(".code-artifact-viewport");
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
      if (frame && view) {
        const style = getComputedStyle(frame);
        const padding = (parseFloat(style.paddingTop) || 0) + (parseFloat(style.paddingBottom) || 0);
        const surrounding = view.getBoundingClientRect().height - element.getBoundingClientRect().height;
        available = Math.floor(frame.clientHeight - padding - surrounding);
      }
      setPlotSize(old => old.width === width && old.available === available ? old : {width, available});
    };
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    if (view) observer.observe(view);
    if (reader) observer.observe(reader);
    if (viewport) observer.observe(viewport);
    measure();
    return () => observer.disconnect();
  }, [value, distribution, editing, error]);
  const gesture = useRef<BrushGesture | null>(null);
  const ignoreClick = useRef(false);
  const [brush, setBrush] = useState<(PlotBox & { extend: boolean }) | null>(null);
  const appliedObjects = useRef<ObjectSelection>(undefined);
  useEffect(() => {
    if (draft) return;
    const controller = new AbortController();
    loadedArtifact.current = null;
    gesture.current = null;
    ignoreClick.current = false;
    setBrush(null);
    setTableOpen(false);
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
  useEffect(() => {
    if (!editing && restoreEditFocus.current) {
      restoreEditFocus.current = false;
      editButton.current?.focus();
    }
  }, [editing]);
  useEffect(() => {
    if (!showSelectionHint || !storedValue?.selections?.length || selectionHintSeen
      || selected.length || tableOpen || editing) return;
    selectionHintSeen = true;
    try {
      if (localStorage.getItem(selectionHintKey)) return;
      localStorage.setItem(selectionHintKey, "seen");
    } catch {
      // The in-memory flag also covers browsers that disable local storage.
    }
    setHint(true);
  }, [showSelectionHint, storedValue, selected.length, tableOpen, editing]);
  const originalIds = JSON.stringify(selectionIds ?? []);
  const lastOriginal = useRef<string | null>(null);
  useEffect(() => {
    // Leaving a tab retires its navigation request. Only an incoming request
    // or an actual change of the cited IDs should replace a local selection.
    if (!selectionRequest && lastOriginal.current === originalIds) return;
    lastOriginal.current = originalIds;
    setSelection({ ids: selectionIds ?? [], origin: "original" });
    appliedObjects.current =
      selectionIds != null || selectionRequest ? linkedSelection : undefined;
  }, [originalIds, selectionRequest]);
  useEffect(() => {
    if (
      !linkedSelection ||
      !value ||
      appliedObjects.current === linkedSelection
    )
      return;
    appliedObjects.current = linkedSelection;
    setSelection({
      origin: "linked",
      ids: (value.selections ?? [])
        .filter((s) =>
          s.members?.some(
            (m) =>
              m.visualization_id === linkedSelection.visualization_id &&
              m.keys.some((k) => linkedSelection.keys.includes(k)),
          ),
        )
        .map((s) => s.id),
    });
  }, [linkedSelection, value]);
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
  const referenceKey = JSON.stringify([run.id, artifact.name, selected]);
  useEffect(() => {
    const valid =
      loadedArtifact.current === artifactKey &&
      value &&
      selected.every((id) => value.selections?.some((item) => item.id === id));
    if (distribution?.key === artifactKey || tableOpen) return;
    onReference?.(
      valid
        ? {
            kind: "code",
            run_id: run.id,
            artifact_name: artifact.name,
            selection_ids: selected.length ? selected : null,
          }
        : null,
    );
  }, [referenceKey, value, distribution, tableOpen]);
  const choose = (ids: string[]) => {
    setHint(false);
    setSelection({ ids, origin: "local" });
  };
  if (error) return <p role="alert">图形读取失败：{error}</p>;
  if (!value) return <p role="status">正在读取原生图形…</p>;
  const spatial = !draft && distribution?.key === artifactKey ? <SavedSampleDistribution
    title={value.title} origin={tableOpen ? "数表" : "图表"}
    path={tableDistributionPath(run.research_id, distribution.runId, distribution.name, distribution.glottocodeColumn)}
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
  const categoryLabel = (key: string) => Object.hasOwn(labels, key) ? labels[key] : key;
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
  const yDomain = axisDomain(
    points.flatMap((p) =>
      bar || p.lower === null || p.upper === null
        ? [p.y]
        : [p.y, p.lower, p.upper],
    ),
    bar,
  );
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
  const yTicks = verticalAxis?.ticks ?? [];
  const longestXTick = categoryScatter
    ? 0
    : 7 * Math.max(...xTicks.map((tick) => tick.label.length));
  // Category names wrap into taller rows. Reserve space for the values even
  // when the original is read beside a dock or on a narrow screen.
  const categoryWidth = categorical
    ? categories.reduce((width, key) => Math.max(width, labelWidth(categoryLabel(key)) * 1.12),
        headingWidth(chart.x_label ?? chart.x))
    : 0;
  const left = categorical
    ? Math.max(112, Math.min(252, Math.round(plotSize.width * 0.41), Math.ceil(categoryWidth) + 36))
    : Math.max(
        80,
        8 + longestXTick / 2,
        16 + 7 * Math.max(...yTicks.map((tick) => tick.label.length)),
      );
  const rightMargin = categorical ? Math.min(52, Math.round(plotSize.width * 0.08)) : 52;
  // Leave long or unusually precise values in the tooltip if a readout
  // column would consume too much of the quantitative axis.
  const readoutWidth = bar ? points.reduce((width, p) =>
    Math.max(width, 36 + 8 * formatNumber(p.y).length), 0) : 0;
  const showReadouts = readoutWidth > 0 && readoutWidth <= (plotSize.width - left) / 4;
  const right = plotSize.width - Math.max(rightMargin, 8 + longestXTick / 2, showReadouts ? readoutWidth : 0);
  const x = axisScale(xDomain, left, right);
  if (longestXTick > (right - left) / 4) xTicks = axisTicks(xDomain, 2).ticks;
  if (bar && !xTicks.some((tick) => tick.value === 0)) {
    const baseline = x(0);
    xTicks = [
      ...xTicks.filter(
        ({ value, label }) =>
          Math.abs(x(value) - baseline) > (7 * label.length) / 2 + 12,
      ),
      { value: 0, label: "0" },
    ].sort((a, b) => a.value - b.value);
  }
  const tickLines = xTicks.map(({label}) => categoryScatter
    ? labelLines(label, Math.max(10, (right - left) / categories.length - 4))
    : [label]);
  const headingLines = labelLines(
    categorical ? (chart.x_label ?? chart.x) : (chart.y_label ?? chart.y),
    categorical ? left - 32 : right - left,
    categorical ? headingWidth : labelWidth,
  );
  if (verticalAxis?.span) headingLines.push(verticalAxis.span);
  const xLabelLines = labelLines(
    categorical ? (chart.y_label ?? chart.y) : (chart.x_label ?? chart.x),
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
      ? Math.max(headingLines.length, xLabelLines.length) * 18 + 14
      : headingLines.length * 18 + 8);
  const tickDepth = (Math.max(1, ...tickLines.map(lines => lines.length)) - 1) * 16;
  const belowPlot = 46 + tickDepth + xLabelLines.length * 18 + 12 + (showLegend ? 22 + legendHeight : 0);
  const continuousHeight = plotSize.available === undefined ? 290 : Math.max(
    128, Math.min(560, Math.round(plotSize.width * 0.58), plotSize.available - top - belowPlot),
  );
  let bottom = categorical ? top : top + continuousHeight;
  const categoryBlocks = categorical
    ? categories.map((category) => {
        const members = byCategory.get(category)!;
        members.sort(
          (a, b) => groupOrder.get(a.group)! - groupOrder.get(b.group)!,
        );
        const lines = labelLines(
          categoryLabel(category),
          left - 32,
        );
        const height = Math.max(lines.length * 16, members.length * 23) + 12;
        const start = bottom;
        bottom += height;
        return {
          category,
          members,
          lines,
          start,
          height,
          center: start + height / 2,
        };
      })
    : [];
  const y = axisScale(yDomain, bottom, top);
  const marks = categorical
    ? categoryBlocks.flatMap(({ members, center }) =>
        members.map((point, lane) => ({
          point,
          cx: x(point.y),
          cy: center + (lane - (members.length - 1) / 2) * 23,
        })),
      )
    : points.map((point) => ({ point, cx: x(point.x!), cy: y(point.y) }));
  const zeroReference =
    categorical && (bar || (xDomain[0] <= 0 && xDomain[1] >= 0));
  const xLabelY = categorical
    ? headingY
    : bottom + 46 + tickDepth;
  const plotHeight = categorical
    ? bottom + 16
    : xLabelY + xLabelLines.length * 18 + 12;
  const legendY = categorical ? 22 : plotHeight + 18;
  const chartHeight =
    !categorical && showLegend ? legendY + legendHeight + 4 : plotHeight;
  const color = (group: string) => {
    if (gi < 0) return plotColors.estimate;
    const keys = chart.group_keys ?? {};
    return categoryColor(
      Object.hasOwn(keys, group) ? keys[group] : group,
      chart.color_namespace,
    );
  };
  const selectedItems = (value.selections ?? []).filter((s) =>
    selected.includes(s.id),
  );
  const sourceRunId = chart.source.run_id ?? run.id;
  const selectionByRow = new Map<number, Set<string>>();
  const selectionLabels = new Map((value.selections ?? []).map(s => [s.id, s.label]));
  for (const selection of value.selections ?? []) {
    for (const source of selection.sources) {
      if ((source.run_id ?? run.id) !== sourceRunId ||
          source.artifact_name !== chart.source.artifact_name) continue;
      for (const row of source.row_indices) {
        if (!selectionByRow.has(row)) selectionByRow.set(row, new Set());
        selectionByRow.get(row)!.add(selection.id);
      }
    }
  }
  const invalid = selected.some(
    (id) => !(value.selections ?? []).some((s) => s.id === id),
  );
  const selectedReference: ResearchObjectReference | null = selected.length && !invalid
    ? { kind: "code", run_id: run.id, artifact_name: artifact.name, selection_ids: selected }
    : null;
  const selectedSourceRowIndices = [...new Set(selectedItems.flatMap((item) =>
    item.sources
      .filter((source) =>
        (source.run_id ?? run.id) === sourceRunId && source.artifact_name === chart.source.artifact_name)
      .flatMap((source) => source.row_indices),
  ))].sort((a, b) => a - b);
  const canExploreSelection = !invalid && (!selected.length || selection.origin !== "linked");
  const memberTables = canExploreSelection ? selectedMemberTables : [];
  const member = memberTables.find(table => table.key === memberKey) ?? memberTables[0];
  const scopes = member ? memberScopes(member) : [];
  const scope = scopes.find(s => scopeChoice?.table === member?.key && s.key === scopeChoice?.scope) ?? scopes[0];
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
    if (event.button !== 0) return;
    const extend = event.shiftKey || event.ctrlKey || event.metaKey;
    if (!extend && (event.target as Element).closest('[aria-pressed="true"]')) return;
    const start = locate(event);
    if (start.x < left || start.x > right || start.y < top || start.y > bottom) return;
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
    for (const { point, cx, cy } of marks) {
      const interval = point.lower !== null && point.upper !== null;
      const mark = bar
        ? plotBox({ x: x(0), y: cy - 6 }, { x: cx, y: cy + 6 })
        : interval && categorical
          ? plotBox({ x: x(point.lower!), y: cy - 4 }, { x: x(point.upper!), y: cy + 4 })
          : interval
            ? plotBox({ x: cx - 5, y: y(point.lower!) }, { x: cx + 5, y: y(point.upper!) })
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
    const text = `${subject} · ${formatNumber(point.y)}${/[（(]%[）)]$/.test(chart.y_label ?? "") ? "%" : ""}`;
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
    drawing.querySelector(".native-code-brush")?.remove();
    drawing.querySelectorAll("[data-legend-muted]").forEach(node => node.removeAttribute("data-legend-muted"));
    // XMLSerializer writes the SVG namespace from the element itself.
    drawing.removeAttribute("xmlns");
    drawing.setAttribute("width", "800");
    drawing.setAttribute("height", String(Math.round(chartHeight * 800 / plotSize.width)));
    drawing.style.width = "800px";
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
      aria-label="原生研究图形"
      onKeyDown={(event) => {
        if (event.key !== "Escape" || editing || event.nativeEvent.isComposing || event.defaultPrevented) return;
        if (tableOpen) {
          event.preventDefault();
          event.stopPropagation();
          setTableOpen(false);
          requestAnimationFrame(() => svg.current?.focus({ preventScroll: true }));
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
          {!editing && !tableOpen && !invalid && <TraceButton research={run.research_id} target={{
            kind:"code", id:run.id, artifact_name:artifact.name, ...(selected.length ? { selection_ids:selected } : {}),
          }} />}
          {!editing && !tableOpen && ((member?.glottocodeColumn && scope?.rows.length > 0) || canExplorePlot) && (
            <button ref={chartExploreButton} onClick={() => setDistribution(member ? {
              key: artifactKey, runId: member.runId, name: member.name,
              glottocodeColumn: member.glottocodeColumn ?? undefined, memberUnit: member.memberUnit ?? undefined,
              rows: scope.rows, label: scope.key === "all" ? member.label : `${member.label}（${scope.label}）`,
              groups: scope.key === "all" && member.groups.length ? member.groups : undefined,
              companion: scope.key === "all" ? member.companion : undefined,
            } : {
              key: artifactKey, runId: sourceRunId, name: chart.source.artifact_name,
              rows: selected.length ? selectedSourceRowIndices : undefined, groups: spatialGroups,
            })}>
              {member ? "探索选区分布" : selected.length ? "探索绘图记录分布" : "探索分布"}
            </button>
          )}
          {onSaved && !editing && !tableOpen && (
            <button ref={editButton} type="button" className="native-code-edit" onClick={() => {
              restoreEditFocus.current = true;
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
              value.selections?.filter((item) => !generatedSelectionIds.has(item.id)),
            primary: value.primary,
            replaces: { run_id: run.id, artifact_name: artifact.name },
          }}
          onSaved={onSaved}
          close={() => setEditing(false)}
          renderPreview={(next) => <NativeChartPreview draft={next} />}
        />
      )}
      {!draft && !editing && <div className="native-code-source">
        <NativeSourceTable
          researchId={run.research_id}
          runId={sourceRunId}
          name={chart.source.artifact_name}
          rowIndices={selectedSourceRowIndices}
          plotGroups={spatialGroups}
          expanded={tableOpen}
          onExpand={setTableOpen}
          onExplore={(sample, trigger) => {
            distributionTrigger.current = trigger;
            setDistribution({ ...sample, key: artifactKey });
          }}
          onReference={spatial ? undefined : onReference}
          member={member && {...member, key: JSON.stringify([member.key, scope.key]),
            rows: scope.rows, scopeLabel: scope.key === "all" ? undefined : scope.label}}
        >
          {(invalid || selected.length > 0) && (
            <div className="code-table-selection chart-object-tools">
              {invalid ? (
                <p role="alert">原选择包含未知对象，请清除后重新选择。</p>
              ) : selectedReference ? (
                <ResearchElement
                  researchId={run.research_id}
                  reference={selectedReference}
                  label={selectedItems.length === 1
                    ? `${selectedItems[0].label} · ${selectedItems[0].unit}`
                    : `所选对象 · ${selectedItems.length} 个`}
                  detail="引用图上读数"
                  onOpen={() => requestResearchAttachment(run.research_id, selectedReference)}
                />
              ) : null}
              {selectedReference && !tableOpen && (
                <button type="button" className="ask-selection"
                  onClick={() => askAboutSelection(run.research_id, selectedReference)}>
                  <Icon name="chat" size={14}/> 询问助手
                </button>
              )}
              {member && (memberTables.length > 1 ? (
                <label className="native-member-choice">查看成员
                  <select value={member.key} onChange={event => setMemberKey(event.target.value)}>
                    {memberTables.map(table => (
                      <option key={table.key} value={table.key}>
                        {table.label}（{table.name}{table.glottocodeColumn && table.glottocodeColumn !== "glottocode" ? "，语言列：" + table.glottocodeColumn : ""}，{table.rows.length} 条记录{table.memberUnit ? "，单位：" + table.memberUnit : ""}）
                      </option>
                    ))}
                  </select>
                </label>
              ) : selectedItems.length > 1 ? <span>可查成员来自{member.label}</span> : null)}
              {member && scopes.length > 1 && <label className="native-member-choice">成员范围
                <select value={scope.key} onChange={event => setScopeChoice({table: member.key, scope: event.target.value})}>
                  {scopes.map(s => <option key={s.key} value={s.key}>
                    {s.key === "all" ? "全部成员" : s.label}（{s.rows.length} 条）
                  </option>)}
                </select>
              </label>}
              {selected.length > 0 && (
                <button
                  className="icon-button"
                  title={tableOpen ? "清除图上选择并返回图表" : "清除选择"}
                  aria-label={tableOpen ? "清除图上选择并返回图表" : "清除选择"}
                  onClick={() => { setTableOpen(false); choose([]); }}
                >
                  <Icon name="close" />
                </button>
              )}
            </div>
          )}
          {hint && showSelectionHint && !tableOpen && !selected.length && (
            <div className="native-code-hint">
              <p>点选或框选图中对象，可以带入讨论。</p>
              <button type="button" className="icon-button" aria-label="关闭图形操作提示"
                onClick={() => setHint(false)}><Icon name="close" size={14} /></button>
            </div>
          )}
        </NativeSourceTable>
      </div>}
      <figure className="native-code-figure" hidden={editing || tableOpen}>
      <div className="native-code-chart" onMouseDownCapture={(event) => {
        if (!event.shiftKey && !event.ctrlKey && !event.metaKey)
          dragSelectedMark(event, run.research_id, selectedReference);
      }}>
        <svg
          data-categorical={categorical || undefined}
          ref={svg}
          xmlns="http://www.w3.org/2000/svg"
          viewBox={`0 0 ${plotSize.width} ${chartHeight}`}
          role={draft ? "img" : "group"}
          tabIndex={draft ? undefined : 0}
          aria-label={value.title}
          aria-description={draft ? undefined : "点选或框选图形对象，按 Shift 可多选，按 Esc 清除。点击选择摘要或拖动所选对象可加入助手讨论。"}
          onPointerDown={draft ? undefined : startBrush}
          onPointerMove={draft ? undefined : moveBrush}
          onPointerUp={draft ? undefined : finishBrush}
          onPointerCancel={draft ? undefined : cancelBrush}
          onLostPointerCapture={draft ? undefined : cancelBrush}
          onClickCapture={(event) => {
            if (!ignoreClick.current || event.detail === 0) return;
            ignoreClick.current = false;
            event.stopPropagation();
          }}
          onClick={draft ? undefined : (event) => {
            if (!event.shiftKey && !(event.target as Element).closest("[data-source-row], .native-code-legend")) choose([]);
          }}
          fill={plotColors.text}
          fontFamily="system-ui, sans-serif"
          style={{ width: "100%", background: plotColors.surface }}
        >
          <title>{value.title}</title>
          <desc>{value.description}</desc>
          <g data-chart-plot="">
            {categoryBlocks.map(
              ({ category, lines, start, height, center }, index) => (
                <g key={category}>
                  {index % 2 === 0 && (
                    <path
                      d={`M14 ${start}H${plotSize.width - 14}V${start + height}H14Z`}
                      fill={plotColors.grid}
                      fillOpacity="0.45"
                    />
                  )}
                  <text
                    x="22"
                    y={center - (lines.length - 1) * 8 + 4}
                    fontSize="12"
                    fill={plotColors.muted}
                    data-role="category"
                  >
                    <title>{category}</title>
                    {lines.map((line, i) => (
                      <tspan key={i} x="22" dy={i ? 16 : 0}>
                        {line}
                      </tspan>
                    ))}
                  </text>
                </g>
              ),
            )}
            {yTicks.map(({ value, label }) => (
              <g key={value}>
                <line
                  x1={left}
                  x2={right}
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
            {xTicks.map(({ value }, index) => (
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
                  fontSize="12"
                  fill={plotColors.muted}
                  data-role="x-tick"
                >
                  {tickLines[index].map((line, at) => (
                    <tspan key={at} x={x(value)} dy={at ? 16 : 0}>{line}</tspan>
                  ))}
                </text>
              </g>
            ))}
            <path
              d={
                categorical
                  ? `M${left} ${top}H${right}`
                  : `M${left} ${top}V${bottom}H${right}`
              }
              fill="none"
              stroke={plotColors.axis}
            />
            {zeroReference && (
              <line
                x1={x(0)}
                x2={x(0)}
                y1={top}
                y2={bottom}
                stroke={plotColors.axis}
                strokeDasharray={bar ? undefined : "5 4"}
                data-role="zero-reference"
              >
                <title>0</title>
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
            {marks.map(({ point: p, cx, cy }) => {
              const ids = [...(selectionByRow.get(value.row_indices[p.index]) ?? [])];
              const active = ids.some((id) => visibleSelection.has(id));
              const emphasized = ids.some(id => emphasis.has(id));
              const fill = color(p.group);
              const category = categorical || categoryScatter ? categoryLabel(p.row[xi]) : p.row[xi];
              const group = gi < 0 ? "" : chart.group_labels?.[p.group] ?? p.group;
              const subjects = [...new Set(ids.filter(id => !generatedSelectionIds.has(id)).map(id => selectionLabels.get(id)).filter(Boolean))];
              if (pointKey >= 0 && !subjects.length) subjects.push(p.row[pointKey]);
              const markName = `${categorical || categoryScatter ? category : formatNumericText(category)}${gi >= 0 ? ` · ${group}` : ""}: ${formatNumber(p.y)}`;
              const tooltip = [
                ...subjects,
                `${chart.x_label || chart.x}：${categorical || categoryScatter ? category : formatNumericText(category)}`,
                `${chart.y_label || chart.y}：${formatNumber(p.y)}`,
                ...(group ? [group] : []),
                ...(lo >= 0 && hi >= 0 ? [`${chart.lower}–${chart.upper}：${formatNumericText(p.row[lo])}–${formatNumericText(p.row[hi])}`] : []),
              ].join("\n");
              const toggle = (multi: boolean) =>
                choose(
                  multi
                    ? [
                        ...selected.filter((id) => !ids.includes(id)),
                        ...ids.filter((id) => !selected.includes(id)),
                      ]
                    : ids,
                );
              return (
                <g
                  key={p.index}
                  data-finding-emphasis={emphasized || undefined}
                  data-legend-muted={!active && !emphasized ? dimGroup(p.group) : undefined}
                  data-source-row={value.row_indices[p.index]}
                  data-object-key={pointKey < 0 ? undefined : p.row[pointKey]}
                  role={ids.length ? "button" : undefined}
                  tabIndex={ids.length ? 0 : undefined}
                  aria-label={categoryScatter && subjects.length ? `${subjects.join("、")} · ${markName}` : markName}
                  aria-pressed={ids.length ? active : undefined}
                  onClick={
                    ids.length
                      ? (e) => toggle(e.shiftKey || e.ctrlKey || e.metaKey)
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
                  style={{ cursor: active ? "grab" : ids.length ? "pointer" : "crosshair" }}
                >
                  <title>{tooltip}</title>
                  {emphasized && (bar ? (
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
                              : `M${cx} ${y(p.lower)}V${y(p.upper)}M${cx - 5} ${y(p.lower)}H${cx + 5}M${cx - 5} ${y(p.upper)}H${cx + 5}`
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
                  {showReadouts && (
                    <text
                      data-role="bar-value"
                      x={plotSize.width - 22}
                      y={cy + 4.5}
                      textAnchor="end"
                      fontSize="13"
                      fontVariant="tabular-nums"
                      aria-hidden="true"
                    >{formatNumber(p.y)}</text>
                  )}
                </g>
              );
            })}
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
              x={categorical ? 22 : left}
              y={headingY}
              fontSize="14"
              fontWeight="600"
              data-role={categorical ? "category-axis" : "y-axis"}
            >
              {headingLines.map((line, index) => (
                <tspan
                  key={index}
                  x={categorical ? 22 : left}
                  dy={index ? 18 : 0}
                >
                  {line}
                </tspan>
              ))}
            </text>
          </g>
          {showLegend && (
            <g className="native-code-legend" role="group" aria-label="图例">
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
      </div>
      {(value.description || !!value.resolved_key_comparisons?.length) && (
        <figcaption>
          {value.description}
          {value.resolved_key_comparisons?.map((item, index) => (
            <div key={index}>{item.caption}</div>
          ))}
        </figcaption>
      )}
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
