import { Icon } from "../../shared/Icon";
import { useEffect, useState, type ComponentProps, type Ref } from "react";
import { MessageDiscussion } from "../../shared/MessageDiscussion";

async function copyMessage(text: string, button: HTMLButtonElement) {
  const document = button.ownerDocument;
  const navigator = document.defaultView?.navigator;
  if (navigator?.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // The browser may deny clipboard access for this origin.
    }
  }
  const active = document.activeElement;
  const field = active?.matches("textarea, input") ? active as HTMLTextAreaElement | HTMLInputElement : undefined;
  const start = field?.selectionStart;
  const end = field?.selectionEnd;
  const direction = field?.selectionDirection ?? undefined;
  const selection = document.getSelection();
  const anchor = selection?.anchorNode;
  const focus = selection?.focusNode;
  const anchorOffset = selection?.anchorOffset ?? 0;
  const focusOffset = selection?.focusOffset ?? 0;
  const ranges = selection
    ? Array.from({ length: selection.rangeCount }, (_, index) => selection.getRangeAt(index).cloneRange())
    : [];
  const temporary = document.createElement("textarea");
  temporary.value = text;
  temporary.readOnly = true;
  temporary.tabIndex = -1;
  temporary.style.cssText = "position:fixed;inset:0 auto auto 0;opacity:0;pointer-events:none";
  (button.closest("dialog") ?? document.body).appendChild(temporary);
  try {
    temporary.focus({ preventScroll: true });
    temporary.select();
    return document.execCommand?.("copy") ?? false;
  } catch {
    return false;
  } finally {
    temporary.remove();
    (active as HTMLElement | null)?.focus?.({ preventScroll: true });
    if (field && start != null && end != null) {
      field.setSelectionRange(start, end, direction);
    } else if (selection && anchor?.isConnected && focus?.isConnected && ranges.length === 1) {
      selection.setBaseAndExtent(anchor, anchorOffset, focus, focusOffset);
    } else if (selection) {
      selection.removeAllRanges();
      ranges.forEach((range) => selection.addRange(range));
    }
  }
}

export function useCopyMessage(text: string) {
  const [result, setResult] = useState<{ text: string; ok: boolean }>();
  useEffect(() => {
    if (!result) return;
    const clear = window.setTimeout(() => setResult(undefined), 2500);
    return () => window.clearTimeout(clear);
  }, [result]);
  return {
    copied: result && result.text === text ? result.ok : undefined,
    copy: async (button: HTMLButtonElement) => setResult({ text, ok: await copyMessage(text, button) }),
  };
}

export function AssistantMessageActions({
  text,
  onEdit,
  editButtonRef,
  ...discussion
}: {
  text: string;
  onEdit?: () => void;
  editButtonRef?: Ref<HTMLButtonElement>;
} & ComponentProps<typeof MessageDiscussion>) {
  const { copied, copy } = useCopyMessage(text);
  if (!text?.trim()) return null;
  const copyStatus = copied === undefined ? "" : copied ? "已复制" : "复制失败";
  return (
    <div className="assistant-message-actions" role="group" aria-label="消息操作">
      {onEdit && (
        <button ref={editButtonRef} type="button" aria-label="修改最近一条消息" title="修改最近一条消息" onClick={onEdit}>
          <Icon name="edit" size={15} />
        </button>
      )}
      <button
        type="button"
        aria-label="复制" title={copyStatus || "复制"}
        onMouseDown={(event) => {
          if (event.button === 0) event.preventDefault();
        }}
        onClick={event => void copy(event.currentTarget)}
      >
        <Icon name={copied ? "check" : "copy"} size={15} />
      </button>
      <MessageDiscussion {...discussion} />
      <span className={copied === false ? undefined : "sr-only"} aria-live="polite">{copyStatus}</span>
    </div>
  );
}
