import type { KeyboardEvent } from "react";
import "./spatial-keyboard.css";

/** The canvas is one Tab stop. Its visible scientific objects remain separately operable. */
export const spatialObjectKeys = "Enter 浏览对象，左右键切换，Enter 或空格操作，Esc 返回画布";

export function navigateSpatialObjects(event: KeyboardEvent<SVGSVGElement>) {
  if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return false;
  const canvas = event.currentTarget;
  const entering = event.target === canvas;
  if (entering && event.key !== "Enter") return false;
  if (!entering && event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    canvas.focus({ preventScroll: true });
    return true;
  }
  if (!entering && !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return false;
  const marks = Array.from(canvas.querySelectorAll<SVGElement>('[role="button"][tabindex]:not([aria-hidden="true"])'));
  const backwards = event.key === "ArrowLeft" || event.key === "End";
  const fromEnd = event.key === "End";
  const current = marks.indexOf(event.target as SVGElement);
  const start = entering || event.key === "Home" ? 0 : fromEnd ? marks.length - 1 : current + (backwards ? -1 : 1);
  const bounds = canvas.getBoundingClientRect();
  for (let i = start; i >= 0 && i < marks.length; i += backwards ? -1 : 1) {
    const mark = marks[i];
    const r = mark.getBoundingClientRect();
    if (r.width > 0 && r.height > 0 && r.right > bounds.left && r.left < bounds.right &&
        r.bottom > bounds.top && r.top < bounds.bottom) {
      mark.focus({ preventScroll: true });
      break;
    }
  }
  event.preventDefault();
  return true;
}
