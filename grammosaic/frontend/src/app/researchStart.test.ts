// @vitest-environment jsdom
import { beforeEach, expect, it, vi } from "vitest";
import { beginResearch, stageFile, startRequest, type ResearchStart } from "./researchStart";
import { request } from "../shared/api/client";
import { filesApi, type ResearchFile } from "../shared/api/files";

vi.mock("../shared/api/client", async (orig) => ({
  ...(await orig<typeof import("../shared/api/client")>()),
  request: vi.fn(),
}));
vi.mock("../shared/api/files", () => ({ filesApi: { upload: vi.fn(), uploadArchive: vi.fn() } }));
const a = { id: "a", filename: "词表.csv", sha256: "a".repeat(64) } as ResearchFile;
const b = { ...a, id: "b", sha256: "b".repeat(64) };
const one = () => stageFile(new File(["data"], a.filename));
const research = { id: "study", version: 4, files: [a, b] };
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(request).mockResolvedValue(research);
  vi.mocked(filesApi.upload).mockResolvedValue(a);
});

it("previews files without starting an assistant and uses the chosen web setting", async () => {
  const first = startRequest(" ", false, [one()]);
  await beginResearch(first, vi.fn(), vi.fn());
  expect(first.create).toMatchObject({
    title: a.filename,
    start_discussion: false,
    web_search_enabled: false,
  });
  expect(vi.mocked(request).mock.calls.map((call) => call[0])).toEqual([
    "/researches",
    "/researches/study",
  ]);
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
  ).rejects.toThrow("材料架核对原件");
  expect(vi.mocked(request).mock.calls.some((c) => c[0].endsWith("/tasks"))).toBe(false);
});
