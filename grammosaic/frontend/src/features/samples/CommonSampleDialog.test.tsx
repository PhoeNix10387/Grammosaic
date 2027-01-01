// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { request } from "../../shared/api/client";
import { CommonSampleDialog } from "./CommonSampleDialog";
import { RESEARCH_ATTACHMENT_EVENT } from "../../shared/ResearchElement";

HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
HTMLDialogElement.prototype.close = function () {
  this.open = false;
};

vi.mock("../../shared/api/client", async (original) => ({
  ...(await original<object>()),
  request: vi.fn(),
}));

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

const location = {
  source: { source: "wals", version: "v1" },
  table: "values",
  ordinal: 37,
  path: ["data", 36],
};

it("leads with the cited alternative and labels the original counts and readers separately", async () => {
  vi.mocked(request).mockImplementation(async (_path, options) => {
    const query = JSON.parse(String(options?.body));
    if (query.view === "alternatives") {
      expect(query.selected_scenario).toBe("withheld");
      return {
        questions: [], offset: 0, total: 1, next_offset: null,
        items: [{
          scenario_ref: "withheld", changes: 1, baseline: 12, scenario: 11,
          baseline_languages: 12, scenario_languages: 11, removed: 1, decisions: [],
        }],
      };
    }
    if (query.view === "differences") return {
      items: [{society: "甲", before: "甲语", before_values: {}, after_values: {},
        before_included: true, after_included: false}],
      total: 1, offset: 0, next_offset: null,
    };
    return {
      sample_ref: "sample:frozen", unit: "language_society_pair", weighting: "members",
      columns: {a: {name: "甲"}, b: {name: "乙"}}, count: 12, members: [],
      formation: {stages: [{stage: "joint_usable", unit: "language_society_pair",
        count: 12, language_count: 12, society_count: 12}]},
    };
  });
  render(<CommonSampleDialog research="r" sampleRef="sample:frozen"
    scenarioRef="withheld" close={() => {}} />);
  const choice = await screen.findByText("本方案可用 11 对");
  const original = screen.getByText(/原样本联合可用/);
  expect(original.textContent).toContain("12");
  expect(screen.getByText(/原样本涉及 12 个语言侧对象，本方案涉及 11 个语言侧对象/)).toBeTruthy();
  expect(screen.queryByText(/12 种语言/)).toBeNull();
  expect(choice.compareDocumentPosition(original) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByRole("dialog", {name: "配对方案与原样本"})).toBeTruthy();
  expect(screen.getByRole("button", {name: "核查原样本缺口与分布"})).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: "查看原样本成员"}));
  expect(screen.getByRole("dialog", {name: "原样本"})).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: "返回配对方案"}));
  expect(await screen.findByText("本方案可用 11 对")).toBeTruthy();
});

