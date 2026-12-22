import { useLayoutEffect, useRef, useState } from "react";

export type Link = {
  from: string;
  to: string;
  label?: string;
  highlight?: boolean;
  shared?: boolean;
  description?: string;
};
type Route = Link & { d: string; x: number; y: number; a: number; b: number; h: number };

// Edges occupy the spaces BETWEEN HTML rows. The ports follow the rendered
// buttons, including wrapped labels, font changes and a docked assistant.
export function InquiryRoutes({ links, level, scale = 1 }: { links: Link[]; level: "root" | "work" | "finding"; scale?: number }) {
  const layer = useRef<HTMLDivElement>(null);
  const [routes, set] = useState<Route[]>([]);
  useLayoutEffect(() => {
    const el = layer.current!;
    const board = el.parentElement!;
    const ports = new Map(
      Array.from(
        board.querySelectorAll<HTMLElement>("[data-port]"),
        (item) => [item.dataset.port!, item] as const,
      ),
    );
    function measure() {
      const base = el.getBoundingClientRect();
      if (!base.width || !base.height) return;
      const rects = new Map(Array.from(ports, ([key, item]) => [key, item.getBoundingClientRect()]));
      const port = (link: Link, end: "from" | "to") => {
        const rect = rects.get(link[end])!;
        const opposite = end === "from" ? "to" : "from";
        const peers = links
          .filter((edge) => edge[end] === link[end])
          .sort((a, b) => (rects.get(a[opposite])?.left ?? 0) - (rects.get(b[opposite])?.left ?? 0));
        const spread =
          level === "root" && end === "from" ? 0 : (peers.indexOf(link) + 0.5) / peers.length - 0.5;
        // DOM rectangles include the canvas zoom. SVG paths use local units.
        return (rect.left + rect.width * (0.5 + spread * (level === "finding" ? 1.14 : 0.82)) - base.left) / scale;
      };
      const fresh: Route[] = [];
      for (const link of links) {
        if (!rects.has(link.from) || !rects.has(link.to)) continue;
        const a = port(link, "from"),
          b = port(link, "to"),
          h = base.height / scale;
        fresh.push({
          ...link,
          a,
          b,
          h,
          x: (a + b) / 2,
          y: h / 2,
          d: ["M", a, 0, "C", a, h * 0.46, b, h * 0.54, b, h].join(" "),
        });
      }
      // Keep dense intersections legible. The dossier also carries the complete roles.
      for (const edge of fresh.filter((e) => e.label)) {
        const reach = (edge.label!.length * 14 + 18) / 2;
        if (
          fresh.some(
            (other) =>
              edge !== other &&
              Math.abs(edge.x - other.x) < reach + (other.label ? other.label.length * 7 + 9 : 6),
          )
        ) {
          edge.label = undefined;
        }
      }
      set((old) => (JSON.stringify(old) === JSON.stringify(fresh) ? old : fresh));
    }
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    ports.forEach((p) => observer.observe(p));
    return () => observer.disconnect();
  }, [links, level, scale]);
  return (
    <div ref={layer} className={"graph-links at-" + level} aria-hidden="true">
      <svg>
        {[...routes]
          .sort((a, b) => Number(!!a.highlight) - Number(!!b.highlight))
          .map((r) => (
            <g
              key={r.from + "/" + r.to}
              className={r.highlight ? "lit" : ""}
              data-shared={r.shared || undefined}
            >
              {r.description && <title>{r.description}</title>}
              <path d={r.d} strokeDasharray={r.shared ? "4 4" : undefined} />
              <circle cx={r.a} cy={0} r={level === "root" ? 3.8 : 2.6} />
              <circle cx={r.b} cy={r.h} r={2.6} />
            </g>
          ))}
      </svg>
      {routes.map(
        (r, i) =>
          r.label && (
            <span key={i} style={{ left: r.x, top: r.y }}>
              {r.label}
            </span>
          ),
      )}
    </div>
  );
}
