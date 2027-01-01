// @vitest-environment jsdom
import { beforeEach, expect, it, vi } from "vitest";
import { beginResearch, firstUpload, stageFile, startRequest, type ResearchStart } from "./researchStart";
import { ApiError, request } from "../shared/api/client";
import { filesApi, type ResearchFile } from "../shared/api/files";
import { acceptedUploads, archiveType, uploadProblem } from "../features/files/uploadOriginal";

vi.mock("../shared/api/client", async (orig) => ({
  ...(await orig<typeof import("../shared/api/client")>()),
  request: vi.fn(),
}));
vi.mock("../shared/api/files", () => ({ filesApi: { upload: vi.fn(), uploadArchive: vi.fn() } }));
const a = { id: "a", filename: "词表.csv", sha256: "a".repeat(64) } as ResearchFile;
const b = { ...a, id: "b", sha256: "b".repeat(64) };
const one = () => stageFile(new File(["data"], a.filename));
const research = { id: "study", version: 4, web_search_enabled: false, files: [a, b] };
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(request).mockResolvedValue(research);
  vi.mocked(filesApi.upload).mockResolvedValue(a);
});

const project = {id:"p", filename:"项目.zip", revision:"first", generation:1, size:10, sha256:"archive",
  created_at:"2026-12-12", file_count:366, archive_id:"batch"};

it.each([".tar.gz", ".TGZ", ".tar"])("opens the original %s project and retains its upload type", async (ext) => {
  const filename = "项目" + ext;
  const source = new File(["source"], filename);
  expect(acceptedUploads.split(",")).toContain(ext.toLowerCase());
  expect(uploadProblem(source)).toBeUndefined();
  expect(archiveType(filename)).toBe(ext.slice(1).toUpperCase());
  expect(uploadProblem(new File(["source"], "data.gz"))).toBeTruthy();
  const plan = startRequest("", false, [stageFile(source)]);
  const uploaded = { ...project, filename };
  vi.mocked(filesApi.uploadArchive).mockResolvedValue({ project: uploaded, files: [a], skipped: [] });
  vi.mocked(request).mockResolvedValue({ ...research, projects: [uploaded] });
  const saved = await beginResearch(plan, vi.fn(), vi.fn());
  expect(filesApi.uploadArchive).toHaveBeenCalledWith("study", source, "auto", plan.files[0].operation);
  expect(filesApi.upload).not.toHaveBeenCalled();
  expect(firstUpload(saved, plan)).toBe(project.id);
});

it.each([[], [a,b]].map(files => ({files})))(
  "uses just the pinned project even with $files.length separately indexed files",
  async ({files}) => {
    const plan = startRequest("检查复现流程", false, [stageFile(new File(["zip"],project.filename))]);
    vi.mocked(filesApi.uploadArchive).mockResolvedValue({project, files, skipped:[{path:"src/run.R",reason:"单独保留"}]});
    vi.mocked(request).mockResolvedValue({...research, files, projects:[project]});
    const saved = await beginResearch(plan,vi.fn(),vi.fn());
    const task = vi.mocked(request).mock.calls.find(([path]) => path.endsWith("/tasks"));
    expect(JSON.parse(task![1]!.body as string).references).toEqual([
      {kind:"project", project_id:"p", revision:"first"},
    ]);
    expect(firstUpload(saved,plan)).toBe("p");
  },
);

it("does not dispatch an archive using only a same-name member after its project is missing", async () => {
  const plan = startRequest("核对来源", false, [stageFile(new File(["zip"],project.filename))]);
  vi.mocked(filesApi.uploadArchive).mockResolvedValue({project,files:[a],skipped:[]});
  vi.mocked(request).mockResolvedValue({...research, projects:[{...project,id:"another"}]});
  await expect(beginResearch(plan,vi.fn(),vi.fn())).rejects.toThrow("未发送问题");
  expect(vi.mocked(request).mock.calls.some(([path]) => path.endsWith("/tasks"))).toBe(false);
});

