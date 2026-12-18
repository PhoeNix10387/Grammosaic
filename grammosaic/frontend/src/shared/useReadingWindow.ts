import { useLayoutEffect, useRef, useState } from "react";

export type ReadingWindow = {
  research: string;
  popup: Window;
  header: HTMLElement;
  slot: HTMLElement;
  whenStyled: (ready: () => void, fail: () => void) => void;
  dispose: () => void;
};

// A second screen has its own document, but never mounts a second study,
// task poller or draft. The owning study controls its lifetime.
type Reader = "assistant" | "report";
function prepareWindow(popup: Window, research: string, reader: Reader, onLost: () => void): ReadingWindow {
  const target = popup.document;
  popup.opener = null;
  target.documentElement.lang = document.documentElement.lang || "zh-CN";
  target.body.className = `${reader}-window`;
  const header = target.createElement("header");
  const slot = target.createElement("main");
  target.body.append(header, slot);
  const addStyles = (element: Node) => {
    if (element instanceof HTMLStyleElement || (element instanceof HTMLLinkElement && element.rel === "stylesheet")) {
      const copy = target.importNode(element, true);
      if (element instanceof HTMLLinkElement) copy.setAttribute("href", element.href);
      target.head.appendChild(copy);
    }
  };
  document.head.childNodes.forEach(addStyles);
  // In production styles are linked. Measuring the reading anchor before the
  // stylesheet loads clamps scrollTop to zero and loses the current paragraph.
  const pending = new Set(Array.from(target.head.querySelectorAll<HTMLLinkElement>('link[rel="stylesheet"]'))
    .filter(link => !link.sheet));
  const loading = new (target.defaultView?.AbortController ?? AbortController)();
  let deadline: number | undefined;
  // Lazy readers can load additional styles after the window opens.
  const styles = new MutationObserver(records => {
    for (const record of records) record.addedNodes.forEach(addStyles);
  });
  styles.observe(document.head, { childList: true });
  popup.addEventListener("pagehide", onLost);
  const watch = window.setInterval(() => {
    try {
      if (!popup.closed && popup.document === target && slot.isConnected && header.isConnected &&
        (pending.size || slot.hasChildNodes())) return;
    } catch {
      // A navigation can make the original document inaccessible.
    }
    onLost();
  }, 800);
  return {
    research, popup, header, slot,
    whenStyled(ready, fail) {
      if (!pending.size) return ready();
      header.textContent = reader === "assistant" ? "正在打开研究助手…" : "正在打开报告…";
      deadline = window.setTimeout(fail, 8000);
      for (const link of pending) {
        link.addEventListener("error", fail, { signal: loading.signal });
        link.addEventListener("load", () => {
          pending.delete(link);
          if (pending.size) return;
          window.clearTimeout(deadline);
          header.textContent = "";
          ready();
        }, { signal: loading.signal });
      }
    },
    dispose() {
      loading.abort();
      window.clearTimeout(deadline);
      styles.disconnect();
      window.clearInterval(watch);
      try {
        if (!popup.closed && popup.document === target) {
          popup.removeEventListener("pagehide", onLost);
          popup.close();
        }
      } catch {
        // Never interact with a page that has replaced our document.
      }
    },
  };
}

export function useReadingWindow(research: string, reader: Reader, onRestore: (blocked: boolean) => void) {
  const [view, setView] = useState<ReadingWindow>();
  const current = useRef<ReadingWindow | undefined>(undefined);
  const restore = useRef(onRestore);
  useLayoutEffect(() => { restore.current = onRestore; });

  const release = (reveal = true) => {
    const active = current.current;
    if (!active) return;
    current.current = undefined;
    active.dispose();
    setView(undefined);
    if (reveal && active.research === research) restore.current(false);
  };
  useLayoutEffect(() => {
    const leave = () => release(false);
    window.addEventListener("pagehide", leave);
    window.addEventListener("session-expired", leave);
    return () => {
      window.removeEventListener("pagehide", leave);
      window.removeEventListener("session-expired", leave);
      leave();
    };
  }, [research, reader]);

  const focus = () => {
    const active = current.current;
    if (!active) return;
    try {
      if (!active.popup.closed && active.popup.document === active.slot.ownerDocument && active.slot.isConnected) {
        active.popup.focus();
        return;
      }
    } catch {
      // A navigation may have replaced the document.
    }
    release();
  };
  const open = () => {
    if (current.current) return focus();
    let popup: Window | null = null;
    try {
      const width = reader === "assistant" ? 510 : 1050;
      popup = window.open("", "_blank", `popup,width=${width},height=820,resizable=yes`);
      if (popup && !popup.closed) {
        const next = prepareWindow(popup, research, reader, () => {
          if (current.current === next) release();
        });
        current.current = next;
        next.whenStyled(() => {
          if (current.current === next) setView(next);
        }, () => {
          if (current.current !== next) return;
          release(false);
          restore.current(true);
        });
        return;
      }
    } catch {
      if (current.current) release(false);
      else popup?.close();
    }
    restore.current(true);
  };
  return { view: view?.research === research ? view : undefined, open, focus, release };
}
