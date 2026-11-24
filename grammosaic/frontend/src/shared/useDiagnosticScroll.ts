import { useEffect, useRef, useState } from "react";

/** Save the actual desktop reader offset, without creating another scroll container. */
export function useDiagnosticScroll({
  identity,
  initial,
  ready,
  enabled,
  changed,
}: {
  identity: string;
  initial?: number;
  ready: boolean;
  enabled: boolean;
  changed: () => void;
}) {
  const root = useRef<HTMLElement>(null);
  const [scroll, setScroll] = useState(initial ?? 0);
  const restored = useRef(false);
  const latestChanged = useRef(changed);
  latestChanged.current = changed;
  useEffect(() => {
    restored.current = false;
    setScroll(initial ?? 0);
  }, [identity]);
  useEffect(() => {
    if (!enabled || !ready || !root.current) return;
    const modalReader = root.current.closest<HTMLElement>(
      "dialog[open] .modal-body",
    );
    const reader = root.current.closest<HTMLElement>(
      ".preparation-view, .relationship-panel",
    );
    const container =
      modalReader ??
      (reader && reader.scrollHeight > reader.clientHeight
        ? reader
        : document.scrollingElement);
    if (!container) return;
    const target = container === document.scrollingElement ? window : container;
    let suppress = false,
      frame = 0;
    if (!restored.current) {
      restored.current = true;
      if (initial != null) {
        suppress = true;
        frame = requestAnimationFrame(() => {
          container.scrollTop = initial;
          frame = requestAnimationFrame(() => {
            suppress = false;
          });
        });
      }
    }
    let timer: ReturnType<typeof setTimeout> | undefined;
    const capture = () => {
      if (suppress || (!modalReader && document.querySelector("dialog[open]")))
        return;
      const rect = root.current?.getBoundingClientRect();
      const bounds =
        container === document.scrollingElement
          ? { top: 0, bottom: window.innerHeight }
          : container.getBoundingClientRect();
      if (
        !rect ||
        rect.height === 0 ||
        rect.bottom <= bounds.top ||
        rect.top >= bounds.bottom
      )
        return;
      clearTimeout(timer);
      timer = setTimeout(() => {
        setScroll(container.scrollTop);
        latestChanged.current();
      }, 180);
    };
    target.addEventListener("scroll", capture, { passive: true });
    return () => {
      target.removeEventListener("scroll", capture);
      clearTimeout(timer);
      cancelAnimationFrame(frame);
    };
  }, [identity, ready, enabled]);
  return { root, scroll };
}
