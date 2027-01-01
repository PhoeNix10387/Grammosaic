// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ProjectMember, ProjectSummary, ProjectTree } from "../../shared/api/projects";
import type { Study } from "../../shared/study";
import { RESEARCH_ATTACHMENT_EVENT } from "../../shared/ResearchElement";
import { DiscussionFiles } from "./DiscussionFiles";
import { FileShelf } from "./FileShelf";
import { ProjectReader, ProjectReferenceReading } from "./ProjectReader";
import { CalculationInputs } from "../code/CalculationReading";

const project: ProjectSummary = {
  id: "p",
  filename: "复现.zip",
  generation: 1,
  revision: "v1",
  size: 12,
  archive_id: "batch",
  sha256: "zip-original",
  file_count: 2,
  created_at: "2026-12-29",
};
const folder: ProjectMember = {
  kind: "directory",
  path: "脚本",
  size: 0,
  file_id: null,
  notice: null,
  sha256: null,
};
const file: ProjectMember = {
  ...folder,
  kind: "file",
  path: "脚本/分 类#1&2.R",
  sha256: "file-original",
  size: 20003,
};
const empty = { ...file, path: "empty.ini", size: 0 };
const v2 = { ...project, generation: 2, revision: "v2" };
const v3 = { ...project, generation: 3, revision: "v3" };
const tree = (active = project, members = [folder, file, empty], versions = [project]): ProjectTree => ({
  project: active,
  members,
  versions: versions.map(({ revision, generation, created_at }) => ({
    revision,
    generation,
    created_at,
    action: generation === 1 ? "import" : "rename",
  })),
});
const study = (current = project) =>
  ({
    server: { id: "r", projects: [current], files: [] },
    flush: vi.fn(),
    refresh: vi.fn(),
  }) as unknown as Study;
const content = (text: string | null, member = file, next_offset: number | null = null, offset = 0) => ({
  text,
  member,
  next_offset,
  offset,
  project,
});
const response = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const request = vi.fn<typeof fetch>();
const requests = () =>
  request.mock.calls
    .filter(([, options]) => options?.method === "POST")
    .map(([path, options]) => ({ path, body: JSON.parse(options!.body as string) }));
const click = async (name: string | RegExp) => fireEvent.click(await screen.findByRole("button", { name }));
beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value() {
      this.setAttribute("open", "");
    },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true,
    value() {
      this.removeAttribute("open");
    },
  });
  vi.stubGlobal("fetch", request);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  request.mockReset();
});

it("keeps a script-only project available in the shelf and opens files by path without running them", async () => {
  const ref = vi.fn();
  request.mockResolvedValueOnce(response(tree())).mockResolvedValueOnce(response(content("print('x')")));
  const { container } = render(<FileShelf study={study()} />);
  container.addEventListener(RESEARCH_ATTACHMENT_EVENT, ref);
  expect(request).not.toHaveBeenCalled();
  await click(/打开项目/);
  expect((await screen.findByRole("link", { name: "下载原始 ZIP" })).getAttribute("href")).toBe(
    "/api/researches/r/files/p/download",
  );
  await click("脚本");
  expect(request).toHaveBeenCalledTimes(1);
  await click("分 类#1&2.R");
  expect(await screen.findByText("print('x')")).toBeTruthy();
  const url = new URL((screen.getByRole("link", { name: "下载此文件" }) as HTMLAnchorElement).href);
  expect(url.pathname).toBe("/api/researches/r/projects/p/download");
  expect(Object.fromEntries(url.searchParams)).toEqual({ revision: "v1", path: file.path });
  expect(new URL(String(request.mock.calls[1][0]), "https://example.org").searchParams.get("path")).toBe(
    file.path,
  );
  await click("引用此版项目");
  expect(ref.mock.calls[0][0].detail.references).toEqual([
    { kind: "project", project_id: "p", revision: "v1" },
  ]);
  expect(requests()).toEqual([]);
});

it("lets a follow-up attach the whole project without any standalone uploads", async () => {
  const onAdd = vi.fn();
  render(<DiscussionFiles study={study()} onAdd={onAdd} answering={false} close={vi.fn()} />);
  fireEvent.click(screen.getByRole("checkbox", { name: /完整项目/ }));
  await click("附到消息");
  expect(onAdd).toHaveBeenCalledWith({ references: [{ kind: "project", project_id: "p", revision: "v1" }] });
  expect(request).not.toHaveBeenCalled();
});

