import { request } from "./client";
import type { components } from "./generated";
export type ProgressReport = components["schemas"]["ReportPreview"];
export type ReportSummary = components["schemas"]["ReportSummary"];
export const reportApi = {
  list: (research: string, signal?: AbortSignal) =>
    request<ReportSummary[]>(
      `/researches/${encodeURIComponent(research)}/reports`,
      { signal },
    ),
  updates: (research: string, id: string, signal?: AbortSignal) =>
    request<NonNullable<ProgressReport["judgment_updates"]>>(
      `/researches/${encodeURIComponent(research)}/reports/${encodeURIComponent(id)}/judgments`,
      { signal },
    ),
  read: (research: string, id: string, signal?: AbortSignal) =>
    request<ProgressReport>(
      `/researches/${encodeURIComponent(research)}/reports/${encodeURIComponent(id)}`,
      { signal },
    ),
};
