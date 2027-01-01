// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ProgressReport } from "../../shared/api/report";
import type { ReportHandover } from "../../shared/api/reportHandover";
import { ReportDownload } from "./ReportDownload";
import { contentsOf, readingCopy } from "./readingCopy";
import { loadExportFont } from "./offlineFont";

// These fetch assertions concern access to a study and its attachments.
// The static font request is tested separately in offlineFont.test.ts.
vi.mock("./offlineFont", async (original) => ({
  ...await original<typeof import("./offlineFont")>(),
  loadExportFont: vi.fn(async () => "data:font/woff2;base64,d09GMmFiYw=="),
}));

const chart =
  '<details id="report-chart-data-1"><a download="曲线.csv" href="data:text/csv,' +
  encodeURIComponent('n,detail\r\n1,"x,\ny"') +
  '">数据</a></details>';
const saved = (id: string, html: string) =>
  ({
    id,
    title: "我的报告",
    created_at: "2026-12-01T16:00:00Z",
    html,
    research_id: "x",
  }) as ProgressReport;
const download = vi.fn().mockReturnValue("blob:report");
const release = vi.fn();
const save = vi.fn();
const button = (name: string) => screen.getByRole("button", { name }) as HTMLButtonElement;
const exported = () =>
  new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = reject;
    reader.readAsText(download.mock.calls[0][0]);
  });

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  vi.stubGlobal(
    "URL",
    Object.assign(class extends URL {}, {
      createObjectURL: download,
      revokeObjectURL: release,
    }),
  );
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    save(this.download);
  });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

it("distinguishes same-name data by the actual figure number in this edition", () => {
  const html = [3, 1]
    .map(
      (number) =>
        `<div class="report-figure"><p class="figure-number">图 ${number}</p><figure>${chart}</figure></div>`,
    )
    .join("");
  expect(contentsOf(html).attachments.map((a) => [a.filename, a.purpose])).toEqual([
    ["曲线.csv", "图 3 的绘图数据"],
    ["曲线.csv", "图 1 的绘图数据"],
  ]);
});

it("identifies recoverable rows and possible originals inside archives only for that download", async () => {
  const original = "<h1>材料覆盖</h1>" + chart +
    '<p class="report-attachment"><a download="run.ZIP" href="data:application/zip;base64,UEsDBA==">项目</a></p>';
  render(<ReportDownload report={saved("bundle", original)} />);
  fireEvent.click(button("下载报告"));
  await waitFor(() => expect(button("下载阅读副本").disabled).toBe(false));
  expect(screen.queryByText(/压缩包还可能包含上传原件/)).toBeNull();
  fireEvent.click(screen.getByRole("radio", { name: /交付原件/ }));
  expect(screen.getByText(/明细表可能还原原始记录.*压缩包还可能包含上传原件/)).toBeTruthy();
  fireEvent.click(screen.getByRole("radio", { name: /阅读副本/ }));
  expect(screen.queryByText(/压缩包还可能包含上传原件/)).toBeNull();
});

it("holds the selected edition and requires an explicit choice to include original data", async () => {
  const original = "<h1>40 种</h1>" + chart;
  const { rerender } = render(
    <ReportDownload report={saved("v1", original)} distinction="列表第 2 份" />,
  );
  fireEvent.click(button("下载报告"));
  rerender(<ReportDownload report={saved("v2", "<h1>37 种</h1>")} />);
  await waitFor(() => expect(button("下载阅读副本").disabled).toBe(false));
  expect(screen.getByRole("radio", { name: /阅读副本/ })).toHaveProperty("checked", true);
  fireEvent.click(screen.getByRole("radio", { name: /交付原件/ }));
  expect(screen.getByText("1 行 × 2 列")).toBeTruthy();
  expect(screen.getByText("绘图数据")).toBeTruthy();
  expect(screen.getByText(/明细表可能还原原始记录/)).toBeTruthy();
  expect(screen.queryByText(/压缩包还可能包含上传原件/)).toBeNull();
  vi.useFakeTimers();
  fireEvent.click(button("下载交付原件"));
  vi.advanceTimersByTime(1000);
  vi.useRealTimers();
  expect(save).toHaveBeenCalledWith(expect.stringContaining("列表第 2 份-交付原件.html"));
  expect(release).toHaveBeenCalledWith("blob:report");
  expect(await exported()).toBe(original);
  fireEvent.click(button("下载报告"));
  await waitFor(() => expect(button("下载阅读副本").disabled).toBe(false));
  expect(screen.queryByRole("radio")).toBeNull();
});