it("opens a calculation's exact project input without consulting a newer file or live path", async () => {
  const input = {
    name: "mount.R",
    kind: "project_file" as const,
    format: "text",
    size: file.size,
    path: "local/mount.R",
    sha256: "file-original",
    provenance: { project_file: { project_id: "p", revision: "v1", path: file.path, sha256: "file-original" } },
  };
  request
    .mockResolvedValueOnce(response(tree(project, [folder, file], [v2, project])))
    .mockResolvedValueOnce(response(content("x <- 3")));
  render(<CalculationInputs run={{ id: "run", research_id: "r", resolved_files: [input] }} />);
  expect(request).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "查看冻结输入" })).toBeTruthy();
  await click(file.path);
  expect(await screen.findByText("x <- 3")).toBeTruthy();
  expect(request.mock.calls[0][0]).toBe("/api/researches/r/projects/p?revision=v1");
  expect(screen.queryByRole("button", { name: "编辑文本" })).toBeNull();
});

it("does not show an unrelated file if the calculation's digest does not match", async () => {
  request.mockResolvedValueOnce(response(tree()));
  render(
    <ProjectReader
      research="r"
      project={project}
      initialFile={{ path: file.path, sha256: "wrong" }}
      close={vi.fn()}
    />,
  );
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    expect.stringContaining("查看冻结输入"),
  );
  expect(request).toHaveBeenCalledTimes(1);
});

it("keeps a historical citation read-only even when the workspace has a later edition", async () => {
  request
    .mockResolvedValueOnce(response(tree(project, [empty], [v2, project])))
    .mockResolvedValueOnce(response(content("", empty)));
  render(<ProjectReferenceReading research="r" project={project} />);
  await click("查看引用的项目");
  await click("empty.ini");
  expect(await screen.findByText("空文件")).toBeTruthy();
  expect(screen.queryByRole("button", { name: /编辑文本|恢复此版本|复制至其他研究|改名或移动/ })).toBeNull();
  expect(request.mock.calls[0][0]).toBe("/api/researches/r/projects/p?revision=v1");
});

it("uses an explicit head as the base for restoring an older directory and preserves original downloads", async () => {
  request
    .mockResolvedValueOnce(response(tree(v2, [], [v2, project])))
    .mockResolvedValueOnce(response(tree(project, [folder, file], [v2, project])))
    .mockResolvedValueOnce(response(v3))
    .mockResolvedValueOnce(response(tree(v3, [folder, file], [v3, v2, project])));
  const app = study(v2);
  render(<ProjectReader research="r" study={app} project={v2} close={vi.fn()} />);
  fireEvent.change(await screen.findByLabelText("项目版本"), { target: { value: "v1" } });
  await click("恢复此版本");
  expect(requests()).toEqual([]);
  await click("确认恢复");
  expect(await screen.findByText(/已保存为第 3 版/)).toBeTruthy();
  expect(requests()).toEqual([
    {
      path: "/api/researches/r/projects/p",
      body: {
        action: "restore",
        restore_revision: "v1",
        base_revision: "v2",
        operation_id: expect.any(String),
      },
    },
  ]);
  expect((await screen.findByRole("link", { name: "下载原始 ZIP" })).getAttribute("href")).toBe(
    "/api/researches/r/files/p/download",
  );
  expect(app.refresh).toHaveBeenCalledTimes(1);
});

