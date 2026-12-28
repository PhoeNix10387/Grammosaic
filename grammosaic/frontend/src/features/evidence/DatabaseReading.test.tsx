// @vitest-environment jsdom
import type { ReactNode } from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { request } from "../../shared/api/client";
import { databaseReading } from "./DatabaseReading";
import { EvidenceReader, type Location } from "./EvidenceReader";

vi.mock("../../shared/Modal", () => ({
  Modal: ({ children }: { children: ReactNode }) => <div>{children}</div>,
}));
vi.mock(import("../../shared/api/client"), async (original) => ({
  ...await original(), request: vi.fn(),
}));
afterEach(() => {
  cleanup();
  vi.mocked(request).mockReset();
});

function trace(tool: string, pointer: string, value: unknown, kind: Location["kind"] = "observation") {
  return {
    title: "读件", target: { kind, pointer, id: "result:original" },
    original: { reading_tool: tool, value },
  };
}
const material = {
  id: "material:articles", name: "冠词", measurement: { id: "grambank:GB020" },
  scope: { kind: "language", family_roots: null, excluded_family_roots: [] },
  included_codes: ["GB020-1"],
};
const formation = { stages: [
  { stage: "enumerated_population", column_id: "grambank:GB020", unit: "original_language_record",
    count: 10, language_count: 10, society_count: 0, language_object_levels: { language: 9, family: 1 } },
  { stage: "actual_correspondence", unit: "language_society_pair", count: 7, language_count: 6, society_count: 7 },
  { stage: "joint_usable", unit: "language_society_pair", count: 5, language_count: 4, society_count: 5 },
] };

it("separates the whole sample's totals from the saved rows of a pairing search", async () => {
  const row = {
    society_name: "Bemba", language_name: "Bemba (Zambia)", actual_correspondence: true,
    fixed_match: { state: "matched", qualification: "language_to_dialect" }, common_usable: true,
  };
  const page = {
    view: "quality", society_count: 186, matched_societies: 180, usable_societies: 164,
    groups: [
      { group: "exact_glottocode", society_count: 156, jointly_usable_societies: 140 },
      { group: "language_to_dialect", society_count: 24, jointly_usable_societies: 24 },
      { group: "no_eligible_candidate", society_count: 6, jointly_usable_societies: 0 },
    ],
    rows: [row], offset: 0, total: 1,
  };
  const item = trace("exploration.pairing", "/data", { value: page });
  vi.mocked(request).mockResolvedValueOnce(item).mockResolvedValueOnce([]);
  render(<EvidenceReader research="study" target={item.target} close={vi.fn()} />);
  const groups = await screen.findByRole("table", { name: "原样本配对情况" });
  expect(groups.textContent).toContain("语言标识相同156140");
  expect(groups.textContent).toContain("无合格配对60");
  const records = screen.getByRole("table", { name: "本次读取的对应" });
  expect(records.textContent).toContain("Bemba (Zambia)社会资料记方言，语言资料记所属语言");
  expect(records.querySelectorAll("tbody tr")).toHaveLength(1);
  expect(screen.getByText("完整原件").closest("details")?.open).toBe(false);
  const read = (tool: string, selected: unknown) => databaseReading(
    trace(tool, "/data/value/rows", selected), "study");
  expect(read("exploration.pairing", [row])).toBeDefined();
  expect(read("exploration.pairing", [])).toBeUndefined();
  expect(read("exploration.pairing", [{ ...row, common_usable: null }])).toBeUndefined();
  expect(read("code.artifact", [row])).toBeUndefined();
});

function linked(...keys: string[]) {
  return { society_keys: keys, joint_society_keys: keys, unavailable: {} };
}
const java = {
  language_key: "grambank:java1254", language_name: "Javanese", language_object_level: "language",
  values: { "grambank:GB020": "GB020-1" }, exclusions: [],
  baseline: linked("SCCS83"), selected: linked(), lost_society_keys: ["SCCS83"], gained_society_keys: [],
};
const roster = {
  view: "languages", sample_ref: "sample:pair", matching: { language_source: "grambank" },
  selected_scenario: "scenario:revised", language_group: "unpaired",
  codes: [{ column_id: "grambank:GB020", codes: ["GB020-1"] }],
  language_count: 752, total: 752, language_object_levels: { language: 737, dialect: 14, family: 1 },
  rows: [java], offset: 751, next_offset: null,
};

