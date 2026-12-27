import { useEffect, useRef, useState } from "react";
import { Icon } from "../../shared/Icon";
import type { GraphChange } from "./graphChanges";
import "./graph-progress.css";

export function GraphProgress({
  changes,
  visit,
  clear,
  onGraph,
}: {
  changes: GraphChange[];
  visit: (change: GraphChange) => void;
  clear: () => void;
  onGraph: boolean;
}) {
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const [expanded, expand] = useState(false);
  const label = onGraph ? "近期变化" : "研究图有更新";
  useEffect(() => {
    if (!expanded) return;
    const close = (event: Event) => {
      if (!root.current?.contains(event.target as Node)) expand(false);
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("focusin", close);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("focusin", close);
    };
  }, [expanded]);
  return (
    <div
      className="graph-progress"
      ref={root}
      onKeyDown={(event) => {
        if (expanded && event.key === "Escape") {
          event.stopPropagation();
          event.preventDefault();
          expand(false);
          trigger.current?.focus();
        }
      }}
    >
      <button
        className="study-tool"
        type="button"
        ref={trigger}
        aria-label={label + "，共 " + changes.length + " 项"}
        aria-expanded={expanded}
        onClick={() => expand(!expanded)}
      >
        <Icon name="tree" size={16} />
        <span role="status">
          {label}
          <b>{changes.length}</b>
        </span>
      </button>
      {expanded && (
        <section aria-label="研究图变化">
          <header>
            <strong>{changes.some((c) => c.report) ? "研究进展" : "在研究图中查看"}</strong>
            <button type="button" onClick={clear}>
              清除高亮
            </button>
          </header>
          <div>
            {changes.map((change) => (
              <button
                type="button"
                key={JSON.stringify([change.kind, change.question, change.analysis, change.report, change.label])}
                onClick={() => {
                  expand(false);
                  visit(change);
                }}
              >
                <small data-change={change.review ? "review" : change.kind}>
                  {change.label}{change.records && change.records.length > 1 ? ` ${change.records.length} 条` : ""}
                </small>
                <span title={change.statement ? change.title : undefined}>{change.statement || change.title}</span>
                <Icon name="arrow-right" size={14} />
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
