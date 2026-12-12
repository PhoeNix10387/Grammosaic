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
type Placement = "floating" | "left" | "right";
type Layout = {
  placement: Placement;
  width: number;
  floatingWidth?: number;
  floatingHeight?: number;
};
const limitWidth = (width: number) =>
  Math.max(
    260,
    Math.min(
      width,
      Math.max(260, Math.floor((window.innerWidth - 80) / 3)),
      720,
    ),
  );
function readLayout(id: string, width: number): Layout {
  try {
    const value: unknown = JSON.parse(
      localStorage.getItem(`grammosaic.panel-layout.${id}`) || "null",
    );
    if (
      value &&
      typeof value === "object" &&
      "placement" in value &&
      "width" in value &&
      ["floating", "left", "right"].includes(String(value.placement)) &&
      typeof value.width === "number" &&
      Number.isFinite(value.width)
    ) {
      return {
        placement: value.placement as Placement,
        width: limitWidth(value.width),
        ...("floatingWidth" in value &&
        typeof value.floatingWidth === "number" &&
        Number.isFinite(value.floatingWidth) &&
        value.floatingWidth >= 280
          ? { floatingWidth: value.floatingWidth }
          : {}),
        ...("floatingHeight" in value &&
        typeof value.floatingHeight === "number" &&
        Number.isFinite(value.floatingHeight) &&
        value.floatingHeight >= 300
          ? { floatingHeight: value.floatingHeight }
          : {}),
      };
    }
  } catch {
    /* Browser storage may be unavailable; the panel remains usable. */
  }
  return {
    placement: id === "workspace-assistant" ? "right" : id === "workspace-materials" ? "left" : "floating",
    width,
  };
}

