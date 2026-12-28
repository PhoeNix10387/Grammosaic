// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ProgressReport } from "../../shared/api/report";
import { ReportDownload } from "./ReportDownload";
import { contentsOf, readingCopy } from "./readingCopy";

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
