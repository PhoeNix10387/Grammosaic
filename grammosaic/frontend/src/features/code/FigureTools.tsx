import type { ReactNode } from "react";
import { createPortal } from "react-dom";

export function FigureTitle({ title, navigation }: { title: string; navigation?: ReactNode }) {
  return (
    <div className="native-code-intro">
      <h3 className="scientific-reading-title">{title}</h3>
      {navigation}
    </div>
  );
}

export function FigureTools({ slot, children }: { slot?: HTMLElement | null; children: ReactNode }) {
  const tools = <div className="native-code-actions">{children}</div>;
  return slot ? createPortal(tools, slot) : tools;
}
