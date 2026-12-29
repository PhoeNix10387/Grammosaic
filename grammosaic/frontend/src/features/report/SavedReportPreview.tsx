import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { ProgressReport } from "../../shared/api/report";
import { isStudyUploadLink } from "../../shared/api/files";
import { linkReportOriginals, originalAt } from "./reportOriginals";
import { reportMargins } from "./reportMargins";
import { PassageNavigator } from "./PassageNavigator";
import { InlineNotes } from "./InlineNotes";
import noteStyle from "./source-notes.css?raw";
import marginStyle from "./report-margins.css?raw";
import sourceStyle from "../evidence/source-readings.css?raw";
import markdownStyle from "../../shared/MarkdownReading.css?raw";
import { publicLink } from "./readingCopy";
import { useRevisionMarkers } from "./ReportRevision";
import type { ReportSummary } from "../../shared/api/report";
import { deliveredOn, reportDate } from "./reportEdition";
import { arrangeReportNotes } from "./reportNotes";
import type { FindingOriginal } from "../research-history/ResearchHistoryView";
import { formatNumberText } from "../../shared/formatNumberText";
import readingStyle from "./report-reading.css?raw";
import titleFonts from "@fontsource/noto-serif-sc/600.css?url";
import "./report.css";

const verbatimContent =
  "a, h1, blockquote, q, cite, code, pre, kbd, samp, time, script, style, textarea, iframe, .report-meta, .reading-change, .result-reading, .comparison-reading, .chart-data-table, #calculation-sources";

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
  const introduction =
    document.querySelector("#research-introduction") ??
    document.querySelector("h1");
  if (introduction) introduction.after(section);
  else document.body.prepend(section);
  return (
    (document.doctype
      ? new XMLSerializer().serializeToString(document.doctype)
      : "") + document.documentElement.outerHTML
  );
}

