import { request } from "./client";
import type { components } from "./generated";
export type ProgressReport = components["schemas"]["ReportPreview"];
export type ReportSummary = components["schemas"]["ReportSummary"];
export type EditableText = components["schemas"]["EditableText"];
export type RevisionComparison = components["schemas"]["RevisionComparison"];
export type RevisionDecision = components["schemas"]["RevisionDecision"];
export type ReportPreference = components["schemas"]["ReportPreference"];
export type ReadingUpdate = components["schemas"]["ReadingUpdate"];
export type ChangeTarget = { report_id: string } | { run_id: string; artifact_name: string };
export function changesFor(research: string, target: ChangeTarget, signal: AbortSignal, detail?: string) {
  const query = new URLSearchParams(target);
  if (detail) query.set("detail", detail);
  return request<ReadingUpdate[]>(
    `/researches/${encodeURIComponent(research)}/reading-changes?${query}`, { signal },
  );
}
export const reportApi = {
  changes: (study: string, base: string, id: string, signal: AbortSignal) =>
    request<RevisionComparison>(
      `/researches/${encodeURIComponent(study)}/reports/${encodeURIComponent(base)}/changes/${encodeURIComponent(id)}`,
      { signal }),
  decide: (study: string, base: string, input: RevisionDecision) =>
    request<string>(`/researches/${encodeURIComponent(study)}/reports/${encodeURIComponent(base)}/decision`,
      { method: "POST", body: JSON.stringify(input) }),
  primary: (research: string, choice: components["schemas"]["SelectReport"]) =>
    request<ReportPreference | null>(`/researches/${encodeURIComponent(research)}/reports/primary`,
      { method: "PUT", body: JSON.stringify(choice) }),
  text: (research: string, id: string, signal?: AbortSignal) =>
    request<EditableText[]>(
      `/researches/${encodeURIComponent(research)}/reports/${encodeURIComponent(id)}/text`, { signal }),
  replace: (research: string, id: string, input: components["schemas"]["ReplaceText"]) =>
    request<string>(
      `/researches/${encodeURIComponent(research)}/reports/${encodeURIComponent(id)}/text`,
      { method: "POST", body: JSON.stringify(input) }),
  list: (research: string, signal?: AbortSignal) =>
    request<ReportSummary[]>(
      `/researches/${encodeURIComponent(research)}/reports`,
      { signal },
    ),
  updates: (research: string, id: string, signal?: AbortSignal) =>
    request<NonNullable<ProgressReport["affected_passages"]>>(
      `/researches/${encodeURIComponent(research)}/reports/${encodeURIComponent(id)}/judgments`,
      { signal },
    ),
  read: (research: string, id: string, signal?: AbortSignal) =>
    request<ProgressReport>(
      `/researches/${encodeURIComponent(research)}/reports/${encodeURIComponent(id)}`,
      { signal },
    ),
};
