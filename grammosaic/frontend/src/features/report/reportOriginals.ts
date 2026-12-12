import type { FindingOriginal } from "../research-history/ResearchHistoryView";
import { isResearchReference } from "../../shared/ResearchElement";
import type { ProgressReport } from "../../shared/api/report";

export function reportAddress() {
  const params = new URLSearchParams(window.location.hash.slice(1));
  const study = params.get("study"), report = params.get("report"), at = params.get("basis");
  return study && report && at && /^\d+$/.test(at) ? { study, report, index: Number(at) } : null;
}

export function linkReportOriginals(document: Document, report: ProgressReport) {
  document.querySelectorAll<HTMLElement>("[data-workbench-object]").forEach((element, index) => {
    const link = document.createElement("a");
    const url = new URL(window.location.pathname, window.location.origin);
    url.hash = new URLSearchParams({study: report.research_id, report: report.id, basis: String(index)}).toString();
    link.className = "workbench-evidence-link";
    link.dataset.basis = String(index);
    link.href = url.href;
    link.textContent = element.textContent;
    element.replaceWith(link);
  });
}

export function reportOriginal(report: ProgressReport, index: number): FindingOriginal {
  const document = new DOMParser().parseFromString(report.html, "text/html");
  const data = document.querySelectorAll("[data-workbench-object]")[index]?.getAttribute("data-workbench-object");
  let item;
  try {
    item = JSON.parse(data ?? "null");
  } catch {
    throw new Error("这份报告中的原件位置已无法打开。");
  }
  if (isResearchReference(item) && item.kind === "visualization")
    return {kind: "visualization", id: item.visualization_id, reading: item};
  if (item && typeof item.id === "string") {
    if (item.kind === "code" && isResearchReference({...item, run_id: item.id})) return item;
    if (item.kind === "common_sample" && isResearchReference({...item, sample_ref: item.id})) return item;
    if (item.kind === "result" && item.id) return {kind: "result", id: item.id};
  }
  throw new Error("这份报告中的原件位置已无法打开。");
}
