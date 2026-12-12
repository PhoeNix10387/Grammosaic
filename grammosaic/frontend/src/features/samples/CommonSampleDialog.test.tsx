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
      weighting: "language_equal_paired",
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
      close={() => {}}
    />,
  );
  expect(await screen.findByText("英语")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("配对范围"), {
    target: { value: "exact" },
  });
  fireEvent.click(await screen.findByRole("button", { name: "查看样本形成" }));
  expect(screen.getByText("以下显示全部配对的形成过程。")).toBeTruthy();
  const materialStage = await screen.findByRole("button", {
    name: "来源记录 · 材料甲",
  });
  expect(screen.getByText("语言等权合计 1")).toBeTruthy();
  expect(screen.queryByText(/有效率/)).toBeNull();
  expect(
    JSON.parse(String(vi.mocked(request).mock.lastCall?.[1]?.body)),
  ).toEqual({
    sample_ref: "sample:frozen",
    view: "formation",
  });

  fireEvent.click(materialStage);
  expect(await screen.findByText("obs:37")).toBeTruthy();
  expect(screen.getByText('["data",36]')).toBeTruthy();
  expect(
    JSON.parse(String(vi.mocked(request).mock.lastCall?.[1]?.body)),
  ).toEqual({
    sample_ref: "sample:frozen",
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
    sample_ref: "sample:shared", unit: "original_language", count: 2,
    columns: { a: { name: "甲" }, b: { name: "乙" } },
    table: {
      axes: ["a", "b"], row_labels: { x: "X" }, column_labels: { y: "Y", z: "Z", t: "T" },
      cells: [{ row: "x", column: "y", members: 2 }, { row: "x", column: "z", members: 0 }],
    },
    formation: { stages: [
      { stage: "candidate_pairs", unit: "original_language", count: 8 },
      { stage: "joint_usable", unit: "original_language", count: 2 },
    ] },
  });
  render(<CommonSampleDialog research="r" sampleRef="sample:shared" axes={["a","b"]} startWithFormation close={vi.fn()} />);
  expect(await screen.findByText(/未纳入 6 · 有效率 25.0%/)).toBeTruthy();
  expect(screen.getByRole("dialog", { name: "共同样本" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "返回交叉分布" }));
  const table = within(screen.getByRole("table", { name: "甲 × 乙" }));
  expect(table.getAllByRole("cell").map(cell => cell.textContent)).toEqual(["2", "0", "—"]);
});
