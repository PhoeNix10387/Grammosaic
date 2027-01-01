// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import type { ProgressReport } from "../../shared/api/report";
import { request } from "../../shared/api/client";
import { reportOriginal } from "../report/reportOriginals";
import { EvidenceReader, ScriptRevisionReader, VisitOriginal, type Location } from "./EvidenceReader";

beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
});
vi.mock(import("../../shared/api/client"), async (original) => ({
  ...await original(), request: vi.fn(),
}));
afterEach(() => {
  cleanup();
  vi.mocked(request).mockReset();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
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

it("reads the exact script output on request, keeping the original run in the trail", async () => {
  const target = { kind: "code", id: "computed" } as const;
  const output = { ...target, pointer: "/stdout" };
  const body = "language 7, dialect 1\n<script>no</script>";
  vi.mocked(request).mockImplementation(async (path, options) => {
    if (!path.endsWith("/evidence/trace")) return [];
    const selected = JSON.parse(String(options?.body));
    return { target: selected, title: "计数", original: selected.pointer
      ? { text: body } : { has_stdout: true } };
  });
  open(target);
  const button = await screen.findByRole("button", { name: "查看脚本输出" });
  const reads = () => vi.mocked(request).mock.calls.filter(([path]) => path.endsWith("/evidence/trace"))
    .map(([, options]) => JSON.parse(String(options?.body)));
  expect(reads()).toEqual([target]);
  fireEvent.click(button);
  expect((await screen.findByText(/language 7/)).textContent).toBe(body);
  expect(document.querySelector("script")).toBeNull();
  expect(reads()).toEqual([target, output]);
  expect(screen.queryByRole("button", { name: "查看脚本输出" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /返回上一处/ }));
  expect(await screen.findByRole("button", { name: "查看脚本输出" })).toBeTruthy();
});

it("renders a saved measurement span with its chapter and exact Markdown location", async () => {
  const target = {
    kind: "measurement", id: "saved", pointer: "/data/items/1/source_details/section/text/@3:15",
  } as const;
  const text = "**marked**\r\n";
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "WALS 98A", excerpt: { label: "WALS 98A" },
    publication: {
      chapter: { id: "98", title: "Case marking", authors: "Bernard Comrie" },
      year: 2013, section: "2. Map 98A",
    },
    original: { text, source_span: {
      variable: "WALS 98A", field: "section", start: 3, end: 15,
      citation: "Saved citation", version: "old-edition",
    } },
  });
  open(target);
  expect(await screen.findByRole("heading", { name: "Case marking" })).toBeDefined();
  expect(screen.getByText(/第 98 章.*Bernard Comrie.*2013.*Map 98A/)).toBeDefined();
  expect(screen.getByText(/WALS 98A.*第 4–15 个字符/)).toBeDefined();
  expect(screen.getByText("marked", { selector: "strong" })).toBeDefined();
  expect(screen.getByText("Saved citation")).toBeDefined();
  const raw = screen.getByText("原始文本与定位").closest("details")!;
  expect(raw.open).toBe(false);
  expect(raw.querySelector("pre")?.textContent).toBe(text);
  expect(raw.querySelector("code")?.textContent).toBe(target.pointer);
  expect(raw.textContent).toContain("old-edition");
  expect(request).toHaveBeenCalledTimes(1);
});

// Saved variables.read and data.connections selections. A single item is a
// distinct citation from all the features on the same object.
const gb196 = "Is there a male/female distinction in 2nd person independent pronouns?";
const japanese = { object_id: "grambank:nucl1643", name: "Japanese" };
const pronouns = {
  measurement_id: "grambank:GB196", name: gb196, object_id: japanese.object_id, usable: true,
  observations: [{
    observation_id: "GB196-nucl1643", raw_value: "1", raw_code: "GB196-1", value: "GB196-1",
    physical_state: "present", semantic: "substantive", semantic_reason: "Meaning stated by source category",
    source_location: { table: "observations", ordinal: 287578, path: ["value_raw"] },
    raw_record: {
      observation_id: "GB196-nucl1643", language_id: "nucl1643", variable_id: "GB196",
      value_raw: "1", code_id: "GB196-1", comment: "", _source_row: 287578,
      source: "g_Hinds_Japanese[239, 257]", source_comment: "Hinds (1986:239, 257)", coders: "NH",
    },
  }],
};

function checkOriginal(value: unknown) {
  const details = screen.getByText("完整原件").closest("details")!;
  expect(details.open).toBe(false);
  expect(JSON.parse(details.querySelector("pre")!.textContent!)).toEqual(value);
  expect(document.querySelectorAll("pre")).toHaveLength(1);
}

it("opens the cited definition with its own coding, missing markers and original Markdown", async () => {
  const target = {kind: "measurement", id: "saved", pointer: "/data/items/2"} as const;
  const value = {
    measurement: { id: "grambank:GB196", sha256: "saved-edition" },
    definition: {
      id: "grambank:GB196", name: gb196, object_kind: "language", observation_unit: "language",
      definition: [
        "## Is there a masculine/feminine distinction in phonologically independent second person pronouns?",
        "## Procedure", "1. If the language has second person independent pronouns that do not contrast in gender, code 0.",
        "**Standard Arabic**", "| Gender | Singular |\r\n| ---- | ---- |\r\n| masculine | 'anta |",
        "[Gender distinctions in independent personal pronouns](https://wals.info/feature/44A)",
      ].join("\r\n\r\n"),
      value_domain: { categories: [
        {code: "GB196-0", label: "0", description: "absent"},
        {code: "GB196-1", label: "1", description: "present"},
      ], missing_markers: ["?"] },
    },
    interpretations: [{author:"deterministic-source-reader", statement:"Shared reading of source category declarations"}],
  };
  vi.mocked(request).mockResolvedValueOnce({target, title: "测量定义", original: { value }});
  open(target);
  expect(await screen.findByRole("heading", { name: gb196 })).toBeDefined();
  expect(screen.getByText(/Grambank GB196.*变量定义/)).toBeTruthy();
  const section = screen.getByRole("region", { name: "变量原始定义" });
  const codebook = within(section).getByRole("table", { name: "来源编码" });
  expect(within(codebook).getByText("GB196-1").closest("tr")?.textContent).toContain("present");
  expect(within(section).getByText("缺失标记").parentElement?.textContent).toContain("?");
  expect(within(section).getByRole("heading", { name: /masculine\/feminine/ })).toBeTruthy();
  expect(within(section).getByRole("listitem").textContent).toContain("code 0");
  expect(within(section).getByRole("cell", {name: "'anta"})).toBeTruthy();
  expect(within(section).getByRole("link").getAttribute("href")).toBe("https://wals.info/feature/44A");
  expect(section.textContent).not.toContain("deterministic-source-reader");
  checkOriginal(value);
  expect(request).toHaveBeenCalledTimes(1);
});

