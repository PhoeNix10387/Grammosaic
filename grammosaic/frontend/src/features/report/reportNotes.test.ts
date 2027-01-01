// @vitest-environment jsdom
import { expect, it } from "vitest";
import type { ProgressReport } from "../../shared/api/report";
import { arrangeReportNotes } from "./reportNotes";
import { passageStart } from "./reportMargins";
import { linkReportOriginals, reportOriginal } from "./reportOriginals";
import { standaloneReportHtml } from "./SavedReportPreview";

const mark = (id: string) =>
  `<span hidden data-workbench-object='{"kind":"record","id":"${id}"}'>查看原判断</span>`;
const report = {
  id: "rep", research_id: "s",
  html: `<!doctype html><nav aria-label="报告目录"><a href="#research-findings">发现</a><a href="#research-sources">文献</a></nav>
  <section id="research-findings"><div class="report-article"><h3>样本比较</h3>
  <div class="report-claim"><p>观察到的差异。<span class="evidence-links"><a id="cite" href="#source">文献</a>${mark("a")}</span></p>
  <p class="qualification">本次使用等权。</p></div><span data-cited-judgment="a"></span>
  <p class="judgment-limit qualification">条件　首尾差</p><p class="judgment-limit qualification">尚有异议　样本范围</p>
  <div class="report-figure">图 1</div>${mark("b")}
  <p class="report-attachment"><a download="table.csv" href="data:text/csv,1">表</a></p>${mark("c")}</div></section>
  <section id="research-sources"><h2>文献</h2><ol><li>例证<div class="source-position" id="source"><a class="citation-return" href="#cite">返回正文</a></div></li></ol></section>`,
} as ProgressReport;

it("keeps standalone attachments apart from the preceding claim and retains both the author's and the cited judgment's constraints beside the finding", () => {
  const doc = new DOMParser().parseFromString(report.html, "text/html");
  linkReportOriginals(doc, report);
  expect(arrangeReportNotes(doc)).toBe(true);
  expect(arrangeReportNotes(doc)).toBe(false);
  expect(doc.querySelector(".report-note-call")?.getAttribute("href")).toBe("#report-note-1");
  expect(doc.querySelector(".report-article .judgment-limit")?.textContent).toBe("条件　首尾差");
  expect(doc.querySelector(".report-article .report-claim .qualification")?.textContent).toBe("本次使用等权。");
  expect(doc.querySelector("#report-note-1 .qualification")).toBeNull();
  expect(doc.querySelector(".report-article")?.textContent).toContain("尚有异议");
  expect(doc.querySelector(".report-article [data-cited-judgment]")).toBeTruthy();
  expect(doc.querySelector(".report-article [data-basis]")?.getAttribute("data-basis")).toBe("1");
  const attachment = doc.querySelector("#report-note-call-1");
  expect(attachment?.textContent).toBe("[1]");
  expect(attachment?.getAttribute("aria-label")).toBe("查看注释与依据 1");
  expect(doc.querySelector("#report-note-1 a[download]")).toBeNull();
  expect(doc.querySelector(".report-article .report-attachment a[download]")?.textContent)
    .toBe("下载 table.csv");
  expect(doc.querySelector("#report-notes #cite")?.getAttribute("href")).toBe("#source");
  expect(doc.querySelector(".citation-return")?.getAttribute("href")).toBe("#report-note-call-1");
  expect(doc.querySelectorAll("#report-notes [data-basis]")).toHaveLength(1);
  expect(reportOriginal(report, 2)).toEqual({kind:"evidence",target:{kind:"record",id:"c"}});
});

it("retains the same note and source destinations in the portable reading copy without internal links", () => {
  const doc = new DOMParser().parseFromString(standaloneReportHtml(report), "text/html");
  expect(doc.querySelector("[data-workbench-object], [data-cited-judgment], [data-basis]")).toBeNull();
  expect(doc.querySelector(".report-article .report-attachment")).toBeTruthy();
  expect(doc.querySelector(".report-article")?.textContent).toContain("本次使用等权");
  expect(doc.querySelector(".report-article")?.textContent).toContain("条件　首尾差");
  for (const a of doc.querySelectorAll<HTMLAnchorElement>('a[href^="#"]'))
    expect(doc.getElementById(a.hash.slice(1))).toBeTruthy();
});

it("resolves an inline figure value by its frozen position and exports the value without its private destination", () => {
  const target = { kind: "code", id: "analysis", artifact_name: "plot.view.json", selection_ids: ["second"] };
  const value = `<span data-reading-label="核对图中记录" data-workbench-object='${JSON.stringify(target)}'>+17.4 个百分点</span>`;
  const edition = { ...report, html: report.html.replace("图 1", value) };
  const doc = new DOMParser().parseFromString(edition.html, "text/html");
  linkReportOriginals(doc, edition);
  arrangeReportNotes(doc);
  const a = doc.querySelector<HTMLAnchorElement>(".comparison-value")!;
  expect(a.getAttribute("aria-label")).toBe("+17.4 个百分点，核对图中记录");
  expect(reportOriginal(edition, Number(a.dataset.basis))).toEqual(target);
  expect(reportOriginal(edition, 3)).toEqual({kind:"evidence",target:{kind:"record",id:"c"}});
  const offline = new DOMParser().parseFromString(standaloneReportHtml(edition), "text/html");
  expect(offline.querySelector(".report-figure")?.textContent).toBe("+17.4 个百分点");
  expect(offline.querySelector("[data-reading-label], [data-workbench-object]")).toBeNull();
});

