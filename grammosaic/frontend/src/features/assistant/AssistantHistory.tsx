import type { ComponentProps } from "react";
import type { PathTarget, ResearchObjectReference } from "../../shared/api/workspace";
import { AssistantMessages, interimActivityEvents, useAssistantEvents } from "./AssistantActivity";
import { AssistantMessageActions } from "./AssistantMessageActions";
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

export function AssistantHistoryRound({
  round: { request, answer },
  onDiscuss,
  onReturn,
  onOpenDelivery,
  ...context
}: {
  round: DiscussionRound;
  onDiscuss: Discuss;
  onReturn: () => void;
  onOpenDelivery?: (target: PathTarget) => void;
} & Omit<ComponentProps<typeof DiscussionContext>, "task">) {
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
    <section className="assistant-history-round" tabIndex={-1} aria-label="此前讨论">
      <header className="assistant-history-heading">
        <strong>此前讨论</strong>
        {request.created_at && <time dateTime={request.created_at}>{new Date(request.created_at).toLocaleString("zh-CN", {
          month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit",
        })}</time>}
        <button type="button" onClick={onReturn}>回到本轮</button>
      </header>
      <div className="assistant-message">
        <div className="user-question">{message.text}</div>
        <AssistantMessageActions
          text={message.text}
          onDiscuss={(excerpt) => onDiscuss(request, excerpt, message.references)}
        />
      </div>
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
            onDiscuss={(excerpt) => onDiscuss(answer, excerpt, assistantDiscussionReferences(answer))}
          />
        </div>
      )}
      {result?.question && (
        <div className="clarification assistant-message">
          <strong>{result.question}</strong>
          {result.reason && <p>{result.reason}</p>}
          <AssistantMessageActions
            text={result.question}
            onDiscuss={(excerpt) => onDiscuss(answer, excerpt, taskMessageReferences(answer))}
          />
        </div>
      )}
      <DiscussionContext {...context} task={answer} />
      <AssistantPageLinks task={answer} onOpenDelivery={onOpenDelivery} historical />
    </section>
  );
}
