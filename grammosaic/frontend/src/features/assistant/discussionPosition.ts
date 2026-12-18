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
  if (!snapshot) return;
  return originalChartPosition(snapshot);
}
/** Resolve an immutable figure and selection without reading an entire conversation. */
export function originalChartPosition(snapshot: TaskDetail["references"][number]): ReadingPosition | undefined {
  return readingForReference(snapshot.request);
}

export function readingForReference(request?: ResearchObjectReference | null): ReadingPosition | undefined {
  if (!request) return;
  if (request.kind === "visualization")
    return {
      kind: "visualization",
      visualization_id: request.visualization_id,
      reading: request.reading ?? null,
      object_keys: request.object_keys ?? null,
      ...(request.coverage
        ? { coverage: request.coverage }
        : {}),
      ...(request.missing_pattern
        ? { missing_pattern: request.missing_pattern }
        : {}),
      ...(request.missing_scope && { missing_scope: request.missing_scope }),
      ...(request.observation_material_id
        ? { observation_material_id: request.observation_material_id }
        : {}),
      scroll: 0,
    };
  if (request.kind === "code")
    return {
      kind: "code",
      run_id: request.run_id,
      artifact_name: request.artifact_name ?? null,
      row_indices: request.row_indices ?? null,
      selection_ids: request.selection_ids ?? null,
      ...(request.member_focus && {member_focus:request.member_focus}),
      scroll: 0,
    };
}
