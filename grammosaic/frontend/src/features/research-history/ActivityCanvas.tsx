import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { select } from "d3-selection";
import {
  zoom,
  zoomIdentity,
  type ZoomBehavior,
  type ZoomTransform,
} from "d3-zoom";
import { writeResearchElementDrag } from "../../shared/ResearchElement";
import { activityGraph, activityJudgment, analysisTracks, type Activity, type ActivityArrival } from "./researchHistoryProjection";
import { layoutActivityGraph } from "./researchHistoryLayout";
import type { PathNode } from "../../shared/api/workspace";
import type { PathPosition } from "./researchPathLayout";

import { ideaGroups, ResearchIdeaOverview } from "./ResearchIdeaOverview";

const overviewThreshold = 0.77;

export type HistoryGraphPlace = {
  expansion: Map<string, boolean>;
  expandedWork: Set<string>;
  transform: ZoomTransform;
  positions: Map<string, PathPosition>;
  evidence?: string;
  allActivities?: boolean;
  overview?: boolean;
  revisions?: Set<string>;
  scroll?: Map<string, number>;
};

function revealOffset(start: number, end: number, viewportSize: number) {
  const padding = 16;
  if (end - start > viewportSize - padding * 2) {
    const center = (start + end) / 2;
    return Math.max(
      padding - center,
      Math.min(0, viewportSize - padding - center),
    );
  }
  return (
    Math.max(padding - start, 0) + Math.min(viewportSize - padding - end, 0)
  );
}

