import { Icon } from "./Icon";
import type { ResearchObjectReference } from "./api/workspace";

export type MessageCommands = {
  onQuote?: (reference: ResearchObjectReference, label: string) => void;
  onContinue?: (taskId: string, eventId?: number) => void;
};

/** Only the actual utterance belongs to this event, not its links panel or attachments. */
function messageBody(button: HTMLButtonElement) {
  const message = button.closest(".assistant-message, .assistant-interim-message, .turn-message, .activity-original");
  const body = message?.querySelector(":scope > .history-original-body") ?? message;
  return body?.querySelector(
    ":scope > .research-markdown, :scope > .user-question, :scope > .turn-literal, " +
    ":scope > .markdown-reading, :scope.clarification > strong",
  );
}

/** Selection belongs to the document hosting the message, including a detached assistant. */
function selectedWords(body: Element | null | undefined) {
  const selection = body?.ownerDocument.getSelection();
  if (!body || selection?.rangeCount !== 1 || selection.isCollapsed) return;
  if (!body.contains(selection.getRangeAt(0).commonAncestorContainer)) return;
  return selection.toString().trim() || undefined;
}

export function quoteCaption(speaker: string, text?: string | null) {
  const words = text?.trim().replace(/\s+/g, " ");
  if (!words) return speaker + "原话";
  const sample = Array.from(words.slice(0, 80));
  return speaker + "原话　" + (sample.length > 36 ? sample.slice(0, 36).join("") + "…" : words);
}

/** A quote cites an immutable event. Continuing identifies a discussion, without its evidence. */
export function MessageDiscussion({
  commands, eventId, taskId, researcher, part,
}: {
  commands: MessageCommands;
  eventId?: string | number | null;
  taskId?: string | null;
  researcher?: boolean;
  /** A single visible message within an event containing several messages. */
  part?: string;
}) {
  return <>
    {commands.onQuote && eventId != null && (
      <button type="button" className="message-command" title="引用选中的原话，未选文字时引用整条消息"
        onMouseDown={event => { if (event.button === 0) event.preventDefault(); }}
        onClick={event => {
          const body = messageBody(event.currentTarget);
          const excerpt = selectedWords(body) ?? part;
          const speaker = researcher ? "研究者" : "助手";
          commands.onQuote?.({
            kind: "activity", source: { kind: "message", id: String(eventId) },
            ...(excerpt && { excerpt }),
          }, quoteCaption(speaker, excerpt || body?.textContent));
        }}>
        <Icon name="quote" size={14} />引用这句话
      </button>
    )}
    {commands.onContinue && taskId && (
      <button type="button" className="message-command" title="从这一轮接着问，保留草稿和已选证据"
        onClick={() => commands.onContinue?.(taskId, eventId == null ? undefined : Number(eventId))}>
        <Icon name="reply" size={14} />接着这轮问
      </button>
    )}
  </>;
}
