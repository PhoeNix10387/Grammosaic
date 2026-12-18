import { Icon } from "../../shared/Icon";
import { useState, type Ref } from "react";

export async function copyMessage(text: string, button: HTMLButtonElement) {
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

export function AssistantMessageActions({
  text,
  onAttach,
  onDiscuss,
  onEdit,
  editButtonRef,
}: {
  text: string;
  onDiscuss: (excerpt: string) => void;
  onEdit?: () => void;
  onAttach?: () => void;
  editButtonRef?: Ref<HTMLButtonElement>;
}) {
  const [copyStatus, setCopyStatus] = useState("");
  return (
    <div className="assistant-message-actions" role="group" aria-label="消息操作">
      {onAttach && <button type="button" aria-label="为回复补充材料" title="附文件或粘贴几行" onClick={onAttach}>
        <Icon name="clip" size={15} />
      </button>}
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
        onClick={async (event) => {
          setCopyStatus(await copyMessage(text, event.currentTarget) ? "已复制" : "复制失败");
        }}
      >
        <Icon name={copyStatus === "已复制" ? "check" : "copy"} size={15} />
      </button>
      <button
        type="button"
        aria-label="从这里继续讨论"
        title="从这里继续讨论，可先选中一段原话"
        onMouseDown={(event) => {
          if (event.button === 0) event.preventDefault();
        }}
        onClick={(event) => {
          const message = event.currentTarget.closest(".assistant-message");
          const controls = event.currentTarget.closest(".assistant-message-actions");
          const selection = event.currentTarget.ownerDocument.getSelection();
          const range = selection?.rangeCount === 1 ? selection.getRangeAt(0) : undefined;
          const excerpt = range && !range.collapsed && message?.contains(range.commonAncestorContainer)
            && controls && !range.intersectsNode(controls) ? selection?.toString() : undefined;
          onDiscuss(excerpt?.trim() ? excerpt : text);
        }}
      >
        <Icon name="reply" size={15} />
      </button>
      <span className={copyStatus === "复制失败" ? undefined : "sr-only"} aria-live="polite">{copyStatus}</span>
    </div>
  );
}
