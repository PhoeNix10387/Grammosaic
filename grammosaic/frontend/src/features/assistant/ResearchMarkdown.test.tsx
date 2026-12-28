// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MarkdownReading } from "../../shared/MarkdownReading";
import { ResearchMarkdown } from "./ResearchMarkdown";
import type { CodeRunSummary } from "../../shared/api/code";
import { ArtifactRuns } from "../code/CsvSessionNotice";
import { ReplyReading } from "./ReplyReading";
import { pathDestination } from "../../app/workspaceNavigation";
import type { ResearchFile } from "../../shared/api/files";

it("opens the script revision bound to this reply, including after a handle is reused", () => {
  const open = vi.fn();
  const entry = (id: string) => (
    <ResearchMarkdown text="[分析脚本](E6)" onOpenDelivery={open}
      task={{reply_links: {E6: {kind: "script_revision", id}}}} />
  );
  const view = render(entry("old"));
  for (const id of ["new", "old"]) {
    view.rerender(entry(id));
    fireEvent.click(screen.getByTitle("打开引用的这版脚本"));
    expect(pathDestination(open.mock.calls.at(-1)![0])).toEqual({
      kind: "evidence", target: {kind: "script_revision", id},
    });
  }
});

it("preserves both endpoints of the cited script comparison", () => {
  const open = vi.fn();
  const link = {kind: "script_revision" as const, id: "current", from_revision: "original"};
  render(<ResearchMarkdown text="[比较脚本](E7)" onOpenDelivery={open}
    task={{reply_links: {E7: link}}} />);
  fireEvent.click(screen.getByTitle("对照两版脚本"));
  expect(pathDestination(open.mock.calls[0][0])).toEqual({kind: "evidence", target: link});
});

it("handles CJK emphasis beside punctuation without changing literal code, escapes or links", () => {
  const text = "**结论：**该组有**「差异」**的证据。\n\n" +
    "`**示例：**保留` 和 \\*\\*原文\\*\\*，见[原表](https://example.org/source?a=2)。";
  const view = render(<ResearchMarkdown text={text} />);
  for (const content of [<ResearchMarkdown text={text} />, <ResearchMarkdown text={text} verbatim />, <MarkdownReading text={text} />]) {
    view.rerender(content);
    expect(Array.from(view.container.querySelectorAll("strong"), e => e.textContent)).toEqual(["结论：", "「差异」"]);
    expect(view.container.querySelector("code")?.textContent).toBe("**示例：**保留");
    expect(view.container.textContent).toContain("**原文**");
    expect(screen.getByRole("link", { name: "原表" }).getAttribute("href")).toBe("https://example.org/source?a=2");
  }
});

it("keeps file downloads distinct from table readings and rejects other studies", () => {
  const url = "/api/researches/study/files/data/download";
  const openTable = vi.fn();
  const file = { id: "data", filename: "data.csv" } as ResearchFile;
  render(<ReplyReading.Provider value={{
    research: "study", files: [file], openTable, tasks: [], openTarget: vi.fn(),
  }}>
    <ResearchMarkdown
      text={"[查看原表](" + url + ") [下载](" + url + "#download) [其他研究](" +
        url.replace("/study/", "/other/") + "#download)"}
      task={{ research_id: "study" }}
    />
  </ReplyReading.Provider>);
  const link = screen.getByRole("link", { name: "下载" });
  expect(link.hasAttribute("download")).toBe(true);
  expect(link.getAttribute("href")).toBe(url + "#download");
  expect(screen.queryByRole("link", { name: "其他研究" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "查看原表" }));
  expect(openTable).toHaveBeenCalledOnce();
});

it("opens clean tab files as tables and preserves originals with leading notes as downloads", () => {
  const openTable = vi.fn();
  const files = [
    { id: "clean", filename: "clean.TAB", media_type: "text/tab-separated-values" },
    { id: "notes", filename: "notes.tab", media_type: "text/plain" },
  ] as ResearchFile[];
  const base = "/api/researches/study/files/";
  render(<ReplyReading.Provider value={{
    research: "study", files, openTable, tasks: [], openTarget: vi.fn(),
  }}>
    <ResearchMarkdown
      text={"[原表](" + base + "clean/download) [含引文的原件](" + base + "notes/download)"}
      task={{ research_id: "study" }}
    />
  </ReplyReading.Provider>);
  expect(screen.getByRole("link", { name: "含引文的原件" }).getAttribute("href"))
    .toBe(base + "notes/download");
  fireEvent.click(screen.getByRole("button", { name: "原表" }));
  expect(openTable).toHaveBeenCalledOnce();
});

