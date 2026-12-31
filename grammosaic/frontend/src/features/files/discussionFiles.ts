import type { ResearchObjectReference } from "../../shared/api/workspace";
import type { ResearchFile } from "../../shared/api/files";

export type UploadReference = Extract<ResearchObjectReference, { kind: "upload" }>;
export type DraftAddition = { references: UploadReference[] };

export function uploadLocation(source: UploadReference) {
  return {
    kind: "upload" as const, id: source.file_id, version: source.sha256,
    row_indices: source.row_indices, column: source.column,
  };
}

export function fileReference(file: ResearchFile, sheet?: string): UploadReference {
  return { kind: "upload", file_id: file.id, sha256: file.sha256, ...(sheet && { sheet }) };
}

export function fileTitle(file: ResearchFile, files: ResearchFile[], ref?: UploadReference) {
  const label = file.archive ? file.archive.path : file.filename;
  const copies = files.filter((f) => f.filename === file.filename);
  const position = copies.findIndex((f) => f.id === file.id);
  const rows = ref?.row_indices;
  const range = rows?.length === 1 ? `第 ${rows[0] + 2} 行` : rows?.length ? `所选 ${rows.length} 行` : "";
  return [label, copies.length > 1 && position >= 0 ? `第 ${position + 1} 份` : "", ref?.sheet, range, ref?.column]
    .filter(Boolean)
    .join("　");
}

export function selectedFile(ref: UploadReference, files: ResearchFile[]) {
  return files.find((item) => item.id === ref.file_id && item.sha256 === ref.sha256);
}
