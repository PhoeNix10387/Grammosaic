import { useId, useRef, useState } from "react";
import {
  hasResearchElementDrag,
  readResearchElementsDrop,
  type ResearchAttachment,
} from "../../shared/ResearchElement";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import { useCopyMessage } from "./AssistantMessageActions";
import { ApiError } from "../../shared/api/client";
import "./assistant-message-editor.css";

type MessageDraft = {
  text: string;
  references: ResearchObjectReference[];
};

export function UnsentRevision({ draft, onDismiss, referenceLabel }: {
  draft: MessageDraft;
  onDismiss: () => void;
  referenceLabel: (reference: ResearchObjectReference) => string;
}) {
  const { copied, copy } = useCopyMessage(draft.text);
  return (
    <section className="assistant-edit-message assistant-unsent-revision" aria-label="未发送的修改">
      <h3 role="status">最近的消息已更新，这份修改未发送</h3>
      <div className="assistant-unsent-text" tabIndex={0}>{draft.text}</div>
      {draft.references.length > 0 && <p>原草稿引用了{draft.references.map(referenceLabel).join("、")}</p>}
      <div className="assistant-edit-message-actions">
        <button type="button" onClick={onDismiss}>放弃草稿</button>
        <button type="button" onClick={event => void copy(event.currentTarget)}>复制草稿文字</button>
      </div>
      <span aria-live="polite">{copied === undefined ? "" : copied ? "已复制" : "请选中文字复制"}</span>
    </section>
  );
}

export function AssistantMessageEditor({
  original,
  draft,
  busy = false,
  referenceLabel = (reference) => reference.kind,
  onChange,
  onCancel,
  onSubmit,
  onDropAttachment,
}: {
  original: MessageDraft;
  draft: MessageDraft;
  busy?: boolean;
  referenceLabel?: (reference: ResearchObjectReference) => string;
  onChange: (draft: MessageDraft) => void;
  onCancel: () => void;
  onSubmit: () => Promise<void>;
  onDropAttachment?: (attachment: ResearchAttachment) => void;
}) {
  const titleId = useId();
  const impactId = useId();
  const textarea = useRef<HTMLTextAreaElement>(null);
  const submitting = useRef(false);
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState("");
  const changed = draft.text.trim() !== original.text.trim() ||
    JSON.stringify(draft.references) !== JSON.stringify(original.references);
  const canSubmit = changed && !!draft.text.trim() && !busy && !pending;

  return (
    <form
      className="assistant-edit-message"
      aria-labelledby={titleId}
      aria-busy={pending}
      onKeyDown={(event) => {
        if (event.key !== "Escape" || event.nativeEvent.isComposing) return;
        event.preventDefault();
        event.stopPropagation();
        if (!submitting.current) onCancel();
      }}
      onDragOver={(event) => {
        if (onDropAttachment && hasResearchElementDrag(event.dataTransfer))
          event.preventDefault();
      }}
      onDrop={(event) => {
        if (!onDropAttachment || !hasResearchElementDrag(event.dataTransfer)) return;
        event.preventDefault();
        event.stopPropagation();
        if (submitting.current) return;
        const attachment = readResearchElementsDrop(event.dataTransfer);
        if (attachment) onDropAttachment(attachment);
      }}
      onSubmit={async (event) => {
        event.preventDefault();
        if (!canSubmit || submitting.current) return;
        const active = event.currentTarget.ownerDocument.activeElement;
        if (active?.tagName === "BUTTON" && event.currentTarget.contains(active)) {
          textarea.current?.focus({ preventScroll: true });
        }
        submitting.current = true;
        setPending(true);
        setFailure("");
        try {
          await onSubmit();
        } catch (error) {
          setFailure(error instanceof ApiError && error.status >= 400 && error.status < 500 && error.status !== 408
            ? error.message + " 修改已保留。"
            : "还不确定原消息是否已替换。修改已保留，重试同一版本不会重复发送。");
        } finally {
          submitting.current = false;
          setPending(false);
        }
      }}
    >
      <h3 id={titleId}>修改最近一条消息</h3>
      <textarea
        ref={textarea}
        aria-label="修改消息"
        autoFocus
        required
        maxLength={20000}
        readOnly={pending}
        value={draft.text}
        onChange={(event) => onChange({ ...draft, text: event.target.value })}
      />
      {draft.references.length > 0 && (
        <ul className="assistant-edit-message-references" aria-label="修改后的引用">
          {draft.references.map((reference, index) => {
            const label = referenceLabel(reference);
            return (
              <li key={index}>
                <button
                  type="button"
                  disabled={pending}
                  onClick={() => {
                    textarea.current?.focus({ preventScroll: true });
                    onChange({
                      ...draft,
                      references: draft.references.filter((_, at) => at !== index),
                    });
                  }}
                >
                  移除「{label}」
                </button>
              </li>
            );
          })}
        </ul>
      )}
      <p id={impactId}>本轮回复及依赖这条消息的工作将撤回，包括由此生成的图表和报告。助手会按新问题重新作答。</p>
      {failure && <p role="alert">{failure}</p>}
      <div className="assistant-edit-message-actions">
        <button type="button" disabled={pending} onClick={onCancel}>取消</button>
        <button type="submit" disabled={!canSubmit} aria-describedby={impactId}>
          {pending ? "正在替换…" : "替换并重新发送"}
        </button>
      </div>
    </form>
  );
}
