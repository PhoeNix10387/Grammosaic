import { useEffect, useState } from "react";

export function useAssistantExpansion() {
  const assistantExpansionKey = "grammosaic.assistant-expanded";
  const [assistantExpanded, setAssistantExpanded] = useState(() => {
    try {
      const saved = localStorage.getItem(assistantExpansionKey);
      if (saved === "true" || saved === "false") return saved === "true";
      const layout = JSON.parse(
        localStorage.getItem("grammosaic.panel-layout.workspace-assistant") ??
          "null",
      );
      return layout?.placement !== "left" && layout?.placement !== "right";
    } catch {
      return true;
    }
  });
  useEffect(() => {
    try {
      localStorage.setItem(assistantExpansionKey, String(assistantExpanded));
    } catch {
      // The selected size remains available for the current page.
    }
  }, [assistantExpanded, assistantExpansionKey]);
  return [assistantExpanded, setAssistantExpanded] as const;
}