it("uses the full current text and preserves a rejected edit instead of overwriting a concurrent change", async () => {
  const first = "x".repeat(19998) + "\r\n";
  request
    .mockResolvedValueOnce(response(tree()))
    .mockResolvedValueOnce(response(content(first, file, 20000)))
    .mockResolvedValueOnce(new Response(first + "end", { headers: { ETag: '"file-original"' } }))
    .mockResolvedValueOnce(
      response({ detail: "项目已有更新。请查看最新版本后再保存，本次没有覆盖任何文件。" }, 409),
    )
    .mockResolvedValueOnce(response(tree(project, [folder, file], [v2, project])));
  render(<ProjectReader research="r" project={project} study={study()} close={vi.fn()} />);
  fireEvent.change(await screen.findByLabelText("查找项目路径"), { target: { value: "类#1" } });
  await click(file.path);
  await click("编辑文本");
  const editor = (await screen.findByLabelText("编辑文件全文")) as HTMLTextAreaElement;
  expect(editor.value.endsWith("\nend")).toBe(true);
  fireEvent.change(editor, { target: { value: editor.value + "!" } });
  await click("保存为新版本");
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    expect.stringContaining("复制修改后的文本"),
  );
  expect(editor.value.endsWith("end!")).toBe(true);
  expect(requests()[0].body).toEqual({
    action: "edit",
    base_revision: "v1",
    operation_id: expect.any(String),
    path: file.path,
    text: first + "end!",
  });
  expect(screen.getByRole("button", { name: "保存为新版本" })).toHaveProperty("disabled", true);
  await click("取消");
  expect(await screen.findByLabelText("项目版本")).toHaveProperty("value", "v1");
  expect(screen.queryByRole("button", { name: "编辑文本" })).toBeNull();
  expect(requests()).toHaveLength(1);
});

it("keeps the editor closed on a page from a file with unverifiable full content", async () => {
  request
    .mockResolvedValueOnce(response(tree()))
    .mockResolvedValueOnce(response(content("first page", file, 20000)))
    .mockResolvedValueOnce(new Response("x".repeat(file.size), { headers: { ETag: '"wrong-file"' } }));
  render(<ProjectReader research="r" project={project} study={study()} close={vi.fn()} />);
  await click("脚本");
  await click("分 类#1&2.R");
  await click("编辑文本");
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    expect.stringContaining("未能核对完整文件"),
  );
  expect(screen.queryByLabelText("编辑文件全文")).toBeNull();
  expect(screen.getByRole("button", { name: "保存为新版本" })).toHaveProperty("disabled", true);
  expect(requests()).toEqual([]);
});

it("renames a folder, replaying precisely the same write after a lost receipt", async () => {
  request
    .mockResolvedValueOnce(response(tree()))
    .mockRejectedValueOnce(new TypeError("offline"))
    .mockResolvedValueOnce(response(v2))
    .mockResolvedValueOnce(response(tree(v2, [{ ...folder, path: "程序" }], [v2, project])));
  render(<ProjectReader research="r" project={project} study={study()} close={vi.fn()} />);
  await click("脚本");
  await click("改名或移动");
  fireEvent.change(screen.getByLabelText(/新路径/), { target: { value: "程序" } });
  await click("确认更改");
  expect(await screen.findByRole("alert")).toBeTruthy();
  await click("确认更改");
  expect(await screen.findByText(/已保存为第 2 版/)).toBeTruthy();
  expect(requests()).toHaveLength(2);
  expect(requests()[1]).toEqual(requests()[0]);
  expect(requests()[0].body).toMatchObject({
    action: "rename",
    base_revision: "v1",
    path: "脚本",
    new_path: "程序",
  });
});

it("copies exactly one selected historical file only after choosing another research and confirming", async () => {
  request
    .mockResolvedValueOnce(response(tree(project, [empty], [project, v2])))
    .mockResolvedValueOnce(response(content(null, empty)))
    .mockResolvedValueOnce(
      response([
        { id: "r", title: "当前" },
        { id: "t", title: "目标", updated_at: "2026-12-28" },
      ]),
    )
    .mockResolvedValueOnce(response({ ...project, id: "new", sha256: null }));
  render(<ProjectReader research="r" project={project} study={study(v2)} close={vi.fn()} />);
  await click("empty.ini");
  expect(await screen.findByText(/无法作为文本预览/)).toBeTruthy();
  expect(request).toHaveBeenCalledTimes(2);
  await click("复制至其他研究");
  const target = await screen.findByLabelText("目标研究");
  expect(screen.queryByRole("option", { name: /当前/ })).toBeNull();
  expect(screen.getByRole("button", { name: "确认复制" })).toHaveProperty("disabled", true);
  fireEvent.change(target, { target: { value: "t" } });
  expect(requests()).toEqual([]);
  await click("确认复制");
  await waitFor(() =>
    expect(requests()).toEqual([
      {
        path: "/api/researches/t/projects",
        body: {
          source_research_id: "r",
          project_id: "p",
          revision: "v1",
          path: "empty.ini",
          operation_id: expect.any(String),
        },
      },
    ]),
  );
  expect(await screen.findByText(/已将 empty.ini 复制到/)).toBeTruthy();
});