it("reads a versioned WALS codebook when the source has no separate definition text", async () => {
  const target = { kind: "measurement", id: "wals:44A", version: "saved" } as const;
  const value = {
    id: target.id, name: "Gender Distinctions in Independent Personal Pronouns", definition: null,
    value_domain: { missing_markers: ["?", ""], categories: [
      {code:"44A-2", label:"3rd person only, but also non-singular",
        description:"Gender distinctions in 3rd person only, but in both singular and non-singular"},
    ] },
  };
  vi.mocked(request).mockResolvedValueOnce({target, title: value.name, original: { value }});
  open(target);
  expect(await screen.findByRole("heading", {name: value.name})).toBeTruthy();
  expect(screen.getByText("44A-2").closest("tr")?.textContent).toContain("both singular and non-singular");
  expect(screen.getByText("?、空白")).toBeTruthy();
  expect(screen.getByText("版本与读数")).toBeTruthy();
});

it("keeps a citation of the value domain limited to the saved codes", async () => {
  const target = {kind: "measurement", id: "saved", pointer: "/data/items/2/definition/value_domain"} as const;
  const value = {categories: [{code: "GB196-0", label: "0", description: "absent"}], missing_markers: ["?"]};
  vi.mocked(request).mockResolvedValueOnce({target, title:"测量定义", original:{value}});
  open(target);
  expect((await screen.findByRole("table", {name:"来源编码"})).textContent).toContain("GB196-0");
  expect(screen.getByText("缺失标记")).toBeTruthy();
  expect(screen.queryByText(gb196)).toBeNull();
  checkOriginal(value);
  expect(request).toHaveBeenCalledTimes(1);
});

it.each(["/data/value/items", "/data/value/items/1"])("keeps original readings and citations visible at %s", async pointer => {
  const target = {kind:"observation", id:"saved", pointer} as const;
  const other = { measurement_id: "grambank:GB030", name: "Third person",
    object_id: japanese.object_id, observations: [], usable: false };
  const value = pointer.endsWith("/1") ? pronouns : [other, pronouns];
  vi.mocked(request).mockResolvedValueOnce({target, title:"原始读件", original: {value, source_object: japanese}});
  open(target);
  expect(await screen.findByRole("heading", {name:"Japanese"})).toBeTruthy();
  expect(screen.getByText(/grambank:nucl1643.*原始记录/)).toBeTruthy();
  const selected = screen.getByRole("heading", {name: /Grambank GB196/}).closest("section")!;
  expect(selected.textContent).toContain(gb196);
  expect(within(selected).getByText("原值").parentElement?.textContent).toContain("1");
  for (const text of ["GB196-1", "Hinds (1986:239, 257)", "g_Hinds_Japanese[239, 257]", "NH", "第 287578 条"])
    expect(within(selected).getByText(text)).toBeTruthy();
  expect(within(selected).getByText("原表注释").parentElement?.textContent).toContain("空白");
  expect(selected.textContent).not.toContain("Meaning stated");
  expect(!!screen.queryByText(/没有原始记录/)).toBe(Array.isArray(value));
  checkOriginal(value);
  expect(request).toHaveBeenCalledTimes(1);
});

it("distinguishes an unknown answer, a zero and no source row without borrowing a mismatched name", async () => {
  const target = { kind: "observation", id: "saved", pointer: "/data/value/items" } as const;
  const value = [
    { ...pronouns, usable: false, observations: [{ raw_value: "?", raw_code: "", physical_state: "null", semantic: "unknown" }] },
    { ...pronouns, measurement_id: "grambank:GB030", observations: [{ raw_value: 0, raw_code: "GB030-0" }] },
    { ...pronouns, measurement_id: "grambank:GB197", usable: false, observations: [] },
  ];
  vi.mocked(request).mockResolvedValueOnce({target, title: "原始读件", original: {
    value, source_object: {object_id:"wals:jpn", name:"Japanese"},
  }});
  open(target);
  expect(await screen.findByRole("heading", {name: japanese.object_id})).toBeTruthy();
  expect(screen.queryByText("Japanese")).toBeNull();
  expect(screen.getByText("未知").closest("section")?.textContent).toContain("?");
  expect(screen.getByText("空白").parentElement?.textContent).toContain("原码");
  expect(screen.getByText("0").closest("section")?.textContent).toContain("GB030-0");
  expect(screen.getByText(/没有原始记录/).closest("section")?.textContent).toContain("GB197");
  checkOriginal(value);
});

it("keeps every D-PLACE observation with its own period and notes, in the saved order", async () => {
  const target = {kind:"observation", id:"saved", pointer:"/data/value"} as const;
  const value = {kind: "object_features", items: [{
    object_id:"dplace:dplace-dataset-binford:B377", measurement_id:"dplace:B010", name:"B010", usable:false,
    observations:["8.9", "18.5", "7.8"].map((raw_value, i) => ({
      raw_value, raw_code: null, raw_record: {
        year: ["1898-1909", "1934-1950", "1951-1959"][i], comment: "Note " + (i + 1),
      },
    })),
  }]};
  vi.mocked(request).mockResolvedValueOnce({target, title:"原始读件", original:{ value }});
  open(target);
  expect(await screen.findByText("共 3 条原始记录")).toBeTruthy();
  expect(screen.getAllByText("原值").map(dt => dt.nextElementSibling?.textContent)).toEqual(["8.9", "18.5", "7.8"]);
  const second = screen.getByText("18.5").closest("dl")!.parentElement!;
  expect(second.textContent).toContain("1934-1950");
  expect(second.textContent).toContain("Note 2");
  expect(second.textContent).not.toContain("Note 3");
  checkOriginal(value);
});

