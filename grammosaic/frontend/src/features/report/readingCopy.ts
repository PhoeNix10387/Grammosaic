import { csvRows } from "../code/csvRows";
import { archiveType } from "../files/uploadOriginal";
import readingStyle from "./report-reading.css?raw";
import notesStyle from "./report-notes.css?raw";
import printStyle from "./report-print.css?raw";

export type Attachment = {
  filename: string;
  purpose: string;
  bytes?: number;
  rows?: number;
  columns?: number;
  archive?: boolean;
};

function attachment(link: HTMLAnchorElement): Attachment {
  const filename = link.download || link.textContent?.trim() || "未命名附件";
  // Several plots may export a table with the same name and dimensions.
  // Reuse the published figure number, even after the author reordered figures.
  const figure = link
    .closest(".report-figure")
    ?.querySelector(".figure-number")
    ?.textContent?.trim();
  const item: Attachment = {
    filename,
    purpose: link.closest("[id^=report-chart-data-]")
      ? figure
        ? figure + " 的绘图数据"
        : "绘图数据"
      : link.closest(".comparison-reading, .comparison-check")
        ? "引用的原表单元格"
        : "随文附件",
  };
  const url = link.getAttribute("href") ?? "";
  // Inventory the outer attachment only. Do not unpack embedded archives here.
  if (archiveType(filename) || /^data:application\/(?:zip|x-zip-compressed|x-tar|gzip)(?:[;,]|$)/i.test(url)) {
    item.archive = true;
  }
  const comma = url.indexOf(",");
  if (!url.startsWith("data:") || comma < 0) return item;
  const meta = url.slice(0, comma);
  try {
    const bytes = /;base64$/i.test(meta)
      ? Uint8Array.from(atob(url.slice(comma + 1)), (c) => c.charCodeAt(0))
      : new TextEncoder().encode(decodeURIComponent(url.slice(comma + 1)));
    item.bytes = bytes.length;
    if (/^data:text\/csv(?:;|$)/i.test(meta) || /\.csv$/i.test(filename)) {
      const [header, ...rows] = csvRows(new TextDecoder("utf-8", { fatal: true }).decode(bytes));
      if (header?.length && rows.every((r) => r.length === header.length)) {
        item.columns = header.length;
        item.rows = rows.length;
      }
    }
  } catch {
    // A filename alone does not establish a valid CSV, charset or byte count.
  }
  return item;
}

/** Inspect exactly the bytes the existing standalone export would deliver. */
export function contentsOf(html: string) {
  const doc = new DOMParser().parseFromString(html, "text/html");
  const attachments = Array.from(
    doc.querySelectorAll<HTMLAnchorElement>("a[download],a[href^='data:' i]"),
    attachment,
  );
  return {
    attachments,
    figures: doc.querySelectorAll("img, svg:not(svg svg), iframe").length,
    tables: doc.querySelectorAll(".chart-data-table").length,
    hasInventory: !!doc.querySelector("#calculation-sources"),
    embeddedPages: doc.querySelectorAll("iframe,object,embed,video,audio,canvas").length,
  };
}

const unsupported = "这份报告含有无法完整转成静态图文的内容，未生成阅读副本。";
const imageFailure = "有一幅图暂时无法完整保留。未生成阅读副本，请重新读取这份报告后再试。";

/** Re-encode pixels locally. No SVG object ids, chart values in attributes,
 * embedded originals, comments, editor layers or image metadata are copied. */
async function paint(figure: Element) {
  let source = figure.getAttribute("src") ?? "";
  if (figure.localName === "svg") {
    const svg = new XMLSerializer().serializeToString(figure);
    source = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
  }
  if (!/^data:image\/(?:svg\+xml|png|webp|jpeg)(?:;[^,]*)?,/i.test(source)) {
    throw new Error(unsupported);
  }
  const image = new Image();
  image.src = source;
  const canvas = document.createElement("canvas");
  try {
    await image.decode();
    if (!image.naturalWidth || !image.naturalHeight) throw new Error();
    const vector = source.startsWith("data:image/svg");
    const scale = vector ? Math.max(1, 1920 / image.naturalWidth) : 1;
    canvas.width = Math.round(image.naturalWidth * scale);
    canvas.height = Math.round(image.naturalHeight * scale);
    const context = canvas.getContext("2d");
    if (!context) throw new Error();
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    const data = canvas.toDataURL("image/png");
    if (!data.startsWith("data:image/png;base64,")) throw new Error();
    return data;
  } catch {
    throw new Error(imageFailure);
  } finally {
    canvas.width = canvas.height = 0;
  }
}