it("keeps a saved filtered roster's mixed levels, denominator and selected plan separate from the cited page", async () => {
  const item = trace("exploration.pairing", "/data", { value: roster });
  vi.mocked(request).mockResolvedValueOnce(item);
  render(<EvidenceReader research="study" target={item.target} close={vi.fn()} />);
  const list = await screen.findByLabelText("语言侧配对名单");
  expect(list.textContent).toContain("没有对应社会，Grambank GB020 取 GB020-1");
  expect(list.textContent).toContain("752 个语言侧对象（语言 737、方言 14、语族 1）");
  expect(list.textContent).toContain("本页为第 752 条");
  expect(list.textContent).toContain("失去全部对应");
  expect(list.textContent).toContain("scenario:revised");
  expect(list.textContent).not.toMatch(/752 种语言|采用/);
  const details = screen.getByText("查看编号、取值和对应社会").closest("details")!;
  expect(details.open).toBe(false);
  fireEvent.click(details.querySelector("summary")!);
  expect(details.textContent).toContain("失去的对应　SCCS83");
  expect(details.textContent).toContain("原样本中共同可用　SCCS83");
  expect(databaseReading(trace("exploration.pairing", "/data/value", {
    ...roster, selected_scenario: null,
  }), "study")).toBeUndefined();
  expect(request).toHaveBeenCalledTimes(1);
  const raw = screen.getByText("完整原件").closest("details")!;
  expect(raw.open).toBe(false);
  expect(JSON.parse(raw.querySelector("pre")!.textContent!)).toEqual({ value: roster });
});

it("shows both partial loss and lost joint support without treating a missing value as no pairing", () => {
  const missing = {
    society_keys: ["SCCS5"], joint_society_keys: [],
    unavailable: { SCCS5: [{ column_id: "dplace:SCCS1", reason: "source_missing" }] },
  };
  const rows = [
    { ...java, selected: missing, gained_society_keys: ["SCCS5"] },
    { ...java, language_key: "grambank:shos1248", language_name: "Shoshoni",
      baseline: linked("EA1", "EA2", "EA3"), selected: linked("EA1", "EA3"), lost_society_keys: ["EA2"] },
  ];
  const read = (path: string, data: unknown) =>
    databaseReading(trace("exploration.pairing", path, data), "study");
  const saved = read("/data/value/rows", rows)!;
  expect(saved.subtitle).not.toMatch(/方案|原样本/);
  const { container } = render(saved.body);
  expect(container.textContent).toContain("新增 1 项对应，仍对应 1 个社会，不再有共同可用的配对");
  expect(container.textContent).toContain("变动后已配对但不可共同使用　SCCS5　D-PLACE SCCS1 来源缺失");
  expect(container.textContent).toContain("移出 1 项原对应，仍对应 2 个社会，2 对共同可用");
  expect(container.textContent).not.toMatch(/没有对应社会|共匹配|失去全部对应/);
  expect(read("/data/value/rows/1", rows[1])).toBeDefined();
  expect(read("/data/value/rows/1/values", rows[1])).toBeUndefined();
  expect(read("/data/value/rows", [java, java])).toBeUndefined();
  expect(read("/data/value/rows", [{ ...java, lost_society_keys: [] }])).toBeUndefined();
  expect(read("/data/value/rows", [{ ...rows[0], selected: { ...missing, unavailable: {} } }])).toBeUndefined();
});

it("retains the saved original and its actual page even when levels are unavailable", () => {
  const rows = Array.from({ length: 10 }, (_, i) => ({
    ...java, language_key: "wals:" + i, language_name: "Entry " + i, language_object_level: null,
    baseline: linked(), lost_society_keys: [], values: { "wals:81A": null },
    exclusions: [{ column_id: "wals:81A", reason: "unknown" }],
  }));
  const page = {
    ...roster, selected_scenario: null, codes: undefined, search: "Entry",
    matching: { language_source: "wals" }, language_object_levels: {}, language_count: 30, total: 30,
    offset: 20, rows,
  };
  const read = (value: unknown) => databaseReading(trace("exploration.pairing", "/data/value", value), "study");
  const preview = read(page)!;
  expect(preview.subtitle).toContain("WALS　这份样本保存的对应");
  const { container } = render(preview.body);
  expect(container.textContent).toContain("查找“Entry”。本次查询共匹配 30 个语言侧对象。本页为第 21–30 条");
  expect(container.textContent).toContain("WALS 81A 来源标为未知");
  expect(screen.getByText("查看本页其余 2 条").closest("details")?.open).toBe(false);
  expect(container.textContent).not.toMatch(/30 种语言|失去全部对应/);
  expect(read({ ...page, total: 1 })).toBeUndefined();
  expect(read({ ...page, language_object_levels: { language: 15 } })).toBeUndefined();
  expect(read({ ...page, selected_scenario: undefined })).toBeUndefined();
  expect(read({ ...page, total: 0, language_count: 0, offset: 0, rows: [] })).toBeDefined();
  expect(request).not.toHaveBeenCalled();
});

