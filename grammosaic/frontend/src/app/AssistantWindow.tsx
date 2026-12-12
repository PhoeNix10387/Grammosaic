import { useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../shared/Icon";
import "./assistant-window.css";

type AssistantWindow = {
  research: string;
  popup: Window;
  header: HTMLElement;
  slot: HTMLElement;
  whenStyled: (ready: () => void, fail: () => void) => void;
  dispose: () => void;
};

// This page owns the form and its requests. The second screen gets a document
// with styles and a place for the existing portal, never a second app root.
function prepareWindow(popup: Window, research: string, onLost: () => void): AssistantWindow {
  const target = popup.document;
  popup.opener = null;
  target.documentElement.lang = document.documentElement.lang || "zh-CN";
  target.body.className = "assistant-window";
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
        (pending.size || slot.querySelector(".assistant-dock-content"))) return;
    } catch {
      // A navigation can make the original document inaccessible.
    }
    onLost();
  }, 800);
  return {
    research, popup, header, slot,
    whenStyled(ready, fail) {
      if (!pending.size) return ready();
      header.textContent = "正在打开研究助手…";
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

export function useAssistantWindow(research: string, onRestore: (blocked: boolean) => void) {
  const [view, setView] = useState<AssistantWindow>();
  const current = useRef<AssistantWindow | undefined>(undefined);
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
  }, [research]);

  const focus = () => {
    const active = current.current;
    if (!active) return;
    try {
      if (!active.popup.closed && active.popup.document === active.slot.ownerDocument && active.slot.isConnected) {
        active.popup.focus();
        return;
      }
    } catch {
      // Reclaim the single composer if the second window is no longer ours.
    }
    release();
  };
  const open = () => {
    if (current.current) return focus();
    let popup: Window | null = null;
    try {
      popup = window.open("", "_blank", "popup,width=510,height=820,resizable=yes");
      if (popup && !popup.closed) {
        const next = prepareWindow(popup, research, () => {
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

export function AssistantWindowBar({ view, title, onReturn }: {
  view: AssistantWindow;
  title: string;
  onReturn: () => void;
}) {
  useLayoutEffect(() => {
    view.slot.ownerDocument.title = "研究助手 · " + title + " · Grammosaic";
  }, [title, view]);
  return createPortal(<>
    <div className="assistant-window-title">
      <strong><Icon name="chat" size={17} />研究助手</strong>
      <span title={title}>{title}</span>
    </div>
    <button type="button" className="text-button" title="前往主窗口" aria-label="前往主窗口"
      onClick={() => window.focus()}><Icon name="locate" size={17} /></button>
    <button type="button" className="assistant-window-return" onClick={onReturn}>
      <Icon name="contract" size={16} />收回助手
    </button>
  </>, view.header);
}