it.each(["阅读副本", "交付原件"])("bundles offline text in the chosen %s without changing the saved edition", async (kind) => {
  const source = "<!doctype html><html><head></head><body><h1>研究标题</h1>" + chart + "</body></html>";
  const report = saved("font", source);
  render(<ReportDownload report={report} />);
  fireEvent.click(button("下载报告"));
  await waitFor(() => expect(button("下载阅读副本").disabled).toBe(false));
  if (kind === "交付原件") fireEvent.click(screen.getByRole("radio", { name: /交付原件/ }));
  fireEvent.click(button("下载" + kind));
  const result = await exported();
  expect(result).toContain("data:font/woff2;base64,d09GMmFiYw==");
  expect(result.includes("data:text/csv")).toBe(kind === "交付原件");
  expect(report.html).toBe(source);
});

it("keeps saving available with an explicit local font fallback", async () => {
  vi.mocked(loadExportFont).mockResolvedValueOnce("");
  render(<ReportDownload report={saved("no-face", "<p>研究</p>")} />);
  fireEvent.click(button("下载报告"));
  expect(await screen.findByText(/已安装中文字体/)).toBeTruthy();
  await waitFor(() => expect(button("下载阅读副本").disabled).toBe(false));
  fireEvent.click(button("下载阅读副本"));
  expect(await exported()).not.toContain("data:font/");
});

it("gives a single file without data and keeps the choice open after a save failure", async () => {
  render(<ReportDownload report={saved("a", "<p>19 种语言</p>")} />);
  fireEvent.click(button("下载报告"));
  await waitFor(() => expect(button("下载阅读副本").disabled).toBe(false));
  expect(screen.queryByRole("radio")).toBeNull();
  download.mockImplementationOnce(() => {
    throw new Error("browser");
  });
  fireEvent.click(button("下载阅读副本"));
  expect(screen.getByRole("alert").textContent).toContain("重新尝试");
  download.mockClear();
  fireEvent.click(button("下载阅读副本"));
  expect(await exported()).toContain("19 种语言");
  expect(save).toHaveBeenCalledTimes(1);
});

it("never silently downloads an embedded document or an unreadable edition", async () => {
  const { rerender } = render(
    <ReportDownload report={saved("a", '<iframe srcdoc="private"></iframe>')} />,
  );
  fireEvent.click(button("下载报告"));
  expect((await screen.findByRole("alert")).textContent).toContain("未生成阅读副本");
  expect(button("下载阅读副本").disabled).toBe(true);
  expect(screen.getByRole("radio", { name: /交付原件/ })).toHaveProperty("checked", false);
  fireEvent.click(button("取消"));
  rerender(<ReportDownload report={saved("b", "")} />);
  fireEvent.click(button("下载报告"));
  expect(screen.getByRole("alert").textContent).toContain("无法读取");
  expect(button("下载阅读副本").disabled).toBe(true);
  expect(download).not.toHaveBeenCalled();
});

