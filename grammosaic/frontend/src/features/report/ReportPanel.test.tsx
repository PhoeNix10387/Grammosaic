// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  reportKey,
  SavedReportPreview,
  standaloneReportHtml,
  type ReportPositions,
} from "./SavedReportPreview";
import { reportOriginal } from "./reportOriginals";
import { originalDestination } from "../../app/workspaceNavigation";
import { ReportPanel } from "./ReportPanel";
import { currentReportWork, reportRequest } from "./reportWork";
import type { Task } from "../assistant/taskState";
import { RESEARCH_ATTACHMENT_EVENT, RESEARCH_ELEMENT_MIME } from "../../shared/ResearchElement";
import { reportApi, type ProgressReport } from "../../shared/api/report";
import type { Study } from "../../shared/study";
vi.mock("../../shared/api/report", () => ({
  reportApi: { changes: vi.fn(), decide: vi.fn(), list: vi.fn(), read: vi.fn(), updates: vi.fn(), primary: vi.fn(), text: vi.fn(), replace: vi.fn() },
}));
beforeEach(() => {
  vi.mocked(reportApi.list).mockResolvedValue([]);
});
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

it("submits a writing request for the current research without presenting a report", async () => {
  const onGenerate = vi.fn().mockResolvedValue(undefined);
  const study = { server: { id: "r" } } as unknown as Study;
  render(<ReportPanel study={study} onGenerate={onGenerate} />);
  const generate = await screen.findByRole("button", { name: "生成报告" });
  await waitFor(() => expect(generate).toHaveProperty("disabled", false));
  expect(onGenerate).not.toHaveBeenCalled();
  fireEvent.click(generate);
  await screen.findByText("报告请求已提交。");
  expect(onGenerate).toHaveBeenCalledExactlyOnceWith();
  expect(screen.queryByRole("button", { name: "下载报告" })).toBeNull();
});

it("reports request failures and keeps the report window empty", async () => {
  const study = { server: { id: "r" } } as unknown as Study;
  const onGenerate = vi.fn().mockRejectedValue(new Error("请求未送达"));
  render(<ReportPanel study={study} onGenerate={onGenerate} />);
  const generate = await screen.findByRole("button", { name: "生成报告" });
  await waitFor(() => expect(generate).toHaveProperty("disabled", false));
  fireEvent.click(generate);
  expect((await screen.findByRole("alert")).textContent).toContain(
    "报告请求提交失败",
  );
  expect(screen.getByText("请求未送达")).toBeTruthy();
  expect(screen.getByRole("button", { name: "重试提交请求" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "下载报告" })).toBeNull();
});

const saved = (id: string, research = "r"): ProgressReport =>
  ({
    id,
    research_id: research,
    edition: { work_id: id, number: 1, editor: "assistant" },
    publication: "published" as const,
    title: id,
    created_at: "2026-10-17",
    html: `<p>${id} original input</p>`,
  }) as ProgressReport;
it("keeps the same edition and reading frame when a separate report window is blocked", async () => {
  const popup = vi.spyOn(window, "open").mockReturnValue(null);
  try {
    const study = { server: { id: "r" } } as unknown as Study;
    vi.mocked(reportApi.read).mockResolvedValue(saved("chosen"));
    render(<ReportPanel study={study} reportId="chosen" />);
    const frame = await screen.findByTitle("研究报告预览");
    fireEvent.click(screen.getByRole("button", { name: "在独立窗口阅读报告" }));
    expect(await screen.findByRole("alert")).toHaveProperty("textContent", expect.stringContaining("浏览器阻止"));
    expect(screen.getByTitle("研究报告预览")).toBe(frame);
    expect(reportApi.read).toHaveBeenCalledTimes(1);
  } finally {
    popup.mockRestore();
  }
});

it("keeps positions, public citations and diagnostics in the download without private addresses", () => {
  const report = {
    ...saved("entry"),
    html: `<!doctype html><html><body><a href="#data">记录</a>
      <span hidden data-workbench-object="sealed">回研究原件</span>
      <a href="/api/researches/private/files/identifier/original#page=5" id="data">查看原件</a>
      <a href="https://doi.org/10.1234/work">第 5 页</a>
      <p>分母 268，区间待核对</p></body></html>`,
  };
  const result = standaloneReportHtml(report);
  expect(result).toContain("分母 268，区间待核对");
  expect(result).toContain("第 5 页");
  expect(result).toContain('href="https://doi.org/10.1234/work"');
  expect(result).toContain('id="data"');
  expect(result).not.toMatch(/sealed|private|identifier|data-workbench/);
  expect(report.html).toContain("/api/researches/");
});

it("keeps the sentence intact and explains access once in each affected paragraph", () => {
  const table = (id: string) =>
    `<a id="${id}" href="/api/researches/r/files/${id}/download">《${id}.csv》</a>`;
  const report = {
    ...saved("tables"),
    html: `<section><div class="report-claim"><p>关联${table("A")}和${table("B")}。</p>
      <p>其中${table("C")}按社会计数。</p><p>另有公开资料。</p></div></section>`,
  };
  const html = standaloneReportHtml(report);
  const doc = new DOMParser().parseFromString(html, "text/html");
  const paragraphs = doc.querySelectorAll("p");
  expect(paragraphs[0].textContent).toMatch(/^关联《A.csv》和《B.csv》。/);
  expect(paragraphs[0].querySelectorAll(".source-access")).toHaveLength(1);
  expect(paragraphs[1].querySelector(".source-access")?.textContent).toContain("获授权");
  expect(paragraphs[2].querySelector(".source-access")).toBeNull();
  expect(doc.getElementById("B")?.textContent).toBe("《B.csv》");
  expect(html).not.toContain("/api/");
});

it("opens a cited private PDF page outside the sandboxed report document", () => {
  const path = "/api/researches/r/files/file-a/original#page=2";
  const report = {
    ...saved("report"),
    html: `<!doctype html><html><head></head><body>
      <a href="#report-source-1">文献 1</a>
      <a id="report-source-1" href="${path}">打开原文件第 2 页</a>
    </body></html>`,
  };
  render(<SavedReportPreview report={report} />);
  const frame = screen.getByTitle("研究报告预览");
  const preview = new DOMParser().parseFromString(
    frame.getAttribute("srcdoc") ?? "",
    "text/html",
  );
  expect(preview.querySelector("a")?.getAttribute("href")).toBe(
    "#report-source-1",
  );
  const original = preview.querySelector<HTMLAnchorElement>("#report-source-1");
  expect(original?.href).toBe(window.location.origin + path);
  expect(original?.target).toBe("_blank");
  expect(original?.rel).toContain("noopener");
  expect(frame.getAttribute("sandbox")).toContain(
    "allow-popups-to-escape-sandbox",
  );
});
it("reopens cited selections and shows later corrections without changing the saved edition", () => {
  const mark = {
    kind: "code",
    id: "run",
    artifact_name: "groups.view.json",
    selection_ids: ["A"],
  };
  const map = {
    kind: "visualization",
    visualization_id: "places",
    reading: "map",
    object_keys: ["language:a"],
  };
  const result = {
    kind: "code",
    id: "saved-fit",
    artifact_name: "contrast.science.json",
  };
  const html =
    '<html><head></head><body><p>原判断</p><span data-cited-judgment="record" data-citation-key="p_2233445566778899:record"></span>' +
    [mark, map, result]
      .map(
        (item) =>
          "<span hidden data-workbench-object='" +
          JSON.stringify(item) +
          "'>查看原件</span>",
      )
      .join("") +
    "</body></html>";
  const report = {
    ...saved("edition"),
    html,
    affected_passages: {
      p_2233445566778899: { status:"revised" as const, citations: { "p_2233445566778899:record": {
        record_id: "record",
        claim_path: "p_2233445566778899",
        historical: false,
        current_id: "revised",
        retired: false,
        needs_review: false,
        summary: "新判断",
      } } },
    },
  };
  render(<SavedReportPreview report={report} />);
  const preview = new DOMParser().parseFromString(
    screen.getByTitle("研究报告预览").getAttribute("srcdoc")!,
    "text/html",
  );
  expect(preview.querySelector(".reading-change")?.textContent).toContain(
    "新判断",
  );
  expect(preview.querySelectorAll("a.workbench-evidence-link")).toHaveLength(3);
  expect(reportOriginal(report, 0)).toEqual(mark);
  expect(originalDestination(reportOriginal(report, 1))).toMatchObject({
    position: map,
  });
  expect(originalDestination(reportOriginal(report, 2))).toMatchObject({
    kind: "reading",
    position: {
      kind: "code",
      run_id: "saved-fit",
      artifact_name: "contrast.science.json",
    },
  });
  expect(report.html).toBe(html);
});
it("distinguishes repeated runs and artifacts without changing the saved order or HTML", () => {
  const ref = (id: string, file?: string) => {
    const data = JSON.stringify({ kind: "code", id, artifact_name: file });
    return `<span hidden data-workbench-object='${data}'>${file ? "打开工作台原件" : "查看代码运行"}</span>`;
  };
  const html =
    "<html><head></head><body>" +
    ref("x") +
    ref("y") +
    ref("x", "pairs.csv") +
    ref("x") +
    "</body></html>";
  const report = { ...saved("links"), html };
  render(<SavedReportPreview report={report} />);
  const frame = screen.getByTitle("研究报告预览") as HTMLIFrameElement;
  const links = new DOMParser()
    .parseFromString(frame.srcdoc, "text/html")
    .querySelectorAll("a");
  expect(Array.from(links, (a) => a.textContent)).toEqual([
    "查看代码运行 1",
    "查看代码运行 2",
    "打开 pairs.csv",
    "查看代码运行 1",
  ]);
  expect(links[0].title).toContain("pairs.csv");
  expect(links[1].title).not.toContain("pairs.csv");
  expect(reportOriginal(report, 2)).toEqual({
    kind: "code",
    id: "x",
    artifact_name: "pairs.csv",
  });
  expect(report.html).toBe(html);
});

