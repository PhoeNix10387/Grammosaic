import type { components } from "../../shared/api/generated";
import type { TaskDetail } from "./taskState";
import type { ReadingPosition } from "../sources/evidenceNavigation";

type Focus = components["schemas"]["RelationshipFocus"];

/** Reopen the saved discussion, never substitute today's analysis focus. */
export function discussionPosition(
  task: TaskDetail,
  snapshot = task.references.find((value) =>
    [
      "wide",
      "inclusion",
      "result",
      "predictive",
      "input",
      "code",
      "visualization",
    ].includes(value.kind),
  ),
): ReadingPosition | undefined {
  if (!snapshot) return;
  const chart = originalChartPosition(snapshot);
  if (chart) return chart;
  const view = task.input.view;
  const saved = view.continuity?.reading;
  if (snapshot.kind === "wide" || snapshot.kind === "inclusion")
    return {
      kind: "data",
      request: snapshot.request,
      scroll:
        saved?.kind === "data" &&
        JSON.stringify(saved.request) === JSON.stringify(snapshot.request)
          ? saved.scroll
          : 0,
    };
  if (snapshot.kind === "input") {
    const { request, value } = snapshot;
    if (
      value.job.id !== request.input_job_id ||
      value.value.input_id !== request.input_id
    )
      return;
    return {
      kind: "relationship",
      mode: "input",
      offset: 0,
      limit: 20,
      scroll: 0,
      focus: {
        analysis_contract: value.value.contract,
        analysis_plan: value.plan.id,
        analysis_revision: value.plan.revision,
        analysis_input_job: value.job.id,
        analysis_input_id: value.value.input_id,
        analysis_result: null,
        analysis_content_result_id: null,
      },
    };
  }
  if (snapshot.kind !== "predictive") return;
  const request = snapshot.request;
  const focus: Focus | undefined =
    saved?.kind === "diagnostic" &&
    JSON.stringify(saved.request) === JSON.stringify(request) &&
    saved.focus
      ? saved.focus
      : view.analysis_contract && view.analysis_plan && view.analysis_revision
        ? {
            analysis_contract: view.analysis_contract,
            analysis_plan: view.analysis_plan,
            analysis_revision: view.analysis_revision,
            analysis_input_job: view.analysis_input_job,
            analysis_input_id: view.analysis_input_id,
            analysis_result: view.analysis_result,
            analysis_content_result_id: view.analysis_content_result_id,
          }
        : undefined;
  if (
    !focus ||
    focus.analysis_input_job !== request.input_job_id ||
    focus.analysis_input_id !== request.input_id ||
    !focus.analysis_result ||
    !focus.analysis_content_result_id ||
    (request.prediction_kind === "posterior" &&
      (focus.analysis_result !== request.result_handle ||
        focus.analysis_content_result_id !== request.content_result_id))
  )
    return;
  return {
    kind: "diagnostic",
    request,
    focus,
    scroll:
      saved?.kind === "diagnostic" &&
      JSON.stringify(saved.request) === JSON.stringify(request)
        ? saved.scroll
        : 0,
  };
}

export function resultDiscussionPosition(
  snapshot: Extract<TaskDetail["references"][number], { kind: "result" }>,
): Extract<ReadingPosition, { kind: "relationship" }> | undefined {
  const { request, value } = snapshot;
  const focus: Focus =
    "binding" in value
      ? value.binding
      : {
          analysis_contract: value.value.input.contract,
          analysis_plan: value.plan.id,
          analysis_revision: value.plan.revision,
          analysis_input_job: value.input_job_id,
          analysis_input_id: value.value.input.input_id,
          analysis_result: value.id,
          analysis_content_result_id: value.value.result_id,
        };
  if (
    focus.analysis_result !== request.result_handle ||
    focus.analysis_input_id !== request.input_id ||
    focus.analysis_content_result_id !== request.content_result_id
  )
    return;
  if (
    request.contrast_index != null &&
    ("binding" in value
      ? !value.contrast
      : !value.value.contrasts[request.contrast_index])
  )
    return;
  return {
    kind: "relationship",
    mode: "result",
    offset: 0,
    limit: 20,
    scroll: 0,
    focus,
    contrast_index: request.contrast_index ?? undefined,
    family_comparison: request.family_comparison ?? undefined,
    ...(request.category_difference_selection && {
      category_difference_selection: request.category_difference_selection,
    }),
  };
}

/** Resolve an immutable figure and selection without reading an entire conversation. */
export function originalChartPosition(snapshot: TaskDetail["references"][number]): ReadingPosition | undefined {
  if (snapshot.kind === "result") return resultDiscussionPosition(snapshot);
  const { request } = snapshot;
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
      scroll: 0,
    };
}
