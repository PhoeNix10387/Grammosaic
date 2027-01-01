import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { filesApi, type ResearchFile } from "../../shared/api/files";
import { projectsApi, type ProjectMember, type ProjectSummary } from "../../shared/api/projects";
import { Icon } from "../../shared/Icon";
import { Modal } from "../../shared/Modal";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { CiteSelection } from "../../shared/ResearchElement";
import type { Study } from "../../shared/study";
import { useObjectRead } from "../../shared/useObjectRead";
import { projectReference, projectTitle } from "./discussionFiles";
import { fileSize } from "./FileUpload";
import { archiveType } from "./uploadOriginal";
import { ProjectOperation, type Operation } from "./ProjectOperation";
import "./project-reader.css";

export function ProjectReferenceReading({ research, project }: { research: string; project: ProjectSummary }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="file-reference-reading">
      <p>
        {projectTitle(project)}　{project.file_count} 个文件
      </p>
      <button type="button" onClick={() => setOpen(true)}>
        查看引用的项目
      </button>
      {open && <ProjectReader research={research} project={project} close={() => setOpen(false)} />}
    </div>
  );
}

const actions = { import: "导入", copy: "引入文件", edit: "编辑", rename: "改名", restore: "恢复" };
const basename = (path: string) => path.slice(path.lastIndexOf("/") + 1);
const parent = (path: string) => path.substring(0, path.lastIndexOf("/"));

function Directory({
  members,
  selected,
  select,
}: {
  members: ProjectMember[];
  selected?: ProjectMember;
  select: (path: string) => void;
}) {
  const [query, setQuery] = useState("");
  const needle = query.trim().toLocaleLowerCase();
  const folder = !selected ? "" : selected.kind === "directory" ? selected.path : parent(selected.path);
  const list = useRef<HTMLUListElement>(null);
  useLayoutEffect(() => {
    if (needle) return;
    const viewport = list.current;
    const button = viewport?.querySelector<HTMLElement>("[aria-current]");
    if (!viewport || !button) return;
    const bounds = viewport.getBoundingClientRect();
    const item = button.getBoundingClientRect();
    if (item.top < bounds.top || item.bottom > bounds.bottom)
      viewport.scrollTop += item.top - bounds.top - (bounds.height - item.height) / 2;
  }, [needle, selected?.path]);
  const entries = members
    .filter((item) => (needle ? item.path.toLocaleLowerCase().includes(needle) : parent(item.path) === folder))
    .sort((a, b) => a.kind.localeCompare(b.kind) || a.path.localeCompare(b.path, "zh-CN", { numeric: true }));
  const move = (path: string) => {
    setQuery("");
    select(path);
  };
  return (
    <nav className="project-directory" aria-label="项目目录">
      <input
        type="search"
        aria-label="查找项目路径"
        placeholder="查找整个项目"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      {!needle && (
        <div className="project-breadcrumbs">
          <button type="button" onClick={() => move("")}>
            根目录
          </button>
          {parent(folder) && (
            <button
              type="button"
              aria-label="返回上一级目录"
              title={parent(folder)}
              onClick={() => move(parent(folder))}
            >
              <Icon name="arrow-left" size={14} />
            </button>
          )}
          {folder && (
            <>
              <span>/</span>
              <button type="button" className="project-folder" title={folder} onClick={() => move(folder)}>
                {basename(folder)}
              </button>
            </>
          )}
        </div>
      )}
      <ul ref={list} key={needle || folder}>
        {entries.map((member) => (
          <li key={member.path}>
            <button
              type="button"
              onClick={() => move(member.path)}
              aria-label={needle ? member.path : undefined}
              aria-current={selected?.path === member.path ? "true" : undefined}
              title={member.path}
            >
              <Icon name={member.kind === "directory" ? "folder" : "book"} size={15} />
              <span>
                {basename(member.path)}
                {needle && parent(member.path) && <small>{parent(member.path)}</small>}
              </span>
              {member.kind === "directory" && <Icon name="chevron-right" size={14} />}
            </button>
          </li>
        ))}
      </ul>
      {!entries.length && <p>{needle ? "没有匹配的路径" : "这个目录为空"}</p>}
    </nav>
  );
}