it("tracks the current report section without running scripts in the document", () => {
  const html = `<html><head></head><body>
    <nav aria-label="报告目录"><a href="#a">问题</a><a href="#b">发现</a></nav>
    <section id="a"></section><section id="b"><span hidden data-workbench-object="bad">查看原件</span></section>
  </body></html>`;
  render(
    <SavedReportPreview
      report={{ ...saved("index"), html }}
      onOriginal={vi.fn()}
    />,
  );
  const frame = screen.getByTitle("研究报告预览") as HTMLIFrameElement;
  expect(frame.sandbox?.contains("allow-scripts")).toBeFalsy();
  const doc = frame.contentDocument!;
  doc.body.innerHTML = new DOMParser().parseFromString(
    frame.srcdoc,
    "text/html",
  ).body.innerHTML;
  const rect = vi
    .spyOn(doc.getElementById("b")!, "getBoundingClientRect")
    .mockReturnValue({ top: 500 } as DOMRect);
  fireEvent.load(frame);
  const active = () =>
    Array.from(
      doc.querySelectorAll("nav [aria-current]"),
      (a) => a.textContent,
    );
  expect(active()).toEqual(["问题"]);
  rect.mockReturnValue({ top: 16 } as DOMRect);
  fireEvent.scroll(doc.defaultView!);
  expect(active()).toEqual(["发现"]);
});

it("keeps the citation bookmark through a side-by-side reflow until the reader scrolls", () => {
  const report = {
    ...saved("reflow"),
    html: `<html><body><p>比较语序</p>
      <span hidden data-workbench-object='{"kind":"code","id":"run","artifact_name":"plot.json"}'>原图</span>
      </body></html>`,
  };
  const key = reportKey(report.research_id, report.id);
  const positions: ReportPositions = new Map();
  const place = { anchor: 1, top: 450, scroll: 1247, expanded: [] };
  positions.set(key, place);
  const onRead = vi.fn();
  render(<SavedReportPreview report={report} onOriginal={vi.fn()} positions={positions} onRead={onRead} />);
  const frame = screen.getByTitle("研究报告预览") as HTMLIFrameElement;
  const doc = frame.contentDocument!, view = doc.defaultView!;
  doc.body.innerHTML = new DOMParser().parseFromString(frame.srcdoc, "text/html").body.innerHTML;
  view.scrollTo = vi.fn();
  let flush!: FrameRequestCallback;
  view.requestAnimationFrame = (callback) => { flush = callback; return 1; };
  fireEvent.load(frame);
  Object.defineProperty(view, "innerWidth", { value: 530, configurable: true });
  fireEvent.resize(view);
  Object.defineProperty(view, "scrollY", { value: 1199, configurable: true });
  fireEvent.scroll(view);
  flush(1);
  expect(positions.get(key)).toEqual(place);
  expect(onRead).not.toHaveBeenCalled();
  fireEvent.wheel(doc.body);
  Object.defineProperty(view, "scrollY", { value: 900, configurable: true });
  fireEvent.scroll(view);
  flush(2);
  expect(positions.get(key)?.scroll).toBe(900);
  expect(onRead).toHaveBeenCalledWith(positions.get(key));
});

it("records the clicked report link before leaving, even without a preceding wheel or focus event", () => {
  const onRead = vi.fn(), onOriginal = vi.fn();
  const report = {
    ...saved("click"),
    html: `<html><head></head><body><p>比较语序</p>
      <span hidden data-workbench-object='{"kind":"code","id":"run","artifact_name":"plot.json"}'>原图</span>
      </body></html>`,
  };
  render(<SavedReportPreview report={report} onOriginal={onOriginal} onRead={onRead} />);
  const frame = screen.getByTitle("研究报告预览") as HTMLIFrameElement;
  const doc = frame.contentDocument!;
  doc.body.innerHTML = new DOMParser().parseFromString(frame.srcdoc, "text/html").body.innerHTML;
  fireEvent.load(frame);
  const link = doc.querySelector("a.workbench-evidence-link")!;
  vi.spyOn(link, "getBoundingClientRect").mockReturnValue({ top: 156, bottom: 181 } as DOMRect);
  Object.defineProperty(doc.defaultView!, "scrollY", { value: 1219, configurable: true });
  fireEvent.click(link, { metaKey: true });
  expect(onRead).not.toHaveBeenCalled();
  fireEvent.click(link);
  expect(onRead).toHaveBeenCalledWith(expect.objectContaining({ anchor: 1, top: 156, scroll: 1219 }));
  expect(onRead).toHaveBeenCalledBefore(onOriginal);
  // When the original replaces the document on a smaller desktop, the
  // hidden iframe can emit a final event reporting a spurious position 0.
  frame.hidden = true;
  Object.defineProperty(doc.defaultView!, "scrollY", { value: 0, configurable: true });
  fireEvent.click(link);
  expect(onRead).toHaveBeenCalledTimes(1);
});

it("opens only unmodified evidence clicks in the workbench and keeps unreadable references in the saved report", () => {
  const table = {
    kind: "code",
    id: "run",
    artifact_name: "listed.csv",
    row_indices: [0, 6],
  };
  const report = {
    ...saved("read"),
    html:
      "<html><head></head><body>" +
      "<span hidden data-workbench-object='" +
      JSON.stringify(table) +
      "'>原表</span>" +
      "<span hidden data-workbench-object='bad'>已失效</span></body></html>",
  };
  const onOriginal = vi.fn();
  render(<SavedReportPreview report={report} onOriginal={onOriginal} />);
  const frame = screen.getByTitle("研究报告预览") as HTMLIFrameElement;
  expect(frame.getAttribute("sandbox")).not.toContain("allow-scripts");
  // jsdom does not load srcdoc automatically.
  const doc = frame.contentDocument!;
  doc.body.innerHTML = new DOMParser().parseFromString(
    frame.srcdoc,
    "text/html",
  ).body.innerHTML;
  fireEvent.load(frame);
  const [first, broken] = doc.querySelectorAll("a");
  expect(first.href).toContain("#study=r&report=read&basis=0");
  expect(first.target).toBe("_blank");
  expect(fireEvent.click(first, { ctrlKey: true })).toBe(true);
  expect(onOriginal).not.toHaveBeenCalled();
  expect(fireEvent.click(first)).toBe(false);
  expect(onOriginal).toHaveBeenCalledWith(table, report);
  expect(fireEvent.click(broken)).toBe(false);
  expect(onOriginal).toHaveBeenCalledTimes(1);
  expect(screen.getByRole("alert").textContent).toContain("原件位置已无法打开");
  expect(report.html).toContain("data-workbench-object='bad'");
});

