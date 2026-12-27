import { useEffect, useLayoutEffect, useState, type RefObject } from "react";
import type { Placement } from "../shared/WorkspacePanel";
import type { WorkPage } from "./WorkPageTabs";

// A report and its analysis share the same dock, including when following a citation.
type Scope = Exclude<WorkPage["group"], "reports"> | "overview";
const preferenceKey = "grammosaic.workspace.placements";
type Preferences = Partial<Record<Scope, Placement>>;

function preferences(): Preferences {
  try {
    const data = JSON.parse(localStorage.getItem(preferenceKey) || "{}");
    return Object.fromEntries(
      Object.entries(data).filter(
        ([key, value]) =>
          ["materials", "processing", "analyses", "overview"].includes(key) &&
          typeof value === "string" &&
          ["left", "right", "floating", "bottom"].includes(value),
      ),
    );
  } catch {
    return {};
  }
}

function useReadingSpace(stage: RefObject<HTMLElement | null>) {
  const [sideBySide, setSideBySide] = useState(true);
  useLayoutEffect(() => {
    const element = stage.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const measure = () => {
      if (element.clientWidth) setSideBySide(element.clientWidth >= 960);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [stage]);
  return sideBySide;
}

export function useWorkbenchLayout(
  scope: Scope,
  collapsed: boolean,
  detached: boolean,
  stage: RefObject<HTMLElement | null>,
) {
  const sideBySide = useReadingSpace(stage);
  const [saved, setSaved] = useState(preferences);
  const [focused, setFocused] = useState(false);
  const [hiddenWindows, setHiddenWindows] = useState(false);
  const [narrow, setNarrow] = useState(() => window.innerWidth < 760);
  const [front, setFront] = useState<"assistant">();
  const assistant = saved[scope] ?? "right";
  useEffect(() => {
    const fit = () => {
      setNarrow(window.innerWidth < 760);
      if (window.innerWidth >= 760) setFront(undefined);
    };
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, []);
  useEffect(() => {
    try {
      localStorage.setItem(preferenceKey, JSON.stringify(saved));
    } catch {
      // In private browsing the current session can still change layout.
    }
  }, [saved]);
  const show = (open: boolean) => {
    if (open) {
      setFocused(false);
      setHiddenWindows(false);
    }
    if (narrow) setFront(open ? "assistant" : undefined);
  };
  const hasWindows =
    !narrow && !focused && !detached && !collapsed && assistant === "floating";
  return {
    focused,
    setFocused,
    narrow,
    front,
    show,
    sideBySide,
    assistant,
    place: (placement: Placement) =>
      setSaved((current) => ({ ...current, [scope]: placement })),
    assistantOpen:
      !detached &&
      !focused &&
      (narrow
        ? front === "assistant"
        : !collapsed && !(hiddenWindows && assistant === "floating")),
    hasWindows,
    hiddenWindows,
    setHiddenWindows,
    reset() {
      setSaved((current) => ({ ...current, [scope]: "right" }));
      setFocused(false);
      setHiddenWindows(false);
    },
  };
}
