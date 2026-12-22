import { useLayoutEffect, useRef, type RefObject, type PointerEvent } from "react";
import { Icon } from "../../shared/Icon";

const min = 0.4;
const max = 2.5;

/** Keep the normal document as the canvas so links, text selection, focus
 * and keyboard scrolling still work. Only the graph sheet changes scale. */
export function useGraphViewport(
  canvas: RefObject<HTMLDivElement | null>, scale: number, change: (scale: number) => void,
) {
  const sheet = useRef<HTMLDivElement>(null);
  const anchor = useRef<{ x: number; y: number; u: number; v: number } | null>(null);
  const dragging = useRef<{ id: number; x: number; y: number } | null>(null);
  function zoom(next: number, point?: { clientX: number; clientY: number }) {
    const view = canvas.current, doc = sheet.current;
    const value = Math.min(max, Math.max(min, Math.round(next * 100) / 100));
    if (!view || !doc || value === scale) return;
    const rect = doc.getBoundingClientRect(), frame = view.getBoundingClientRect();
    const x = point?.clientX ?? frame.left + view.clientWidth / 2;
    const y = point?.clientY ?? frame.top + view.clientHeight / 2;
    if (rect.width && rect.height) anchor.current = {
      x, y, u: (x - rect.left) / rect.width, v: (y - rect.top) / rect.height,
    };
    change(value);
  }
  useLayoutEffect(() => {
    const a = anchor.current, view = canvas.current;
    anchor.current = null;
    if (!a || !view || !sheet.current) return;
    const box = sheet.current.getBoundingClientRect();
    view.scrollLeft += box.left + a.u * box.width - a.x;
    view.scrollTop += box.top + a.v * box.height - a.y;
  }, [scale]);
  useLayoutEffect(() => {
    const view = canvas.current;
    if (!view) return;
    const wheel = (event: WheelEvent) => {
      if (!(event.ctrlKey || event.metaKey) || !event.deltaY) return;
      event.preventDefault();
      const dy = event.deltaY * (event.deltaMode === 0 ? 1 : 16);
      zoom(scale * Math.exp(-Math.max(-120, Math.min(120, dy)) * 0.002), event);
    };
    view.addEventListener("wheel", wheel, { passive: false });
    return () => view.removeEventListener("wheel", wheel);
  });
  const pan = {
    onPointerDown(event: PointerEvent<HTMLDivElement>) {
      const el = event.currentTarget;
      if (event.button !== 0 || event.pointerType === "touch" ||
          (event.target as Element).closest("a,button,input,select,textarea,summary,[draggable=true],p,blockquote") ||
          (el.scrollHeight <= el.clientHeight && el.scrollWidth <= el.clientWidth)) return;
      const rect = el.getBoundingClientRect();
      if (event.clientX >= rect.left + el.clientWidth || event.clientY >= rect.top + el.clientHeight) return;
      event.preventDefault();
      dragging.current = { id: event.pointerId, x: event.clientX + el.scrollLeft, y: event.clientY + el.scrollTop };
      el.setPointerCapture(event.pointerId);
      el.dataset.panning = "true";
    },
    onPointerMove(event: PointerEvent<HTMLDivElement>) {
      const start = dragging.current;
      if (!start || event.pointerId !== start.id) return;
      event.currentTarget.scrollLeft = start.x - event.clientX;
      event.currentTarget.scrollTop = start.y - event.clientY;
    },
    onLostPointerCapture(event: PointerEvent<HTMLDivElement>) {
      dragging.current = null;
      delete event.currentTarget.dataset.panning;
    },
  };
  const fit = () => {
    const view = canvas.current, doc = sheet.current;
    if (!view || !doc) return;
    const box = doc.getBoundingClientRect();
    if (box.height && box.width)
      zoom(Math.floor(100 * Math.min(1, scale * view.clientHeight / box.height, scale * view.clientWidth / box.width)) / 100);
  };
  const controls = <div className="graph-zoom" role="group" aria-label="研究图缩放" title="拖动空白处平移，Ctrl 或 ⌘ 加滚轮缩放">
    <span>拖动空白处平移，Ctrl 或 ⌘ 加滚轮缩放</span>
    <button type="button" aria-label="缩小研究图" title="缩小研究图" disabled={scale <= min}
      onClick={() => zoom(scale / 1.2)}><Icon name="minus" size={16} /></button>
    <button type="button" className="graph-zoom-reset" aria-label="恢复原始大小" title="恢复原始大小"
      onClick={() => zoom(1)}>{Math.round(scale * 100)}%</button>
    <button type="button" aria-label="放大研究图" title="放大研究图" disabled={scale >= max}
      onClick={() => zoom(scale * 1.2)}><Icon name="plus" size={16} /></button>
    <button type="button" aria-label="适应画布" title="将当前图页缩放至画布大小" onClick={fit}>
      <Icon name="expand" size={16} />
    </button>
  </div>;
  return { sheet, pan, controls };
}