it("previews files without claiming a title or starting an assistant and uses the chosen web setting", async () => {
  const first = startRequest(" ", false, [one()]);
  await beginResearch(first, vi.fn(), vi.fn());
  expect(first.create).not.toHaveProperty("title");
  expect(first.create).toMatchObject({
    start_discussion: false,
    web_search_enabled: false,
  });
  expect(vi.mocked(request).mock.calls.map((call) => call[0])).toEqual([
    "/researches",
    "/researches/study",
  ]);
});
it("does not carry the next file or the first question through a change of account", async () => {
  const exit = new AbortController();
  const pending = startRequest("请检查分组", false, [one(),one()]);
  vi.mocked(filesApi.upload).mockImplementationOnce(async () => {
    exit.abort();
    return a;
  });
  const saved = vi.fn();
  await expect(beginResearch(pending, saved, vi.fn(), exit.signal)).rejects.toMatchObject({name:"AbortError"});
  expect(filesApi.upload).toHaveBeenCalledOnce();
  expect(request).toHaveBeenCalledOnce();
  expect(saved.mock.calls.at(-1)?.[0].files[0].saved).toBeUndefined();
});
it("confirms individual uploads, then replays only a lost initial message receipt", async () => {
  const files = [one(), one()];
  let step = startRequest("核对差别", false, files);
  const submit = () =>
    beginResearch(
      step,
      (saved: ResearchStart) => {
        step = saved;
      },
      vi.fn(),
    );
  vi.mocked(filesApi.upload)
    .mockResolvedValueOnce(a)
    .mockRejectedValueOnce(new Error("timeout"))
    .mockResolvedValue(b);
  await expect(submit()).rejects.toThrow("问题还没有发送");
  expect(vi.mocked(request).mock.calls).toHaveLength(1);
  vi.mocked(request).mockResolvedValueOnce(research).mockRejectedValueOnce(new Error("unknown"));
  await expect(submit()).rejects.toThrow("unknown");
  expect(step.submission).toMatchObject({
    origin: "initial_question",
    expected_version: 4,
    references: [
      { file_id: "a", sha256: a.sha256 },
      { file_id: "b", sha256: b.sha256 },
    ],
  });
  await submit();
  const posts = vi.mocked(request).mock.calls.filter((c) => c[0].endsWith("tasks"));
  expect(posts.length).toBe(2);
  expect(posts[0][1]?.body).toBe(posts[1][1]?.body);
  expect(vi.mocked(filesApi.upload).mock.calls.map((c) => c[3])).toEqual([
    files[0].operation,
    files[1].operation,
    files[1].operation,
  ]);
  expect(vi.mocked(request).mock.calls.filter((c) => c[0] === "/researches")).toHaveLength(1);
});
it("only confirms creation when file bytes were lost on reload, then resumes the same operation", async () => {
  const picked = one();
  const original = startRequest("看看这张表", false, [picked]);
  let step: ResearchStart = { ...original, files: [{ ...picked, file: undefined }] };
  const resume = () =>
    beginResearch(
      step,
      (next) => {
        step = next;
      },
      vi.fn(),
    );
  await expect(resume()).rejects.toThrow("请重新选择");
  expect(step.id).toBe(research.id);
  expect(vi.mocked(request).mock.calls.map((c) => c[0])).toEqual(["/researches"]);
  expect(filesApi.upload).not.toHaveBeenCalled();
  step = { ...step, files: [picked] };
  await resume();
  expect(vi.mocked(request).mock.calls.filter((c) => c[0] === "/researches")).toHaveLength(1);
  expect(vi.mocked(filesApi.upload).mock.calls[0][3]).toBe(picked.operation);
  expect(step.submission?.references).toMatchObject([{ file_id: a.id }]);
});
it("does not substitute another file with the same name", async () => {
  vi.mocked(request).mockResolvedValue({ ...research, files: [b] });
  await expect(
    beginResearch(startRequest("这两项呢", false, [one()]), vi.fn(), vi.fn()),
  ).rejects.toThrow("“全部材料”的“文件”中核对原件");
  expect(vi.mocked(request).mock.calls.some((c) => c[0].endsWith("/tasks"))).toBe(false);
});

it("unlocks only a confirmed version rejection and uses fresh settings and a new operation", async () => {
  let step = startRequest("原问题", false, [one()]);
  const send = () => beginResearch(step, (saved) => { step = saved; }, vi.fn());
  const next = { ...research, version: 5, web_search_enabled: true };
  const changed = new ApiError(409, "different version", "research_version_changed");
  vi.mocked(request).mockResolvedValueOnce(research).mockResolvedValueOnce(research)
    .mockRejectedValueOnce(new ApiError(0, "offline"))
    .mockRejectedValueOnce(new ApiError(409, "other conflict", "conflict"))
    .mockRejectedValueOnce(changed).mockRejectedValueOnce(new ApiError(0, "read failed"))
    .mockResolvedValue(next);
  await expect(send()).rejects.toThrow("offline");
  const prior = step.submission!;
  await expect(send()).rejects.toThrow("other conflict");
  expect(step.submission).toBe(prior);
  await expect(send()).rejects.toThrow("read failed");
  expect(step.submission).toBeUndefined();
  expect(step.id).toBe(research.id);
  await expect(send()).rejects.toThrow("请核对当前设置");
  expect(step.retry).toMatchObject({ web: true, version: 5 });
  step.retry!.question = "仅核对这批记录";
  const latest = { ...next, version: 6, web_search_enabled: false };
  vi.mocked(request).mockResolvedValue(latest);
  await expect(send()).rejects.toThrow("请核对当前设置");
  expect(step.retry).toMatchObject({ web: false, version: 6 });
  expect(step.submission).toBeUndefined();
  await send();
  expect(step.submission).toMatchObject({
    expected_version: 6, question: "仅核对这批记录", references: prior.references,
  });
  expect(step.submission?.operation_id).not.toBe(prior.operation_id);
  expect(step.create.question).toBe("原问题");
  expect(filesApi.upload).toHaveBeenCalledOnce();
  expect(vi.mocked(request).mock.calls.filter(([path]) => path.endsWith("/tasks"))).toHaveLength(4);
});