it("expands just this paragraph, preserving two figures and an unavailable source independently", async () => {
  const figure=(id:string,number:number)=>
    `<div class="report-figure"><p class="figure-number">图 ${number}</p><figure></figure>`+
    `<div class="figure-reading"><span hidden data-workbench-object='{"kind":"code","id":"${id}","artifact_name":"same.view.json"}'>打开原图</span></div></div>`;
  const report={...saved("plots"), html:`<html><head></head><body><section>
    <article class="report-article"><div class="report-claim"><p>两次观察
    <span class="evidence-links"><span hidden data-workbench-object='broken'>原件</span></span>
    </p></div>${figure("first",1)}${figure("last",2)}</article>
    </section></body></html>`};
  const onOriginal=vi.fn();
  render(<SavedReportPreview report={report} onOriginal={onOriginal}/>);
  const frame = screen.getByTitle("研究报告预览") as HTMLIFrameElement;
  const doc=frame.contentDocument!;
  doc.body.innerHTML=new DOMParser().parseFromString(frame.srcdoc,"text/html").body.innerHTML;
  fireEvent.load(frame);
  const call=doc.querySelector(".report-note-call")!;
  expect(call.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(call);
  expect(call.getAttribute("aria-expanded")).toBe("true");
  const inline=doc.querySelector(".inline-note:not([hidden])")!;
  expect(inline.textContent).toContain("原件待核实");
  expect(inline.textContent).not.toContain("图 1");
  const figures=doc.querySelectorAll(".report-figure .figure-tools > a[data-basis]");
  expect(figures).toHaveLength(2);
  fireEvent.click(figures[1]);
  fireEvent.click(figures[0]);
  expect(onOriginal.mock.calls.map(([t])=>t.id)).toEqual(["last","first"]);
  fireEvent.click(inline.querySelector("button")!);
  expect(doc.activeElement).toBe(call);
  expect(call.getAttribute("aria-expanded")).toBe("false");
  expect(standaloneReportHtml(report)).not.toMatch(/broken|data-basis|data-workbench/);
});

it("opens public source pages separately and keeps in-report citations in place", () => {
  const html =
    '<html><head></head><body><a href="#source">文献 1</a>' +
    '<a id="source" href="https://example.org/reading">原文</a></body></html>';
  render(<SavedReportPreview report={{ ...saved("public"), html }} />);
  const frame = screen.getByTitle("研究报告预览");
  const preview = new DOMParser().parseFromString(
    frame.getAttribute("srcdoc")!,
    "text/html",
  );
  expect(
    preview.querySelector("a[href^='#']")?.getAttribute("target"),
  ).toBeNull();
  expect(preview.querySelector("a#source")?.getAttribute("target")).toBe(
    "_blank",
  );
  expect(frame.getAttribute("sandbox")).toContain("allow-popups");
  expect(frame.getAttribute("sandbox")).not.toContain("allow-scripts");
});
it("keeps report evidence links inside the preview and exports the saved HTML", async () => {
  const html =
    "<!doctype html><html><head><title>Report</title></head><body>" +
    '<h2>研究问题</h2><p id="question">0.123456 means what?</p>' +
    '<h2>结果</h2><a href="#report-evidence-1">[1]</a><p id="report-evidence-1">Estimate 0.123456.</p>' +
    "<table><tr><td>−0.000012346</td></tr></table>" +
    '<svg><g><title>SE = 0.000012346</title><text x="0.123456">12.34567%</text></g></svg>' +
    "<blockquote>Original evidence 0.123456</blockquote><pre>value = 0.123456</pre>" +
    '<div class="verbatim glosses"><span class="gloss">0.123456</span></div>' +
    '<table class="report-table verbatim"><tr><td>12.34567%</td></tr></table>' +
    "</body></html>";
  const report = { ...saved("report"), html };
  vi.mocked(reportApi.list).mockResolvedValue([report]);
  vi.mocked(reportApi.read).mockResolvedValue(report);
  const study = { server: { id: "r" }, flush: vi.fn() } as unknown as Study;
  render(<ReportPanel study={study} />);
  await screen.findByRole("button", { name: "下载报告" });
  const title = screen.getByRole("button", { name: "引用报告" });
  const cite = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, cite, { once: true });
  fireEvent.click(title);
  expect(cite).toHaveBeenCalledOnce();
  expect(cite.mock.calls[0][0].detail).toEqual({
    researchId: report.research_id,
    references: [{ kind: "report", report_id: report.id }],
    intent: "ask",
  });
  const setData = vi.fn();
  fireEvent.dragStart(title, { dataTransfer: { setData } });
  expect(setData).toHaveBeenCalledWith(
    RESEARCH_ELEMENT_MIME,
    JSON.stringify({
      researchId: report.research_id,
      references: [{ kind: "report", report_id: report.id }],
    }),
  );
  const frame = screen.getByTitle("研究报告预览");
  expect(frame.getAttribute("sandbox")).toBe("allow-downloads");
  const preview = new DOMParser().parseFromString(
    frame.getAttribute("srcdoc") ?? "",
    "text/html",
  );
  expect(preview.querySelector('head > style[media="screen"]')).toBeTruthy();
  expect(preview.querySelector("base")?.getAttribute("href")).toBe(
    "about:srcdoc",
  );
  expect(preview.querySelector("a")?.getAttribute("href")).toBe(
    "#report-evidence-1",
  );
  expect(preview.querySelector("#report-evidence-1")?.textContent).toBe(
    "Estimate 0.123.",
  );
  expect(preview.querySelector("#question")?.textContent).toBe(
    "0.123456 means what?",
  );
  expect(preview.querySelector("td")?.textContent).toBe("−1.235e-5");
  expect(preview.querySelector("svg title")?.textContent).toBe(
    "SE = 1.235e-5",
  );
  expect(preview.querySelector("svg text")?.textContent).toBe("12.346%");
  expect(preview.querySelector("svg text")?.getAttribute("x")).toBe(
    "0.123456",
  );
  expect(preview.querySelector("blockquote")?.textContent).toBe(
    "Original evidence 0.123456",
  );
  expect(preview.querySelector("pre")?.textContent).toBe("value = 0.123456");
  expect(preview.querySelector(".gloss")?.textContent).toBe("0.123456");
  expect(preview.querySelector(".report-table td")?.textContent).toBe("12.34567%");
  expect(standaloneReportHtml(report)).toBe(html);
});

it("keeps the last formal report while a new request is underway", async () => {
  const old = saved("old");
  const onGenerate = vi.fn().mockResolvedValue(undefined);
  vi.mocked(reportApi.list).mockResolvedValue([old]);
  vi.mocked(reportApi.read).mockResolvedValue(old);
  const study = { server: { id: "r" } } as unknown as Study;
  render(<ReportPanel study={study} onGenerate={onGenerate} />);
  const preview = await screen.findByTitle("研究报告预览");
  fireEvent.click(screen.getByRole("button", { name: "生成报告" }));
  await screen.findByText("报告请求已提交。");
  expect(onGenerate).toHaveBeenCalledExactlyOnceWith();
  expect(preview.getAttribute("srcdoc")).toBe(old.html);
});

it("keeps the report button disabled through writing and a queued continuation", async () => {
  const study = { server: { id: "r" } } as unknown as Study;
  const onGenerate = vi.fn();
  const writing = {
    id: "writing",
    research_id: "r",
    question: reportRequest(),
    requested_output: "report",
    origin: "user",
    status: "running",
  } as Task;
  const waiting = {
    ...writing,
    status: "succeeded",
    result: { disposition: "wait_background" },
  } as Task;
  const revision = {
    id: "revision",
    research_id: "r",
    origin: "host_continuation",
    parent_id: writing.id,
    status: "queued",
  } as Task;
  const panel = (tasks: Task[]) => (
    <ReportPanel
      study={study}
      onGenerate={onGenerate}
      work={currentReportWork("r", tasks)}
    />
  );
  const view = render(panel([writing]));
  expect(await screen.findByText("助手正在撰写报告…")).toBeTruthy();
  const button = screen.getByRole("button", { name: "生成报告" });
  expect(button).toHaveProperty("disabled", true);
  view.rerender(
    panel([
      {
        ...writing,
        products: [
          { label: "正式报告", target: { kind: "report", id: "published" } },
        ],
      },
    ]),
  );
  expect(screen.getByText("报告已就绪，助手正在整理回复…")).toBeTruthy();
  expect(button).toHaveProperty("disabled", true);
  view.rerender(panel([waiting, revision]));
  expect(screen.getByText("助手正在撰写报告…")).toBeTruthy();
  expect(button).toHaveProperty("disabled", true);
  fireEvent.click(button);
  expect(onGenerate).not.toHaveBeenCalled();
  view.rerender(panel([waiting, { ...revision, status: "failed" }]));
  expect(screen.getByText("报告交付已中断，请查看助手中的进展。")).toBeTruthy();
  expect(button).toHaveProperty("disabled", false);
  expect(screen.queryByTitle("研究报告预览")).toBeNull();
  const discussion = {
    ...writing,
    requested_output: null,
    question: "Write a brief account of these results.",
  };
  expect(currentReportWork("r", [discussion], discussion.id)?.pending).toBe(
    true,
  );
});

