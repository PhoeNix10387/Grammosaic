import { createContext, useContext, useRef, useState, useSyncExternalStore } from "react";
import { operationId } from "./api/client";
import { createPortal } from "react-dom";
import { ModalAssistantContext } from "./ModalAssistant";
import { Modal } from "./Modal";
import "./browser-drafts.css";

// Session ownership is independent of the research last open in the workbench.
// A closed tab can hand its drafts to a later visit. Active tabs never share a writer.
export const sessionValue = (key: string, value?: string | null) => {
  try {
    if (value === null) sessionStorage.removeItem(key);
    else if (value !== undefined) sessionStorage.setItem(key, value);
    return sessionStorage.getItem(key);
  } catch {
    return null;
  }
};
type Slot = "interest" | "creating" | "question" | "delivery" | "choice" | "reader";
type Status = "enabled" | "off" | "unavailable";

export function followingKey(owner: string | undefined, research = "") {
  const scope = owner ? encodeURIComponent(owner) + ":" : "";
  return "grammosaic:following:" + scope + research;
}

export class BrowserDrafts {
  readonly owner: string;
  private readonly prefix: string;
  private readonly tab: string;
  private readonly logoutAtOpen: string | null = null;
  private state: Status = "enabled";
  private listeners = new Set<() => void>();
  private session = new AbortController();
  private recent = new Map<string, string>();
  private deleted = new Set<string>();
  private onDeleted?: (research: string) => void;

  constructor(owner: string) {
    this.owner = owner;
    this.prefix = "grammosaic.drafts." + encodeURIComponent(owner) + ":";
    const session = this.prefix + "window";
    const duplicate =
      typeof window !== "undefined" &&
      window.opener &&
      performance.getEntriesByType?.("navigation")[0] &&
      (performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming).type ===
        "navigate";
    let tab = !duplicate && sessionValue(session);
    try {
      this.logoutAtOpen = localStorage.getItem(this.prefix + "logout");
      const last = localStorage.getItem(this.prefix + "last");
      if (!tab && last && !duplicate) tab = last;
      if (localStorage.getItem(this.prefix + "disabled")) this.state = "off";
      if (last && last === tab) localStorage.removeItem(this.prefix + "last");
    } catch {
      this.state = "unavailable";
    }
    this.tab = tab || operationId();
    if (!sessionValue(session, this.tab)) this.state = "unavailable";
  }

  status = () => this.state;
  get untilLogout() { return this.session.signal; }
  get signedOut() { return this.session.signal.aborted; }
  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  private change = (status: Status) => {
    if (this.state === status) return;
    this.state = status;
    this.listeners.forEach((listener) => listener());
  };
  private key(slot: Slot, research = "") {
    return this.prefix + "page:" + this.tab + ":" + JSON.stringify([slot, research]);
  }

  // A flush on pagehide can run before another tab's storage event arrives.
  private sameLogin() {
    return localStorage.getItem(this.prefix + "logout") === this.logoutAtOpen;
  }

  connect(expire?: () => void, onDeleted?: (research: string) => void) {
    this.onDeleted = onDeleted;
    const leave = () => {
      if (this.state !== "enabled" || this.signedOut) return;
      try {
        if (!this.sameLogin()) return;
        if (this.keys().some((key) => key.startsWith(this.prefix + "page:" + this.tab + ":")))
          localStorage.setItem(this.prefix + "last", this.tab);
      } catch {
        this.change("unavailable");
      }
    };
    const changed = (event: StorageEvent) => {
      if (event.key === this.prefix + "deleted" && event.newValue)
        this.removeResearch(event.newValue, false);
      if (event.key === this.prefix + "disabled") this.change(event.newValue ? "off" : "enabled");
      if (event.key === this.prefix + "clear" || !event.key) this.recent.clear();
      if (event.key === this.prefix + "logout" && event.newValue !== this.logoutAtOpen) {
        sessionValue("research:" + this.owner, null);
        this.recent.clear();
        this.session.abort();
        expire?.();
      }
    };
    window.addEventListener("pagehide", leave);
    window.addEventListener("storage", changed);
    return () => {
      this.onDeleted = undefined;
      window.removeEventListener("pagehide", leave);
      window.removeEventListener("storage", changed);
    };
  }

