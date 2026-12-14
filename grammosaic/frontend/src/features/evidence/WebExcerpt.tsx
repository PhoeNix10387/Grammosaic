import { useEffect, useRef, useState } from "react";
import { readingUrl } from "../../shared/literature";
import "./web-reading.css";

type Excerpt = {
  url: string;
  before?: string;
  after?: string;
  location: {
    page?: number;
    section_path?: string[];
    line_start?: number;
    line_end?: number;
    passage_index?: number;
  };
};

export function WebExcerpt({
  original,
}: {
  original: Record<string, unknown>;
}) {
  const { url, location, before, after } = original.web_excerpt as Excerpt;
  const text = String(original.text);
  const external = readingUrl({ origin: "web", url, location });
  const [term, setTerm] = useState("");
  const first = useRef<HTMLElement>(null);
  const escaped = term.trim().replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const chunks = escaped
    ? text.split(new RegExp("(" + escaped + ")", "iu"))
    : [text];
  useEffect(() => {
    if (escaped) first.current?.scrollIntoView?.({ block: "center" });
  }, [escaped]);
  const position = [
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
          {external && (
            <a href={external} target="_blank" rel="noopener noreferrer">
              打开原网站 ↗
            </a>
          )}
        </header>
        {text.length > 240 && (
          <label>
            <input
              type="search"
              value={term}
              placeholder="在这段原文中查找"
              aria-label="在这段原文中查找"
              onChange={(event) => setTerm(event.currentTarget.value)}
            />
            {escaped && (
              <small role="status">{(chunks.length - 1) / 2} 处</small>
            )}
          </label>
        )}
      </div>
      <div className="web-wording">
        {before && <p>{before}</p>}
        <blockquote>
          {chunks.map((part, i) =>
            i % 2 ? (
              <mark key={i} ref={i === 1 ? first : undefined}>
                {part}
              </mark>
            ) : (
              part
            ),
          )}
        </blockquote>
        {after && <p>{after}</p>}
      </div>
      <small>
        高亮区域来自保存时的原文。
        {(before || after) && "灰色文字为相邻上下文。"}
        原网站无法访问时仍可在这里阅读。
      </small>
    </section>
  );
}