function MemberContent({
  research,
  project,
  member,
  edit,
  children,
}: {
  research: string;
  project: ProjectSummary;
  member: ProjectMember;
  edit?: (text: string | undefined) => void;
  children: ReactNode;
}) {
  const [offset, setOffset] = useState(0);
  const read = useObjectRead(
    member.kind === "file" ? JSON.stringify([project.revision, member.path, offset]) : null,
    (signal) => projectsApi.content(research, project, member.path, offset, signal),
  );
  const data = read.value;
  const paged = offset > 0 || data?.next_offset != null;
  const toolbar = (
    <div className="project-tools">
      {children}
      {edit && data?.text != null && member.size <= 1024 ** 2 && (
        <button type="button" onClick={() => edit(paged ? undefined : data.text!)}>
          编辑文本
        </button>
      )}
    </div>
  );
  if (member.kind === "directory") return toolbar;
  if (!data)
    return (
      <>
        {toolbar}
        <ReadFeedback label="项目文件" {...read} />
      </>
    );
  if (data.text == null)
    return (
      <>
        {toolbar}
        <p>此文件无法作为文本预览，可下载后打开。</p>
      </>
    );
  return (
    <>
      {toolbar}
      {paged && (
        <div className="project-page">
          <span>从第 {(offset + 1).toLocaleString()} 个字符开始</span>
          <button type="button" disabled={!offset} onClick={() => setOffset(Math.max(0, offset - 20000))}>
            上一段
          </button>
          <button
            type="button"
            disabled={data.next_offset == null}
            onClick={() => setOffset(data.next_offset!)}
          >
            下一段
          </button>
        </div>
      )}
      {data.text ? (
        <pre key={offset} tabIndex={0}>
          {data.text}
        </pre>
      ) : (
        <p>空文件</p>
      )}
    </>
  );
}