it("resolves an explicit row or an unambiguous table coordinate without guessing from numbers", () => {
  const base = "/api/researches/study/files/";
  const url = base + "data-a/download";
  const sameName = base + "data-b/download";
  const files = ["data-a", "data-b"].map(id => ({ id, filename: "记录.tsv" }) as ResearchFile);
  const openTable = vi.fn();
  const text = [
    "[原始值 0.012346](" + sameName + "#row=47)", "",
    "表头为第 1 行", "",
    "| 值 | 行号 | 记录来源 |", "|---|---|---|",
    "| 9 | 9 | [表格](" + url + ") |",
    "| 7 | 152 | 同上 |",
    "| 1 | 88 | |", "| 5 | 89 | 同上 |",
    "| 7 | 97 | [A](" + url + ") [B](" + sameName + ") |", "",
    "| 表 | 行号 |", "|---|---|", "| [A](" + url + ") | 51 |", "",
    "不把表头算第 1 行", "",
    "| 表 | 行号 |", "|---|---|", "| [A](" + url + ") | 52 |", "",
    "[未登记](" + base + "other/download#row=2) [表头](" + url + "#row=1)",
    "[外部](" + url.replace("study", "other") + "#row=47) [无效](" + url + "#row=0)",
  ].join("\n");
  const reply = () => <ReplyReading.Provider value={{
    research: "study", files, openTable, tasks: [], openTarget: vi.fn(),
  }}>
    <ResearchMarkdown text={text} task={{ research_id: "study" }} />
  </ReplyReading.Provider>;
  const view = render(reply());
  const target = screen.getByRole("button", { name: "记录.tsv 第 152 行" });
  target.focus();
  view.rerender(reply());
  expect(document.activeElement).toBe(target);
  fireEvent.click(target);
  fireEvent.click(screen.getByText("原始值 0.012346"));
  expect(openTable.mock.calls).toEqual([[{ reading: files[0], row: 152 }], [{ reading: files[1], row: 47 }]]);
  expect(screen.getAllByRole("button", { name: /第 \d+ 行/ })).toHaveLength(3);
  expect(screen.queryByRole("link")).toBeNull();
});

afterEach(cleanup);
it("keeps exact original uploads clickable in a reply table only for this study", () => {
  const path = "/api/researches/study/files/file-a";
  const text = [
    "| 原件 | 行号 |", "|---|---|",
    "| [记录](" + path + "/download) | 25 |",
    "| [文献](" + path + "/original#page=2) | 16 |",
    "| [外部研究](" + path.replace("study", "other") + "/download) | 1 |",
    "| [其他操作](" + path + "/delete) | 2 |",
    "| [错误路径](" + path + "/../download) | 3 |",
    "| [额外参数](" + path + "/download?a=2) | 4 |",
  ].join("\n");
  const view = render(<ResearchMarkdown text={text} task={{research_id: "study"}} />);
  expect(screen.getAllByRole("link").map(link => link.getAttribute("href"))).toEqual([
    path + "/download", path + "/original#page=2",
  ]);
  view.rerender(<ResearchMarkdown text={text} />);
  expect(screen.queryByRole("link")).toBeNull();
});

it("opens the exact saved file in the workbench from its reply, including encoded names", () => {
  const target = {kind: "code" as const, id: "original-run", artifact_name: "数表 1.csv"};
  const prefix = "/api/researches/study/code-runs/original-run/files/";
  const url = "\u200b" + prefix + encodeURIComponent(target.artifact_name);
  const task = {reply_links: { [decodeURIComponent(url)]: target }};
  const text = `[打开原表](${url}) [另一项研究](${url.replace("/study/", "/other/")}) [未登记](${prefix}unknown.csv)`;
  const open = vi.fn();
  const view = render(<ResearchMarkdown text={text} task={task} onOpenDelivery={open} />);
  fireEvent.click(screen.getByRole("button", {name: "打开原表"}));
  expect(screen.getByTitle("在工作台打开原件，可在原件页下载")).toBeTruthy();
  expect(open.mock.calls).toEqual([[target]]);
  expect(screen.getAllByRole("button")).toHaveLength(1);
  expect(screen.queryByRole("link")).toBeNull();
  view.rerender(<ResearchMarkdown text={text} task={{reply_links: {}}} onOpenDelivery={open} />);
  expect(screen.queryByRole("button")).toBeNull();
});