it("ignores a late saved report response after switching research", async () => {
  let resolve!: (report: ProgressReport) => void;
  vi.mocked(reportApi.list).mockImplementation(async (research) => [
    saved("saved", research),
  ]);
  vi.mocked(reportApi.read).mockImplementation((research) =>
    research === "r"
      ? new Promise((done) => {
          resolve = done;
        })
      : Promise.resolve(saved("other report", research)),
  );
  const study = { server: { id: "r" }, flush: vi.fn() } as unknown as Study;
  const view = render(<ReportPanel study={study} />);
  await waitFor(() =>
    expect(reportApi.read).toHaveBeenCalledWith(
      "r",
      "saved",
      expect.any(AbortSignal),
    ),
  );
  view.rerender(
    <ReportPanel study={{ ...study, server: { id: "other" } } as Study} />,
  );
  await waitFor(() =>
    expect(screen.getByTitle("研究报告预览").getAttribute("srcdoc")).toBe(
      saved("other report", "other").html,
    ),
  );
  await act(async () => {
    resolve(saved("late report"));
  });
  expect(screen.getByTitle("研究报告预览").getAttribute("srcdoc")).toBe(
    saved("other report", "other").html,
  );
});

it("keeps the displayed report on generation and selection failures and retries the failed operation", async () => {
  const old = saved("old");
  const other = saved("other");
  vi.mocked(reportApi.list).mockResolvedValue([old, other]);
  vi.mocked(reportApi.read)
    .mockResolvedValueOnce(old)
    .mockRejectedValueOnce(Error("read failed"))
    .mockResolvedValue(other);
  const onGenerate = vi.fn().mockRejectedValue(Error("Internal Server Error"));
  const study = {
    server: { id: "r" },
    flush: vi.fn().mockResolvedValue(undefined),
  } as unknown as Study;
  render(<ReportPanel study={study} onGenerate={onGenerate} />);
  await screen.findByTitle("研究报告预览");
  expect(screen.getByRole("combobox", { name: "已保存报告" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "生成报告" }));
  expect((await screen.findByRole("alert")).textContent).toContain(
    "当前报告仍可继续阅读",
  );
  expect(screen.getByTitle("研究报告预览").getAttribute("srcdoc")).toBe(
    old.html,
  );
  fireEvent.change(screen.getByLabelText("已保存报告"), {
    target: { value: "other" },
  });
  await screen.findByRole("button", { name: "重试读取这份报告" });
  expect(screen.getByTitle("研究报告预览").getAttribute("srcdoc")).toBe(
    old.html,
  );
  fireEvent.click(screen.getByRole("button", { name: "重试读取这份报告" }));
  await waitFor(() =>
    expect(screen.getByTitle("研究报告预览").getAttribute("srcdoc")).toBe(
      other.html,
    ),
  );
  expect(onGenerate).toHaveBeenCalledTimes(1);
});
it("cancels a late retry when a researcher goes back to the visible edition", async () => {
  const study = { server: { id: "r" }, updateContext: vi.fn() } as unknown as Study;
  const current = saved("current"), prior = saved("prior");
  let complete!: (value: ProgressReport) => void;
  const read = vi.mocked(reportApi.read)
    .mockResolvedValueOnce(current)
    .mockRejectedValueOnce(Error("unavailable"))
    .mockImplementationOnce(() => new Promise(resolve => { complete = resolve; }));
  vi.mocked(reportApi.list).mockResolvedValue([current, prior]);
  const switched = vi.fn();
  const visit = (id?: string) => <ReportPanel study={study} reportId={id} keepReading
    request={{manual: true, withinReport: true}} onEditionSwitch={switched} />;
  const view = render(visit());
  await screen.findByTitle("研究报告预览");
  view.rerender(visit("prior"));
  fireEvent.click(await screen.findByRole("button", {name: "重试读取这份报告"}));
  const signal = read.mock.calls[2][2];
  view.rerender(visit());
  expect(signal?.aborted).toBe(true);
  await act(async () => complete(prior));
  expect(screen.getByTitle("研究报告预览").getAttribute("srcdoc")).toBe(current.html);
  expect(screen.queryByRole("alert")).toBeNull();
  expect(switched).not.toHaveBeenCalled();
  expect(read).toHaveBeenCalledTimes(3);
});

it("opens the exact automatic research report instead of the latest unrelated report", async () => {
  const study = { server: { id: "r" } } as unknown as Study;
  vi.mocked(reportApi.list).mockResolvedValue([
    saved("unrelated"),
    saved("automatic"),
  ]);
  vi.mocked(reportApi.read).mockResolvedValue(saved("automatic"));
  render(<ReportPanel study={study} reportId="automatic" />);
  await screen.findByRole("button", { name: "下载报告" });
  expect(reportApi.read).toHaveBeenCalledWith(
    "r",
    "automatic",
    expect.any(AbortSignal),
  );
});

it("preserves the exact document when the on-demand directory fails", async () => {
  const study = { server: { id: "r" } } as unknown as Study;
  const original = saved("original");
  vi.mocked(reportApi.read).mockResolvedValue(original);
  vi.mocked(reportApi.list)
    .mockRejectedValueOnce(Error("directory failed"))
    .mockResolvedValue([original]);
  render(<ReportPanel study={study} reportId="original" />);
  const frame = await screen.findByTitle("研究报告预览");
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toBe("报告列表暂未更新。");
  expect(screen.queryByRole("combobox", { name: "已保存报告" })).toBeNull();
  expect(screen.getByText("directory failed")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "刷新报告列表" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "重新读取报告列表" }));
  await waitFor(() => expect(reportApi.list).toHaveBeenCalledTimes(2));
  expect(reportApi.read).toHaveBeenCalledTimes(1);
  expect(screen.getByTitle("研究报告预览")).toBe(frame);
});

it("shows a single saved report once without a redundant selector or directory action", async () => {
  const study = { server: { id: "r" } } as unknown as Study;
  vi.mocked(reportApi.list).mockResolvedValue([saved("original")]);
  vi.mocked(reportApi.read).mockResolvedValue(saved("original"));
  render(<ReportPanel study={study} />);
  await screen.findByTitle("研究报告预览");
  expect(screen.queryByRole("combobox", { name: "已保存报告" })).toBeNull();
  expect(screen.queryByText("original")).toBeNull();
  expect(screen.getByText("引用报告")).toBeTruthy();
  expect(screen.getByText(/2026\/10\/17/, { selector: "time" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "报告列表" })).toBeNull();
  expect(screen.queryByRole("button", { name: "刷新报告列表" })).toBeNull();
});

it("distinguishes editions with identical titles and times by their relative list positions", async () => {
  const study = { server: { id: "r" } } as unknown as Study;
  const editions = ["x", "y", "z"].map(id => ({ ...saved(id), title: "同名报告" }));
  vi.mocked(reportApi.list).mockResolvedValue(editions);
  vi.mocked(reportApi.read).mockImplementation(async (_research, id) => editions.find(r => r.id === id)!);
  render(<ReportPanel study={study} />);
  const frame = await screen.findByTitle("研究报告预览");
  const earlier = screen.getByRole("option", { name: /列表第 2 份.*同名报告/ });
  fireEvent.change(screen.getByLabelText("已保存报告"), { target: { value: earlier.getAttribute("value") } });
  await waitFor(() => expect(frame.getAttribute("srcdoc")).toBe(editions[1].html));
});

