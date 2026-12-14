import { WebReadings } from "../evidence/WebReadings";
import type { Study } from "../../shared/study";
import type { ComponentProps } from "react";
import type { PathTarget, ResearchObjectReference } from "../../shared/api/workspace";
import { AssistantWebSources, AssistantMessages, AssistantOperationHistory, interimActivityEvents, useAssistantEvents } from "./AssistantActivity";
import { AssistantMessageActions } from "./AssistantMessageActions";
import { AssistantPageLinks } from "./AssistantPageLinks";
import { DiscussionContext } from "./DiscussionContext";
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
type Discuss = (task: Task, text: string, references: ResearchObjectReference[]) => void;

export function AssistantHistoryRound({
  round: { request, answer },
  fulfillmentTask, onFocusTask,
  onDiscuss,
  onReturn,
  onOpenDelivery,
  onOpenCoverage,
  onOpenCandidates,
  onNavigate,
  ...context
}: {
  round: DiscussionRound;
  fulfillmentTask?: Task;
  onFocusTask?: (id: string) => void;
  study: Study;
  onDiscuss: Discuss;
  onReturn: () => void;
  onNavigate?: EvidenceNavigation;
  onOpenCandidates?: (task: Task) => void;
  onOpenCoverage?: (taskId: string) => void;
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
  const answerText = deliveredAnswerText(answer, activity.events);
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
          finalText={answerText}
          onDiscuss={(text) => onDiscuss(answer, text, taskMessageReferences(answer))}
        />
      )}
      {answerText && (
        <div className="assistant-answer assistant-message">
          <ResearchMarkdown text={answerText} task={answer} onOpenDelivery={onOpenDelivery} />
                {(/https?:\/\//i.test(answerText) || result?.claims?.some(c => c.basis === "source")) && <WebReadings
                  research={context.study.server.id} literature={context.study.server.literature}
                  task={answer.id} text={answerText}
                  citations={result?.claims?.flatMap(c => c.evidence_refs)}
                />}
          <AssistantMessageActions
            text={answerText}
            onDiscuss={(excerpt) => onDiscuss(answer, excerpt, assistantDiscussionReferences(answer))}
          />
        </div>
      )}
      {fulfillmentTask && onFocusTask && (
        <button type="button" className="text-button" onClick={() => onFocusTask(fulfillmentTask.id)}>
          查看完成原请求的追问答复
        </button>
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
      <AssistantSources study={context.study} task={answer.id} sources={result?.sources ?? answer.partial_sources ?? []}
        openSource={context.openSource} onNavigate={onNavigate} />
      <AssistantWebSources completed events={activity.events} />
      <AssistantOperationHistory task={answer} events={activity.events} />
      <DiscussionContext {...context} task={answer} />
      <AssistantPageLinks task={answer} onOpenDelivery={onOpenDelivery} onOpenCandidates={onOpenCandidates} onOpenCoverage={onOpenCoverage} historical />
    </section>
  );
}
