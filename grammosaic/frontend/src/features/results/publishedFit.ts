import type { RelationshipJob } from "../../shared/api/relationships";

const publishedStatuses = new Set<RelationshipJob["status"]>([
  "running",
  "succeeded",
  "failed",
  "stopped",
  "interrupted",
]);

export function publishedFitReference(job: RelationshipJob) {
  const { kind, status, result_handle, input_id, content_result_id } = job;
  if (
    kind !== "run" ||
    !publishedStatuses.has(status) ||
    !result_handle ||
    !input_id ||
    !content_result_id
  )
    return null;
  return { result_id: result_handle, input_id, content_result_id };
}
