// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { FileReader, FileShelf } from "./FileShelf";
import type { Study } from "../../shared/study";
import type { ProjectSummary } from "../../shared/api/projects";
import { RESEARCH_ATTACHMENT_EVENT } from "../../shared/ResearchElement";
import {
  filesApi,
  type FilePreview,
  type ResearchFile,
} from "../../shared/api/files";
vi.mock("../../shared/api/files", () => ({
  filesApi: {
    upload: vi.fn(),
    uploadArchive: vi.fn(),
    skipped: vi.fn(),
    preview: vi.fn(),
    sameValues: vi.fn(),
    prepared: vi.fn(),
    download: (research: string, id: string) => `/${research}/${id}/download`,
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
const setup = (files: ResearchFile[] = [], projects: ProjectSummary[] = []) => {
  const study = {
    server: { id: "r", files, projects },
    flush: vi.fn(async () => {}),
    refresh: vi.fn(async () => {}),
  } as unknown as Study;
  render(<FileShelf study={study} />);
  return study;
};
it("does not focus a reordered row even when the filename and first cell agree", async () => {
  vi.mocked(filesApi.preview).mockResolvedValueOnce(content({
    format:"csv", offset:0, columns:["code","value"], rows:[["a","2"],["a","0"]], total_rows:2,
  }));
  const expected={file_id:saved.id,sha256:saved.sha256,filename:saved.filename,
    number:2,columns:["code","value"],cells:["a","0"]};
  render(<FileReader reading={saved} research="r" row={2} expected={expected} close={vi.fn()} />);
  expect(await screen.findByText(/原表的版本或行序/)).toBeTruthy();
  expect(screen.queryByRole("button", {name: "引用整份文件"})).toBeNull();
  expect(document.querySelector('tr[aria-current="location"]')).toBeNull();
});
it("searches a private PDF and reads a located passage with an original page link", async () => {
  const file = {
    ...saved,
    filename: "参考文献.pdf",
    media_type: "application/pdf",
    purpose: "literature",
  } as const;
  const passage = {
    passage_id: "p3-b2",
    page: 3,
    visual_gap: true,
    page_label: "iv",
    text: `${"Previous context. ".repeat(25)}Observed definition.`,
  };
  vi.mocked(filesApi.prepared)
    .mockResolvedValueOnce({
      status: "ready",
      pages: [{ page: 3, visual_gap: true }, { page: 4 }],
      metadata: { status: "matched", fields: { title: "Verified title" } },
    })
    .mockResolvedValueOnce({
      status: "ready",
      total: 2,
      items: [
        passage,
        { ...passage, passage_id: "p4-b1", page: 4, page_label: "4", text: "Another definition." },
      ],
    })
    .mockResolvedValueOnce({
      status: "ready",
      passage,
    });
  setup([file]);
  fireEvent.click(screen.getByRole("button", { name: file.filename }));
  expect(await screen.findByText("Verified title")).toBeTruthy();
  expect(screen.getByRole("button", { name: "查看原页与授权" })).toBeTruthy();
  fireEvent.click(screen.getByText("有 1 页可能漏掉图表或文字"));
  expect(screen.getByRole("link", { name: "第 3 页" })).toHaveProperty("hash", "#page=3");
  fireEvent.change(screen.getByLabelText("搜索 PDF 文本"), {
    target: { value: "definition" },
  });
  fireEvent.click(screen.getByRole("button", { name: "搜索" }));
  expect(
    (await screen.findByText(/Observed definition/)).textContent?.length,
  ).toBeLessThan(160);
  expect(screen.getByRole("button", { name: "读取文件第 4 页段落" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "读取文件第 3 页段落（页标 iv）" }));
  expect(
    await screen.findByRole("link", { name: "打开原文件第 3 页" }),
  ).toHaveProperty("hash", "#page=3");
  expect(screen.getByText(/本页有部分内容未转成文字/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "核对本页图像" })).toBeTruthy();
  expect(filesApi.prepared).toHaveBeenLastCalledWith("r", "f1", {
    view: "passage",
    passage_id: "p3-b2",
  });
  expect(screen.getAllByText(/Observed definition/)).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: /第 3 页段落/, expanded: true }));
  expect(screen.queryByRole("link", { name: "打开原文件第 3 页" })).toBeNull();
  expect(screen.getByText(/Observed definition/).textContent?.length).toBeLessThan(160);
  fireEvent.change(screen.getByLabelText("搜索 PDF 文本"), { target: { value: "" } });
  expect(screen.queryByText(/Observed definition/)).toBeNull();
  expect(filesApi.prepared).toHaveBeenCalledTimes(3);
  expect(filesApi.preview).not.toHaveBeenCalled();
});
it("does not offer row lookup or same-value checks for a header-only table", async () => {
  vi.mocked(filesApi.preview).mockResolvedValueOnce(content({
    format: "csv", offset: 0, columns: ["code", "value"], rows: [], total_rows: 0,
  }));
  setup([saved]);
  fireEvent.click(screen.getByRole("button", { name: saved.filename }));
  await screen.findByRole("columnheader", { name: "code" });
  expect(screen.queryByLabelText("原表行号")).toBeNull();
  expect(screen.queryByText(/点选单元格/)).toBeNull();
  expect(screen.getByRole("link", { name: "下载原文件" })).toBeTruthy();
});
it("offers image inspection for an upload without requesting the image or permitting use", async () => {
  const image = { ...saved, filename:"图表.png", media_type:"image/png" };
  vi.mocked(filesApi.preview).mockResolvedValueOnce({ file:image, format:"image", offset:0 });
  setup([image]);
  fireEvent.click(screen.getByRole("button", { name:image.filename }));
  await screen.findByText(/可以在原图上选择/);
  expect(screen.getByRole("button", {name:"查看图片与授权"})).toBeTruthy();
  expect(screen.queryByText("只允许助手看选区")).toBeNull();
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
  expect(screen.getByRole("alert").textContent).toContain("超过 50 MiB");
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
it("compares literal cells across the file and opens the original nonconsecutive row", async () => {
  const common={format:"csv", columns:["key","coding"], total_rows:32};
  vi.mocked(filesApi.preview)
    .mockResolvedValueOnce(content({...common, offset:0, rows:[["k","yes"]]}))
    .mockResolvedValueOnce(content({...common, offset:30, rows:[["j","yes"],["k","no"]]}));
  vi.mocked(filesApi.sameValues).mockResolvedValueOnce(content({...common,offset:0,total_rows:2,
    row_numbers:[2,33],differing_columns:[1],rows:[["k","yes"],["k","no"]]}));
  const view=render(<FileReader reading={saved} research="r" row={2} close={() => {}} />);
  fireEvent.click(await screen.findByRole("button",{name:"k"}));
  expect(await screen.findByText(/coding存在差异/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button",{name:"第 33 行"}));
  await waitFor(()=>expect(view.container.querySelector('tr[aria-current="location"]')?.textContent).toContain("33kno"));
  expect(screen.getByRole("spinbutton")).toHaveProperty("value","33");
});

it("reads only the cited page, supports a manual cross-page lookup and identifies an absent row", async () => {
  const page = (offset: number) => content({
    format: "csv", offset, columns: ["原值"], total_rows: 32,
    rows: Array.from({length: Math.max(0, Math.min(30, 32 - offset))}, (_,i) => [String(offset + i + 2)]),
  });
  const preview = vi.mocked(filesApi.preview);
  preview.mockResolvedValueOnce(page(30)).mockResolvedValueOnce(page(0)).mockResolvedValueOnce(page(90));
  const view = render(<FileReader reading={saved} research="r" row={33} close={vi.fn()} />);
  const current = () => view.container.querySelector('tr[aria-current="location"] td')?.textContent;
  await waitFor(() => expect(current()).toBe("33"));
  expect(preview).toHaveBeenLastCalledWith("r","f1",30,1,undefined);
  expect(screen.getByLabelText("文件行分页").textContent).toContain("第 32–33 行");
  fireEvent.change(screen.getByRole("spinbutton"), {target:{value:"16"}});
  fireEvent.click(screen.getByText("定位"));
  await waitFor(() => expect(current()).toBe("16"));
  expect(preview).toHaveBeenLastCalledWith("r","f1",0,1,undefined);
  view.rerender(<FileReader key="missing" reading={saved} research="r" row={99} close={vi.fn()} />);
  await screen.findByText(/原表止于第 33 行/);
  expect(current()).toBeUndefined();
  expect(screen.getByRole("link", {name:"下载原文件"})).toBeTruthy();
});

it("keeps the displayed row range and page controls bound to the last successful read", async () => {
  setup([saved]);
  const page = (offset: number) =>
    content({
      format: "csv",
      offset,
      columns: ["原编码"],
      rows: [["000123.4500"]],
      total_rows: 64,
    });
  let rejectPage!: (cause: Error) => void;
  vi.mocked(filesApi.preview)
    .mockResolvedValueOnce(page(0))
    .mockImplementationOnce(
      () =>
        new Promise((_, reject) => {
          rejectPage = reject;
        }),
    )
    .mockResolvedValueOnce(page(30));
  fireEvent.click(screen.getByRole("button", { name: saved.filename }));
  const cell = await screen.findByRole("cell", { name: "000123.4500" });
  const next = screen.getByRole("button", { name: "下一页" });
  next.focus();
  fireEvent.click(next);
  expect(cell.isConnected).toBe(true);
  expect(screen.getByLabelText("文件行分页").textContent).toContain("第 2–31 行");
  rejectPage(new Error("连接中断"));
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    expect.stringContaining("连接中断"),
  );
  expect(screen.getByRole("alert").textContent).toContain("仍显示原页");
  expect(screen.getByRole("cell", { name: "000123.4500" })).toBe(cell);
  fireEvent.click(screen.getByRole("button", { name: "重试读取" }));
  expect(await screen.findByText(/第 32–61 行/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "下一页" })).toBe(next);
  expect(filesApi.preview).toHaveBeenLastCalledWith(
    "r",
    "f1",
    30,
    1,
    undefined,
  );
});
it("switches XLSX sheets and resets the row offset", async () => {
  const attach = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attach, { once: true });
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
  expect(attach).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "引用这张工作表" }));
  expect(attach.mock.calls[0][0].detail).toEqual({
    researchId: "r",
    references: [{ kind: "upload", file_id: "f1", sha256: saved.sha256, sheet: "来源表" }],
    intent: "ask",
  });
});
it("keeps the file picker selection separate from direct attachments", async () => {
  vi.mocked(filesApi.preview).mockResolvedValueOnce(content({
    format: "csv", offset: 0, columns: ["名称"], rows: [["Taba"]], total_rows: 1,
  }));
  render(<FileReader reading={saved} research="r" onSelectSheet={vi.fn()} close={vi.fn()} />);
  await screen.findByText("Taba");
  expect(screen.queryByRole("button", { name: "引用整份文件" })).toBeNull();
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

it("imports a ZIP once, explains skipped files and distinguishes repeated names", async () => {
  const archive = {
    id: "batch",
    filename: "资料.ZIP",
    sha256: "package",
    path: "初访/田野记录.csv",
    skipped_count: 1,
  };
  const members = [
    { ...saved, archive },
    { ...saved, id: "f2", archive: { ...archive, path: "复访/田野记录.csv" } },
  ];
  const project = {id:"p", filename:archive.filename, revision:"v1",generation:1,file_count:3,
    archive_id:archive.id,created_at:"now",size:12,sha256:archive.sha256};
  const study = setup(members, [project]);
  vi.mocked(filesApi.uploadArchive).mockResolvedValueOnce({
    project,
    files: members,
    skipped: [{ path: "run.R", reason: "未单独登记为表格或文献" }],
  });
  const zip = new File(["zip"], "资料.ZIP");
  fireEvent.change(screen.getByLabelText("选择上传文件"), {
    target: { files: [zip] },
  });
  expect(screen.getByLabelText("文件用途")).toHaveProperty("value", "auto");
  fireEvent.click(screen.getByRole("button", { name: "导入压缩包" }));
  expect(await screen.findByText(/run.R（未单独登记为表格或文献）/)).toBeTruthy();
  expect(screen.queryByText(/未保留原始 ZIP/)).toBeNull();
  expect(screen.getByRole("button", {name:/资料.ZIP.*3 个文件.*打开项目/})).toBeTruthy();
  expect(
    screen
      .getByRole("button", { name: /单独查看原件.*已导入 2 份/ })
      .getAttribute("aria-expanded"),
  ).toBe("false");
  expect(screen.queryByText("田野记录.csv")).toBeNull();
  expect(filesApi.skipped).not.toHaveBeenCalled();
  expect(filesApi.uploadArchive).toHaveBeenCalledWith(
    "r",
    zip,
    "auto",
    expect.any(String),
  );
  expect(filesApi.upload).not.toHaveBeenCalled();
  expect(study.refresh).toHaveBeenCalledTimes(1);
  fireEvent.change(screen.getByLabelText("查找上传文件"), {
    target: { value: "资料.ZIP" },
  });
  expect(screen.queryByText("田野记录.csv")).toBeNull();
  fireEvent.change(screen.getByLabelText("查找上传文件"), {
    target: { value: "复访" },
  });
  expect(screen.queryByRole("button", { name: /初访/ })).toBeNull();
  vi.mocked(filesApi.preview).mockResolvedValueOnce({
    ...content({ format: "csv", offset: 0, rows: [["002"]] }),
    file: members[1],
  });
  fireEvent.click(screen.getByRole("button", { name: /复访/ }));
  await waitFor(() =>
    expect(filesApi.preview).toHaveBeenCalledWith("r", "f2", 0, 1, undefined),
  );
});

it("distinguishes the original public archive, its source, and a member download", async () => {
  const url = "https://data.example/study/observations.zip";
  const file = {
    ...saved,
    archive: {
      id: "batch", filename: "observations.zip", path: "data/records.csv",
      sha256: "source", skipped_count: 1,
    },
    public_source: { url, final_url: url, size: 100, archive_file_id: "zip-original" },
  };
  vi.mocked(filesApi.preview).mockResolvedValueOnce({
    file, format: "csv", offset: 0, columns: ["ID"], rows: [["a"]], total_rows: 1,
  });
  setup([file]);
  const zip = screen.getByRole("link", { name: "下载原始 ZIP（含未导入文件）" });
  expect(screen.queryByText(/未保留原始 ZIP/)).toBeNull();
  expect(zip.getAttribute("href")).toBe("/r/zip-original/download");
  expect(zip.getAttribute("download")).toBe("observations.zip");
  fireEvent.click(screen.getByRole("button", { name: /observations.zip/ }));
  fireEvent.click(screen.getByRole("button", { name: /records.csv/ }));
  expect(await screen.findByText("来源 data.example")).toHaveProperty("title", url);
  const member = screen.getByRole("link", { name: "下载原文件" });
  expect(member.getAttribute("href")).toBe("/r/f1/download");
  expect(member.getAttribute("download")).toBe(saved.filename);
});

it("keeps separate imports, retrieves skipped paths only on demand, and puts unreadable originals first", async () => {
  const archive = {
    id: "receipt 1",
    filename: "资料.zip",
    path: "甲/表格.csv",
    sha256: "abc",
    skipped_count: 2,
  };
  setup([
    { ...saved, archive },
    {
      ...saved,
      id: "b",
      readable: false,
      read_error: "Bad data",
      archive: { ...archive, path: "乙/表格.csv" },
    },
    {
      ...saved,
      id: "c",
      archive: { ...archive, id: "receipt 2", skipped_count: 0 },
    },
  ]);
  expect(screen.getByRole("button", { name: /第 2 次/ })).toBeTruthy();
  expect(screen.getAllByText(/未保留原始 ZIP/)).toHaveLength(2);
  expect(screen.queryByRole("link", {name:/原始 ZIP/})).toBeNull();
  expect(screen.queryByRole("button", {name:/打开项目/})).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: /第 1 次.*1 份无法预览/ }),
  );
  const first = screen.getAllByRole("button", { name: /表格.csv/ })[0];
  expect(first.getAttribute("aria-label")).toContain("乙/表格.csv");
  expect(screen.queryByText("Bad data")).toBeNull();
  expect(filesApi.skipped).not.toHaveBeenCalled();
  vi.mocked(filesApi.skipped).mockResolvedValueOnce([
    { path: "未收录.png", reason: "不支持" },
  ]);
  fireEvent.click(screen.getByText("有 2 份文件未导入，查看原因"));
  await screen.findByText("未收录.png（不支持）");
  expect(filesApi.skipped).toHaveBeenCalledWith(
    "r",
    "receipt 1",
    expect.any(AbortSignal),
  );
  fireEvent.click(first);
  expect(screen.getByRole("link", { name: "下载原文件" })).toBeTruthy();
  expect(filesApi.preview).not.toHaveBeenCalled();
  expect(screen.getByText("Bad data").closest("details")?.open).toBe(false);
});

it("explains the network permission before importing reference PDFs only", () => {
  const study = {
    server: { id: "r", files: [], web_search_enabled: true },
  } as unknown as Study;
  render(<FileShelf study={study} />);
  fireEvent.change(screen.getByLabelText("选择上传文件"), {
    target: { files: [new File(["zip"], "资料.zip")] },
  });
  expect(screen.getByText(/不发送正文/)).toBeTruthy();
  fireEvent.change(screen.getByLabelText("文件用途"), {
    target: { value: "data" },
  });
  expect(screen.queryByText(/不发送正文/)).toBeNull();
  expect(filesApi.uploadArchive).not.toHaveBeenCalled();
});