  read<T>(slot: Slot, research = ""): T | undefined {
    if (this.signedOut || this.state !== "enabled" || this.wasDeleted(research)) return;
    const key = this.key(slot, research);
    try {
      if (!this.sameLogin()) return;
      const bytes = localStorage.getItem(key);
      const value = bytes ? JSON.parse(bytes) : undefined;
      if (bytes && value && typeof value === "object") {
        this.recent.set(key, bytes);
        return value;
      }
    } catch {
      /* A corrupt draft cannot prevent opening or sending in this study. */
    }
  }

  write(slot: Slot, research: string, value: object | undefined) {
    if (this.signedOut || this.state !== "enabled" || this.wasDeleted(research)) return;
    if (slot === "creating" && value && "id" in value &&
        typeof value.id === "string" && this.wasDeleted(value.id)) return;
    const key = this.key(slot, research);
    try {
      if (!this.sameLogin()) return;
      if (!value) {
        localStorage.removeItem(key);
        this.recent.delete(key);
        return;
      }
      const bytes = JSON.stringify(value, (_, item) => (item instanceof Blob ? undefined : item));
      if (this.recent.get(key) === bytes) return;
      try {
        localStorage.setItem(key, bytes);
      } catch (error) {
        // A long list of reading positions must never crowd out a message,
        // an in-flight delivery, or a pending decision.
        if (slot === "reader") throw error;
        const reader = this.key("reader", research);
        if (!localStorage.getItem(reader)) throw error;
        localStorage.removeItem(reader);
        this.recent.delete(reader);
        localStorage.setItem(key, bytes);
      }
      this.recent.set(key, bytes);
    } catch {
      this.recent.delete(key);
      try {
        localStorage.removeItem(key);
      } catch {
        /* Access may have been revoked. */
      }
      if (slot === "reader") return false;
      this.change("unavailable");
    }
  }

  private keys(prefix = this.prefix + "page:") {
    const keys: string[] = [];
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (key?.startsWith(prefix)) keys.push(key);
    }
    return keys;
  }
  hasDrafts() {
    try {
      return this.keys().some((k) => !k.includes(':["reader",'));
    } catch {
      return false;
    }
  }
  wasDeleted(research: string) {
    return this.deleted.has(research);
  }
  private researchOf(key: string): string | undefined {
    try {
      const [slot, id] = JSON.parse(key.slice(key.indexOf('["')));
      const identity = slot === "creating"
        ? JSON.parse(localStorage.getItem(key) || "{}")?.id
        : id;
      return typeof identity === "string" && identity ? identity : undefined;
    } catch {
      // One damaged draft must not prevent removing other drafts.
      return undefined;
    }
  }
  /** Capture before requesting a full directory. A new draft started during the read is unrelated. */
  savedResearches() {
    const ids = new Set<string>();
    const previous = sessionValue("research:" + this.owner);
    if (previous) ids.add(previous);
    try {
      for (const key of this.keys()) {
        const id = this.researchOf(key);
        if (id) ids.add(id);
      }
      const prefix = followingKey(this.owner);
      for (const key of this.keys(prefix)) ids.add(key.slice(prefix.length));
    } catch {
      this.change("unavailable");
    }
    return ids;
  }
  removeResearch(research: string, notify = true) {
    if (!research || this.deleted.has(research)) return;
    this.deleted.add(research);
    const last = "research:" + this.owner;
    if (sessionValue(last) === research) sessionValue(last, null);
    this.clear(research);
    try {
      localStorage.removeItem(followingKey(this.owner, research));
      if (notify) {
        // Share only an identity, and leave no persistent history of deleted studies.
        const signal = this.prefix + "deleted";
        localStorage.setItem(signal, research);
        localStorage.removeItem(signal);
      }
    } catch {
      this.change("unavailable");
    }
    this.onDeleted?.(research);
  }
  clear(research?: string) {
    // Another window can have removed the storage keys before notifying us.
    // The in-memory write cache must drop its copies, too.
    this.recent.clear();
    try {
      for (const key of this.keys()) {
        if (!research || this.researchOf(key) === research) {
          localStorage.removeItem(key);
        }
      }
      if (!research) {
        localStorage.removeItem(this.prefix + "last");
        localStorage.setItem(this.prefix + "clear", operationId());
      }
    } catch {
      this.change("unavailable");
    }
  }
  enable(on: boolean) {
    try {
      if (on) localStorage.removeItem(this.prefix + "disabled");
      else {
        localStorage.setItem(this.prefix + "disabled", "1");
        this.clear();
      }
      this.change(on ? "enabled" : "off");
    } catch {
      this.change("unavailable");
    }
  }
  logout() {
    this.session.abort();
    sessionValue("research:" + this.owner, null);
    try {
      localStorage.setItem(this.prefix + "logout", operationId());
    } catch {
      // Free space for the notification even when the first write hit quota.
      this.clear();
      try {
        localStorage.setItem(this.prefix + "logout", operationId());
      } catch {
        this.change("unavailable");
      }
      return;
    }
    this.clear();
  }
}
export const DraftContext = createContext<BrowserDrafts | undefined>(undefined);

