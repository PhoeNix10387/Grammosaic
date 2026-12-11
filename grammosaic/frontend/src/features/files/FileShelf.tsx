import { useEffect, useState } from "react";
import {
  filesApi,
  type FilePreview,
  type ResearchFile,
} from "../../shared/api/files";
import type { Study } from "../../shared/study";
import { Icon } from "../../shared/Icon";
import { ReadingTable } from "../../shared/ReadingTable";
import { Modal } from "../../shared/Modal";
import { PdfReading } from "./PdfReading";
import { FileUpload, fileSize } from "./FileUpload";
import "./FileShelf.css";

const preparedPdf = (file: ResearchFile) =>
  file.media_type === "application/pdf" && file.purpose === "literature";
export function FileShelf({ study }: { study: Study }) {
  const files = study.server.files ?? [];
  const [reading, setReading] = useState<ResearchFile | null>(null);
  const [preview, setPreview] = useState<FilePreview | null>(null);
  const [previewError, setPreviewError] = useState("");
  const [readingPage, setReadingPage] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState(1);
  const [sheet, setSheet] = useState<string | undefined>();
  const [sheets, setSheets] = useState<string[]>([]);
  useEffect(() => {
    if (!reading || !reading.readable || preparedPdf(reading)) return;
    let active = true;
    setReadingPage(true);
    setPreviewError("");
    filesApi.preview(study.server.id, reading.id, offset, page, sheet).then(
      (value) => {
        if (active) {
          setReadingPage(false);
          setPreview(value);
          setSheets(value.sheets ?? []);
        }
      },
      (cause: Error) => {
        if (active) {
          setReadingPage(false);
          setPreviewError(cause.message);
        }
      },
    );
    return () => {
      active = false;
    };
  }, [reading, study.server.id, offset, page, sheet, attempt]);
  const visibleOffset = preview?.offset ?? 0;
  const visiblePage = preview?.page ?? 1;
  return (
    <div className="file-shelf">
      <FileUpload study={study} />
      {!files.length && <p className="bag-empty">暂无上传文件</p>}
      <ul className="file-shelf-list">
        {files.map((file) => (
          <li key={file.id}>
            <button
              type="button"
              aria-label={file.filename}
              onClick={() => {
                setReading(file);
                setOffset(0);
                setPage(1);
                setSheet(undefined);
                setSheets([]);
                setPreview(null);
                setPreviewError("");
              }}
            >
              <span className="file-shelf-icon">
                <Icon name={file.purpose === "literature" ? "book" : "table"} />
              </span>
              <span className="file-shelf-text">
                <strong>{file.filename}</strong>
                <small>
                  {file.purpose === "literature" ? "参考文献" : "研究数据"} ·{" "}
                  {file.filename.split(".").pop()?.toUpperCase()} ·{" "}
                  {fileSize(file.size)}
                </small>
              </span>
              <Icon name="chevron-right" size={14} />
            </button>
            {!file.readable && !preparedPdf(file) && (
              <small>{file.read_error || "暂不能预览，可下载原文件"}</small>
            )}
          </li>
        ))}
      </ul>
      {reading && (
        <Modal
          className="file-preview-window"
          title={reading.filename}
          layout="reading"
          close={() => setReading(null)}
        >
          <div className="file-reading" data-tabular={!!preview?.columns || undefined}>
            <p className="file-reading-source">
              <span>
              {reading.purpose === "literature" ? "参考文献" : "研究数据"} ·{" "}
              {reading.filename.split(".").pop()?.toUpperCase()} ·{" "}
              {fileSize(reading.size)}</span>
              <a
                href={filesApi.download(study.server.id, reading.id)}
                download={reading.filename}
              >
                下载原文件
              </a>
            </p>
            {sheets.length > 1 && (
              <label>
                工作表{" "}
                <select
                  aria-label="工作表"
                  value={sheet ?? preview?.sheet ?? sheets[0]}
                  onChange={(event) => {
                    setPreview(null);
                    setSheet(event.target.value);
                    setOffset(0);
                  }}
                >
                  {sheets.map((name) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {previewError && (
              <p role="alert" className="file-read-error">{previewError} {preview && "仍显示原页。"} <button type="button" onClick={() => setAttempt(n => n + 1)}>重试读取</button></p>
            )}
            {preparedPdf(reading) ? (
              <PdfReading key={reading.id} research={study.server.id} file={reading.id} />
            ) : !reading.readable ? (
              <p>{reading.read_error || "暂不能预览此文件。"}</p>
            ) : !preview ? (
              !previewError && <p role="status">正在读取…</p>
            ) : (
              <>
                {preview.columns && (
                  <ReadingTable className="file-table-scroll" label="原文件数据表" page={visibleOffset}>
                      <thead>
                        <tr>
                          {preview.columns.map((column, i) => (
                            <th key={i} scope="col">{column}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {preview.rows?.map((row, i) => (
                          <tr key={i}>
                            {row.map((cell, j) => (
                              <td key={j}>
                                {cell == null
                                  ? ""
                                  : typeof cell === "object"
                                    ? JSON.stringify(cell)
                                    : String(cell)}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                  </ReadingTable>
                )}
                {preview.text != null && (
                  <pre className="file-text">{preview.text}</pre>
                )}
                {preview.total_rows != null && preview.total_rows > 30 && (
                  <nav aria-label="文件行分页" aria-busy={readingPage}>
                    <button
                      disabled={visibleOffset === 0}
                      onClick={() => setOffset(Math.max(0, visibleOffset - 30))}
                    >
                      上一页
                    </button>{" "}
                    <span aria-live="polite">
                      {visibleOffset + 1}–{Math.min(visibleOffset + 30, preview.total_rows)} /{" "}
                      {preview.total_rows} 行
                    </span>{" "}
                    <button
                      disabled={visibleOffset + 30 >= preview.total_rows}
                      onClick={() => setOffset(visibleOffset + 30)}
                    >
                      下一页
                    </button>
                  </nav>
                )}
                {!preview.columns &&
                  preview.format !== "pdf" &&
                  (visibleOffset > 0 || preview.next_offset != null) && (
                    <nav aria-label="文件文本分页" aria-busy={readingPage}>
                      <button
                        disabled={visibleOffset === 0}
                        onClick={() => setOffset(Math.max(0, visibleOffset - 30))}
                      >
                        上一段
                      </button>{" "}
                      <span>第 {visibleOffset + 1} 行起</span>{" "}
                      <button
                        disabled={preview.next_offset == null}
                        onClick={() => setOffset(preview.next_offset!)}
                      >
                        下一段
                      </button>
                    </nav>
                  )}
                {preview.page_count != null && preview.page_count > 1 && (
                  <nav aria-label="文件页分页" aria-busy={readingPage}>
                    <button
                      disabled={visiblePage === 1}
                      onClick={() => setPage(visiblePage - 1)}
                    >
                      上一页
                    </button>{" "}
                    <span>
                      {visiblePage} / {preview.page_count} 页
                    </span>{" "}
                    <button
                      disabled={visiblePage >= preview.page_count}
                      onClick={() => setPage(visiblePage + 1)}
                    >
                      下一页
                    </button>
                  </nav>
                )}
              </>
            )}
          </div>
        </Modal>
      )}
    </div>
  );
}
