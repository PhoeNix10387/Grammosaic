import { request } from "./client";
import type { components } from "./generated";
import type { ProgressReport } from "./report";

export type ReportHandover = components["schemas"]["ReportHandover"];
export type ReportExport = components["schemas"]["ReportExport"];

function path(report: ProgressReport) {
  return `/researches/${encodeURIComponent(report.research_id)}/reports/${encodeURIComponent(report.id)}/handover`;
}

export const reportHandoverApi = {
  read: (report: ProgressReport, signal: AbortSignal) =>
    request<ReportHandover>(path(report), { signal }),
  text: (report: ProgressReport, key: string, fingerprint: string, signal: AbortSignal) =>
    request<Blob>(`${path(report)}/${encodeURIComponent(key)}?${new URLSearchParams({ fingerprint })}`, {
      signal, headers: { Accept: "text/plain" },
    }, response => {
      if (response.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase() !== "text/plain")
        throw new Error("无法确认全文的纯文本格式，请重试。");
      return response.blob();
    }),
  download: (report: ProgressReport, input: ReportExport, signal: AbortSignal) =>
    request<Blob>(path(report), {
      method: "POST", readOnly: true, signal,
      headers: { Accept: "application/zip" },
      body: JSON.stringify(input),
    }, response => {
      if (response.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase() !== "application/zip")
        throw new Error("无法确认压缩包的格式，请重新下载。");
      return response.blob();
    }),
};
