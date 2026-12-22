import type { components } from "./api/generated";
import type { LiteratureMaterial } from "./api/workspace";
/** Display the names provided by the catalogue, including CSL-style authors. */
export function literatureAuthors(authors: unknown[]) {
  return authors
    .map((author) => {
      if (typeof author === "string") return author;
      if (!author || typeof author !== "object") return "";
      const value = author as Record<string, unknown>;
      if (typeof value.literal === "string") return value.literal;
      if (typeof value.name === "string") return value.name;
      return [value.given, value.family]
        .filter((part) => typeof part === "string")
        .join(" ");
    })
    .filter(Boolean)
    .join("; ");
}

export function webReadingLabel(scope?: string | null): string {
  switch (scope) {
    case "page_read":
      return "已读取网页";
    case "abstract_only":
      return "仅核读摘要";
    case "title_only":
      return "仅取得网页标题";
    case "search_snippet":
      return "已读取搜索摘要";
    case "citation_only":
      return "仅有链接，未保存正文";
    case "returned_page_text":
      return "已保存网页正文";
    default:
      return "网页引文";
  }
}

export function readingUrl(
  reading: Pick<
    NonNullable<LiteratureMaterial["readings"]>[number],
    "url" | "origin" | "location"
  >,
) {
  const url = reading.url ?? "";
  if (reading.origin === "web") {
    try {
      const target = new URL(url);
      if (
        !["https:", "http:"].includes(target.protocol) ||
        target.username ||
        target.password
      )
        return;
      const page = reading.location?.page ?? reading.location?.page_start;
      if (
        typeof page === "number" &&
        page > 0 &&
        (!target.hash || /^#page=\d+$/.test(target.hash))
      )
        target.hash = "page=" + page;
      return target.href;
    } catch {
      return;
    }
  }
  if (reading.origin !== "upload") return;
  const match = url.match(
    /^(\/api\/researches\/[\w-]+\/files\/[\w-]+)\/(original|download)(?:#page=\d+)?$/,
  );
  if (!match) return;
  const page = reading.location?.page_start;
  return typeof page === "number" && page > 0
    ? match[1] + "/original#page=" + page
    : url;
}

type Source = components["schemas"]["SourceReference"];

export function sourceLocation(source: Source) {
  if (source.chapter) {
    const heading = /^\d+$/.test(String(source.chapter.id)) ? `第 ${source.chapter.id} 章` : "原文";
    return [heading, source.section?.replace(/^\*\*(.+)\*\*$/, "$1")].filter(Boolean).join("　");
  }
  return source.page ? `第 ${source.page} 页` : "原文位置";
}

export function sourceLabel(source: Source) {
  return [
    String(source.chapter?.title || source.title || source.work_id),
    source.chapter ? sourceLocation(source) : source.page ? `p. ${source.page}` : null,
  ].filter(Boolean).join(" ");
}