it("restores a background report after reloading the analysis without transferring its place to another edition", async () => {
  const updateContext = vi.fn();
  const study = { server: { id: "r" }, context: { reading_place: { report: null } }, updateContext } as unknown as Study;
  const place = { report_id: "earlier", anchor: 21, top: 156, scroll: 1219, expanded: [true] };
  const onOriginal = vi.fn();
  vi.mocked(reportApi.list).mockResolvedValue([saved("latest"), saved("earlier")]);
  vi.mocked(reportApi.read).mockImplementation(async (_research, id) => ({
    ...saved(id),
    html: `<html><head></head><body><p>语序</p>
      <span hidden data-workbench-object='{"kind":"code","id":"run","artifact_name":"plot.json"}'>原图</span>
      </body></html>`,
  }));
  const props = { study, initialPlace: place, onOriginal };
  const scrollTo = vi.fn();
  const panel = (id?: string) => (
    <div onLoadCapture={({ target }) => {
      if (target instanceof HTMLIFrameElement) target.contentWindow!.scrollTo = scrollTo;
    }}>
      <ReportPanel {...props} active={!!id} reportId={id} request={{ manual: !!id }} />
    </div>
  );
  const view = render(panel());
  expect(updateContext).not.toHaveBeenCalled();
  expect(reportApi.read).not.toHaveBeenCalled();
  view.rerender(panel("earlier"));
  const frame = await screen.findByTitle("研究报告预览") as HTMLIFrameElement;
  await waitFor(() => expect(updateContext).toHaveBeenCalledWith({ reading_place: { report: place } }));
  fireEvent.load(frame);
  expect(scrollTo).toHaveBeenCalledWith({ top: 1219, behavior: "instant" });
  view.rerender(panel("latest"));
  await waitFor(() => expect(updateContext).toHaveBeenLastCalledWith({
    reading_place: { report: { report_id: "latest", anchor: -1, top: 0, scroll: 0 } },
  }));
});

it("defers reports until opened and keeps the selected original after closing and reopening", async () => {
  const study = { server: { id: "r" } } as unknown as Study;
  vi.mocked(reportApi.list).mockResolvedValue([
    saved("latest"),
    saved("original"),
  ]);
  vi.mocked(reportApi.read).mockImplementation(async (_research, id) =>
    saved(id),
  );
  const view = render(<ReportPanel study={study} active={false} />);
  expect(reportApi.list).not.toHaveBeenCalled();
  view.rerender(<ReportPanel study={study} active />);
  await screen.findByTitle("研究报告预览");
  expect(
    screen.getByRole("option", {
      name: /^original\s2026/,
    }),
  ).toBeTruthy();
  fireEvent.change(screen.getByLabelText("已保存报告"), {
    target: { value: "original" },
  });
  await waitFor(() =>
    expect(screen.getByLabelText("已保存报告")).toHaveProperty(
      "value",
      "original",
    ),
  );
  const frame = screen.getByTitle("研究报告预览");
  view.rerender(<ReportPanel study={study} active={false} />);
  vi.mocked(reportApi.list).mockResolvedValue([
    saved("newest"),
    saved("latest"),
    saved("original"),
  ]);
  view.rerender(<ReportPanel study={study} active />);
  await screen.findByTitle("newest 2026-10-17");
  expect(screen.getByLabelText("已保存报告")).toHaveProperty(
    "value",
    "original",
  );
  expect(screen.getByTitle("研究报告预览")).toBe(frame);
  expect(frame.getAttribute("srcdoc")).toBe(saved("original").html);
  expect(screen.queryByRole("button", { name: "放大阅读报告" })).toBeNull();
});

it("submits the same request once across closing and reopening", async () => {
  const study = { server: { id: "r" } } as unknown as Study;
  let finish!: () => void;
  const onGenerate = vi.fn(
    () =>
      new Promise<void>((resolve) => {
        finish = resolve;
      }),
  );
  const view = render(<ReportPanel study={study} onGenerate={onGenerate} />);
  await screen.findByText("可以根据当前研究记录生成一份报告。");
  fireEvent.click(screen.getByRole("button", { name: "生成报告" }));
  view.rerender(
    <ReportPanel study={study} onGenerate={onGenerate} active={false} />,
  );
  view.rerender(<ReportPanel study={study} onGenerate={onGenerate} active />);
  await act(async () => finish());
  await screen.findByText("报告请求已提交。");
  expect(onGenerate).toHaveBeenCalledOnce();
  expect(screen.queryByTitle("研究报告预览")).toBeNull();
});
it("follows a newly delivered report when the reader opened the general report window", async () => {
  const original = saved("original"),
    delivered = saved("delivered");
  vi.mocked(reportApi.list)
    .mockResolvedValueOnce([original])
    .mockResolvedValue([delivered, original]);
  vi.mocked(reportApi.read).mockImplementation(async (_research, id) =>
    id === "delivered" ? delivered : original,
  );
  const onReportChange = vi.fn();
  const study = { server: { id: "r", delegations: [] } } as unknown as Study;
  const view = render(
    <ReportPanel study={study} onReportChange={onReportChange} />,
  );
  await waitFor(() =>
    expect(onReportChange).toHaveBeenLastCalledWith(original),
  );
  view.rerender(
    <ReportPanel
      study={
        {
          ...study,
          server: {
            ...study.server,
            delegations: [
              { id: "delivered", deliverable: "research", status: "completed" },
            ],
          },
        } as unknown as Study
      }
      onReportChange={onReportChange}
    />,
  );
  await screen.findByTitle("delivered 2026-10-17");
  await waitFor(() => expect(reportApi.read).toHaveBeenCalledTimes(2));
  await waitFor(() =>
    expect(onReportChange).toHaveBeenLastCalledWith(delivered),
  );
});

it("refreshes saved reports when an ordinary research delegation completes", async () => {
  const state = (status: string) =>
    ({
      server: {
        id: "r",
        delegations: [
          {
            id: "work",
            deliverable: "research",
            status,
            initial_materials: [],
          },
        ],
      },
    }) as unknown as Study;
  const { rerender } = render(<ReportPanel study={state("waiting")} />);
  await waitFor(() => expect(reportApi.list).toHaveBeenCalledTimes(1));
  vi.mocked(reportApi.list).mockResolvedValue([
    { id: "delivered", title: "研究结论", created_at: "today" },
  ] as never);
  vi.mocked(reportApi.read).mockResolvedValue({
    id: "delivered",
    research_id: "r",
    publication: "published" as const,
    created_at: "today",
    title: "研究结论",
    html: "<p>Saved findings</p>",
  } as ProgressReport);
  rerender(<ReportPanel study={state("completed")} />);
  await waitFor(() =>
    expect(reportApi.read).toHaveBeenCalledWith(
      "r",
      "delivered",
      expect.any(AbortSignal),
    ),
  );
  expect(await screen.findByTitle("研究报告预览")).toBeTruthy();
});

it("keeps a saved report's time, HTML and discussion identity when new guidance reopens research", async () => {
  const original = { ...saved("original"), created_at: "2026-11-04T08:00:00Z" };
  vi.mocked(reportApi.list).mockResolvedValue([original]);
  vi.mocked(reportApi.read).mockResolvedValue(original);
  const onReportChange = vi.fn();
  const study = {
    server: {
      id: "r",
      delegations: [
        { id: "research", deliverable: "research", status: "completed" },
      ],
    },
  } as unknown as Study;
  const view = render(
    <ReportPanel study={study} onReportChange={onReportChange} />,
  );
  await waitFor(() =>
    expect(onReportChange).toHaveBeenLastCalledWith(original),
  );
  view.rerender(
    <ReportPanel
      study={
        {
          ...study,
          server: {
            ...study.server,
            updated_at: "2026-11-04T09:00:00Z",
            requirements: [
              {
                id: "new-guidance",
                text: "重新核对区域定义",
                status: "active",
              },
            ],
            delegations: [
              {
                id: "research",
                deliverable: "research",
                status: "active",
                task_id: "reopened",
              },
            ],
          },
        } as unknown as Study
      }
      onReportChange={onReportChange}
    />,
  );
  expect(reportApi.list).toHaveBeenCalledTimes(2);
  expect(reportApi.read).toHaveBeenCalledTimes(1);
  expect(
    screen
      .getByText(/2026\/11\/04/, { selector: "time" })
      .getAttribute("datetime"),
  ).toBe(original.created_at);
  expect(screen.getByTitle("研究报告预览").getAttribute("srcdoc")).toBe(
    original.html,
  );
  expect(screen.queryByRole("combobox", { name: "已保存报告" })).toBeNull();
  expect(onReportChange).toHaveBeenLastCalledWith(original);
});