/** Portable editions keep references and findings, never owner-only navigation tokens. */
export function standaloneReportHtml(report: ProgressReport): string {
  const html = reportDeliveryHtml(report);
  const document = new DOMParser().parseFromString(html, "text/html");
  const markers = document.querySelectorAll(
    "[data-workbench-object], [data-cited-judgment], [data-citation-key], [data-evidence-passage]",
  );
  let changed = markers.length > 0;
  markers.forEach((node) => {
    // Only the private destination is local to the workbench. Keep the
    // published numeric reading even when the file is opened offline.
    if (node.hasAttribute("data-reading-label")) node.replaceWith(node.textContent ?? "");
    else node.remove();
  });
  const restrictedParagraphs = new Set<HTMLParagraphElement>();
  for (const anchor of document.querySelectorAll("a[href]")) {
    const raw = anchor.getAttribute("href") ?? "";
    if (/^#[^?&=]*$/.test(raw) || publicLink(raw)) continue;
    if (anchor.hasAttribute("download") && /^data:/i.test(raw)) continue;
    changed = true;
    const text = document.createElement("span");
    const paragraph = !anchor.closest(".evidence-links") && anchor.closest("p");
    text.textContent = anchor.textContent?.trim() === raw ? "研究原件" : anchor.textContent;
    if (paragraph) restrictedParagraphs.add(paragraph);
    else text.append("（原件须在获授权的研究中查看）");
    if (anchor.id) text.id = anchor.id;
    anchor.replaceWith(text);
  }
  for (const paragraph of restrictedParagraphs) {
    const note = document.createElement("small");
    note.className = "source-access";
    note.textContent = "工作台中的原件仅限获授权的研究成员查阅。";
    paragraph.append(note);
  }
  changed = arrangeReportNotes(document) || changed;
  const stamp = document.querySelector("body > header > .report-meta");
  if (stamp && stamp.textContent?.trim() === report.created_at) {
    const time = document.createElement("time");
    time.dateTime = deliveredOn(report);
    time.textContent = report.edition
      ? `第 ${report.edition.number} 版　${reportDate(deliveredOn(report))} 交付` : report.created_at.slice(0, 10);
    stamp.replaceChildren(time);
    if (Object.keys(report.edition?.manual_fields ?? {}).length) stamp.append("　含研究者直接改写的文字");
    changed = true;
  }
  if (document.querySelector("body > header > h1")) {
    const style = document.createElement("style");
    style.textContent = readingStyle;
    document.head.append(style);
    changed = true;
  }
  return changed
    ? (document.doctype ? "<!doctype html>" : "") +
        document.documentElement.outerHTML
    : html;
}

function reportPreviewHtml(
  html: string,
  report: ProgressReport,
  canOpen: boolean,
) {
  const document = new DOMParser().parseFromString(html, "text/html");
  const addresses = linkReportOriginals(document, report);
  const markers = Array.from(
    document.querySelectorAll<HTMLElement>("[data-cited-judgment], [data-evidence-passage]"),
  );
  const {changes,links,changesByKey,unplaced} = reportMargins(markers,report,canOpen);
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
  let changed = duplicateDate || !!changes.length || !!document.querySelector(evidenceSelector);
  let hasOriginalLinks = false;
  for (const link of document.querySelectorAll<HTMLAnchorElement>("a[href]")) {
    const href = link.getAttribute("href");
    if (!href) continue;
    if (isStudyUploadLink(href, report.research_id)) {
      link.href = new URL(href, window.location.origin).href;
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

  changed = arrangeReportNotes(document) || changed;
  const preview = changed
    ? (document.doctype
        ? new XMLSerializer().serializeToString(document.doctype)
        : "") + document.documentElement.outerHTML
    : html;
  const font = document.createElement("link");
  font.rel = "stylesheet";
  font.href = new URL(titleFonts, window.location.href).href;
  const screenHead = `<base href="about:srcdoc">${font.outerHTML}<style media="screen">${readingStyle}\n${noteStyle}\n${markdownStyle}\n${sourceStyle}\n${marginStyle}</style></head>`;
  return {
    html: preview.replace(/<\/head>/i, () => screenHead),
    hasOriginalLinks,
    addresses,
    markers,
    links,
    changesByKey,
    unplaced,
    changes,
    hasEvidence: unplaced || !!changes.length || !!document.querySelector("[data-cited-judgment]," + evidenceSelector),
  };
}

const evidenceSelector =
  "a.workbench-evidence-link[data-basis], button[data-judgment-key], button[data-change-key]";
const contentsSelector = 'body > nav[aria-label="报告目录"]';

function readingInset(content: Document) {
  const nav = content.querySelector(contentsSelector);
  return nav && content.defaultView?.getComputedStyle(nav).position === "sticky"
    ? nav.getBoundingClientRect().height + 8
    : 8;
}

function followContents(content: Document) {
  const view = content.defaultView;
  const nav = content.querySelector(contentsSelector);
  if (!nav || !view) return;
  const entries = Array.from(
    nav.querySelectorAll<HTMLAnchorElement>('a[href^="#"]'),
  ).flatMap((link) => {
    const section = content.getElementById(link.hash.slice(1));
    return section ? [{ link, section }] : [];
  });
  if (!entries.length) return;
  let current: HTMLAnchorElement | undefined;
  const update = () => {
    const atEnd =
      view.scrollY > 0 &&
      view.scrollY + view.innerHeight >=
        content.documentElement.scrollHeight - 2;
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

// The two readers share an edition, not their scroll position. A new window
// inherits the place once. Keep indices into saved HTML, never detached DOMs.
export type EditionPosition = {
  anchor: number;
  top: number;
  scroll: number;
  expanded: boolean[];
  review?: string;
};
export type ReportPositions = Map<string, EditionPosition>;
export const reportKey = (research: string, id: string) => JSON.stringify([research, id]);

function useReportPosition(content: Document | undefined, key: string, active: boolean, positions: ReportPositions,
  onRead?: (position: EditionPosition) => void) {
  const notify = useRef(onRead);
  const record = useRef<((review?: string, link?: Element) => void) | null>(null);
  notify.current = onRead;
  useLayoutEffect(() => {
    const view = content?.defaultView;
    if (!content || !view || !active) return;
    const anchors = Array.from(content.querySelectorAll(
      "h1,h2,h3,p,figcaption,summary,tr,.workbench-evidence-link",
    ));
    const sections = Array.from(content.querySelectorAll("details"));
    let width = view.innerWidth;
    let engaged = false;
    let frame = 0;
    const engage = () => { engaged = true; };
    const remember = (review: string | undefined, publish: boolean, link?: Element) => {
      if (!width || width !== view.innerWidth || !view.innerHeight) return;
      const edge = readingInset(content);
      const visible = (el: Element) => {
        const box = el.getBoundingClientRect();
        return box.bottom > edge && box.top < view.innerHeight;
      };
      const focused = link ?? content.activeElement;
      const index = focused?.matches(evidenceSelector) && visible(focused) ? anchors.indexOf(focused) : -1;
      const anchor = index >= 0 || !view.scrollY ? index : anchors.findIndex(visible);
      const position = {
        review,
        anchor, top: anchors[anchor]?.getBoundingClientRect().top ?? 0,
        scroll: Math.max(0, view.scrollY), expanded: sections.map(el => el.open),
      };
      positions.set(key, position);
      if (publish) notify.current?.(position);
    };
    // The review controls are outside the frame. They need not trigger an
    // in-frame gesture or a scroll. Save the passage and its position together.
    record.current = (review, link) => remember(review, true, link);
    const schedule = () => {
      if (!frame) frame = view.requestAnimationFrame(() => {
        frame = 0;
        remember(positions.get(key)?.review, engaged);
      });
    };
    const restore = () => {
      engaged = false;
      width = view.innerWidth;
      const place = positions.get(key);
      if (!width || !view.innerHeight || !place) return;
      const anchor = anchors[place.anchor];
      const target = Math.min(place.top, view.innerHeight - 48);
      const top = anchor
        ? view.scrollY + anchor.getBoundingClientRect().top - (anchor.matches(evidenceSelector) ? Math.max(target, readingInset(content)) : target)
        : place.scroll;
      if (Math.abs(view.scrollY - top) > .5) view.scrollTo({ top, behavior: "instant" });
    };
    positions.get(key)?.expanded.forEach((open, i) => {
      if (sections[i]) sections[i].open = open;
    });
    restore();
    // Activating an old tab, changing the viewport or reloading annotations
    // can all cause scroll events without anyone reading in this window.
    const actions = ["pointerdown", "keydown", "wheel", "touchstart"] as const;
    for (const action of actions) view.addEventListener(action, engage, { capture: true, passive: true });
    view.addEventListener("scroll", schedule, { passive: true });
    view.addEventListener("resize", restore);
    content.addEventListener("focusin", schedule);
    content.addEventListener("toggle", schedule, true);
    return () => {
      record.current = null;
      if (frame) view.cancelAnimationFrame(frame);
      for (const action of actions) view.removeEventListener(action, engage, true);
      view.removeEventListener("scroll", schedule);
      view.removeEventListener("resize", restore);
      content.removeEventListener("focusin", schedule);
      content.removeEventListener("toggle", schedule, true);
    };
  }, [content, key, active, positions]);
  const rememberLink = useCallback((link: Element) => {
    record.current?.(positions.get(key)?.review, link);
  }, [key, positions]);
  return { rememberReview: (review?: string) => record.current?.(review), rememberLink };
}

export function SavedReportPreview({
  report,
  summary = report,
  onReview,
  active = true,
  onOriginal,
  checking = false,
  positions,
  onRead,
  onEscape,
}: {
  report: ProgressReport;
  summary?: ReportSummary;
  onReview?: (path: string) => void;
  active?: boolean;
  checking?: boolean;
  positions?: ReportPositions;
  onRead?: (position: EditionPosition) => void;
  onEscape?: () => void;
  onOriginal?: (target: FindingOriginal, report: ProgressReport) => void;
}) {
  const canOpen = !!onOriginal;
  const preview = useMemo(
    () => reportPreviewHtml(reportDeliveryHtml(report), report, canOpen),
    [report, canOpen],
  );
  // Only the parent handles navigation. The embedded document never runs scripts.
  const interactive = !!onOriginal && (preview.hasEvidence || !!onReview);
  const [loaded, setLoaded] = useState<{
    reportId: string;
    source: string;
    document: Document;
    srcdoc: string;
  }>();
  const edition =
    interactive &&
    loaded?.reportId === report.id &&
    loaded.source === report.html
      ? loaded
      : null;
  const content = edition?.document;
  // The edition stays immutable. Refresh only its question-specific marginal notes,
  // preserving the paragraph under the reader's eyes, even after insertions above it.
  useLayoutEffect(() => {
    const view = content?.defaultView;
    if (!content || !view || !preview.markers.length) return;
    const markers = content.querySelectorAll<HTMLElement>(
      "[data-cited-judgment], [data-evidence-passage]",
    );
    const edge = readingInset(content);
    const paragraph =
      view.scrollY > 0
        ? Array.from(content.querySelectorAll("p,h2,h3,.report-claim")).find(
            (node) => node.getBoundingClientRect().bottom > edge,
          )
        : undefined;
    const top = paragraph?.getBoundingClientRect().top ?? 0;
    markers.forEach((marker, index) => {
      const next = preview.markers[index];
      if (
        next &&
        marker.dataset.citationKey === next.dataset.citationKey &&
        marker.dataset.citedJudgment === next.dataset.citedJudgment &&
        marker.dataset.evidencePassage === next.dataset.evidencePassage &&
        !marker.isEqualNode(next)
      )
        marker.replaceWith(content.importNode(next, true));
    });
    if (paragraph) {
      const delta = paragraph.getBoundingClientRect().top - top;
      if (delta) view.scrollBy({ top: delta, behavior: "instant" });
    }
  }, [preview, content]);

  useRevisionMarkers(edition, summary, onReview);
  const [error, setError] = useState("");
  const bookmark = useRef<{
    index: number;
    judgmentKey?: string;
    changeKey?: string;
    inline?: boolean;
    top: number;
  } | null>(null);
  const [places] = useState<ReportPositions>(() => positions ?? new Map());
  const editionKey = reportKey(report.research_id, report.id);
  const { rememberReview, rememberLink } = useReportPosition(content, editionKey, active, places, onRead);
  useEffect(() => {
    if (!active || !content) return;
    return followContents(content);
  }, [active, content]);
  useEffect(() => {
    if (!content || !active || !onEscape) return;
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !event.isComposing && !event.defaultPrevented) onEscape();
    };
    content.addEventListener("keydown", escape);
    return () => content.removeEventListener("keydown", escape);
  }, [content, active, onEscape]);
  useEffect(() => {
    setError("");
    bookmark.current = null;
  }, [report.id]);
  // Install the matching destinations in the same commit as the visible markers.
  // A newly inserted button must never use the preceding judgment map.
  useLayoutEffect(() => {
    if (!content || !active || !onOriginal) return;
    const open = (event: MouseEvent) => {
      if (
        event.defaultPrevented ||
        event.button !== 0 ||
        event.metaKey ||
        event.ctrlKey ||
        event.altKey ||
        event.shiftKey
      )
        return;
      const link = (event.target as Element | null)?.closest?.<HTMLElement>(
        evidenceSelector,
      );
      if (!link) return;
      event.preventDefault();
      const index = Number(link.dataset.basis);
      const judgmentKey = link.dataset.judgmentKey;
      const changeKey = link.dataset.changeKey;
      let target: FindingOriginal;
      try {
        const change = changeKey && preview.changesByKey.get(changeKey)?.source;
        if (changeKey && !change) throw new Error("Unmatched correction");
        const judgment = judgmentKey && preview.links.get(judgmentKey);
        if (judgmentKey && !judgment) throw new Error("Unmatched citation");
        target = change ? { kind: "evidence", target: change } : judgment
          ? {
              kind: "evidence",
              target: { kind: "record", id: judgment.unresolved ? judgment.record_id : judgment.current_id },
            }
          : originalAt(preview.addresses[index]);
      } catch {
        setError("这份报告中的原件位置已无法打开。可继续阅读已保存的报告。");
        return;
      }
      setError("");
      // Navigation can hide the frame before its next scroll/focus event.
      rememberLink(link);
      content.querySelector("[data-checking]")?.removeAttribute("data-checking");
      link.setAttribute("data-checking", "");
      bookmark.current = {
        index,
        judgmentKey,
        changeKey,
        inline:!!link.closest(".inline-note"),
        top: link.getBoundingClientRect().top,
      };
      onOriginal(target, report);
    };
    content.addEventListener("click", open);
    return () => content.removeEventListener("click", open);
  }, [active, content, report, preview, onOriginal, rememberLink]);

  useEffect(() => {
    const place = bookmark.current;
    if (!active || !content || !place) return;
    const frame = requestAnimationFrame(() => {
      const link = place.changeKey
        ? Array.from(content.querySelectorAll<HTMLButtonElement>("button[data-change-key]"))
            .find((button) => button.dataset.changeKey === place.changeKey)
        : place.judgmentKey
        ? Array.from(
            content.querySelectorAll<HTMLButtonElement>(
              "button[data-judgment-key]",
            ),
          ).find((button) => button.dataset.judgmentKey === place.judgmentKey)
        : place.inline ? content.querySelector<HTMLElement>(
            '.inline-note [data-return-index="' + place.index + '"], .inline-note [data-basis="' + place.index + '"]',
          )
        : content.querySelector<HTMLAnchorElement>(
            'a.workbench-evidence-link[data-basis="' + place.index + '"]',
          );
      if (!link) return;
      // The assistant may have moved or resized while checking the original.
      const view = content.defaultView;
      if (!view || !view.innerHeight) return;
      const top = Math.min(place.top, view.innerHeight - 48);
      view.scrollBy({
        top:
          link.getBoundingClientRect().top -
          Math.max(readingInset(content), top),
        behavior: "instant",
      });
      // Keep the citation in sight as the report reflows beside its original.
      // Only restore keyboard focus when the reader has finished checking it.
      if (!checking) {
        content.querySelector("[data-checking]")?.removeAttribute("data-checking");
        link.focus({ preventScroll: true });
        bookmark.current = null;
      }
    });
    return () => cancelAnimationFrame(frame);
  }, [active, content, checking]);

  const sandbox = preview.hasOriginalLinks
    ? "allow-downloads allow-popups allow-popups-to-escape-sandbox"
    : "allow-downloads";
  return (
    <>
      {error && (
        <p role="alert" className="report-progress">
          {error}
        </p>
      )}
      <iframe
        key={interactive ? "document"+editionKey : "text"}
        title="研究报告预览"
        sandbox={interactive ? sandbox + " allow-same-origin" : sandbox}
        onLoad={(event) => {
          const document = event.currentTarget.contentDocument;
          setLoaded(
            interactive && document
              ? {
                  reportId: report.id,
                  source: report.html,
                  document,
                  srcdoc: event.currentTarget.srcdoc,
                }
              : undefined,
          );
        }}
        srcDoc={edition?.srcdoc ?? preview.html}
        className="report-document"
      />
      {content && onOriginal && <InlineNotes key={"notes"+editionKey}
        content={content} active={active} research={report.research_id}
        addresses={preview.addresses} remember={(index,top)=>{bookmark.current={index,top,inline:true}}}/>}
      {interactive && <PassageNavigator
        key={"review"+editionKey}
        resume={places.get(editionKey)?.review}
        remember={rememberReview}
        content={content} active={active} changes={preview.changes}
        unplaced={preview.unplaced} inset={readingInset}
      />}
    </>
  );
}
