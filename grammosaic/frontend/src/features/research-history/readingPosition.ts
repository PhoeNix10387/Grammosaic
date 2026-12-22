/** Browser-only state. Each reader owns its position, independently of the research version. */
export type ReadingPosition = {
  top: number;
  left?: number;
  expanded: string[];
  link?: string;
  message?: string;
};

// Two findings may cite the very same table or drawing.
function evidenceKey(link: HTMLElement) {
  return JSON.stringify([
    link.closest<HTMLElement>("[data-finding]")?.dataset.finding,
    link.closest<HTMLElement>("[data-port]")?.dataset.port,
    link.closest<HTMLElement>("[data-turn-item]")?.dataset.turnItem,
    link.dataset.evidence,
  ]);
}

function disclosureKey(element: Element) {
  return element.closest<HTMLElement>("[data-finding]")?.dataset.finding ?? element.className;
}

// A map can keep its controls outside the scrolling canvas. Resolve the
// viewport again when delayed content replaces a loading placeholder.
function viewport(view: Element) {
  return view.querySelector("[data-reader-scroll]") ?? view;
}

export function capturePosition(view: Element): ReadingPosition {
  const link = view.querySelector<HTMLElement>("[data-evidence]:focus");
  return {
    top: viewport(view).scrollTop,
    ...(viewport(view).scrollLeft ? { left: viewport(view).scrollLeft } : {}),
    expanded: Array.from(view.querySelectorAll("details[open]"), disclosureKey),
    link: link ? evidenceKey(link) : undefined,
  };
}

// Tables and figures can finish rendering after the reader mounts. A manual
// gesture always wins, even if the original evidence has not appeared yet.
export function restorePosition(view: Element, place: ReadingPosition) {
  for (const details of view.querySelectorAll("details")) {
    if (!place.message) details.open = place.expanded.includes(disclosureKey(details));
  }
  function restore() {
    // The answer may arrive before the question. A later replacement of the
    // placeholder above the link would move the browser's scroll anchor again.
    if ((place.top || place.link || place.message) && view.querySelector("[data-reader-pending]")) return false;
    if (place.message) {
      const source = view.querySelector<HTMLElement>("[data-cited]");
      if (source?.dataset.turnItem !== "message:" + place.message) return false;
      source.focus({ preventScroll: true });
      source.scrollIntoView?.({ block: "nearest" });
      return true;
    }
    const scroller = viewport(view);
    scroller.scrollTop = place.top;
    scroller.scrollLeft = place.left ?? 0;
    // A result link can render before the discussion above and below it.
    // The browser clamps scrollTop until the text produces enough height.
    if (scroller.scrollTop < place.top - 1 || scroller.scrollLeft < (place.left ?? 0) - 1) return false;
    if (!place.link) return true;
    const link = Array.from(view.querySelectorAll<HTMLElement>("[data-evidence]")).find(
      (item) => evidenceKey(item) === place.link,
    );
    if (!link) return false;
    link.focus({ preventScroll: true });
    // A sticky navigation control is already on screen. Scrolling to its
    // in-flow location would jump to the top or bottom of the whole reader.
    if (link.closest("[data-reader-controls]")) return true;
    link.scrollIntoView?.({ block: "nearest" });
    return true;
  }
  if (restore()) return;
  const events = ["wheel", "pointerdown", "keydown"];
  const observer = new MutationObserver(() => {
    if (restore()) cancel();
  });
  function cancel() {
    observer.disconnect();
    events.forEach((name) => view.removeEventListener(name, cancel, true));
  }
  observer.observe(view, { childList: true, characterData: true, subtree: true });
  events.forEach((name) => view.addEventListener(name, cancel, true));
  return cancel;
}