/** Auxiliary windows retain their children while the app sidebar controls visibility. */
export function WorkspacePanel({
  id,
  title,
  icon,
  side,
  open,
  onOpenChange,
  children,
  expanded = false,
  onDock,
  launcherId,
  floatingHeaderActions,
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
}) {
  const [layout, setLayout] = useState<Layout>(() =>
    readLayout(id, side === "left" ? 300 : id === "workspace-assistant" ? 344 : 380),
  );
  const [position, setPosition] = useState<{ x: number; y: number }>();
  const [zIndex, setZIndex] = useState(22);
  const [draggingObject, setDraggingObject] = useState(false);
  const panel = useRef<HTMLElement>(null);
  const drag = useRef<{
    x: number;
    y: number;
    pointerX: number;
    pointerY: number;
  } | null>(null);
  const resize = useRef<{ x: number; width: number } | null>(null);
  const pinned = layout.placement !== "floating" && !expanded;
  const dockSide = layout.placement === "floating" ? side : layout.placement;
  useEffect(() => {
    try {
      localStorage.setItem(
        `grammosaic.panel-layout.${id}`,
        JSON.stringify(layout),
      );
    } catch {
      /* Visibility and layout still work without browser storage. */
    }
  }, [id, layout]);
  const clamp = (x: number, y: number, width: number, height: number) => ({
    x: Math.max(64, Math.min(x, window.innerWidth - width - 8)),
    y: Math.max(60, Math.min(y, window.innerHeight - height - 8)),
  });
  const moveStart = (event: PointerEvent<HTMLElement>) => {
    if (
      pinned ||
      event.button !== 0 ||
      (event.target as HTMLElement).closest("button")
    )
      return;
    const rect = panel.current!.getBoundingClientRect();
    drag.current = {
      x: rect.left,
      y: rect.top,
      pointerX: event.clientX,
      pointerY: event.clientY,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
    setZIndex(++topPanelOrder);
  };
  const move = (event: PointerEvent<HTMLElement>) => {
    const start = drag.current;
    if (!start) return;
    setPosition(
      clamp(
        start.x + event.clientX - start.pointerX,
        start.y + event.clientY - start.pointerY,
        panel.current!.offsetWidth,
        panel.current!.offsetHeight,
      ),
    );
  };
  useEffect(() => {
    const fit = () => {
      setLayout((old) => {
        const width = limitWidth(old.width);
        return width === old.width ? old : { ...old, width };
      });
      if (!open || pinned || !panel.current) return;
      setPosition((old) => {
        if (!old) return old;
        const next = clamp(
          old.x,
          old.y,
          panel.current!.offsetWidth,
          panel.current!.offsetHeight,
        );
        return next.x === old.x && next.y === old.y ? old : next;
      });
    };
    window.addEventListener("resize", fit);
    const observer =
      typeof ResizeObserver === "undefined"
        ? null
        : new ResizeObserver(() => {
            fit();
            const element = panel.current;
            if (
              !element ||
              expanded ||
              !element.style.width ||
              !element.style.height
            )
              return;
            // Native resize writes pixel dimensions inline. The drawn box can
            // be temporarily smaller while sharing the stage with a chart.
            const width = parseFloat(element.style.width),
              height = parseFloat(element.style.height);
            if (width < 280 || height < 300) return;
            setLayout((old) =>
              old.floatingWidth === width && old.floatingHeight === height
                ? old
                : { ...old, floatingWidth: width, floatingHeight: height },
            );
          });
    if (open && !pinned) observer?.observe(panel.current!);
    return () => {
      window.removeEventListener("resize", fit);
      observer?.disconnect();
    };
  }, [open, pinned, expanded]);
  const place = (placement: Placement) => {
    setLayout((old) => ({ ...old, placement }));
    if (placement !== "floating") onDock?.();
    if (panel.current) {
      panel.current.style.width = "";
      panel.current.style.height = "";
    }
  };
  const close = () => {
    onOpenChange(false);
    if (launcherId)
      requestAnimationFrame(() => document.getElementById(launcherId)?.focus());
  };
  const floatingStyle: CSSProperties = position
    ? { left: position.x, top: position.y, right: "auto" }
    : { [side]: side === "left" ? 72 : "var(--floating-right)", top: 108 };
  return (
    <div
      className={`workspace-panel-host ${dockSide}${open && pinned ? " is-docked" : ""}`}
      data-placement={pinned ? layout.placement : "floating"}
      data-floating-edge={open && !pinned && !position ? side : undefined}
      style={{
        "--aux-width": `${layout.width}px`,
        "--floating-width": `${layout.floatingWidth ?? layout.width}px`,
      } as CSSProperties}
    >
      <aside
        ref={panel}
        id={id}
        aria-label={title}
        hidden={!open}
        className={`workspace-auxiliary ${pinned ? "docked" : "floating"}${expanded ? " expanded" : ""}`}
        data-dragging-object={draggingObject || undefined}
        style={
          pinned
            ? undefined
            : {
                ...floatingStyle,
                zIndex,
                ...(expanded
                  ? {}
                  : {
                      width: layout.floatingWidth,
                      height: layout.floatingHeight,
                    }),
              }
        }
        onPointerDownCapture={() => setZIndex(++topPanelOrder)}
        onFocusCapture={() => setZIndex(++topPanelOrder)}
        onDrag={(event) => {
          if (hasResearchElementDrag(event.dataTransfer))
            setDraggingObject(true);
        }}
        onDragEnd={() => setDraggingObject(false)}
        onKeyDown={(event) => {
          if (event.key === "Escape" && !pinned) {
            event.stopPropagation();
            close();
          }
        }}
      >
        <header
          className="workspace-panel-handle"
          onPointerDown={moveStart}
          onPointerMove={move}
          onPointerUp={() => {
            drag.current = null;
          }}
          onPointerCancel={() => {
            drag.current = null;
          }}
        >
          <Icon name={icon} size={16} />
          <strong>{title}</strong>
          {!pinned && floatingHeaderActions && (
            <div className="workspace-panel-actions">{floatingHeaderActions}</div>
          )}
          <div className="workspace-panel-placement" role="group" aria-label="停靠位置">
            <button
              type="button"
              title="固定到左侧"
              aria-label={`左侧固定${title}`}
              aria-pressed={pinned && layout.placement === "left"}
              onClick={() => place("left")}
            >
              <Icon name="panel-left" size={15} />
            </button>
            <button
              type="button"
              title="固定到右侧"
              aria-label={`右侧固定${title}`}
              aria-pressed={pinned && layout.placement === "right"}
              onClick={() => place("right")}
            >
              <Icon
                name="panel-left"
                size={15}
                className="panel-dock-right-icon"
              />
            </button>
          </div>
          {pinned && (
            <button
              type="button"
              title="改为悬浮窗口"
              aria-label={`悬浮${title}`}
              onClick={() => place("floating")}
            >
              <Icon name="undock" size={15} />
            </button>
          )}
          <button
            type="button"
            title={`收起${title}`}
            aria-label={`收起${title}`}
            onClick={close}
          >
            <Icon name="close" size={16} />
          </button>
        </header>
        <div className="workspace-panel-content">{children}</div>
      </aside>
      {open && pinned && (
        <div
          className="workspace-panel-divider"
          role="separator"
          aria-label={`调整${title}宽度`}
          aria-orientation="vertical"
          aria-valuemin={260}
          aria-valuemax={Math.min(
            720,
            Math.max(260, Math.floor((window.innerWidth - 80) / 3)),
          )}
          aria-valuenow={Math.round(layout.width)}
          tabIndex={0}
          onPointerDown={(event) => {
            if (event.button !== 0) return;
            resize.current = { x: event.clientX, width: layout.width };
            event.currentTarget.setPointerCapture(event.pointerId);
            event.preventDefault();
          }}
          onPointerMove={(event) => {
            const start = resize.current;
            if (start)
              setLayout((old) => ({
                ...old,
                width: limitWidth(
                  start.width +
                    (event.clientX - start.x) * (dockSide === "left" ? 1 : -1),
                ),
              }));
          }}
          onPointerUp={() => {
            resize.current = null;
          }}
          onPointerCancel={() => {
            resize.current = null;
          }}
          onKeyDown={(event) => {
            if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
            event.preventDefault();
            const delta =
              (event.key === "ArrowRight" ? 20 : -20) *
              (dockSide === "left" ? 1 : -1);
            setLayout((old) => ({
              ...old,
              width: limitWidth(old.width + delta),
            }));
          }}
        />
      )}
    </div>
  );
}
