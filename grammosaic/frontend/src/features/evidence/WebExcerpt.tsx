import { useId, useLayoutEffect, useRef, useState } from "react";
import { request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { readingUrl } from "../../shared/literature";
import { ReferencedPage } from "../sources/PageImageButton";
import "./web-reading.css";

type Trace = components["schemas"]["EvidenceTrace"];

type Excerpt = {
  collection?: boolean;
  first_heading?: number;
  format?: string;
  scope?: string;
  more_on_page?: boolean;
  url: string;
  before?: string;
  after?: string;
  location: {
    page?: number;
    visual_gap?: boolean;
    section_path?: string[];
    line_start?: number;
    line_end?: number;
    passage_index?: number;
  };
};

function locate(text: string, query: string, ignoreSpaces: boolean) {
  if (!query) return [text];
  // PDF extraction can split one example label across glyphs. Map hits
  // back to their original UTF-16 offsets, including spaces and accents.
  const offsets: number[] = [];
  const compact = (value: string) => value.replace(/\s/g, "");
  if (ignoreSpaces) {
    for (let i = 0; i < text.length; i++)
      if (!/\s/.test(text[i])) offsets.push(i);
  }
  const literal = ignoreSpaces ? compact(query) : query;
  const find = new RegExp(literal.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "giu");
  const parts: string[] = [];
  let position = 0;
  for (const hit of (ignoreSpaces ? compact(text) : text).matchAll(find)) {
    const left = hit.index;
    const right = left + hit[0].length;
    const start = ignoreSpaces ? offsets[left] : left;
    const end = ignoreSpaces ? offsets[right - 1] + 1 : right;
    parts.push(text.slice(position, start), text.slice(start, end));
    position = end;
  }
  return [...parts, text.slice(position)];
}

export function WebExcerpt({
  original,
  target,
  research,
}: {
  original: Record<string, unknown>;
  target: Trace["target"];
  research: string;
}) {
  const saved = original.web_excerpt as Excerpt;
  const [expanded, setExpanded] = useState(false);
  const address = JSON.stringify(target);
  const page = useObjectRead(
    expanded ? research + address : null,
    (signal) =>
      request<Trace>(
        `/researches/${research}/evidence/trace?include_page=true`,
        {
          method: "POST",
          readOnly: true,
          signal,
          body: address,
        },
      ),
    undefined,
    { reuseCompleted: true },
  );
  const longer = page.value?.original?.web_excerpt as Excerpt | undefined;
  const image = page.value?.original?.page_image ?? original.page_image;
  const { url, location, after } = longer ?? saved;
  const id = useId();
  const wording = useRef<HTMLDivElement>(null);
  // Open at the first heading while keeping site navigation above it searchable.
  const blocks = saved.collection && Array.isArray(original.value)
    ? original.value.map((block: string) => block.replace(/\r?\n$/, ""))
    : null;
  const start = saved.first_heading ?? 0;
  const before = blocks ? blocks.slice(0, start).join("\n") : (longer ?? saved).before;
  const text = blocks ? blocks.slice(start).join("\n\n") : String(original.text ?? "");
  const external = readingUrl({ origin: "web", url, location });
  const [term, setTerm] = useState("");
  const query = term.trim();
  const matches = (ignoreSpaces: boolean) =>
    [before ?? "", text, after ?? ""].map((part, index) =>
      longer || blocks || index === 1 ? locate(part, query, ignoreSpaces) : [part],
    );
  const exact = matches(false);
  const fallback = location.page && query && exact.every((v) => v.length === 1);
  const parts = fallback ? matches(true) : exact;
  const hits = parts.reduce((n, chunks) => n + (chunks.length - 1) / 2, 0);
  const render = (index: number) =>
    parts[index].map((part, i) => (i % 2 ? <mark key={i}>{part}</mark> : part));
  useLayoutEffect(() => {
    const area = wording.current;
    if (!area) return;
    const match = query ? area.querySelector("mark") : null;
    if (saved.collection) {
      const focus = match ?? area.querySelector("article");
      if (focus) {
        const rect = focus.getBoundingClientRect();
        area.scrollTop += rect.top - area.getBoundingClientRect().top -
          (match ? Math.max(0, (area.clientHeight - rect.height) / 2) : 0);
      }
      return;
    }
    if (!longer) {
      area.scrollTop = 0;
      match?.scrollIntoView?.({ block: "nearest" });
      return;
    }
    const focus = match ?? area.querySelector("blockquote");
    if (!focus) return;
    const rect = focus.getBoundingClientRect();
    area.scrollTop +=
      rect.top -
      area.getBoundingClientRect().top -
      Math.max(0, (area.clientHeight - rect.height) / 2);
  }, [query, longer, saved.collection]);
  const searchLabel = saved.collection ? "在已保存的文字中查找"
    : longer ? "在本页文字中查找" : "在这段原文中查找";
  const position = [
    saved.scope === "abstract_only" && "保存的摘要",
    location.section_path?.at(-1),
    location.page && "文件第 " + location.page + " 页",
    location.line_start &&
      "第 " +
        location.line_start +
        (location.line_end && location.line_end !== location.line_start
          ? "–" + location.line_end
          : "") +
        " 行",
    !location.page &&
      !location.line_start &&
      location.passage_index != null &&
      "保存的第 " + (location.passage_index + 1) + " 段",
  ]
    .filter(Boolean)
    .join("　");
  return (
    <section className="web-excerpt" aria-label="保存的原文">
      <div className="web-search-head">
        <header>
          <strong>{position || "保存的原文"}</strong>
          {saved.more_on_page && (
            <button
              type="button"
              aria-controls={id}
              aria-expanded={expanded}
              onClick={() => {
                setExpanded(!expanded);
                setTerm("");
              }}
            >
              {expanded ? "只看摘录" : "展开本页"}
            </button>
          )}
          {image != null && <ReferencedPage inline research={research} image={image} />}
          {external && (
            <a href={external} target="_blank" rel="noopener noreferrer">
              {location.page && !image ? "查看原页" : "打开原网站"} ↗
            </a>
          )}
        </header>
        {location.visual_gap && (
          <small className="pdf-layout-note">
            本页有部分内容未转成文字。核对图表或例句时，请查看原页。
          </small>
        )}
        {expanded && <ReadFeedback {...page} label="整页文字" />}
        {(longer || text.length > 240) && (
          <label>
            <input
              type="search"
              value={term}
              placeholder={searchLabel}
              aria-label={searchLabel}
              onChange={(event) => setTerm(event.currentTarget.value)}
            />
            {query && (
              <small role="status">
                {fallback && hits > 0 ? "忽略空白后 " : ""}
                {hits} 处
              </small>
            )}
          </label>
        )}
      </div>
      <div
        id={id}
        ref={wording}
        className="web-wording"
        data-page={longer || saved.collection ? "full" : undefined}
      >
        {before && <p>{render(0)}</p>}
        {saved.collection ? <article lang="und">{render(1)}</article> : <blockquote>{render(1)}</blockquote>}
        {after && <p>{render(2)}</p>}
      </div>
      <small>
        {!saved.collection && "高亮区域来自保存时的原文。"}
        {!saved.collection && (before || after) && "灰色文字为相邻上下文。"}
        {!location.visual_gap && (location.page || saved.format === "pdf"
          ? "文字取自 PDF，字形和排版请对照原页。"
          : "原网站无法访问时仍可在这里阅读。")}
      </small>
    </section>
  );
}