const periodTarget = {kind: "observation", id: "saved", pointer: "/data/value/items/1/observations/1"} as const;
const household = {
  object_id: "dplace:dplace-dataset-binford:B332", name: "Northern Saulteaux",
  measurement_id: "dplace:B015", measurement_name: "Household size",
};
const period = {
  observation_id: "binford-5060", raw_value: "6.82", raw_code: "", source_location: {ordinal: 5060},
  raw_record: {society_id: "B332", variable_id: "B015", year: "1870", sub_case: "Welfare House",
    comment: "Two nuclear families", source: "bishop1969[52]"},
};

it("reads the cited period with its saved names and keeps the original limited to that observation", async () => {
  vi.mocked(request).mockResolvedValueOnce({
    target: periodTarget, title: "原始读件", original: {value: period, source_object: household},
  });
  open(periodTarget);
  expect(await screen.findByRole("heading", {name: household.name})).toBeTruthy();
  const section = screen.getByRole("heading", {name: /D-PLACE B015.*Household size/}).closest("section")!;
  for (const [label, text] of [
    ["原值", "6.82"], ["原码", "空白"], ["记录时期", "1870"], ["原表", "第 5060 条"],
    ["涉及对象", "Welfare House"], ["原表注释", "Two nuclear families"], ["出处", "bishop1969[52]"],
  ]) expect(within(section).getByText(label).nextElementSibling?.textContent).toBe(text);
  checkOriginal(period);
  expect(request).toHaveBeenCalledTimes(1);
});

it.each([
  [period, {...household, object_id: "dplace:dplace-dataset-binford:B333"}],
  [period, {...household, measurement_id: "dplace:B019"}],
  [{...period, raw_record: "invalid"}, household],
])("keeps a malformed or mismatched selected observation in the general reader", async (value, source_object) => {
  vi.mocked(request).mockResolvedValueOnce({target: periodTarget, title: "原始读件", original: {value, source_object}});
  open(periodTarget);
  await screen.findByRole("heading", {name: "原始读件"});
  expect(JSON.parse(document.querySelector(".evidence-sheet > pre")!.textContent!)).toEqual(value);
  expect(screen.queryByText(household.name)).toBeNull();
});

it.each([
  ["observation", "/data/value/unrelated", [pronouns]],
  ["observation", "/data/value/items", [pronouns, {...pronouns, object_id: "grambank:abip1241"}]],
  ["observation", "/data/value/items", [{...pronouns, observations: [{raw_value:"?", semantic: {kind:"other"}}]}]],
  ["measurement", "/data/items/2", {
    measurement: {id:"grambank:GB030"}, definition: {id:"grambank:GB196", name:gb196, value_domain:{categories:[]}},
  }],
  ["measurement", "/data/items/2", {
    definition: {id:"grambank:GB196", name:gb196, value_domain:{categories:[{code:"x", label:{text:"other"}}]}},
  }],
] as const)("keeps unrelated and incompatible %s selections at %s in the general reader", async (kind, pointer, value) => {
  const target = {kind, pointer, id:"saved"};
  vi.mocked(request).mockResolvedValueOnce({target, title:"原始读件", original:{value, source_object:japanese}});
  open(target);
  await screen.findByRole("heading", {name:"原始读件"});
  const raw = document.querySelector(".evidence-sheet > pre");
  expect(JSON.parse(raw!.textContent!)).toEqual(value);
  expect(screen.queryByText("Japanese")).toBeNull();
});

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

const savedText = {
  file: { id: "f", filename: "notes.txt", sha256: "saved" },
  source: { upload_id: "f", sha256: "saved", download_url: "https://example.org/other" },
  format: "text", offset: 0, text: "校订记录\n  <img src=x>  原样保留", total_rows: 2, next_offset: null,
};

it("opens a saved text receipt as literal lines and keeps the report return action", async () => {
  const target = { kind: "passage", id: "receipt", pointer: "/data" } as const;
  const back = vi.fn();
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "notes.txt", excerpt: { label: "notes.txt" }, original: { value: { value: savedText } },
  });
  render(<EvidenceReader research="study" target={target} close={vi.fn()} returnToReport={back} />);
  expect((await screen.findByText(/^校订记录/)).textContent).toBe(savedText.text);
  expect(document.querySelector(".evidence-sheet img")).toBeNull();
  expect(screen.queryByText(/仅显示/)).toBeNull();
  const details = screen.getByText("原始读件").closest("details")!;
  expect(details.open).toBe(false);
  expect(JSON.parse(details.querySelector("pre")!.textContent!)).toEqual({ value: savedText });
  expect(screen.getByRole("link", {name: "下载完整原件"}).getAttribute("href"))
    .toBe("/api/researches/study/files/f/download");
  fireEvent.click(screen.getByRole("button", {name: "返回报告"}));
  expect(back).toHaveBeenCalledOnce();
  expect(request).toHaveBeenCalledOnce();
});

it.each([
  [0, 2, "第 1–2 行"],
  [8, null, "第 9–10 行"],
])("marks a partial text reading at offset %i, including the last page", async (offset, next_offset, lines) => {
  const target = { kind: "passage", id: "receipt", pointer: "/data/value" } as const;
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "notes.txt", excerpt: { label: "notes.txt" },
    original: { value: { ...savedText, offset, next_offset, text: "正文\n", total_rows: 10 } },
  });
  open(target);
  expect((await screen.findByText("正文")).textContent).toBe("正文\n");
  expect(screen.getByText(/仅显示/).textContent).toContain(lines + "，共 10 行");
  expect(screen.getByRole("link", {name: "下载完整原件"})).toBeTruthy();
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