it("retains visible numbers, references and pixels without data, hidden fields or owner-only links", async () => {
  const html =
    '<h1 data-trace="private">原来的 40 种</h1><p id="private-key">13/21 (61.9%)</p>' +
    '<a href="#private-key">依据</a><a href="https://doi.org/10.1/abc">出处</a>' +
    '<a href="/api/researches/private/data">材料</a><p hidden>private-rows</p>' +
    '<p style="display:none">private</p><p aria-hidden="true">private</p>' +
    '<script>private</script><!--private--><svg id="private"><text>位置</text></svg>' +
    '<details><summary>计算</summary>private</details><div id="calculation-sources">private</div>' +
    '<a class="report-note-call" href="#report-notes">[附件 1]</a>' +
    '<section id="report-notes"><details class="report-fold"><summary>原表</summary>释义</details></section>' +
    chart;
  const pixels = vi.fn().mockResolvedValue("data:image/png;base64,YQ==");
  const copy = await readingCopy(html, "日期", pixels);
  const doc = new DOMParser().parseFromString(copy, "text/html");
  expect(pixels).toHaveBeenCalledOnce();
  expect(doc.head.querySelector("style")?.textContent).toMatch(/@page\s*\{\s*size:\s*A4/);
  expect(doc.images[0].src).toBe("data:image/png;base64,YQ==");
  expect(doc.querySelector("a[href^='#']")?.getAttribute("href")).toBe("#passage-1");
  expect(doc.getElementById("passage-1")?.textContent).toContain("13/21 (61.9%)");
  expect(doc.body.textContent).toContain("[注 1]");
  expect(doc.body.textContent).toContain("释义");
  expect(copy).toContain("https://doi.org/10.1/abc");
  expect(copy).not.toMatch(
    /private|data:text|data-trace|曲线\.csv|<svg|<details|<script|\/api\/researches/,
  );
  expect(contentsOf(copy).attachments).toEqual([]);
  expect(contentsOf(html).attachments[0]).toMatchObject({ rows: 1, columns: 2 });
  expect(
    contentsOf('<a download="test.csv" href="data:text/csv,%22x">csv</a>').attachments[0].rows,
  ).toBeUndefined();
  await expect(readingCopy(chart, "日期")).rejects.toThrow();
  await expect(readingCopy('<img src="https://invalid.example/a.png"/>', "日期")).rejects.toThrow();
  await expect(readingCopy(html, "日期", async () => "data:text/csv,X")).rejects.toThrow();
});

it("explains omitted attachments beside their captions without disclosing filenames", async () => {
  const html =
    '<section id="report-notes"><details><summary>附件 1</summary>' +
    '<p class="report-attachment">两次比较共用的63种语言全名单。' +
    '<a download="private.csv" href="data:text/csv,private-rows">下载 private.csv</a></p>' +
    '<p class="report-attachment" hidden>private note<a download="x">下载</a></p>' +
    '</details></section>';
  const copy = await readingCopy(html, "日期");
  const note = new DOMParser().parseFromString(copy, "text/html").querySelector(".report-attachment");
  expect(note?.textContent).toMatch(/63种语言全名单.*副本未附.*同版报告.*下载报告.*交付原件/);
  expect(copy).not.toMatch(/private|data:text|download=/);
  expect(contentsOf(copy).attachments).toEqual([]);
});

it("keeps shared conditions reachable in both directions without carrying hidden text into the copy", async () => {
  const html =
    '<section><div class="judgment-basis" id="report-basis-1">' +
    '<span id="trip-1" class="citation-location"></span><a class="citation-return" style="display:none" href="#origin-1">private</a>' +
    '<span id="trip-2" class="citation-location"></span><a class="citation-return" style="display:none" href="#origin-2">private</a>' +
    '<p class="judgment-limit">每种语言只计一次。</p></div>' +
    '<figure aria-describedby="figure-reading-1"><figcaption>两组</figcaption></figure>' +
    '<div id="figure-reading-1" class="figure-reading"><table class="comparison-results">' +
    '<tr><th scope="row">计数</th><td>20/88</td></tr></table>' +
    '<p class="basis-links"><a id="origin-1" href="#trip-1">说明 1</a></p></div>' +
    '<p class="basis-links"><a id="origin-2" href="#trip-2">说明 1</a></p></section>';
  const copy = await readingCopy(html, "日期");
  expect(copy).not.toMatch(/private|origin-1|trip-1|figure-reading-1/);
  const doc = new DOMParser().parseFromString(copy, "text/html");
  const links = doc.querySelectorAll<HTMLAnchorElement>(".basis-links a");
  expect(links).toHaveLength(2);
  for (const link of links) {
    const stop = doc.getElementById(link.getAttribute("href")!.slice(1))!;
    expect(stop.closest(".judgment-basis")?.textContent).toContain("每种语言只计一次");
    expect(stop.nextElementSibling?.textContent).toBe("返回正文");
    expect(stop.nextElementSibling?.getAttribute("href")).toBe("#" + link.id);
  }
  const data = doc.querySelector("figure")!.getAttribute("aria-describedby")!;
  expect(doc.getElementById(data)?.querySelector("td")?.textContent).toBe("20/88");
  expect(doc.querySelector(".comparison-results th")?.getAttribute("scope")).toBe("row");
});


it("keeps cited methods with every use, excluding the underlying work and hidden attachments", async () => {
  const entry = '<p class="method-heading">方法依据</p><ol>' +
    '<li><a href="https://doi.org/10.1/article">Author (2026)</a> <span>适用条件</span></li></ol>';
  const uses = (items: string) =>
    '<aside class="result-reading"><p>仅限共同样本</p><details class="reading-check">' +
    '<summary>核对计算</summary><div class="reading-entry"><p>private result</p>' +
    items + '</div></details></aside>';
  const doc = new DOMParser().parseFromString(
    await readingCopy(
      uses(entry) + uses(entry + entry + entry.replace("适用条件", "计算方法")) +
      '<details>' + entry.replace("Author", "hidden") + "</details>", "日期",
    ),
    "text/html",
  );
  expect(doc.querySelectorAll("a[href='https://doi.org/10.1/article']")).toHaveLength(2);
  expect(doc.body.textContent).not.toMatch(/private|hidden/);
  const notes = doc.querySelectorAll("aside");
  expect(notes[0].textContent).toContain("仅限共同样本方法依据 [1]");
  expect(notes[1].textContent).toContain("方法依据 [1] [2]");
  for (const link of doc.querySelectorAll<HTMLAnchorElement>("aside a"))
    expect(doc.getElementById(link.hash.slice(1))?.textContent).toContain("Author (2026)");
});

const published: ProgressReport = {
  ...saved("first/one", "<p>第一版</p>"), publication: "published", research_id: "r#1",
  edition: { work_id: "work", editor: "researcher", number: 1 },
};
const attachment = {
  key: "a", step: "step-01", role: "输入", label: "语言.csv", size: 30,
  sha256: "a".repeat(64), available: true, selectable: true, reason: "", preview: "<i>文本</i>",
};
const manifest: ReportHandover = {
  edition_sha256: "b".repeat(64), fingerprint: "c".repeat(64),
  limitations: ["部分材料需另行取得"], sections: [{ title: "样本成员", rows: 52 }],
  runs: [{ step: "step-01", title: "计算样本", status: "已完成", language: "R", limitations: ["未保存软件包"] }],
  items: [
    attachment,
    { ...attachment, key: "b", step: "step-02", label: "成员.csv" },
    { ...attachment, key: "c", sha256: "d".repeat(64), label: "分析.R", role: "程序" },
    { ...attachment, key: "d", sha256: "", label: "原文", selectable: false, reason: "无转交许可", preview: "" },
  ],
};
const handoverPath = "/api/researches/r%231/reports/first%2Fone/handover";
const zip = () => new Response("example", { headers: { "Content-Type": "application/zip" } });
const choose = (name: RegExp) => fireEvent.click(screen.getByRole("radio", { name }));
const check = (name: RegExp) => screen.getByRole("checkbox", { name }) as HTMLInputElement;

it("distinguishes visible values from a separately embedded project when changing download formats", async () => {
  const html = '<table><tr><th>原码</th><td>08</td></tr></table>' +
    '<p class="report-attachment"><a download="project" href="data:application/zip;base64,UEsDBA==">项目</a></p>';
  const fetch = vi.fn().mockResolvedValueOnce(Response.json(manifest));
  vi.stubGlobal("fetch", fetch);
  render(<ReportDownload report={{ ...published, html }} />);
  fireEvent.click(button("下载报告"));
  expect(await screen.findByText(/正文表格仍可能保留原值/)).toBeTruthy();
  choose(/复算项目/);
  await screen.findByText("语言.csv");
  fireEvent.click(check(/语言.csv/));
  fireEvent.click(check(/我已审阅/));
  choose(/交付原件/);
  expect(screen.getByText(/未列出包内文件/)).toBeTruthy();
  expect(screen.getByText(/逐层核对.*勾选不影响这里的附件/)).toBeTruthy();
  choose(/阅读副本/);
  expect(screen.queryByText(/逐层核对/)).toBeNull();
  fireEvent.click(button("下载阅读副本"));
  const copy = await exported();
  expect(copy).toContain("<td>08</td>");
  expect(copy).not.toMatch(/UEsDBA|application\/zip|download=/);
  expect(fetch).toHaveBeenCalledOnce();
});

it("offers additional downloads only for published editions and fetches only on demand", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json(manifest)).mockResolvedValueOnce(zip());
  vi.stubGlobal("fetch", fetch);
  const view = render(<ReportDownload report={published} />);
  for (const report of [{ ...published, publication: "draft" as const }, { ...published, edition: null }]) {
    view.rerender(<ReportDownload report={report} />);
    fireEvent.click(button("下载报告"));
    await waitFor(() => expect(button("下载阅读副本").disabled).toBe(false));
    expect(screen.queryByText("复算项目")).toBeNull();
    expect(screen.queryByText("补充材料")).toBeNull();
    fireEvent.click(button("取消"));
  }
  view.rerender(<ReportDownload report={published} />);
  fireEvent.click(button("下载报告"));
  view.rerender(<ReportDownload report={{ ...published, id: "second" }} />);
  choose(/交付原件/);
  expect(fetch).not.toHaveBeenCalled();
  choose(/补充材料/);
  expect(await screen.findByText(/样本成员.*52 行/)).toBeTruthy();
  expect(screen.getByText(/原值或受限资料.*请勿直接转交/)).toBeTruthy();
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(fetch.mock.calls[0][0]).toBe(handoverPath);
  fireEvent.click(button("下载补充材料"));
  await waitFor(() => expect(save).toHaveBeenCalledWith("补充材料-第1版-bbbbbbbbbbbb.zip"));
  expect(fetch.mock.calls[1][0]).toBe(handoverPath);
  expect(fetch.mock.calls[1][1].method).toBe("POST");
  expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({
    kind: "supplement", fingerprint: manifest.fingerprint, selected: [], confirmation: false,
  });
});