const noop = () => () => {};
const noDrafts = () => "off" as const;
export function useBrowserDrafts() {
  const book = useContext(DraftContext);
  const status = useSyncExternalStore(book?.subscribe ?? noop, book?.status ?? noDrafts);
  return { book, status };
}

export function DraftSettings({ compact = false }: { compact?: boolean }) {
  const { book, status } = useBrowserDrafts();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const trigger = useRef<HTMLButtonElement>(null);
  if (!book) return null;
  return (
    <>
      <button
        type="button"
        ref={trigger}
        className="draft-settings"
        onClick={() => {
          setNote("");
          setOpen(true);
        }}
      >
        {compact && status === "enabled"
          ? "本机草稿"
          : status === "off"
            ? "本机保存已关闭"
            : status === "unavailable"
              ? "无法在本机保存"
              : "管理本机草稿"}
      </button>
      {open &&
        createPortal(
          <ModalAssistantContext.Provider value={null}>
            <Modal title="本机草稿" className="browser-drafts-dialog" close={() => setOpen(false)}>
              <div className="draft-notice">
                <p>
                  本机保存未发送的文字和引用，还会记住各窗口的工作页、阅读路径和最近关闭的页面。退出账户会清除这些副本。
                </p>
                <p>
                  清除副本不会删除研究中的材料和加工草稿。关闭本机保存后，当前输入仍在，离开后无法从本机恢复。
                </p>
                <div>
                  <button
                    type="button"
                    role="switch"
                    aria-label="在本机保留草稿"
                    aria-checked={status === "enabled"}
                    onClick={() => {
                      book.enable(status !== "enabled");
                      setNote("");
                    }}
                  >
                    {status === "enabled" ? "关闭本机保存" : "开启本机保存"}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      book.clear();
                      setNote("已清除本账户在此浏览器保存的副本。");
                    }}
                  >
                    清除保存的副本
                  </button>
                </div>
                <span role="status">
                  {status === "unavailable"
                    ? "浏览器无法保存草稿。关闭页面前请复制要保留的文字。"
                    : note}
                </span>
              </div>
            </Modal>
          </ModalAssistantContext.Provider>,
          trigger.current?.ownerDocument.body ?? document.body,
        )}
    </>
  );
}
