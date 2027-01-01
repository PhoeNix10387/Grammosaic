import { request } from "./client";
import type { components } from "./generated";

export type ProjectSummary = components["schemas"]["ProjectSummary"];
export type ProjectMember = components["schemas"]["ProjectMember"];
export type ProjectTree = components["schemas"]["ProjectTree"];
type ProjectContent = components["schemas"]["ProjectContent"];

export type ProjectChange =
  | { action: "rename"; path: string; new_path: string }
  | { action: "edit"; path: string; text: string }
  | { action: "restore"; restore_revision: string };

const base = (research: string) => `/researches/${encodeURIComponent(research)}/projects`;
const root = (research: string, project: string) => `${base(research)}/${encodeURIComponent(project)}`;
const download = (research: string, project: ProjectSummary, path: string) =>
  `${root(research, project.id)}/download?${new URLSearchParams({ revision: project.revision, path })}`;
const post = (path: string, body: unknown) =>
  request<ProjectSummary>(path, { method: "POST", body: JSON.stringify(body) });

export const projectsApi = {
  tree: (research: string, project: string, revision: string, signal: AbortSignal) =>
    request<ProjectTree>(`${root(research, project)}?${new URLSearchParams({ revision })}`, { signal }),
  content: (research: string, project: ProjectSummary, path: string, offset: number, signal: AbortSignal) =>
    request<ProjectContent>(
      `${root(research, project.id)}/content?${new URLSearchParams({
        revision: project.revision,
        path,
        offset: String(offset),
        limit: "20000",
      })}`,
      { signal },
    ),
  download: (research: string, project: ProjectSummary, path: string) =>
    "/api" + download(research, project, path),
  // Only an explicit edit reads a whole, bounded file. A page of preview text
  // must never become a partial overwrite or require dozens of round trips.
  fullText: (research: string, project: ProjectSummary, file: ProjectMember, signal: AbortSignal) =>
    request(download(research, project, file.path), { signal }, async (response) => {
      const bytes = await response.arrayBuffer();
      if (bytes.byteLength !== file.size || response.headers.get("ETag") !== `"${file.sha256}"`)
        throw new Error("未能核对完整文件，请重新打开。");
      return new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
    }),
  change: (research: string, base: ProjectSummary, change: ProjectChange, operation: string) =>
    post(root(research, base.id), {
      operation_id: operation,
      base_revision: base.revision,
      ...change,
    } satisfies components["schemas"]["ProjectChange"]),
  copy: (target: string, source: string, project: ProjectSummary, path: string, operation: string) =>
    post(base(target), {
      operation_id: operation,
      source_research_id: source,
      project_id: project.id,
      revision: project.revision,
      path,
    } satisfies components["schemas"]["ProjectCopy"]),
};
