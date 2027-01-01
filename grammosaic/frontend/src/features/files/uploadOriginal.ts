import { filesApi, type UploadPurpose } from "../../shared/api/files";

const archiveTypes = [".zip", ".tar", ".tar.gz", ".tgz"];
export const acceptedUploads =
  ".csv,.tsv,.tab,.xlsx,.json,.txt,.md,.pdf,.docx,.png,.jpg,.jpeg," + archiveTypes.join(",");

export function archiveType(name: string) {
  return archiveTypes.find((ext) => name.toLowerCase().endsWith(ext))?.slice(1).toUpperCase();
}

export function uploadProblem(file: File) {
  if (file.size > 50 * 1024 ** 2) return "文件超过 50 MiB，请选择较小的文件。";
  if (!acceptedUploads.split(",").some((ext) => file.name.toLowerCase().endsWith(ext)))
    return "支持 CSV、TSV、XLSX、JSON、TXT、MD、PDF、DOCX、PNG、JPEG、ZIP、TAR、TAR.GZ 和 TGZ 文件。";
}

export function uploadPurpose(file: File): UploadPurpose {
  return archiveType(file.name)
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
  if (archiveType(file.name)) {
    const archive = await filesApi.uploadArchive(research, file, purpose, operation);
    return { files: archive.files, archive };
  }
  return {
    files: [
      await filesApi.upload(research, file, purpose === "auto" ? "data" : purpose, operation),
    ],
  };
}
