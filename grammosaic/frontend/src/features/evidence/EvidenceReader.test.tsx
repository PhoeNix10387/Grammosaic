// @vitest-environment jsdom
import type { ReactNode } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ProgressReport } from "../../shared/api/report";
import { request } from "../../shared/api/client";
import { reportOriginal } from "../report/reportOriginals";
import { EvidenceReader, ScriptRevisionReader, VisitOriginal, type Location } from "./EvidenceReader";

vi.mock("../../shared/Modal", () => ({
  Modal: ({ children, headingContent }: { children: ReactNode; headingContent?: ReactNode }) =>
    <div>{headingContent}<div className="modal-body">{children}</div></div>,
}));
vi.mock(import("../../shared/api/client"), async (original) => ({
  ...await original(), request: vi.fn(),
}));
afterEach(() => {
  cleanup();
  vi.mocked(request).mockReset();
  vi.clearAllMocks();
});

it("opens the exact pair, drops stale differences, and renders the changes as text", async () => {
  const data = {from_name: "a.py", from_generation: 1, name: "a.py", generation: 3};
  const diff = "--- a.py\n+++ a.py\n@@ -1 +1 @@\n-x\n+<img src=x>\n";
  vi.mocked(request).mockResolvedValueOnce({...data, diff})
    .mockResolvedValueOnce({...data, from_generation: 2, diff: ""});
  const view = render(<ScriptRevisionReader research="s" id="new" fromRevision="old" close={vi.fn()} />);
  expect(await screen.findByText("第 1 版 → 第 3 版")).toBeDefined();
  expect(request).toHaveBeenCalledWith("/researches/s/script-revisions/new?from_revision=old", expect.anything());
  expect(view.container.querySelector("code")?.textContent).toBe(diff);
  expect(view.container.querySelector("img")).toBeNull();
  expect(screen.getByText("下载差异文件")).toBeDefined();
  view.rerender(<ScriptRevisionReader research="s" id="new" fromRevision="other" close={vi.fn()} />);
  expect(view.container.querySelector("code")).toBeNull();
  expect(await screen.findByText("两个版本的脚本内容相同。")).toBeDefined();
  expect(screen.queryByText("下载差异文件")).toBeNull();
});

it("reads only a selected script edition and clears it if another edition is unavailable", async () => {
  vi.mocked(request).mockResolvedValueOnce({
    name: "working/test.R", generation: 1, text: "print('<img src=x>')\n",
  }).mockRejectedValueOnce(new Error("该版本已撤回"));
  const view = render(<ScriptRevisionReader research="study" id="first" close={vi.fn()} />);
  expect(await screen.findByText("working/test.R")).toBeDefined();
  expect(screen.getByText("第 1 版")).toBeDefined();
  expect(view.container.querySelector("code")?.textContent).toBe("print('<img src=x>')\n");
  expect(view.container.querySelector("img")).toBeNull();
  expect(request).toHaveBeenCalledWith("/researches/study/script-revisions/first", expect.anything());
  view.rerender(<ScriptRevisionReader research="study" id="second" close={vi.fn()} />);
  expect(screen.queryByText("working/test.R")).toBeNull();
  expect((await screen.findByRole("alert")).textContent).toContain("已撤回");
  expect(view.container.querySelector("code")).toBeNull();
  expect(request).toHaveBeenCalledTimes(2);
});

const mark = {
  kind: "code",
  id: "run",
  artifact_name: "both.view.json",
  selection_ids: ["both-0"],
} as const;
const cell = {
  kind: "common_sample",
  id: "pairs",
  sample_reading: {
    weighting: "equal_language",
    axes: ["parent", "location"],
    cell: ["mother", "island"],
    metric: "row_proportion",
  },
};

function open(target: Location) {
  const visit = vi.fn();
  render(
    <VisitOriginal.Provider value={visit}>
      <EvidenceReader research="study" target={target} close={vi.fn()} />
    </VisitOriginal.Provider>,
  );
  return visit;
}

const observationTarget = { kind: "observation", id: "saved", pointer: "/data/value/observation_evidence" } as const;
const observation = {
  object_key: "catalogue:Ic3", column_id: "dplace:EA074", value: "EA074-1",
  source_notes: { comment: "Inheritance by widows, then daughters", sub_case: "Mountain Belu" },
  source_citations: ["vroklage1952"], location: { ordinal: 200635 },
};

