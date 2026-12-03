// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { FileShelf } from "./FileShelf";
import type { Study } from "../../shared/study";
import {
  filesApi,
  type FilePreview,
  type ResearchFile,
} from "../../shared/api/files";
vi.mock("../../shared/api/files", () => ({
  filesApi: {
    upload: vi.fn(),
    preview: vi.fn(),
    prepared: vi.fn(),
    download: () => "/download",
    original: (_research: string, _file: string, page?: number) =>
      page ? `/original#page=${page}` : "/original",
  },
}));
const saved: ResearchFile = {
  id: "f1",
  filename: "田野记录.csv",
  purpose: "data",
  media_type: "text/csv",
  size: 10,
  sha256: "sha",
  created_at: "now",
  readable: true,
  read_error: null,
};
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
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});
const content = (value: Omit<FilePreview, "file">): FilePreview => ({
  file: saved,
  ...value,
});
const setup = (files: ResearchFile[] = []) => {
  const study = {
    server: { id: "r", files },
    flush: vi.fn(async () => {}),
    refresh: vi.fn(async () => {}),
  } as unknown as Study;
  render(<FileShelf study={study} />);
  return study;
};
it("searches a private PDF and reads a located passage with an original page link", async () => {
  const file = { ...saved, filename: "参考文献.pdf", media_type: "application/pdf", purpose: "literature" } as const;
  const passage = {
    passage_id: "p3-b2", page: 3, page_label: "iv",
    text: `${"Previous context. ".repeat(25)}Observed definition.`,
  };
  vi.mocked(filesApi.prepared).mockResolvedValueOnce({
    status: "ready",
    metadata: { status: "matched", fields: { title: "Verified title" } },
  }).mockResolvedValueOnce({
    status: "ready", total: 1, items: [passage],
  }).mockResolvedValueOnce({
    status: "ready", passage,
  });
  setup([file]);
  fireEvent.click(screen.getByRole("button", { name: file.filename }));
  expect(await screen.findByText("Verified title")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("搜索 PDF 文本"), { target: { value: "definition" } });
  fireEvent.click(screen.getByRole("button", { name: "搜索" }));
  expect((await screen.findByText(/Observed definition/)).textContent?.length).toBeLessThan(160);
  fireEvent.click(await screen.findByRole("button", { name: "读取第 iv 页段落" }));
  expect(await screen.findByRole("link", { name: "打开原文件第 3 页" })).toHaveProperty(
    "hash", "#page=3",
  );
  expect(filesApi.prepared).toHaveBeenLastCalledWith("r", "f1", {
    view: "passage", passage_id: "p3-b2",
  });
  expect(filesApi.preview).not.toHaveBeenCalled();
});
it("infers PDF purpose, lets users choose, preserves operation identity on retry and refreshes shared study", async () => {
  const study = setup();
  vi.mocked(filesApi.upload)
    .mockRejectedValueOnce(new Error("连接中断"))
    .mockResolvedValueOnce({ ...saved, filename: "参考文献.pdf" });
  const file = new File(["pdf"], "参考文献.pdf", { type: "application/pdf" });
  fireEvent.change(screen.getByLabelText("选择上传文件"), {
    target: { files: [file] },
  });
  expect((screen.getByLabelText("文件用途") as HTMLSelectElement).value).toBe(
    "literature",
  );
  fireEvent.change(screen.getByLabelText("文件用途"), {
    target: { value: "data" },
  });
  fireEvent.click(screen.getByRole("button", { name: "确认上传" }));
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "连接中断",
  );
  fireEvent.click(screen.getByRole("button", { name: "确认上传" }));
  await waitFor(() => expect(study.refresh).toHaveBeenCalledTimes(1));
  const calls = vi.mocked(filesApi.upload).mock.calls;
  expect(calls[0]).toEqual(["r", file, "data", expect.any(String)]);
  expect(calls[1]).toEqual(calls[0]);
  expect(study.flush).toHaveBeenCalledTimes(2);
});
it("rejects oversized files without uploading", () => {
  setup();
  const file = new File(["x"], "large.csv");
  Object.defineProperty(file, "size", { value: 50 * 1024 ** 2 + 1 });
  fireEvent.change(screen.getByLabelText("选择上传文件"), {
    target: { files: [file] },
  });
  expect(screen.getByRole("alert").textContent).toContain("超过 50 MB");
  expect(filesApi.upload).not.toHaveBeenCalled();
});
it("previews actual rows and follows server-provided text offsets", async () => {
  setup([saved, { ...saved, id: "text", filename: "笔记.md" }]);
  vi.mocked(filesApi.preview).mockResolvedValueOnce(
    content({
      format: "csv",
      offset: 0,
      columns: ["语言", "记录"],
      rows: [["甲", "原值"]],
      total_rows: 1,
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: saved.filename }));
  expect(await screen.findByRole("cell", { name: "原值" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "关闭窗口" }));
  vi.mocked(filesApi.preview)
    .mockResolvedValueOnce(
      content({
        format: "text",
        offset: 0,
        text: "第一段",
        next_offset: 30,
      }),
    )
    .mockResolvedValueOnce(
      content({
        format: "text",
        offset: 30,
        text: "第二段",
        next_offset: null,
      }),
    );
  fireEvent.click(screen.getByRole("button", { name: "笔记.md" }));
  expect(await screen.findByText("第一段")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "下一段" }));
  expect(await screen.findByText("第二段")).toBeTruthy();
  expect(filesApi.preview).toHaveBeenLastCalledWith(
    "r",
    "text",
    30,
    1,
    undefined,
  );
});
it("keeps the displayed row range and page controls bound to the last successful read", async () => {
  setup([saved]);
  const page = (offset: number) => content({
    format: "csv", offset, columns: ["原编码"], rows: [["000123.4500"]], total_rows: 64,
  });
  let rejectPage!: (cause: Error) => void;
  vi.mocked(filesApi.preview)
    .mockResolvedValueOnce(page(0))
    .mockImplementationOnce(() => new Promise((_, reject) => { rejectPage = reject; }))
    .mockResolvedValueOnce(page(30));
  fireEvent.click(screen.getByRole("button", { name: saved.filename }));
  const cell = await screen.findByRole("cell", { name: "000123.4500" });
  const next = screen.getByRole("button", { name: "下一页" });
  next.focus();
  fireEvent.click(next);
  expect(cell.isConnected).toBe(true);
  expect(screen.getByLabelText("文件行分页").textContent).toContain("1–30");
  rejectPage(new Error("连接中断"));
  expect(await screen.findByRole("alert")).toHaveProperty("textContent", expect.stringContaining("连接中断"));
  expect(screen.getByRole("alert").textContent).toContain("仍显示原页");
  expect(screen.getByRole("cell", { name: "000123.4500" })).toBe(cell);
  fireEvent.click(screen.getByRole("button", { name: "重试读取" }));
  expect(await screen.findByText(/31–60/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "下一页" })).toBe(next);
  expect(filesApi.preview).toHaveBeenLastCalledWith("r", "f1", 30, 1, undefined);
});
it("switches XLSX sheets and resets the row offset", async () => {
  setup([{ ...saved, filename: "语言.xlsx" }]);
  vi.mocked(filesApi.preview)
    .mockResolvedValueOnce(
      content({
        format: "xlsx",
        offset: 0,
        columns: ["名称"],
        rows: [["第一页"]],
        sheets: ["语言表", "来源表"],
        sheet: "语言表",
      }),
    )
    .mockResolvedValueOnce(
      content({
        format: "xlsx",
        offset: 0,
        columns: ["出处"],
        rows: [["第二页"]],
        sheets: ["语言表", "来源表"],
        sheet: "来源表",
      }),
    );
  fireEvent.click(screen.getByRole("button", { name: "语言.xlsx" }));
  expect(await screen.findByRole("cell", { name: "第一页" })).toBeTruthy();
  fireEvent.change(screen.getByLabelText("工作表"), {
    target: { value: "来源表" },
  });
  expect(await screen.findByRole("cell", { name: "第二页" })).toBeTruthy();
  expect(filesApi.preview).toHaveBeenLastCalledWith("r", "f1", 0, 1, "来源表");
});
it("disables file and purpose changes during an upload", async () => {
  setup();
  let complete!: (file: ResearchFile) => void;
  vi.mocked(filesApi.upload).mockReturnValueOnce(
    new Promise((resolve) => {
      complete = resolve;
    }),
  );
  fireEvent.change(screen.getByLabelText("选择上传文件"), {
    target: { files: [new File(["x"], "数据.csv")] },
  });
  fireEvent.click(screen.getByRole("button", { name: "确认上传" }));
  await waitFor(() => expect(filesApi.upload).toHaveBeenCalled());
  expect(
    (screen.getByLabelText("文件用途") as HTMLSelectElement).disabled,
  ).toBe(true);
  expect(
    (screen.getByLabelText("选择上传文件") as HTMLInputElement).disabled,
  ).toBe(true);
  complete(saved);
  expect(await screen.findByRole("status")).toHaveProperty(
    "textContent",
    `已上传 ${saved.filename}`,
  );
});