it("allows a gap list without files and requires fresh confirmation after a change", async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json(manifest)).mockResolvedValueOnce(zip())
    .mockResolvedValueOnce(Response.json(manifest)).mockResolvedValueOnce(zip());
  vi.stubGlobal("fetch", fetch);
  render(<ReportDownload report={published} />);
  fireEvent.click(button("下载报告"));
  choose(/复算项目/);
  await screen.findByText("语言.csv");
  expect(screen.getByRole("group", { name: "逐步复核材料" })).toBeTruthy();
  expect(screen.getByText(/若助手答复另附独立复算包.*下载链接另行取回/)).toBeTruthy();
  expect(screen.getByText("有 1 项受限或无法提供。")).toBeTruthy();
  expect(screen.getByText(/即使选齐其余文件.*无法复跑/)).toBeTruthy();
  expect(screen.getAllByRole("checkbox")).toHaveLength(3);
  expect(check(/原文/).disabled).toBe(true);
  expect(check(/语言.csv.*成员.csv/).checked).toBe(false);
  fireEvent.click(button("下载缺口清单"));
  await waitFor(() => expect(save).toHaveBeenCalledOnce());
  expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({
    kind: "project", fingerprint: manifest.fingerprint, selected: [], confirmation: false,
  });
  fireEvent.click(button("下载报告"));
  choose(/复算项目/);
  await screen.findByText("语言.csv");
  fireEvent.click(screen.getAllByText("核对文件")[0]);
  expect(screen.getAllByText("<i>文本</i>")[0].tagName).toBe("PRE");
  fireEvent.click(check(/语言.csv/));
  expect(button("下载复算项目").disabled).toBe(true);
  fireEvent.click(check(/我已审阅/));
  fireEvent.click(check(/分析.R/));
  expect(check(/我已审阅/).checked).toBe(false);
  expect(button("下载复算项目").disabled).toBe(true);
  fireEvent.click(check(/分析.R/));
  fireEvent.click(check(/我已审阅/));
  fireEvent.click(button("下载复算项目"));
  await waitFor(() => expect(save).toHaveBeenCalledWith("复算项目-第1版-bbbbbbbbbbbb.zip"));
  expect(JSON.parse(fetch.mock.calls[3][1].body)).toEqual({
    kind: "project", fingerprint: manifest.fingerprint, selected: ["a", "b"], confirmation: true,
  });
});

