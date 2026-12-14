import { useState } from "react";
import { Icon } from "../../shared/Icon";
import type { components } from "../../shared/api/generated";
import "./recommendation-input.css";

export type NextStep = NonNullable<
  components["schemas"]["TaskResult"]["next_steps"]
>[number];

export function RecommendationInput({
  steps,
  progressing,
  independent = false,
  disabled,
  hasDraft,
  onUse,
}: {
  steps: NextStep[];
  progressing: boolean;
  independent?: boolean;
  disabled: boolean;
  hasDraft: boolean;
  onUse: (index: number) => void;
}) {
  const [replacementIndex, setReplacementIndex] = useState<number>();
  const [primary, ...alternatives] = steps;
  if (!primary) return null;
  const multiple = alternatives.length > 0;
  const stepContent = (step: NextStep, index: number) => (
    <>
      {progressing ? (
        <strong>{step.title}</strong>
      ) : (
        <button
          type="button"
          title="填入输入框，编辑后发送"
          aria-label={`填入输入框：${step.title}`}
          disabled={disabled}
          className="recommendation-title"
          onClick={() => {
            if (hasDraft) setReplacementIndex(index);
            else onUse(index);
          }}
        >
          <span className="recommendation-text">{step.title}</span>
          {step.reason.trim() !== step.title.trim() && (
            <span className="recommendation-reason">{step.reason}</span>
          )}
          {step.consequence?.trim() && step.consequence.trim() !== step.reason.trim() && (
            <span className="recommendation-consequence">{step.consequence}</span>
          )}
          <Icon
            name="arrow-right"
            size={16}
            className="recommendation-action"
          />
        </button>
      )}
      {progressing && step.reason.trim() !== step.title.trim() && (
        <p>{step.reason}</p>
      )}
      {progressing && step.consequence && step.consequence !== step.reason && (
        <p className="recommendation-consequence">{step.consequence}</p>
      )}
      {!progressing && replacementIndex === index && (
        <div
          className="recommendation-confirmation"
          role="group"
          aria-label="替换草稿"
        >
          <p>使用此建议会替换未发送的文字和引用。</p>
          <div>
            <button type="button" onClick={() => setReplacementIndex(undefined)}>
              保留草稿
            </button>
            <button
              type="button"
              disabled={disabled}
              onClick={() => {
                onUse(index);
                setReplacementIndex(undefined);
              }}
            >
              使用建议
            </button>
          </div>
        </div>
      )}
    </>
  );
  return (
    <section
      className={`assistant-recommendation${!progressing && !multiple ? " recommendation-inline" : ""}`}
      aria-label={progressing ? "研究接续" : "下一步建议"}
    >
      <div className="recommendation-heading">
        <span className="recommendation-label">
          {progressing ? "研究接续" : independent ? "也可以先做" : "接下来可以"}
        </span>
        {!progressing && <small>点击填入，可再修改</small>}
      </div>
      {!progressing && multiple ? (
        <ul>
          {steps.map((step, index) => (
            <li key={index}>{stepContent(step, index)}</li>
          ))}
        </ul>
      ) : (
        stepContent(primary, 0)
      )}
    </section>
  );
}
