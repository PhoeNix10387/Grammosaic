import notesStyle from "./report-notes.css?raw";

function arrangeOriginals(note: HTMLElement) {
  const targets = new Set<string>();
  const names = new Map<string, HTMLAnchorElement[]>();
  for (const link of note.querySelectorAll<HTMLAnchorElement>("a.workbench-evidence-link")) {
    const key = link.dataset.originalPosition;
    if (key && targets.has(key)) {
      link.remove();
      continue;
    }
    if (key) targets.add(key);
    const name = link.textContent ?? "";
    const group = names.get(name) ?? [];
    group.push(link);
    names.set(name, group);
  }
  for (const group of names.values()) {
    if (group.length < 2) continue;
    group.forEach((link, i) => {
      link.append("（" + (i + 1) + "）");
      link.title = "按本段的引用顺序编号";
    });
  }
}

/** A plot and the readings it describes share one provenance disclosure.
 * Move existing controls only. Rates, scopes and all review markers stay in place. */
function arrangeFigure(figure: Element) {
  const doc = figure.ownerDocument;
  const reading = figure.querySelector(":scope > .figure-reading");
  if (!reading || reading.querySelector(".figure-tools")) return false;
  const plot = figure.querySelector(":scope > figure > .plot-origin");
  const data = figure.querySelector(":scope > figure > details");
  const calculations = reading.querySelectorAll(":scope > .comparison-reading > details");
  // The first link is the figure's own origin. Other direct links address
  // the saved judgments. Numeric links are nested in the comparison.
  const [origin, ...related] = reading.querySelectorAll(":scope > a.workbench-evidence-link");
  const tools = doc.createElement("div");
  tools.className = "figure-tools";
  if (origin) tools.append(origin);
  if (data || calculations.length || related.length) {
    const checks = doc.createElement("details");
    checks.className = "figure-checks";
    const summary = doc.createElement("summary");
    summary.textContent = data ? "核对绘图数据与依据" : "核对依据";
    checks.append(summary);
    if (plot) checks.append(plot);
    // Flatten the inner disclosures without losing fragment targets, downloads
    // or the specific outcome each calculation verifies.
    for (const disclosure of [...(data ? [data] : []), ...calculations]) {
      const block = doc.createElement("div");
      if (disclosure.id) block.id = disclosure.id;
      block.className = disclosure === data ? "plot-check" : "comparison-check";
      const heading = disclosure.querySelector(":scope > summary");
      if (heading) {
        const title = doc.createElement("h4");
        title.append(...heading.childNodes);
        heading.replaceWith(title);
      }
      block.append(...disclosure.childNodes);
      disclosure.remove();
      checks.append(block);
    }
    checks.append(...related);
    arrangeOriginals(checks);
    tools.append(checks);
  }
  if (!tools.hasChildNodes()) return false;
  reading.append(tools);
  return true;
}

/**
 * Arrange the reading copy after resolving original positions. Never renumber
 * workbench objects or change the reviewed source stored with the research.
 */
