import { Icon } from "../../shared/Icon";
import { useReaderPlace } from "../../shared/readerPlace";
import { navigateSpatialObjects, spatialObjectKeys } from "./spatialKeyboard";
import { formatNumber } from "../../shared/formatNumber";
import { useEffect, useMemo, useRef, useState } from "react";
import { geoGraticule10, geoNaturalEarth1, geoPath } from "d3-geo";
import { select } from "d3-selection";
import { availabilityColors } from "../../shared/scientificVisuals";
import { sectorPath } from "./languageMap";
import { SampleMapMarks, sampleLocations } from "./SampleMapMarks";
import {
  areaDetailZoom,
  areaPortraits,
  areaRingSegment,
} from "./areaPortraits";
import {
  readBasemap,
  basemapPaths,
  visibleBasemapLabels,
  type Basemap,
  type BasemapLabel,
} from "./basemap";
import "./basemap.css";
import "./member-explorer.css";
import "./area-portraits.css";
import {
  zoom,
  zoomIdentity,
  type ZoomBehavior,
  type D3ZoomEvent,
} from "d3-zoom";

/** Drawing data only: the caller supplies original object identities and domain states. */
export type RecordMapPoint = {
  key: string;
  language_id?: string;
  name: string;
  role: string;
  longitude: number;
  latitude: number;
  state: string;
  stateLabel: string;
  selected: boolean;
  muted: boolean;
  color?: string;
  /** Undefined retains object markers; null means the language-sector denominator is unknown. */
  sector?: number | null;
  eligible?: "yes" | "no" | "unknown";
  /** Installed Area of the actual object at this position. */
  area?: string;
  /** Original record counted in this Area, shared by all pairings of that record. */
  areaRecordKey?: string;
  /** Explicit composition contribution. The rendered sector is drawing geometry. */
  areaWeight?: number;
};
export type RecordMapViewport = { x: number; y: number; k: number };
export const worldViewport = (): RecordMapViewport => ({ x: 0, y: 0, k: 1 });
type MapCamera = {
  viewport: RecordMapViewport;
  size: { width: number; height: number };
  dockWidth: number;
};
type Nearby = { kind: "selected" } | { kind: "nearby" | "cluster"; anchor: string };
type NearbyPlace = { at?: Nearby; search: string; page: number };

export function recordMapProjection(
  width: number,
  height: number,
  dockWidth = 0,
) {
  return geoNaturalEarth1().fitExtent(
    [
      [24, 58],
      [Math.max(160, width - dockWidth - 24), Math.max(150, height - 48)],
    ],
    { type: "Sphere" },
  );
}

function nearbyKeys(
  point: RecordMapPoint, points: RecordMapPoint[],
  project: ReturnType<typeof recordMapProjection>, k: number,
) {
  const origin = project([point.longitude, point.latitude])!;
  return points.filter((p) => {
    const position = project([p.longitude, p.latitude])!;
    return Math.hypot(position[0] - origin[0], position[1] - origin[1]) * k <= 18;
  }).map((p) => p.key);
}

