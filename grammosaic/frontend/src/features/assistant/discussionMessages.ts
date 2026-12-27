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
