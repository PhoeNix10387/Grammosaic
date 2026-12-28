import { useEffect, useRef, useState, type PointerEvent } from "react";
import { request } from "../../shared/api/client";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import type { PageAccess } from "./PageImageButton";

type Point = [number, number];
function point(e: PointerEvent<HTMLDivElement>): Point {
  const bounds = e.currentTarget.getBoundingClientRect();
  const clamp = (n: number) => Math.min(1, Math.max(0, n));
  return [
    clamp((e.clientX - bounds.left) / bounds.width),
    clamp((e.clientY - bounds.top) / bounds.height),
  ];
}
function box([x0, y0, x1, y1]: number[]) {
  return {
    left: x0 * 100 + "%",
    top: y0 * 100 + "%",
    width: (x1 - x0) * 100 + "%",
    height: (y1 - y0) * 100 + "%",
  };
}

export function PageImageSurface({
  url,
  access,
  page,
  go,
  ready,
  setReady,
  region,
  select,
  disabled,
}: {
  url: string;
  access: PageAccess;
  page: number;
  go: (page: number) => void;
  ready: boolean;
  setReady: (ready: boolean) => void;
  region?: number[];
  select: (region?: number[]) => void;
  disabled: boolean;
}) {
  const { source, version, total_pages: total } = access;
  const body = JSON.stringify({ source, version, page });
  const preview = useObjectRead(url + body, (signal) =>
    request<Blob>(
      url + "preview",
      {
        method: "POST",
        readOnly: true,
        signal,
        body,
      },
      (response) => response.blob(),
    ),
  );
  const [src, setSrc] = useState("");
  const [broken, setBroken] = useState(false);
  const [aspect, setAspect] = useState(1);
  const [zoom, setZoom] = useState(1);
  const origin = useRef<{ id: number; at: Point } | null>(null);
  const [draft, setDraft] = useState<number[]>();
  const focus = draft ?? region;

  useEffect(() => {
    if (!preview.value) return;
    const url = URL.createObjectURL(preview.value);
    setSrc(url);
    return () => URL.revokeObjectURL(url);
  }, [preview.value]);
  function drag(e: PointerEvent<HTMLDivElement>, finish = false) {
    if (!origin.current || origin.current.id !== e.pointerId || disabled)
      return;
    const [x, y] = point(e),
      [a, b] = origin.current.at;
    const bounds = [
      Math.min(a, x),
      Math.min(b, y),
      Math.max(a, x),
      Math.max(b, y),
    ];
    if (!finish) {
      setDraft(bounds);
      return;
    }
    origin.current = null;
    setDraft(undefined);
    const rect = e.currentTarget.getBoundingClientRect();
    if (Math.abs(x - a) * rect.width >= 4 && Math.abs(y - b) * rect.height >= 4)
      select(bounds);
  }
  return (
    <div className="page-image-surface">
      <div className="page-image-tools">
        {total > 1 && (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              event.stopPropagation();
              go(Number(new FormData(event.currentTarget).get("page")));
              event.currentTarget.reset();
            }}
          >
            <button
              type="button"
              disabled={disabled || page <= 1}
              onClick={() => go(page - 1)}
            >
              上一页
            </button>
            <span aria-live="polite">
              第 {page} / {total} 页
            </span>
            <button
              type="button"
              disabled={disabled || page >= total}
              onClick={() => go(page + 1)}
            >
              下一页
            </button>
            <input
              type="number"
              name="page"
              aria-label="文件页码"
              min={1}
              max={total}
              placeholder="页码"
              required
              disabled={disabled}
            />
            <button type="submit" disabled={disabled}>
              前往
            </button>
          </form>
        )}
        <div>
          <button
            type="button"
            aria-label="缩小原页"
            disabled={zoom <= 1}
            onClick={() => setZoom(zoom - 0.5)}
          >
            −
          </button>
          <button type="button" title="适合窗口" onClick={() => setZoom(1)}>
            {zoom * 100}%
          </button>
          <button
            type="button"
            aria-label="放大原页"
            disabled={zoom >= 4}
            onClick={() => setZoom(zoom + 0.5)}
          >
            ＋
          </button>
        </div>
        <button
          type="button"
          disabled={disabled || !ready}
          onClick={() => select(region ? undefined : [0, 0, 1, 1])}
        >
          {region ? "取消选区" : "选中整页"}
        </button>
      </div>
      <div className="page-image-viewport">
        <ReadFeedback {...preview} label="原页" />
        {broken && <p role="alert">这页图像无法显示。</p>}
        {src && !broken && (
          <div
            className="page-image-sheet"
            data-ready={ready || undefined}
            style={{
              width: `min(${zoom * 100}cqw, ${zoom * aspect * 100}cqh)`,
            }}
            onPointerDown={(e) => {
              if (disabled || !ready || e.button !== 0 || origin.current)
                return;
              e.currentTarget.setPointerCapture(e.pointerId);
              origin.current = { id: e.pointerId, at: point(e) };
              select(undefined);
            }}
            onPointerMove={(e) => drag(e)}
            onPointerUp={(e) => drag(e, true)}
            onLostPointerCapture={() => {
              origin.current = null;
              setDraft(undefined);
            }}
          >
            <img
              src={src}
              draggable={false}
              alt={`${access.title}，文件第 ${page} 页`}
              onError={() => {
                setBroken(true);
                setReady(false);
              }}
              onLoad={(e) => {
                const image = e.currentTarget;
                setAspect(image.naturalWidth / image.naturalHeight);
                setReady(true);
              }}
            />
            {access.regions.map(
              (r, i) =>
                r.page === page && (
                  <span
                    key={i}
                    className="page-image-allowed"
                    style={box(r.region)}
                  />
                ),
            )}
            {focus && <span className="page-image-focus" style={box(focus)} />}
          </div>
        )}
      </div>
    </div>
  );
}
