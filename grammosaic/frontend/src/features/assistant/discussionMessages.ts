import type { components } from "../../shared/api/generated";
import type { Event, Task } from "./taskState";

/** Use the persisted event, never reconstruct a message or its attachments from the task. */
export function userDiscussionMessage(task: Task, events: Event[], fallback: string) {
  const eventId = "user_message_event_id" in task ? task.user_message_event_id : undefined;
  const message = [...events].reverse().find(({ id, kind, generation, data }) =>
    kind === "message" && (eventId != null ? id === eventId : generation === task.generation) &&
    data.role === "user" && (data.source === "user_request" || data.source === "initial_question") && typeof data.text === "string",
  );
  // A later task question can combine several turns. Never cite this combined
  // display string as if it were a single original event while history loads.
  const simple = task.generation === 1 && task.question === fallback && task.origin !== "host_continuation";
  return { text: message ? String(message.data.text) : fallback, eventId: message?.id ?? (simple ? eventId : undefined) };
}

export function assistantMessageId(task: Task, events: Event[]) {
  if ("assistant_message_event_id" in task && task.assistant_message_event_id != null)
    return task.assistant_message_event_id;
  return [...events].reverse().find(({ kind, generation, data }) =>
    (kind === "result" || kind === "reply") && generation === task.generation && !data.report_review_wait &&
    (typeof data.text === "string" && data.text || typeof data.question === "string" && data.question),
  )?.id;
}

/** A continuation carries delivery instructions. Use the researcher's request at every entry. */
export function questionForTask(
  item: Task,
  tasks: readonly Task[],
  delegations?: readonly Pick<components["schemas"]["ResearchDelegation"], "id" | "request" | "source_task_id">[],
): { source: Task; text: string } {
  if (item.origin !== "host_continuation") return { source: item, text: item.question };
  const delegation = delegations?.find(
    (value) => value.id === item.delegation_id,
  );
  const delegatedFrom = delegation?.source_task_id &&
    tasks.find((candidate) => candidate.id === delegation.source_task_id &&
      candidate.research_id === item.research_id && candidate.origin !== "host_continuation");
  if (delegatedFrom)
    return { source: delegatedFrom, text: delegation?.request || delegatedFrom.question };
  const seen = new Set<string>();
  let parent = item;
  while (parent.parent_id && !seen.has(parent.id)) {
    seen.add(parent.id);
    const previous = tasks.find((value) => value.id === parent.parent_id && value.research_id === item.research_id);
    if (!previous) break;
    if (previous.origin !== "host_continuation")
      return { source: previous, text: delegation?.request || previous.question };
    parent = previous;
  }
  return { source: item, text: delegation?.request || "继续原研究" };
}
