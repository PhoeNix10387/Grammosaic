// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "../shared/api/client";
import type { components } from "../shared/api/generated";
import type { TableActions } from "./TableBrowser";
import type { SavedSample } from "./tableInputs";
import { TableUses } from "./TableUses";

type S = components["schemas"];
const ref = "sample:opaque-id";
const subset = ref + "/exact_glottocode";
const sample: SavedSample = {
  sample_ref: ref,
  unit: "language_society_pair",
  count: 530,
  language_count: 447,
  society_count: 530,
  exact_count: 409,
  exact_language_count: 397,
  counterfactual: false,
  columns: [
    {
      id: "col",
      measurement_id: "grambank:GB043",
      name: "名词双数",
      unit: "language",
    },
  ],
  matching: {
    selection: "explicit",
    language_source: "grambank",
    population_id: "p",
    matching_id: "p",
    society_collection_id: "ea",
  },
};
const derived: SavedSample = {
  ...sample,
  sample_ref: ref + "-new",
  columns: [
    { id: "other", measurement_id: "wals:81A", name: "语序", unit: "language" },
  ],
};
const analysis = "analysis:hidden";
const table = { run_id: "first", artifact_name: "detail.csv" };
const reading: S["SampleReading"] = {
  weighting: "members",
  audit: {
    base: "joint",
    complement: true,
    codes: [{ column_id: "col", codes: ["GB043-0"] }],
  },
};
function run(
  title: string,
  inputs: S["SampleInput"][],
  overrides: Partial<S["SampleRun"]> = {},
): S["SampleRun"] {
  return {
    analysis_id: analysis,
    run_id: title,
    title,
    status: "succeeded",
    inputs,
    ...overrides,
  };
}
const base: S["SampleInput"] = {
  sample_ref: ref,
  kind: "common_sample",
  name: "pairs",
  weighting: "members",
  selected_rows: 530,
  outputs: [{ name: "detail.csv" }],
};
function actions(): TableActions {
  return {
    research: "study",
    refresh: "one",
    browse: vi.fn(),
    apply: vi.fn(),
    open: vi.fn(),
    canApply: false,
  };
}
const toggle = () =>
  fireEvent.click(screen.getByRole("button", { name: "来源与用途" }));
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("separates shared input, exact subset, mount-only and attachment with no run", async () => {
  const links: S["SampleLinks"] = {
    analyses: [
      {
        analysis_id: analysis,
        title: "按语言计权",
        attached_refs: [],
        questions: [
          {
            question_id: "q1",
            text: "重复计数有何影响？",
            role: "check",
            purpose: "复核逐对结果",
          },
          {
            question_id: "q2",
            text: "配对范围有何影响？",
            role: "reference",
            purpose: "作为严格配对的起点",
            table,
          },
        ],
      },
      {
        analysis_id: "attached",
        title: "只登记关联",
        attached_refs: [ref],
        questions: [],
      },
      {
        analysis_id: "unrelated",
        title: "同名前缀的其他研究表",
        attached_refs: [derived.sample_ref],
        questions: [],
      },
    ],
    runs: [
      run("按配对", [base], { run_id: "first" }),
      run("按语言", [{ ...base, weighting: "equal_language" }]),
      run("只保留同码", [
        {
          ...base,
          sample_ref: subset,
          weighting: "equal_language",
          selected_rows: 409,
        },
      ]),
      run("仅提供文件", [{ ...base, outputs: [] }], { analysis_id: null }),
      run("无关运行", [{ ...base, sample_ref: derived.sample_ref }]),
    ],
  };
  const api = vi.spyOn(client, "request").mockResolvedValue(links);
  const current = actions();
  render(<TableUses sample={sample} actions={current} />);
  expect(api).not.toHaveBeenCalled();
  toggle();
  await screen.findByText("2 次计算注明直接使用原表");
  expect(api).toHaveBeenCalledWith(
    "/researches/study/materials/uses",
    expect.objectContaining({ signal: expect.any(AbortSignal) }),
  );
  expect(screen.getByText("分析关联了原表，没有查到相关运行")).toBeTruthy();
  expect(screen.getByText("仅挂载")).toBeTruthy();
  expect(
    screen.getByText("仅精确匹配，按语言条目等权", { selector: "summary span" }),
  ).toBeTruthy();
  expect(screen.queryByText(/无关运行|同名前缀/)).toBeNull();
  expect(screen.getAllByText("按语言计权")).toHaveLength(1);
  expect(screen.getByText("2 个问题共用这项分析")).toBeTruthy();
  expect(screen.getByText("复核")).toBeTruthy();
  expect(screen.getByText("比较起点")).toBeTruthy();
  expect(document.body.textContent).not.toContain(ref);
  for (const [name, target] of [
    ["原表，530 对，447 种语言", { kind: "sample", id: ref }],
    ["仅精确匹配，409 对，397 种语言", { kind: "sample", id: subset }],
    ["按语言计权", { kind: "analysis", id: analysis }],
    ["重复计数有何影响？", { kind: "question", id: "q1" }],
    ["复核逐对结果", { kind: "analysis", id: analysis, questionId: "q1" }],
    [
      "作为严格配对的起点",
      { kind: "analysis", id: analysis, questionId: "q2" },
    ],
  ] as const) {
    fireEvent.click(screen.getByRole("button", { name }));
    expect(current.browse).toHaveBeenLastCalledWith(target);
  }
  fireEvent.click(
    within(screen.getByText("本题指定")).getByRole("button", {
      name: "detail.csv",
    }),
  );
  expect(current.browse).toHaveBeenLastCalledWith({
    kind: "run",
    id: "first",
    artifact: "detail.csv",
  });
  fireEvent.click(screen.getByText("按语言"));
  fireEvent.click(
    within(screen.getByText("按语言").closest("details")!).getByRole("button", {
      name: "detail.csv",
    }),
  );
  expect(current.browse).toHaveBeenLastCalledWith({
    kind: "run",
    id: "按语言",
    artifact: "detail.csv",
  });
  fireEvent.click(screen.getByText("只保留同码"));
  fireEvent.click(
    screen.getByRole("button", { name: "仅精确匹配，按语言条目等权" }),
  );
  expect(current.browse).toHaveBeenLastCalledWith({
    kind: "sample",
    id: subset,
    reading: { weighting: "equal_language" },
  });
  expect(api).toHaveBeenCalledTimes(1);
  expect(current.apply).not.toHaveBeenCalled();
});

