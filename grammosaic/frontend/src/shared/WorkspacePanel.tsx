import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type PointerEvent,
  type ReactNode,
} from "react";
import { Icon, type IconName } from "./Icon";
import { hasResearchElementDrag } from "./ResearchElement";
import "./workspace-panel.css";

let topPanelOrder = 30;
export type Placement = "floating" | "left" | "right" | "bottom";
type Point = { x: number; y: number };
type Layout = {
  placement: Placement;
  width: number;
  bottomHeight?: number;
  floatingWidth?: number;
  floatingHeight?: number;
  position?: Point;
};

const bound = (n: number, min: number, max: number) => Math.max(min, Math.min(n, max));
const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const sizeKey = (id: string) => `grammosaic.panel-layout.${id}`;

export function readLayout(id: string, width: number): Layout {
  try {
    const value = JSON.parse(localStorage.getItem(sizeKey(id)) || "null");
    if (value && ["floating", "left", "right", "bottom"].includes(value.placement)
        && finite(value.width)) {
      return {
        placement: value.placement,
        width: bound(value.width, 260, 720),
        bottomHeight: finite(value.bottomHeight) ? value.bottomHeight : undefined,
        floatingWidth: finite(value.floatingWidth) && value.floatingWidth >= 280 ? value.floatingWidth : undefined,
        floatingHeight: finite(value.floatingHeight) && value.floatingHeight >= 300 ? value.floatingHeight : undefined,
        position: finite(value.position?.x) && finite(value.position?.y) ? value.position : undefined,
      };
    }
  } catch {
    // The panel remains usable without browser storage.
  }
  return {
    placement: id === "workspace-assistant" ? "right" : id === "workspace-materials" ? "left" : "floating",
    width,
  };
}

