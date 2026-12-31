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
  host,
}: {
  host?: HTMLElement;
  study: Study;
  answering: boolean;
  onAdd: (addition: DraftAddition) => void;
  close: () => void;
}) {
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
    onAdd({ references: selected });
    close();
  };
  // This dialog belongs to the composer. It cannot become the composer's dock.
  return createPortal(
    <ModalAssistantContext.Provider value={null}>
      <Modal
        title="附文件"
        className="discussion-files-window"
        close={close}
        footer={
          <>
            <span aria-live="polite">
              {selected.length ? `已选 ${selected.length} 份` : ""}
            </span>
            <button type="button" onClick={close}>
              取消
            </button>
            <button
              type="button"
              className="primary"
              onClick={apply}
              disabled={!selected.length}
            >
              {answering ? "附到回答" : "附到消息"}
            </button>
          </>
        }
      >
        <div className="discussion-files">
          <div>
            <div className="discussion-upload">
              <FileUpload
                study={study}
                chooseOnMount={!files.length}
                onUploaded={(batch) => {
                  setAdded((current) => [...current, ...batch]);
                  setQuery("");
                }}
              />
              <p>上传的文件会保存在本研究，只有勾选的文件会附到这条{answering ? "回答" : "消息"}。</p>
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
                          <strong>{fileTitle(file, files, ref)}</strong>
                          <small>
                            {file.archive?.filename && file.archive.filename + "　"}
                            {when(file)}　{fileSize(file.size)}　{file.purpose === "literature" ? "参考文献" : "研究数据"}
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