it("reopens each original reading without assigning either weight to the later run", async () => {
  const cell: S["SampleReading"] = {
    weighting: "equal_language",
    axes: ["col", "group"],
    cell: ["GB043-1", "EA076-1"],
    metric: "column_proportion",
  };
  const pairs: S["SampleReading"] = { ...cell, weighting: "members" };
  const links: S["SampleLinks"] = {
    runs: [
      run("原始计算", [
        { ...base, sample_reading: pairs },
        { ...base, name: "weighted", weighting: cell.weighting, sample_reading: cell },
      ], { run_id: "first" }),
      run("再次筛选", [{
        sample_ref: ref,
        kind: "artifact",
        name: "merged",
        source: table,
        outputs: [{ name: "stdout" }],
        origins: [
          { run_id: "first", name: "pairs" },
          { run_id: "first", name: "weighted" },
        ],
      }]),
    ],
  };
  vi.spyOn(client, "request").mockResolvedValue(links);
  const current = actions();
  render(<TableUses sample={sample} actions={current} />);
  toggle();
  const runHeader = await screen.findByText("再次筛选");
  expect(runHeader.textContent).toBe("再次筛选经中间表");
  fireEvent.click(runHeader);
  const section = within(runHeader.closest("details")!);
  fireEvent.click(section.getByText("回查原输入（2）"));
  fireEvent.click(section.getByRole("button", { name: /GB043-1 × EA076-1.*每对等权/ }));
  expect(current.browse).toHaveBeenLastCalledWith({ kind: "sample", id: ref, reading: pairs });
  fireEvent.click(section.getByRole("button", { name: /按语言条目等权.*GB043-1 × EA076-1/ }));
  expect(current.browse).toHaveBeenLastCalledWith({ kind: "sample", id: ref, reading: cell });
  fireEvent.click(section.getByRole("button", { name: "detail.csv" }));
  expect(current.browse).toHaveBeenLastCalledWith({
    kind: "run", id: "first", artifact: "detail.csv",
  });
});

it("keeps materialized ranges, declared subsets, audited filters and upstream files separate", async () => {
  const links: S["SampleLinks"] = {
    runs: [
      run(
        "重选原表",
        [
          {
            sample_ref: ref,
            kind: "artifact",
            name: "subset",
            source: table,
            selected_rows: 2,
            outputs: [{ name: "stdout", selected_rows: 1 }],
          },
          {
            sample_ref: ref,
            kind: "artifact",
            name: "totals",
            source: { run_id: "second", artifact_name: "summary.csv" },
            outputs: [],
          },
          {
            ...base,
            name: "选区",
            sample_reading: reading,
            selected_rows: 17,
            outputs: [{ name: "report.csv", source_rows_column: "rows" }],
          },
          { ...base, sample_ref: derived.sample_ref, name: "无关输入" },
        ],
        {
          run_id: "second",
          sample_selection: "只读第二行",
          weighting: "以语系为单位",
        },
      ),
      run("参考资料", [{ sample_ref: ref, kind: "value", name: "input.json" }]),
      run("配对试算", [
        {
          sample_ref: ref,
          kind: "pairing_scenario",
          name: "被比较方案",
          scenario_ref: "choice",
          outputs: [{ name: "result.csv", pairing_side: "scenario" }],
        },
      ]),
    ],
  };
  vi.spyOn(client, "request").mockResolvedValue(links);
  const current = actions();
  render(<TableUses sample={sample} actions={current} />);
  toggle();
  fireEvent.click(await screen.findByText("重选原表"));
  expect(screen.queryByText(/直接使用原表|无关输入/)).toBeNull();
  for (const text of [
    "2 行",
    "取其中 1 行",
    "本次中间表",
    "上游产物",
    "仅引用",
    "17 行",
    "按 rows 列回查原行",
    "筛选说明 只读第二行",
    "计权说明 以语系为单位",
  ])
    expect(screen.getByText(text)).toBeTruthy();
  fireEvent.click(screen.getByText("detail.csv"));
  expect(current.browse).toHaveBeenLastCalledWith({
    kind: "run",
    id: "first",
    artifact: "detail.csv",
  });
  fireEvent.click(screen.getByText("标准输出"));
  expect(current.browse).toHaveBeenLastCalledWith({
    kind: "run",
    id: "second",
  });
  fireEvent.click(screen.getByText("report.csv"));
  expect(current.browse).toHaveBeenLastCalledWith({
    kind: "run",
    id: "second",
    artifact: "report.csv",
  });
  fireEvent.click(
    screen.getByRole("button", { name: /其余记录.*Grambank GB043.*GB043-0/ }),
  );
  expect(current.browse).toHaveBeenLastCalledWith({
    kind: "sample",
    id: ref,
    reading,
  });
  fireEvent.click(screen.getByText("配对试算", { selector: "summary" }));
  fireEvent.click(screen.getByRole("button", { name: "配对试算" }));
  expect(current.browse).toHaveBeenLastCalledWith({
    kind: "sample",
    id: ref,
    scenario: "choice",
  });
});

