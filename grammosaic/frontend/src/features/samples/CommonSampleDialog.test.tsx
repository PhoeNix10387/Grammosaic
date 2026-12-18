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
                      { id: "original:37", observation_id: "obs:37", location },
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

  fireEvent.click(screen.getByRole("button", { name: "候选总体" }));
  expect(await screen.findByText("材料乙：超出该材料选定的范围")).toBeTruthy();
  const candidate = screen.getByRole("table", { name: "候选总体的成员" });
  fireEvent.click(within(candidate).getByText("查看来源记录"));
  expect(within(candidate).getByText("obs:37")).toBeTruthy();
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
      selected: { ...total, units: audit.complement ? 2 : 1 },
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
  fireEvent.click(screen.getByRole("button", { name: "查看其余记录" }));
  expect(await screen.findByText("另一对")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /用这组选区继续研究/ }));
  expect(take.mock.calls[0][0].detail.references[0]).toEqual({
    kind: "common_sample",
    sample_ref: "s",
    sample_reading: {
      weighting: "members",
      audit: { base: "corresponding", site_indices: [2], complement: true },
    },
  });
});
