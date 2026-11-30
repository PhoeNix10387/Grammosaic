import type { ResearchObjectReference } from "../../shared/api/workspace";
import type { Event, Task } from "./taskState";

export function taskMessageReferences(task: Task): ResearchObjectReference[] {
  return task.references?.map(({ request }) => request) ?? [];
}

export function userDiscussionMessage(task: Task, events: Event[], fallback: string) {
  const message = [...events].reverse().find(({ kind, generation, data }) =>
    kind === "message" && (generation === task.generation || task.status === "stopped") &&
    data.role === "user" && (data.source === "user_request" || data.source === "initial_question") &&
    typeof data.text === "string",
  );
  return message ? {
    eventId: message.id,
    generation: message.generation,
    text: message.data.text as string,
    references: Array.isArray(message.data.references)
      ? (message.data.references as Task["references"]).map(({ request }) => request)
      : taskMessageReferences(task),
  } : { text: fallback, references: taskMessageReferences(task), eventId: undefined, generation: task.generation };
}

export type UserDiscussionMessage = ReturnType<typeof userDiscussionMessage>;

export function assistantDiscussionReferences(task: Task): ResearchObjectReference[] {
  const references = taskMessageReferences(task);
  for (const { target } of task.products ?? []) {
    if (target.kind === "visualization") {
      const delivered = target.visualization_reading;
      if (delivered && !references.some((item) => JSON.stringify(item) === JSON.stringify(delivered))) {
        references.push(delivered);
      }
      if (!references.some((item) =>
        item.kind === "visualization" && item.visualization_id === target.id,
      )) references.push({ kind: "visualization", visualization_id: target.id });
    }
    if (target.kind === "code" && target.artifact_name) {
      if (!references.some((item) =>
        item.kind === "code" && item.run_id === target.id &&
        item.artifact_name === target.artifact_name,
      )) references.push({
        kind: "code",
        run_id: target.id,
        artifact_name: target.artifact_name,
      });
    }
  }
  return references;
}