it("reads links once across expanded rows and follows reuse in either direction", async () => {
  const links: S["SampleLinks"] = {
    reuse: [
      {
        sample_ref: derived.sample_ref,
        from_ref: ref,
        scenario_ref: "adopted",
      },
    ],
    designs: [
      {
        sample_ref: ref,
        joint_ref: derived.sample_ref,
        question_id: "qa",
        question_version: 3,
        design_ref: "v",
        use: "研究对象",
        weighting: "members",
      },
    ],
    citations: [
      {
        record_id: "judgment",
        title: "核对缺口",
        status: "pending",
        role: "evidence",
        sample_ref: ref,
        target_reading: reading,
      },
    ],
  };
  const api = vi.spyOn(client, "request").mockResolvedValue(links);
  const current = actions();
  const samples = [sample, derived];
  render(
    <>
      {samples.map((sample) => (
        <TableUses
          key={sample.sample_ref}
          sample={sample}
          samples={samples}
          actions={current}
        />
      ))}
    </>,
  );
  const [first, second] = screen.getAllByRole("button", { name: "来源与用途" });
  fireEvent.click(first);
  fireEvent.click(second);
  await screen.findByText("配对来自");
  expect(screen.getByText("沿用本表配对")).toBeTruthy();
  const [orig, next] = screen.getAllByRole("region");
  fireEvent.click(within(orig).getByRole("button", { name: /^WALS 81A/ }));
  expect(current.browse).toHaveBeenLastCalledWith({
    kind: "sample",
    id: derived.sample_ref,
  });
  fireEvent.click(
    within(next).getByRole("button", { name: /^Grambank GB043/ }),
  );
  expect(current.browse).toHaveBeenLastCalledWith({ kind: "sample", id: ref });
  fireEvent.click(within(next).getByText("查看改配方案"));
  expect(current.browse).toHaveBeenLastCalledWith({
    kind: "sample",
    id: ref,
    scenario: "adopted",
  });
  fireEvent.click(within(orig).getByText(/研究记录中的引用/));
  fireEvent.click(
    within(orig).getByRole("button", { name: "样本核查的其余记录" }),
  );
  expect(current.browse).toHaveBeenLastCalledWith({
    kind: "sample",
    id: ref,
    reading,
  });
  expect(screen.getByText("待复核")).toBeTruthy();
  expect(within(next).queryByText(/核对缺口/)).toBeNull();
  fireEvent.click(within(next).getByText(/样本方案中的用途/));
  fireEvent.click(within(next).getByText(/形成时第 3 版/));
  expect(current.browse).toHaveBeenLastCalledWith({
    kind: "question",
    id: "qa",
  });
  fireEvent.click(first);
  fireEvent.click(first);
  expect(api).toHaveBeenCalledTimes(1);
});

it("retries a failed directory read and ignores late links from an earlier revision", async () => {
  let resolve!: (v: S["SampleLinks"]) => void;
  const api = vi
    .spyOn(client, "request")
    .mockRejectedValueOnce(new Error("暂不可读"))
    .mockImplementationOnce(
      () =>
        new Promise((r) => {
          resolve = r;
        }),
    )
    .mockResolvedValue({ runs: [run("新读件", [base])] });
  const current = actions();
  const samples = [sample];
  const { rerender } = render(
    <TableUses sample={sample} samples={samples} actions={current} />,
  );
  toggle();
  fireEvent.click(await screen.findByText("重试读取"));
  rerender(
    <TableUses
      sample={sample}
      samples={samples}
      actions={{ ...current, refresh: "two" }}
    />,
  );
  await screen.findByText("新读件");
  await act(async () => resolve({ runs: [run("过期结果", [base])] }));
  expect(screen.queryByText("过期结果")).toBeNull();
  expect(api).toHaveBeenCalledTimes(3);
});