it("keeps a manually read edition when a newer report arrives during a visit to the original", async () => {
  const study = { server: { id: "r" } } as unknown as Study;
  const before = saved("archived");
  const after = { ...saved("later"), edition: { ...before.edition!, number: 2, previous_id: before.id } };
  vi.mocked(reportApi.list)
    .mockResolvedValueOnce([before])
    .mockResolvedValue([after, before]);
  vi.mocked(reportApi.read)
    .mockResolvedValueOnce(before)
    .mockResolvedValueOnce(after);
  const view = render(<ReportPanel study={study} keepReading />);
  const frame = await screen.findByTitle("研究报告预览");
  view.rerender(<ReportPanel study={study} keepReading active={false} />);
  view.rerender(
    <ReportPanel study={study} keepReading active savedEvent="delivered" />,
  );
  const next = await screen.findByRole("button", { name: "查看第 2 版" });
  expect(frame.getAttribute("srcdoc")).toBe(before.html);
  expect(reportApi.read).toHaveBeenCalledTimes(1);
  fireEvent.click(next);
  await waitFor(() => expect(frame.getAttribute("srcdoc")).toBe(after.html));
  expect(screen.queryByRole("button", { name: "查看第 2 版" })).toBeNull();
});

it("opens the chosen work by default and only offers a newer edition of that work", async () => {
  const study = { server: { id: "r" } } as unknown as Study;
  const first = { ...saved("paper"), primary: { work_id: "paper", maintain: true } };
  const next = { ...saved("revision"), primary: first.primary,
    edition: { ...first.edition!, number: 2, previous_id: first.id } };
  const handout = saved("course");
  const list = [handout, next, first];
  vi.mocked(reportApi.list).mockResolvedValue(list);
  vi.mocked(reportApi.read).mockImplementation(async (_, id) => list.find(entry => entry.id === id)!);
  const view = render(<ReportPanel study={study} />);
  const frame = await screen.findByTitle("研究报告预览");
  expect(frame.getAttribute("srcdoc")).toBe(next.html);
  expect(screen.getByRole("option", { name: /主要报告.*第 2 版.*revision/ })).toBeTruthy();
  expect(screen.getByRole("option", { name: /course/ }).textContent).not.toMatch(/最新|历史|旧版/);
  view.rerender(<ReportPanel study={study} reportId="paper" />);
  const jump = await screen.findByRole("button", { name: "查看第 2 版" });
  expect(frame.getAttribute("srcdoc")).toBe(first.html);
  expect(screen.queryByRole("button", { name: "编辑与维护" })).toBeNull();
  fireEvent.click(jump);
  await waitFor(() => expect(frame.getAttribute("srcdoc")).toBe(next.html));
});

it("keeps displaying the formal report while drafts are saved and switches on publication", async () => {
  const study = { server: { id: "r" } } as unknown as Study;
  const old = saved("old");
  const final = { ...saved("report"), publication: "published" as const };
  vi.mocked(reportApi.list)
    .mockResolvedValueOnce([old])
    .mockResolvedValueOnce([old])
    .mockResolvedValueOnce([final, old]);
  vi.mocked(reportApi.read)
    .mockResolvedValueOnce(old)
    .mockResolvedValueOnce(final);
  const view = render(<ReportPanel study={study} />);
  const frame = await screen.findByTitle("研究报告预览");
  view.rerender(<ReportPanel study={study} savedEvent="work/12" />);
  await waitFor(() => expect(reportApi.list).toHaveBeenCalledTimes(2));
  expect(reportApi.read).toHaveBeenCalledTimes(1);
  expect(frame.getAttribute("srcdoc")).toBe(old.html);
  view.rerender(<ReportPanel study={study} savedEvent="work/25" />);
  await waitFor(() => expect(frame.getAttribute("srcdoc")).toBe(final.html));
  expect(
    screen.getByRole("option", { name: /^report\s2026/ }),
  ).toBeTruthy();
});

it("checks the question attached to each passage on return without reloading the edition", async () => {
  const study = { server: { id: "r" } } as unknown as Study;
  const html =
    "<html><head></head><body>" +
    ["p_2233445566778899", "p_0011223344556677"]
      .map(
        (path) =>
          '<div class="report-claim">组内比较的范围更小。</div><span data-cited-judgment="r1" data-citation-key="' +
          path +
          ':r1"></span>',
      )
      .join("") +
    "</body></html>";
  const original = { ...saved("edition"), html };
  const update = {
    record_id: "r1",
    claim_path: "p_0011223344556677",
    question_id: "q2",
    question: "组内差异如何？",
    historical: false,
    current_id: "narrower",
    retired: false,
    needs_review: false,
    summary: "只适用于总体。",
    reason: "组内比较的范围更小。",
  };
  vi.mocked(reportApi.read).mockResolvedValue(original);
  vi.mocked(reportApi.updates)
    .mockResolvedValueOnce({ "p_0011223344556677": { status:"revised",citations:{"p_0011223344556677:r1":update} } })
    .mockResolvedValueOnce({});
  const open = vi.fn();
  const panel = (active: boolean, version = "1") => (
    <ReportPanel
      study={study}
      reportId="edition"
      active={active}
      findingVersion={version}
      onOriginal={open}
    />
  );
  const view = render(panel(true));
  const frame = (await screen.findByTitle("研究报告预览")) as HTMLIFrameElement;
  expect(reportApi.updates).not.toHaveBeenCalled();
  const srcdoc = frame.srcdoc;
  const contents = frame.contentDocument!;
  contents.body.innerHTML = new DOMParser().parseFromString(
    srcdoc,
    "text/html",
  ).body.innerHTML;
  fireEvent.load(frame);
  const paragraph = contents.querySelector(".report-claim");
  view.rerender(panel(false));
  view.rerender(panel(true));
  await waitFor(() =>
    expect(contents.body.textContent).toContain(update.summary),
  );
  expect(screen.getByText("报告引用的判断已有修订")).toBeTruthy();
  const markers = contents.querySelectorAll("[data-cited-judgment]");
  expect(markers[0].textContent).toBe("");
  expect(markers[1].textContent).toContain(update.question);
  expect(markers[1].textContent).toContain(update.summary);
  // A reason about today's application remains attached to that question,
  // even if the saved prose already contains the same words.
  expect(markers[1].querySelector(".change-reason")?.textContent).toBe(update.reason);
  expect(frame.srcdoc).toBe(srcdoc);
  fireEvent.click(
    frame.contentDocument!.querySelector("button[data-judgment-key]")!,
  );
  expect(open).toHaveBeenCalledWith(
    { kind: "evidence", target: { kind: "record", id: "narrower" } },
    expect.objectContaining({ id: "edition" }),
  );
  expect(contents.querySelector(".report-claim")).toBe(paragraph);
  expect(screen.getByRole("button", { name: "定位到该段" })).toBeTruthy();
  view.rerender(panel(true, "2"));
  await waitFor(() =>
    expect(frame.contentDocument!.body.textContent).not.toContain(
      update.summary,
    ),
  );
  expect(frame.srcdoc).toBe(srcdoc);
  expect(frame.contentDocument!.querySelector(".report-claim")).toBe(paragraph);
  expect(screen.queryByRole("button", { name: "定位到该段" })).toBeNull();
  expect(reportApi.read).toHaveBeenCalledTimes(1);
  expect(original.html).toBe(html);
});

it("keeps a later edition free of the previous edition's delayed review even with identical prose", async () => {
  const html =
    '<p>两组的分布不同。</p><span data-cited-judgment="r1" data-citation-key="p_2233445566778899:r1"></span>';
  const study = { server: { id: "r" } } as unknown as Study;
  let complete!: (changes: Awaited<ReturnType<typeof reportApi.updates>>) => void;
  vi.mocked(reportApi.read).mockImplementation(async (_, id) => ({ ...saved(id), html }));
  vi.mocked(reportApi.updates).mockResolvedValue({}).mockImplementationOnce(
    () => new Promise((done) => { complete = done; }),
  );
  const panel = (id: string, version: string) => (
    <ReportPanel study={study} active findingVersion={version} reportId={id} onOriginal={vi.fn()} />
  );
  const view = render(panel("first", "1"));
  const first = await screen.findByTitle("研究报告预览");
  view.rerender(panel("first", "2"));
  await waitFor(() => expect(reportApi.updates).toHaveBeenCalledWith("r", "first", expect.any(AbortSignal)));
  view.rerender(panel("second", "2"));
  await waitFor(() => expect(screen.getByTitle("研究报告预览")).not.toBe(first));
  const second = screen.getByTitle("研究报告预览") as HTMLIFrameElement;
  second.contentDocument!.body.innerHTML = html;
  fireEvent.load(second);
  await act(async () => complete({
    p_2233445566778899: {status: "review", citations: {
      "p_2233445566778899:r1": {
        record_id:"r1", claim_path:"p_2233445566778899", current_id:"r1", historical:false, retired:false,
        needs_review:true, summary:"", reason:"另一版的质疑", question_id:"q", question:"哪一组？",
      }
    }}
  }));
  expect(screen.getByTitle("研究报告预览")).toBe(second);
  expect(second.contentDocument!.body.textContent).toBe("两组的分布不同。");
  expect(screen.queryByRole("button", { name:"定位到该段" })).toBeNull();
});