it("opens the cited page and region from a report without treating the old request as a grant", async () => {
  const target = { kind: "passage", id: "result:table", pointer: "/data/value" } as const;
  const source = { kind: "library", id: "volume", release: "2026" };
  const image = { source, version: "v3", title: "A grammar", page: 12, total_pages: 120,
    region: [0, .2, .7, .6], permission_required: true };
  const tag = document.createElement("span");
  tag.dataset.workbenchObject = JSON.stringify(target);
  const original = reportOriginal({ html: tag.outerHTML } as ProgressReport, 0);
  expect(original).toEqual({ kind: "evidence", target });
  if (original.kind !== "evidence") throw new Error("Missing evidence target");
  vi.mocked(request).mockResolvedValueOnce({
    title: "表格所在页", target, original: { page_image: image, value: { internal: "tool receipt" } },
  }).mockResolvedValueOnce({ ...image, scope: "none", revision: 3, regions: [] })
    .mockReturnValueOnce(new Promise(() => {}));
  open(original.target);
  const button = await screen.findByRole("button", { name: "查看原页" });
  expect(screen.getByText(/文件第 12 页/)).toBeTruthy();
  expect(screen.getByText(/当时尚未获准/)).toBeTruthy();
  expect(screen.queryByText(/tool receipt/)).toBeNull();
  expect(request).toHaveBeenCalledTimes(1);
  fireEvent.click(button);
  await screen.findByText("未允许助手查看图像");
  expect(vi.mocked(request).mock.calls.slice(1).map(([url, init]) => [url, JSON.parse(String(init?.body))]))
    .toEqual([
      ["/researches/study/page-images/inspect", { source }],
      ["/researches/study/page-images/preview", { source, version: "v3", page: 12 }],
    ]);
  expect(screen.getByRole("button", {name:"取消选区"})).toBeTruthy();
});

it("keeps the cited PDF wording beside its physical page without granting image access", async () => {
  const target = {kind: "passage", id: "result:paper", pointer: "/data/value/text/@5:14"} as const;
  const source = {kind: "upload", id: "the-cited-copy"};
  const image = {source, version: "a".repeat(64), title: "paper.pdf", page: 4, total_pages: 10};
  vi.mocked(request).mockResolvedValueOnce({
    target, title: image.title, excerpt: {label: image.title},
    original: {text: "selection", page_image: image},
  }).mockResolvedValueOnce({...image, scope: "none", revision: 0, regions: []})
    .mockReturnValueOnce(new Promise(() => {}));
  open(target);
  expect(await screen.findByText("selection")).toBeDefined();
  expect(screen.getByText(/文件第 4 页/)).toBeDefined();
  expect(screen.getAllByText("paper.pdf")).toHaveLength(1);
  expect(request).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", {name: "查看原页"}));
  await screen.findByText("未允许助手查看图像");
  expect(vi.mocked(request).mock.calls.slice(1).map(([url, init]) => [url, JSON.parse(String(init?.body))]))
    .toEqual([
      ["/researches/study/page-images/inspect", {source}],
      ["/researches/study/page-images/preview", {source, version: image.version, page: 4}],
    ]);
});

it("keeps a note's page evidence in its reading trail when that original has changed", async () => {
  const note = {kind:"knowledge", id:"note"} as const;
  const target = {kind:"passage", id:"result:diagram", pointer:"/data/value"} as const;
  const source = {kind:"upload", id:"file"};
  vi.mocked(request).mockImplementation(async (url, init) => {
    if (url.endsWith("/inspect")) return {source, version:"new"};
    if (!url.endsWith("/trace")) return [];
    if (JSON.parse(String(init?.body)).kind === "knowledge")
      return {title:"初读", target:note, original:{reading:{
        collection:"study",kind:"annotation",id:"note",revision:1,statement:"核对栏目",
        sources:[{label:"原书图页",target,address:{type:"upload"}}],
      }}};
    return {title:"原书图页",target,original:{page_image:{source,version:"old", title:"原书",page:8,total_pages:32}}};
  });
  open(note);
  fireEvent.click(await screen.findByText("记录与出处"));
  fireEvent.click(screen.getByRole("button", {name:"查看原件"}));
  fireEvent.click(await screen.findByRole("button", {name:"查看原页"}));
  expect(await screen.findByText(/版本与引用时不同/)).toBeTruthy();
  expect(vi.mocked(request).mock.calls.some(([url])=>url.endsWith("/preview"))).toBe(false);
  expect(screen.getByText(/返回上一处/)).toBeTruthy();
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

it("does not infer a user upload from a file relation and identifies an imported table on opening", async () => {
  const target = {kind: "code", id: "run", artifact_name: "entries.csv"} as const;
  const source = {kind: "upload", id: "f", version: "saved", row_indices: [20]};
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "entries.csv", inputs: [
      {role: "declared", label: "apics_codes.csv", detail: "entries.csv", target: source},
    ],
  }).mockResolvedValueOnce({
    target: source, title: "apics_codes.csv", original: {
      public_source: {url: "https://source.example/codes.csv"},
      table: {columns: ["code"], row_indices: [20], rows: [["14-1"]]},
    },
  });
  const visit = open(target);
  const file = await screen.findByRole("button", {name: /apics_codes.csv/});
  expect(file.textContent).not.toContain("上传");
  fireEvent.click(file);
  expect(await screen.findByText(/从公开网站导入的文件.*原表选区/)).toBeTruthy();
  expect(screen.getByRole("rowheader").textContent).toBe("22");
  expect(screen.getByRole("link", {name: "下载完整原表"}).getAttribute("href"))
    .toBe("/api/researches/study/files/f/download");
  fireEvent.click(screen.getByRole("button", {name: /打开原文件/}));
  expect(visit).toHaveBeenCalledWith(source);
});