it("shows exactly the cited changes, including a withheld assignment and its basis", () => {
  const edit = {
    society_name: "Javanese", before_language_name: "Javanese", after_language_name: "Cirebon Javanese",
    before_included: true, after_included: true, basis: "核查对应的影响", evidence: { long: "仅在原件" },
  };
  const removed = {
    ...edit, society_name: "Bemba", before_language_name: "Bemba (Zambia)",
    after_language_name: null, after_language_key: null, after_included: false,
    after: { status: "unpaired", assignment_status: "withheld", member: null },
  };
  const read = (rows: unknown[], path = "/data/value/items") =>
    databaseReading(trace("exploration.pairing", path, rows), "study");
  const selected = read([edit, removed]);
  render(<>{selected?.body}</>);
  const table = screen.getByRole("table", { name: "引用的配对变化" });
  expect(table.textContent).toContain("Cirebon Javanese");
  expect(table.textContent).toContain("核查对应的影响");
  expect(table.textContent).toContain("无对应");
  expect(table.textContent).not.toContain("仅在原件");
  expect(read([{
    society: "Bemba", before: "Bemba (Zambia)", after: null,
    before_included: true, after_included: false, basis: "暂不采用",
  }])).toBeDefined();
  expect(read([{ ...removed, after_language_key: undefined }])).toBeUndefined();
  expect(read([{ ...removed, after_included: true }])).toBeUndefined();
  expect(read([edit], "/data/value/other")).toBeUndefined();
  expect(read([{ ...edit, after_included: "unknown" }])).toBeUndefined();
});

it("preserves the questions, distinct units and scopes of a saved pairing comparison", async () => {
  const option = {
    scenario_ref: "scenario:keep", exact_only: false, changes: 1,
    baseline: 6, baseline_languages: 5, baseline_language_object_levels: { language: 5 },
    scenario: 6, scenario_languages: 5, scenario_language_object_levels: { language: 4, dialect: 1 },
  };
  const page = {
    sample_ref: "sample:pair", offset: 2, total: 5, items: [
      { ...option, scenario_ref: "scenario:drop", scenario: 5, scenario_languages: 4,
        scenario_language_object_levels: { language: 4 } },
      option,
    ],
    questions: [
      { text: "沿用另一种对应", adopted_scenario: "scenario:keep" },
      { text: "临时撤下", adopted_scenario: "scenario:drop" },
      { text: "另一个问题", adopted_scenario: null },
    ],
  };
  const item = trace("exploration.pairing", "/data", { value: page });
  vi.mocked(request).mockResolvedValueOnce(item).mockResolvedValueOnce([]);
  render(<EvidenceReader research="study" target={item.target} close={vi.fn()} />);
  const table = await screen.findByRole("table", { name: "保存的配对方案" });
  const rows = [...table.querySelectorAll("tbody tr")].map(row => row.textContent);
  expect(rows[0]).toContain("原样本6 对5 种语言");
  expect(rows[1]).toContain("临时撤下5 对4 种语言");
  expect(rows[2]).toContain("沿用另一种对应6 对5 个语言侧对象（语言 4、方言 1）");
  expect(table.textContent).not.toContain("另一个问题");
  expect(screen.getByText(/第 3–4 项/)).toBeTruthy();
  expect(screen.getByText("完整原件")).toBeTruthy();
  expect(databaseReading(trace("exploration.pairing", "/data/value", page), "study")).toBeDefined();
  expect(databaseReading(trace("exploration.pairing", "/data/value/items/0", option), "study")).toBeUndefined();
  expect(databaseReading(trace("workspace.read", "/data", { value: page }), "study")).toBeUndefined();
});