it("keeps original codes and notes together in saved order and retains the full evidence", async () => {
  const value = { object_key: observation.object_key, total: 2, offset: 0,
    observations: [observation, { column_id: "other", object_key: observation.object_key, value: 0 }] };
  vi.mocked(request).mockResolvedValueOnce({ target: observationTarget, original: { value }, title: "原始观察" });
  open(observationTarget);
  const table = await screen.findByRole("table");
  expect(screen.getByText(/catalogue:Ic3.*共 2 条/)).toBeTruthy();
  const [first, second] = screen.getAllByRole("rowheader");
  expect(first.textContent).toContain("EA074-1");
  expect(first.closest("tr")?.textContent).toContain("Mountain Belu");
  expect(first.closest("tr")?.textContent).toContain("vroklage1952");
  expect(second.textContent).toContain("0");
  expect(table.textContent).not.toContain("200635");
  const details = screen.getByText("完整原件").closest("details")!;
  expect(JSON.parse(details.querySelector("pre")!.textContent!)).toEqual(value);
});

it("reads a single cited observation without implying that it is a page", async () => {
  const target = { ...observationTarget, pointer: observationTarget.pointer + "/observations/0" };
  vi.mocked(request).mockResolvedValueOnce({ target, original: { value: observation }, title: "原始观察" });
  open(target);
  expect((await screen.findByRole("table")).textContent).toContain(observation.source_notes.comment);
  expect(screen.getByText(observation.object_key)).toBeTruthy();
});

it("shows matching notes with their objects and positions, without inventing a code", async () => {
  const value = { note_terms: ["inferred"], total: 7, offset: 2,
    matches: [{ column_id: "first", object_key: "case-1", notes: { comment: "inferred from kinship" } }] };
  vi.mocked(request).mockResolvedValueOnce({ target: observationTarget, original: { value }, title: "注释" });
  open(observationTarget);
  expect((await screen.findByRole("table")).textContent).toContain("inferred from kinship");
  expect(screen.getByRole("rowheader").textContent).toContain("case-1");
  expect(screen.getByText(/注释检索.*inferred/).textContent).toContain("第 3 条，共 7 条");
});

it.each([
  [{ note_terms: ["absent"], matches: [], total: 0 }, "未找到匹配的注释"],
  [{ object_key: "a", observations: [], offset: 4, total: 3 }, "此页没有记录"],
] as const)("distinguishes no matches from an empty page", async (value, message) => {
  vi.mocked(request).mockResolvedValueOnce({ target: observationTarget, original: { value }, title: "读件" });
  open(observationTarget);
  expect(await screen.findByText(message)).toBeTruthy();
  expect(screen.queryByRole("table")).toBeNull();
});

it.each([
  ["/data/value/other", observation],
  [observationTarget.pointer, { ...observation, source_notes: { comment: { text: "structured" } } }],
  [observationTarget.pointer, { ...observation, source_citations: { key: "work" } }],
] as const)("keeps unrelated or unfamiliar observation structures readable as saved", async (pointer, value) => {
  const target = { ...observationTarget, pointer };
  vi.mocked(request).mockResolvedValueOnce({ target, original: { value }, title: "读件" });
  open(target);
  expect(JSON.parse((await screen.findByText(/catalogue:Ic3/, { selector: "pre" })).textContent!)).toEqual(value);
  expect(screen.queryByRole("table")).toBeNull();
});

