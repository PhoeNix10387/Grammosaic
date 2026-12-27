import { useEffect, useRef, useState, type ReactNode } from "react";
import { useReaderControls } from "../../shared/readerPlace";
import "./spatial-workbench.css";

export type SpatialLayout = "map" | "tree" | "split";

const minPane = 384;
const separator = 9;

// Building a large hidden forest delays the first map. Once opened, keep its reading position.
function SpatialPane({ visible, children }: { visible: boolean; children: ReactNode }) {
  const [visited, setVisited] = useState(visible);
  useEffect(() => {
    if (visible) setVisited(true);
  }, [visible]);
  return <div className="spatial-pane" hidden={!visible}>{(visited || visible) && children}</div>;
}

export function SpatialWorkbench({
  placeKey,
  view,
  onView,
  map,
  tree,
  controls,
  reading,
  selection,
  legend,
}: {
  placeKey?: string;
  view: SpatialLayout;
  onView: (view: SpatialLayout) => void;
  map?: ReactNode;
  tree?: ReactNode;
  controls?: ReactNode;
  /** Temporary reading of the same sample. Keep both cameras mounted. */
  reading?: ReactNode;
  selection?: ReactNode;
  legend?: ReactNode;
}) {
  const canvas = useRef<HTMLDivElement>(null);
  const [{ lastPane, share }, update] = useReaderControls<{
    lastPane: "map" | "tree"; share: number;
  }>("panes:" + placeKey, { lastPane: "map", share: 50 });
  const [bounds, setBounds] = useState<{width: number; height: number}>();
  useEffect(() => {
    if (!canvas.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([{contentRect: {width, height}}]) => {
      if (width && height) setBounds({width, height});
    });
    observer.observe(canvas.current);
    return () => observer.disconnect();
  }, []);
  const room = !bounds || (bounds.width >= 2 * minPane + separator && bounds.height >= 320);
  const limit = bounds && room ? Math.max(20, minPane / (bounds.width - separator) * 100) : 20;
  const clamp = (value: number) => Math.max(limit, Math.min(100 - limit, value));
  const shown = clamp(share);
  const resize = (value: number) => update({ share: clamp(value) });
  const layout = !tree ? "map" : !map ? "tree" : view === "split" && !room ? lastPane : view;
  const hasTools = !!controls || !!(tree && map);
  const selected = selection && <div className="spatial-reading-selection">{selection}</div>;
  return (
    <section className="spatial-workbench" aria-label="地理与谱系分布">
      {hasTools && (
        <div className="spatial-workbench-tools">
          {((tree && map) || (reading && (tree || map))) && (
            <div className="view-segment" role="group" aria-label="空间布局">
              {(["map", "tree", "split"] as const).map((item, i) =>
                (item === "map" ? map : item === "tree" ? tree : map && tree) && (
                <button
                  key={item}
                  aria-pressed={!reading && item === layout}
                  disabled={item === "split" && !room}
                  title={item === "split" && !room ? "画布较小，专注画布或扩大窗口可并列查看" : undefined}
                  onClick={() => {
                    if (item !== "split") update({ lastPane: item });
                    onView(item);
                  }}
                >
                  {["地图", "谱系", "并列"][i]}
                </button>
              ))}
            </div>
          )}
          {controls}
          {selected}
        </div>
      )}
      {!hasTools && selected}
      <div
        className="spatial-workbench-canvas"
        hidden={!!reading}
        ref={canvas}
        onPointerDownCapture={event => {
          const pane = (event.target as Element).closest(".spatial-pane");
          if (pane) {
            const next = map && pane === canvas.current?.firstElementChild ? "map" : "tree";
            if (next !== lastPane) update({ lastPane: next });
          }
        }}
        style={{
          gridTemplateColumns:
            layout === "split"
              ? `minmax(0, ${shown}fr) ${separator}px minmax(0, ${100 - shown}fr)`
              : "minmax(0, 1fr)",
        }}
      >
        {map && (
          <SpatialPane visible={layout !== "tree"}>{map}</SpatialPane>
        )}
        {layout === "split" && (
          <div
            className="spatial-separator"
            role="separator"
            tabIndex={0}
            aria-label="调整地图与谱系宽度"
            aria-orientation="vertical"
            aria-valuemin={Math.round(limit)}
            aria-valuemax={Math.round(100 - limit)}
            aria-valuenow={Math.round(shown)}
            onPointerDown={(event) => {
              event.preventDefault();
              event.currentTarget.setPointerCapture(event.pointerId);
            }}
            onPointerMove={(event) => {
              const rect = canvas.current?.getBoundingClientRect();
              if (
                rect?.width &&
                event.currentTarget.hasPointerCapture(event.pointerId)
              )
                resize(((event.clientX - rect.left) / rect.width) * 100);
            }}
            onKeyDown={(event) => {
              if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
                event.preventDefault();
                resize(shown + (event.key === "ArrowLeft" ? -5 : 5));
              }
            }}
          />
        )}
        {tree && (
          <SpatialPane visible={layout !== "map"}>{tree}</SpatialPane>
        )}
        {!map && !tree && <p className="spatial-no-view" role="status">这批记录没有可展示的坐标或谱系位置。</p>}
      </div>
      {reading || legend}
    </section>
  );
}
