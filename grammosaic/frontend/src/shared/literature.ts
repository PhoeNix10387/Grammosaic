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
    case "page_read": return "已读取网页";
    case "title_only": return "仅取得网页标题";
    case "search_snippet": return "已读取搜索摘要";
    default: return "网页引文";
  }
}