export function FrozenRecordMap({
  points: allPoints,
  placeKey,
  selectionMode,
  label,
  viewport: controlledViewport,
  onViewport: notifyViewport,
  onChoose,
  onSelection,
  groupNearby = false,
  dockWidth = 0,
  areaUnitLabel = "记录",
  areaWeightLabel = "按提供的贡献权重",
}: {
  points: RecordMapPoint[];
  placeKey?: string;
  /** For saved point inventories only. Area glyphs and weighted sectors have their own semantics. */
  groupNearby?: boolean;
  selectionMode?: "dim" | "isolate";
  label: string;
  viewport?: RecordMapViewport;
  onViewport?: (viewport: RecordMapViewport) => void;
  onChoose: (key: string, trigger: HTMLElement | SVGElement) => void;
  onSelection?: (
    keys: string[],
    operation: "replace" | "toggle",
    area?: string,
  ) => void;
  dockWidth?: number;
  areaUnitLabel?: string;
  areaWeightLabel?: string;
}) {
  const points = useMemo(
    () =>
      selectionMode === "isolate"
        ? allPoints.filter((point) => point.selected)
        : allPoints,
    [allPoints, selectionMode],
  );
  const frame = useRef<HTMLDivElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  const content = useRef<SVGGElement>(null);
  const markers = useRef<SVGGElement>(null);
  const placeLabels = useRef<SVGGElement>(null);
  const areas = useRef<SVGGElement>(null);
  const behavior = useRef<ZoomBehavior<SVGSVGElement, unknown> | null>(null);
  const [camera, rememberCamera] = useReaderPlace<MapCamera>("map:" + placeKey);
  const [neighbours, rememberNearby] = useReaderPlace<NearbyPlace>("nearby:" + placeKey);
  const [localViewport, setLocalViewport] = useState(
    () => (placeKey && camera ? camera.viewport : worldViewport()),
  );
  const viewport = controlledViewport ?? localViewport;
  // The projection is fitted to the pane. A former translation is meaningful
  // only in its former pixel geometry until the live frame is measured.
  const [size, setSize] = useState(() =>
    placeKey && camera ? camera.size : { width: 1000, height: 640 });
  const storeCamera = ({ x, y, k }: RecordMapViewport) => {
    if (placeKey) rememberCamera({ viewport: { x, y, k }, size, dockWidth });
  };
  const onViewport = (next: RecordMapViewport) => {
    storeCamera(next);
    if (!controlledViewport) setLocalViewport(next);
    notifyViewport?.(next);
  };
  const callbacks = useRef({ onViewport, onChoose, onSelection });
  callbacks.current = { onViewport, onChoose, onSelection };
  const currentBasemap = useRef<Basemap | undefined>(undefined);
  const currentViewport = useRef(viewport);
  const restoring = useRef(false);
  const [detailZoom, setDetailZoom] = useState(viewport.k >= areaDetailZoom);
  const [basemap, setBasemap] = useState<Basemap>();
  currentBasemap.current = basemap;
  const [landError, setLandError] = useState(false);
  const [retry, setRetry] = useState(0);
  const [search, setSearch] = useState(neighbours?.search ?? "");
  const [page, setPage] = useState(neighbours?.page ?? 0);
  const overlapTrigger = useRef<HTMLElement | SVGElement | null>(null);
  const overlapClose = useRef<HTMLButtonElement>(null);
  const projection = useMemo(
    () => recordMapProjection(size.width, size.height, dockWidth),
    [size, dockWidth],
  );
  const oldDock = placeKey && camera ? camera.dockWidth : dockWidth;
  const previousGeometry = useRef({
    projection: oldDock === dockWidth ? projection : recordMapProjection(size.width, size.height, oldDock),
    size, dockWidth: oldDock,
  });
  useEffect(() => {
    const old = previousGeometry.current;
    previousGeometry.current = { projection, size, dockWidth };
    if (old.projection === projection || (viewport.k === 1 && !viewport.x && !viewport.y)) return;
    // A D3 translation is measured in screen pixels. Keep the same geographic
    // point at the centre as the underlying projection is fitted to a new pane.
    const ratio = projection.scale() / old.projection.scale();
    const translate = (axis: 0 | 1, offset: number, before: number, after: number) =>
      after / 2 - viewport.k * projection.translate()[axis] -
      (before / 2 - offset - viewport.k * old.projection.translate()[axis]) * ratio;
    callbacks.current.onViewport({
      x: translate(0, viewport.x, old.size.width - old.dockWidth, size.width - dockWidth),
      y: translate(1, viewport.y, old.size.height, size.height),
      k: viewport.k,
    });
  }, [projection]);
  const path = geoPath(projection);
  const basePaths = useMemo(
    () => (basemap ? basemapPaths(basemap, projection) : undefined),
    [basemap, projection],
  );
  const canSelect = onSelection !== undefined;
  const portraits = useMemo(
    () =>
      canSelect
        ? areaPortraits(points, projection, size.width - dockWidth, size.height)
        : [],
    [canSelect, points, projection, size, dockWidth],
  );
  const areaOverview = portraits.length > 0 && !detailZoom;
  const locations = useMemo(() => groupNearby && !areaOverview
    ? sampleLocations(points, projection, viewport.k) : undefined,
    [groupNearby, areaOverview, points, projection, viewport.k]);
  const representedPoints = useMemo(
    () =>
      new Set(
        portraits.flatMap((area) => area.points.map((point) => point.key)),
      ),
    [portraits],
  );
  const selectedKeys = points
    .filter((point) => point.selected)
    .map((point) => point.key);
  const hasSelection = selectedKeys.length > 0;
  const anchor = useRef(neighbours?.at);
  const [overlap, setOverlap] = useState<string[]>(() => {
    const at = anchor.current;
    if (!at) return [];
    if (at.kind === "selected") return selectedKeys;
    if (at.kind === "cluster") return locations?.find((group) =>
      group.points.some((p) => p.key === at.anchor))?.points.map((p) => p.key) ?? [];
    const point = points.find((p) => p.key === at.anchor);
    return point ? nearbyKeys(point, points, projection, viewport.k) : [];
  });
  useEffect(() => {
    if (!placeKey || (!overlap.length && !anchor.current)) return;
    if (!overlap.length) {
      anchor.current = undefined;
      rememberNearby({ search: "", page: 0 });
    } else rememberNearby({ at: anchor.current, search, page });
  }, [overlap, search, page, rememberNearby, placeKey]);
  const openOverlap = (at: Nearby, keys: string[], trigger: HTMLElement | SVGElement) => {
    overlapTrigger.current = trigger;
    anchor.current = at;
    setPage(0);
    setSearch("");
    setOverlap(keys);
  };

  useEffect(() => {
    const measure = () => {
      const rect = frame.current?.getBoundingClientRect();
      if (rect && rect.width > 0 && rect.height > 0) {
        setSize((old) =>
          old.width === rect.width && old.height === rect.height
            ? old
            : { width: rect.width, height: rect.height },
        );
      }
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    if (frame.current) observer.observe(frame.current);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    const abort = new AbortController();
    setLandError(false);
    void readBasemap(abort.signal)
      .then((value) => {
        if (!abort.signal.aborted) setBasemap(value);
      })
      .catch(() => {
        if (!abort.signal.aborted) setLandError(true);
      });
    return () => abort.abort();
  }, [retry]);

  // D3 owns object markers and live zoom transforms. React renders the Area glyphs and panels.
  useEffect(() => {
    const node = svg.current!;
    const selection = select(node);
    const redraw = (event: D3ZoomEvent<SVGSVGElement, unknown>) => {
      currentViewport.current = event.transform;
      // A wheel gesture can still be waiting for D3's delayed end event
      // when the user follows a link or closes this work page.
      if (!restoring.current && event.sourceEvent) storeCamera(event.transform);
      setDetailZoom(event.transform.k >= areaDetailZoom);
      select(content.current!).attr("transform", event.transform.toString());
      select(areas.current!)
        .selectAll(".member-area-icon, .sample-map-mark")
        .attr("transform", `scale(${1 / event.transform.k})`);
      const visible = currentBasemap.current
        ? visibleBasemapLabels(
            currentBasemap.current,
            projection,
            event.transform,
            size.width - dockWidth,
            size.height,
          )
        : new Set<string>();
      select(placeLabels.current!)
        .selectAll<SVGTextElement, BasemapLabel>("text")
        .attr("font-size", 11 / event.transform.k)
        .attr("stroke-width", 3 / event.transform.k)
        .style("display", (label) => (visible.has(label.key) ? null : "none"));
      select(markers.current!)
        .selectAll<SVGGElement, RecordMapPoint>("g.member-map-object")
        .attr("transform", (d) => {
          const p = projection([d.longitude, d.latitude])!;
          return `translate(${p[0]},${p[1]}) scale(${1 / event.transform.k})`;
        });
    };
    const controller = zoom<SVGSVGElement, unknown>()
      .extent([
        [0, 0],
        [size.width, size.height],
      ])
      .scaleExtent([1, 16])
      .clickDistance(5)
      .filter((event) => !event.button && event.type !== "dblclick")
      .on("zoom.records", redraw)
      .on("end.records", (event: D3ZoomEvent<SVGSVGElement, unknown>) => {
        if (!restoring.current)
          callbacks.current.onViewport({
            x: event.transform.x,
            y: event.transform.y,
            k: event.transform.k,
          });
      });
    behavior.current = controller;
    selection.call(controller).on("dblclick.zoom", null);
    restoring.current = true;
    selection.call(
      controller.transform,
      zoomIdentity
        .translate(currentViewport.current.x, currentViewport.current.y)
        .scale(currentViewport.current.k),
    );
    restoring.current = false;
    return () => {
      selection.on(".zoom", null);
      controller.on(".records", null);
      behavior.current = null;
    };
  }, [projection, size]);

  useEffect(() => {
    const activate = (
      event: MouseEvent | KeyboardEvent,
      point: RecordMapPoint,
    ) => {
      const coincident = locations ? [point.key] : nearbyKeys(point, points, projection, currentViewport.current.k);
      if (callbacks.current.onSelection) {
        callbacks.current.onSelection(
          [point.key],
          event.shiftKey || event.ctrlKey || event.metaKey
            ? "toggle"
            : "replace",
        );
      }
      if (locations && callbacks.current.onSelection) {
        setOverlap([]);
        return;
      }
      if (coincident.length > 1 || callbacks.current.onSelection) {
        openOverlap({ kind: "nearby", anchor: point.key }, coincident, event.currentTarget as SVGElement);
      } else
        callbacks.current.onChoose(
          point.key,
          event.currentTarget as SVGElement,
        );
    };
    // An Area glyph already represents its members. Mount their individual marks at detail zoom.
    const visiblePoints = areaOverview
      ? points.filter((point) => point.selected && !representedPoints.has(point.key))
      : locations ? locations.flatMap(s => s.points.length === 1 ? s.points : []) : points;
    const previousFocus = document.activeElement;
    const markerHadFocus = markers.current?.contains(previousFocus);
    const joined = select(markers.current!)
      .selectAll<SVGGElement, RecordMapPoint>("g.member-map-object")
      .data(visiblePoints, (d) => d.key)
      .join((enter) => {
        const group = enter.append("g").attr("class", "member-map-object");
        group.append("path");
        group.append("circle").attr("class", "member-sector-outline");
        group
          .append("text")
          .attr("class", "member-sector-status")
          .attr("x", 7)
          .attr("y", -5);
        group.append("title");
        return group;
      });
    joined
      .attr("data-object-key", (d) => d.key)
      .attr("data-language-id", (d) => d.language_id ?? null)
      .attr("data-role", (d) => d.role)
      .attr("role", "button")
      .attr("tabindex", -1)
      .attr(
        "aria-label",
        (d) =>
          `${d.role === "language" ? "语言" : d.role === "society" ? "社会" : "对象类型未知"} · ${d.name} · ${d.stateLabel}`,
      )
      .attr("aria-pressed", (d) => String(d.selected))
      .attr("data-eligibility", (d) => d.eligible ?? null)
      .style("opacity", (d) => {
        const availabilityOpacity =
          d.eligible === "no"
            ? 0.22
            : d.eligible === "unknown"
              ? 0.65
              : d.muted
                ? 0.35
                : 1;
        if (hasSelection && !d.selected)
          return (
            (d.sector === undefined && d.eligible === undefined
              ? 1
              : availabilityOpacity) * 0.15
          );
        return d.sector === undefined && d.eligible === undefined
          ? null
          : availabilityOpacity;
      })
      .attr("transform", (d) => {
        const p = projection([d.longitude, d.latitude])!;
        return `translate(${p[0]},${p[1]}) scale(${1 / currentViewport.current.k})`;
      })
      .on("click.records", activate)
      .on("keydown.records", (event: KeyboardEvent, d) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          event.stopPropagation();
          activate(event, d);
        }
      });
    joined
      .select("path")
      .attr(
        "class",
        (d) =>
          `member-point ${d.state} ${!d.selected && d.muted ? "muted" : ""}`,
      )
      .attr("data-role", (d) => d.role)
      .attr("d", (d) =>
        d.sector !== undefined
          ? sectorPath(d.sector)
          : d.role === "society"
            ? "M-4.5,-4.5h9v9h-9Z"
            : "M4.5,0A4.5,4.5 0 1,1 -4.5,0A4.5,4.5 0 1,1 4.5,0",
      )
      .style("fill", (d) => d.color ?? null)
      .style("stroke", (d) => (d.sector !== undefined ? "none" : d.color === availabilityColors.unavailable ? availabilityColors.unavailableInk : null))
      .style("opacity", (d) => (d.sector !== undefined ? 1 : null));
    joined
      .select("circle.member-sector-outline")
      .attr("r", 5.5)
      .style("display", (d) => (d.sector === undefined ? "none" : null))
      .style("stroke", (d) => d.color === availabilityColors.unavailable ? availabilityColors.unavailableInk : d.color ?? null)
      .attr("stroke-width", 1.3);
    joined
      .select("text.member-sector-status")
      .text((d) =>
        d.sector === null ||
        (d.sector !== undefined && d.eligible === "unknown")
          ? "?"
          : "",
      );
    joined
      .select("title")
      .text(
        (d) =>
          `${d.name} · ${d.stateLabel} · 经度 ${formatNumber(d.longitude)} / 纬度 ${formatNumber(d.latitude)}`,
      );
    if (markerHadFocus && !previousFocus?.isConnected) svg.current?.focus({ preventScroll: true });
    // Exiting keys are removed by join; continuing keys retain focus and DOM identity.
    return () => {
      joined.on(".records", null);
    };
  }, [points, projection, areaOverview, hasSelection, representedPoints, locations]);

  useEffect(() => {
    if (!behavior.current) return;
    restoring.current = true;
    select(svg.current!).call(
      behavior.current.transform,
      zoomIdentity.translate(viewport.x, viewport.y).scale(viewport.k),
    );
    restoring.current = false;
  }, [viewport, projection]);
  useEffect(() => {
    const visible = basemap
      ? visibleBasemapLabels(
          basemap,
          projection,
          viewport,
          size.width - dockWidth,
          size.height,
        )
      : new Set<string>();
    select(placeLabels.current!)
      .selectAll<SVGTextElement, BasemapLabel>("text")
      .data(basemap?.labels ?? [], (label) => label.key)
      .join("text")
      .attr("class", "basemap-label")
      .attr("x", (label) => projection([label.longitude, label.latitude])![0])
      .attr("y", (label) => projection([label.longitude, label.latitude])![1])
      .attr("font-size", 11 / viewport.k)
      .attr("stroke-width", 3 / viewport.k)
      .style("display", (label) => (visible.has(label.key) ? null : "none"))
      .text((label) => label.name);
  }, [basemap, projection, viewport, size, dockWidth]);
  const overlaps = points.filter((p) => overlap.includes(p.key));
  const matching = overlaps.filter((p) =>
    `${p.name} ${p.role} ${p.stateLabel}`
      .toLocaleLowerCase()
      .includes(overlaps.length > 8 ? search.toLocaleLowerCase() : ""),
  );
  const lastPage = Math.max(0, Math.ceil(matching.length / 8) - 1);
  const currentPage = Math.min(page, lastPage);
  const rows = matching.slice(currentPage * 8, currentPage * 8 + 8);
  useEffect(() => {
    if (overlap.length && overlapTrigger.current) overlapClose.current?.focus({ preventScroll: true });
  }, [overlap]);
  const closeOverlap = () => {
    setOverlap([]);
    const trigger = overlapTrigger.current;
    if (trigger?.isConnected && trigger.getAttribute("aria-hidden") !== "true")
      trigger.focus();
    else svg.current?.focus();
  };
  const scale = (factor: number) => {
    if (behavior.current)
      select(svg.current!).call(behavior.current.scaleBy, factor, [
        (size.width - dockWidth) / 2,
        size.height / 2,
      ]);
  };
  const reset = () => {
    if (behavior.current)
      select(svg.current!).call(behavior.current.transform, zoomIdentity);
  };
  const locatePoints = (items: RecordMapPoint[]) => {
    if (!behavior.current || !items.length) return;
    let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity;
    for (const point of items) {
      const [x, y] = projection([point.longitude, point.latitude])!;
      left = Math.min(left, x);
      right = Math.max(right, x);
      top = Math.min(top, y);
      bottom = Math.max(bottom, y);
    }
    const width = size.width - dockWidth;
    const k = Math.max(1, Math.min(12, (width - 112) / (right - left || 1), (size.height - 136) / (bottom - top || 1)));
    setOverlap([]);
    svg.current!.focus({preventScroll:true});
    select(svg.current!).call(behavior.current.transform, zoomIdentity
      .translate((width - (left + right) * k) / 2, (size.height - (top + bottom) * k) / 2 + 10).scale(k));
  };
  const zoomToArea = ([x, y]: [number, number]) => {
    if (!behavior.current) return;
    const k = 3;
    svg.current!.focus();
    select(svg.current!).call(
      behavior.current.transform,
      zoomIdentity
        .translate(
          (size.width - dockWidth) / 2 - x * k,
          size.height / 2 - y * k,
        )
        .scale(k),
    );
  };
  const areaBasis = portraits[0]?.weighted
    ? areaWeightLabel
    : "按不同原始记录计数";
  return (
    <div className="member-map" data-selection-mode={selectionMode} data-group-nearby={groupNearby || undefined}
      data-detail={detailZoom || undefined} ref={frame}>
      <svg
        ref={svg}
        viewBox={`0 0 ${size.width} ${size.height}`}
        role="group"
        aria-label={label}
        aria-description={spatialObjectKeys}
        data-area-overview={areaOverview || undefined}
        tabIndex={0}
        onKeyDown={(event) => {
          if (navigateSpatialObjects(event)) return;
          if (event.target !== event.currentTarget || !behavior.current) return;
          const pan = {
            ArrowLeft: [40, 0],
            ArrowRight: [-40, 0],
            ArrowUp: [0, 40],
            ArrowDown: [0, -40],
          }[event.key];
          if (pan) {
            event.preventDefault();
            select(svg.current!).call(
              behavior.current.translateBy,
              pan[0] / currentViewport.current.k,
              pan[1] / currentViewport.current.k,
            );
          } else if (["+", "=", "-", "0"].includes(event.key)) {
            event.preventDefault();
            event.key === "0"
              ? reset()
              : scale(event.key === "-" ? 1 / 1.5 : 1.5);
          }
        }}
      >
        <desc>
          拖动平移，滚轮缩放；使用缩放按钮，或聚焦地图后方向键平移，加减键缩放，0
          复位。语言记录视图使用圆和权重扇形，其他记录视图圆表示语言、方表示社会。
          {portraits.length > 0 &&
            "具名地区圆环显示本图可定位记录的组成，聚焦地区后按加号可查看原始点位。"}
        </desc>
        <rect
          width={size.width}
          height={size.height}
          className="member-ocean"
        />
        <g ref={content}>
          <path
            d={path({ type: "Sphere" }) ?? undefined}
            className="member-world"
          />
          {basePaths &&
            Object.entries(basePaths).map(([layer, d]) => (
              <path key={layer} d={d} className={`basemap-${layer}`} />
            ))}
          <path
            d={path(geoGraticule10()) ?? undefined}
            className="member-graticule"
            fill="none"
          />
          <g ref={placeLabels} aria-hidden="true" />
          <g ref={markers} className="member-map-markers" />
          <g ref={areas}>
            {locations && <SampleMapMarks locations={locations} viewport={viewport}
              width={size.width - dockWidth} height={size.height} onOpen={(keys, trigger) => {
                openOverlap({ kind: "cluster", anchor: keys[0] }, keys, trigger);
              }} />}
            {areaOverview &&
              portraits.map((area) => {
                const [x, y] = area.position;
                const [dx, dy] = [area.anchor[0] - x, area.anchor[1] - y];
                const count = formatNumber(area.records);
                const description = `${area.name} · 本图可定位${areaUnitLabel} ${count}`;
                const selected = area.points.filter((point) => point.selected);
                const selectedRecords = new Set(
                  selected.map((point) => point.areaRecordKey ?? point.key),
                ).size;
                const selectionCount = `${formatNumber(selectedRecords)}/${count}`;
                const countText = hasSelection ? selectionCount : count;
                const countWidth = (area.radius - 7) * 2 - 2;
                const basisDescription = hasSelection
                  ? `${areaBasis} · 选中${areaUnitLabel} ${selectionCount}`
                  : areaBasis;
                const state =
                  selected.length === 0
                    ? "false"
                    : selected.length === area.points.length
                      ? "true"
                      : "mixed";
                const activate = (event: {
                  shiftKey: boolean;
                  ctrlKey: boolean;
                  metaKey: boolean;
                }) => {
                  onSelection?.(
                    area.points.map((point) => point.key),
                    event.shiftKey || event.ctrlKey || event.metaKey
                      ? "toggle"
                      : "replace",
                    area.name,
                  );
                  setOverlap([]);
                };
                const total = area.segments.reduce(
                  (sum, segment) => sum + segment.value,
                  0,
                );
                let offset = 0;
                return (
                  <g
                    key={area.name}
                    className="member-map-area"
                    data-area={area.name}
                    data-dimmed={
                      (hasSelection && selected.length === 0) || undefined
                    }
                    transform={`translate(${x},${y})`}
                    role="button"
                    tabIndex={-1}
                    aria-label={description}
                    aria-description={basisDescription}
                    aria-pressed={state}
                    onClick={activate}
                    onDoubleClick={() => zoomToArea(area.anchor)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        activate(event);
                      } else if (event.key === "+" || event.key === "=") {
                        event.preventDefault();
                        zoomToArea(area.anchor);
                      }
                    }}
                  >
                    <title>{`${description} · ${basisDescription}${total === 0 ? " · 合计贡献为零" : ""} · 点击选择，双击查看点位`}</title>
                    <line className="member-area-leader" x2={dx} y2={dy} />
                    <g
                      className="member-area-icon"
                      transform={`scale(${1 / currentViewport.current.k})`}
                    >
                      <circle
                        className="member-area-body"
                        r={area.radius + 3}
                      />
                      {area.segments.map(({ color, value }) => {
                        const start = offset / total;
                        offset += value;
                        return (
                          <path
                            key={color}
                            className="member-area-segment"
                            d={areaRingSegment(
                              area.radius,
                              start,
                              offset / total,
                            )}
                            fill={color}
                            fillRule="evenodd"
                          />
                        );
                      })}
                      <text
                        className="member-area-count"
                        y="4"
                        textLength={
                          countText.length * 6 > countWidth
                            ? countWidth
                            : undefined
                        }
                        lengthAdjust="spacingAndGlyphs"
                      >
                        {countText}
                      </text>
                      {area.showLabel && (
                        <text
                          className="member-area-label"
                          y={area.radius + 15}
                        >
                          {area.lines.map((line, index) => (
                            <tspan key={index} x={0} dy={index === 0 ? 0 : 12}>
                              {line}
                            </tspan>
                          ))}
                        </text>
                      )}
                    </g>
                  </g>
                );
              })}
          </g>
        </g>
      </svg>
      <div className="member-map-navigation" aria-label="地图视野">
        <button
          type="button"
          aria-label="地图放大"
          title="放大地图"
          onClick={() => scale(1.5)}
        >
          <Icon name="plus" size={15} />
        </button>
        <button
          type="button"
          aria-label="地图缩小"
          title="缩小地图"
          onClick={() => scale(1 / 1.5)}
        >
          <Icon name="minus" size={15} />
        </button>
        <button type="button" onClick={reset}>
          全球
        </button>
        {groupNearby && hasSelection && <button type="button"
          onClick={() => locatePoints(points.filter(p => p.selected))}>定位选区</button>}
        {onSelection && hasSelection && (
          <button
            type="button"
            className="member-map-selection-count"
            title="查看所选地图点；同一语言可有多个记录或贡献点"
            onClick={(event) => {
              openOverlap({ kind: "selected" }, selectedKeys, event.currentTarget);
            }}
          >
            高亮 {selectedKeys.length} 个地图点
          </button>
        )}
      </div>
      {groupNearby && !areaOverview && <span className="map-inventory">
        {selectionMode === "isolate" ? "分支内 " : ""}{points.length} 个地图点
        {locations && locations.length < points.length && " · 数字表示附近点数"}
      </span>}
      {areaOverview && hasSelection && (
        <span className="member-area-key">
          圈内为选中数 / 本区可定位总数。色环{areaBasis}。
        </span>
      )}
      <span className="member-map-credit">
        <a href="/map-source.txt" target="_blank" rel="noreferrer">
          Natural Earth
        </a>
      </span>
      {landError && (
        <div className="member-map-error" role="alert">
          底图未读到；对象位置仍可查看。
          <button onClick={() => setRetry((v) => v + 1)}>重试底图</button>
        </div>
      )}
      {overlaps.length > 0 && (
        <div
          className="member-map-overlap"
          role="group"
          aria-label="重合位置对象"
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.stopPropagation();
              closeOverlap();
            }
          }}
        >
          <header>
            <strong>{groupNearby ? `核对 ${overlaps.length} 个地图点` : `此处 ${overlaps.length} 个对象`}</strong>
            {groupNearby && <button onClick={() => locatePoints(overlaps)}>放大位置</button>}
            <button
              ref={overlapClose}
              onClick={closeOverlap}
              aria-label="关闭重合对象"
            >
              ×
            </button>
          </header>
          {!groupNearby && <small className="member-map-overlap-types">
            {overlaps.filter((p) => p.role === "language").length} 语言 ·{" "}
            {overlaps.filter((p) => p.role === "society").length} 社会
            {overlaps.some((p) => p.role !== "language" && p.role !== "society")
              ? ` · ${overlaps.filter((p) => p.role !== "language" && p.role !== "society").length} 其他对象`
              : ""}
          </small>}
          {overlaps.length > 8 && (
            <input
              aria-label="查找附近对象"
              placeholder="查找对象"
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
                setPage(0);
              }}
            />
          )}
          <div className="member-map-overlap-rows">
            {rows.map((p) => (
              <div
                className="member-map-overlap-row"
                data-language-id={p.language_id}
                key={p.key}
                data-role={p.role}
                data-state={p.state}
              >
                {onSelection && (
                  <label
                    title={`${p.role === "society" ? "社会" : "语言"} · ${p.name} · ${p.stateLabel}`}
                  >
                    <input
                      type="checkbox"
                      aria-label={`选择 ${p.name}`}
                      checked={p.selected}
                      onChange={() => onSelection([p.key], "toggle")}
                    />
                    <span>
                      {p.name} · {p.stateLabel}
                    </span>
                  </label>
                )}
                <button
                  key={p.key}
                  type="button"
                  onClick={() => {
                    const target = select(markers.current!)
                      .selectAll<SVGGElement, RecordMapPoint>(
                        "g.member-map-object",
                      )
                      .filter((point) => point.key === p.key)
                      .node();
                    const trigger = [target, overlapTrigger.current].find(
                      (node) =>
                        node?.isConnected &&
                        node.getAttribute("aria-hidden") !== "true",
                    );
                    callbacks.current.onChoose(p.key, trigger ?? svg.current!);
                    setOverlap([]);
                  }}
                >
                  {groupNearby ? "单选" : onSelection ? "查看" : `${p.name} · ${p.stateLabel}`}
                </button>
              </div>
            ))}
          </div>
          {matching.length === 0 && <small>无匹配对象</small>}
          {matching.length > 8 && (
            <footer>
              <button
                type="button"
                aria-label="上一页附近对象"
                disabled={currentPage === 0}
                onClick={() => setPage(currentPage - 1)}
              >
                ‹
              </button>
              <span>
                {currentPage + 1} / {lastPage + 1} · {matching.length} 项
              </span>
              <button
                type="button"
                aria-label="下一页附近对象"
                disabled={currentPage === lastPage}
                onClick={() => setPage(currentPage + 1)}
              >
                ›
              </button>
            </footer>
          )}
        </div>
      )}
    </div>
  );
}