const allowed = new Set(
  (
    "main header nav article aside section footer h1 h2 h3 h4 h5 h6 a b br em i strong small " +
    "sup sub q time cite blockquote code pre kbd samp span div p figure figcaption img svg " +
    "ol ul li dl dt dd table caption thead tbody tfoot tr th td abbr mark hr address bdi wbr u s"
  ).split(" "),
);
const classes = new Set(
  (
    "report-eyebrow report-meta report-claim report-figure report-note-call report-attachment " +
    "report-article report-paragraph report-example report-quotation report-table glosses gloss-pair " +
    "original claim-reading reading-call reading-label table-scroll attachment-block " +
    "form gloss verbatim translation locator transcription-note figure-number figure-reading comparison-reading comparison-scope comparison-outcome " +
    "comparison-results contrast citation-location judgment-basis basis-number basis-links source-access " +
    "qualification judgment-limit source-position citation-return result-reading source-label plot-origin"
  ).split(" "),
);

function concealed(style: CSSStyleDeclaration) {
  return (
    style.display === "none" ||
    /^(hidden|collapse)$/.test(style.visibility) ||
    style.opacity === "0" ||
    style.contentVisibility === "hidden" ||
    style.fontSize === "0px"
  );
}

// Read rules on a detached sheet. Never run a report or apply its styles to the workbench.
function removeConcealedText(doc: Document) {
  if (doc.querySelector("link[rel~=stylesheet]")) throw new Error(unsupported);
  for (const el of doc.querySelectorAll<HTMLElement>("[style]")) {
    if (!el.closest("svg") && concealed(el.style)) el.remove();
  }
  function check(rules: CSSRuleList) {
    for (const rule of rules) {
      if (rule instanceof CSSStyleRule && concealed(rule.style)) {
        for (const node of doc.querySelectorAll(rule.selectorText)) {
          if (!node.closest("svg")) node.remove();
        }
      } else if (rule instanceof CSSMediaRule && rule.conditionText === "print") {
        continue;
      } else if ("cssRules" in rule) {
        check(rule.cssRules as CSSRuleList);
      }
    }
  }
  for (const style of doc.querySelectorAll("style")) {
    if (style.closest("svg") || style.getAttribute("media") === "print") continue;
    const text = style.textContent ?? "";
    if (text === notesStyle || text === readingStyle || !text) continue;
    try {
      if (/@import\b/i.test(text)) throw new Error();
      const sheet = new CSSStyleSheet();
      sheet.replaceSync(text);
      check(sheet.cssRules);
    } catch {
      throw new Error(unsupported);
    }
  }
}

/** Publish cited methods once. Read only the typed reference lists, never the
 * rest of the folded diagnostics, workspace links, or embedded tables. */
function citeCalculations(doc: Document) {
  const methods = doc.createElement("ol");
  const numbers = new Map<string, { id: string; number: number }>();
  for (const check of doc.querySelectorAll(".result-reading > details.reading-check")) {
    const used = new Set<number>();
    const note = doc.createElement("p");
    note.append("方法依据");
    for (const citation of check.querySelectorAll(
      ":scope > .method-heading + ol > li, :scope > .reading-entry > .method-heading + ol > li",
    )) {
      const url = citation.querySelector(":scope > a")?.getAttribute("href");
      const key = JSON.stringify([url, citation.textContent]);
      let ref = numbers.get(key);
      if (!ref) {
        const number = numbers.size + 1;
        let id = "method-note-" + number;
        while (doc.getElementById(id)) id += "-";
        ref = { id, number };
        numbers.set(key, ref);
        citation.id = ref.id;
        methods.append(citation);
      }
      if (used.has(ref.number)) continue;
      used.add(ref.number);
      const anchor = doc.createElement("a");
      anchor.setAttribute("href", "#" + ref.id);
      anchor.textContent = "[" + ref.number + "]";
      note.append(" ", anchor);
    }
    if (used.size) check.before(note);
  }
  if (numbers.size) {
    const heading = doc.createElement("h2");
    heading.textContent = "计算方法文献";
    doc.body.append(heading, methods);
  }
}