/** Keep the child mounted, including when resizing, folding, or temporarily hiding a panel. */
export function WorkspacePanel({
  id, title, icon, side, open, onOpenChange, children, expanded = false,
  onDock, launcherId, floatingHeaderActions, placement, onPlacementChange,
  fullPage = false, bottom = false, draft, reveal, questionMode, onToggleQuestion, onDetach,
}: {
  id: string;
  title: string;
  icon: IconName;
  side: "left" | "right";
  open: boolean;
  onOpenChange: (open: boolean) => void;
  children: ReactNode;
  expanded?: boolean;
  onDock?: () => void;
  launcherId?: string;
  floatingHeaderActions?: ReactNode;
  placement?: Placement;
  onPlacementChange?: (placement: Placement) => void;
  fullPage?: boolean;
  bottom?: boolean;
  draft?: string;
  reveal?: object;
  questionMode?: "short" | "full";
  onToggleQuestion?: () => void;
  onDetach?: () => void;
}) {
  const [layout, setLayout] = useState<Layout>(() =>
    readLayout(id, side === "left" ? 300 : id === "workspace-assistant" ? 344 : 380),
  );
  const [screen, setScreen] = useState(() => ({ w: window.innerWidth, h: window.innerHeight }));
  const [folded, setFolded] = useState(false);
  const [zIndex, setZIndex] = useState(22);
  const [draggingObject, setDraggingObject] = useState(false);
  const panel = useRef<HTMLElement>(null);
  const drag = useRef<Point | null>(null);
  const resize = useRef<{ start: number; size: number } | null>(null);
  const edge = placement ?? (expanded ? "floating" : layout.placement);
  const floating = edge === "floating" && !fullPage;
  const horizontal = edge === "bottom";
  const collapsible = !fullPage && !questionMode && (floating || horizontal);
  const compact = collapsible && folded;
  const min = horizontal ? 172 : 260;
  const max = Math.max(min, horizontal ? Math.floor(screen.h * .55) : Math.min(720, Math.floor((screen.w - 80) / 3)));
  // Fit the drawn rectangle only. A temporary reduction must not overwrite a user's preferred dimensions.
  const size = bound(horizontal ? layout.bottomHeight ?? 224 : layout.width, min, max);
  const sign = edge === "left" ? 1 : -1;
  const adjust = (value: number) => {
    const next = bound(value, min, max);
    setLayout(old => ({ ...old, [horizontal ? "bottomHeight" : "width"]: next }));
  };
  useEffect(() => {
    try {
      localStorage.setItem(sizeKey(id), JSON.stringify(layout));
    } catch {
      // Storage is optional.
    }
  }, [id, layout]);
  useEffect(() => {
    const fit = () => setScreen({ w: window.innerWidth, h: window.innerHeight });
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, []);
  useEffect(() => setFolded(false), [edge, reveal, fullPage]);
  useEffect(() => {
    const element = panel.current;
    if (!element || !floating || expanded || !open || compact || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      const width = parseFloat(element.style.width);
      const height = parseFloat(element.style.height);
      if (!(width >= 280 && height >= 300)) return;
      setLayout(old =>
        old.floatingWidth === width && old.floatingHeight === height
          ? old : { ...old, floatingWidth: width, floatingHeight: height },
      );
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [open, floating, expanded, compact]);

  const place = (next: Placement) => {
    if (onPlacementChange) onPlacementChange(next);
    else setLayout(old => ({ ...old, placement: next }));
    if (next !== "floating") onDock?.();
    setFolded(false);
  };
  const moveStart = (event: PointerEvent<HTMLElement>) => {
    if (!floating || event.button !== 0 || (event.target as Element).closest("button")) return;
    const rect = panel.current!.getBoundingClientRect();
    drag.current = { x: event.clientX - rect.left, y: event.clientY - rect.top };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const move = (event: PointerEvent<HTMLElement>) => {
    if (!drag.current || !panel.current) return;
    const { offsetWidth, offsetHeight } = panel.current;
    const snap = (n: number, min: number, max: number) =>
      n <= min + 12 ? min : n >= max - 12 ? Math.max(min, max) : n;
    const position = {
      x: snap(event.clientX - drag.current.x, 64, screen.w - offsetWidth - 8),
      y: snap(event.clientY - drag.current.y, 60, screen.h - offsetHeight - 8),
    };
    setLayout(old => ({ ...old, position }));
  };
  const close = () => {
    setFolded(false);
    onOpenChange(false);
    if (launcherId && !questionMode) requestAnimationFrame(() => document.getElementById(launcherId)?.focus());
  };
  const position = layout.position;
  const floatingStyle: CSSProperties = {
    ...(position
      ? { left: `clamp(64px, ${position.x}px, 100vw - var(--window-width) - 8px)`,
          top: `clamp(60px, ${position.y}px, 100dvh - var(--window-height) - 8px)` }
      : { [side]: side === "left" ? 72 : 24, top: "min(108px, 100dvh - var(--window-height) - 8px)" }),
    zIndex,
    width: expanded ? undefined : layout.floatingWidth,
    height: expanded || compact ? undefined : layout.floatingHeight,
  };
  const foldLabel = (compact ? "展开" : "折叠") + title;
  return (
    <div
      className={`workspace-panel-host ${edge === "floating" ? side : edge}${open && !floating && !fullPage ? " is-docked" : ""}`}
      data-placement={fullPage ? "page" : edge}
      data-floating-edge={open && floating && !position ? side : undefined}
      data-panel={id}
      data-folded={compact || undefined}
      data-question={questionMode}
      style={{
        "--aux-width": `${horizontal ? layout.width : size}px`,
        "--aux-height": `${size}px`,
        "--floating-width": `${expanded ? 720 : layout.floatingWidth ?? layout.width}px`,
        "--floating-height": layout.floatingHeight && !expanded ? `${layout.floatingHeight}px` : "min(640px, 100dvh - 124px)",
      } as CSSProperties}
    >
      <aside ref={panel} id={id} aria-label={title} hidden={!open}
        className={`workspace-auxiliary ${floating ? "floating" : "docked"}${expanded && floating ? " expanded" : ""}`}
        data-dragging-object={draggingObject || undefined}
        style={floating ? floatingStyle : undefined}
        onPointerDownCapture={() => { if (floating) setZIndex(++topPanelOrder); }}
        onFocusCapture={() => { if (floating) setZIndex(++topPanelOrder); }}
        onDrag={event => { if (hasResearchElementDrag(event.dataTransfer)) setDraggingObject(true); }}
        onDragEnd={() => setDraggingObject(false)}
        onKeyDown={event => {
          if (event.key === "Escape" && !event.defaultPrevented && !event.nativeEvent.isComposing && (floating || fullPage || questionMode)) {
            event.stopPropagation();
            close();
          }
        }}
      >
        <header className="workspace-panel-handle"
          onPointerDown={moveStart} onPointerMove={move}
          onLostPointerCapture={() => { drag.current = null; }}
          onPointerCancel={() => { drag.current = null; }}
          onDoubleClick={event => {
            if (collapsible && !(event.target as Element).closest("button")) setFolded(!folded);
          }}>
          <Icon name={icon} size={16} />
          <strong>{questionMode === "short" ? "询问助手" : title}</strong>
          {questionMode && <button className="toggle-discussion" type="button" onClick={onToggleQuestion}>
            {questionMode === "short" ? "展开讨论" : "返回提问"}
          </button>}
          {compact && draft && <span className="folded-draft">草稿 · {draft}</span>}
          {floating && floatingHeaderActions && <div className="workspace-panel-actions">{floatingHeaderActions}</div>}
          {!fullPage && !questionMode && <div className="workspace-panel-placement" role="group" aria-label="停靠位置">
            <button type="button" title="固定到左侧" aria-label={`左侧固定${title}`}
              aria-pressed={edge === "left"} onClick={() => place("left")}>
              <Icon name="panel-left" size={15} />
            </button>
            <button type="button" title="固定到右侧" aria-label={`右侧固定${title}`}
              aria-pressed={edge === "right"} onClick={() => place("right")}>
              <Icon name="panel-right" size={15} />
            </button>
            {bottom && <button type="button" title="固定到底部" aria-label={`底部固定${title}`}
              aria-pressed={horizontal} onClick={() => place("bottom")}>
              <Icon name="panel-bottom" size={15}/>
            </button>}
          </div>}
          {!floating && !fullPage && !questionMode && <button type="button" className="workspace-undock" title="改为悬浮窗口"
            aria-label={`悬浮${title}`} onClick={() => place("floating")}>
            <Icon name="undock" size={15} />
          </button>}
          {onDetach && !fullPage && !questionMode && !compact && <button type="button"
            className="workspace-detach" title="在独立窗口打开助手" aria-label="在独立窗口打开助手" onClick={onDetach}>
            <Icon name="window" size={16} />
          </button>}
          {collapsible && <button type="button" title={foldLabel} aria-label={foldLabel}
            aria-expanded={!compact} onClick={() => setFolded(!folded)}>
            <Icon name={compact ? "chevron-up" : "chevron-down"} size={15}/>
          </button>}
          <button type="button" title={`收起${title}`} aria-label={`收起${title}`} onClick={close}>
            <Icon name="close" size={16} />
          </button>
        </header>
        <div hidden={compact} className="workspace-panel-content">{children}</div>
      </aside>
      {open && !floating && !fullPage && !compact && questionMode !== "short" && (
        <div className="workspace-panel-divider" role="separator"
          aria-label={`调整${title}${horizontal ? "高度" : "宽度"}`}
          aria-orientation={horizontal ? "horizontal" : "vertical"}
          aria-valuemin={min} aria-valuemax={max} aria-valuenow={Math.round(size)}
          tabIndex={0}
          onPointerDown={event => {
            if (event.button !== 0) return;
            resize.current = { start: horizontal ? event.clientY : event.clientX, size };
            event.currentTarget.setPointerCapture(event.pointerId);
            event.preventDefault();
          }}
          onPointerMove={event => {
            const initial = resize.current;
            if (initial) adjust(initial.size + ((horizontal ? event.clientY : event.clientX) - initial.start) * sign);
          }}
          onPointerUp={() => { resize.current = null; }}
          onLostPointerCapture={() => { resize.current = null; }}
          onPointerCancel={() => { resize.current = null; }}
          onKeyDown={event => {
            const keys = horizontal ? ["ArrowUp", "ArrowDown"] : ["ArrowLeft", "ArrowRight"];
            if (!keys.includes(event.key)) return;
            event.preventDefault();
            adjust(size + (event.key === keys[0] ? -20 : 20) * sign);
          }}
        />
      )}
    </div>
  );
}
