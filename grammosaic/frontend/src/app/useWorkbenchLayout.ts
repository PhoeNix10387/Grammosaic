import { useEffect, useLayoutEffect, useState, type RefObject } from "react";
import { readLayout, type Placement } from "../shared/WorkspacePanel";
import type { WorkPage } from "./WorkPageTabs";

// A report and its analysis share the same dock, including when following a citation.
type Scope = Exclude<WorkPage["group"], "reports"> | "overview";
type Panel = "materials" | "assistant";
const preferenceKey = "grammosaic.workspace.placements";
type Preferences = Partial<Record<Scope | "shelf", Placement>>;

function preferences(): Preferences {
  try {
    const saved = localStorage.getItem(preferenceKey);
    if (saved) {
      const data = JSON.parse(saved);
      return Object.fromEntries(Object.entries(data).filter(([key, value]) =>
        ["materials", "processing", "analyses", "overview", "shelf"].includes(key) &&
        ((typeof value === "string" && ["left", "right", "floating"].includes(value)) ||
         (value === "bottom" && key !== "shelf"))));
    }
    // The previous desktop recorded its initial floating position even when
    // untouched. Only adopt a floating window if it has custom dimensions.
    const legacy = (panel: Panel, fallback: "left" | "right") => {
      const saved = readLayout("workspace-" + panel, panel === "assistant" ? 344 : 300);
      return (saved.placement === "floating" && !saved.floatingWidth && !saved.floatingHeight) ||
        (panel === "materials" && saved.placement === "bottom")
        ? fallback : saved.placement;
    };
    const assistant = legacy("assistant", "right");
    return { analyses: assistant, materials: assistant, processing: assistant, overview: assistant,
      shelf: legacy("materials", "left") };
  } catch {
    return {};
  }
}

// Observe the remaining reading area after both docks and the directory have
// taken their space. Changing this value must not write a layout preference.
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
  scope: Scope, collapsed: boolean, detached: boolean, stage: RefObject<HTMLElement | null>,
) {
  const sideBySide = useReadingSpace(stage);
  const [saved, setSaved] = useState(preferences);
  const [focused, setFocused] = useState(false);
  const [hiddenWindows, setHiddenWindows] = useState(false);
  const [materials, setMaterials] = useState(false);
  const [width, setWidth] = useState(() => window.innerWidth);
  const narrow = width < 760;
  const [front, setFront] = useState<Panel>();
  const assistant = saved[scope] ?? "right";
  const shelf = saved.shelf ?? "left";
  useEffect(() => {
    const fit = () => {
      setWidth(window.innerWidth);
      if (window.innerWidth >= 1000) setFront(undefined);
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
  const show = (panel: Panel, open: boolean) => {
    if (open) {
      setFocused(false);
      setHiddenWindows(false);
    }
    if (width < 1000) setFront(open ? panel : undefined);
  };
  const setMaterialsOpen = (open: boolean) => {
    if (!narrow) setMaterials(open);
    show("materials", open);
  };
  const hasWindows = !narrow && !focused && (
    (materials && shelf === "floating") || (!detached && !collapsed && assistant === "floating")
  );
  const oneSide = !detached && width < 1000 && shelf !== "floating" &&
    (assistant === "left" || assistant === "right");
  const place = (panel: Panel, placement: Placement) => {
    setSaved(current => ({ ...current, [panel === "materials" ? "shelf" : scope]: placement }));
    show(panel, true);
  };
  return {
    focused, setFocused, narrow, front, show, place, sideBySide,
    assistant, shelf, setMaterialsOpen,
    assistantOpen: !detached && !focused && (narrow ? front === "assistant" :
      !(oneSide && materials && front !== "assistant") &&
      !collapsed && !(hiddenWindows && assistant === "floating")),
    materialsOpen: !focused && (narrow ? front === "materials" :
      materials && !(oneSide && front === "assistant") && !(hiddenWindows && shelf === "floating")),
    hasWindows, hiddenWindows, setHiddenWindows,
    reset() {
      setSaved(current => ({ ...current, [scope]: "right", shelf: "left" }));
      setFocused(false);
      setHiddenWindows(false);
    },
  };
}
