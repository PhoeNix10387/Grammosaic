import { createContext, useEffect, useRef, useState } from "react";
import {
  type ResearchFile,
  type ArchiveImport,
  type UploadPurpose,
} from "../../shared/api/files";
import { operationId } from "../../shared/api/client";
import type { Study } from "../../shared/study";
import { Icon } from "../../shared/Icon";
import { acceptedUploads, archiveType, uploadProblem, uploadPurpose, uploadOriginal } from "./uploadOriginal";
import "./FileShelf.css";

export const fileSize = (size: number) =>
  size < 1024
    ? `${size} B`
    : size < 1024 ** 2
      ? `${(size / 1024).toFixed(1)} KB`
      : `${(size / 1024 ** 2).toFixed(1)} MB`;

type UploadHandlers = {
  onUploaded?: (files: ResearchFile[]) => void;
  onArchive?: (receipt: ArchiveImport) => void;
};

export const MaterialUpload = createContext<ReturnType<typeof useFileUpload> | null>(null);

// The study picker stays mounted even before the file shelf has been visited.
// Only a real selection can open the shelf. The message composer owns a separate picker.
export function useFileUpload(study: Study, {
  onPick, disabled = false, chooseOnMount = false,
}: { onPick?: () => void; disabled?: boolean; chooseOnMount?: boolean } = {}) {
  const chooser = useRef<HTMLInputElement>(null);
  const chooseInitially = useRef(chooseOnMount);
  useEffect(() => {
    if (!chooseInitially.current) return;
    chooseInitially.current = false;
    chooser.current?.click();
  }, []);
  const [pending, setPending] = useState<{
    file: File;
    operation: string;
  } | null>(null);
  const [purpose, setPurpose] = useState<UploadPurpose>("data");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [receipt, setReceipt] = useState<ArchiveImport>();
  const upload = async ({ onUploaded, onArchive }: UploadHandlers) => {
    if (!pending || busy || disabled) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await study.flush();
      const { file, operation } = pending;
      const { files:saved, archive:result } = await uploadOriginal(study.server.id, file, purpose, operation);
      if (result) {
        setReceipt(result);
        onArchive?.(result);
        setNotice(`已保存项目 ${file.name}，共 ${result.project.file_count} 个文件`);
      } else {
        setNotice(`已上传 ${saved[0].filename}`);
      }
      setPending(null);
      onUploaded?.(saved);
      try {
        await study.refresh();
      } catch (cause) {
        setError(`文件已上传，文件列表刷新失败。${(cause as Error).message}`);
      }
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const picker = (
    <input
      ref={chooser}
      hidden
      disabled={busy || disabled}
      type="file"
      accept={acceptedUploads}
      aria-label={onPick ? "选择研究文件" : "选择上传文件"}
      onChange={(event) => {
        if (busy || disabled) return;
        const file = event.target.files?.[0];
        event.target.value = "";
        if (!file) return;
        onPick?.();
        setError("");
        setNotice("");
        setReceipt(undefined);
        setPending(null);
        const issue = uploadProblem(file);
        if (issue) {
          setError(issue);
          return;
        }
        setPurpose(uploadPurpose(file));
        setPending({ file, operation: operationId() });
      }}
    />
  );
  return {
    picker, choose: () => chooser.current?.click(), busy, disabled, pending, purpose,
    error, notice, receipt, upload,
    cancel: () => {
      setPending(null);
      setError("");
    },
    changePurpose: (value: UploadPurpose) => {
      if (busy || disabled || !pending || value === purpose) return;
      setPurpose(value);
      setPending({ file: pending.file, operation: operationId() });
    },
  };
}

export function FileUpload({
  study, disabled, chooseOnMount = false, ...handlers
}: UploadHandlers & { study: Study; disabled?: boolean; chooseOnMount?: boolean }) {
  const selection = useFileUpload(study, { disabled, chooseOnMount });
  return (
    <>
      {selection.picker}
      <FileUploadForm study={study} selection={selection} {...handlers} />
    </>
  );
}

export function FileUploadForm({
  study, selection, onUploaded, onArchive,
}: UploadHandlers & { study: Study; selection: ReturnType<typeof useFileUpload> }) {
  const { busy, disabled, pending, purpose, error, notice, receipt } = selection;
  const archive = archiveType(pending?.file.name ?? "");
  const pdfLiterature =
    purpose !== "data" && (archive || /\.pdf$/i.test(pending?.file.name ?? ""));
  const web =
    study.draft?.web_search_enabled ?? study.server.web_search_enabled;
  const inShelf =
    receipt &&
    onArchive &&
    study.server.projects?.some((project) => project.id === receipt.project.id);
  return (
    <>
      <div className="file-upload-heading">
        <small>{onArchive && pending ? "确认后保存在本研究，不会自动附到消息。" : "单个文件或项目包（ZIP、TAR、TAR.GZ、TGZ）"}</small>
        <button
          type="button"
          disabled={busy || disabled}
          className="file-shelf-upload"
          title="选择数据、参考文献或项目包，最大 50 MiB"
          onClick={selection.choose}
        >
          <Icon name="upload" size={15} /> {pending ? "更换文件" : "上传文件"}
        </button>
      </div>
      {pending && (
        <div className="file-upload-form">
          <div>
            <strong>{pending.file.name}</strong>{" "}
            <small>{fileSize(pending.file.size)}</small>
          </div>
          {archive && (
            <details>
              <summary>保留原包和项目副本，查看导入规则</summary>
              <small>
                项目保留目录、脚本、空文件等内容，上传不会执行脚本。文件用途只影响可单独查看的材料。
                最多 512 个文件，连同目录最多 2,000 项。解压后每个文件不超过 50 MiB，合计不超过 200 MiB。
              </small>
            </details>
          )}
          <label>
            文件用途{" "}
            <select
              aria-label="文件用途"
              disabled={busy || disabled}
              value={purpose}
              onChange={(event) => selection.changePurpose(event.target.value as UploadPurpose)}
            >
              {archive && <option value="auto">按文件类型分配</option>}
              <option value="data">研究数据</option>
              <option value="literature">参考文献</option>
            </select>
          </label>
          {archive && purpose === "auto" && (
            <small>PDF、DOCX 和图片作为参考文献，其余可用文件作为研究数据。</small>
          )}
          {pdfLiterature && (
            <small className="upload-privacy">
              {web
                ? "网页搜索已开启。服务可用时会用文献 PDF 的题名或书号等标识向外部书目库查询，不发送正文。可先关闭网页搜索。"
                : "文献 PDF 在本地提取文字，书目信息仅从文件中读取。"}
            </small>
          )}
          <div>
            <button
              type="button"
              className="primary"
              disabled={busy || disabled}
              onClick={() => void selection.upload({ onUploaded, onArchive })}
            >
              {busy ? "正在上传…" : archive ? "导入压缩包" : "确认上传"}
            </button>{" "}
            <button
              type="button"
              disabled={busy || disabled}
              onClick={selection.cancel}
            >
              取消
            </button>
          </div>
        </div>
      )}

      {error && <p role="alert">{error}</p>}
      {notice && (
        <p className={inShelf ? "sr-only" : "file-upload-notice"} role="status">
          {notice}
        </p>
      )}
      {!inShelf && receipt && receipt.skipped.length > 0 && (
        <details className="file-upload-skipped">
          <summary>有 {receipt.skipped.length} 份文件仅随项目保留，查看原因</summary>
          <SkippedList skipped={receipt.skipped} />
        </details>
      )}
    </>
  );
}

export function SkippedList({ skipped }: Pick<ArchiveImport, "skipped">) {
  return (
    <ul>
      {skipped.map(({ path, reason }) => (
        <li key={path}>
          {path}（{reason}）
        </li>
      ))}
    </ul>
  );
}