it("reads frozen details by stage and material, with original records and paginated exact reasons", async () => {
  const sample = {
    sample_ref: "sample:frozen",
    weighting: "equal_language",
    unit: "language_society_pair",
    count: 1,
    columns: { a: { name: "材料甲" }, b: { name: "材料乙" } },
    members: [
      {
        language_key: "wals:eng",
        society_key: "dplace:001",
        language_name: "英语",
      },
    ],
    formation: {
      version: "sample-formation-v1",
      weighting: "equal_language",
      stages: [
        {
          stage: "enumerated_population",
          column_id: "a",
          unit: "original_language",
          count: 3,
          language_count: 3,
          society_count: 0,
          object_counts: { with_record: 3, with_value: 2, eligible: 2, contributing: 1 },
        },
        {
          stage: "source_records",
          column_id: "a",
          unit: "source_observation_record",
          count: 1,
          language_count: 1,
          society_count: 0,
        },
        {
          stage: "source_records",
          column_id: "b",
          unit: "source_observation_record",
          count: 1,
          language_count: 0,
          society_count: 1,
        },
        {
          stage: "candidate_pairs",
          unit: "fixed_link_or_unlinked_original",
          count: 21,
          language_count: 21,
          society_count: 20,
        },
        {
          stage: "joint_usable",
          unit: "language_society_pair",
          count: 2,
          language_count: 1,
          society_count: 2,
          total_weight: 1,
        },
      ],
    },
  };
  vi.mocked(request).mockImplementation(async (_url, options) => {
    const query = JSON.parse(String(options?.body));
    if (query.stage === "enumerated_population")
      return {
        formation_rows: [
          { id: "u1", object_key: "lang:1", member_indices: [0, 1] },
          { id: "u2", object_key: "lang:2", member_indices: [] },
          { id: "u3", object_key: "lang:3", member_indices: [], exclusions: [{ reason: "unknown" }] },
        ],
      };
    if (query.stage === "source_records")
      return {
        formation_rows: [
          {
            id: "s",
            object_key: "wals:eng",
            observation_id: "obs:37",
            location,
          },
        ],
      };
    if (query.stage === "candidate_pairs")
      return {
        formation_rows: query.offset
          ? [{ id: "b", label: "后一页" }]
          : [
              {
                id: "a",
                label: "候选语言",
                language_key: "wals:eng",
                society_key: "dplace:001",
                exclusions: [
                  { column_id: "b", reason: "outside_material_scope" },
                ],
                materials: {
                  a: {
                    object_keys: ["wals:eng"],
                    records: [
                      { id: "original:37", observation_id: "obs:37", location, raw_value: "?", raw_code: null },
                      {
                        id: "derived:37",
                        kind: "derived",
                        value: 0,
                        raw_code: "zero",
                        execution_ref: "execution:a",
                        inputs: [
                          {
                            measurement_id: "input:a",
                            object_key: "wals:eng",
                            uploaded_file: {
                              file: "source.xlsx",
                              sheet: "data",
                              worksheet_row: 5,
                            },
                          },
                        ],
                      },
                    ],
                  },
                },
              },
            ],
      };
    return {
      ...sample,
      sample_ref: query.exact_only
        ? "sample:frozen/exact_glottocode"
        : sample.sample_ref,
      formation: query.exact_only ? null : sample.formation,
    };
  });
  render(
    <CommonSampleDialog
      research="r1"
      sampleRef="sample:frozen"
      paired
      close={() => {}}
    />,
  );
  expect(await screen.findByText("英语")).toBeTruthy();
  expect(vi.mocked(request).mock.calls[0][1]).toMatchObject({ readOnly: true });
  expect(JSON.parse(String(vi.mocked(request).mock.calls[0][1]?.body)).weighting).toBe("equal_language");
  fireEvent.change(screen.getByLabelText("配对范围"), {
    target: { value: "exact" },
  });
  fireEvent.click(await screen.findByRole("button", { name: "查看样本形成" }));
  expect(screen.getByText("以下显示全部配对的形成过程。")).toBeTruthy();
  fireEvent.click(await screen.findByText("按材料核对范围和来源记录"));
  const materialStage = await screen.findByRole("button", {
    name: /来源记录\s+材料甲/,
  });
  expect(screen.getByText(/语言等权合计 1/)).toBeTruthy();
  expect(screen.queryByText(/共同可用比例/)).toBeNull();
  expect(
    JSON.parse(String(vi.mocked(request).mock.lastCall?.[1]?.body)),
  ).toEqual({
    sample_ref: "sample:frozen",
    weighting: "equal_language",
    view: "formation",
  });

  fireEvent.click(materialStage);
  expect(await screen.findByText("obs:37")).toBeTruthy();
  expect(vi.mocked(request).mock.lastCall?.[1]).toMatchObject({ readOnly: true });
  fireEvent.click(screen.getByText("版本与定位"));
  expect(screen.getByText('["data",36]')).toBeTruthy();
  expect(
    JSON.parse(String(vi.mocked(request).mock.lastCall?.[1]?.body)),
  ).toEqual({
    sample_ref: "sample:frozen",
    weighting: "equal_language",
    view: "formation",
    stage: "source_records",
    column_id: "a",
    offset: 0,
    limit: 20,
  });

  fireEvent.click(screen.getByRole("button", { name: /范围内对象\s+材料甲/ }));
  expect(await screen.findByText("进入共同样本 2 行")).toBeTruthy();
  expect(screen.getByText("单列可用，未进入共同样本")).toBeTruthy();
  const counts = screen.getByRole("group", { name: "按该材料的原始对象计数" });
  expect(counts.textContent).toContain("进入共同样本 1");

  const candidates = screen.getByRole("button", { name: "候选总体" });
  expect(candidates.textContent).toContain("21 条记录（配对与未配对对象）");
  fireEvent.click(candidates);
  expect(await screen.findByText("材料乙：超出该材料选定的范围")).toBeTruthy();
  const candidate = screen.getByRole("table", { name: "候选总体的成员" });
  fireEvent.click(within(candidate).getByText("查看来源记录"));
  expect(within(candidate).getByText("obs:37")).toBeTruthy();
  expect(within(candidate).getByText('来源原值："?"')).toBeTruthy();
  expect(within(candidate).queryByText('原始编码：?')).toBeNull();
  expect(within(candidate).getByText("测量值：0")).toBeTruthy();
  expect(within(candidate).getByText("原始编码：zero")).toBeTruthy();
  fireEvent.click(within(candidate).getByText("查看直接输入"));
  expect(within(candidate).getByText("原件：source.xlsx")).toBeTruthy();
  expect(within(candidate).getByText("工作表：data")).toBeTruthy();
  expect(within(candidate).getByText("工作表第 5 行")).toBeTruthy();
  expect(screen.getByText("1–20 / 21")).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "下一页" }));
  expect(await screen.findByText("后一页")).toBeTruthy();
  expect(screen.getByText("21–21 / 21")).toBeTruthy();
  expect(
    JSON.parse(String(vi.mocked(request).mock.lastCall?.[1]?.body)),
  ).toEqual({
    sample_ref: "sample:frozen",
    weighting: "equal_language",
    view: "formation",
    stage: "candidate_pairs",
    offset: 20,
    limit: 20,
  });

  fireEvent.click(screen.getByRole("button", { name: "返回成员" }));
  expect(screen.getByText("英语")).toBeTruthy();
  expect((screen.getByLabelText("配对范围") as HTMLSelectElement).value).toBe(
    "exact",
  );
});

