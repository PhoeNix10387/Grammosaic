import { useRef, useState } from "react";
import { filesApi, type ResearchFile } from "../../shared/api/files";
import { operationId } from "../../shared/api/client";
import type { Study } from "../../shared/study";
import { Icon } from "../../shared/Icon";
import "./FileShelf.css";

export const fileSize = (size: number) =>
  size < 1024
    ? `${size} B`
    : size < 1024 ** 2
      ? `${(size / 1024).toFixed(1)} KB`
      : `${(size / 1024 ** 2).toFixed(1)} MB`;
const accepted = ".csv,.tsv,.xlsx,.json,.txt,.md,.pdf,.docx";
export function FileUpload({
  study,
  disabled = false,
  onUploaded,
}: {
  study: Study;
  disabled?: boolean;
  onUploaded?: (file: ResearchFile) => void;
}) {
  const chooser = useRef<HTMLInputElement>(null);
  const [pending, setPending] = useState<{
    file: File;
    operation: string;
  } | null>(null);
  const [purpose, setPurpose] = useState<ResearchFile["purpose"]>("data");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const upload = async () => {
    if (!pending || busy || disabled) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await study.flush();
      const saved = await filesApi.upload(
        study.server.id,
        pending.file,
        purpose,
        pending.operation,
      );
      setPending(null);
      setNotice(`已上传 ${saved.filename}`);
      onUploaded?.(saved);
      try {
        await study.refresh();
      } catch (cause) {
        setError(`文件已上传，材料架刷新失败：${(cause as Error).message}`);
      }
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <input
        ref={chooser}
        hidden
        disabled={busy || disabled}
        type="file"
        accept={accepted}
        aria-label="选择上传文件"
        onChange={(event) => {
          if (busy || disabled) return;
          const file = event.target.files?.[0];
          event.target.value = "";
          setError("");
          setNotice("");
          if (!file) return;
          if (file.size > 50 * 1024 ** 2) {
            setError("文件超过 50 MB，请选择较小的文件。");
            return;
          }
          if (!/\.(csv|tsv|xlsx|json|txt|md|pdf|docx)$/i.test(file.name)) {
            setError("支持 CSV、TSV、XLSX、JSON、TXT、MD、PDF 和 DOCX 文件。");
            return;
          }
          setPurpose(/\.(pdf|docx)$/i.test(file.name) ? "literature" : "data");
          setPending({ file, operation: operationId() });
        }}
      />
      <button
        type="button"
        disabled={busy || disabled}
        className="file-shelf-upload"
        title="选择数据文件或参考文献，最大 50 MB"
        onClick={() => chooser.current?.click()}
      >
        <Icon name="plus" size={15} /> 上传文件
      </button>
      {pending && (
        <div className="file-upload-form">
          <strong>{pending.file.name}</strong>
          <small>{fileSize(pending.file.size)}</small>
          <label>
            文件用途{" "}
            <select
              aria-label="文件用途"
              disabled={busy || disabled}
              value={purpose}
              onChange={(event) => {
                if (busy || disabled) return;
                setPurpose(event.target.value as ResearchFile["purpose"]);
                setPending(
                  (current) =>
                    current && { ...current, operation: operationId() },
                );
              }}
            >
              <option value="data">研究数据</option>
              <option value="literature">参考文献</option>
            </select>
          </label>
          <div>
            <button type="button" disabled={busy || disabled} onClick={() => void upload()}>
              {busy ? "正在上传…" : "确认上传"}
            </button>{" "}
            <button
              type="button"
              disabled={busy || disabled}
              onClick={() => setPending(null)}
            >
              取消
            </button>
          </div>
        </div>
      )}

      {error && <p role="alert">{error}</p>}
      {notice && (
        <p className="sr-only" role="status">
          {notice}
        </p>
      )}
    </>
  );
}
