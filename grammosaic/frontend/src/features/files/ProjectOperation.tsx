import { useRef, useState } from "react";
import { ApiError, operationId, request, type ResearchSummary } from "../../shared/api/client";
import {
  projectsApi,
  type ProjectChange,
  type ProjectMember,
  type ProjectSummary,
  type ProjectTree,
} from "../../shared/api/projects";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { ReadFeedback } from "../../shared/ReadFeedback";
import type { Study } from "../../shared/study";
import { useObjectRead } from "../../shared/useObjectRead";
import { projectTitle } from "./discussionFiles";

export type Operation =
  | { kind: "edit"; file: ProjectMember; text?: string }
  | { kind: "rename"; path: string }
  | { kind: "restore"; head: ProjectTree["versions"][number] }
  | { kind: "copy"; path: string };

const titles = { edit: "编辑项目副本", rename: "改名或移动", restore: "恢复项目版本", copy: "复制至其他研究" };
const confirmations = { edit: "保存为新版本", rename: "确认更改", restore: "确认恢复", copy: "确认复制" };

const targetName = (item: ResearchSummary) =>
  (item.title || "未命名研究") + "　" + new Date(item.updated_at).toLocaleString("zh-CN");

export function ProjectOperation({
  study,
  project,
  operation,
  close,
  done,
  conflict,
}: {
  study: Study;
  project: ProjectSummary;
  operation: Operation;
  close: () => void;
  done: (message: string, updated?: ProjectSummary, newPath?: string) => void;
  conflict: () => void;
}) {
  const research = study.server.id;
  const [value, setValue] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [conflicted, setConflicted] = useState(false);
  const lastAttempt = useRef<{ operation: string; value?: string } | null>(null);
  const copy = operation.kind === "copy";
  const targets = useObjectRead(copy ? research : null, (signal) =>
    request<ResearchSummary[]>("/researches", { signal }),
  );
  const choices = targets.value?.filter((item) => item.id !== research && item.available !== false);
  const target = choices?.find((item) => item.id === value);
  const editing = operation.kind === "edit";
  const path = editing ? operation.file.path : "path" in operation ? operation.path : undefined;
  const text = useObjectRead(editing && operation.text === undefined ? project.revision : null, (signal) =>
    editing ? projectsApi.fullText(research, project, operation.file, signal) : Promise.resolve(""),
  );
  const original = editing ? (operation.text ?? text.value) : undefined;
  const changed = value !== undefined && value !== original;
  // A textarea normalizes CRLF. Preserve the original convention on save.
  const content =
    value !== undefined && original?.includes("\r\n") && !/(^|[^\r])\n/.test(original)
      ? value.replace(/\r?\n/g, "\r\n")
      : value;
  const tooLong = editing && content !== undefined && new TextEncoder().encode(content).length > 1024 ** 2;
  const ready = editing
    ? original !== undefined && changed && !tooLong
    : copy
      ? !!target
      : operation.kind === "restore" || (!!value && value !== operation.path);
  const cancel = () => {
    if (busy) return;
    close();
    if (conflicted) conflict();
  };
  const save = async () => {
    if (!ready || busy || conflicted) return;
    setBusy(true);
    setError("");
    // Retry identical writes with the original identity after a lost receipt.
    if (!lastAttempt.current || lastAttempt.current.value !== value)
      lastAttempt.current = { operation: operationId(), value };
    const id = lastAttempt.current.operation;
    try {
      await study.flush();
      if (operation.kind === "copy") {
        await projectsApi.copy(target!.id, research, project, operation.path, id);
        done("已将 " + operation.path + " 复制到「" + (target!.title || "未命名研究") + "」。");
        return;
      }
      const change: ProjectChange =
        operation.kind === "edit"
          ? { action: "edit", path: operation.file.path, text: content! }
          : operation.kind === "rename"
            ? { action: "rename", path: operation.path, new_path: value! }
            : { action: "restore", restore_revision: project.revision };
      const base = operation.kind === "restore" ? { ...project, revision: operation.head.revision } : project;
      const updated = await projectsApi.change(research, base, change, id);
      let notice = "项目副本已保存为第 " + updated.generation + " 版。";
      try {
        await study.refresh();
      } catch {
        notice += "材料列表未能刷新，请重新打开研究。";
      }
      done(notice, updated, change.action === "rename" ? change.new_path : undefined);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 409 && !copy) {
        setConflicted(true);
        setError(cause.message + (editing ? " 可先复制修改后的文本，再关闭编辑器查看最新版本。" : ""));
      } else setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <ModalAssistantContext.Provider value={null}>
      <Modal
        title={titles[operation.kind]}
        className="project-operation"
        layout="reading"
        close={cancel}
        footer={
          <>
            <button type="button" disabled={busy} onClick={cancel}>
              取消
            </button>
            <button
              type="button"
              className="primary"
              disabled={busy || !ready || conflicted}
              onClick={() => void save()}
            >
              {busy ? "正在保存…" : confirmations[operation.kind]}
            </button>
          </>
        }
      >
        <p>
          <strong>{projectTitle(project)}</strong>
          {path && " / " + path}
        </p>
        {operation.kind === "restore" && (
          <p>
            将整份项目恢复为第 {project.generation} 版的内容，另存为新版本。现有第 {operation.head.generation}{" "}
            版和其他历史版本仍可查看。
          </p>
        )}
        {operation.kind === "rename" && (
          <label>
            新路径（相对项目根目录）
            <input value={value ?? operation.path} disabled={busy} onChange={(e) => setValue(e.target.value)} />
          </label>
        )}
        {editing &&
          (original === undefined ? (
            <ReadFeedback label="文件全文" {...text} />
          ) : (
            <textarea
              aria-label="编辑文件全文"
              readOnly={busy || conflicted}
              spellCheck={false}
              value={value ?? original}
              onChange={(e) => setValue(e.target.value)}
            />
          ))}
        {tooLong && <p role="alert">修改后的文本超过 1 MiB。</p>}
        {copy &&
          (choices ? (
            choices.length ? (
              <>
                <p>只复制这一版中的这个文件。目标研究将获得独立副本，后续更改互不影响。</p>
                <label>
                  目标研究
                  <select value={value ?? ""} disabled={busy} onChange={(e) => setValue(e.target.value)}>
                    <option value="">选择目标研究</option>
                    {choices.map((item) => (
                      <option key={item.id} value={item.id}>
                        {targetName(item)}
                        {choices.some(
                          (other) => other.id !== item.id && targetName(other) === targetName(item),
                        ) && "　" + item.id.slice(-6)}
                      </option>
                    ))}
                  </select>
                </label>
              </>
            ) : (
              <p>暂无其他可用研究。</p>
            )
          ) : (
            <ReadFeedback label="研究列表" {...targets} />
          ))}
        {error && <p role="alert">{error}</p>}
      </Modal>
    </ModalAssistantContext.Provider>
  );
}