it("retains each objection once with its own scope while review of a passage proceeds", () => {
  const html = ["a","b","c"].map(id =>
    '<span data-cited-judgment="' + id + '" data-citation-key="p_2233445566778899:' + id + '"></span>'
  ).join("");
  const review = {id:"1", kind:"objection" as const, reason:"复核成员是否重叠。"};
  const other = {id:"2", kind:"objection" as const, reason:"复核各组的权重。"};
  function entry(id: string, reasons: Array<{id:string; kind:"support"|"objection"; reason:string}>) {
    return {
      record_id:id, claim_path:"p_2233445566778899", question_id:"q", question:"组间差异有多大？",
      historical:false, current_id:id, retired:false, needs_review:true, summary:"", reason:"",
      causes:reasons,
    };
  }
  const original = vi.fn();
  function preview(stage: number) {
    const citations: Record<string,ReturnType<typeof entry>> = {};
    if (stage === 0) {
      citations["p_2233445566778899:a"] = entry("a", [{ ...review,kind:"support",reason:"传递来的第一条"}]);
      citations["p_2233445566778899:b"] = entry("b", [review,other]);
    } else if (stage === 1) citations["p_2233445566778899:b"] = entry("b", [other]);
    if (stage < 2) citations["p_2233445566778899:c"] = entry("c", [{...other,kind:"support",reason:"传递来的第二条"}]);
    const report = {...saved("edition"), html, affected_passages: stage < 2
      ? { p_2233445566778899:{ status:"review" as const, citations } }
      : undefined};
    return <SavedReportPreview report={report} onOriginal={original} />;
  }
  const view = render(preview(0));
  const frame = screen.getByTitle("研究报告预览") as HTMLIFrameElement;
  const doc = frame.contentDocument!;
  doc.body.innerHTML = html;
  fireEvent.load(frame);
  expect(doc.querySelectorAll(".reading-change")).toHaveLength(1);
  const reasons = () => Array.from(doc.querySelectorAll(".change-reason"), node => node.textContent);
  expect(reasons()).toEqual(["涉及第 1、2 项判断　"+review.reason,"涉及第 2、3 项判断　"+other.reason]);
  view.rerender(preview(1));
  expect(reasons()).toEqual([other.reason]);
  expect(doc.querySelectorAll(".change-entry")).toHaveLength(2);
  view.rerender(preview(2));
  expect(doc.querySelectorAll(".reading-change")).toHaveLength(0);
  expect(doc.querySelectorAll("[data-citation-key]")).toHaveLength(3);
});

it("keeps the cited caption and the review explanation together across intervening comparisons", () => {
  const path = "p_1a2b3c4d5e6f7890";
  const report = {
    ...saved("old"),
    html: `<html><head></head><body><div class="report-figure">
      <figure><figcaption>各地区的可比样本</figcaption></figure>
      <div class="figure-reading"><p>分地区比较</p>
        <span data-cited-judgment="r1" data-citation-key="a"></span>
      </div></div></body></html>`,
    affected_passages: {
      [path]: {status:"review" as const, citations:{a:{
        record_id:"r1", claim_path:path, question_id:"q", question:"地区差异如何？",
        historical:false, current_id:"r1", retired:false, needs_review:true,
        summary:"", reason:"有三种语言的归属需要重新核对。",
      }}},
    },
  };
  const onRead = vi.fn();
  render(<SavedReportPreview report={report} onOriginal={vi.fn()} onRead={onRead} />);
  const frame = screen.getByTitle("研究报告预览") as HTMLIFrameElement;
  const doc = frame.contentDocument!;
  doc.body.innerHTML = new DOMParser().parseFromString(frame.srcdoc, "text/html").body.innerHTML;
  const view = frame.contentWindow!;
  view.scrollBy = (options?: number | ScrollToOptions, y?: number) => {
    const delta = typeof options === "number" ? y : options?.top;
    Object.defineProperty(view, "scrollY", { value: view.scrollY + (delta ?? 0), configurable: true });
  };
  Object.defineProperty(view, "innerHeight", { value: 712, configurable: true });
  fireEvent.load(frame);

  const caption = doc.querySelector("figcaption")!;
  const note = doc.querySelector(".reading-change")!;
  const reason = note.querySelector(".change-reason")!;
  caption.getBoundingClientRect = () => new DOMRect(0, 500, 600, 53);
  note.getBoundingClientRect = () => new DOMRect(0, 880, 600, 180);
  reason.getBoundingClientRect = () => new DOMRect(0, 960, 600, 46);
  fireEvent.click(screen.getByRole("button", { name: "定位到该段" }));
  const delta = view.scrollY;
  expect(caption.getBoundingClientRect().top - delta).toBeGreaterThanOrEqual(16);
  expect(note.getBoundingClientRect().bottom - delta).toBeLessThanOrEqual(view.innerHeight);
  expect(note.contains(doc.activeElement)).toBe(true);
  expect(onRead).toHaveBeenLastCalledWith(expect.objectContaining({ review: path, scroll: delta }));
  fireEvent.click(screen.getByRole("button", { name: "收起" }));
  expect(onRead).toHaveBeenLastCalledWith(expect.objectContaining({ review: undefined, scroll: delta }));
});

it("cycles through updated passages and skips a stale record key even at the end of a report", () => {
  const html =
    "<html><head></head><body>" +
    ["a", "b", "c"]
      .map(
        (key) =>
          '<span data-cited-judgment="r1" data-citation-key="' +
          key +
          '"></span>',
      )
      .join("") +
    "</body></html>";
  const update = {
    record_id: "r1",
    claim_path: "p_2233445566778899",
    question_id: "q2",
    question: "同群是否也成立？",
    historical: false,
    current_id: "updated",
    retired: false,
    needs_review: true,
    summary: "",
    reason: "需要复核。",
  };
  const report = {
    ...saved("old"),
    html,
    affected_passages: {
      p_2233445566778899: {status:"review" as const,citations:{
        a: update, b: { ...update, record_id: "different" }
      }},
      "p_0011223344556677": {status:"review" as const,citations:{
        c: {...update,claim_path:"p_0011223344556677"}
      }},
    },
  };
  render(<SavedReportPreview report={report} onOriginal={vi.fn()} />);
  const frame = screen.getByTitle("研究报告预览") as HTMLIFrameElement;
  const doc = frame.contentDocument!;
  doc.body.innerHTML = new DOMParser().parseFromString(
    frame.srcdoc,
    "text/html",
  ).body.innerHTML;
  frame.contentWindow!.scrollBy = vi.fn();
  fireEvent.load(frame);
  expect(doc.querySelectorAll(".reading-change")).toHaveLength(2);
  for (const [key,action] of [["a","逐处查看"],["c","下一处"],["a","回到第一处"]]) {
    fireEvent.click(screen.getByRole("button", { name: action }));
    expect(doc.activeElement?.closest("[data-citation-key]")?.getAttribute("data-citation-key")).toBe(key);
    expect(doc.querySelectorAll(".reading-change .change-body:not([hidden])")).toHaveLength(1);
  }
});