it("does not mark an unadopted trial as in use or extend a partial comparison", () => {
  const row = {
    scenario_ref: "scenario:trial", changes: 1, exact_only: false,
    baseline: 6, baseline_languages: 5, scenario: 5, scenario_languages: 5,
  };
  const read = (items: unknown[]) => databaseReading(trace("exploration.pairing", "/data/value", {
    sample_ref: "sample:pair", offset: 0, total: items.length, items, questions: [],
  }), "study");
  const { container } = render(read([row])!.body);
  expect(container.textContent).toContain("未采用");
  expect(container.textContent).toContain("5 个语言侧对象");
  expect(read([])).toBeUndefined();
  expect(read([row, { ...row, scenario_ref: "scenario:other", baseline: 4 }])).toBeUndefined();
  expect(read([{ ...row, scenario: undefined }])).toBeUndefined();
});

it("uses the question's distinct adoption digests for the same material, including its alternative", async () => {
  const use = (role: string, purpose: string, digest: string) => ({
    role, purpose, read: { tool: "measurement.read", arguments: { material_id: material.id, adoption_digest: digest } },
  });
  const question = { judgments: {
    question_id: "question:q", question: "冠词的分布", version: 2,
    material_uses: [use("adopted", "原始有无编码", "first"), use("candidate", "核查负例", "other")],
    working_materials: [{ current_read: use("candidate", "", "work").read }],
    pairings: [{ basis: "adopted_scenario", reason: "仅用于敏感性分析。" }],
  } };
  const item = trace("workspace.read", "/data", question);
  vi.mocked(request).mockResolvedValueOnce(item).mockResolvedValueOnce([]);
  render(<EvidenceReader research="study" target={item.target} close={vi.fn()} />);
  const preview = await screen.findByLabelText("问题采用依据");
  expect(preview.textContent).toContain("已采用原始有无编码");
  expect(preview.textContent).toContain("候选核查负例");
  expect(preview.textContent).toContain("仅用于敏感性分析。");
  expect(request).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByText("这一版问题选择的材料"));
  await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
  const [url, options] = vi.mocked(request).mock.calls[1];
  expect(url).toBe("/researches/study/materials/readings");
  expect(JSON.parse(String(options?.body))).toEqual([
    { id: material.id, digest: "first" }, { id: material.id, digest: "other" },
  ]);
  expect(await screen.findAllByText("这一版材料暂时无法读取。")).toHaveLength(2);
  vi.mocked(request).mockResolvedValueOnce([]);
  fireEvent.click(screen.getByText("对照读取时的工作版本"));
  await waitFor(() => expect(request).toHaveBeenCalledTimes(3));
  expect(JSON.parse(String(vi.mocked(request).mock.calls[2][1]?.body))).toEqual([
    { id: material.id, digest: "work" },
  ]);
  expect(await screen.findAllByText("这一版材料暂时无法读取。")).toHaveLength(3);
  question.judgments.material_uses[1].read.arguments.adoption_digest = "";
  expect(databaseReading(item, "study")).toBeUndefined();
});

it("uses only saved bag members and their then-current codes, without a fresh read", () => {
  const value = { bag: [material.id], materials: [material, { ...material, id: "other", name: "其他材料" }] };
  const preview = databaseReading(trace("workspace.read", "/data/value", value), "study")!;
  const { container } = render(preview.body);
  expect(container.textContent).toContain("仅取 GB020-1");
  expect(container.textContent).not.toContain("其他材料");
  expect(request).not.toHaveBeenCalled();
  expect(databaseReading(trace("workspace.read", "/data/value", { ...value, bag: ["missing"] }), "study")).toBeUndefined();
});

it("distinguishes the saved material's scope from both original codes and preserves the full receipt", async () => {
  const value = {
    measurement: { id: material.measurement.id, name: "冠词", definition: "来源定义",
      value_domain: { categories: [{ code: "GB020-0", label: "无" }, { code: "GB020-1", label: "有" }] } },
    measurement_ref: { id: material.measurement.id, digest: "edition" },
    material, material_id: material.id,
  };
  const item = trace("measurement.read", "/data", { value }, "measurement");
  vi.mocked(request).mockResolvedValueOnce(item);
  render(<EvidenceReader research="study" target={item.target} close={vi.fn()} />);
  const codes = await screen.findByRole("table", { name: "来源编码" });
  expect(codes.textContent).toContain("GB020-0");
  expect(codes.textContent).toContain("GB020-1");
  expect(screen.getByText(/仅取 GB020-1/).tagName).toBe("P");
  expect(JSON.parse(screen.getByText("完整原件").closest("details")!.querySelector("pre")!.textContent!)).toEqual({ value });
  expect(databaseReading(trace("measurement.read", "/data", {
    value: { ...value, material_id: "other" },
  }, "measurement"), "study")).toBeUndefined();
});

