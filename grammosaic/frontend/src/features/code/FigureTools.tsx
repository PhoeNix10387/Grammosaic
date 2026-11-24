import type { ReactNode } from "react";
import { createPortal } from "react-dom";

export function FigureTools({ slot, children }: { slot?: HTMLElement | null; children: ReactNode }) {
  const tools = <div className="native-code-actions">{children}</div>;
  return slot ? createPortal(tools, slot) : tools;
}