export function arrangeReportNotes(doc: Document) {
  const claims = doc.querySelectorAll<HTMLElement>("section .report-claim");
  if (!claims.length || doc.getElementById("report-notes")) return false;

  const appendix = doc.createElement("section");
  appendix.id = "report-notes";
  const title = doc.createElement("h2");
  title.textContent = "注释与依据";
  const list = doc.createElement("ol");
  const citationCalls = new Map<string, string>();
  const fold = (label: string, nodes: Element[]) => {
    const details = doc.createElement("details");
    details.className = "report-fold";
    const summary = doc.createElement("summary");
    summary.textContent = label;
    details.append(summary, ...nodes);
    return details;
  };

  // Classification belongs to the saved claim. The reading copy uses the
  // author's prose for attribution. Keep source and review warnings visible.
  let changed = false;
  for (const figure of doc.querySelectorAll(".report-figure")) {
    if (arrangeFigure(figure)) changed = true;
  }
  for (const claim of claims) {
    const purpose = claim.querySelector(":scope > .claim-purpose");
    if (purpose) {
      purpose.remove();
      changed = true;
    }
    const finding = claim.closest("article.finding");
    const refs = claim.querySelector(".evidence-links");
    // Neither a qualification nor its importance can be inferred from a
    // printed label. Keep the author's and the judgment's limits at this use.
    const files: Element[] = [];
    if (finding?.querySelector(".report-claim") === claim) {
      for (const file of finding.querySelectorAll(":scope > .report-attachment")) {
        // The author describes the population and caveats in the caption.
        // Keep it selectable and give the download its own bounded action.
        const download = file.querySelector<HTMLAnchorElement>("a[download]");
        if (download?.download) {
          const caption = download.textContent?.replace(/^下载：/, "").trim();
          if (caption && caption !== download.download) download.before(caption, " ");
          download.textContent = "下载 " + download.download;
        }
        files.push(file);
        const link = file.nextElementSibling;
        if (link?.matches("a.workbench-evidence-link")) files.push(link);
      }
    }
    const cited = !!refs?.querySelector("a") || !!refs?.textContent?.trim();
    if (!cited && !files.length) {
      refs?.remove();
      continue;
    }
    const number = list.childElementCount + 1;
    const entry = doc.createElement("li");
    entry.id = "report-note-" + number;
    const call = doc.createElement("a");
    call.id = "report-note-call-" + number;
    call.className = "report-note-call";
    call.href = "#" + entry.id;
    const hasAttachment = files.some(file => file.querySelector("a[download]"));
    call.setAttribute("aria-label", (hasAttachment ? "查看附件与依据 " : "查看注释与依据 ") + number);
    call.textContent = hasAttachment ? "[附件 " + number + "]" : "[" + number + "]";
    const back = doc.createElement("a");
    back.href = "#" + call.id;
    back.textContent = "返回正文";
    const heading = doc.createElement("strong");
    heading.textContent = finding?.querySelector("h3")?.textContent ??
      claim.closest("section")?.querySelector("h2")?.textContent ?? "注释";
    entry.append(heading, back);
    if (refs && !refs.matches("p")) refs.replaceWith(call);
    else {
      refs?.remove();
      const last = claim.lastElementChild;
      (last?.matches("p:not(.citation-unavailable)") ? last : claim).append(call);
    }
    if (refs && cited) {
      for (const citation of refs.querySelectorAll("a[id]")) {
        citationCalls.set("#" + citation.id, "#" + call.id);
      }
      entry.append(refs);
    }
    entry.append(...files);
    arrangeOriginals(entry);
    list.append(entry);
  }
  if (!list.children.length) return changed;
  appendix.append(title, fold("查看各段的注释、原件和数据附件", [list]));
  const next = doc.querySelector("body > :is(#calculation-sources, #research-sources)");
  if (next) next.before(appendix);
  else doc.body.append(appendix);
  // The original citation anchor now lives in a note. "Return to text"
  // should go straight to the corresponding paragraph, even with notes shut.
  for (const link of doc.querySelectorAll<HTMLAnchorElement>('a.citation-return[href^="#"]')) {
    const call = citationCalls.get(link.hash);
    if (call) link.href = call;
  }
  const nav = doc.querySelector('body > nav[aria-label="报告目录"]');
  if (nav) {
    const link = doc.createElement("a");
    link.href = "#report-notes";
    link.textContent = "注释";
    nav.insertBefore(link, nav.querySelector(':scope > a:is([href="#calculation-sources"], [href="#research-sources"])'));
  }
  const computations = doc.getElementById("calculation-sources");
  if (computations) {
    const rows = [...computations.children].filter(node => !node.matches("h2"));
    if (rows.length) computations.append(fold("查看计算版本、输入与输出", rows));
  }
  for (const source of doc.querySelectorAll("#research-sources > ol > li")) {
    const readings = [...source.querySelectorAll(":scope > .source-position")];
    if (readings.length) source.append(fold("定位引文与原文", readings));
  }
  const style = doc.createElement("style");
  style.textContent = notesStyle;
  doc.head.append(style);
  return true;
}
