import { useContext, useLayoutEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../../shared/Icon";
import { ModalAssistantContext } from "../../shared/ModalAssistant";

function position(el: HTMLElement, x: number, y: number) {
  el.style.left = Math.max(8, Math.min(x, innerWidth - el.offsetWidth - 8)) + "px";
  el.style.top = Math.max(8, Math.min(y, innerHeight - el.offsetHeight - 8)) + "px";
}

// The control may be pinned above a long plot. Anchor to the visible
// selection itself when possible, without pulling the page back to the control.
function selectionBounds(trigger: HTMLElement | null) {
  const chart = trigger?.closest(".native-code-view");
  const viewport = chart?.closest(".code-reading-with-findings > .code-artifact-viewport, .code-runs-panel");
  const frame = viewport?.getBoundingClientRect();
  const marks = Array.from(chart?.querySelectorAll(
    '.native-code-figure:not([hidden]) [data-source-row][aria-pressed="true"]',
  ) ?? [], mark => mark.getBoundingClientRect()).filter(box =>
    box.width && box.bottom > (frame?.top ?? 0) && box.top < (frame?.bottom ?? innerHeight));
  if (!marks.length) return trigger?.getBoundingClientRect();
  return {
    top: Math.min(...marks.map(box => box.top)), bottom: Math.max(...marks.map(box => box.bottom)),
    left: Math.min(...marks.map(box => box.left)), right: Math.max(...marks.map(box => box.right)),
  };
}

export function SelectionQuestion({ trigger, mount, expand, close }: {
  trigger: HTMLElement | null;
  mount: (host: HTMLDivElement | null) => void;
  expand: () => void;
  close: () => void;
}) {
  const panel = useRef<HTMLElement>(null);
  const dialog = trigger?.closest("dialog[open]") ?? null;
  const dock = useContext(ModalAssistantContext);
  const drag = useRef<{ x: number; y: number } | null>(null);
  const moved = useRef(false);
  useLayoutEffect(() => {
    if (!dialog) return;
    dialog.addEventListener("close", close);
    return () => dialog.removeEventListener("close", close);
  }, [dialog, close]);
  useLayoutEffect(() => {
    const el = panel.current!;
    // The domain toolbar moves between the bottom of a table and the map overlay.
    const domain = trigger?.closest(".domain-visualization");
    const target = selectionBounds(trigger);
    const place = () => {
      const { offsetHeight: h, offsetWidth: w } = el;
      if (moved.current) return position(el, el.offsetLeft, el.offsetTop);
      const selection = domain?.querySelector(".domain-selection")?.getBoundingClientRect() ?? target;
      const anchor = selection?.bottom ? selection : { left: 0, right: innerWidth, top: innerHeight - 36, bottom: innerHeight };
      const below = innerHeight - anchor.bottom;
      const center = (anchor.left + anchor.right - w) / 2;
      if (Math.max(below, anchor.top) >= h + 20)
        return position(el, center, below > anchor.top ? anchor.bottom + 12 : anchor.top - h - 12);
      // A tall brush can leave more space alongside the selected marks.
      const right = innerWidth - anchor.right;
      if (Math.max(right, anchor.left) >= w + 20)
        return position(el, right > anchor.left ? anchor.right + 12 : anchor.left - w - 12,
          (anchor.top + anchor.bottom - h) / 2);
      position(el, center, below > anchor.top ? innerHeight - h - 8 : 8);
    };
    place();
    const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(place) : null;
    observer?.observe(el);
    const toolbarObserver = domain && typeof MutationObserver !== "undefined"
      ? new MutationObserver(place) : null;
    if (domain) toolbarObserver?.observe(domain, { childList: true });
    window.addEventListener("resize", place);
    return () => {
      observer?.disconnect();
      toolbarObserver?.disconnect();
      window.removeEventListener("resize", place);
    };
  }, [trigger]);
  return createPortal(
    <section className="selection-question" role="dialog" aria-label="原位提问" ref={panel}>
      <header onPointerDown={event => {
        if (event.button !== 0 || (event.target as Element).closest("button")) return;
        const box = panel.current!.getBoundingClientRect();
        drag.current = { x: event.clientX - box.left, y: event.clientY - box.top };
        event.currentTarget.setPointerCapture(event.pointerId);
      }} onPointerMove={event => {
        if (!drag.current) return;
        moved.current = true;
        position(panel.current!, event.clientX - drag.current.x, event.clientY - drag.current.y);
      }} onLostPointerCapture={() => { drag.current = null; }}>
        <Icon name="chat" size={16} /><strong>询问助手</strong>
        {(!dialog || (dock && dialog.classList.contains("modal-with-assistant"))) && (
        <button type="button" className="text-button" onClick={() => {
          if (!dialog || !dock) return expand();
          close();
          dock.reveal();
          requestAnimationFrame(() => dialog.querySelector<HTMLTextAreaElement>(".modal-assistant textarea")?.focus({ preventScroll: true }));
        }}>展开讨论</button>
        )}
        <button type="button" className="icon-button" aria-label="收起提问" title="收起提问，保留草稿" onClick={close}>
          <Icon name="close" size={16} />
        </button>
      </header>
      <div ref={mount} />
    </section>, dialog ?? document.body,
  );
}