it("reads and copies all ten thousand indices without filling a single-record reader", async () => {
  const indices = "[" + Array.from({length: 10000}, (_, i) => i).join(", ") + "]";
  const writeText = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal("navigator", {clipboard: {writeText}});
  const target = {kind: "code" as const, id: "run", artifact_name: "scenarios.csv", row_indices: [3]};
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "scenarios.csv", original: {table: {
      columns: ["scope", "rounds", "group_rows", "round_rows", "rate"], row_indices: [3],
      rows: [["保留 11 组", "10000", "[0,2,3,5,7,9,10,11,14,15,16]", indices, "63.01"]],
    }},
  });
  open(target);
  const table = await screen.findByRole("table");
  expect(table.textContent!.length).toBeLessThan(400);
  expect(table.textContent).toContain("[0,2,3,5,7,9,10,11,14,15,16]");
  expect(table.textContent).toContain("63.01");
  expect(screen.queryByRole("textbox")).toBeNull();
  fireEvent.click(screen.getByRole("button", {name: /10,000 项.*round_rows.*数据第 4 行/}));
  expect(screen.getByText("共 10,000 项，连续整数 0 至 9999")).toBeTruthy();
  expect((screen.getByRole("textbox", {name: "完整原值"}) as HTMLTextAreaElement).value).toBe(indices);
  fireEvent.click(screen.getByRole("button", {name: "复制完整原值"}));
  expect(await screen.findByText("已复制完整原值")).toBeTruthy();
  expect(writeText).toHaveBeenCalledWith(indices);
});

it("keeps long notes as plain text and selects their exact value if clipboard access fails", async () => {
  const note = "  [a, b, c]\n" + "ɲá <i>ə</i> ".repeat(800) + "\n  ";
  vi.stubGlobal("navigator", {clipboard: {writeText: vi.fn().mockRejectedValue(new Error("denied"))}});
  const target = {kind: "upload" as const, id: "u", version: "saved", row_indices: [77]};
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "notes.tsv", original: {table: {columns: ["备注"], row_indices: [77], rows: [[note]]}},
  });
  open(target);
  fireEvent.click(await screen.findByRole("button", {name: /查看完整原值.*备注.*原表第 79 行/}));
  fireEvent.click(screen.getByRole("button", {name: "复制完整原值"}));
  expect(await screen.findByText(/已选中完整原值/)).toBeTruthy();
  const field = screen.getByRole("textbox") as HTMLTextAreaElement;
  expect(field.readOnly).toBe(true);
  expect(field.value.slice(field.selectionStart, field.selectionEnd)).toBe(note);
});

it("pages a large upstream selection in cited order while preserving original coordinates, full download and target", async () => {
  const target = {kind: "code" as const, id: "r", artifact_name: "scenarios.csv", row_indices: [3]};
  const indices = Array.from({length: 10000}, (_, i) => 20000 - i * 2);
  const original = {kind: "code", id: "upstream", artifact_name: "tables/paired rounds.csv",
    row_indices: indices, column: "round"};
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "scenarios.csv", inputs: [{role: "declared", label: "outputs/paired_rounds.csv", target: original}],
  }).mockResolvedValueOnce({
    target: original, title: "paired rounds.csv", original: {table: {
      columns: ["round", "net"], row_indices: indices, rows: indices.map(i => ["round-" + i, "0"]),
    }},
  });
  const visit = open(target);
  fireEvent.click(await screen.findByRole("button", {name: /outputs\/paired_rounds.csv/}));
  const table = await screen.findByRole("table");
  expect(table.querySelectorAll("tbody tr")).toHaveLength(100);
  expect(screen.getByText("round-20000").closest("tr")?.querySelector("th")?.textContent).toBe("20001");
  const grid = table.parentElement!;
  grid.scrollTop = 500;
  fireEvent.click(screen.getByText("下一页"));
  expect(grid.scrollTop).toBe(0);
  expect(screen.getByText("round-19800").dataset.focus).toBe("true");
  expect(screen.queryByText("round-20000")).toBeNull();
  const page = screen.getByLabelText("原表选区页码");
  fireEvent.change(page, {target: {value: "100"}});
  fireEvent.blur(page);
  expect(screen.getByText("选区第 9901–10000 条，共 10000 条")).toBeTruthy();
  expect(screen.getByText("round-2").closest("tr")?.querySelector("th")?.textContent).toBe("3");
  const download = screen.getByRole("link", {name: "下载完整原表"});
  expect(download.getAttribute("href")).toBe("/api/researches/study/code-runs/upstream/files/tables/paired%20rounds.csv");
  expect(request).toHaveBeenCalledTimes(2);
  expect(JSON.parse(String(vi.mocked(request).mock.calls[1][1]?.body))).toEqual(original);
  fireEvent.click(screen.getByRole("button", {name: /打开原件/}));
  expect(visit).toHaveBeenCalledWith(original);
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

it("names observations and empty query scopes before opening only the chosen reading", async () => {
  const task = { kind: "task", id: "answer" } as const;
  const inputs = [
    ["wals", "Kambera　WALS 90A", "/data/value/observation"],
    ["grambank", "Kambera　Grambank GB328", "/data/value/items/0/observations/0"],
    ["scope", "WALS　Glottocode agut1237　未找到对应条目", "/data/value/items"],
  ].map(([id, detail, pointer]) => ({
    role: "cited", label: "助手答复", detail, target: { kind: "observation", id, pointer },
  }));
  vi.mocked(request).mockResolvedValueOnce({ target: task, title: "助手答复", inputs })
    .mockResolvedValueOnce({
      target: inputs[2].target, title: "查询范围",
      original: { query_scope: true, text: "这次查询无法判断该现象是否存在。" },
    });
  open(task);
  const scope = await screen.findByRole("button", { name: /Glottocode agut1237.*未找到对应条目/ });
  expect(screen.getByRole("button", { name: /Kambera.*WALS 90A/ })).toBeTruthy();
  expect(screen.getByRole("button", { name: /Kambera.*Grambank GB328/ })).toBeTruthy();
  expect(request).toHaveBeenCalledTimes(1);
  fireEvent.click(scope);
  await screen.findByRole("heading", { name: "查询范围" });
  expect(JSON.parse(String(vi.mocked(request).mock.calls[1][1]?.body))).toEqual(inputs[2].target);
});

