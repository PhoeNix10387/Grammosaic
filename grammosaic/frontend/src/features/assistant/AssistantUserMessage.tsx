import { useState } from "react";
import { Icon } from "../../shared/Icon";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import { useAssistantEvents } from "./AssistantActivity";
import { AssistantMessageActions } from "./AssistantMessageActions";
import { editedMessagePrefixes } from "./discussionBranches";
import { userDiscussionMessage, type UserDiscussionMessage } from "./discussionMessages";
import { ResearchMarkdown } from "./ResearchMarkdown";
import type { Task } from "./taskState";

export type MessageEditing = {
  tasks: Task[];
  versions: (taskId: string, generation: number) => Task[];
  select: (taskId: string) => void;
  quote: (task: Task, text: string, references: ResearchObjectReference[]) => void;
  resend: (task: Task, message: UserDiscussionMessage, text: string) => Promise<void>;
  editingKey?: string;
  setEditing: (key?: string) => void;
  disabled: boolean;
};

function UserMessage({ task, message, editing, current }: {
  task: Task; message: UserDiscussionMessage; editing: MessageEditing; current?: boolean;
}) {
  const [draft, setDraft] = useState("");
  const key = JSON.stringify([task.id, message.generation]);
  const versions = editing.versions(task.id, message.generation);
  const index = versions.findIndex(version => version.id === task.id);
  const editable = task.origin !== "host_continuation" && !task.worker &&
    (message.eventId !== undefined || task.generation === 1);
  const editingHere = editable && key === editing.editingKey;
  const resend = async () => {
    if (!draft.trim() || editing.disabled) return;
    try {
      await editing.resend(task, message, draft);
      editing.setEditing();
    } catch {
      // The assistant shows the submission error. Keep the edited text for retry.
    }
  };
  return (
    <div className={current ? "assistant-message assistant-current-message" : "assistant-message"}>
      {editingHere ? (
        <form className="assistant-message-editor" onSubmit={event => { event.preventDefault(); void resend(); }}>
          <textarea autoFocus aria-label="编辑消息内容" value={draft} maxLength={20000}
            disabled={editing.disabled} onChange={event => setDraft(event.target.value)}
            onKeyDown={event => {
              if (event.nativeEvent.isComposing) return;
              if (event.key === "Escape") editing.setEditing();
              if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
                event.preventDefault();
                void resend();
              }
            }} />
          <div>
            <button type="button" disabled={editing.disabled} onClick={() => editing.setEditing()}>取消</button>
            <button type="submit" className="primary" disabled={editing.disabled || !draft.trim()}>重新发送</button>
          </div>
        </form>
      ) : (
        <>
          <div className="user-question">{message.text}</div>
          <AssistantMessageActions text={message.text} disabled={editing.disabled}
            onEdit={editable ? () => { setDraft(message.text); editing.setEditing(key); } : undefined}>
            {index >= 0 && versions.length > 1 && (
              <span className="assistant-message-versions" role="group" aria-label="消息版本">
                <button type="button" aria-label="上一个版本" disabled={editing.disabled || index === 0}
                  onClick={() => editing.select(versions[index - 1].id)}><Icon name="chevron-left" size={15} /></button>
                <span aria-live="polite">{index + 1} / {versions.length}</span>
                <button type="button" aria-label="下一个版本" disabled={editing.disabled || index === versions.length - 1}
                  onClick={() => editing.select(versions[index + 1].id)}><Icon name="chevron-right" size={15} /></button>
              </span>
            )}
          </AssistantMessageActions>
        </>
      )}
    </div>
  );
}

export function EarlierMessages({ task, before, editing }: {
  task: Task; before: { eventId?: number; generation?: number }; editing: MessageEditing;
}) {
  const {events, error, retry} = useAssistantEvents(task.research_id, task, true, before);
  let references: ResearchObjectReference[] = [];
  return <>
    {error && <button type="button" onClick={retry}>重新读取此前消息</button>}
    {events.map(event => {
      if (event.kind === "message" && event.data.role === "user" &&
          ["user_request", "initial_question"].includes(String(event.data.source))) {
        const message = userDiscussionMessage({ ...task, generation: event.generation, references: [] }, [event], "");
        references = message.references;
        return <UserMessage key={event.id} task={task} message={message} editing={editing} />;
      }
      if (event.kind !== "result") return null;
      const content = [event.data.text, event.data.question]
        .filter((value): value is string => typeof value === "string" && !!value.trim());
      const text = content.join("\n\n");
      const quotedReferences = references;
      return text ? <div className="assistant-answer assistant-message" key={event.id}>
        <ResearchMarkdown text={text} />
        <AssistantMessageActions text={text} onDiscuss={() => editing.quote(task, text, quotedReferences)} />
      </div> : null;
    })}
  </>;
}

export function AssistantUserMessage(props: Parameters<typeof UserMessage>[0]) {
  const { task, message, editing } = props;
  return <>
    {editedMessagePrefixes(task, editing.tasks).map(prefix =>
      <EarlierMessages key={prefix.task.id} task={prefix.task} before={{ eventId: prefix.beforeEvent }} editing={editing} />)}
    {message.generation > 1 &&
      <EarlierMessages task={task} before={{ generation: message.generation }} editing={editing} />}
    <UserMessage {...props} />
  </>;
}