function prune(doc: Document) {
  // A return route is visible only when its fragment is targeted. Keep the
  // local endpoints, not hidden source markup or the original link text.
  const returns = new Map<Element, string>();
  for (const back of doc.querySelectorAll<HTMLAnchorElement>(
    'span.citation-location[id] + a.citation-return[href^="#"]',
  )) {
    returns.set(back.previousElementSibling!, back.getAttribute("href")!.slice(1));
    back.remove();
  }
  doc
    .querySelectorAll(
      "[hidden],[inert],[aria-hidden=true],template,noscript,script,form,textarea,button,input," +
        "[data-workbench-object],[data-cited-judgment],[data-citation-key],[data-evidence-passage],#calculation-sources," +
        ".comparison-reading details,details[id^=report-chart-data-],.chart-data-table",
    )
    .forEach((node) => node.remove());
  removeConcealedText(doc);
  if (doc.querySelector("iframe,object,embed,audio,video,canvas")) throw new Error(unsupported);
  for (const link of doc.querySelectorAll(
    "a[download],a[href^='data:' i],a[href^='#report-chart-data-']",
  )) {
    const parent = link.parentElement;
    if (parent?.matches("p.report-attachment") && link.matches("a[download]")) {
      // Keep the author's visible scope note, never the download label or payload.
      link.replaceWith("（副本未附此文件。请在工作台打开同版报告，点「下载报告」，选择「交付原件」。）");
      continue;
    }
    link.remove();
    if (parent?.matches("p") && !parent.textContent?.trim()) parent.remove();
  }
  for (const note of doc.querySelectorAll("a.report-note-call")) {
    note.textContent = (note.textContent ?? "").replace("附件 ", "注 ");
  }
  // The human-readable source note stays with its citation. Lists of files,
  // embedded tables and technical details do not travel as hidden appendices.
  for (const checks of doc.querySelectorAll("details.figure-checks")) {
    const name = checks.querySelector(":scope > .plot-origin");
    if (name) checks.before(name);
  }
  citeCalculations(doc);
  for (const fold of doc.querySelectorAll("details")) {
    if (fold.matches(".report-fold, #research-sources details, #report-notes details")) {
      fold.querySelector(":scope > summary")?.remove();
      fold.replaceWith(...Array.from(fold.childNodes));
    } else fold.remove();
  }
  for (const [marker, caller] of returns) {
    if (!marker.isConnected || !doc.getElementById(caller)) continue;
    const back = doc.createElement("a");
    back.className = "citation-return";
    back.setAttribute("href", "#" + caller);
    back.textContent = "返回正文";
    marker.after(back);
  }
}

