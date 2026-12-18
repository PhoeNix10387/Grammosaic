import { request } from "./client";
import type { components } from "./generated";
export type ProgressReport = components["schemas"]["ReportPreview"];
export type ReportSummary = components["schemas"]["ReportSummary"];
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