it("leaves a preexisting sample readable when it has no formation history", async () => {
  vi.mocked(request).mockResolvedValue({
    sample_ref: "sample:older",
    unit: "original_language",
    count: 1,
    columns: {},
    members: [{ language_key: "wals:eng" }],
  });
  render(
    <CommonSampleDialog
      research="r1"
      sampleRef="sample:older"
      close={() => {}}
    />,
  );
  fireEvent.click(await screen.findByRole("button", { name: "查看样本形成" }));
  expect(screen.getByText("这份样本没有保存形成记录。")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "返回成员" }));
  expect(screen.getByText("wals:eng")).toBeTruthy();
});

it("opens multi-column formation directly and distinguishes zero from absent cross-tab cells", async () => {
  vi.mocked(request).mockResolvedValue({
    sample_ref: "sample:shared",
    unit: "original_language",
    count: 2,
    columns: { a: { name: "甲" }, b: { name: "乙" } },
    table: {
      axes: ["a", "b"],
      row_labels: { x: "X" },
      column_labels: { y: "Y", z: "Z", t: "T" },
      cells: [
        { row: "x", column: "y", members: 2 },
        { row: "x", column: "z", members: 0 },
      ],
    },
    formation: {
      stages: [
        { stage: "candidate_pairs", unit: "original_language", count: 8 },
        { stage: "joint_usable", unit: "original_language", count: 2 },
      ],
    },
  });
  render(
    <CommonSampleDialog
      research="r"
      sampleRef="sample:shared"
      axes={["a", "b"]}
      startWithFormation
      close={vi.fn()}
    />,
  );
  expect(await screen.findByText(/未纳入 6，共同可用比例 25.0%/)).toBeTruthy();
  expect(screen.getByRole("dialog", { name: "共同样本" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "返回交叉分布" }));
  const table = within(screen.getByRole("table", { name: /甲 × 乙/ }));
  expect(table.getAllByRole("cell").map((cell) => cell.textContent)).toEqual([
    "2 100%（2/2）",
    "0 0%（0/2）",
    "—",
  ]);
});

