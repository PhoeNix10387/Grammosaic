import { useState } from "react";
import { createPortal } from "react-dom";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import type { Study } from "../../shared/study";
import { Modal } from "../../shared/Modal";
import type { ResearchFile } from "../../shared/api/files";
import type { ProjectSummary } from "../../shared/api/projects";
import { FileUpload, fileSize } from "./FileUpload";
import { FileReader } from "./FileShelf";
import { ProjectReader } from "./ProjectReader";
import {
  fileReference,
  fileTitle,
  projectReference,
  type DraftAddition,
  type FileAttachment,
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

function when(file: Pick<ResearchFile, "created_at">) {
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
  const [uploadedProjects, setUploadedProjects] = useState<ProjectSummary[]>([]);
  const [selected, setSelected] = useState<FileAttachment[]>([]);
  const [inspected, setInspected] = useState<ProjectSummary>();
  const [reading, setReading] = useState<ResearchFile>();
  const [query, setQuery] = useState("");
  const [includeMembers, setIncludeMembers] = useState(false);
  const files = [
    ...new Map([...(study.server.files ?? []), ...added].map((file) => [file.id, file])).values(),
  ];
  const projects = (study.server.projects ?? []).concat(
    uploadedProjects.filter((p) => !study.server.projects?.some((current) => current.id === p.id)),
  );
  const total = projects.length + files.length;
  const projectArchives = new Set(projects.map((project) => project.archive_id));
  const indexedMember = (file: ResearchFile) => file.archive && projectArchives.has(file.archive.id);
  const memberCount = files.filter(indexedMember).length;
  const changed = selected.some(
    (ref) =>
      ref.kind === "project" &&
      !projects.some((p) => p.id === ref.project_id && p.revision === ref.revision),
  );
  const shownProjects = projects.filter((project) =>
    project.filename.toLowerCase().includes(query.trim().toLowerCase()),
  );
  const selectedUpload = (file: ResearchFile) =>
    selected.find((ref): ref is UploadReference => ref.kind === "upload" && ref.file_id === file.id);
  const shown = files.filter((f) =>
    query.trim()
      ? [f.filename, f.archive?.path, !indexedMember(f) ? f.archive?.filename : undefined].some((name) =>
          name?.toLowerCase().includes(query.trim().toLowerCase()),
        )
      : includeMembers || !indexedMember(f),
  );
  const choose = (file: ResearchFile, checked: boolean, sheet?: string) => {
    setSelected((current) => [
      ...current.filter((ref) => ref.kind !== "upload" || ref.file_id !== file.id),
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
              {changed ? "项目已更新，请重新选择" : selected.length ? `已选 ${selected.length} 份` : ""}
            </span>
            <button type="button" onClick={close}>
              取消
            </button>
            <button
              type="button"
              className="primary"
              onClick={apply}
              disabled={!selected.length || changed}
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
                chooseOnMount={!total}
                onArchive={({ project }) => setUploadedProjects((current) => [...current, project])}
                onUploaded={(batch) => {
                  setAdded((current) => [...current, ...batch]);
                  setQuery("");
                }}
              />
              <p>上传的文件会保存在本研究，只有勾选的文件会附到这条{answering ? "回答" : "消息"}。</p>
            </div>
            {total > 6 && (
              <input
                type="search"
                placeholder="查找文件名或目录"
                aria-label="查找原件"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            )}
            {total > 0 && !shown.length && !shownProjects.length && <p>没有相符的文件。</p>}
            {!!shownProjects.length && (
              <ul aria-label="项目副本">
                {shownProjects
                  .slice()
                  .reverse()
                  .map((project) => {
                    const current = projectReference(project);
                    const checked = selected.some(
                      (ref) =>
                        ref.kind === "project" &&
                        ref.project_id === project.id &&
                        ref.revision === project.revision,
                    );
                    return (
                      <li key={project.id}>
                        <label>
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() =>
                              setSelected((old) => [
                                ...old.filter(
                                  (ref) => ref.kind !== "project" || ref.project_id !== project.id,
                                ),
                                ...(!checked ? [current] : []),
                              ])
                            }
                          />
                          <span>
                            <strong>{project.filename}</strong>
                            <small>
                              完整项目　第 {project.generation} 版　{project.file_count} 个文件　
                              {when(project)}
                            </small>
                          </span>
                        </label>
                        <button type="button" onClick={() => setInspected(project)}>
                          查看项目
                        </button>
                      </li>
                    );
                  })}
              </ul>
            )}
            {!!memberCount && !query.trim() && (
              <button
                type="button"
                className="text-button"
                aria-expanded={includeMembers}
                onClick={() => setIncludeMembers((current) => !current)}
              >
                {includeMembers ? "收起项目内的原件" : `单独选择项目内的原件（${memberCount}）`}
              </button>
            )}
            {added.length > 1 && added.every((file) => !indexedMember(file)) && (
              <button
                type="button"
                className="text-button"
                onClick={() =>
                  setSelected((old) => [
                    ...old,
                    ...added
                      .filter(
                        (file) => !old.some((ref) => ref.kind === "upload" && ref.file_id === file.id),
                      )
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
                  const ref = selectedUpload(file);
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
              initialSheet={selectedUpload(reading)?.sheet ?? undefined}
              onSelectSheet={(sheet) => {
                choose(reading, true, sheet);
                setReading(undefined);
              }}
            />
          )}
        </div>
        {inspected && (
          <ProjectReader
            research={study.server.id}
            project={inspected}
            close={() => setInspected(undefined)}
          />
        )}
      </Modal>
    </ModalAssistantContext.Provider>,
    host ?? document.body,
  );
}
