import { useMemo } from "react";
import type { ProgressReport } from "../../shared/api/report";
import { linkReportOriginals } from "./reportOriginals";
import { formatNumberText } from "../../shared/formatNumberText";
import readingStyle from "./report-reading.css?raw";
import "./report.css";

const verbatimContent =
  "a, h1, blockquote, q, cite, code, pre, kbd, samp, time, script, style, textarea, iframe, .report-meta";
const uploadLink = /^\/api\/researches\/[^/?#]+\/files\/[^/?#]+\/(?:download|original(?:#page=[1-9][0-9]*)?)$/;

/** Delivery qualifications travel with the exported file; the reviewed source stays unchanged. */
export function reportDeliveryHtml(report: ProgressReport): string {
  if (!report.final_review_limitations?.length) return report.html;
  const document = new DOMParser().parseFromString(report.html, "text/html");
  const section = document.createElement("section");
  section.id = "delivery-review-limitations";
  section.setAttribute("aria-label", "交付时的审阅限制");
  const title = document.createElement("h2");
  title.textContent = "交付时的审阅限制";
  section.append(title);
  for (const limitation of report.final_review_limitations) {
    const paragraph = document.createElement("p");
    paragraph.textContent = limitation;
    section.append(paragraph);
  }
  const introduction = document.querySelector("#research-introduction") ?? document.querySelector("h1");
  if (introduction) introduction.after(section);
  else document.body.prepend(section);
  return (
    (document.doctype
      ? new XMLSerializer().serializeToString(document.doctype)
      : "") + document.documentElement.outerHTML
  );
}

function reportPreviewHtml(html: string, report: ProgressReport) {
  const document = new DOMParser().parseFromString(html, "text/html");
  linkReportOriginals(document, report);
  let hasUpdatedJudgment = false;
  for (const marker of document.querySelectorAll<HTMLElement>("[data-cited-judgment]")) {
    const original = marker.dataset.citedJudgment!;
    const update = report.judgment_updates?.[original];
    if (!update) continue;
    marker.className = "qualification";
    marker.textContent = (update.retired ? "这项判断已撤回。" : update.needs_review ? "依据已变化，这项判断待复核。" : "这项判断已修订。") + update.summary;
    hasUpdatedJudgment = true;
  }
  const originalBlocks = new Set<Element>();
  // Progress reports place original questions, notes and requirements after
  // these headings. Their saved text can include exact numbers.
  for (const heading of document.querySelectorAll("h2, h3")) {
    if (
      !["研究问题", "研究笔记", "持续研究要求"].includes(
        heading.textContent ?? "",
      )
    ) {
      continue;
    }
    for (
      let block = heading.nextElementSibling;
      block && !block.matches("h2, h3");
      block = block.nextElementSibling
    ) {
      originalBlocks.add(block);
    }
  }

  const textNodes = document.createTreeWalker(
    document.body,
    NodeFilter.SHOW_TEXT,
  );
  const headerDate = document.querySelector("body > header > .report-meta");
  const duplicateDate = headerDate?.textContent?.trim() === report.created_at;
  if (duplicateDate) headerDate?.remove();
  let changed = duplicateDate || hasUpdatedJudgment;
  let hasOriginalLinks = false;
  for (const link of document.querySelectorAll<HTMLAnchorElement>("a[href]")) {
    const href = link.getAttribute("href");
    if (!href) continue;
    if (uploadLink.test(href)) {
      const url = new URL(href, window.location.origin);
      if (url.origin !== window.location.origin || !uploadLink.test(url.pathname + url.hash)) continue;
      link.href = url.href;
    } else if (!/^https?:\/\//i.test(href)) {
      continue;
    }
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    hasOriginalLinks = true;
    changed = true;
  }
  while (textNodes.nextNode()) {
    const text = textNodes.currentNode as Text;
    const formatted = formatNumberText(text.data);
    if (formatted === text.data) continue;
    const parent = text.parentElement;
    if (!parent || parent.closest(verbatimContent)) continue;
    const paragraph = parent.closest("p");
    if (
      /^(?:研究|方案|(?:当前|原)分析)问题：/.test(paragraph?.textContent ?? "")
    ) {
      continue;
    }
    let block: Element | null = parent;
    while (block && !originalBlocks.has(block)) {
      block = block.parentElement;
    }
    if (block) continue;
    text.data = formatted;
    changed = true;
  }

  const preview = changed
    ? (document.doctype
        ? new XMLSerializer().serializeToString(document.doctype)
        : "") + document.documentElement.outerHTML
    : html;
  const screenHead = `<base href="about:srcdoc"><style media="screen">${readingStyle}</style></head>`;
  return { html: preview.replace(/<\/head>/i, () => screenHead), hasOriginalLinks };
}

export function SavedReportPreview({ report }: { report: ProgressReport }) {
  const preview = useMemo(
    () => reportPreviewHtml(reportDeliveryHtml(report), report),
    [report],
  );
  return (
    <iframe
      title="研究报告预览"
      sandbox={preview.hasOriginalLinks ? "allow-downloads allow-popups allow-popups-to-escape-sandbox" : "allow-downloads"}
      srcDoc={preview.html}
      className="report-document"
    />
  );
}
