import { useMemo } from "react";
import type { ProgressReport } from "../../shared/api/report";
import { formatNumberText } from "../../shared/formatNumberText";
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
  const heading = document.querySelector("h1");
  if (heading) heading.after(section);
  else document.body.prepend(section);
  return (
    (document.doctype
      ? new XMLSerializer().serializeToString(document.doctype)
      : "") + document.documentElement.outerHTML
  );
}

function reportPreviewHtml(html: string) {
  const document = new DOMParser().parseFromString(html, "text/html");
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
  let changed = false;
  let hasUploadLinks = false;
  for (const link of document.querySelectorAll<HTMLAnchorElement>("a[href]")) {
    const href = link.getAttribute("href");
    if (!href || !uploadLink.test(href)) continue;
    const url = new URL(href, window.location.origin);
    if (url.origin !== window.location.origin || !uploadLink.test(url.pathname + url.hash)) continue;
    link.href = url.href;
    link.target = "_blank";
    link.rel = "noopener";
    hasUploadLinks = true;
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
  return { html: preview.replace("</head>", '<base href="about:srcdoc"></head>'), hasUploadLinks };
}

export function SavedReportPreview({ report }: { report: ProgressReport }) {
  const preview = useMemo(
    () => reportPreviewHtml(reportDeliveryHtml(report)),
    [report.html, report.final_review_limitations],
  );
  return (
    <iframe
      title="研究报告预览"
      sandbox={preview.hasUploadLinks ? "allow-downloads allow-popups allow-popups-to-escape-sandbox" : "allow-downloads"}
      srcDoc={preview.html}
      className="report-document"
    />
  );
}