it("shows every question and role on both sides of a judgment's evidence", async () => {
  const record = { kind: "record", id: "finding" } as const;
  const source = { kind: "code" as const, id: "run", artifact_name: "counts.csv", row_indices: [8] };
  const positions = [
    { question_id: "q1", label: "频数是否一致？四格相同", role: "support", detail: "逐格复核相等" },
    { question_id: "q1", label: "频数是否一致？四格相同", role: "limit", detail: "仅含可分类条目" },
    { question_id: "q2", label: "名单是否相同？沿用名单", role: "challenge", detail: "存在新增条目" },
  ];
  vi.mocked(request).mockResolvedValueOnce({
    target: record, title: "研究判断", inputs: positions.map(item => ({ ...item, target: source })),
  }).mockResolvedValueOnce({
    target: source, title: "counts.csv", uses: positions.map(item => ({ ...item, target: record })),
  });
  open(record);
  for (const heading of ["这项内容依据什么", "在哪里用到"]) {
    const section = (await screen.findByRole("heading", { name: heading })).closest("section")!;
    const links = within(section).getAllByRole("button");
    expect(links).toHaveLength(3);
    links.forEach((link, i) => {
      expect(link.textContent).toContain(["支持判断", "限制解释", "质疑判断"][i]);
      expect(link.textContent).toContain(positions[i].label);
      expect(link.textContent).toContain(positions[i].detail);
    });
    if (heading === "这项内容依据什么") {
      expect(links[2].textContent).toContain("第 9 行");
      fireEvent.click(links[2]);
    }
  }
});

it("opens each distinct source of the same judgment from a whole file, without linking back to itself", async () => {
  const file = { kind: "code", id: "run", artifact_name: "counts.csv" } as const;
  const judgment = { kind: "record", id: "finding" };
  const uses = [[3, 8], [8, 18]].map(row_indices => ({
    target: judgment, role: "support", label: "哪些条目入选？名单有差异", detail: "逐项核对",
    question_id: "q", decision_id: "d", source: { ...file, row_indices },
  }));
  vi.mocked(request).mockResolvedValueOnce({ target: file, title: file.artifact_name, uses })
    .mockResolvedValueOnce({
      target: { ...file, row_indices: [18, 8] }, title: file.artifact_name, uses,
    }).mockResolvedValueOnce({ target: judgment, title: "名单有差异" });
  open(file);
  const buttons = await screen.findAllByRole("button", { name: /查看所引原件/ });
  expect(buttons.map(button => button.textContent)).toEqual([
    expect.stringContaining("第 4、9 行"), expect.stringContaining("第 9、19 行"),
  ]);
  fireEvent.click(buttons[1]);
  await screen.findByText(/原表选区.*2 行/);
  expect(JSON.parse(String(vi.mocked(request).mock.calls[1][1]?.body))).toEqual(uses[1].source);
  expect(screen.getAllByRole("button", { name: /查看所引原件/ })).toHaveLength(1);
  const destinations = screen.getAllByRole("button", { name: /支持判断/ });
  expect(destinations).toHaveLength(2);
  fireEvent.click(destinations[1]);
  await screen.findByRole("heading", { name: "名单有差异" });
  expect(JSON.parse(String(vi.mocked(request).mock.calls[2][1]?.body))).toEqual(judgment);
});

it("keeps sparse answer rows distinct from a citation of the same complete table", async () => {
  const task = { kind: "task", id: "answer" } as const;
  const file = { kind: "code", id: "run", artifact_name: "comparison.csv" } as const;
  const selection = { ...file, row_indices: [3, 8, 18] };
  const answer = {
    target: task, title: "助手答复",
    inputs: [file, selection].map(target => ({ role: "cited", label: "依据", target })),
  };
  const table = {
    columns: ["id", "name", "a", "b", "group"], row_indices: selection.row_indices,
    rows: ["brq", "gbs", "nng"].map(id => [id, "", "", "", "included"]),
  };
  vi.mocked(request).mockResolvedValueOnce(answer)
    .mockResolvedValueOnce({ target: selection, title: file.artifact_name, original: { table } })
    .mockResolvedValueOnce(answer)
    .mockResolvedValueOnce({ target: file, title: file.artifact_name });
  const visit = open(task);
  fireEvent.click(await screen.findByRole("button", { name: /comparison\.csv.*3 行/ }));
  const grid = within(await screen.findByRole("table"));
  expect(grid.getAllByRole("columnheader").map(cell => cell.textContent).slice(1))
    .toEqual(["数据第 4 行", "数据第 9 行", "数据第 19 行"]);
  expect(grid.getAllByRole("cell", { name: /^(brq|gbs|nng)$/ }).map(cell => cell.textContent))
    .toEqual(["brq", "gbs", "nng"]);
  expect(screen.getByRole("link", { name: "下载完整原表" }).getAttribute("href"))
    .toBe("/api/researches/study/code-runs/run/files/comparison.csv");
  fireEvent.click(screen.getByRole("button", { name: /返回上一处/ }));
  fireEvent.click(await screen.findByRole("button", { name: /comparison\.csv$/ }));
  fireEvent.click(await screen.findByRole("button", { name: /打开原件/ }));
  expect(visit).toHaveBeenCalledWith(file);
  expect(screen.queryByText("gbs")).toBeNull();
  expect(vi.mocked(request).mock.calls.map(([, options]) => JSON.parse(String(options?.body))))
    .toEqual([task, selection, task, file]);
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

it("keeps the composition of the joint sample when opening its evidence", async () => {
  const target: Location = {kind: "common_sample", id: "mixed"};
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "共同样本",
    original: {
      count: 2099, language_count: 2099, society_count: 0, total_weight: 2099,
      language_object_levels: {language: 2032, dialect: 66, family: 1},
    },
  });
  open(target);
  await screen.findByText(/覆盖 2099 个语言侧对象（语言 2032、方言 66、语族 1）/);
  expect(document.body.textContent).not.toMatch(/2099 种语言|0 个社会/);
});

