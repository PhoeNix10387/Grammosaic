import { request } from "./client";

import type { components } from "./generated";

export type ResearchFile = components["schemas"]["ResearchFile"];
export type FilePreview = components["schemas"]["FileContent"];
export type PdfPassage = {
  passage_id: string;
  page: number;
  page_label?: string | null;
  text: string;
};
export type PreparedPdf = {
  status: "queued" | "ready" | "no_text" | "failed";
  metadata?: {
    status: "pending" | "matched" | "local" | "not_found" | "unavailable" | "failed";
    fields?: { title?: string; authors?: string[]; year?: number; doi?: string };
  };
  page_count?: number;
  missing_pages?: number[];
  bookmarks?: { level: number; title: string; page: number | null }[];
  items?: PdfPassage[];
  passage?: PdfPassage;
  total?: number;
};
type PreparedSelector =
  | { view: "status" | "contents" }
  | { view: "search"; query: string; offset: string; limit: string }
  | { view: "passage"; passage_id: string };
const base = (research: string) =>
  `/researches/${encodeURIComponent(research)}/files`;
export const filesApi = {
  upload: (
    research: string,
    file: File,
    purpose: ResearchFile["purpose"],
    operation: string,
  ) =>
    request<ResearchFile>(
      `${base(research)}?${new URLSearchParams({ filename: file.name, purpose, operation_id: operation })}`,
      {
        method: "POST",
        body: file,
        headers: { "Content-Type": "application/octet-stream" },
        signal: AbortSignal.timeout(120000),
      },
    ),
  preview: (
    research: string,
    file: string,
    offset = 0,
    page = 1,
    sheet?: string,
  ) =>
    request<FilePreview>(
      `${base(research)}/${encodeURIComponent(file)}/content?offset=${offset}&limit=30&page=${page}${sheet ? `&sheet=${encodeURIComponent(sheet)}` : ""}`,
    ),
  download: (research: string, file: string) =>
    `/api${base(research)}/${encodeURIComponent(file)}/download`,
  original: (research: string, file: string, page?: number) =>
    `/api${base(research)}/${encodeURIComponent(file)}/original${page ? `#page=${page}` : ""}`,
  prepared: (research: string, file: string, selector: PreparedSelector) =>
    request<PreparedPdf>(
      `${base(research)}/${encodeURIComponent(file)}/prepared?${new URLSearchParams(selector)}`,
    ),
};
