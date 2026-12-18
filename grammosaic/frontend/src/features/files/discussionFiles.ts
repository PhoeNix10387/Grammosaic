import type { ResearchObjectReference } from "../../shared/api/workspace";
import type { ResearchFile } from "../../shared/api/files";

export type UploadReference = Extract<ResearchObjectReference, { kind: "upload" }>;
export type DraftAddition = { references: UploadReference[]; text?: string };

export function fileReference(file: ResearchFile, sheet?: string): UploadReference {
  return { kind: "upload", file_id: file.id, sha256: file.sha256, ...(sheet && { sheet }) };
}

export function fileTitle(file: ResearchFile, files: ResearchFile[], sheet?: string | null) {
  const label = file.archive ? file.archive.path : file.filename;
  const copies = files.filter((f) => f.filename === file.filename);
  const position = copies.findIndex((f) => f.id === file.id);
  return [label, copies.length > 1 && position >= 0 ? `第 ${position + 1} 份` : "", sheet]
    .filter(Boolean)
    .join("　");
}

export function selectedFile(ref: UploadReference, files: ResearchFile[]) {
  return files.find((item) => item.id === ref.file_id && item.sha256 === ref.sha256);
}