it("switches the rate and pages its denominator without changing the original row address", async () => {
  const target = {
    axes: ["a", "b"] as [string, string],
    cell: ["x", "y"] as [string, string],
    weighting: "members" as const,
    metric: "row_proportion",
  };
  const point = {
    row: "x",
    column: "y",
    row_label: "X",
    column_label: "Y",
    members: 2,
    weight: 2,
    row_members: 4,
    column_members: 22,
    total: 31,
    row_total: 4,
    column_total: 22,
    row_proportion: 0.5,
    column_proportion: 2 / 22,
    joint_proportion: 2 / 31,
    qualifications: {},
  };
  const sample = {
    sample_ref: "sample:abc",
    unit: "original_language",
    count: 31,
    columns: { a: { name: "甲" }, b: { name: "乙" } },
    selected_cell: point,
  };
  const queries: Record<string, unknown>[] = [];
  vi.mocked(request).mockImplementation(async (_, init) => {
    const query = JSON.parse(String(init?.body));
    queries.push(query);
    if (query.view === "members")
      return {
        ...sample,
        members: [{ language_name: query.offset ? "末页" : "首页" }],
        member_indices: [query.offset ? 28 : 3],
        in_cell: [query.offset === 0],
      };
    if (query.view === "table")
      return {
        ...sample,
        table: {
          axes: target.axes,
          cells: [point],
          row_labels: { x: "X" },
          column_labels: { y: "Y" },
        },
      };
    return {
      target: query,
      title: "共同样本",
      original: {},
      uses: [],
      inputs: [],
    };
  });
  render(
    <CommonSampleDialog
      research="r"
      sampleRef={sample.sample_ref}
      focus={target}
      close={vi.fn()}
    />,
  );
  const button = (name: RegExp | string) =>
    screen.getByRole("button", { name });
  expect(
    (await screen.findByRole("button", { name: /行内.*2 \/ 4/ })).getAttribute(
      "aria-pressed",
    ),
  ).toBe("true");
  fireEvent.click(button(/列内.*2 \/ 22/));
  fireEvent.click(button("查看完整分母"));
  expect(await screen.findByText("首页")).toBeTruthy();
  expect(queries.at(-1)).toMatchObject({
    metric: "column_proportion",
    column_ids: target.axes,
    cell: target.cell,
    member_scope: "denominator",
  });
  expect(screen.getByText("是")).toBeTruthy();
  fireEvent.click(button("下一页"));
  expect(await screen.findByText("末页")).toBeTruthy();
  expect(screen.getByText("否")).toBeTruthy();
  expect(queries.at(-1)).toMatchObject({ offset: 20 });
  fireEvent.click(button("查看原记录"));
  expect(queries.at(-1)).toMatchObject({
    id: sample.sample_ref,
    sample_reading: { member_index: 28 },
  });
  fireEvent.click(screen.getAllByRole("button", { name: /关闭/ }).at(-1)!);
  fireEvent.click(button(/全部共同观察.*2 \/ 31/));
  await screen.findByText("首页");
  expect(queries.at(-1)).toMatchObject({
    offset: 0,
    metric: "joint_proportion",
  });
  const receive = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, receive, { once: true });
  fireEvent.click(button(/用这个占比继续讨论/));
  expect(receive.mock.calls[0][0].detail.selectionLabel).toBe("2 / 31　全表占比　X × Y");
  expect(receive.mock.calls[0][0].detail.references).toEqual([
    {
      kind: "common_sample",
      sample_ref: sample.sample_ref,
      sample_reading: { ...target, metric: "joint_proportion" },
    },
  ]);
});

