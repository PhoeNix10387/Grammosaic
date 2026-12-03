import { useEffect, useRef, useState, type ReactNode } from "react";
import "./spatial-workbench.css";

export type SpatialLayout = "map" | "tree" | "split";

// Building a large hidden forest delays the first map. Once opened, keep its reading position.
function SpatialPane({ visible, children }: { visible: boolean; children: ReactNode }) {
  const [visited, setVisited] = useState(visible);
  useEffect(() => {
    if (visible) setVisited(true);
  }, [visible]);
  return <div className="spatial-pane" hidden={!visible}>{(visited || visible) && children}</div>;
}

export function SpatialWorkbench({
  view,
  onView,
  map,
  tree,
  controls,
  selection,
  legend,
}: {
  view: SpatialLayout;
  onView: (view: SpatialLayout) => void;
  map?: ReactNode;
  tree?: ReactNode;
  controls?: ReactNode;
  selection?: ReactNode;
  legend?: ReactNode;
}) {
  const canvas = useRef<HTMLDivElement>(null);
  const [share, setShare] = useState(50);
  const resize = (value: number) => setShare(Math.max(20, Math.min(80, value)));
  const layout = !tree ? "map" : !map ? "tree" : view;
  const hasTools = !!controls || !!(tree && map);
  const selected = selection && <div className="spatial-reading-selection">{selection}</div>;
  return (
    <section className="spatial-workbench" aria-label="地理与谱系分布">
      {hasTools && (
        <div className="spatial-workbench-tools">
          {tree && map && (
            <div className="view-segment" role="group" aria-label="空间布局">
              {(["map", "tree", "split"] as const).map((item, i) => (
                <button
                  key={item}
                  aria-pressed={item === layout}
                  onClick={() => onView(item)}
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
        ref={canvas}
        style={{
          gridTemplateColumns:
            layout === "split"
              ? `minmax(0, ${share}fr) 9px minmax(0, ${100 - share}fr)`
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
            aria-valuemin={20}
            aria-valuemax={80}
            aria-valuenow={Math.round(share)}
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
                resize(share + (event.key === "ArrowLeft" ? -5 : 5));
              }
            }}
          />
        )}
        {tree && (
          <SpatialPane visible={layout !== "map"}>{tree}</SpatialPane>
        )}
        {!map && !tree && <p>这批记录没有可展示的坐标或谱系位置。</p>}
      </div>
      {legend}
    </section>
  );
}