it("preserves the units of formation stages and distinguishes repeated language objects", () => {
  const item = trace("exploration.sample", "/data/value/formation", formation);
  render(databaseReading(item, "study")!.body);
  const table = screen.getByRole("table", { name: "样本形成过程" });
  expect(table.textContent).toContain("10 个语言侧对象（语言 9、语族 1）");
  expect(table.textContent).toContain("实际对应7 对语言与社会6 个语言侧对象、7 个社会");
  expect(table.textContent).toContain("联合可用5 对语言与社会4 个语言侧对象、5 个社会");
});

it("keeps the final stages visible when many columns precede them", () => {
  const stages = [
    ...Array.from({ length: 12 }, (_, i) => ({ ...formation.stages[0], column_id: "input" + i })),
    ...formation.stages.slice(1),
  ];
  const item = trace("exploration.sample", "/data/value/formation", { stages });
  render(databaseReading(item, "study")!.body);
  expect(screen.getByText(/各列的来源记录和范围/)).toBeTruthy();
  expect(screen.getAllByRole("row")).toHaveLength(3);
  expect(screen.getByText("联合可用")).toBeTruthy();
});

it.each(["members", "records"])("reads saved %s at their original positions and distinguishes absence from missing data", view => {
  const value = { view, base: { units: 100 }, selected: { units: 3, languages: 3, societies: 0, joint: 0 },
    matching: {selection: "frozen", reused_from: {sample_ref: "original", scenario_ref: "alternative"}},
    offset: 2, total: 3, rows: [{ label: "Mungbam", connection: "language_without_society", usable: false,
      causes: [{ reason: "no_fixed_pair" }, { column_id: "dplace:SCCS1", reason: "no_corresponding_object" }] }] };
  const item = trace("exploration.diagnose", "/data", { value });
  const { container } = render(databaseReading(item, "study")!.body);
  expect(container.textContent).toContain("在 100 条记录中选中 3 条");
  expect(container.textContent).toContain("按这份样本沿用的改配方案计数。");
  expect(container.textContent).toContain("第 3 条");
  expect(container.textContent).toContain("Mungbam");
  expect(container.textContent).toContain("无固定配对，D-PLACE SCCS1 没有对应对象");
  expect(container.textContent).not.toContain("来源缺失");
});

it("shows both saved limits on a two-code contrast in the original diagnostic receipt", () => {
  const value = {
    view: "members", base: { units: 133 },
    selected: { units: 133, languages: 133, societies: 0, joint: 133 },
    columns: { tone: { measurement_id: "wals:13A" } },
    audit: {
      by: ["wals_family", "wals_macroarea"], outcome: "wals:12A",
      base_codes: [{ column_id: "wals:12A", codes: ["12A-2"] }],
      contrast: { column_id: "tone", codes: ["13A-2", "13A-3"] },
    },
    rows: [], offset: 133, total: 133,
  };
  const item = trace("exploration.diagnose", "/data", { value });
  const { container } = render(databaseReading(item, "study")!.body);
  expect(container.textContent).toContain("先限定 WALS 12A 取 12A-2。对照只计入 WALS 13A 的 13A-2（参照）和 13A-3（比较）。");
  expect(container.textContent).toContain("在 133 条记录中选中 133 条");
  expect(container.textContent).not.toMatch(/wals_family|wals_macroarea/);
  value.audit.contrast.codes.pop();
  expect(databaseReading(item, "study")).toBeUndefined();
});

it("leaves unrelated uploads, tools, views and malformed originals in the general reader", () => {
  const path = "/data/value/formation";
  for (const item of [
    trace("exploration.sample", path, formation, "upload"),
    trace("workspace.read", path, formation),
    trace("exploration.sample", "/data", formation),
    trace("exploration.sample", path, { stages: [{ ...formation.stages[0], count: null }] }),
    trace("exploration.diagnose", "/data", { value: { view: "groups", rows: [] } }),
  ]) expect(databaseReading(item, "study")).toBeUndefined();
});