it("keeps each excerpt from a grouped citation attached to its own position", async () => {
  const target = {kind: "passage", id: "selection", pointer: "/data/value"} as const;
  const parts = [0, 1, 2].map(i => ({
    target: {kind: "passage", id: "source", pointer: `/data/value/passages/${i}/@2:8`},
    text: `正文 ${i}`, page: i < 2 ? 36 : 39, start: i + 15, end: i + 15,
  }));
  const selection = {
    title: "选读原文", target, original: {passage_selection: parts}, inputs: [], uses: [],
  };
  vi.mocked(request).mockResolvedValueOnce(selection).mockResolvedValueOnce({
    title: "单条原文", target: parts[1].target, original: {text: "原位置的正文"}, inputs: [], uses: [],
  }).mockResolvedValueOnce(selection);
  const visit = open(target);
  expect(await screen.findByText("正文 1")).toBeDefined();
  expect(screen.getAllByText("第 36 页")).toHaveLength(1);
  expect(screen.getByText("第 39 页")).toBeDefined();
  const link = screen.getByRole("button", {name: "查看第 16 行原文"});
  const body = link.closest<HTMLElement>(".modal-body")!;
  body.scrollTop = 315;
  fireEvent.click(link);
  expect(await screen.findByText("原位置的正文")).toBeDefined();
  expect(screen.getByText(/第 36 页\s+第 16 行/)).toBeDefined();
  expect(request).toHaveBeenLastCalledWith("/researches/study/evidence/trace",
    expect.objectContaining({body: JSON.stringify(parts[1].target)}));
  expect(visit).not.toHaveBeenCalled();
  body.scrollTop = 0;
  fireEvent.click(screen.getByRole("button", {name: /返回上一处/}));
  expect(await screen.findByText("正文 1")).toBeDefined();
  expect(body.scrollTop).toBe(315);
  expect(document.activeElement).toBe(screen.getByRole("button", {name: "查看第 16 行原文"}));
});

it("distinguishes an empty source line from an unreadable original", async () => {
  const target = {kind: "passage", id: "source", pointer: "/data/value/passages/0/@0:2"} as const;
  vi.mocked(request).mockResolvedValueOnce({
    title: "来源读件", target, original: {text: " \n"}, inputs: [], uses: [],
  });
  open(target);
  expect(await screen.findByText("原文此处为空行")).toBeDefined();
});

it("keeps the aggregation reason and opens an exact version of the source with header numbering", async () => {
  const target = {kind: "code", id: "r", artifact_name: "groups.csv", row_indices: [0]} as const;
  const original = {kind: "upload", id: "u", version: "frozen", row_indices: [2]};
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "归并后的结果",
    original: { choices: { rationale: "每行表示一种语言。词形可从原记录核查。" } },
    inputs: [{role: "declared", target: original, label: "records.tsv"}],
  }).mockResolvedValueOnce({
    target: original, title: "records.tsv",
    original: { path: "v1/records.tsv", table: { columns: ["form"], row_indices: [2], rows: [["aux"]] } },
    inputs: [],
  });
  const visit = open({ ...target, row_indices: [0] });
  expect(await screen.findByText(/每行表示一种语言/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: /records.tsv/}));
  expect(await screen.findByText("aux")).toBeTruthy();
  expect(screen.getByText("4")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: /打开上传原件/}));
  expect(visit).toHaveBeenCalledWith(original);
});

it("reads and searches saved web blocks as text without another network request", async () => {
  const target = { kind: "passage", id: "html", pointer: "/data/value/passages" } as const;
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "Grammar", inputs: [],
    original: {
      value: ["Home", "Word order\n", "正文".repeat(130) + " Numeral\n"],
      web_excerpt: { collection: true, first_heading: 1, format: "html", url: "https://source.example", location: {} },
    },
  });
  open(target);
  const search = await screen.findByRole("searchbox", { name: "在已保存的文字中查找" });
  expect(document.querySelector(".web-wording article")?.textContent).toMatch(/^Word order\n\n正文/);
  fireEvent.change(search, { target: { value: "numeral" } });
  expect(document.querySelector(".web-wording mark")?.textContent).toBe("Numeral");
  fireEvent.change(search, { target: { value: "home" } });
  expect(document.querySelector(".web-wording mark")?.textContent).toBe("Home");
  expect(request).toHaveBeenCalledTimes(1);
});

it("identifies an externally acquired original without attributing it to a user upload", async () => {
  const target = { kind: "upload", id: "file", version: "version" } as const;
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "records.csv", inputs: [],
    original: { filename: "records.csv", public_source: { url: "https://source.example/records.csv" } },
  });
  const visit = open(target);
  expect(await screen.findByText("从公开网站导入的文件")).toBeTruthy();
  expect(screen.queryByText("上传原件")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /打开原文件/ }));
  expect(visit).toHaveBeenCalledWith(target);
});