it("opens the cited audit with its own denominator, not the complete-pair count", async () => {
  const target: Location = {
    kind: "common_sample", id: "pairs",
    sample_reading: {
      weighting: "members",
      audit: {
        base: "candidates", complement: false,
        base_codes: [{ column_id: "articles", codes: ["0", "1"] }],
        codes: [{ column_id: "articles", codes: ["1"] }],
        pattern: { connection: "language_without_society", unavailable: [] },
      },
    },
  };
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "样本核查选区",
    original: {
      count: 164, language_count: 164, society_count: 164, total_weight: 164,
      diagnosis: {
        matching: {selection: "explicit"},
        base: { units: 1250, languages: 1200, societies: 185, joint: 164 },
        selected: {
          units: 751, languages: 751, societies: 0, joint: 0,
          language_object_levels: { language: 750, family: 1, dialect: 0, unknown: 0 },
        },
      },
    },
  });
  const visit = open(target);
  const summary = await screen.findByLabelText("样本核查范围");
  expect(summary.textContent).toContain("选中 751 条记录，涉及 751 个语言侧对象（语言 750、语族 1）");
  expect(summary.textContent).toContain("按原配对表计数。");
  expect(summary.textContent).toContain("这组记录均未进入共同样本");
  expect(summary.textContent).toContain("语言没有对应社会，已有值，articles 取 1");
  expect(summary.textContent).toContain("先限定 articles 取 0、1");
  expect(summary.textContent).toContain("1250 条候选记录为分母，涉及 1200 个语言侧对象、185 个社会");
  expect(document.body.textContent).not.toMatch(/共 164 条记录|总权重|751 种语言/);
  fireEvent.click(screen.getByRole("button", { name: /查看样本/ }));
  expect(visit).toHaveBeenCalledWith(target);
});

// WALS 13A × 12A. Compare test_group_support_counts_and_native_wals_keys_survive_cross_references.
it.each([
  { contrast: false, narrow: false, denominator: 472 },
  { contrast: true, narrow: false, denominator: 196 },
  { contrast: true, narrow: true, denominator: 133 },
])("distinguishes the $denominator-row WALS reference from grouping alone", async ({ contrast, narrow, denominator }) => {
  const target: Location = {
    kind: "common_sample", id: "wals",
    sample_reading: {
      weighting: "members",
      audit: {
        base: "joint", complement: false,
        by: ["wals_family", "wals_macroarea"], outcome: "wals:12A",
        contrast: contrast ? { column_id: "wals:13A", codes: ["13A-2", "13A-3"] } : null,
        base_codes: narrow ? [{ column_id: "wals:12A", codes: ["12A-2"] }] : [],
      },
    },
  };
  const counts = { units: denominator, languages: denominator, societies: 0, joint: denominator };
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "样本核查选区", original: { count: 472, diagnosis: { base: counts, selected: counts } },
  });
  const visit = open(target);
  const text = (await screen.findByLabelText("样本核查范围")).textContent!;
  expect(text).toContain(denominator + " 条共同可用的记录为分母");
  expect(text.includes("对照只计入 WALS 13A 的 13A-2（参照）和 13A-3（比较）")).toBe(contrast);
  expect(text.includes("先限定 WALS 12A 取 12A-2")).toBe(narrow);
  expect(text).not.toMatch(/wals_family|wals_macroarea|选取条件/);
  fireEvent.click(screen.getByRole("button", { name: /查看样本/ }));
  expect(visit).toHaveBeenCalledWith(target);
});

it("counts unpaired societies and an empty selection without reverting to the complete sample", async () => {
  const target: Location = {
    kind: "common_sample", id: "sample",
    sample_reading: {
      weighting: "members",
      audit: { base: "candidates", complement: true,
        pattern: { connection: "connected", unavailable: [] } },
    },
  };
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "样本核查的其余记录",
    original: { count: 6, diagnosis: {
      base: { units: 8, languages: 5, societies: 8, joint: 6 },
      selected: { units: 2, languages: 0, societies: 2, joint: 0 },
    } },
  });
  open(target);
  const summary = await screen.findByLabelText("样本核查范围");
  expect(summary.textContent).toContain("其余 2 条记录，涉及 2 个社会");
  expect(summary.textContent).not.toMatch(/种语言|涉及 0 个语言侧对象/);
  cleanup();
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "样本核查的其余记录",
    original: { count: 6, diagnosis: {
      base: { units: 6, languages: 5, societies: 6, joint: 6 },
      selected: { units: 0, languages: 0, societies: 0, joint: 0 },
    } },
  });
  open(target);
  const empty = await screen.findByLabelText("样本核查范围");
  expect(empty.textContent).toContain("其余 0 条记录。");
  expect(empty.textContent).toContain("6 条候选记录为分母");
  expect(empty.textContent).not.toMatch(/其中|共 6 条记录|NaN/);
});

it("does not invent selection totals if an audit receipt lacks diagnosis", async () => {
  const target: Location = {
    kind: "common_sample", id: "sample",
    sample_reading: { weighting: "members", audit: { base: "joint", complement: false } },
  };
  vi.mocked(request).mockResolvedValueOnce({ target, title: "样本核查选区", original: { count: 6 } });
  open(target);
  expect(await screen.findByText(/缺少选区计数/)).toBeTruthy();
  expect(document.body.textContent).not.toContain("共 6 条记录");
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
  expect(screen.queryByRole("button", {name:"关闭窗口"})).toBeNull();
  fireEvent.click(screen.getByRole("button", {name:"返回报告"}));
  expect(back).toHaveBeenCalledOnce();
  expect(close).not.toHaveBeenCalled();
  fireEvent(screen.getByRole("dialog"), new Event("cancel"));
  expect(back).toHaveBeenCalledTimes(2);
  expect(close).not.toHaveBeenCalled();
});