it("reopens a joint design with its own weighting and separates counts across units", async () => {
  const joint = {
    sample_ref: "sample:joint",
    weighting: "equal_language",
    unit: "language_society_pair",
    members: 4,
    languages: 3,
    societies: 4,
  };
  const comparison = {
    joint,
    uses: [
      {
        ...joint,
        label: "单项",
        sample_ref: "sample:own",
        unit: "original_language",
        members: 12,
        relative_to_joint: { comparison: "different_unit_or_anchor" },
      },
      {
        ...joint,
        label: "两项",
        members: 6,
        sample_ref: "sample:both",
        relative_to_joint: {
          comparison: "same_unit",
          retained: 4,
          only_in_use: 2,
          only_in_joint: 0,
          retained_reweighted: 2,
        },
      },
    ],
  };
  vi.mocked(request).mockImplementation(async (url, options) => {
    if (String(url).endsWith("samples/form")) {
      expect(JSON.parse(String(options?.body))).toEqual({
        mode: "read",
        design_ref: "design:test",
      });
      return comparison;
    }
    const info = JSON.parse(String(options?.body));
    expect(info.weighting).toBe("equal_language");
    return {
      sample_ref: info.sample_ref,
      columns: { a: { name: "材料甲" } },
      unit:
        info.sample_ref === "sample:joint" ? joint.unit : "original_language",
      count: 12,
      members: [],
      language_count: 12,
      formation: { stages: [] },
    };
  });
  render(
    <CommonSampleDialog
      sampleRef="sample:joint"
      research="r"
      close={vi.fn()}
      designRef="design:test"
      focus={{ weighting: "equal_language" }}
    />,
  );
  expect(await screen.findByText(/计数单位或配对依据不同/)).toBeTruthy();
  expect(screen.getByText(/保留 4，退出 2/).textContent).toContain(
    "保留的配对中有 2 对权重改变",
  );
  fireEvent.click(
    screen.getByRole("button", { name: "查看单项单独可用的样本" }),
  );
  expect(await screen.findByText("12")).toBeTruthy();
});

it("keeps the two WALS contrast arms as the denominator when switching to the remaining groups", async () => {
  const counts = (n: number) => ({
    units: n, joint: n, languages: n, societies: 0, repeated_languages: 0, largest_language_contribution: 1,
  });
  vi.mocked(request).mockImplementation(async (url, options) => {
    if (!url.includes("/diagnose")) return { sample_ref: "wals", columns: {}, count: 472 };
    const { audit } = JSON.parse(String(options?.body));
    return {
      base: counts(196), selected: counts(audit.complement ? 151 : 45),
      columns: { "wals:13A": { name: "Tone", measurement_id: "wals:13A" } },
      atlas: { points: [], nodes: {} }, rows: [], shared_measurements: [], patterns: [], base_patterns: [],
    };
  });
  const { container } = render(
    <CommonSampleDialog sampleRef="wals" research="r" close={vi.fn()} focus={{
      weighting: "members",
      audit: {
        base: "joint", complement: false, by: ["wals_family", "wals_macroarea"],
        group: ["Niger-Congo", "Africa"], outcome: "wals:12A",
        contrast: { column_id: "wals:13A", codes: ["13A-2", "13A-3"] },
      },
    }} />,
  );
  const basis = "对照只计入 WALS 13A 的 13A-2（参照）和 13A-3（比较）。";
  expect(await screen.findByText(basis)).toBeTruthy();
  const summary = () => container.querySelector(".audit-insight")!.textContent;
  expect(summary()).toContain("Niger-Congo、Africa");
  expect(summary()).toContain("45 / 196 条");
  fireEvent.click(screen.getByRole("button", { name: "查看其余记录" }));
  expect(await screen.findByText(/除去「Niger-Congo、Africa」后/)).toBeTruthy();
  expect(summary()).toContain("151 / 196 条");
  expect(screen.getByText(basis)).toBeTruthy();
});