export function publicLink(raw: string) {
  try {
    const link = new URL(raw);
    const host = link.hostname.toLowerCase().replace(/\.$/, "");
    if (
      !["https:", "http:"].includes(link.protocol) ||
      link.username ||
      link.password ||
      link.origin === location.origin ||
      !host.includes(".") ||
      /\.(?:local|localhost|internal|lan|home)$/.test(host) ||
      /^(?:0|10|127|169\.254|192\.168|172\.(?:1[6-9]|2\d|3[01])|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\./.test(host) ||
      /^\/api\//i.test(decodeURIComponent(link.pathname)) ||
      /(?:^|[?&])(?:token|auth|key|access_token|signature|x-amz-signature)=/i.test(link.search) ||
      /(?:^|[#&])(?:study|report|basis)=/i.test(link.hash)
    )
      return;
    return link.href;
  } catch {
    return;
  }
}

const printed = [
  readingStyle,
  notesStyle,
  "img{display:block;max-width:100%;height:auto;margin:1rem auto}table{border-collapse:collapse;max-width:100%}" +
    "td,th{padding:.4rem .6rem;border-bottom:1px solid #ddd}pre{white-space:pre-wrap;overflow-wrap:anywhere}" +
    ".plot-origin{font-size:.86rem;color:#53625f}.reading-imprint{font-size:.86rem;color:#53625f;border-top:1px solid #e1dfd5;padding:1.5rem 0}",
  printStyle,
].join("\n");

/** Start from an empty document. Only reading text, permitted structure,
 * working references, and rendered images may cross this boundary. */
export async function readingCopy(html: string, date: string, render = paint) {
  const doc = new DOMParser().parseFromString(html, "text/html");
  prune(doc);
  const output = document.implementation.createHTMLDocument(doc.title);
  output.documentElement.lang = "zh-CN";
  const charset = output.createElement("meta");
  charset.setAttribute("charset", "utf-8");
  const policy = output.createElement("meta");
  policy.httpEquiv = "Content-Security-Policy";
  policy.content =
    "default-src 'none'; img-src data:; font-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'";
  const style = output.createElement("style");
  style.textContent = printed;
  output.head.prepend(charset, policy);
  output.head.append(style);
  const ids = new Map<string, string>();
  for (const a of doc.body.querySelectorAll("a[href^='#']")) {
    const key = a.getAttribute("href")!.slice(1);
    if (key && doc.getElementById(key) && !ids.has(key)) {
      ids.set(key, key === "report-notes" ? key : "passage-" + (ids.size + 1));
    }
  }
  for (const figure of doc.querySelectorAll("figure[aria-describedby]")) {
    const key = figure.getAttribute("aria-describedby")!;
    if (doc.getElementById(key)?.matches(".figure-reading") && !ids.has(key)) {
      ids.set(key, "passage-" + (ids.size + 1));
    }
  }
  const images: { source: Element; result: HTMLImageElement }[] = [];
  function copy(original: Node, parent: Element) {
    if (original.nodeType === Node.TEXT_NODE) {
      parent.append(original.textContent ?? "");
      return;
    }
    if (!(original instanceof Element)) return;
    const kind = original.localName;
    if (
      ["script", "style", "template", "noscript", "source", "track", "metadata", "title"].includes(
        kind,
      )
    )
      return;
    if (!allowed.has(kind)) throw new Error(unsupported);
    const element = output.createElement(kind === "svg" ? "img" : kind);
    if (original.getAttribute("dir") === "auto") element.setAttribute("dir", "auto");
    const id = ids.get(original.id);
    if (id && !output.getElementById(id)) element.id = id;
    for (const item of original.classList) if (classes.has(item)) element.classList.add(item);
    if (kind === "nav") element.setAttribute("aria-label", "报告目录");
    if (kind === "figure") {
      const key = ids.get(original.getAttribute("aria-describedby") ?? "");
      if (key) element.setAttribute("aria-describedby", key);
    }
    const scope = original.getAttribute("scope");
    if (kind === "th" && (scope === "row" || scope === "col")) element.setAttribute("scope", scope);
    if (kind === "a") {
      const raw = original.getAttribute("href") ?? "";
      const target = raw.startsWith("#") && ids.get(raw.slice(1));
      const url = target ? "#" + target : publicLink(raw);
      if (url) {
        element.setAttribute("href", url);
        if (!target) element.setAttribute("rel", "noreferrer");
      } else if (original.closest("nav") || raw.startsWith("#comparison-source-")) return;
    }
    if (kind === "img" || kind === "svg") {
      element.setAttribute(
        "alt",
        original.getAttribute("alt") || original.querySelector("title")?.textContent || "报告插图",
      );
      images.push({ source: original, result: element as HTMLImageElement });
    } else {
      if (kind === "th" || kind === "td") {
        for (const name of ["colspan", "rowspan"]) {
          const value = original.getAttribute(name);
          if (value && /^\d+$/.test(value)) element.setAttribute(name, value);
        }
      }
      for (const child of original.childNodes) copy(child, element);
    }
    if (kind === "a" && !element.hasAttribute("href"))
      parent.append(...Array.from(element.childNodes));
    else parent.append(element);
  }
  for (const node of doc.body.childNodes) copy(node, output.body);
  for (const item of images) {
    const data = await render(item.source);
    if (!/^data:image\/png;base64,[A-Za-z0-9+/]+=*$/.test(data)) throw new Error(imageFailure);
    item.result.src = data;
  }
  if (!output.body.textContent?.trim() && !images.length) throw new Error(unsupported);
  const stamp = output.createElement("footer");
  stamp.className = "reading-imprint";
  stamp.textContent =
    "Grammosaic　阅读副本　" + date + " 交付。本文仅含当时的图文与引文，未附可下载的数据文件。";
  output.body.append(stamp);
  const result = "<!doctype html>" + output.documentElement.outerHTML;
  const verified = new DOMParser().parseFromString(result, "text/html");
  if (
    verified.querySelector(
      "iframe,script,svg,object,details,template,[hidden],[download],[srcdoc],.chart-data-table",
    ) ||
    verified.images.length !== images.length ||
    !verified.body.textContent?.trim()
  )
    throw new Error(unsupported);
  for (const a of verified.querySelectorAll("a[href]")) {
    const href = a.getAttribute("href")!;
    if (href.startsWith("#") ? !verified.getElementById(href.slice(1)) : !publicLink(href))
      throw new Error(unsupported);
  }
  return result;
}
