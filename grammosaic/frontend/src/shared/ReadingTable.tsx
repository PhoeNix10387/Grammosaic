import { useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

/** Move among the rendered original rows. Browsing never changes the selection. */
export function navigateRecordRows(event: KeyboardEvent<HTMLTableSectionElement>,
  paging?: { start: number; count: number; move: (position: number) => void }) {
  if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
  const input = event.target as HTMLElement;
  if (!input.matches("input[type=checkbox]")) return;
  const row = input.closest("tr");
  const table = event.currentTarget.closest("table");
  const viewport = table?.parentElement;
  if (!row || !table || !viewport) return;
  const rows = event.currentTarget.rows;
  const start = paging?.start ?? 0;
  const count = paging?.count ?? rows.length;
  const current = start + row.sectionRowIndex;
  const page = Math.max(1, Math.floor((viewport.clientHeight - (table.tHead?.offsetHeight ?? 0)) /
    Math.max(1, row.offsetHeight)) - 1);
  let at: number;
  switch (event.key) {
    case "ArrowUp": at = current - 1; break;
    case "ArrowDown": at = current + 1; break;
    case "PageUp": at = current - page; break;
    case "PageDown": at = current + page; break;
    case "Home": at = 0; break;
    case "End": at = count - 1; break;
    default: return;
  }
  at = Math.max(0, Math.min(at, count - 1));
  if (paging && (at < start || at >= start + rows.length)) {
    event.preventDefault();
    event.stopPropagation();
    paging.move(at);
    return;
  }
  const next = rows[at - start]
    ?.querySelector<HTMLInputElement>("input[type=checkbox]:enabled");
  if (!next) return;
  event.preventDefault();
  event.stopPropagation();
  next.focus({ preventScroll: true });
  next.scrollIntoView?.({ block: "nearest", inline: "nearest" });
}

export const rowNavigationHint = "上下键移动，Page Up/Down 翻屏，Home/End 到首尾，空格勾选";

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