it("keeps diagnostic identity when viewing a complement and asking about it", async () => {
  const take = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, take, { once: true });
  vi.mocked(request).mockImplementation(async (url, options) => {
    if (!url.includes("/diagnose"))
      return { sample_ref: "s", columns: {}, count: 1 };
    const { audit } = JSON.parse(String(options?.body));
    const point = {
      label: "Lamenu",
      id: "r",
      path: ["path"],
      positions: { language: [165, -15] },
    };
    const total = {
      units: 3,
      joint: 2,
      languages: 2,
      societies: 3,
      repeated_languages: 1,
      largest_language_contribution: 2,
    };
    return {
      base: total,
      selected: audit.complement
        ? { ...total, units: 2, joint: 1, societies: 2, language_object_levels: { dialect: 1, unknown: 1 } }
        : { ...total, units: 1, joint: 1, languages: 1, societies: 1 },
      columns: {},
      atlas: {
        points: [{ ...point, selected: !audit.complement }],
        nodes: { path: "Oceanic" },
      },
      rows: [
        {
          id: "r",
          label: audit.complement ? "另一对" : "Lamenu 与 Epi",
          causes: [],
          original: { materials: {} },
        },
      ],
      shared_measurements: [],
      patterns: [],
      base_patterns: [
        { pattern: { connection: "connected", unavailable: [] }, units: 2 },
      ],
    };
  });
  render(
    <CommonSampleDialog
      sampleRef="s"
      research="r"
      close={vi.fn()}
      focus={{
        weighting: "members",
        audit: { base: "corresponding", site_indices: [2], complement: false },
      }}
    />,
  );
  expect(await screen.findByText("Lamenu 与 Epi")).toBeTruthy();
  expect(vi.mocked(request).mock.calls.every(([url]) => url.includes("/diagnose"))).toBe(true);
  expect(screen.getByText("1 个语言侧对象、1 个社会，其中 1 条共同可用")).toBeTruthy();
  expect(JSON.parse(String(vi.mocked(request).mock.calls.find(([url]) => url.includes("/diagnose"))?.[1]?.body))).toMatchObject({
    sample_ref: "s",
    audit: { base: "corresponding", site_indices: [2], complement: false },
  });
  fireEvent.click(screen.getByRole("button", { name: "查看其余记录" }));
  expect(await screen.findByText("另一对")).toBeTruthy();
  expect(screen.getByText("2 个语言侧对象（方言 1、层级未明 1）、2 个社会，其中 1 条共同可用")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /用这组选区继续研究/ }));
  expect(take.mock.calls[0][0].detail.intent).toBe("ask");
  expect(take.mock.calls[0][0].detail.references[0]).toEqual({
    kind: "common_sample",
    sample_ref: "s",
    sample_reading: {
      weighting: "members",
      audit: { base: "corresponding", site_indices: [2], complement: true },
    },
  });
});

it("asks about an observed zero at the selected pair without making a gap citable or closing the sample", async () => {
  const take = vi.fn(), close = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, take, { once: true });
  const counts = {units: 802, joint: 731, languages: 679, societies: 802};
  const focus = { base: "corresponding" as const, site_indices: [536], complement: false };
  vi.mocked(request).mockImplementation(async (_url, options) => {
    const { audit } = JSON.parse(String(options?.body));
    const filtered = audit.members?.length === 3;
    return {
      unit: "language_society_pair", base: counts,
      selected: {units: filtered ? 3 : 1, joint: filtered ? 2 : 0, languages: 1, societies: filtered ? 3 : 1},
      columns: {x: {name: "语法", measurement_id: "grambank:GB051"}},
      atlas: {points: [], nodes: {}}, shared_measurements: [], patterns: [], base_patterns: [],
      pairing_context: {lost: 0, retained: 1, retained_sites: [536], lost_sites: [],
        repeated: {a: {joint: 2, members: ["one", "two", "three"]}}},
      rows: [{
        id: "one", language_key: "a", label: "Akan → Akyem",
        causes: [{column_id: "y", reason: "source_missing"}],
        original: {materials: {
          x: {object_keys: ["a"], records: [{kind: "original", object_key: "a",
            observation_id: "GB051-akan1250", location, raw_code: 0}]},
          y: {object_keys: ["b"], records: [{kind: "gap", object_key: "b", location}]},
        }},
      }],
    };
  });
  render(<CommonSampleDialog research="r" sampleRef="s" close={close}
    focus={{weighting: "members", audit: focus}} />);
  fireEvent.click(await screen.findByText("查看同一语言的 3 对"));
  expect(await screen.findByText(/其中 2 对共同可用/)).toBeTruthy();
  fireEvent.click(screen.getByText("返回上一步"));
  fireEvent.click(await screen.findByText("查看来源记录"));
  expect(screen.getByText("原始编码：0")).toBeTruthy();
  expect(screen.getByRole("button", {name: /核对原注与出处/})).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: /就这条提问/}));
  expect(take.mock.calls[0][0].detail).toMatchObject({intent: "ask", references: [{
    kind: "common_sample", sample_ref: "s", sample_reading: {weighting: "members", audit: focus},
    source_record: {column_id: "x", object_key: "a", observation_id: "GB051-akan1250", ordinal: 37},
  }]});
  expect(close).not.toHaveBeenCalled();
});

