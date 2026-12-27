import type { components } from "./api/generated";
import type { LiteratureMaterial } from "./api/workspace";

type Reading = NonNullable<LiteratureMaterial["readings"]>[number];
export type LibraryAccess = {
  file_available?: boolean;
  readable?: boolean;
  keyword_searchable?: boolean;
  semantic_searchable?: boolean;
  doi_conflict?: boolean;
};
export type LibraryTarget = {
  document_id: string;
  release: string;
  identity?: string;
  page?: number;
  offset?: number;
};

/** File access, installed transcription and the saved reading are independent. */
export function libraryAccess(edition: LibraryAccess, reading?: Reading) {
  const received = reading?.received;
  const flag = (key: keyof LibraryAccess) =>
    typeof received?.[key] === "boolean" ? received[key] : edition[key];
  return {
    file_available: flag("file_available"),
    readable: flag("readable"),
    keyword_searchable: flag("keyword_searchable"),
    semantic_searchable: flag("semantic_searchable"),
    doi_conflict: flag("doi_conflict"),
  };
}

function libraryAccessLabel(access: LibraryAccess) {
  const { file_available, readable, keyword_searchable, semantic_searchable } = access;
  if (file_available === false && readable === false) return "仅书目";
  const search = [
    keyword_searchable && "关键词",
    semantic_searchable && "语义",
  ].filter(Boolean);
  return [
    file_available == null ? "" : file_available ? "原件可用" : "暂无原件",
    readable == null ? "" : readable ? "转录可读" : "暂无转录",
    search.length
      ? "支持" + search.join("和") + "检索"
      : keyword_searchable === false && semantic_searchable === false && "暂不支持正文检索",
  ].filter(Boolean).join("，");
}

const libraryBodyScopes = new Set([
  "located_quotation", "selected_source_units", "selected_source_unit",
  "selected_search_passage", "published_source_text", "located_source_text",
]);

export function hasLibraryText(entry: Reading) {
  return entry.origin === "library" && libraryBodyScopes.has(entry.scope);
}

export function libraryReadingLabel(scope?: string | null, location?: Reading["location"]) {
  switch (scope) {
    case "catalogue":
      return "仅收藏书目";
    case "citation_only":
    case "title_only":
      if (location?.navigation === "work") return "整书入口，未读正文";
      if (location?.navigation === "chapter") return "章节入口，未读正文";
      return "仅定位，未读正文";
    case "located_quotation":
      return "已读原文短引";
    default:
      return scope && libraryBodyScopes.has(scope) ? "已读片段" : "阅读范围未标明";
  }
}

type Edition = Pick<LiteratureMaterial, "document_id" | "release"> & LibraryAccess;

export function libraryTarget(
  { document_id, release }: Edition,
  location?: Reading["location"],
): LibraryTarget | undefined {
  if (!document_id || !release) return;
  // A whole-work search can carry the first chapter as an opening address.
  if (location?.navigation === "work") return { document_id, release };
  const id = location?.id ?? location?.unit_id;
  const offset = location?.offset;
  const page = location?.page ?? location?.page_start ??
    (Array.isArray(location?.pages) && location.pages[0]);
  return {
    document_id,
    release,
    ...(typeof id === "string" && id && { identity: id }),
    ...(!id && typeof offset === "number" && Number.isInteger(offset) && offset > 0 && { offset }),
    ...(!location?.chapter && typeof page === "number" && page > 0 && { page }),
  };
}

export function libraryFileUrl(research: string, { document_id, release, page }: LibraryTarget) {
  const path = `/api/researches/${encodeURIComponent(research)}/sources/${encodeURIComponent(document_id)}`;
  return `${path}/file?release=${encodeURIComponent(release)}${page ? "#page=" + page : ""}`;
}

/** A retained catalogue receipt may predate the original-file capability flag. */
export function libraryLinks(research: string | undefined, edition: Edition, reading?: Reading) {
  const target = libraryTarget(edition, reading?.location);
  const access = libraryAccess(edition, reading);
  const original = target && research && access.file_available !== false &&
    (access.file_available || !access.readable) && libraryFileUrl(research, target);
  return {
    summary: access.readable
      ? access.file_available ? "原件和转录均可读" : "转录可读"
      : access.file_available ? "可打开原件，暂无转录"
        : edition.document_id ? "暂无转录" : "仅书目",
    availability: !edition.document_id && !access.readable ? "仅书目" : libraryAccessLabel(access),
    original,
    fileLabel: access.file_available ? "打开原件" : "核对原件",
    text: access.readable ? target : undefined,
    conflict: access.doi_conflict,
  };
}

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