export function ProjectReader({
  research,
  project,
  initialFile,
  study,
  close,
  onOriginal,
}: {
  research: string;
  project: Pick<ProjectSummary, "id" | "revision"> & { filename?: string };
  initialFile?: Pick<ProjectMember, "path" | "sha256">;
  study?: Study;
  close: () => void;
  onOriginal?: (file: ResearchFile) => void;
}) {
  const [revision, setRevision] = useState(project.revision);
  const [path, setPath] = useState(initialFile?.path ?? "");
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState<{ operation: Operation; project: ProjectSummary }>();
  const current = study?.server.projects?.find((p) => p.id === project.id);
  const read = useObjectRead(
    JSON.stringify([research, project.id, revision]),
    (signal) => projectsApi.tree(research, project.id, revision, signal),
    current?.revision,
  );
  const tree = read.value;
  const active = tree?.project;
  const begin = (operation: Operation) => {
    if (active) setPending({ project: active, operation });
  };
  const versions = tree?.versions.slice().sort((a, b) => b.generation - a.generation) ?? [];
  const head = versions[0];
  const latest = head?.revision === revision;
  const editable = study && latest && !read.pending;
  const member = tree?.members.find((item) => item.path === path);
  const source =
    member?.file_id &&
    study?.server.files?.find((file) => file.id === member.file_id && file.sha256 === member.sha256);
  const switchVersion = (id: string) => {
    setRevision(id);
    setNotice("");
  };
  return (
    <Modal
      title={active?.filename ?? project.filename ?? "计算使用的项目"}
      layout="reading"
      className="project-window"
      close={close}
      discussionReference={active && projectReference(active)}
    >
      {notice && (
        <p className="project-notice" role="status">
          {notice}
        </p>
      )}
      {!tree || !active ? (
        <ReadFeedback label="项目目录" {...read} />
      ) : initialFile &&
        tree.members.find((item) => item.path === initialFile.path)?.sha256 !== initialFile.sha256 ? (
        <p role="alert">无法核对计算时的项目文件。请返回计算记录查看冻结输入。</p>
      ) : (
        <>
          <div className="project-toolbar">
            {study && versions.length > 1 ? (
              <select aria-label="项目版本" value={revision} onChange={(e) => switchVersion(e.target.value)}>
                {versions.map((item) => (
                  <option key={item.revision} value={item.revision}>
                    第 {item.generation} 版　{actions[item.action]}　
                    {new Date(item.created_at).toLocaleString("zh-CN")}
                    {item === head && "（最新）"}
                  </option>
                ))}
              </select>
            ) : (
              <strong>
                {study ? "项目副本" : "项目快照"}　第 {active.generation} 版
              </strong>
            )}
            <span>{active.file_count} 个文件</span>
            {study && head && !latest && (
              <button type="button" disabled={read.pending} onClick={() => begin({ kind: "restore", head })}>
                恢复此版本
              </button>
            )}
            {active.sha256 && (
              <a href={filesApi.download(research, active.id)} download={active.filename}>
                下载原始 {archiveType(active.filename) ?? "项目包"}
              </a>
            )}
            {study && (
              <CiteSelection
                researchId={research}
                reference={projectReference(active)}
                selectionLabel={projectTitle(active)}
                label="引用此版项目"
              />
            )}
          </div>
          <div className="project-view">
            <Directory members={tree.members} selected={member} select={setPath} />
            <section key={JSON.stringify([revision, path])} className="project-inspector" aria-label="项目内容">
              {!member ? (
                <div className="project-intro">
                  <Icon name="folder" size={30} />
                  <h3>{path ? "此版本中没有该路径" : "从目录选择文件"}</h3>
                  <p>
                    {study && latest
                      ? "修改只保存在项目副本中，原件保持不变。"
                      : "正在查看固定版本，文件内容只读。"}
                  </p>
                </div>
              ) : (
                <>
                  <div className="project-file-title">
                    <h3>{basename(member.path)}</h3>
                    {member.kind === "file" && <span>{fileSize(member.size)}</span>}
                    {member.notice && <small>{member.notice}</small>}
                    {parent(member.path) && <div title={member.path}>{parent(member.path)} /</div>}
                  </div>
                  <MemberContent
                    research={research}
                    project={active}
                    member={member}
                    edit={editable ? (text) => begin({ kind: "edit", file: member, text }) : undefined}
                  >
                    {source && onOriginal && (
                      <button type="button" onClick={() => onOriginal(source)}>
                        查看原件
                      </button>
                    )}
                    {editable && (
                      <button type="button" onClick={() => begin({ kind: "rename", path })}>
                        改名或移动
                      </button>
                    )}
                    {member.kind === "file" && (
                      <>
                        {study && (
                          <button type="button" onClick={() => begin({ kind: "copy", path })}>
                            复制至其他研究
                          </button>
                        )}
                        <a href={projectsApi.download(research, active, path)} download={basename(path)}>
                          下载此文件
                        </a>
                      </>
                    )}
                  </MemberContent>
                  {member.kind === "directory" && (
                    <p>此目录下有 {tree.members.filter((item) => parent(item.path) === path).length} 项。</p>
                  )}
                </>
              )}
            </section>
          </div>
        </>
      )}
      {pending && study && (
        <ProjectOperation
          study={study}
          {...pending}
          close={() => setPending(undefined)}
          done={(message, updated, newPath) => {
            setPending(undefined);
            if (updated) {
              setRevision(updated.revision);
              if (newPath) setPath(newPath);
            }
            setNotice(message);
          }}
          conflict={read.retry}
        />
      )}
    </Modal>
  );
}
