import { request } from "./client";
import { readTablePage, projectColumns, type ProjectTable, type ReadTablePage } from "./code";

import type { components } from "./generated";

export type ResearchFile = components["schemas"]["ResearchFile"];
export type FilePreview = components["schemas"]["FileContent"];
export type PdfPassage = {
  passage_id: string;
  page: number;
  visual_gap?: boolean;
  page_label?: string | null;
  text: string;
};
export type PreparedPdf = {
  status: "queued" | "ready" | "no_text" | "failed";
  metadata?: {
    status:
      | "pending"
      | "matched"
      | "local"
      | "not_found"
      | "unavailable"
      | "failed";
    fields?: {
      title?: string;
      authors?: string[];
      year?: number;
      doi?: string;
    };
  };
  page_count?: number;
  missing_pages?: number[];
  pages?: { page: number; label?: string | null; visual_gap?: boolean }[];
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

/** Allow only the current study's original-file routes, without fetching the upload. */
export function isStudyUploadLink(href: string, research?: string) {
  if (!research) return false;
  const prefix = "/api" + base(research) + "/";
  return href.startsWith(prefix) &&
    /^[\w-]+\/(?:download(?:#(?:download|row=[1-9][0-9]*))?|original(?:#page=[1-9][0-9]*)?)$/.test(href.slice(prefix.length));
}

/** The study manifest, not a link caption, identifies the original. */
export function uploadedTable(href: string, research?: string, files?: ResearchFile[]) {
  if (!files?.length || !isStudyUploadLink(href, research)) return;
  const match = /\/([\w-]+)\/download(?:#row=(\d+))?$/.exec(href);
  if (!match) return;
  const reading = files.find(file => file.id === match[1]);
  if (!reading || reading.media_type === "text/plain") return;
  if (!/\.(csv|tsv|tab)$/i.test(reading.filename)) return;
  const row = match[2] ? Number(match[2]) : undefined;
  if (row !== undefined && (!Number.isSafeInteger(row) || row < 2)) return;
  return { reading, row };
}

export type ArchiveImport = components["schemas"]["ArchiveImport"];
export type UploadPurpose = ResearchFile["purpose"] | "auto";
const send = <T>(
  endpoint: string,
  file: File,
  purpose: UploadPurpose,
  operation: string,
) =>
  request<T>(
    `${endpoint}?${new URLSearchParams({ filename: file.name, purpose, operation_id: operation })}`,
    {
      method: "POST",
      body: file,
      headers: { "Content-Type": "application/octet-stream" },
      signal: AbortSignal.timeout(120000),
    },
  );

export const filesApi = {
  table: (research: string, file: string, query: ReadTablePage, signal?: AbortSignal) =>
    readTablePage(`${base(research)}/${encodeURIComponent(file)}/table`, query, signal),
  columns: (research: string, file: string, query: ProjectTable, signal?: AbortSignal) =>
    projectColumns(`${base(research)}/${encodeURIComponent(file)}/columns`, query, signal),
  upload: (
    research: string,
    file: File,
    purpose: ResearchFile["purpose"],
    operation: string,
  ) => send<ResearchFile>(base(research), file, purpose, operation),
  uploadArchive: (
    research: string,
    file: File,
    purpose: UploadPurpose,
    operation: string,
  ) =>
    send<ArchiveImport>(base(research) + "/archive", file, purpose, operation),
  skipped: (research: string, archive: string, signal: AbortSignal) =>
    request<ArchiveImport["skipped"]>(
      `${base(research)}/archive/skipped?${new URLSearchParams({ archive_id: archive })}`,
      { signal },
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
  sameValues: (research: string, file: string, row: number, column: number, offset: number, signal: AbortSignal) =>
    request<FilePreview>(
      `${base(research)}/${encodeURIComponent(file)}/content?match_row=${row}&match_column=${column}&offset=${offset}&limit=10`,
      { signal },
    ),
  original: (research: string, file: string, page?: number) =>
    `/api${base(research)}/${encodeURIComponent(file)}/original${page ? `#page=${page}` : ""}`,
  prepared: (research: string, file: string, selector: PreparedSelector) =>
    request<PreparedPdf>(
      `${base(research)}/${encodeURIComponent(file)}/prepared?${new URLSearchParams(selector)}`,
    ),
};