it("loads only the requested member's geography and distinguishes inherited grafts from original leaves", async () => {
  const sample = {
    sample_ref: "sample:frozen/exact_glottocode",
    columns: {
      w: { unit: "original_language_record" },
      g: { unit: "original_language_record" },
    },
    unit: "language_society_pair",
    count: 1,
    members: [
      {
        language_name: "语言甲",
        society_name: "社会乙",
        society_key: "dplace:ea:Ie26",
        language_key: "wals:abc",
        object_keys: { w: "wals:abc", g: "grambank:abcd1234" },
      },
    ],
  };
  const queries: unknown[] = [];
  vi.mocked(request).mockImplementation(async (_path, options) => {
    const query = JSON.parse(String(options?.body));
    if (query.view === "members") return sample;
    queries.push(query);
    const direct = query.column_id === "g";
    return {
      relationships: {
        object: {
          object_id: query.object_key,
          geography: {
            latitude: "-6",
            longitude: "146",
            coordinate_status: "valid",
            reference_id: "autotyp:848",
            area: "Interior New Guinea",
            assignment_method: "nearest_reference_point",
          },
          language_reference: { inherited_from: direct ? null : "pare0001" },
          evidence: {
            tied_reference_points: [
              {
                reference_id: "autotyp:2391",
                name: "Rawa",
                area: "N Coast New Guinea",
                distance_km: 18.925058,
              },
              {
                reference_id: "autotyp:848",
                name: "Agarabi",
                area: "Interior New Guinea",
                distance_km: 18.925058,
              },
            ],
            lineage: [
              { glottocode: "pare0001", name: "父语言" },
              { glottocode: "abcd1234", name: "方言" },
            ],
            edge_matches: direct ? [{ node_id: "STATE_0:9" }] : [],
            reference: direct
              ? { kind: "exact_leaf", reference_id: "edge:STATE_0:9" }
              : { kind: "grafted_leaf", reference_id: "graft:pare0001" },
          },
        },
      },
    };
  });
  render(
    <CommonSampleDialog
      research="r"
      sampleRef={sample.sample_ref}
      close={() => {}}
    />,
  );
  const society = await screen.findByRole("button", {
    name: "社会乙，查看地区与谱系",
  });
  expect(queries).toEqual([]);
  fireEvent.click(society);
  expect(await screen.findByText("2 个等距参照点")).toBeTruthy();
  expect(screen.getByText("社会原记录的位置")).toBeTruthy();
  expect(screen.getByText("该社会所关联语言的 Glottolog 分类路径")).toBeTruthy();
  expect(screen.getByText("已选").parentElement?.textContent).toContain(
    "Agarabi（autotyp:848）",
  );
  expect(screen.getByText(/Rawa.*18.925 公里/)).toBeTruthy();
  expect(queries).toEqual([
    {
      sample_ref: sample.sample_ref,
      view: "relationships",
      object_key: "dplace:ea:Ie26",
    },
  ]);
  const dialog = screen.getByRole("dialog", { name: "地区与谱系" });
  fireEvent.click(within(dialog).getByRole("button", { name: /关闭/ }));
  fireEvent.click(
    screen.getByRole("button", { name: "语言甲，查看地区与谱系" }),
  );
  expect(await screen.findByText(/继承自 pare0001.*补枝树叶/)).toBeTruthy();
  expect(screen.getByText("语言原记录的位置")).toBeTruthy();
  expect(screen.queryByText("关联语言的谱系参照")).toBeNull();
  expect(
    screen.getByText(/父语言（pare0001） › 方言（abcd1234）/),
  ).toBeTruthy();
  fireEvent.change(screen.getByLabelText("语言来源记录"), {
    target: { value: "1" },
  });
  expect(
    await screen.findByText(/直接匹配 EDGE 原树叶 STATE_0:9/),
  ).toBeTruthy();
  expect(screen.queryByText(/继承自/)).toBeNull();
  expect(queries.slice(1)).toEqual([
    {
      sample_ref: sample.sample_ref,
      view: "relationships",
      object_key: "wals:abc",
      column_id: "w",
    },
    {
      sample_ref: sample.sample_ref,
      view: "relationships",
      object_key: "grambank:abcd1234",
      column_id: "g",
    },
  ]);
});