it("distinguishes a section fallback from an exact original passage", async () => {
  const target = { kind: "measurement", id: "saved", pointer: "/data/items/0/source_details/section/text/@1:6" } as const;
  const publication = { document_id: "atlas", release: "edition", identity: "section", section: "Definition" };
  vi.mocked(request).mockResolvedValueOnce({
    target, title: "WALS 87A", publication, original: { text: "order", publication_location: "section" },
  });
  const visit = open(target);
  fireEvent.click(await screen.findByRole("button", { name: "查看原小节 →" }));
  expect(visit).toHaveBeenCalledWith(target, publication);
});

const pinned = {
  tool: "data.connections",
  arguments: {kind: "observation", source: "dplace", version: "v1", ordinal: 5060, observation_id: period.observation_id},
};
const receipt = {
  kind: "observation", observation: {...period.raw_record, observation_id: period.observation_id, value_raw: "6.82"},
  source_location: {source: {source: "dplace", version: "v1"}, ordinal: 5060, table: "observations"},
  society: {name: household.name, main_focal_year: "1900"}, dataset: {contributor: "Binford"},
  variable: {name: household.measurement_name, description: "Persons per household"},
  source_citations: ["bishop1969[52]"], works: [{key: "bishop1969", status: "key_not_found"}],
};

it("reads one object feature only on demand and separates observation year from society reference year", async () => {
  const value = {...period, provenance_read: pinned};
  vi.mocked(request).mockResolvedValueOnce({target: periodTarget, original: {value, source_object: household}})
    .mockResolvedValueOnce(receipt);
  open(periodTarget);
  const summary = await screen.findByText("核对原码、编者与出处");
  expect(request).toHaveBeenCalledTimes(1);
  fireEvent.click(summary);
  const reading = await screen.findByLabelText("观察与出处");
  expect(request).toHaveBeenCalledWith("/researches/study/data-connections/read",
    expect.objectContaining({method: "POST", readOnly: true}));
  expect(JSON.parse(String(vi.mocked(request).mock.calls[1][1]?.body))).toEqual(pinned.arguments);
  for (const fact of ["观察所附年份1870", "社会参考年份1900", "数据集编者Binford", "该版书目中未查到此键",
    "Persons per household", "观察引文bishop1969[52]"]) expect(reading.textContent).toContain(fact);
  checkOriginal(value);
});

it("rejects a different edition for a selected observation and allows retry", async () => {
  const target = {...observationTarget, pointer: observationTarget.pointer + "/observations/0"};
  const value = {object_key: household.object_id, column_id: household.measurement_id,
    observation_id: period.observation_id, provenance_read: pinned};
  vi.mocked(request).mockResolvedValueOnce({target, original: {value}})
    .mockResolvedValueOnce({...receipt, source_location: {...receipt.source_location,
      source: {source: "dplace", version: "v2"}}})
    .mockResolvedValueOnce(receipt);
  open(target);
  fireEvent.click(await screen.findByText("核对原码、编者与出处"));
  expect((await screen.findByRole("alert")).textContent).toContain("无法确认");
  expect(screen.queryByLabelText("观察与出处")).toBeNull();
  fireEvent.click(screen.getByText("重试读取"));
  expect(await screen.findByLabelText("观察与出处")).toBeTruthy();
});

it("reads saved WALS examples without reusing an example source as the observation citation", async () => {
  const target = {...observationTarget, pointer: "/data"};
  const detail = {
    kind: "observation", observation: {observation_id: "39A-abi", language_id: "abi", value_raw: "3", code_id: "39A-3"},
    source_location: {source: {source: "wals", version: "v1"}, ordinal: 104, table: "observations"},
    language: {name: "Abipón"}, chapter: {contributor: "Michael Cysouw"},
    examples: [{example_id: "igt-3399", primary_text: "aim", gloss: "1sg", source: "example[2]"}, null],
    source_citations: ["Najlis-1966[53-56]"], works: [{key: "Najlis-1966", title: "Grammar"}],
  };
  vi.mocked(request).mockResolvedValueOnce({target, original: {value: detail.observation, observation_detail: detail}});
  open(target);
  const reading = await screen.findByLabelText("观察与出处");
  expect(within(reading).getByText("观察引文").nextElementSibling?.textContent).toBe("Najlis-1966[53-56]");
  expect(within(reading).getByLabelText("原例 1").textContent).toContain("例句出处example[2]");
  for (const fact of ["第 2 个原例未查到", "Abipón", "39A-3", "Michael Cysouw", "Grammar"])
    expect(reading.textContent).toContain(fact);
  checkOriginal(detail);
  expect(request).toHaveBeenCalledTimes(1);
});

it("keeps Grambank dialect, coding attribution and unknown value on their own row", async () => {
  const args = {kind: "observation", source: "grambank", ordinal: 9, version: "v", observation_id: "GB020-test"};
  const row = {object_key: "grambank:test", column_id: "grambank:GB020", observation_id: args.observation_id,
    provenance_read: {tool: "data.connections", arguments: args}};
  const value = {object_key: row.object_key, observations: [row, {...row, provenance_read: undefined}]};
  vi.mocked(request).mockResolvedValueOnce({target: observationTarget, original: {value}})
    .mockResolvedValueOnce({
      kind: "observation", observation: {observation_id: args.observation_id, value_raw: "?", coders: "RHA"},
      source_location: {source: {source: "grambank", version: "v"}, ordinal: 9, table: "observations"},
      coders: [{name: "Rebekah Hayes"}], code: null, language: {level: "dialect", language_level_id: "akla1240"},
    });
  open(observationTarget);
  fireEvent.click(await screen.findByText("核对原码、编者与出处"));
  const reading = await screen.findByLabelText("观察与出处");
  expect(reading.closest("tr")).toBe(screen.getAllByRole("rowheader")[0].closest("tr"));
  for (const fact of ["原值?", "原表层级dialect", "所属语言编号akla1240", "编码者Rebekah Hayes"])
    expect(reading.textContent).toContain(fact);
});