it("opens an exact corrected cell from a direct citation and keeps the archived reading unchanged", async () => {
  const study = { server: { id: "r" } } as unknown as Study;
  const source = {kind: "upload" as const, id: "raw", version: "sha256", row_indices: [4], column: "class"};
  const html = '<html><body><p>两组都有记录。</p><span hidden data-evidence-passage="p_2233445566778899"></span>' +
    '<p>语言分布。</p><span hidden data-evidence-passage="p_0011223344556677"></span>' +
    '<span hidden data-workbench-object=\'' + JSON.stringify(source) + '\'>查看上传原表第 6 行</span></body></html>';
  const original = {...saved("edition"), html};
  const reason = "此处标的是词类，不代表具体形式。";
  const open = vi.fn();
  vi.mocked(reportApi.read).mockResolvedValue(original);
  vi.mocked(reportApi.updates).mockResolvedValueOnce({
    p_2233445566778899: {
      status: "review", citations: {},
      evidence_changes: [{ id: "fact-v2", kind: "fact", source, reason }],
    },
  }).mockResolvedValueOnce({});
  const panel = (version: string) => (
    <ReportPanel study={study} active reportId="edition" findingVersion={version} onOriginal={open} />
  );
  const view = render(panel("1"));
  const frame = (await screen.findByTitle("研究报告预览")) as HTMLIFrameElement;
  const contents = frame.contentDocument!;
  contents.body.innerHTML = new DOMParser().parseFromString(frame.srcdoc, "text/html").body.innerHTML;
  fireEvent.load(frame);
  const first = contents.querySelector("p");
  view.rerender(panel("2"));
  await waitFor(() => expect(contents.body.textContent).toContain(reason));
  const note = contents.querySelector<HTMLElement>(".reading-change")!;
  expect(note.hidden).toBe(false);
  expect(note.dataset.passage).toBe("p_2233445566778899");
  expect(note.querySelector("button")?.textContent).toBe("核对本段依据");
  expect(contents.querySelectorAll(".reading-change")).toHaveLength(1);
  fireEvent.click(note.querySelector("button[data-change-key]")!);
  expect(open.mock.calls[0][0]).toEqual({kind: "evidence", target:source});
  expect(reportOriginal(original, 0)).toEqual({kind: "evidence", target:source});
  expect(standaloneReportHtml(original)).not.toMatch(/data-evidence-passage|sha256/);
  view.rerender(panel("3"));
  await waitFor(() => expect(contents.querySelector(".reading-change")).toBeNull());
  expect(contents.querySelector("p")).toBe(first);
  expect(first?.textContent).toBe("两组都有记录。");
});

it("opens the cited sample when the population changes without a factual correction", async () => {
  const study = { server: { id: "r" } } as unknown as Study;
  const source = {
    kind: "common_sample" as const,
    id: "sample:original",
    sample_reading: {
      weighting: "equal_language" as const,
      estimate: {
        outcome_id: "rate", category: "y",
        contrast: { column: "group", reference: "A", comparison: "B" },
        allocation_scope: "sample" as const, retain_parent_weights: false,
        part: "compared" as const,
      },
    },
  };
  const html = '<p>两组的比例不同。</p><span hidden data-evidence-passage="p_2233445566778899"></span>';
  const reason = "当前采用范围已排除 A。";
  const original = { ...saved("edition"), html, affected_passages: {
    p_2233445566778899: { status: "review" as const, citations: {}, evidence_changes: [
      { id: "population", kind: "material" as const, source, reason },
    ] },
  } };
  const open = vi.fn();
  vi.mocked(reportApi.read).mockResolvedValue(original);
  render(<ReportPanel study={study} active reportId="edition" onOriginal={open} />);
  const frame = (await screen.findByTitle("研究报告预览")) as HTMLIFrameElement;
  const contents = frame.contentDocument!;
  contents.body.innerHTML = new DOMParser().parseFromString(frame.srcdoc, "text/html").body.innerHTML;
  fireEvent.load(frame);
  const note = contents.querySelector(".reading-change")!;
  fireEvent.click(note.querySelector("button")!);
  expect(note.textContent).toContain(reason);
  const link = note.querySelector("button[data-change-key]")!;
  expect(link.textContent).toBe("查看所引样本");
  fireEvent.click(link);
  expect(open.mock.calls[0][0]).toEqual({ kind: "evidence", target: source });
});

it("compares a proposed local revision from the affected paragraph and keeps the edition on refusal", async () => {
  const study = { server: { id: "r" } } as unknown as Study;
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  const original = { ...saved("essay"), html: '<p class="report-paragraph"><span id="p_2233445566778899" class="report-claim">原文<span hidden data-evidence-passage="p_2233445566778899"></span></span></p>' };
  const pending = { ...original, suggestion: {report_id:"suggested", paths:["p_2233445566778899"], reason:"依据有变"} };
  vi.mocked(reportApi.list).mockResolvedValueOnce([pending]).mockResolvedValue([original]);
  vi.mocked(reportApi.read).mockResolvedValue(pending);
  vi.mocked(reportApi.changes).mockResolvedValue({
    base_id:"essay", report_id:"suggested", reason:"只有部分语系可比。", decision_required:true, partial:false,
    changes:[{path:"p_2233445566778899", before:"原文", after:"限定后", manual_fields:[], citations_changed:true, moved:false, disposition:"retained", links:[]}],
  });
  vi.mocked(reportApi.decide).mockResolvedValue("essay");
  render(<ReportPanel study={study} onOriginal={vi.fn()}/>);
  const frame = await screen.findByTitle("研究报告预览") as HTMLIFrameElement;
  const contents = frame.contentDocument!;
  contents.body.innerHTML = original.html;
  expect(contents.body.textContent).toBe("原文");
  fireEvent.load(frame);
  const note = await waitFor(() => {
    const marker = contents.querySelector(".revision-note");
    expect(marker).not.toBeNull();
    return marker!;
  });
  expect(vi.mocked(reportApi.changes)).not.toHaveBeenCalled();
  fireEvent.click(note);
  expect(await screen.findByText("只有部分语系可比。")).toBeTruthy();
  expect(screen.getByText("限定后")).toBeTruthy();
  expect(frame.srcdoc).not.toContain("限定后");
  fireEvent.click(screen.getByText("不采用这次修订"));
  await waitFor(() => expect(contents.querySelector(".revision-note")).toBeNull());
  expect(reportApi.decide).toHaveBeenCalledWith("r", "essay", {report_id:"suggested", decision:"decline"});
  expect(frame.srcdoc).toBe(original.html);
  expect(reportApi.read).toHaveBeenCalledTimes(1);
});

it("uses delivery time and version and omits owner links even from the portable original", () => {
  const first = saved("old");
  const html = '<html><head></head><body><header><h1>旧题</h1>' +
    '<p class="report-meta">' + first.created_at + '</p></header>' +
    '<p><a href="http://127.0.0.1/store">授权文件</a>' +
    '<a href="https://example.com/a?token=private">资料</a>' +
    '<a href="#study=r&report=secret">原件</a>' +
    '<a href="https://example.org/chapters/5">第 5 章</a></p></body></html>';
  const content = standaloneReportHtml({...first, html, edition: {
    ...first.edition!, number:2, delivered_at:"2026-11-06T06:02:33Z",
  }});
  expect(content).toContain("第 2 版");
  expect(content).toContain("2026-11-06T06:02:33Z");
  expect(content).not.toMatch(/private|secret|127\.0\.0\.1|2026-10-17/);
  expect(content).toContain('href="https://example.org/chapters/5"');
});

it("opens the edition's figure origin independently of a paragraph without taking an adjacent judgment for the figure", () => {
  const source = { kind: "code", id: "chart-run", artifact_name: "chart.view.json" };
  const mark = (target: object) => `<span hidden data-workbench-object='${JSON.stringify(target)}'>原件</span>`;
  const report = { ...saved("archive"), html: `<html><head></head><body><section>
    <article class="report-article"><div class="report-claim"><p>分布
      <span class="evidence-links">${mark({kind:"record",id:"claim"})}</span>
    </p></div><div class="report-figure"><p class="figure-number">图 3</p>
      <figure><figcaption>词序</figcaption></figure>
      <div class="figure-reading">${mark(source)}${mark({kind:"record",id:"caption"})}</div>
    </div>${mark({kind:"record",id:"other"})}</article></section></body></html>` };
  const onOriginal = vi.fn();
  render(<SavedReportPreview report={report} onOriginal={onOriginal} />);
  const frame = screen.getByTitle("研究报告预览") as HTMLIFrameElement;
  const doc = frame.contentDocument!;
  doc.body.innerHTML = new DOMParser().parseFromString(frame.srcdoc, "text/html").body.innerHTML;
  fireEvent.load(frame);
  fireEvent.click(doc.querySelector(".report-note-call")!);
  const link = doc.querySelector<HTMLAnchorElement>(".report-figure .figure-tools > a[data-basis]")!;
  expect(doc.querySelector(".inline-note a[data-basis='1']")).toBeNull();
  expect(link.closest(".report-figure")?.textContent).toContain("图 3");
  fireEvent.click(link);
  expect(onOriginal).toHaveBeenCalledWith(source, report);
  expect(link.hash).toBe("#study=r&report=archive&basis=1");
});