it("distinguishes missing files from files awaiting selection", async () => {
  const plan = { ...manifest, limitations: [], items: [attachment] };
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(Response.json(plan)));
  render(<ReportDownload report={published} />);
  fireEvent.click(button("下载报告"));
  choose(/复算项目/);
  await screen.findByText("语言.csv");
  expect(screen.queryByText(/项受限或无法提供/)).toBeNull();
  expect(check(/语言.csv/).checked).toBe(false);
  expect(button("下载缺口清单").disabled).toBe(false);
});

it("discards stale confirmations after a conflict and refuses a non-ZIP response", async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json(manifest))
    .mockResolvedValueOnce(Response.json({ detail: "清单已变化" }, { status: 409 }))
    .mockResolvedValueOnce(Response.json({ ...manifest, fingerprint: "e".repeat(64) }))
    .mockResolvedValueOnce(new Response("<html>login</html>"));
  vi.stubGlobal("fetch", fetch);
  render(<ReportDownload report={published} />);
  fireEvent.click(button("下载报告"));
  choose(/复算项目/);
  await screen.findByText("语言.csv");
  fireEvent.click(check(/分析.R/));
  fireEvent.click(check(/我已审阅/));
  fireEvent.click(button("下载复算项目"));
  expect((await screen.findByRole("alert")).textContent).toContain("清单已变化");
  expect(button("下载复算项目").disabled).toBe(true);
  fireEvent.click(button("重新读取清单"));
  await screen.findByText("语言.csv");
  expect(check(/分析.R/).checked).toBe(false);
  fireEvent.click(button("下载缺口清单"));
  expect((await screen.findByRole("alert")).textContent).toContain("压缩包的格式");
  expect(JSON.parse(fetch.mock.calls[3][1].body).fingerprint).toBe("e".repeat(64));
  expect(save).not.toHaveBeenCalled();
});