it("keeps prose and citations without repeating claim categories in text or notes", () => {
  const claim = (label: string) => `<div class="report-claim"><span class="claim-purpose">${label}</span>
    <p>正文<span class="evidence-links"><a href="#reading">文献</a></span></p></div>`;
  const doc = new DOMParser().parseFromString(
    `<section id="reading">${claim("原作者的解释")}${claim("本研究的解释")}${claim("待检验的假设")}</section>`, "text/html",
  );
  arrangeReportNotes(doc);
  expect(doc.querySelectorAll(".claim-purpose")).toHaveLength(0);
  expect(doc.body.textContent).not.toMatch(/原作者的解释|本研究的解释|待检验的假设/);
  expect(doc.querySelectorAll("#report-notes .evidence-links")).toHaveLength(3);
});

it("distinguishes identically named originals, combines only exact repeats and preserves file bytes", () => {
  const file = (run: string) =>
    `<span hidden data-workbench-object='{"kind":"code","id":"${run}","artifact_name":"list.csv"}'>查看 list.csv</span>`;
  const source = { ...report, html: `<section><div class="report-article"><h3>名单</h3>
    <div class="report-claim"><p>范围<span class="evidence-links">${mark("x")}${mark("y")}${file("a")}${file("b")}</span></p></div>
    <p class="report-attachment"><a download="list.csv" href="data:text/csv,1">下载：每组语言的清单</a></p>${file("a")}
    </div></section>` };
  const doc = new DOMParser().parseFromString(source.html, "text/html");
  linkReportOriginals(doc, source);
  arrangeReportNotes(doc);
  const links = doc.querySelectorAll<HTMLAnchorElement>("#report-notes [data-basis]");
  expect([...links].map(a => a.textContent)).toEqual(["查看原判断（1）", "查看原判断（2）", "查看 list.csv（1）", "查看 list.csv（2）"]);
  expect(reportOriginal(source, Number(links[3].dataset.basis))).toMatchObject({kind:"code",id:"b"});
  expect(reportOriginal(source, 4)).toMatchObject({kind:"code",id:"a"});
  for (const view of [doc, new DOMParser().parseFromString(standaloneReportHtml(source), "text/html")]) {
    const attachment = view.querySelector("a[download]")!;
    expect(attachment.textContent).toBe("下载 list.csv");
    expect(attachment.getAttribute("href")).toBe("data:text/csv,1");
    expect(attachment.parentElement?.textContent).toContain("每组语言的清单");
  }
});

it("preserves the authored uncertainty and review warning without a footnote", () => {
  const doc = new DOMParser().parseFromString(
    `<section><div class="report-claim"><span class="claim-purpose">待检验的假设</span>
    <p>这种关系仍需验证。</p><p class="citation-unavailable">来源引用待核对。</p></div></section>`, "text/html",
  );
  expect(arrangeReportNotes(doc)).toBe(true);
  expect(doc.querySelector(".claim-purpose")).toBeNull();
  expect(doc.querySelector("#report-notes")).toBeNull();
  expect(doc.body.textContent).toContain("这种关系仍需验证。");
  expect(doc.body.textContent).toContain("来源引用待核对。");
  expect(arrangeReportNotes(doc)).toBe(false);
});

it("groups chart checks without folding the visible sample, numbers or review status", () => {
  const doc = new DOMParser().parseFromString(
    '<section><div class="report-claim"><p>结果</p></div>' +
    '<div class="report-figure"><figure><figcaption>比例</figcaption>' +
    '<p class="plot-origin">绘图原表　计数表</p>' +
    '<details id="report-chart-data-a"><summary>来源</summary><a download="a.csv">下载</a></details>' +
    '</figure><div class="figure-reading"><a class="workbench-evidence-link">打开原图</a>' +
    '<a class="workbench-evidence-link">返回判断</a>' +
    '<div class="comparison-reading"><p class="comparison-scope">只含同时有记录的 37 种语言</p>' +
    '<a class="workbench-evidence-link comparison-value">13/19</a>' +
    '<details><summary>组内比较</summary><p>计算式</p></details></div>' +
    '<span data-cited-judgment="a">待核查</span><p class="qualification">不可外推</p>' +
    '</div></div></section>', "text/html",
  );
  expect(arrangeReportNotes(doc)).toBe(true);
  const checks = doc.querySelector(".figure-checks")!;
  expect(doc.querySelectorAll("details")).toHaveLength(1);
  expect(checks.querySelector("#report-chart-data-a a[download]")).not.toBeNull();
  expect(checks.textContent).toContain("返回判断");
  // A changed judgment belongs to the caption above these readings. The
  // preceding figure, collapsed evidence and nearest paragraph are not it.
  const marker = doc.querySelector<HTMLElement>(".figure-reading [data-cited-judgment]")!;
  const caption = doc.querySelector("figcaption");
  doc.querySelector(".report-figure")!.insertAdjacentHTML(
    "beforebegin", "<figure><figcaption>上一张图</figcaption></figure>",
  );
  expect(passageStart(marker)).toBe(caption);
  expect(checks.textContent).toContain("组内比较");
  expect(checks.textContent).toContain("计算式");
  expect(checks.textContent).not.toMatch(/37 种语言|13\/19|待核查|不可外推|打开原图/);
  expect(doc.body.textContent).toContain("13/19");
  expect(doc.querySelector(".figure-tools > a")?.textContent).toBe("打开原图");
  expect(arrangeReportNotes(doc)).toBe(false);
});
