import {
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
} from "react";
import { Icon, type IconName } from "../../shared/Icon";

const positionKey = "grammosaic.work-hud.position";
const edge = 12;
const detailsGap = 8;
const dragThreshold = 5;
const keyboardStep = 16;

type Point = { x: number; y: number };
type Frame = {
  width: number;
  height: number;
  barWidth: number;
  barHeight: number;
  detailsWidth: number;
  dock?: Point;
};

function dockCenter(bar?: HTMLElement | null): Point | undefined {
  if (!bar?.closest(".study-work-status .research-work-status:not([data-moved])"))
    return;
  const { left, top, width, height } = bar.getBoundingClientRect();
  if (width && height) return { x: left + width / 2, y: top + height / 2 };
}

function readPosition(): Point | undefined {
  try {
    const value: unknown = JSON.parse(
      localStorage.getItem(positionKey) ?? "null",
    );
    if (
      value &&
      typeof value === "object" &&
      "x" in value &&
      "y" in value &&
      typeof value.x === "number" &&
      Number.isFinite(value.x) &&
      typeof value.y === "number" &&
      Number.isFinite(value.y)
    )
      return { x: value.x, y: value.y };
  } catch {
    // The HUD works even if browser storage is unavailable.
  }
}

function readFrame(
  bar?: HTMLElement | null,
  details?: HTMLElement | null,
): Frame {
  return {
    width: document.documentElement.clientWidth || window.innerWidth,
    height: document.documentElement.clientHeight || window.innerHeight,
    barWidth: bar?.offsetWidth ?? 0,
    barHeight: bar?.offsetHeight ?? 0,
    detailsWidth: details?.offsetWidth ?? 0,
    dock: details ? dockCenter(bar) : undefined,
  };
}

function fitCenter(
  center: number,
  length: number,
  size: number,
  startEdge = edge,
) {
  const min = Math.min(length / 2, size / 2 + startEdge);
  const max = Math.max(length / 2, length - size / 2 - edge);
  return Math.max(min, Math.min(center, max));
}

function fitPosition(point: Point, frame: Frame, leftEdge: number): Point {
  return {
    x: fitCenter(point.x, frame.width, frame.barWidth, leftEdge),
    y: fitCenter(point.y, frame.height, frame.barHeight),
  };
}

const keyOffsets: Record<string, Point> = {
  ArrowLeft: { x: -keyboardStep, y: 0 },
  ArrowRight: { x: keyboardStep, y: 0 },
  ArrowUp: { x: 0, y: -keyboardStep },
  ArrowDown: { x: 0, y: keyboardStep },
};

const compactIcons: Record<string, IconName> = {
  queued: "history",
  waiting: "pause",
  stopped: "stop",
  completed: "check",
  failed: "close",
  unknown: "info",
};