it("ignores late lists and ZIPs after switching or closing, even if fetch disregards abort", async () => {
  let lateList!: (response: Response) => void;
  let lateDownload!: (response: Response) => void;
  const fetch = vi.fn()
    .mockReturnValueOnce(new Promise(resolve => { lateList = resolve; }))
    .mockResolvedValueOnce(Response.json(manifest))
    .mockReturnValueOnce(new Promise(resolve => { lateDownload = resolve; }))
    .mockResolvedValueOnce(Response.json(manifest));
  vi.stubGlobal("fetch", fetch);
  render(<ReportDownload report={published} />);
  fireEvent.click(button("下载报告"));
  choose(/补充材料/);
  choose(/复算项目/);
  await screen.findByText("语言.csv");
  fireEvent.click(check(/语言.csv/));
  fireEvent.click(check(/我已审阅/));
  await act(async () => lateList(Response.json({ ...manifest, items: [] })));
  expect(fetch.mock.calls[0][1].signal.aborted).toBe(true);
  expect(check(/语言.csv/).checked).toBe(true);
  fireEvent.click(button("下载复算项目"));
  fireEvent.click(button("取消"));
  fireEvent.click(button("下载报告"));
  choose(/复算项目/);
  await screen.findByText("语言.csv");
  await act(async () => lateDownload(zip()));
  expect(fetch.mock.calls[2][1].signal.aborted).toBe(true);
  expect(check(/语言.csv/).checked).toBe(false);
  expect(save).not.toHaveBeenCalled();
});

it("can check the full text by edition fingerprint before selecting any file", async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json(manifest))
    .mockResolvedValueOnce(new Response("完整文件", { headers: { "Content-Type": "text/plain; charset=utf-8" } }))
    .mockResolvedValueOnce(new Response("<html>登录</html>", { headers: { "Content-Type": "text/html" } }));
  vi.stubGlobal("fetch", fetch);
  render(<ReportDownload report={published} />);
  fireEvent.click(button("下载报告"));
  choose(/复算项目/);
  await screen.findByText("语言.csv");
  fireEvent.click(screen.getAllByText("核对文件")[0]);
  const full = screen.getByRole("button", { name: /下载全文核对.*语言.csv/ });
  fireEvent.click(full);
  await waitFor(() => expect(save).toHaveBeenCalledWith("核对全文-aaaaaaaaaaaa.txt"));
  expect(fetch.mock.calls[1][0]).toBe(handoverPath + "/a?fingerprint=" + manifest.fingerprint);
  expect(check(/语言.csv/).checked).toBe(false);
  expect(screen.queryByRole("button", { name: /下载全文核对.*原文/ })).toBeNull();
  fireEvent.click(full);
  expect((await screen.findByRole("alert")).textContent).toContain("纯文本格式");
  expect(document.activeElement).toBe(screen.getByRole("alert"));
  expect(save).toHaveBeenCalledOnce();
});

it("clears project choices when switching formats and describes a supplement with no detail tables", async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json(manifest))
    .mockResolvedValueOnce(Response.json({ ...manifest, sections: [] }))
    .mockResolvedValueOnce(Response.json(manifest));
  vi.stubGlobal("fetch", fetch);
  render(<ReportDownload report={published} />);
  fireEvent.click(button("下载报告"));
  choose(/复算项目/);
  await screen.findByText("语言.csv");
  fireEvent.click(check(/语言.csv/));
  fireEvent.click(check(/我已审阅/));
  choose(/补充材料/);
  expect(await screen.findByText(/本版没有可另列的明细/)).toBeTruthy();
  expect(screen.queryByRole("checkbox")).toBeNull();
  choose(/复算项目/);
  await screen.findByText("语言.csv");
  expect(check(/语言.csv/).checked).toBe(false);
  expect(screen.queryByRole("checkbox", { name: /我已审阅/ })).toBeNull();
});
