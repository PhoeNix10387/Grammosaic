import { useState } from "react";
import { createPortal } from "react-dom";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import type { Study } from "../../shared/study";
import { Modal } from "../../shared/Modal";
import type { ResearchFile } from "../../shared/api/files";
import { FileUpload, fileSize } from "./FileUpload";
import { FileReader } from "./FileShelf";
import {
  fileReference,
  fileTitle,
  type DraftAddition,
  type UploadReference,
} from "./discussionFiles";
import "./discussion-files.css";

export function FileReferenceReading({
  research,
  file,
  sheet,
}: {
  research: string;
  file: ResearchFile;
  sheet?: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className="file-reference-reading">
      <p>{file.archive ? file.archive.filename + " / " + file.archive.path : file.filename}</p>
      <p>
        {sheet && `工作表「${sheet}」　`}
        {fileSize(file.size)}　{when(file)}
      </p>
      <button type="button" onClick={() => setOpen(true)}>
        查看这份原件
      </button>
      {open && (
        <FileReader
          research={research}
          reading={file}
          initialSheet={sheet}
          close={() => setOpen(false)}
        />
      )}
    </div>
  );
}

function when(file: ResearchFile) {
  return new Date(file.created_at).toLocaleString("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function DiscussionFiles({
  study,
  answering,
  onAdd,
  close,
  initialPaste = false,
  host,
}: {
  host?: HTMLElement;
  study: Study;
  answering: boolean;
  onAdd: (addition: DraftAddition) => void;
  close: () => void;
  initialPaste?: boolean;
}) {
  const [paste, setPaste] = useState(initialPaste);
  const [excerpt, setExcerpt] = useState("");
  const [added, setAdded] = useState<ResearchFile[]>([]);
  const [selected, setSelected] = useState<UploadReference[]>([]);
  const [reading, setReading] = useState<ResearchFile>();
  const [query, setQuery] = useState("");
  const files = [
    ...new Map([...(study.server.files ?? []), ...added].map((file) => [file.id, file])).values(),
  ];
  const shown = files.filter((f) =>
    [f.filename, f.archive?.path, f.archive?.filename].some((name) =>
      name?.toLowerCase().includes(query.trim().toLowerCase()),
    ),
  );
  const choose = (file: ResearchFile, checked: boolean, sheet?: string) => {
    setSelected((current) => [
      ...current.filter((ref) => ref.file_id !== file.id),
      ...(checked ? [fileReference(file, sheet)] : []),
    ]);
  };
  const apply = () => {
    const content = excerpt.trim() ? excerpt : undefined;
    onAdd({ references: selected, text: content });
    close();
  };
  // This dialog belongs to the composer. It cannot become the composer's dock.
  return createPortal(
    <ModalAssistantContext.Provider value={null}>
      <Modal
        title={answering ? "为这条回答补充材料" : "为这条消息补充材料"}
        className="discussion-files-window"
        close={close}
        footer={
          <>
            <span aria-live="polite">
              {selected.length ? `已选 ${selected.length} 份` : ""}
              {excerpt.trim() ? (selected.length ? "，另有粘贴的内容" : "已写入示例") : ""}
            </span>
            <button type="button" onClick={close}>
              取消
            </button>
            <button
              type="button"
              className="primary"
              onClick={apply}
              disabled={!selected.length && !excerpt.trim()}
            >
              {answering ? "附到回答" : "附到消息"}
            </button>
          </>
        }
      >
        <div className="discussion-files">
          <div className="file-entry-modes">
            <button type="button" aria-pressed={!paste} onClick={() => setPaste(false)}>
              选择文件
            </button>
            <button type="button" aria-pressed={paste} onClick={() => setPaste(true)}>
              粘贴几行
            </button>
          </div>
          <div hidden={!paste}>
            <p>保留列名、分隔符和空格。粘贴的内容会加入草稿正文，可以继续修改。</p>
            <textarea
              aria-label="粘贴示例"
              rows={8}
              value={excerpt}
              onChange={(e) => setExcerpt(e.target.value)}
              placeholder="在这里粘贴表格或原文…"
            />
          </div>
          <div hidden={paste}>
            <div className="discussion-upload">
              <FileUpload
                study={study}
                onUploaded={(batch) => {
                  setAdded((current) => [...current, ...batch]);
                  setQuery("");
                }}
              />
              <p>上传只保存到本研究。选好要附的原件后，再回到助手里发送。</p>
            </div>
            {files.length > 6 && (
              <input
                type="search"
                placeholder="查找文件名或目录"
                aria-label="查找原件"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            )}
            {files.length > 0 && !shown.length && <p>没有相符的文件。</p>}
            {added.length > 1 && (
              <button
                type="button"
                className="text-button"
                onClick={() =>
                  setSelected((old) => [
                    ...old,
                    ...added
                      .filter((file) => !old.some((ref) => ref.file_id === file.id))
                      .map((file) => fileReference(file)),
                  ])
                }
              >
                选中刚上传的 {added.length} 份
              </button>
            )}
            <ul>
              {shown
                .slice()
                .reverse()
                .map((file) => {
                  const ref = selected.find((ref) => ref.file_id === file.id);
                  return (
                    <li key={file.id}>
                      <label>
                        <input
                          type="checkbox"
                          checked={!!ref}
                          onChange={(ev) => choose(file, ev.target.checked)}
                        />
                        <span>
                          <strong>{fileTitle(file, files, ref?.sheet)}</strong>
                          <small>
                            {file.archive?.filename && file.archive.filename + "　"}
                            {when(file)}　{fileSize(file.size)}　
                            {file.purpose === "literature" ? "参考文献" : "研究数据"}
                          </small>
                        </span>
                      </label>
                      <button type="button" onClick={() => setReading(file)}>
                        查看原件
                      </button>
                    </li>
                  );
                })}
            </ul>
          </div>
          {reading && (
            <FileReader
              research={study.server.id}
              reading={reading}
              close={() => setReading(undefined)}
              initialSheet={selected.find((ref) => ref.file_id === reading.id)?.sheet ?? undefined}
              onSelectSheet={(sheet) => {
                choose(reading, true, sheet);
                setReading(undefined);
              }}
            />
          )}
        </div>
      </Modal>
    </ModalAssistantContext.Provider>,
    host ?? document.body,
  );
}
