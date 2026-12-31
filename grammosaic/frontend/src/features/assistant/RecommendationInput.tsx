import { useContext, useLayoutEffect, useRef, useState } from "react";
import { directionDetails, DirectionDraft, DiscussionSketch, type DiscussionSurface } from "./DiscussionSketch";
import { RecallAssistantContext } from "../../shared/ModalAssistant";
import { Icon } from "../../shared/Icon";
import type { components } from "../../shared/api/generated";
import "./recommendation-input.css";

export type NextStep = NonNullable<components["schemas"]["TaskResult"]["next_steps"]>[number];

export function RecommendationInput({
  steps, progressing, independent = false, disabled, hasDraft, onUse, surface,
}: {
  steps: NextStep[];
  progressing: boolean;
  independent?: boolean;
  disabled: boolean;
  hasDraft: boolean;
  onUse: (index: number) => void;
  surface?: DiscussionSurface;
}) {
  const [offer, setOffer] = useState<{index: number; sketch: boolean}>();
  const trigger = useRef<HTMLButtonElement>(null);
  const [visible, setVisible] = useState(() =>
    surface?.blank && !hasDraft && steps.every(step => !!step.sketch) ? "auto" : "closed");
  const multiple = steps.length > 1;
  const detached = !!useContext(RecallAssistantContext);
  const canCompare = !!surface?.stage.current && !progressing && multiple;
  const showSketch = canCompare && (visible === "open" || (visible === "auto" && surface.blank));
  const previous = useRef(surface?.page);
  useLayoutEffect(() => {
    if (!hasDraft) setOffer(undefined);
    if (previous.current !== surface?.page || (visible === "auto" && !surface?.blank)) {
      previous.current = surface?.page;
      setVisible("closed");
      setOffer(undefined);
    }
  }, [surface?.page, surface?.blank, visible, hasDraft]);
  if (!steps.length) return null;
  const choose = (index: number, sketch: boolean, confirmed = false) => {
    if (disabled) return;
    if (hasDraft && !confirmed) {
      setOffer({index, sketch});
    } else {
      onUse(index);
      setOffer(undefined);
    }
  };
  function close() {
    setVisible("closed");
    setOffer(undefined);
    trigger.current?.focus({preventScroll: true});
  }
  const stepContent = (step: NextStep, index: number) => {
    const { scope, reason, consequence } = directionDetails(step);
    if (progressing) return <>
      <strong>{step.title}</strong>
      {scope && <p>{scope}</p>}
      {reason && <p>{reason}</p>}
      {consequence && <p className="recommendation-consequence">{consequence}</p>}
    </>;
    return (
      <>
        <button type="button" title="填入输入框，编辑后发送" aria-label={`填入输入框：${step.title}`}
          disabled={disabled} className="recommendation-title" onClick={() => choose(index, false)}>
          <span className="recommendation-text">{step.title}{step.sketch?.preferred && <small>建议先看</small>}</span>
          {!showSketch && <>
            {scope && <span className="recommendation-reason">{scope}</span>}
            {reason && <span className="recommendation-reason">{reason}</span>}
            {consequence && <span className="recommendation-consequence">{consequence}</span>}
          </>}
          <Icon name="arrow-right" size={16} className="recommendation-action" />
        </button>
        {!offer?.sketch && offer?.index === index &&
          <DirectionDraft step={step} onCancel={() => setOffer(undefined)} onConfirm={() => choose(index, false, true)} />}
      </>
    );
  };
  return (
    <section className={`assistant-recommendation${showSketch ? " direction-short" : ""}`}
      aria-label={progressing ? "研究接续" : "下一步建议"}>
      {canCompare && <button ref={trigger} type="button" className="open-directions" aria-expanded={!!showSketch}
        onClick={() => { if (showSketch) close(); else { setOffer(undefined); setVisible("open"); } }}>
        <Icon name="compare" size={16} />
        {showSketch ? "收起讨论草图" : steps.length === 2 ? "对比这两种思路" : `对比这 ${steps.length} 种思路`}
      </button>}
      {surface && showSketch && <DiscussionSketch
        steps={steps} surface={surface} disabled={disabled} explicit={visible === "open"}
        offer={offer} onCancel={() => setOffer(undefined)} onClose={close}
        onUse={(i, confirmed) => choose(i, true, confirmed)}
      />}
      {/* Only a separate window needs its own actions while the sketch is open. */}
      {(!showSketch || detached) && <>
        <div className="recommendation-heading">
          <span className="recommendation-label">
            {progressing ? "研究接续" : independent ? "也可以先做" : "接下来可以"}
          </span>
          {!progressing && <small>{hasDraft ? "加入前可确认" : "点击填入，可再修改"}</small>}
        </div>
        {!progressing && multiple ? (
          <ul>{steps.slice(0, 2).map((step, i) => <li key={i}>{stepContent(step, i)}</li>)}</ul>
        ) : stepContent(steps[0], 0)}
        {!progressing && steps.length > 2 && (
          <details>
            <summary>另有 {steps.length - 2} 个方向</summary>
            <ul>{steps.slice(2).map((step, i) => <li key={i + 2}>{stepContent(step, i + 2)}</li>)}</ul>
          </details>
        )}
      </>}
    </section>
  );
}
