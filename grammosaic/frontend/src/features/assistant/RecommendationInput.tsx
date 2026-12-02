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
  disabled,
  hasDraft,
  onUse,
}: {
  steps: NextStep[];
  progressing: boolean;
  disabled: boolean;
  hasDraft: boolean;
  onUse: (index: number) => void;
}) {
  const [replacementIndex, setReplacementIndex] = useState<number>();
  const [primary, ...alternatives] = steps;
  if (!primary) return null;
  const replacement =
    replacementIndex === undefined ? undefined : steps[replacementIndex];
  const stepContent = (step: NextStep, index: number) => (
    <>
      {progressing ? (
        <strong>{step.title}</strong>
      ) : (
        <button
          type="button"
          title="填入输入框，编辑后发送"
          aria-label={`填入输入框：${step.message}`}
          disabled={disabled}
          className="recommendation-title"
          onClick={() => {
            if (hasDraft) setReplacementIndex(index);
            else onUse(index);
          }}
        >
          <span className="recommendation-text">{step.message}</span>
          <Icon
            name="arrow-right"
            size={16}
            className="recommendation-action"
          />
        </button>
      )}
      <p>{step.reason}</p>
    </>
  );
  return (
    <section
      className="assistant-recommendation"
      aria-label={progressing ? "研究接续" : "下一步建议"}
    >
      <span className="recommendation-label">
        {progressing ? "研究接续" : "下一步建议"}
      </span>
      {stepContent(primary, 0)}
      {!progressing && alternatives.length > 0 && (
        <details>
          <summary>其他建议</summary>
          <ul>
            {alternatives.map((step, index) => (
              <li key={index}>{stepContent(step, index + 1)}</li>
            ))}
          </ul>
        </details>
      )}
      {!progressing && replacementIndex !== undefined && replacement && (
        <div
          className="recommendation-confirmation"
          role="group"
          aria-label="替换草稿"
        >
          <p>
            当前有未发送的草稿。使用「{replacement.title}」将替换文字和引用。
          </p>
          <div>
            <button
              type="button"
              onClick={() => setReplacementIndex(undefined)}
            >
              保留草稿
            </button>
            <button
              type="button"
              disabled={disabled}
              onClick={() => {
                onUse(replacementIndex);
                setReplacementIndex(undefined);
              }}
            >
              使用建议
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
