import { useLayoutEffect, useRef } from "react";
import { createPortal } from "react-dom";

export type MarkChoice = {
  anchor: Element;
  title: string;
  rows: { ids: string[]; text: string; row: number }[];
  extend: boolean;
};

/** Keep the choice next to the mark, including in a modal's top layer. */
export function MarkChooser({
  choice,
  close,
  select,
}: {
  choice: MarkChoice;
  close: () => void;
  select: (ids: string[], extend: boolean) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const { anchor } = choice;
  const dismiss = (focus: boolean) => {
    close();
    if (focus && anchor.isConnected && "focus" in anchor)
      (anchor as SVGElement).focus({ preventScroll: true });
  };
  useLayoutEffect(() => {
    const node = ref.current!;
    const view = node.ownerDocument.defaultView!;
    const position = () => {
      const rect = anchor.getBoundingClientRect();
      const left = Math.min(rect.right + 8, view.innerWidth - node.offsetWidth - 12);
      const top = Math.min(rect.top, view.innerHeight - node.offsetHeight - 12);
      node.style.left = Math.max(12, left) + "px";
      node.style.top = Math.max(12, top) + "px";
    };
    position();
    node.querySelector("button")?.focus({ preventScroll: true });
    const outside = (event: Event) => {
      if (!node.contains(event.target as Node)) dismiss(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      event.preventDefault();
      dismiss(true);
    };
    view.addEventListener("keydown", escape, true);
    view.addEventListener("pointerdown", outside, true);
    view.addEventListener("focusin", outside, true);
    view.addEventListener("resize", position);
    view.addEventListener("scroll", position, true);
    return () => {
      view.removeEventListener("keydown", escape, true);
      view.removeEventListener("pointerdown", outside, true);
      view.removeEventListener("focusin", outside, true);
      view.removeEventListener("resize", position);
      view.removeEventListener("scroll", position, true);
    };
  }, [choice]);
  const names = new Set(choice.rows.map((row) => row.text));
  return createPortal(
    <div className="mark-chooser" role="group" aria-label={choice.title} ref={ref}>
      <strong>{choice.title}</strong>
      {choice.rows.map((row) => (
        <button
          key={row.row}
          type="button"
          onClick={(event) => {
            select(row.ids, choice.extend || event.shiftKey || event.metaKey || event.ctrlKey);
            dismiss(true);
          }}
        >
          {row.text}
          {names.size !== choice.rows.length && <small>　原表第 {row.row + 1} 行</small>}
        </button>
      ))}
      <button type="button" className="text-button" onClick={() => dismiss(true)}>
        取消
      </button>
    </div>,
    anchor.closest("dialog") ?? anchor.ownerDocument.body,
  );
}
