import type { ComponentProps } from "react";
import type { PathTarget, ResearchObjectReference } from "../../shared/api/workspace";
import { AssistantMessages, interimActivityEvents, useAssistantEvents } from "./AssistantActivity";
import { AssistantMessageActions } from "./AssistantMessageActions";
import { AssistantUserMessage, EarlierMessages, type MessageEditing } from "./AssistantUserMessage";
import { editedMessagePrefixes } from "./discussionBranches";
import { AssistantPageLinks } from "./AssistantPageLinks";
import { DiscussionContext } from "./DiscussionContext";
import {
  assistantDiscussionReferences,
  taskMessageReferences,
  userDiscussionMessage,
} from "./discussionMessages";
import { ResearchMarkdown } from "./ResearchMarkdown";
import type { Task } from "./taskState";

export type DiscussionRound = { request: Task; answer: Task };
type Discuss = (task: Task, text: string, references: ResearchObjectReference[]) => void;

type HistoryProps = {
  round: DiscussionRound;
  onDiscuss: Discuss;
  editing: MessageEditing;
  beforeEvent?: number;
  onOpenDelivery?: (target: PathTarget) => void;
} & Omit<ComponentProps<typeof DiscussionContext>, "task">;

export function AssistantHistoryRound(props: HistoryProps) {
  const { round: {request, answer}, editing, beforeEvent } = props;
  if (!beforeEvent) return <FullRound {...props} />;
  return <section className="assistant-history-round" aria-label="此前讨论">
    {editedMessagePrefixes(request, editing.tasks).map(prefix =>
      <EarlierMessages key={prefix.task.id} task={prefix.task} editing={editing}
        before={{ eventId: Math.min(prefix.beforeEvent, beforeEvent) }} />)}
    <EarlierMessages task={request} editing={editing} before={{ eventId: beforeEvent }} />
    {answer.id !== request.id && <EarlierMessages task={answer} editing={editing} before={{ eventId: beforeEvent }} />}
  </section>;
}

function FullRound({
  round: { request, answer },
  onDiscuss,
  editing,
  onOpenDelivery,
  ...context
}: HistoryProps) {
  const activity = useAssistantEvents(answer.research_id, answer);
  const ownRequest = request.id === answer.id;
  const requestActivity = useAssistantEvents(request.research_id, request, !ownRequest);
  const message = userDiscussionMessage(
    request,
    ownRequest ? activity.events : requestActivity.events,
    request.question,
  );
  const result = answer.result;
  const interim = interimActivityEvents(answer, activity.events);
  return (
    <section className="assistant-history-round" aria-label="此前讨论">
      <AssistantUserMessage task={request} message={message} editing={editing} />
      {interim.length > 0 && (
        <AssistantMessages
          events={interim}
          finalText={result?.text}
          onDiscuss={(text) => onDiscuss(answer, text, taskMessageReferences(answer))}
        />
      )}
      {result?.text && (
        <div className="assistant-answer assistant-message">
          <ResearchMarkdown text={result.text} />
          <AssistantMessageActions
            text={result.text}
            onDiscuss={() => onDiscuss(answer, result.text!, assistantDiscussionReferences(answer))}
          />
        </div>
      )}
      {result?.question && (
        <div className="clarification assistant-message">
          <strong>{result.question}</strong>
          {result.reason && <p>{result.reason}</p>}
          <AssistantMessageActions
            text={result.question}
            onDiscuss={() => onDiscuss(answer, result.question!, taskMessageReferences(answer))}
          />
        </div>
      )}
      <DiscussionContext {...context} task={answer} />
      <AssistantPageLinks task={answer} onOpenDelivery={onOpenDelivery} historical />
    </section>
  );
}