it("keeps the original row and column in view without repeating the table name", async () => {
  const source = { kind: "upload", id: "u", version: "v1", row_indices: [5], column: "form" } as const;
  const target = { kind: "code", id: "t", artifact_name: "summary.csv", row_indices: [0] };
  vi.mocked(request).mockResolvedValueOnce({
    target: source, title: "records.csv", inputs: [],
    original: { filename: "records.csv", table: { columns: ["name", "form"], row_indices: [5], rows: [["word", "aux"]] } },
    uses: [{ role: "declared", target, label: "按语言归并", detail: "summary.csv" }],
  });
  open({ ...source, row_indices: [5] });
  expect((await screen.findByText("aux")).dataset.focus).toBe("true");
  expect(screen.getByRole("columnheader", { name: "form" }).dataset.focus).toBe("true");
  expect(screen.getByText("7")).toBeTruthy();
  expect(screen.getAllByText("records.csv")).toHaveLength(1);
  const usage = screen.getByRole("button", { name: /按语言归并/ }).textContent!;
  expect(usage.match(/summary\.csv/g)).toHaveLength(1);
  expect(usage).toContain("1 行");
});

it("puts a single wide record and its note on one reading axis without dropping extra cells", async () => {
  const target = { kind: "upload", id: "u", row_indices: [100], column: "note" } as const;
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "classes.csv", inputs: [],
    original: { path: "article/classes.csv", table: {
      columns: ["id", "meaning", "class", "source", "note"],
      row_indices: [100], rows: [["A", "kin", "B", "p.1", "exception", "other"]],
    } },
  });
  open({ ...target, row_indices: [100] });
  expect(await screen.findByText("原表第 102 行")).toBeTruthy();
  expect(screen.getByText("article/classes.csv")).toBeTruthy();
  expect(screen.getByRole("rowheader", { name: "note" }).dataset.focus).toBe("true");
  expect(screen.getByText("exception").dataset.focus).toBe("true");
  expect(screen.getByRole("rowheader", { name: "第 6 列" })).toBeTruthy();
  expect(screen.getByText("other")).toBeTruthy();
});

it("compares a few wide records by field in the requested order, including remarks", async () => {
  const target = {kind: "upload", id: "u", row_indices: [101, 100], column: "note"} as const;
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "classes.csv", original: {table: {
      columns: ["id", "language", "class", "domain", "note"], row_indices: [101, 100],
      rows: [["A", "x", "a", "kin", "first"], ["B", "x", "b", "kin", "second", "other"]],
    }},
  });
  open({...target, row_indices: [101, 100]});
  await screen.findByText("first");
  expect(screen.getAllByRole("columnheader").map(el => el.textContent))
    .toEqual(["字段", "原表第 103 行", "原表第 102 行"]);
  expect(screen.getByText("first").dataset.focus).toBe("true");
  expect(screen.getByText("second").dataset.focus).toBe("true");
  expect(screen.getByText("other")).toBeTruthy();
});

it("preserves distinct citation captions and identifies the original page", async () => {
  const target = {kind: "task", id: "answer"} as const;
  const passage = {kind: "passage", id: "result:paper", pointer: "/data/value/units/2/text"};
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "助手答复",
    inputs: [{role: "cited", target: passage, label: "重新分析", detail: "重新分析"}],
  }).mockResolvedValueOnce({
    target: passage, title: "来源读件",
    original: {
      source: {title: "An original study", year: 2023},
      reading: {location: {page: 8}}, content: {text: "Original wording."},
    },
  });
  open(target);
  fireEvent.click(await screen.findByRole("button", {name: /重新分析/}));
  expect(await screen.findByRole("heading", {name: "An original study"})).toBeTruthy();
  expect(screen.getByText(/2023\s+第 8 页/)).toBeTruthy();
  expect(screen.getByText("Original wording.")).toBeTruthy();
});

