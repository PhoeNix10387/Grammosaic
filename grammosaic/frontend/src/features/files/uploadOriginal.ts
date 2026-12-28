import { filesApi, type UploadPurpose } from "../../shared/api/files";

export const acceptedUploads = ".csv,.tsv,.tab,.xlsx,.json,.txt,.md,.pdf,.docx,.png,.jpg,.jpeg,.zip";

export function uploadProblem(file: File) {
  if (file.size > 50 * 1024 ** 2) return "文件超过 50 MiB，请选择较小的文件。";
  if (!acceptedUploads.split(",").some((ext) => file.name.toLowerCase().endsWith(ext)))
    return "支持 CSV、TSV、XLSX、JSON、TXT、MD、PDF、DOCX、PNG、JPEG 和 ZIP 文件。";
}

export function uploadPurpose(file: File): UploadPurpose {
  return /\.zip$/i.test(file.name)
    ? "auto"
    : /\.(pdf|docx|png|jpe?g)$/i.test(file.name)
      ? "literature"
      : "data";
}

export async function uploadOriginal(
  research: string,
  file: File,
  purpose: UploadPurpose,
  operation: string,
) {
  if (/\.zip$/i.test(file.name)) {
    const archive = await filesApi.uploadArchive(research, file, purpose, operation);
    return { files: archive.files, archive };
  }
  return {
    files: [
      await filesApi.upload(research, file, purpose === "auto" ? "data" : purpose, operation),
    ],
  };
}
