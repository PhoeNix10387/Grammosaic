import type { TaskDetail } from "./taskState";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import type { ReadingPosition } from "../sources/evidenceNavigation";

/** Reopen the saved discussion, never substitute today's analysis focus. */
export function discussionPosition(
  task: TaskDetail,
  snapshot = task.references.find((value) =>
    [
      "code",
      "visualization",
    ].includes(value.kind),
  ),
): ReadingPosition | undefined {
  return readingForReference(snapshot?.request);
}

/** Both stored positions extend the complete reference with its reading scroll. */
export function readingForReference(request?: ResearchObjectReference | null): ReadingPosition | undefined {
  if (request?.kind === "visualization")
    return {
      ...request,
      reading: request.reading ?? null,
      object_keys: request.object_keys ?? null,
      scroll: 0,
    };
  if (request?.kind === "code")
    return {
      ...request,
      artifact_name: request.artifact_name ?? null,
      row_indices: request.row_indices ?? null,
      selection_ids: request.selection_ids ?? null,
      scroll: 0,
    };
}
