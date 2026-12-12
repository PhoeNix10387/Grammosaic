import { useEffect, useRef } from "react";
import type { Sample } from "./sampleRecords";

const mark = "[data-language-id],[data-language-ids]";

function languages(item: Element) {
  const one = item.getAttribute("data-language-id");
  return one ? [one] : (JSON.parse(item.getAttribute("data-language-ids") ?? "[]") as string[]);
}

// Both D3 and React create marks. Keep pointer feedback local to this sample
// and outside the selection state, so it never changes a draft or a camera.
export function useSamplePreview(sample: Sample | undefined) {
  const section = useRef<HTMLElement>(null);
  const readout = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const root = section.current;
    const label = readout.current;
    if (!sample || !root || !label) return;
    const names = new Map(
      sample.topology.languages.map((l) => [l.language_id, l.name ?? l.language_id]),
    );
    const find = (target: EventTarget | null) =>
      target instanceof Element && root.contains(target) ? target.closest(mark) : null;
    let active: Element | null = null;
    const linked: Element[] = [];
    function clear() {
      for (const item of linked) item.removeAttribute("data-linked");
      linked.length = 0;
      active = null;
      label!.textContent = "";
    }
    function enter(event: Event) {
      const next = find(event.target);
      if (next === active) return;
      clear();
      if (!next) return;
      active = next;
      const ids = new Set(languages(next));
      for (const item of root!.querySelectorAll(mark)) {
        if (languages(item).some((id) => ids.has(id))) {
          item.setAttribute("data-linked", "");
          linked.push(item);
        }
      }
      const list = [...ids].slice(0, 3).map((id) => names.get(id) ?? id);
      label!.textContent = list.join(" · ") + (ids.size > 3 ? ` 等 ${ids.size} 种语言` : "");
    }
    function leave(event: PointerEvent | FocusEvent) {
      if (active && find(event.relatedTarget) !== active) clear();
    }
    root.addEventListener("pointerover", enter);
    root.addEventListener("pointerout", leave);
    root.addEventListener("focusin", enter);
    root.addEventListener("focusout", leave);
    root.addEventListener("click", clear);
    return () => {
      clear();
      root.removeEventListener("pointerover", enter);
      root.removeEventListener("pointerout", leave);
      root.removeEventListener("focusin", enter);
      root.removeEventListener("focusout", leave);
      root.removeEventListener("click", clear);
    };
  }, [sample]);
  return { section, readout };
}