it("downloads only an explicitly bound whole table and still opens ordinary citations", () => {
  const target = {kind: "code" as const, id: "original", artifact_name: "data/语序 1.csv"};
  const file = "/api/researches/study/code-runs/original/files/data/" + encodeURIComponent("语序 1.csv");
  const raw = file + "#download";
  const other = raw.replace("/study/", "/other/");
  const missing = raw.replace("original", "absent");
  const open = vi.fn();
  const key = decodeURIComponent(raw);
  const text = `[原表](E3.file1) [CSV](${raw}) [另一个研究](${other}) [未登记](${missing})`;
  const entry = (selected: boolean) => <ResearchMarkdown
    task={{research_id: "study", reply_links: {
      "E3.file1": target,
      [key]: selected ? {...target, row_indices: [1]} : target,
      [decodeURIComponent(other)]: target,
    }}}
    onOpenDelivery={open} text={text} />;
  const view = render(entry(false));
  const download = screen.getByRole("link", {name:"CSV"});
  expect(download.getAttribute("href")).toBe(raw);
  expect(download.getAttribute("download")).toBe("语序 1.csv");
  expect(screen.getAllByRole("link")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", {name: "原表"}));
  expect(open.mock.calls).toEqual([[target]]);
  view.rerender(entry(true));
  expect(screen.queryByRole("link")).toBeNull();
});

it("warns only at a whole-file download matching the saved study, run and full path", () => {
  const name = "data/table.csv";
  const target = { kind: "code" as const, id: "original", artifact_name: name };
  const raw = "/api/researches/study/code-runs/original/files/" + name + "#download";
  const task = { research_id: "study", reply_links: { [raw]: target, "E3.file1": target } };
  const entry = (research_id: string, id: string, path: string) => (
    <ArtifactRuns.Provider value={[{
      research_id, id, artifacts: [{ name: path, session_link_count: 16 }],
    } as CodeRunSummary]}>
      <ResearchMarkdown task={task} text={`[表格](E3.file1) [下载](${raw})`} onOpenDelivery={vi.fn()} />
    </ArtifactRuns.Provider>
  );
  const view = render(entry("study", "original", name));
  expect(screen.getByRole("note").textContent).toContain("短引用仅在原对话中有效");
  expect(screen.getByRole("link", { name: "下载" }).getAttribute("download")).toBe("table.csv");
  for (const [research, run, path] of [
    ["other", "original", name], ["study", "new", name], ["study", "original", "other/table.csv"],
  ]) {
    view.rerender(entry(research, run, path));
    expect(screen.queryByRole("note")).toBeNull();
  }
});

it("opens a bound passage in the evidence reader and leaves unbound handles inert", () => {
  const pointer = "/data/value/units/71/text";
  const location = {kind: "passage" as const, id: "result:original", pointer};
  const target = {kind: "evidence" as const, id: location.id, location};
  const task = {reply_links: {["E4#" + pointer]: target}};
  const text = `[原文图三](E4#${pointer}) [未知段落](E8#${pointer}) [论文](https://doi.org/10.1126/sciadv.adf7704)`;
  const open = vi.fn();
  render(<ResearchMarkdown text={text} task={task} onOpenDelivery={open} />);
  fireEvent.click(screen.getByRole("button", {name: "原文图三"}));
  expect(screen.getByTitle("查看原始证据")).toBeTruthy();
  expect(open.mock.calls).toEqual([[target]]);
  expect(screen.getAllByRole("button")).toHaveLength(1);
  expect(screen.getAllByRole("link").map(a => a.textContent)).toEqual(["论文"]);
});

it("forwards an authorized or unresolved page reference to the evidence reader unchanged", () => {
  const location = {kind:"passage" as const, id:"result:page", pointer:"/data/value"};
  const target = {kind:"evidence" as const, id:location.id, location};
  const task = {reply_links: {"E1#/data/value":target}};
  const open = vi.fn();
  render(<ResearchMarkdown text="[第十二页表格](E1#/data/value)" task={task} onOpenDelivery={open} />);
  fireEvent.click(screen.getByRole("button",{name:"第十二页表格"}));
  expect(open).toHaveBeenCalledWith(target);
});

it("renders original prose and code without adding a technical inspection drawer", () => {
  const { container } = render(
    <ResearchMarkdown
      text={
        '## 分析结果\n\n**农业**的概率为 42%。\n\n- 保留原样本\n\n|变量|读数|\n|-|-|\n|农业|42%|\n\n```json\n{"result_id":"saved-original","draws":300}\n```'
      }
    />,
  );
  expect(screen.getByRole("heading", { name: "分析结果" })).toBeTruthy();
  expect(container.querySelector("strong")?.textContent).toBe("农业");
  expect(screen.getByRole("listitem").textContent).toBe("保留原样本");
  expect(screen.getByRole("table")).toBeTruthy();
  expect(container.querySelector("details")).toBeNull();
  expect(container.querySelector("pre")?.textContent).toContain('"draws":300');
});
it("allows line breaks before parenthetical table details without changing copied values", () => {
  const { container } = render(
    <ResearchMarkdown text={"|组别|比例|注释|\n|---|---:|---|\n|甲|**83.3%**（5/6）|a (b)|"} />,
  );
  const cells = container.querySelectorAll("td");
  expect(cells[1].textContent).toBe("83.3%（5/6）");
  expect(cells[1].querySelector("strong + wbr")).toBeTruthy();
  expect(cells[1].style.textAlign).toBe("right");
  expect(cells[2].querySelector("wbr")).toBeTruthy();
});

it("does not execute HTML or code, load images, or activate unsafe links", () => {
  const { container } = render(
    <ResearchMarkdown
      text={
        '<script>alert(1)</script>\n\n<img src=x onerror="alert(1)">\n\n[危险](javascript:alert%281%29) [研究来源](https://example.org/paper)\n\n![原图说明](https://example.org/tracker.png)'
      }
    />,
  );
  expect(container.querySelector("script, img")).toBeNull();
  expect(screen.getByText("危险").closest("a")).toBeNull();
  const link = screen.getByRole("link", { name: "研究来源" });
  expect(link.getAttribute("href")).toBe("https://example.org/paper");
  expect(link.getAttribute("rel")).toContain("noopener");
  expect(screen.getByText("原图说明")).toBeTruthy();
});

it("rounds generated prose and table values while preserving literal sources", () => {
  const text = [
    "估计 **+0.123456**；区间 [−0.000012346, 12.34567%]。",
    "| 指标 | 数值 |\n| - | - |\n| 标准差 | 1.234567e-8 |\n| 坐标 | 1,999.99999 |",
    "版本 v1.2.34567，编号 area-0.123456，时间 08:00:01.123456。",
    "[0.123456](https://example.org/0.123456) 与 `0.123456`",
    "> 原文 0.123456",
  ].join("\n\n");
  const { container, rerender } = render(<ResearchMarkdown text={text} />);
  expect(screen.getByText("+0.123")).toBeTruthy();
  expect(container.textContent).toContain("[−1.235e-5, 12.346%]");
  expect(screen.getByRole("cell", { name: "1.235e-8" })).toBeTruthy();
  expect(screen.getByRole("cell", { name: "1,999.99999" })).toBeTruthy();
  expect(container.textContent).toContain(
    "版本 v1.2.34567，编号 area-0.123456，时间 08:00:01.123456。",
  );
  expect(
    screen.getByRole("link", { name: "0.123456" }).getAttribute("href"),
  ).toBe("https://example.org/0.123456");
  expect(container.querySelector("code")?.textContent).toBe("0.123456");
  expect(container.querySelector("blockquote")?.textContent).toContain(
    "原文 0.123456",
  );
  rerender(<MarkdownReading text={text} />);
  expect(screen.getByText("+0.123456")).toBeTruthy();
});

it("opens two cited alternatives on the same original sample without substituting one for the other", () => {
  const source = {kind: "common_sample" as const, id: "sample:source"};
  const former = {...source, scenario_ref: "pairing-scenario:prior"};
  const current = {...source, scenario_ref: "pairing-scenario:current"};
  const open = vi.fn();
  render(<ResearchMarkdown text="[上一问的对应](E2) 和 [本问的对应](E7)"
    task={{reply_links: {E2: former, E7: current}}} onOpenDelivery={open}/>);
  const first = screen.getByRole("button", {name: "上一问的对应"});
  expect(first.title).toBe("查看这份方案的配对变化");
  fireEvent.click(first);
  fireEvent.click(screen.getByRole("button", {name: "本问的对应"}));
  expect(open.mock.calls).toEqual([[former], [current]]);
});

it("opens only issued sample and alternative addresses from this answer", () => {
  const sample = {kind: "common_sample" as const, id: "sample:source"};
  const scenario = {...sample, scenario_ref: "pairing-scenario:saved"};
  const task = {reply_links: {"sample.1":sample, "pairing.2":scenario}};
  const open = vi.fn();
  render(<ResearchMarkdown text={"底本 `sample.1` 和试算 `pairing.2`、`pairing.3`"}
    task={task} onOpenDelivery={open}/>);
  fireEvent.click(screen.getByText("打开原样本"));
  fireEvent.click(screen.getByText("查看改配差异"));
  expect(open.mock.calls).toEqual([[sample], [scenario]]);
  expect(screen.getByText("pairing.3").tagName).toBe("CODE");
});
