/** A figure can be in a report margin or in its own split viewport. Keep the
 * cited mark visible without scrolling an outer page or moving input focus. */
export function revealSelectedMark(svg: SVGSVGElement) {
  const mark = svg.querySelector('[data-source-row][aria-pressed="true"]');
  if (!mark || svg.closest("[hidden]")) return;
  for (let reader = svg.parentElement; reader; reader = reader.parentElement) {
    if (!reader.matches(".native-code-figure, .code-artifact-viewport, .code-reading-with-findings, .code-runs-panel, .pinned-content") ||
      reader.scrollHeight <= reader.clientHeight || getComputedStyle(reader).overflowY !== "auto") continue;
    const viewport = reader.getBoundingClientRect();
    if (!viewport.height) return;
    const item = mark.getBoundingClientRect();
    const controls = svg.closest(".native-code-view")?.querySelector(".native-code-source");
    const key = svg.querySelector(".native-code-legend");
    const inset = Math.min(viewport.height / 2,
      (controls?.getBoundingClientRect().height ?? 0) + (key?.getBoundingClientRect().height ?? 0));
    const top = viewport.top + inset;
    if (item.top < top || item.bottom > viewport.bottom) {
      const scale = reader.offsetHeight ? viewport.height / reader.offsetHeight : 1;
      reader.scrollTop += (item.top + item.bottom - top - viewport.bottom) / (2 * scale);
    }
    return;
  }
}

/** Move the chart's own interactive key below the sticky selection controls.
 * Keep the offset on the host so it cannot travel with an exported SVG. */
export function pinChartLegend(svg: SVGSVGElement) {
  const canvas = svg.parentElement;
  const viewport = svg.closest<HTMLElement>(".code-artifact-viewport");
  const panel = svg.closest<HTMLElement>(".code-runs-panel");
  const controls = svg.closest(".native-code-view")?.querySelector(".native-code-source");
  const key = svg.querySelector(".native-code-legend");
  if (!canvas || !viewport || !key || !controls || !svg.hasAttribute("data-categorical"))
    return;

  const clear = () => {
    if (!canvas.hasAttribute("data-pinned-key")) return;
    canvas.removeAttribute("data-pinned-key");
    canvas.style.removeProperty("--key-offset");
    canvas.style.removeProperty("--key-height");
  };
  const position = () => {
    const chart = svg.getBoundingClientRect();
    const top = controls.getBoundingClientRect().bottom;
    const scale = chart.height / Number(svg.getAttribute("height"));
    const height = Number(key.getAttribute("data-height")) * scale;
    // A large legend must still be allowed to scroll away on a short screen.
    const available = Math.min(
      viewport.getBoundingClientRect().bottom,
      panel?.getBoundingClientRect().bottom ?? Infinity,
      svg.ownerDocument.defaultView?.innerHeight ?? Infinity,
    ) - top;
    if (!(height > 0 && height <= available / 4 && chart.top < top && chart.bottom > top + height))
      return clear();
    canvas.dataset.pinnedKey = "";
    canvas.style.setProperty("--key-offset", (top - chart.top) / scale + "px");
    canvas.style.setProperty("--key-height", height + "px");
  };
  position();
  const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(position) : null;
  [controls, viewport, svg].forEach(node => observer?.observe(node));
  const scroller = panel ?? viewport;
  scroller.addEventListener("scroll", position, true);
  return () => {
    scroller.removeEventListener("scroll", position, true);
    observer?.disconnect();
    clear();
  };
}
