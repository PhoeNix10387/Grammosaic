import { useRef, useState } from "react";
import { ApiError, request } from "../../shared/api/client";
import "./csv-source-download.css";

type TableFile = { name: string; url: string };

// Only change the endpoint. A directory named "files" may occur again in the
// artifact path, and decoding/rebuilding it could change the selected file.
export function csvExportPath({ name, url }: TableFile) {
  if (!name.toLowerCase().endsWith(".csv")) return;
  const match = /^\/api(\/researches\/[^/?#]+\/code-runs\/[^/?#]+)\/files\/([^?#]+)$/.exec(url);
  if (match && match[2].toLowerCase().endsWith(".csv")) return match[1] + "/export/" + match[2];
}

async function saveArchive(path: string, name: string) {
  const blob = await request(path, { headers: { Accept: "application/zip" } }, (response) => {
    if (
      response.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase() !== "application/zip"
    )
      throw new Error("无法确认压缩包的格式，请重新下载。");
    return response.blob();
  });
  saveCsvDownload(blob, name);
}

export function saveCsvDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  try {
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.click();
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

export function ArchiveDownload({ path, name, label, title, conflict }: {
  path: string; name: string; label: string; title: string; conflict?: string;
}) {
  const active = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function download() {
    if (active.current) return;
    active.current = true;
    setBusy(true);
    setError("");
    try {
      await saveArchive(path, name);
    } catch (cause) {
      setError(
        cause instanceof ApiError && cause.status === 409 && conflict
          ? conflict
          : cause instanceof Error
            ? cause.message
            : "无法下载压缩包，请重试。",
      );
    } finally {
      active.current = false;
      setBusy(false);
    }
  }
  return (
    <>
      <button
        type="button"
        className="text-button csv-source-download"
        title={title}
        aria-busy={busy}
        disabled={busy}
        onClick={() => void download()}
      >
        <span aria-hidden={busy}>{label}</span>
        {busy && <span>正在打包…</span>}
      </button>
      {error && (
        <span className="csv-source-error" role="alert">
          {error}
        </span>
      )}
    </>
  );
}

export function CsvSourceDownload({
  file,
  label = "连同来源下载",
}: {
  file: TableFile;
  label?: string;
}) {
  const path = csvExportPath(file);
  return path ? (
    <ArchiveDownload
      key={path} path={path} label={label}
      name={file.name.split("/").at(-1)!.slice(0, -4) + "-含来源.zip"}
      title="下载完整 CSV、来源清单和版本信息（ZIP）。勾选和筛选不改变下载范围。"
      conflict="原表或来源文件与保存时不一致，未生成来源包。"
    />
  ) : null;
}