it("preserves the cited mark when navigating through the same answer twice", async () => {
  const task = { kind: "task", id: "answer" } as const;
  const answer = {
    target: task,
    title: "助手答复",
    inputs: [
      { role: "cited", label: "依据", target: mark },
      {
        role: "available",
        label: "另一份资料",
        target: { kind: "input", id: "run", artifact_name: "other.csv" },
      },
    ],
  };
  const chart = {
    target: mark,
    title: "地区图",
    original: { marks: ["母系组"] },
  };
  vi.mocked(request)
    .mockResolvedValueOnce(answer)
    .mockResolvedValueOnce(chart)
    .mockResolvedValueOnce(answer)
    .mockResolvedValueOnce(chart);
  const visit = open(task);
  const clickMark = async () =>
    fireEvent.click(await screen.findByRole("button", { name: /图中选区/ }));
  await clickMark();
  await screen.findByRole("heading", { name: "母系组" });
  fireEvent.click(screen.getByRole("button", { name: /返回上一处/ }));
  await clickMark();
  fireEvent.click(await screen.findByRole("button", { name: /打开原件/ }));
  expect(visit).toHaveBeenCalledWith(mark);
  const [path, opts] = vi.mocked(request).mock.calls.at(-1)!;
  expect(path).toBe("/researches/study/evidence/trace");
  expect(JSON.parse(String(opts?.body))).toEqual(mark);
});

it("keeps the weighting and denominators from the report to the sample", async () => {
  const el = document.createElement("a");
  el.dataset.workbenchObject = JSON.stringify(cell);
  const original = reportOriginal({ html: el.outerHTML } as ProgressReport, 0);
  expect(original).toEqual(cell);
  if (original.kind !== "common_sample") throw new Error();
  vi.mocked(request).mockResolvedValueOnce({
    title: "语言与社会",
    target: cell,
    original: {
      weighting: "equal_language",
      count: 110,
      total_weight: 93,
      cell_labels: ["母系", "岛屿"],
      selected_cell: {
        members: 27,
        weight: 24.5,
        row_total: 28,
        row_proportion: 0.875,
        column_total: 49,
        column_proportion: 0.5,
      },
    },
  });
  const visit = open(original);
  const node = await screen.findByLabelText("所选单元格");
  expect(node.querySelector('[data-focus="true"]')?.textContent).toContain(
    "24.5 / 28",
  );
  expect(node.textContent).toContain("24.5 / 49");
  fireEvent.click(screen.getByRole("button", { name: /查看样本/ }));
  expect(visit).toHaveBeenCalledWith(cell);
});

it("retains the exact saved result reading instead of replacing it with the entire fit", () => {
  const target = {
kind:"code",id:"fit",artifact_name:"fit.science.json",pointer:"/items/0",
  };
  const link = document.createElement("a");
  link.dataset.workbenchObject = JSON.stringify(target);
  expect(reportOriginal({ html: link.outerHTML } as ProgressReport, 0)).toEqual(
    { kind: "evidence", target },
  );
});

it("shows a selected member at its original position on the full sample", async () => {
  const target: Location = {
    kind: "common_sample",
    id: "pairs",
    sample_reading: {
      weighting: "equal_language",
      member_index: 43,
      metric: "weight",
    },
  };
  vi.mocked(request).mockResolvedValueOnce({
    target,
    title: "共同样本",
    original: {
      weighting: "equal_language",
      count: 110,
      total_weight: 93,
      language_count: 93,
      members: [
        { language_name: "Marshallese", society_name: "Jaluit", weight: 0.5 },
      ],
    },
  });
  const visit = open(target);
  const member = await screen.findByLabelText("所选成员");
  expect(member.textContent).toContain("第 44 条");
  expect(member.textContent).toContain("Marshallese × Jaluit");
  fireEvent.click(screen.getByRole("button", { name: /查看样本/ }));
  expect(visit).toHaveBeenCalledWith(target);
});

it("keeps the return to the cited edition reachable inside the evidence dialog", async () => {
  const back = vi.fn();
  const close = vi.fn();
  const target = {kind:"record", id:"correction"} as const;
  vi.mocked(request).mockResolvedValueOnce({ target, title: "组内比较", original: {text: "七组资料"} });
  render(<EvidenceReader research="study" target={target} close={close} returnToReport={back} />);
  await screen.findByText("七组资料");
  fireEvent.click(screen.getByRole("button", {name:"返回报告"}));
  expect(back).toHaveBeenCalledOnce();
  expect(close).not.toHaveBeenCalled();
});
