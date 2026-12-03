import { useLayoutEffect, useRef, useState, type ReactNode } from "react";

/** Keep long tables scrollable within their reader and preserve the row label when it fits. */
export function ReadingTable({ children, className = "research-table-scroll", label, page }: {
  children?: ReactNode;
  className?: string;
  label?: string;
  page?: number;
}) {
  const viewport = useRef<HTMLDivElement>(null);
  const [overflow, setOverflow] = useState(false);
  const [scrollable, setScrollable] = useState(false);
  const [pinLabel, setPinLabel] = useState(false);
  useLayoutEffect(() => {
    const frame = viewport.current;
    const table = frame?.querySelector("table");
    if (!frame || !table) return;
    const measure = () => {
      const clipped = frame.scrollWidth > frame.clientWidth + 1;
      const first = table.rows[0]?.cells[0];
      setOverflow(clipped);
      setScrollable(clipped || frame.scrollHeight > frame.clientHeight + 1);
      setPinLabel(clipped && !!first && first.offsetWidth < frame.clientWidth * .4);
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(frame);
    observer.observe(table);
    return () => observer.disconnect();
  }, [children]);
  useLayoutEffect(() => {
    if (page !== undefined && viewport.current) viewport.current.scrollTop = 0;
  }, [page]);
  return (
    <div className={className} ref={viewport}
      tabIndex={scrollable ? 0 : undefined} role={scrollable ? "region" : undefined}
      aria-label={scrollable ? (label ?? "表格，可横向滚动") : undefined}
      data-pin-label={pinLabel || undefined}
      onKeyDown={event => {
        if (!overflow || event.target !== event.currentTarget || event.shiftKey ||
            event.ctrlKey || event.altKey || event.metaKey) return;
        if (event.key === "Home" || event.key === "End") {
          event.preventDefault();
          event.currentTarget.scrollLeft = event.key === "Home" ? 0 : event.currentTarget.scrollWidth;
        }
      }}
    >
      <table>{children}</table>
    </div>
  );
}