/** One viewport anchor for the bar and its circular control, across portal moves. */
export function FloatingWorkHud({
  state,
  compactLabel,
  compactStatus,
  compactAttention,
  needsAnswer,
  detailsId,
  details,
  onCloseDetails,
  children,
}: {
  state: string;
  compactLabel: string;
  compactStatus: ReactNode;
  compactAttention: boolean;
  needsAnswer?: boolean;
  detailsId: string;
  details?: ReactNode;
  onCloseDetails: (restoreFocus: boolean) => void;
  children: ReactNode;
}) {
  const [anchor, setAnchor] = useState(readPosition);
  const [preview, setPreview] = useState<Point>();
  const [collapsedChoice, setCollapsed] = useState<boolean>();
  const collapsed =
    collapsedChoice ?? (state === "completed" && !details && !compactAttention);
  const [frame, setFrame] = useState(() => readFrame());
  const barRef = useRef<HTMLDivElement>(null);
  const detailsRef = useRef<HTMLElement>(null);
  const compactStatusId = useId();
  const drag = useRef<{
    id: number;
    pointer: Point;
    anchor: Point;
    moved: boolean;
  }>(null);
  const skipHandleClick = useRef(false);
  const detailsOpen = !!details && !collapsed;
  const dockCompleted = state === "completed" && collapsed && !compactAttention;
  // The 44px control fits in the 48px navigation rail above the account menu.
  const leftEdge = dockCompleted ? 2 : edge;
  const defaultPosition = dockCompleted
    ? { x: 24, y: frame.height - 76 }
    : { x: frame.width / 2, y: 34 };
  const position = fitPosition(
    preview ?? anchor ?? defaultPosition,
    frame,
    leftEdge,
  );

  useLayoutEffect(() => {
    const measure = () => {
      const next = readFrame(barRef.current, detailsRef.current);
      setFrame((previous) =>
        previous.width === next.width &&
        previous.height === next.height &&
        previous.barWidth === next.barWidth &&
        previous.barHeight === next.barHeight &&
        previous.dock?.x === next.dock?.x &&
        previous.dock?.y === next.dock?.y &&
        previous.detailsWidth === next.detailsWidth
          ? previous
          : next,
      );
    };
    measure();
    const observer =
      typeof ResizeObserver === "undefined"
        ? undefined
        : new ResizeObserver(measure);
    if (barRef.current) observer?.observe(barRef.current);
    if (detailsRef.current) observer?.observe(detailsRef.current);
    window.addEventListener("resize", measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [collapsed, detailsOpen]);

  useLayoutEffect(() => {
    if (detailsOpen) detailsRef.current?.focus({ preventScroll: true });
  }, [detailsOpen]);

  const remember = (next: Point) => {
    setAnchor(next);
    try {
      localStorage.setItem(positionKey, JSON.stringify(next));
    } catch {
      // Storage is optional; keep the active viewport position.
    }
  };
  const pointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0 || event.isPrimary === false || drag.current) return;
    const target = event.target as Element;
    const handle = target.closest<HTMLButtonElement>(".research-work-handle");
    if (
      !handle &&
      target.closest("button, a, input, textarea, select, [contenteditable]")
    )
      return;
    skipHandleClick.current = false;
    drag.current = {
      id: event.pointerId,
      pointer: { x: event.clientX, y: event.clientY },
      anchor: dockCenter(event.currentTarget) ?? position,
      moved: false,
    };
    // Capture on the button itself so a short gesture still activates it.
    (handle ?? event.currentTarget).setPointerCapture?.(event.pointerId);
  };
  const move = (event: PointerEvent<HTMLDivElement>, finish = false) => {
    const start = drag.current;
    if (!start || start.id !== event.pointerId) return;
    const dx = event.clientX - start.pointer.x;
    const dy = event.clientY - start.pointer.y;
    if (start.moved || Math.hypot(dx, dy) >= dragThreshold) {
      start.moved = true;
      skipHandleClick.current = true;
      const next = fitPosition(
        { x: start.anchor.x + dx, y: start.anchor.y + dy },
        frame,
        leftEdge,
      );
      if (finish) remember(next);
      else setPreview(next);
    }
    if (finish) {
      drag.current = null;
      setPreview(undefined);
    }
  };
  const cancel = (event: PointerEvent<HTMLDivElement>) => {
    if (drag.current?.id !== event.pointerId) return;
    drag.current = null;
    setPreview(undefined);
  };
  const moveByKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    const offset = keyOffsets[event.key];
    if (!offset || event.altKey || event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    event.stopPropagation();
    const start = dockCenter(barRef.current) ?? position;
    remember(
      fitPosition(
        { x: start.x + offset.x, y: start.y + offset.y },
        frame,
        leftEdge,
      ),
    );
  };

  const origin = preview || anchor ? position : frame.dock ?? position;
  const above = origin.y - frame.barHeight / 2 - detailsGap - edge;
  const below =
    frame.height - origin.y - frame.barHeight / 2 - detailsGap - edge;
  const detailsAbove = below < 240 && above > below;
  const detailsCenter = fitCenter(origin.x, frame.width, frame.detailsWidth);
  const style = {
    "--work-hud-x": `${position.x}px`,
    "--work-hud-y": `${position.y}px`,
    "--work-hud-edge": `${edge}px`,
    "--work-hud-viewport-width": `${frame.width}px`,
    "--work-hud-details-gap": `${detailsGap}px`,
    "--work-hud-details-shift": `${detailsCenter - origin.x}px`,
    "--work-hud-details-room": `${Math.max(0, detailsAbove ? above : below)}px`,
  } as CSSProperties;

  return (
    <section
      className="research-work-status"
      aria-label="当前研究工作"
      data-state={state}
      data-needs-answer={needsAnswer || undefined}
      data-collapsed={collapsed}
      data-moved={!!(anchor || preview) || undefined}
      data-dragging={preview !== undefined}
      style={style}
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !detailsOpen) return;
        event.preventDefault();
        event.stopPropagation();
        onCloseDetails(true);
      }}
    >
      <div
        className="research-work-line"
        ref={barRef}
        onPointerDown={pointerDown}
        onPointerMove={move}
        onPointerUp={(event) => move(event, true)}
        onPointerCancel={cancel}
        onLostPointerCapture={cancel}
      >
        <button
          type="button"
          className="research-work-handle"
          aria-label={collapsed ? "展开工作状态" : "收起工作状态"}
          aria-describedby={collapsed ? compactStatusId : undefined}
          aria-expanded={!collapsed}
          aria-keyshortcuts="ArrowLeft ArrowRight ArrowUp ArrowDown"
          title={
            collapsed
              ? `${compactLabel}。点击展开，拖动或用方向键移动`
              : "点击收起，拖动或用方向键移动"
          }
          onKeyDown={moveByKey}
          onClick={(event) => {
            if (event.detail > 0 && skipHandleClick.current) return;
            if (detailsOpen) onCloseDetails(false);
            setCollapsed(!collapsed);
          }}
        >
          <Icon
            name={collapsed ? (compactIcons[state] ?? "chart") : "grip"}
            size={collapsed ? 20 : 14}
          />
          {collapsed && (
            <span className="research-work-dot" aria-hidden="true" />
          )}
          {collapsed && compactAttention && (
            <span
              className="research-work-compact-attention"
              aria-hidden="true"
            >
              !
            </span>
          )}
        </button>
        {collapsed ? (
          <span className="sr-only" role="status" id={compactStatusId}>
            {compactStatus}
          </span>
        ) : (
          <div className="research-work-bar-content">{children}</div>
        )}
      </div>
      {detailsOpen && (
        <section
          className="research-work-details"
          aria-label="工作状态"
          id={detailsId}
          ref={detailsRef}
          tabIndex={-1}
          data-side={detailsAbove ? "above" : "below"}
        >
          <header className="research-work-details-heading">
            <h2>工作状态</h2>
            <button
              type="button"
              className="icon-button"
              aria-label="收起工作详情"
              title="收起工作详情"
              onClick={() => onCloseDetails(true)}
            >
              <Icon name="close" size={16} />
            </button>
          </header>
          {details}
        </section>
      )}
    </section>
  );
}
