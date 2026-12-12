import { useEffect, useMemo, useRef, useState } from "react";
import type { ProgressReport } from "../../shared/api/report";
import { linkReportOriginals, reportOriginal } from "./reportOriginals";
import type { FindingOriginal } from "../research-history/ResearchHistoryView";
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
  return {
    html: preview.replace(/<\/head>/i, () => screenHead),
    hasOriginalLinks,
    hasEvidence: !!document.querySelector(evidenceSelector),
  };
}

const evidenceSelector = "a.workbench-evidence-link[data-basis]";
const contentsSelector = 'body > nav[aria-label="报告目录"]';

function readingInset(content: Document) {
  const nav = content.querySelector(contentsSelector);
  return nav && content.defaultView?.getComputedStyle(nav).position === "sticky"
    ? nav.getBoundingClientRect().height + 8 : 8;
}

function followContents(content: Document) {
  const view = content.defaultView;
  const nav = content.querySelector(contentsSelector);
  if (!nav || !view) return;
  const entries = Array.from(nav.querySelectorAll<HTMLAnchorElement>('a[href^="#"]')).flatMap(link => {
    const section = content.getElementById(link.hash.slice(1));
    return section ? [{ link, section }] : [];
  });
  if (!entries.length) return;
  let current: HTMLAnchorElement | undefined;
  const update = () => {
    const atEnd = view.scrollY > 0 && view.scrollY + view.innerHeight >= content.documentElement.scrollHeight - 2;
    const edge = readingInset(content) + 24;
    let next = entries[0].link;
    for (const { section, link } of entries) {
      if (atEnd || section.getBoundingClientRect().top <= edge) next = link;
    }
    if (current === next) return;
    current?.removeAttribute("aria-current");
    next.setAttribute("aria-current", "location");
    current = next;
  };
  update();
  view.addEventListener("scroll", update, { passive: true });
  view.addEventListener("resize", update);
  return () => {
    current?.removeAttribute("aria-current");
    view.removeEventListener("scroll", update);
    view.removeEventListener("resize", update);
  };
}

export function SavedReportPreview({ report, active = true, onOriginal }: {
  report: ProgressReport;
  active?: boolean;
  onOriginal?: (target: FindingOriginal, report: ProgressReport) => void;
}) {
  const preview = useMemo(
    () => reportPreviewHtml(reportDeliveryHtml(report), report),
    [report],
  );
  // Only the parent handles navigation. The embedded document never runs scripts.
  const interactive = !!onOriginal && preview.hasEvidence;
  const [loaded, setLoaded] = useState<{ reportId: string; document: Document }>();
  const content = loaded?.reportId === report.id ? loaded.document : null;
  const [error, setError] = useState("");
  const bookmark = useRef<{ index: number; top: number } | null>(null);
  const offsets = useRef(new Map<string, number>());
  useEffect(() => {
    const view = content?.defaultView;
    if (!view) return;
    const key = JSON.stringify([report.research_id, report.id]);
    const offset = offsets.current.get(key);
    if (offset) view.scrollTo({ top: offset, behavior: "instant" });
    const remember = () => offsets.current.set(key, view.scrollY);
    view.addEventListener("scroll", remember, { passive: true });
    return () => view.removeEventListener("scroll", remember);
  }, [content, report.research_id, report.id]);
  useEffect(() => {
    if (!active || !content) return;
    return followContents(content);
  }, [active, content]);
  useEffect(() => {
    setError("");
    bookmark.current = null;
  }, [report.id]);
  useEffect(() => {
    if (!content || !active || !onOriginal) return;
    const open = (event: MouseEvent) => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
      const link = (event.target as Element | null)?.closest?.<HTMLAnchorElement>(evidenceSelector);
      if (!link) return;
      event.preventDefault();
      const index = Number(link.dataset.basis);
      let target;
      try {
        target = reportOriginal(report, index);
      } catch {
        setError("这份报告中的原件位置已无法打开。可继续阅读已保存的报告。");
        return;
      }
      setError("");
      bookmark.current = { index, top: link.getBoundingClientRect().top };
      onOriginal(target, report);
    };
    content.addEventListener("click", open);
    return () => content.removeEventListener("click", open);
  }, [active, content, report, onOriginal]);

  useEffect(() => {
    const place = bookmark.current;
    if (!active || !content || !place) return;
    const frame = requestAnimationFrame(() => {
      const link = content.querySelector<HTMLAnchorElement>('a.workbench-evidence-link[data-basis="' + place.index + '"]');
      if (!link) return;
      // The assistant may have moved or resized while checking the original.
      const view = content.defaultView;
      if (!view) return;
      const top = Math.min(place.top, view.innerHeight - 48);
      view.scrollBy({ top: link.getBoundingClientRect().top - Math.max(readingInset(content), top), behavior: "instant" });
      link.focus({ preventScroll: true });
      bookmark.current = null;
    });
    return () => cancelAnimationFrame(frame);
  }, [active, content]);

  const sandbox = preview.hasOriginalLinks ? "allow-downloads allow-popups allow-popups-to-escape-sandbox" : "allow-downloads";
  return <>
    {error && <p role="alert" className="report-progress">{error}</p>}
    <iframe
      title="研究报告预览"
      sandbox={interactive ? sandbox + " allow-same-origin" : sandbox}
      onLoad={event => {
        const document = event.currentTarget.contentDocument;
        setLoaded(interactive && document ? { reportId: report.id, document } : undefined);
      }}
      srcDoc={preview.html}
      className="report-document"
    />
  </>;
}