export function ActivityCanvas({
  research,
  arrival,
  activities,
  selected,
  onSelect,
  onReadRelation,
  onClearReading,
  workByActivity,
  methodsByActivity,
  findings,
  ungroupedId,
  onOpenWork,
  bookmark,
}: {
  bookmark?: React.RefObject<HistoryGraphPlace | undefined>;
  research: string;
  activities: Activity[];
  arrival?: ActivityArrival;
  selected?: string;
  onSelect: (id: string) => void;
  onClearReading: () => void;
  methodsByActivity: ReadonlyMap<string, readonly PathNode[]>;
  findings?: Record<string, string> | null;
  ungroupedId: string;
  workByActivity: ReadonlyMap<string, PathNode[]>;
  onOpenWork: (node: PathNode) => void;
  onReadRelation: (activityId: string, recordId: string) => void;
}) {
  const arrivalKey = arrival?.key;
  const deliveredResults = new Set(arrival?.products?.filter(p => p.kind === "job" && p.result_id).map(p => p.result_id));
  const relatedKey = JSON.stringify(arrival?.related ?? []);
  const openedArrival = useRef("");
  const [restored] = useState(() => bookmark?.current);
  const [expansion, setExpansion] = useState(() => restored?.expansion ?? new Map<string, boolean>());
  const cameraAnchor = useRef<string>(undefined);
  const tracks = useMemo(() => analysisTracks(activities, methodsByActivity, ungroupedId), [activities, methodsByActivity, ungroupedId]);
  const [allActivities, setAllActivities] = useState(restored?.allActivities ?? false);
  const groups = useMemo(() => ideaGroups(activities, methodsByActivity, ungroupedId, findings), [activities, methodsByActivity, ungroupedId, findings]);
  const canSummarize = groups.length > 0 && activities.filter(a => a.id !== ungroupedId).length > 2;
  const [overview, setOverview] = useState(restored?.overview ?? false);
  const far = overview && canSummarize;
  const [detailId, setDetailId] = useState<string>();
  const [revisions, setRevisions] = useState(() => restored?.revisions ?? new Set<string>());
  const focusOutside = !!tracks && [selected, ...(arrival?.related ?? [])].some(id => id && !tracks.visible.has(id));
  const arrivalSignature = JSON.stringify([arrivalKey, relatedKey]);
  const [compactArrival, setCompactArrival] = useState<string>();
  const compact = tracks && !allActivities && (!focusOutside || (compactArrival === arrivalSignature && (!selected || selected === arrival?.activity))) ? tracks : undefined;
  const shown = compact?.activities ?? activities;
  const graph = useMemo(
    () => activityGraph(shown, compact ? new Map(shown.map(a => [a.id, true])) : expansion),
    [shown, expansion, compact],
  );
  const [hoveredEdge, setHoveredEdge] = useState<string>();
  const [focusedEdge, setFocusedEdge] = useState<string>();
  const selectionAnchor = selected && graph.visibleAncestor.get(selected);
  useLayoutEffect(() => {
    if (!selected || !selectionAnchor || selectionAnchor === selected) return;
    setExpansion((old) => {
      const next = new Map(old);
      let parent = graph.parentOf.get(selected);
      while (parent) {
        next.set(parent, true);
        parent = graph.parentOf.get(parent);
      }
      return next;
    });
  }, [selected, selectionAnchor, graph.parentOf]);
  useLayoutEffect(() => {
    if (!arrivalKey) return;
    const signature = JSON.stringify([arrivalKey, relatedKey]);
    if (openedArrival.current === signature) return;
    const next = new Map(expansion);
    const related: string[] = JSON.parse(relatedKey);
    if (related.some(id => !graph.parentOf.has(id) && !activities.some(a => a.id === id))) return;
    for (const id of related) {
      let parent = graph.parentOf.get(id);
      while (parent) {
        next.set(parent, true);
        parent = graph.parentOf.get(parent);
      }
    }
    openedArrival.current = signature;
    if ([...next].some(([id, value]) => expansion.get(id) !== value)) setExpansion(next);
  }, [arrivalKey, relatedKey, graph.parentOf, expansion, activities]);
  const [relationChoice, setRelationChoice] = useState<string>();
  const relationPicker = useRef<HTMLDivElement>(null);
  const relationTrigger = useRef<SVGPathElement | null>(null);
  const chosenRelation = graph.edges.find(
    ({ edge }) => edge.id === relationChoice,
  );
  useLayoutEffect(() => {
    relationPicker.current
      ?.querySelector<HTMLButtonElement>("button[data-reason]")
      ?.focus();
  }, [relationChoice]);
  useEffect(() => {
    if (!relationChoice) return;
    if (!chosenRelation) {
      setRelationChoice(undefined);
      return;
    }
    function dismiss(event: PointerEvent) {
      if (
        event.target instanceof Node &&
        !relationPicker.current?.contains(event.target)
      )
        setRelationChoice(undefined);
    }
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, [relationChoice, chosenRelation]);
  function closeRelationChoice() {
    setRelationChoice(undefined);
    relationTrigger.current?.focus();
  }
  function readGraphRelation(
    item: (typeof graph.edges)[number],
    trigger?: SVGPathElement,
  ) {
    if (item.relations.length === 1) {
      setRelationChoice(undefined);
      const source = item.relations[0];
      onReadRelation(source.activity_id, source.record_id);
    } else {
      relationTrigger.current = trigger ?? null;
      setRelationChoice(item.edge.id);
    }
  }
  const previous = useRef(restored?.positions ?? new Map<string, PathPosition>());
  const [expandedWork, setExpandedWork] = useState(() => restored?.expandedWork ?? new Set<string>());
  const workRows = useMemo(() => new Map([...workByActivity].map(([id, entries]) =>
    [id, expandedWork.has(id) ? Math.min(entries.length, 5) : 0])), [workByActivity, expandedWork]);
  const [measuredNodes, setMeasuredNodes] = useState(new Map<string, { width: number; height: number }>());
  const layout = useMemo(
    () => layoutActivityGraph(graph, previous.current, workRows, methodsByActivity, !!compact, revisions, measuredNodes),
    [graph, workRows, methodsByActivity, compact, revisions, measuredNodes],
  );
  const svg = useRef<SVGSVGElement>(null);
  const viewport = useRef<SVGGElement>(null);
  const host = useRef<HTMLDivElement>(null);
  const behavior = useRef<ZoomBehavior<SVGSVGElement, unknown> | null>(null);
  const transform = useRef<ZoomTransform>(restored?.transform ?? zoomIdentity);
  const scroll = useRef(new Map(restored?.scroll));
  function openEvidence(node: PathNode) {
    if (bookmark) bookmark.current = {
      expansion, expandedWork, allActivities, overview, revisions, transform: transform.current, positions, scroll: scroll.current, evidence: node.id,
    };
    onOpenWork(node);
  }
  // Other readers (findings, literature) can also leave the graph.
  useLayoutEffect(() => () => {
    if (bookmark && hasCamera.current) bookmark.current = {
      expansion, expandedWork, allActivities, overview, revisions, transform: transform.current, positions: previous.current,
      evidence: bookmark.current?.evidence, scroll: scroll.current,
    };
  }, [bookmark, expansion, expandedWork, allActivities, overview, revisions]);
  const [size, setSize] = useState({ width: 1000, height: 540 });
  const marker = useId().replaceAll(":", "");
  const lastSelection = useRef<string>(restored ? selected : undefined);
  const lastArrival = useRef<string>(restored ? arrivalKey : undefined);
  const lastCameraSize = useRef(size);
  const measuredSize = useRef(size);
  const hasCamera = useRef(!!restored);
  const movedCamera = useRef(!!restored);
  const activeRelation = graph.edges.find(
    ({ edge }) => edge.id === (focusedEdge ?? hoveredEdge),
  );
  const activityTitle = (id: string) =>
    activities.find((activity) => activity.id === id)?.title;
  const incident = (edge: { source: string; target: string }) =>
    edge.source === selectionAnchor || edge.target === selectionAnchor;
  const orderedEdges = selectionAnchor
    ? [...graph.edges].sort(
        (a, b) => Number(incident(a.edge)) - Number(incident(b.edge)),
      )
    : graph.edges;
  const positions = layout.positions;
  useLayoutEffect(() => {
    const element = host.current;
    if (!element) return;
    const measure = () => {
      const box = element.getBoundingClientRect();
      if (box.width <= 0 || box.height <= 0) return;
      if (
        box.width === measuredSize.current.width &&
        box.height === measuredSize.current.height
      )
        return;
      measuredSize.current = { width: box.width, height: box.height };
      setSize(measuredSize.current);
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  // Measure the typeset entries in graph coordinates; zoom does not change their line breaks.
  useLayoutEffect(() => {
    if (!viewport.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(entries => {
      setMeasuredNodes(previous => {
        let next = previous;
        for (const { target } of entries) {
          const node = target as HTMLElement;
          const id = node.parentElement?.getAttribute("data-activity");
          const width = node.offsetWidth, height = node.offsetHeight;
          if (!id || !width || !height) continue;
          const old = previous.get(id);
          if (old?.width === width && old.height === height) continue;
          if (next === previous) next = new Map(previous);
          next.set(id, { width, height });
        }
        return next;
      });
    });
    viewport.current.querySelectorAll(".history-graph-node").forEach(node => observer.observe(node));
    return () => observer.disconnect();
  }, [graph]);
  function fitTransform(padding = 40) {
    if (!positions.size) return zoomIdentity;
    const boxes = [...positions.values()];
    const minX = Math.min(...boxes.map((position) => position.x)) - padding;
    const minY = Math.min(...boxes.map((position) => position.y)) - padding;
    const graphWidth =
      Math.max(...boxes.map((position) => position.x + position.width)) -
      minX +
      padding;
    const graphHeight =
      Math.max(...boxes.map((position) => position.y + position.height)) -
      minY +
      padding;
    const scale = Math.max(
      0.15,
      Math.min(1.05, size.width / graphWidth, size.height / graphHeight),
    );
    return zoomIdentity
      .translate(
        (size.width - graphWidth * scale) * (positions.size === 1 ? 0.32 : 0.5) - minX * scale,
        (size.height - graphHeight * scale) * 0.46 - minY * scale,
      )
      .scale(scale);
  }
  function zoomInto(id: string) {
    movedCamera.current = true;
    cameraAnchor.current = id;
    if (tracks?.visible.has(id)) {
      setCompactArrival(arrivalSignature);
      setAllActivities(false);
    } else if (compact) setAllActivities(true);
    if (groups.some(g => g.joins.some(a => a.id === id))) onSelect(id);
    else if (selected && selected !== id) onClearReading();
    const parents = new Map(activities.map(a => [a.id, a.parent_id]));
    setExpansion(old => {
      const next = new Map(old), seen = new Set<string>();
      for (let p = parents.get(id); p && !seen.has(p); p = parents.get(p)) {
        next.set(p, true);
        seen.add(p);
      }
      return next;
    });
    setDetailId(id);
    setOverview(false);
  }
  function fit() {
    movedCamera.current = true;
    setOverview(canSummarize && fitTransform().k < overviewThreshold);
    if (svg.current && behavior.current)
      select(svg.current).call(behavior.current.transform, fitTransform());
  }
  useLayoutEffect(() => {
    if (!svg.current) return;
    const node = svg.current;
    const instance = zoom<SVGSVGElement, unknown>()
      .extent([
        [0, 0],
        [size.width, size.height],
      ])
      .scaleExtent([0.15, 2.5])
      .filter(
        (event) =>
          (event.type === "wheel" && !(event.target instanceof Element && event.target.closest(".history-node-work"))) ||
          (event.type !== "wheel" && !event.button &&
            !(
              event.target instanceof Element &&
              event.target.closest('button, [role="button"]')
            )),
      )
      .on("zoom", (event) => {
        if (event.sourceEvent) {
          movedCamera.current = true;
          if (canSummarize && event.transform.k < overviewThreshold && event.transform.k < transform.current.k)
            setOverview(true);
        }
        transform.current = event.transform;
        select(viewport.current).attr("transform", event.transform.toString());
      });
    behavior.current = instance;
    select(node).call(instance).on("dblclick.zoom", null);
    select(node).call(instance.transform, transform.current);
    return () => {
      select(node).on(".zoom", null);
      behavior.current = null;
    };
  }, [size.width, size.height, canSummarize]);
  useLayoutEffect(() => {
    if (!svg.current || !behavior.current || !positions.size) return;
    if (selectionAnchor && selectionAnchor !== selected) return;
    if (!hasCamera.current && size !== measuredSize.current) return;
    const oldPositions = previous.current;
    previous.current = positions;
    const anchor =
      (cameraAnchor.current && positions.has(cameraAnchor.current)
        ? cameraAnchor.current
        : undefined) ??
      (selected && oldPositions.has(selected) ? selected : undefined) ??
      graph.groups[0]?.root.id;
    const prior = anchor ? oldPositions.get(anchor) : undefined;
    const current = anchor ? positions.get(anchor) : undefined;
    let next = transform.current;
    if (prior && current && (prior.x !== current.x || prior.y !== current.y))
      next = next.translate(prior.x - current.x, prior.y - current.y);
    const focus = selected ? positions.get(selected) : undefined;
    const initial = focus ?? current ?? positions.values().next().value;
    if (initial && (!hasCamera.current || ((lastCameraSize.current !== size || positions !== oldPositions) && !selected && !cameraAnchor.current && !movedCamera.current))) {
      const fitted = fitTransform(20);
      if (host.current?.clientWidth && !selected && !movedCamera.current)
        setOverview(canSummarize && fitted.k < overviewThreshold);
      const scale = 0.85;
      next =
        fitted.k >= scale
          ? fitted
          : zoomIdentity
              .translate(
                22 - initial.x * scale,
                (size.height - initial.height * scale) / 2 - initial.y * scale,
              )
              .scale(scale);
    }
    const shrank =
      size.width < lastCameraSize.current.width ||
      size.height < lastCameraSize.current.height;
    if (
      focus &&
      (!hasCamera.current || selected !== lastSelection.current || arrivalKey !== lastArrival.current || shrank)
    ) {
      const [left, top] = next.apply([focus.x, focus.y]);
      const [right, bottom] = next.apply([
        focus.x + focus.width,
        focus.y + focus.height,
      ]);
      // Opening the reader changes the usable canvas. Keep the chosen branch
      // within that canvas, including space on either side for its connections.
      const widthChanged = size.width !== lastCameraSize.current.width;
      let dx = widthChanged || selected !== lastSelection.current
        ? (size.width - left - right) / 2
        : revealOffset(left, right, size.width);
      let dy = revealOffset(top, bottom, size.height);
      // The floating conversation overlays the graph without resizing its canvas.
      const panel = arrivalKey && document.querySelector("#workspace-assistant.floating")?.getBoundingClientRect();
      const canvas = svg.current.getBoundingClientRect();
      if (panel && panel.width && canvas.width) {
        const x = panel.left - canvas.left;
        const y = panel.top - canvas.top;
        const x2 = panel.right - canvas.left;
        const y2 = panel.bottom - canvas.top;
        if (left + dx < x2 && right + dx > x && top + dy < y2 && bottom + dy > y) {
          const moves = [
            [x - 12 - right, dy], [x2 + 12 - left, dy],
            [dx, y - 12 - bottom], [dx, y2 + 12 - top],
          ].filter(([mx, my]) => left + mx >= 0 && right + mx <= size.width &&
            top + my >= 0 && bottom + my <= size.height);
          moves.sort(([ax, ay], [bx, by]) => Math.abs(ax) + Math.abs(ay) - Math.abs(bx) - Math.abs(by));
          if (moves.length) [dx, dy] = moves[0];
        }
      }
      if (dx || dy) next = next.translate(dx / next.k, dy / next.k);
    }
    if (detailId && positions.has(detailId)) {
      const p = positions.get(detailId)!;
      const boxes = [...positions.values()];
      const left = Math.min(...boxes.map(b => b.x)), right = Math.max(...boxes.map(b => b.x + b.width));
      const x = right - left <= size.width - 32 ? (size.width - (right - left)) / 2 - left : (size.width - p.width) / 2 - p.x;
      next = zoomIdentity.translate(x, Math.max(62, (size.height - p.height) / 2) - p.y);
      setDetailId(undefined);
    }
    if (arrivalKey && arrivalKey !== lastArrival.current && selected) setOverview(false);
    lastCameraSize.current = size;
    hasCamera.current = true;
    lastSelection.current = selected;
    lastArrival.current = arrivalKey;
    if (next !== transform.current)
      select(svg.current).call(behavior.current.transform, next);
  }, [graph.groups, positions, selected, selectionAnchor, size, arrivalKey, detailId, canSummarize]);
  function zoomBy(factor: number) {
    movedCamera.current = true;
    if (far) {
      if (factor > 1) zoomInto(selected ?? cameraAnchor.current ?? groups[0].root.id);
      return;
    }
    if (factor < 1 && canSummarize && transform.current.k * factor < overviewThreshold) setOverview(true);
    if (svg.current && behavior.current)
      select(svg.current).call(behavior.current.scaleBy, factor);
  }
  return (
    <div ref={host} className="history-activity-canvas">
      {!far && tracks && <div className="history-track-switch" aria-label="研究图范围">
        <button type="button" aria-pressed={!!compact} onClick={() => { if (focusOutside) onClearReading(); setCompactArrival(arrivalSignature); setAllActivities(false); movedCamera.current = false; hasCamera.current = false; }}>分析分支</button>
        <button type="button" aria-pressed={!compact} onClick={() => {
          setAllActivities(true);
          if (cameraAnchor.current) setDetailId(cameraAnchor.current);
          else { movedCamera.current = false; hasCamera.current = false; }
        }}>全部活动</button>
      </div>}
      <svg
        ref={svg}
        style={far ? {visibility: "hidden"} : undefined}
        aria-hidden={far || undefined}
        className="history-activity-graph"
        aria-label="研究活动与推进关系"
        role="group"
        viewBox={`0 0 ${size.width} ${size.height}`}
      >
        <defs>
          <marker
            id={marker}
            viewBox="0 0 10 10"
            refX="9"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto"
          >
            <path
              d="M0 1L9 5L0 9"
              fill="none"
              stroke="context-stroke"
              strokeWidth="1.5"
            />
          </marker>
        </defs>
        <g ref={viewport}>
          <g className="history-evidence-stems" aria-hidden="true">
            {[...layout.stems].map(([id, d]) => <path key={id} d={d} vectorEffect="non-scaling-stroke" />)}
          </g>
          <g>
            {orderedEdges.map((item) => {
              const { edge, kind, relations } = item;
              const related = incident(edge);
              return (
                <g key={edge.id}>
                  {compact && kind === "contrast" && (() => {
                    const a = positions.get(edge.source)!, b = positions.get(edge.target)!;
                    if (a.column !== b.column) return null;
                    const [upper, lower] = a.y < b.y ? [a, b] : [b, a];
                    if (lower.y - upper.y - upper.height > 50) return null;
                    return <text className="history-track-relation" x={upper.x + upper.width / 2 + 8} y={(upper.y + upper.height + lower.y) / 2 + 4}>对照</text>;
                  })()}
                  <path
                    d={layout.paths.get(edge.id)}
                    className="history-edge-underlay"
                    vectorEffect="non-scaling-stroke"
                    aria-hidden="true"
                  />
                  <path
                    className={`history-graph-edge is-${kind}${related ? " is-related" : selectionAnchor ? " is-muted" : ""}`}
                    data-source={edge.source}
                    data-target={edge.target}
                    d={layout.paths.get(edge.id)}
                    fill="none"
                    vectorEffect="non-scaling-stroke"
                    markerEnd={
                      kind === "contrast" ? undefined : `url(#${marker})`
                    }
                    role="button"
                    tabIndex={0}
                    aria-label={
                      relations.length > 1
                        ? `选择${relations.length}条${edge.label}理由`
                        : `读取${edge.label}理由`
                    }
                    aria-expanded={
                      relations.length > 1
                        ? relationChoice === edge.id
                        : undefined
                    }
                    aria-haspopup={relations.length > 1 ? "dialog" : undefined}
                    onMouseEnter={() => setHoveredEdge(edge.id)}
                    onMouseLeave={() => setHoveredEdge(undefined)}
                    onFocus={() => setFocusedEdge(edge.id)}
                    onBlur={() => setFocusedEdge(undefined)}
                    onClick={(event) =>
                      readGraphRelation(item, event.currentTarget)
                    }
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        readGraphRelation(item, event.currentTarget);
                      }
                    }}
                  />
                </g>
              );
            })}
          </g>
          {activities
            .filter((activity) => positions.has(activity.id))
            .map((activity) => {
              const position = positions.get(activity.id)!;
              const change = activity.reviewed_change;
              const judgment = activityJudgment(activity, findings);
              const reading = judgment || activity.question?.trim();
              const trackMethods = methodsByActivity.get(activity.id);
              const outcome = trackMethods?.[0]?.title.match(/^(.+?)\s+~\s+/u)?.[0];
              const commonPrefix = outcome && trackMethods?.every(m => m.title.startsWith(outcome)) ? outcome : "";
              const methodLabels = trackMethods?.map(method => {
                const label = method.title.slice(commonPrefix.length);
                const code = label.match(/^([A-Za-z]+[0-9]+[A-Za-z]?|[0-9]+[A-Z])\s+/u);
                return { method, label, code: code?.[1] };
              });
              const alignCodes = methodLabels?.every(entry => entry.code);
              const children = graph.childrenOf.get(activity.id)?.length ?? 0;
              const work = workByActivity.get(activity.id);
              const showWork = expandedWork.has(activity.id);
              const isExpanded = graph.expanded.has(activity.id);
              return (
                <foreignObject
                  key={activity.id}
                  x={position.x}
                  y={position.y}
                  width={position.width}
                  height={position.height}
                  data-activity={activity.id}
                >
                  <div
                    className={`history-graph-node ${cameraAnchor.current === activity.id ? "is-camera-anchor" : ""} ${trackMethods ? "is-track" : ""} ${change ? "has-revision" : ""} ${!activity.parent_id && activity.id !== ungroupedId ? "is-question" : "is-activity"}${restored?.evidence === activity.id ? " is-returned" : ""}${selected === activity.id ? " is-selected" : ""}${arrival?.activity === activity.id ? " history-arrival" : arrival?.related?.includes(activity.id) ? " history-related-arrival" : ""}`}
                  >
                    {activity.id === ungroupedId ? (
                      <div className="history-graph-node-reading"><strong>{activity.title}</strong></div>
                    ) : <button
                      className="history-graph-node-reading"
                      draggable
                      onDragStart={event => writeResearchElementDrag(event.dataTransfer, research, {
                        kind: "activity", activity_id: activity.id, source: null,
                      })}
                      aria-pressed={selected === activity.id}
                      onClick={() => {
                        cameraAnchor.current = activity.id;
                        onSelect(activity.id);
                      }}
                    >
                      <strong>{activity.title}</strong>
                      {reading && reading !== activity.title.trim() && (
                        <p className={change ? "history-node-revision" : judgment ? "history-node-finding" : undefined}>
                          {judgment && <span className="history-node-kind">{change?.needs_review ? "待核实" : "判断"}</span>}
                          {reading}
                        </p>
                      )}
                    </button>}
                    {commonPrefix && <small className="history-track-outcome">{commonPrefix.replace(/\s+~\s+$/u, "")}</small>}
                    {methodLabels?.map(({ method, label, code }) => <button key={method.id} type="button" data-method={method.id}
                      className={`history-track-method${method.target?.kind === "job" && method.target.result_id && deliveredResults.has(method.target.result_id) ? " is-delivered" : ""}${restored?.evidence === method.id ? " is-returned" : ""}`}
                      title={method.title} aria-label={method.status + " " + method.title} disabled={!method.target}
                      onClick={() => openEvidence(method)}>
                      <span className={alignCodes ? "history-method-title" : undefined}>
                        {alignCodes && code ? <><span className="history-method-code">{code}</span> {label.slice(code.length).trimStart()}</> : label}
                      </span><small>{method.status}{method.target && <span className="history-row-arrow" aria-hidden="true">↗</span>}</small>
                    </button>)}
                    {(change || (children > 0 && !compact) || !!work?.length) && <div className="history-node-actions">
                    {change && <button type="button" className="history-graph-expand" aria-expanded={revisions.has(activity.id)}
                      onClick={() => { cameraAnchor.current = activity.id; setRevisions(old => {
                        const next = new Set(old); if (next.has(activity.id)) next.delete(activity.id); else next.add(activity.id); return next;
                      }); }}>{revisions.has(activity.id) ? "收起修订" : "查看修订"}</button>}
                    {children > 0 && !compact && (
                      <button
                        className="history-graph-expand"
                        aria-expanded={isExpanded}
                        aria-label={`${isExpanded ? "收起" : "展开"}${activity.title}的子活动`}
                        onClick={() => {
                          cameraAnchor.current = activity.id;
                          if (
                            isExpanded &&
                            selected &&
                            selected !== activity.id
                          ) {
                            let parent = graph.parentOf.get(selected);
                            while (parent && parent !== activity.id)
                              parent = graph.parentOf.get(parent);
                            if (parent) onSelect(activity.id);
                          }
                          setExpansion((old) =>
                            new Map(old).set(activity.id, !isExpanded),
                          );
                        }}
                      >
                        {isExpanded ? "− 收起" : `＋ ${children} 项工作`}
                      </button>
                    )}
                    {!!work?.length && (
                      <button type="button" className="history-graph-expand" aria-expanded={showWork}
                        aria-label={`${showWork ? "收起" : "展开"}${activity.title}的分析与成果`}
                        onClick={() => {
                          cameraAnchor.current = activity.id;
                          setExpandedWork(previous => {
                            const next = new Set(previous);
                            if (showWork) next.delete(activity.id); else next.add(activity.id);
                            return next;
                          });
                        }}>{showWork ? "▾" : "▸"} 分析与成果 · {work.length}</button>)}
                    </div>}
                    {change && revisions.has(activity.id) && <div className="history-inline-revision">
                      <small>此前判断</small><p>{change.previous_title || change.previous}</p>
                      {change.reason && <p title={change.reason}>{change.reason}</p>}
                      {change.record_id && <button type="button" onClick={() => onReadRelation(activity.id, change.record_id!)}>查看修订依据 ↗</button>}
                    </div>}
                      {showWork && !!work?.length && <ul className="history-node-work" aria-label={activity.title + "的成果"}
                        ref={list => { if (list && scroll.current.has(activity.id)) list.scrollTop = scroll.current.get(activity.id)!; }}
                        onScroll={e => scroll.current.set(activity.id, e.currentTarget.scrollTop)}>{work.map(node =>
                        <li key={node.id} className={restored?.evidence === node.id ? "is-returned" : undefined}><button type="button" title={node.title} onClick={() => openEvidence(node)}>
                          <span>{node.title}</span><span aria-hidden="true">↗</span>
                        </button></li>
                      )}</ul>}
                  </div>
                </foreignObject>
              );
            })}
        </g>
      </svg>
      {far && <ResearchIdeaOverview groups={groups} findings={findings}
        arrivalIds={new Set([arrival?.activity, ...(arrival?.related ?? [])].filter((v): v is string => !!v))}
        onZoom={zoomInto} onReason={onReadRelation} />}
      {!far && activeRelation && !chosenRelation && (
        <div className="history-edge-caption" aria-hidden="true">
          <span>{activeRelation.edge.label}</span>{" "}
          {activityTitle(activeRelation.edge.source)}{" "}
          {activeRelation.kind === "contrast" ? "↔" : "→"}{" "}
          {activityTitle(activeRelation.edge.target)}
        </div>
      )}
      {chosenRelation && (
        <div
          ref={relationPicker}
          className="history-relation-picker"
          role="dialog"
          aria-label={`选择${chosenRelation.edge.label}理由`}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.preventDefault();
              closeRelationChoice();
            }
          }}
        >
          <header>
            <strong>{chosenRelation.edge.label}的原理由</strong>
            <button onClick={closeRelationChoice} aria-label="关闭理由选择">
              ×
            </button>
          </header>
          {chosenRelation.relations.map((relation, index) => (
            <button
              key={`${relation.activity_id}:${relation.target_id}:${relation.record_id}:${index}`}
              data-reason={relation.record_id}
              onClick={() => {
                setRelationChoice(undefined);
                onReadRelation(relation.activity_id, relation.record_id);
              }}
            >
              <span>
                {
                  activities.find(
                    (activity) => activity.id === relation.target_id,
                  )?.title
                }{" "}
                →{" "}
                {
                  activities.find(
                    (activity) => activity.id === relation.activity_id,
                  )?.title
                }
              </span>
              <small>原理由 {index + 1}</small>
            </button>
          ))}
        </div>
      )}
      <div className="history-graph-tools" aria-label="图形视图">
        <button disabled={far} onClick={() => zoomBy(0.8)} aria-label="缩小历程图">
          −
        </button>
        <button onClick={() => zoomBy(1.25)} aria-label="放大历程图">
          ＋
        </button>
        <button onClick={fit}>适应画布</button>
      </div>
    </div>
  );
}
