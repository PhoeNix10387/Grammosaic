import { useLayoutEffect, useRef, useState, type RefObject } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../../shared/Icon";
import type { NextStep } from "./RecommendationInput";
import "./discussion-sketch.css";

export type DiscussionSurface = {
  stage: RefObject<HTMLElement | null>;
  page: string;
  blank: boolean;
};

type Notice = { index: number; sketch: boolean };

/** Keep the first occurrence of each explanation in every reading of a proposal. */
export function directionDetails(step: NextStep) {
  const seen = new Set([step.title.trim()]);
  function once(text?: string | null) {
    if (!text?.trim() || seen.has(text.trim())) return;
    seen.add(text.trim());
    return text;
  }
  return { scope: once(step.sketch?.scope), reason: once(step.reason), consequence: once(step.consequence) };
}

export function DirectionDraft({
  step,
  onConfirm,
  onCancel,
}: {
  step: NextStep;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    box.current?.scrollIntoView?.({ block: "nearest" });
    box.current?.querySelector("button")?.focus({ preventScroll: true });
  }, []);
  return (
    <div ref={box} className="recommendation-confirmation" role="group" aria-label="添加到草稿">
      <p>保留原来的文字和引用，在末尾加入这句提问{step.references?.length ? "及其引用" : ""}。</p>
      <blockquote>{step.message}</blockquote>
      <div>
        <button type="button" onClick={onCancel}>
          保留原稿
        </button>
        <button type="button" onClick={onConfirm}>
          加入草稿
        </button>
      </div>
    </div>
  );
}

// A concept can have several labels or recur across study questions. A line is
// meaningful only when the assistant explicitly names a unique parent group.
function ScopeLink({ steps }: { steps: NextStep[] }) {
  const ref = useRef<SVGSVGElement>(null);
  const [curve, setCurve] = useState("");
  useLayoutEffect(() => {
    const svg = ref.current,
      parent = svg?.parentElement;
    if (!svg || !parent || steps.length < 2 || !window.ResizeObserver) return;
    const measure = () => {
      const origin = svg.getBoundingClientRect();
      const paths: string[] = [];
      for (const [i, item] of steps.entries()) {
        const name = item.sketch?.from_group?.trim();
        const sources = steps.flatMap((step, index) =>
          index !== i && step.sketch?.groups?.some((group) => group.trim() === name) ? [index] : [],
        );
        if (!name || sources.length !== 1 || Math.abs(i - sources[0]) !== 1) continue;
        const source = sources[0];
        const groups = steps[source].sketch?.groups ?? [];
        if (groups.filter((group) => group.trim() === name).length !== 1) continue;
        const j = groups.findIndex((group) => group.trim() === name);
        const a = parent
          .querySelector(`[data-scope-group="${source}-${j}"]`)
          ?.getBoundingClientRect();
        const z = parent.querySelector(`[data-scope-target="${i}"]`)?.getBoundingClientRect();
        if (!a || !z || (a.right > z.left && z.right > a.left)) continue;
        const x = (i > source ? a.right : a.left) - origin.left;
        const y = a.top + a.height / 2 - origin.top;
        const end = (i > source ? z.left : z.right) - origin.left;
        const mid = (x + end) / 2;
        for (const row of parent.querySelectorAll(`[data-scope="${i}"] [data-scope-group]`)) {
          const { top, height } = row.getBoundingClientRect();
          const stop = top + height / 2 - origin.top;
          paths.push(`M ${x} ${y} C ${mid} ${y} ${mid} ${stop} ${end} ${stop}`);
        }
      }
      setCurve(paths.join(" "));
    };
    const resize = new ResizeObserver(measure);
    resize.observe(parent);
    parent.querySelectorAll("h3,p,li").forEach((el) => resize.observe(el));
    measure();
    return () => resize.disconnect();
  }, [steps]);
  return (
    <svg ref={ref} aria-hidden="true" className="sketch-link">
      <path d={curve} />
    </svg>
  );
}

export function DiscussionSketch({
  surface,
  steps,
  offer,
  onUse,
  onCancel,
  onClose,
  explicit,
  disabled,
}: {
  surface: DiscussionSurface;
  steps: NextStep[];
  offer?: Notice;
  onUse: (index: number, confirmed?: boolean) => void;
  onCancel: () => void;
  onClose: () => void;
  explicit: boolean;
  disabled: boolean;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useLayoutEffect(() => {
    if (explicit) heading.current?.focus({ preventScroll: true });
  }, [explicit]);
  const stage = surface.stage.current;
  if (!stage) return null;
  return createPortal(
    <section
      aria-label="讨论草图"
      className="direction-sketch"
      onWheel={(event) => event.stopPropagation()}
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        event.stopPropagation();
        if (offer) onCancel();
        else onClose();
      }}
    >
      <header>
        <span>讨论草图</span>
        <button type="button" onClick={onClose}>
          {surface.blank ? "收起对照" : "回到原处"} <Icon name="close" size={15} />
        </button>
      </header>
      <div className="sketch-paper">
        <h2 ref={heading} tabIndex={-1}>
          接下来想弄清什么？
        </h2>
        <div className="sketch-columns">
          {steps.map((step, index) => {
            const sketch = step.sketch;
            const { scope, reason, consequence } = directionDetails(step);
            const options = sketch?.groups ?? [];
            return (
              <article key={index} data-scope={index}>
                <h3>
                  {step.title}
                  {sketch?.preferred && <small>建议先看</small>}
                </h3>
                <p>{scope ?? reason}</p>
                <div data-scope-target={index} className="sketch-groups">
                  {sketch?.from_group && <span>从「{sketch.from_group}」中细分</span>}
                  {!!options.length && (
                    <ul aria-label="设想的分组">
                      {options.map((group, row) => (
                        <li
                          key={row}
                          data-scope-group={index + "-" + row}
                          className={
                            steps.some((s, j) => index !== j && s.sketch?.from_group === group)
                              ? "linked"
                              : undefined
                          }
                        >
                          {group}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div className="sketch-reason">
                  {scope && reason && <p>{reason}</p>}
                  {consequence && <p>{consequence}</p>}
                </div>
                <div>
                  <button
                    type="button"
                    className="sketch-draft"
                    disabled={disabled}
                    aria-label={"起草提问：" + step.title}
                    onClick={() => onUse(index)}
                  >
                    起草提问 <Icon name="arrow-right" size={16} />
                  </button>
                  {offer?.sketch && offer.index === index && (
                    <DirectionDraft
                      step={step}
                      onCancel={onCancel}
                      onConfirm={() => onUse(index, true)}
                    />
                  )}
                </div>
              </article>
            );
          })}
          <ScopeLink steps={steps} />
        </div>
        <footer>起草后可以修改，也可以直接在助手里提出自己的想法。</footer>
      </div>
    </section>,
    stage,
  );
}

export function PastDirections({ steps, selected }: { steps: NextStep[]; selected: number[] }) {
  return (
    <details className="past-directions">
      <summary>当时的建议（{steps.length}）</summary>
      {steps.map((step, i) => {
        const { scope, reason, consequence } = directionDetails(step);
        return (
          <div key={i}>
            <strong>{step.title}</strong>
            {selected.includes(i) && <small>曾据此提问</small>}
            {scope && <p>{scope}</p>}
            {reason && <p>{reason}</p>}
            {consequence && <p>{consequence}</p>}
          </div>
        );
      })}
    </details>
  );
}
