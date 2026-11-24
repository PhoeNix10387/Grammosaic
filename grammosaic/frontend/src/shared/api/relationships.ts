import type { components } from "./generated";
import { request } from "./client";

export type RelationshipPlan = components["schemas"]["RelationshipPlanOut"];
export type RelationshipJob = components["schemas"]["JobOut"];
export type RelationshipInput = components["schemas"]["OwnedInput"];
export type RelationshipResult = components["schemas"]["OwnedResult"];
export type RelationshipSpecification = components["schemas"]["Specification"];
export type RelationshipLocation = components["schemas"]["ArtifactLocation"];
export type RelationshipContributions =
  components["schemas"]["ContributionPage"];
export type RelationshipMeasurement =
  components["schemas"]["AdditiveRelationshipMeasurement"];
export type RelationshipLocatedValue =
  components["schemas"]["RelationshipLocationOut"];

function root(research: string) {
  return `/researches/${encodeURIComponent(research)}/relationships`;
}

function post<T>(path: string, body: unknown, signal?: AbortSignal) {
  return request<T>(path, {
    method: "POST",
    body: JSON.stringify(body),
    signal,
  });
}

export const relationshipApi = {
  startESS: (
    research: string,
    job: string,
    command: components["schemas"]["StartLocalESS"],
    signal?: AbortSignal,
  ) =>
    post<RelationshipJob>(
      `${root(research)}/jobs/${encodeURIComponent(job)}/ess`,
      command,
      signal,
    ),
  compare: (
    research: string,
    body: components["schemas"]["ModelComparisonRequest"],
    signal?: AbortSignal,
  ) =>
    post<components["schemas"]["ModelComparisonRead"]>(
      `${root(research)}/comparison`,
      body,
      signal,
    ),
  start: (
    research: string,
    plan: string,
    command: components["schemas"]["StartCompiledAnalysis"],
    signal?: AbortSignal,
  ) =>
    post<components["schemas"]["RelationshipAnalysisStarted"]>(
      `${root(research)}/plans/${encodeURIComponent(plan)}/start`,
      command,
      signal,
    ),
  plans: (research: string, signal?: AbortSignal) =>
    request<RelationshipPlan[]>(root(research), { signal }),
  plan: (
    research: string,
    plan: string,
    revision?: number,
    signal?: AbortSignal,
  ) =>
    request<RelationshipPlan>(
      `${root(research)}/plans/${encodeURIComponent(plan)}${revision === undefined ? "" : `?revision=${revision}`}`,
      { signal },
    ),
  jobs: (research: string, plan: string, signal?: AbortSignal) =>
    request<RelationshipJob[]>(
      `${root(research)}/plans/${encodeURIComponent(plan)}/jobs`,
      { signal },
    ),
  prepare: (
    research: string,
    plan: string,
    command: components["schemas"]["PrepareInput"],
    signal?: AbortSignal,
  ) =>
    post<RelationshipJob>(
      `${root(research)}/plans/${encodeURIComponent(plan)}/inputs`,
      command,
      signal,
    ),
  job: (research: string, job: string, signal?: AbortSignal) =>
    request<RelationshipJob>(
      `${root(research)}/jobs/${encodeURIComponent(job)}`,
      { signal },
    ),
  stop: (
    research: string,
    job: string,
    command: components["schemas"]["StopJob"],
    signal?: AbortSignal,
  ) =>
    post<RelationshipJob>(
      `${root(research)}/jobs/${encodeURIComponent(job)}/stop`,
      command,
      signal,
    ),
  retryPredictive: (
    research: string,
    job: string,
    kind: "prior" | "posterior",
    command: components["schemas"]["RetryPredictiveCheck"],
    signal?: AbortSignal,
  ) =>
    post<RelationshipJob>(
      `${root(research)}/jobs/${encodeURIComponent(job)}/predictive/${kind}/retry`,
      command,
      signal,
    ),
  input: (
    research: string,
    job: string,
    inputId: string,
    signal?: AbortSignal,
  ) =>
    request<RelationshipInput>(
      `${root(research)}/inputs/${encodeURIComponent(job)}?${new URLSearchParams({ input_id: inputId })}`,
      { signal },
    ),
  result: (
    research: string,
    handle: string,
    inputId: string,
    resultId: string,
    signal?: AbortSignal,
  ) =>
    request<RelationshipResult>(
      `${root(research)}/results/${encodeURIComponent(handle)}?${new URLSearchParams({ input_id: inputId, content_result_id: resultId })}`,
      { signal },
    ),
  familyOptions: (
    research: string,
    handle: string,
    inputId: string,
    contentResultId: string,
    contrastId?: string,
    signal?: AbortSignal,
  ) => {
    const query = new URLSearchParams({
      input_id: inputId,
      content_result_id: contentResultId,
    });
    if (contrastId !== undefined) query.set("contrast_id", contrastId);
    return request<components["schemas"]["FamilyComparisonOptions"]>(
      `${root(research)}/results/${encodeURIComponent(handle)}/family-options?${query}`,
      { signal },
    );
  },
  familyComparison: (
    research: string,
    handle: string,
    inputId: string,
    contentResultId: string,
    selection: components["schemas"]["FamilyComparisonRequest"],
    signal?: AbortSignal,
  ) => {
    const query = new URLSearchParams({
      input_id: inputId,
      content_result_id: contentResultId,
      family_root: selection.family_root,
      contrast_id: selection.contrast_id,
    });
    if (selection.comparison_family_root != null)
      query.set("comparison_family_root", selection.comparison_family_root);
    return request<components["schemas"]["FamilyComparisonRead"]>(
      `${root(research)}/results/${encodeURIComponent(handle)}/family-comparison?${query}`,
      { signal },
    );
  },
  predictive: (
    research: string,
    job: string,
    inputId: string,
    kind: "prior" | "posterior",
    result?: { handle: string; contentId: string },
    signal?: AbortSignal,
  ) => {
    const query = new URLSearchParams({ input_id: inputId });
    if (result) {
      query.set("result_handle", result.handle);
      query.set("content_result_id", result.contentId);
    }
    return request<components["schemas"]["OwnedPredictiveReview"]>(
      `${root(research)}/inputs/${encodeURIComponent(job)}/predictive/${kind}?${query}`,
      { signal },
    );
  },
  contributions: (
    research: string,
    job: string,
    command: components["schemas"]["ContributionRequest"],
    signal?: AbortSignal,
  ) =>
    post<RelationshipContributions>(
      `${root(research)}/inputs/${encodeURIComponent(job)}/contributions`,
      command,
      signal,
    ),
  measurement: (
    research: string,
    job: string,
    inputId: string,
    variableId: string,
    signal?: AbortSignal,
  ) =>
    request<RelationshipMeasurement>(
      `${root(research)}/inputs/${encodeURIComponent(job)}/measurement?${new URLSearchParams({ input_id: inputId, variable_id: variableId })}`,
      { signal },
    ),
  location: (
    research: string,
    job: string,
    location: RelationshipLocation,
    resultHandle?: string,
    signal?: AbortSignal,
  ) =>
    post<RelationshipLocatedValue>(
      `${root(research)}/inputs/${encodeURIComponent(job)}/location${resultHandle === undefined ? "" : `?${new URLSearchParams({ result_handle: resultHandle })}`}`,
      { location },
      signal,
    ),
};
