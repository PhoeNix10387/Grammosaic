import { createContext, useContext, useEffect, useRef, useState } from "react";
import { Icon } from "./Icon";
import "./action-hint.css";

export const LocalAccount = createContext("");
const shown = new Set<string>();

/** Only a visible, usable control can spend a first-use hint. It stays available on request. */
export function ActionHint({ name, children }: { name: string; children: string }) {
  const account = useContext(LocalAccount);
  const key = "grammosaic.action-hint." + account + "." + name;
  const [open, setOpen] = useState(false);
  const host = useRef<HTMLSpanElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const node = host.current;
    if (!node) return;
    const reveal = () => {
      if (shown.has(key)) return;
      shown.add(key);
      try {
        if (localStorage.getItem(key)) return;
        localStorage.setItem(key, "seen");
      } catch {
        /* Per-tab hints also work in a restricted browser. */
      }
      setOpen(true);
    };
    if (typeof IntersectionObserver === "undefined") {
      reveal();
      return;
    }
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((item) => item.isIntersecting)) {
        reveal();
        observer.disconnect();
      }
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [key]);
  return (
    <span
      className="action-hint"
      ref={host}
      onKeyDown={(e) => {
        if (open && e.key === "Escape") {
          e.stopPropagation();
          setOpen(false);
          button.current?.focus();
        }
      }}
    >
      {open && <span>{children}</span>}
      <button
        type="button"
        ref={button}
        className="icon-button"
        aria-expanded={open}
        aria-label={(open ? "关闭" : "查看") + name + "操作提示"}
        title={open ? "收起提示" : children}
        onClick={() => setOpen(!open)}
      >
        <Icon name={open ? "close" : "info"} size={15} />
      </button>
    </span>
  );
}
