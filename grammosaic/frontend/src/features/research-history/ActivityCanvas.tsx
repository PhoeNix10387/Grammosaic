import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { select } from "d3-selection";
import {
  zoom,
  zoomIdentity,
  type ZoomBehavior,
  type ZoomTransform,
} from "d3-zoom";
import { writeResearchElementDrag } from "../../shared/ResearchElement";
import { activityGraph, type Activity, type ActivityArrival } from "./researchHistoryProjection";
import { layoutActivityGraph } from "./researchHistoryLayout";
import type { PathNode } from "../../shared/api/workspace";
import type { PathPosition } from "./researchPathLayout";

export type ActivityWorkNode = PathNode & {
  sourceTaskId?: string | null;
  sourceQuestion?: string | null;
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
  workByActivity,
  onOpenWork,
  onOpenTask,
}: {
  research: string;
  activities: Activity[];
  arrival?: ActivityArrival;
  selected?: string;
  onSelect: (id: string) => void;
  workByActivity: ReadonlyMap<string, ActivityWorkNode[]>;
  onOpenWork: (node: PathNode) => void;
  onOpenTask?: (taskId: string) => void;
  onReadRelation: (activityId: string, recordId: string) => void;
}) {
  const arrivalKey = arrival?.key;
  const relatedKey = JSON.stringify(arrival?.related ?? []);
  const openedArrival = useRef("");
  const [expansion, setExpansion] = useState(new Map<string, boolean>());
  const cameraAnchor = useRef<string>(undefined);
  const graph = useMemo(
    () => activityGraph(activities, expansion),
    [activities, expansion],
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
  const previous = useRef(new Map<string, PathPosition>());
  const [expandedWork, setExpandedWork] = useState(new Set<string>());
  const workRows = useMemo(() => new Map([...workByActivity].map(([id, entries]) =>
    [id, expandedWork.has(id) ? entries.length : 0])), [workByActivity, expandedWork]);
  const layout = useMemo(
    () => layoutActivityGraph(graph, previous.current, workRows),
    [graph, workRows],
  );
  const svg = useRef<SVGSVGElement>(null);
  const viewport = useRef<SVGGElement>(null);
  const host = useRef<HTMLDivElement>(null);
  const behavior = useRef<ZoomBehavior<SVGSVGElement, unknown> | null>(null);
  const transform = useRef<ZoomTransform>(zoomIdentity);
  const [size, setSize] = useState({ width: 1000, height: 540 });
  const marker = useId().replaceAll(":", "");
  const lastSelection = useRef<string>(undefined);
  const lastArrival = useRef<string>(undefined);
  const lastCameraSize = useRef(size);
  const measuredSize = useRef(size);
  const hasCamera = useRef(false);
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
        (size.width - graphWidth * scale) / 2 - minX * scale,
        (size.height - graphHeight * scale) / 2 - minY * scale,
      )
      .scale(scale);
  }
  function fit() {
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
          event.type === "wheel" ||
          (!event.button &&
            !(
              event.target instanceof Element &&
              event.target.closest('button, [role="button"]')
            )),
      )
      .on("zoom", (event) => {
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
  }, [size.width, size.height]);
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
    if (!hasCamera.current && initial) {
      const fitted = fitTransform(20);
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
      let dx = revealOffset(left, right, size.width);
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
    if (arrivalKey && lastArrival.current !== arrivalKey && focus &&
        !window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      svg.current.querySelectorAll(".history-arrival, .history-related-arrival").forEach(node => node.animate?.(
        [{ backgroundColor: "var(--color-selected-surface)", opacity: 0.72 }, { opacity: 1 }],
        { duration: 850, easing: "ease-out" },
      ));
    }
    lastCameraSize.current = size;
    hasCamera.current = true;
    lastSelection.current = selected;
    lastArrival.current = arrivalKey;
    if (next !== transform.current)
      select(svg.current).call(behavior.current.transform, next);
  }, [graph.groups, positions, selected, selectionAnchor, size, arrivalKey]);
  function zoomBy(factor: number) {
    if (svg.current && behavior.current)
      select(svg.current).call(behavior.current.scaleBy, factor);
  }
  return (
    <div ref={host} className="history-activity-canvas">
      <svg
        ref={svg}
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
              stroke="var(--color-primary)"
              strokeWidth="1.6"
            />
          </marker>
        </defs>
        <g ref={viewport}>
          {activities.map((activity) => {
            const parent = positions.get(activity.id);
            if (!parent || !graph.expanded.has(activity.id)) return null;
            const children = (graph.childrenOf.get(activity.id) ?? [])
              .map(({ id }) => positions.get(id))
              .filter((position): position is PathPosition => !!position);
            if (!children.length || graph.parentOf.has(activity.id))
              return null;
            const bounds = [parent, ...children];
            const x = Math.min(...bounds.map((position) => position.x)) - 14;
            const y = Math.min(...bounds.map((position) => position.y)) - 14;
            return (
              <rect
                key={activity.id}
                className="history-graph-group"
                aria-label={`${activity.title}及其子活动`}
                x={x}
                y={y}
                width={
                  Math.max(
                    ...bounds.map((position) => position.x + position.width),
                  ) -
                  x +
                  14
                }
                height={
                  Math.max(
                    ...bounds.map((position) => position.y + position.height),
                  ) -
                  y +
                  14
                }
                rx="15"
              />
            );
          })}
          <g>
            {orderedEdges.map((item) => {
              const { edge, kind, relations } = item;
              const related = incident(edge);
              return (
                <g key={edge.id}>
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
                    className={`history-graph-node${selected === activity.id ? " is-selected" : ""}${arrival?.activity === activity.id ? " history-arrival" : arrival?.related?.includes(activity.id) ? " history-related-arrival" : ""}`}
                  >
                    <button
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
                      {activity.reviewed_change
                        ? <p className="history-node-revision">复核后 · {activity.reviewed_change.title}</p>
                        : activity.question && <p>{activity.question}</p>}
                    </button>
                    {children > 0 && (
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
                    {work?.length ? <>
                      <button type="button" className="history-graph-expand" aria-expanded={showWork}
                        aria-label={`${showWork ? "收起" : "展开"}${activity.title}的分析与成果`}
                        onClick={() => {
                          cameraAnchor.current = activity.id;
                          setExpandedWork(previous => {
                            const next = new Set(previous);
                            if (showWork) next.delete(activity.id); else next.add(activity.id);
                            return next;
                          });
                        }}>{showWork ? "▾" : "▸"} 分析与成果 · {work.length}</button>
                      {showWork && <ul className="history-node-work">{work.map(node =>
                        <li key={node.id}><button type="button" title={node.title} onClick={() => onOpenWork(node)}>
                          <span>{node.title}</span><span aria-hidden="true">↗</span>
                        </button>
                        {node.sourceTaskId && onOpenTask && (
                          <button type="button" className="history-work-origin"
                            title={node.sourceQuestion || "查看来源对话"}
                            aria-label={`查看「${node.title}」的来源对话`}
                            onClick={() => onOpenTask(node.sourceTaskId!)}>
                            来源 · {node.sourceQuestion || "查看对话"}
                          </button>
                        )}</li>
                      )}</ul>}
                    </> : null}
                  </div>
                </foreignObject>
              );
            })}
        </g>
      </svg>
      {activeRelation && !chosenRelation && (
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
        <button onClick={() => zoomBy(0.8)} aria-label="缩小历程图">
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
