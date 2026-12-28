import type { FindingOriginal } from "../research-history/ResearchHistoryView";
import { isResearchReference } from "../../shared/ResearchElement";
import type { ProgressReport } from "../../shared/api/report";
import { codePart } from "../evidence/codeLocator";

export function reportAddress() {
  const params = new URLSearchParams(window.location.hash.slice(1));
  const study = params.get("study"), report = params.get("report"), at = params.get("basis");
  return study && report && at && /^\d+$/.test(at) ? { study, report, index: Number(at) } : null;
}

export function linkReportOriginals(document: Document, report: ProgressReport) {
  const runs = new Map<string, { links: HTMLAnchorElement[]; files: Set<string> }>();
  const firstPosition = new Map<string, number>();
  const addresses: string[] = [];
  document.querySelectorAll<HTMLElement>("[data-workbench-object]").forEach((element, index) => {
    const link = document.createElement("a");
    const url = new URL(window.location.pathname, window.location.origin);
    url.hash = new URLSearchParams({study: report.research_id, report: report.id, basis: String(index)}).toString();
    link.className = "workbench-evidence-link";
    link.dataset.basis = String(index);
    // Distinguish two originals with the same caption. Only identical frozen
    // addresses (including row/column/selection) may share a reading link.
    const address = element.dataset.workbenchObject;
    addresses.push(address ?? "");
    if (address) {
      if (!firstPosition.has(address)) firstPosition.set(address, index);
      link.dataset.originalPosition = String(firstPosition.get(address));
    }
    link.href = url.href;
    link.textContent = element.textContent;
    element.replaceWith(link);
    if (element.dataset.readingLabel) {
      link.classList.add("comparison-value");
      link.title = element.dataset.readingLabel;
      link.setAttribute("aria-label", link.textContent + "，" + link.title);
      return;
    }
    // Only decorate labels with information from the same saved run. A
    // damaged marker still needs its link so the reader can explain the error.
    let item;
    try {
      item = JSON.parse(element.dataset.workbenchObject ?? "null");
    } catch { return; }
    if (item?.kind !== "code" || typeof item.id !== "string" || !item.id) return;
    const run = runs.get(item.id) ?? { links: [], files: new Set<string>() };
    runs.set(item.id, run);
    if (typeof item.artifact_name === "string" && item.artifact_name) {
      run.files.add(item.artifact_name);
      if (Array.isArray(item.row_indices) && item.row_indices.length &&
        link.textContent === "查看原表选区（" + item.row_indices.length + " 行）")
        link.textContent = item.artifact_name + "（" +
          (item.row_indices.length === 1 ? codePart(item) : item.row_indices.length + " 行") + "）";
      if (item.member_focus && Array.isArray(item.member_focus.row_indices))
        link.title = codePart(item);
      if (link.textContent === "打开工作台原件") link.textContent = "打开 " + item.artifact_name;
    } else if (link.textContent === "查看代码运行") {
      run.links.push(link);
    }
  });
  const referenced = [...runs.values()].filter(run => run.links.length);
  referenced.forEach(({ links, files }, index) => {
    for (const link of links) {
      if (referenced.length > 1) link.append(" " + (index + 1));
      link.title = [
        referenced.length > 1 && "按本报告首次引用顺序编号",
        files.size && "关联文件 " + [...files].join("、"),
      ].filter(Boolean).join("，");
    }
  });
  return addresses;
}

export function reportOriginal(report: ProgressReport, index: number): FindingOriginal {
  const document = new DOMParser().parseFromString(report.html, "text/html");
  const data = document.querySelectorAll("[data-workbench-object]")[index]?.getAttribute("data-workbench-object");
  return originalAt(data);
}

export function originalAt(data: string | null | undefined): FindingOriginal {
  let item;
  try {
    item = JSON.parse(data ?? "null");
  } catch {
    throw new Error("这份报告中的原件位置已无法打开。");
  }
  if (isResearchReference(item) && item.kind === "visualization")
    return {kind: "visualization", id: item.visualization_id, reading: item};
  if (item && typeof item.id === "string") {
    if (["record", "passage", "measurement", "observation", "message", "inquiry", "input", "upload", "knowledge"].includes(item.kind) ||
      (item.kind === "code" && (item.column || item.pointer || item.version)))
      return {kind: "evidence", target:item};
    if (item.kind === "code" && isResearchReference({...item, run_id: item.id})) return item;
    if (item.kind === "common_sample" && isResearchReference({...item, sample_ref: item.id})) return item;
  }
  throw new Error("这份报告中的原件位置已无法打开。");
}
