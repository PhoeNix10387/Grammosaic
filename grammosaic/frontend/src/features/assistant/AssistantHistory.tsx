import type { Study } from "../../shared/study";
import type { ComponentProps } from "react";
import type {
  PathTarget,
  ResearchObjectReference,
} from "../../shared/api/workspace";
import {
  AssistantWebSources,
  AssistantMessages,
  StageReplies,
  AssistantOperationHistory,
  interimActivityEvents,
  useAssistantEvents,
} from "./AssistantActivity";
import { AssistantMessageActions } from "./AssistantMessageActions";
import {
  AssistantPageLinks,
  ReplyEvidence,
  ReplyFindings,
} from "./AssistantPageLinks";
import { DiscussionContext } from "./DiscussionContext";
import { PastDirections } from "./DiscussionSketch";
import {
  assistantDiscussionReferences,
  taskMessageReferences,
  userDiscussionMessage,
} from "./discussionMessages";
import { ResearchMarkdown } from "./ResearchMarkdown";
import { AssistantSources } from "./AssistantSources";
import type { EvidenceNavigation } from "../sources/evidenceNavigation";
import { deliveredAnswerText, type Task } from "./taskState";

export type DiscussionRound = { request: Task; answer: Task };
type Discuss = (
  task: Task,
  text: string,
  references: ResearchObjectReference[],
) => void;

export function AssistantHistoryRound({
  round: { request, answer },
  selectedSteps = [],
  fulfillmentTask,
  onFocusTask,
  onDiscuss,
  onReturn,
  onOpenDelivery,
  onOpenDirection,
  onOpenCoverage,
  onOpenCandidates,
  onNavigate,
  ...context
}: {
  round: DiscussionRound;
  selectedSteps?: number[];
  fulfillmentTask?: Task;
  onFocusTask?: (id: string) => void;
  study: Study;
  onDiscuss: Discuss;
  onReturn: () => void;
  onNavigate?: EvidenceNavigation;
  onOpenCandidates?: (task: Task) => void;
  onOpenCoverage?: (taskId: string) => void;
  onOpenDelivery?: (target: PathTarget) => void;
  onOpenDirection?: (id: string) => void;
} & Omit<ComponentProps<typeof DiscussionContext>, "task">) {
  const activity = useAssistantEvents(answer.research_id, answer);
  const ownRequest = request.id === answer.id;
  const requestActivity = useAssistantEvents(
    request.research_id,
    request,
    !ownRequest,
  );
  const message = userDiscussionMessage(
    request,
    ownRequest ? activity.events : requestActivity.events,
    request.question,
  );
  const result = answer.result;
  const answerText = deliveredAnswerText(answer, activity.events);
  const interim = interimActivityEvents(answer, activity.events);
  return (
    <section
      className="assistant-history-round"
      tabIndex={-1}
      aria-label="此前讨论"
    >
      <header className="assistant-history-heading">
        <strong>此前讨论</strong>
        {request.created_at && (
          <time dateTime={request.created_at}>
            {new Date(request.created_at).toLocaleString("zh-CN", {
              month: "numeric",
              day: "numeric",
              hour: "2-digit",
              minute: "2-digit",
            })}
          </time>
        )}
        <button type="button" onClick={onReturn}>
          回到本轮
        </button>
      </header>
      <div className="assistant-message">
        <div className="user-question">{message.text}</div>
        <AssistantMessageActions
          text={message.text}
          onDiscuss={(excerpt) =>
            onDiscuss(request, excerpt, message.references)
          }
        />
      </div>
      <StageReplies
        task={answer}
        events={activity.events}
        finalText={answerText}
        onOpenDelivery={onOpenDelivery}
        onDiscuss={(text) => onDiscuss(answer, text, taskMessageReferences(answer))}
      />
      {interim.length > 0 && (
        <AssistantMessages
          events={interim}
          finalText={answerText}
          onDiscuss={(text) =>
            onDiscuss(answer, text, taskMessageReferences(answer))
          }
        />
      )}
      {answerText && (
        <div className="assistant-answer assistant-message">
          <ResearchMarkdown
            verbatim
            text={answerText}
            task={answer}
            onOpenDelivery={onOpenDelivery}
          />
          <ReplyEvidence
            task={answer}
            study={context.study}
            text={answerText}
            onOpenDirection={onOpenDirection}
          />
          <AssistantMessageActions
            text={answerText}
            onDiscuss={(excerpt) =>
              onDiscuss(answer, excerpt, assistantDiscussionReferences(answer))
            }
          />
        </div>
      )}
      {fulfillmentTask && onFocusTask && (
        <button
          type="button"
          className="text-button"
          onClick={() => onFocusTask(fulfillmentTask.id)}
        >
          查看完成原请求的追问答复
        </button>
      )}
      {result?.question && (
        <div className="clarification assistant-message">
          <strong>{result.question}</strong>
          {result.reason && <p>{result.reason}</p>}
          <AssistantMessageActions
            text={result.question}
            onDiscuss={(excerpt) =>
              onDiscuss(answer, excerpt, taskMessageReferences(answer))
            }
          />
        </div>
      )}
      <ReplyFindings
        task={answer}
        answer={!!answerText}
        onOpenDelivery={onOpenDelivery}
        historical
      />
      <AssistantSources
        study={context.study}
        task={answer.id}
        sources={result?.sources ?? answer.partial_sources ?? []}
        openSource={context.openSource}
        onNavigate={onNavigate}
      />
      <AssistantWebSources completed events={activity.events} />
      <AssistantOperationHistory task={answer} events={activity.events} />
      <DiscussionContext {...context} task={answer} />
      {!!result?.next_steps?.length && (
        <PastDirections steps={result.next_steps} selected={selectedSteps} />
      )}
      <AssistantPageLinks
        task={answer}
        onOpenDelivery={onOpenDelivery}
        onOpenCandidates={onOpenCandidates}
        onOpenCoverage={onOpenCoverage}
        historical
      />
    </section>
  );
}
