// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  codeApi,
  type CodeArtifact,
  type ScientificReading,
} from "../../shared/api/code";
import { ScientificReadingPanel } from "./ScientificReadingPanel";
import { csvRows } from "./csvRows";

function serveRows(csv: string) {
  const [columns, ...rows] = csvRows(csv);
  return vi.spyOn(codeApi, "table").mockImplementation(async (_, __, ___, query) => {
    const indices = query.row_indices ?? rows.map((_, i) => i);
    return {
      columns, row_indices: indices, rows: indices.map(i => rows[i]), sha256: query.sha256,
      total_rows: rows.length, count: indices.length, offset: 0, deferred: [],
    };
  });
}
import { predictionAxis, ResultNumbers, ScientificDetail } from "./ScientificDetail";

it("shows routine solver notes without a warning and keeps the exact diagnostic accessible", () => {
  const open = vi.fn();
  const source = {role: "diagnostic", run_id: "r", artifact_name: "fit-diagnostics.json", sha256: "s"};
  const signal = {affects: "calculation", severity: "note", message: "求解完成", source};
  const item = {
    source, position: 0, kind: "prediction", key: "x", label: "预测", values: {},
    fields: {}, references: [], diagnostics: [signal], relations: [],
  };
  const view = render(<ScientificDetail item={item} open={open}/>);
  expect(screen.getByText(/求解完成/).className).toBe("scientific-note");
  const warning = {...signal, severity: "warning", message: "未取得完整的求解状态"};
  view.rerender(<ScientificDetail item={{...item, diagnostics: [warning]}} open={open}/>);
  expect(screen.getByText(/未取得完整/).className).toBe("scientific-limitation");
  fireEvent.click(screen.getByRole("button", {name: "查看核查依据"}));
  expect(open).toHaveBeenCalledWith(source);
});

it("explains a failed calculation once and preserves separate interval problems", () => {
  const source = {role: "diagnostic", run_id: "r", artifact_name: "fit-diagnostics.json", sha256: "s"};
  const item = {
    source, position: 0, kind: "diagnostic", key: "x", label: "预测", values: {},
    fields: {}, references: [], relations: [], point_status: "not_estimable", interval_status: "unavailable",
    diagnostics: [{affects: "calculation", severity: "error", message: "模型求解失败", source}],
  };
  const view = render(<><ResultNumbers item={item} summary/><ScientificDetail item={item}/></>);
  expect(screen.getByText("计算失败")).toBeTruthy();
  expect(screen.getAllByText(/模型求解失败/)).toHaveLength(1);
  expect(screen.queryByText(/无法估计|区间不可用/)).toBeNull();
  view.rerender(<ScientificDetail item={{...item, kind: "prediction", point_status: "reported", values: {point: 0.5}, diagnostics: []}}/>);
  expect(screen.getByText("0.5")).toBeTruthy();
  expect(screen.getByText("区间不可用")).toBeTruthy();
});

it("opens the bound comparable or untested records, never selecting by a matching count", () => {
  const open = vi.fn();
  const source = {role: "original", run_id: "r", artifact_name: "s.csv", sha256: "s"};
  const compared = {...source, role: "denominator", row_indices: [5, 8]};
  const heldBack = {...source, role: "untested", row_indices: [1, 3]};
  const item = {
    source, position: 1, kind: "validation", key: "v", label: "预测",
    values: {units: 5, supported: 2, not_tested: 2}, fields: {}, references: [],
    diagnostics: [], relations: [heldBack, compared],
  };
  const view = render(<ScientificDetail item={item} open={open}/>);
  fireEvent.click(screen.getByRole("button", {name: /两种方法均可比较的 2 条/}));
  expect(open).toHaveBeenLastCalledWith(compared);
  fireEvent.click(screen.getByRole("button", {name: /未参与检验的 2 条/}));
  expect(open).toHaveBeenLastCalledWith(heldBack);
  view.rerender(<ScientificDetail item={{...item, relations: [heldBack]}} open={open}/>);
  expect(screen.queryByRole("button", {name: /两种方法均可比较/})).toBeNull();
});

it("compares only like predictions and preserves all denominator meanings and limitations", async () => {
  const base = {
    source: { role: "original", run_id: "run", artifact_name: "scores.json", sha256: "a" },
    kind: "validation", target: "居处", unit: "平均误差减少量",
    method: "参照为训练样本中的比例", contrast: "预测误差减少了多少？",
    scope: "未必适用于原本缺测的对象。", references: [], relations: [], diagnostics: [],
    fields: { point: "improvement" },
    labels: { supported: "可以比较", test: "实际留出" },
  };
  const items: ScientificReading["items"] = [
    { ...base, key: "same", label: "同一语系", position: 0,
      values: { units: 731, supported: 638, test: 638, baseline_paired: 0.513, loss_paired: 0.506, point: 0.007 } },
    { ...base, key: "other", label: "新语系", position: 1,
      values: { units: 731, supported: 731, test: 731, baseline_paired: 0.542, loss_paired: 0.545, point: -0.003 } },
  ];
  expect(predictionAxis(items)?.limit).toEqual(0.007);
  for (const change of [{method: "另一种参照"}, {unit: "比例"}, {target: "其他目标"},
    {values: {...items[1].values, point: 0.003}}, {point_status: "not_estimable"}]) {
    expect(predictionAxis([items[0], {...items[1], ...change}])).toBeUndefined();
  }
  vi.spyOn(codeApi, "results").mockResolvedValue({
    name: "check.science.json", title: "居处", run_id: "run", items, unassigned: [], unreadable: [],
  });
  render(<ScientificReadingPanel researchId="s" runId="run"
    artifact={{ name: "check.science.json", url: "/download" } as CodeArtifact} />);
  const entry = await screen.findByRole("article");
  expect(entry.textContent).toContain("误差减少 0.007");
  expect(entry.textContent).toContain("731 个目标中，638 个");
  expect(entry.querySelector("details")?.open).toBe(false);
  expect(entry.querySelector("details")?.textContent).not.toContain("未必适用于");
  fireEvent.click(screen.getByText("核查比较依据"));
  expect(screen.getByText("实际留出").nextElementSibling?.textContent).toEqual("638");
  expect(screen.getByText("可以比较").nextElementSibling?.textContent).toEqual("638");
  fireEvent.click(screen.getByRole("button", {name: /新语系/}));
  expect(screen.getByRole("article").textContent).toContain("误差增加 0.003");
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("preserves diagnostic scope, file order and actual membership across the round trip", async () => {
  const source = {
    role: "original",
    run_id: "run",
    artifact_name: "raw.csv",
    sha256: "a",
    row_indices: [0],
  };
  const common = {
    source,
    kind: "estimate",
    relations: [],
    fields: { point: "odds" },
    references: [],
    diagnostics: [],
  };
  const record: ScientificReading = {
    name: "read.science.json",
    title: "区域比较",
    run_id: "run",
    unreadable: [],
    unassigned: [
      { severity: "warning", affects: "unknown", message: "尚未归属" },
    ],
    items: [
      {
        ...common,
        label: "最大似然",
        key: "separated",
        position: 0,
        values: {},
        point_status: "no_finite_estimate",
        diagnostics: [
          { severity: "warning", affects: "point", message: "完全分离" },
        ],
      },
      {
        ...common,
        label: "同地区和同组",
        key: "conditional",
        position: 1,
        values: { point: "1.09" },
        interval_status: "unsupported",
        calculation_count: 2,
        relations: [
          { ...source, role: "members", row_indices: [2, 0] },
          { role: "calculation", run_id: "run", artifact_name: "terms.json", sha256: "b" },
        ],
      },
    ],
  };
  const read = vi.spyOn(codeApi, "results").mockResolvedValue(record);
  const page = serveRows(
    "Language,odds\nAbc,5\nExcluded,10\nLast,7\n",
  );
  render(
    <ScientificReadingPanel
      researchId="s"
      runId="run"
      artifact={{ name: record.name, url: "/download" } as CodeArtifact}
    />,
  );
  expect(await screen.findByText("完全分离")).toBeTruthy();
  expect(
    within(screen.getByRole("article")).getByText("没有有限估计"),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /同地区和同组/ }));
  expect(screen.getByRole("button", { name: "程序记录的计算明细（2 条贡献记录）" })).toBeTruthy();
  expect(screen.queryByText("完全分离")).toBeNull();
  expect(screen.getByText(/尚未归属/)).toBeTruthy();
  expect(
    within(screen.getByRole("article")).getByText("区间依据不足"),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /参与记录/ }));
  expect(await screen.findByText("Last")).toBeTruthy();
  expect(page).toHaveBeenCalledWith("s", "run", "raw.csv",
    expect.objectContaining({sha256: "a", row_indices: [2, 0]}), expect.any(AbortSignal));
  expect(screen.getByText("Abc")).toBeTruthy();
  expect(screen.queryByText("Excluded")).toBeNull();
  expect(screen.getByRole("link", {name: "下载 raw.csv"})).toBeTruthy();
  expect(screen.getByRole("button", {name: "连同来源下载"})).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "返回逐项结果" }));
  expect(screen.queryByRole("button", {name: "连同来源下载"})).toBeNull();
  expect(
    within(screen.getByRole("article")).getByText("同地区和同组"),
  ).toBeTruthy();
  expect(read).toHaveBeenCalledTimes(1);
});

it("keeps explored extrema separate from known bounds and visits the original gap", async () => {
  const original = {
    role: "original",
    run_id: "run",
    artifact_name: "raw.json",
    sha256: "a",
  };
  const common = {
    kind: "identification",
    source: original,
    fields: {},
    references: [],
    diagnostics: [],
    unit: "个百分点",
    target: "组内差",
    labels: { unknowns: "未知项" },
  };
  const record: ScientificReading = {
    name: "a.science.json",
    title: "归类的影响",
    run_id: "run",
    unreadable: [],
    unassigned: [],
    items: [
      {
        ...common,
        key: "a",
        label: "全部",
        position: 0,
        values: {
          range_status: "可行范围",
          range_lower: -5,
          range_upper: 4,
          unknowns: 1,
        },
        relations: [
          {
            ...original,
            artifact_name: "frame.csv",
            role: "uncertain",
            label: "涉及的原始记录",
            row_indices: [1],
          },
        ],
      },
      {
        ...common,
        key: "b",
        label: "试算",
        position: 1,
        values: {
          range_status: "仅试算所见",
          range_seen_lower: -1,
          range_seen_upper: 4,
        },
        relations: [],
      },
      {
        ...common,
        key: "c",
        label: "没有上限",
        position: 2,
        values: { range_status: "边界信息不足", range_lower: 0 },
        labels: { range_lower: "可行下界" },
        relations: [],
      },
    ],
  };
  vi.spyOn(codeApi, "results").mockResolvedValue(record);
  serveRows("Name,Known\nA,1\nB,\nC,1\n");
  render(
    <ScientificReadingPanel
      researchId="r"
      runId="run"
      artifact={{ name: record.name, url: "/a" } as CodeArtifact}
    />,
  );
  const view = within(await screen.findByRole("article"));
  expect(view.getByText("-5 至 4 个百分点")).toBeTruthy();
  expect(view.getByText("未知项")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "涉及的原始记录" }));
  expect(await screen.findByText("B")).toBeTruthy();
  fireEvent.click(screen.getByText("返回逐项结果"));
  fireEvent.click(screen.getByRole("button", { name: /仅试算所见/ }));
  expect(
    within(screen.getByRole("article")).getByText("-1 至 4 个百分点"),
  ).toBeTruthy();
  expect(screen.getByRole("article").textContent).not.toMatch(
    /可行范围|置信区间/,
  );
  fireEvent.click(screen.getByRole("button", { name: /没有上限/ }));
  expect(
    within(screen.getByRole("article")).getByText("可行下界"),
  ).toBeTruthy();
});

it("keeps the missingness range distinct from sampling uncertainty and restores the scientific source after reading gaps", async () => {
  const source = {
    role: "original",
    run_id: "run",
    artifact_name: "main.json",
    sha256: "z",
  };
  const common = {
    source,
    kind: "society_completion",
    target: "同一批社会所占比例",
    unit: "比例",
    references: [],
    fields: {},
    relations: [],
    diagnostics: [],
  };
  const record: ScientificReading = {
    name: "main.science.json",
    run_id: "run",
    title: "社会资料",
    unreadable: [],
    unassigned: [],
    items: [
      {
        ...common,
        key: "observed",
        position: 0,
        label: "有记载",
        values: {
          point: 0.68034,
          lower: 0.49998455,
          upper: 0.853,
          mass: 0.95,
          observed: 20,
          missing: 2,
          eligible: 22,
        },
        point_status: "reported",
        interval_status: "reported",
      },
      {
        ...common,
        key: "scenario",
        position: 1,
        label: "另一方案",
        values: {
          point: 0.680208,
          completed: 2,
          completed_sets: 20,
          adjustable: 0,
        },
        point_status: "reported",
        interval_status: "unsupported",
      },
      {
        ...common,
        key: "strict",
        position: 2,
        label: "严格可比",
        values: { unsupported: 1 },
        point_status: "not_estimable",
        relations: [
          {
            ...source,
            role: "unsupported",
            label: "没有支持的记录",
            artifact_name: "units.csv",
            row_indices: [1],
          },
        ],
      },
      {
        ...common,
        key: "possible",
        position: 3,
        kind: "identification",
        label: "可能范围",
        values: {
          range_lower: 0.66,
          range_upper: 0.69,
          range_status: "可行范围",
        },
      },
    ],
  };
  vi.spyOn(codeApi, "results").mockResolvedValue(record);
  serveRows(
    "name,observed\nAbc,1\nNoPartner,\n",
  );
  const onReference = vi.fn();
  const { container } = render(
    <ScientificReadingPanel
      researchId="s"
      runId="run"
      onReference={onReference}
      artifact={{ name: record.name, url: "/download" } as CodeArtifact}
    />,
  );
  const button = (name: RegExp | string) =>
    screen.getByRole("button", { name });
  await screen.findByText("社会资料");
  expect(
    screen.getByText(/22 个适用社会中，20 个有记录，2 个缺值/),
  ).toBeTruthy();
  expect(button(/^有记载 ?68\.03% ?已记录 20 \/ 22$/)).toBeTruthy();
  expect(button(/^另一方案 ?68\.02% ?补值 2 个社会，共 20 份情景$/)).toBeTruthy();
  expect(container.querySelector(".completion-interval")).toBeNull();
  expect(container.querySelector(".completion-bound")).toBeTruthy();
  expect(screen.getByText(/95% 区间.*<50.00%/)).toBeTruthy();
  fireEvent.click(button("加入抽样区间"));
  expect(container.querySelectorAll(".completion-interval")).toHaveLength(1);
  fireEvent.click(button(/严格可比/));
  fireEvent.click(button("没有支持的记录"));
  expect(await screen.findByText("NoPartner")).toBeTruthy();
  expect(screen.queryByText("Abc")).toBeNull();
  expect(onReference).toHaveBeenLastCalledWith(
    expect.objectContaining({ artifact_name: "units.csv", row_indices: [1] }),
  );
  fireEvent.click(button("返回逐项结果"));
  expect(onReference).toHaveBeenLastCalledWith({
    kind: "code",
    run_id: "run",
    artifact_name: record.name,
  });
  expect(button("加入抽样区间").getAttribute("aria-pressed")).toBe("true");
  expect(button(/严格可比/).getAttribute("aria-pressed")).toBe("true");
});

it("opens the conditional answer and then only its identified original row", async () => {
  const source = {
    role: "original",
    run_id: "run",
    artifact_name: "checks.json",
    sha256: "a",
    pointer: "/1",
  };
  const record: ScientificReading = {
    name: "checks.science.json",
    run_id: "run",
    title: "查证结果",
    unreadable: [],
    unassigned: [],
    items: [
      {
        kind: "source_check",
        key: "pair",
        position: 0,
        label: "联合查证",
        fields: {},
        unit: "个百分点",
        source,
        values: { newly_decisive: 1, answers: 2, gain: 1.25 },
        references: [],
        diagnostics: [],
        relations: [
          {
            role: "uncertain",
            run_id: "run",
            artifact_name: "source.csv",
            sha256: "b",
            row_indices: [0, 1],
          },
        ],
      },
    ],
  };
  const before = { lower: -2, upper: 2, direction: "unresolved", undefined: 0 };
  const value = {
    facts: [{ key: "x", rows: [1], note: "缺少记录" }],
    cost_unit: "小时",
    detail: {
      checks: [{ name: "原文", cost: 1, keys: ["x"] }],
      before,
      threshold: 0,
      trajectory: [before, before],
      history: [
        { status: "unavailable", source: "书目", note: "原文暂不可用" },
      ],
      outcomes: [
        { ...before, answer: { x: "高" }, lower: 1, direction: "above" },
        { ...before, answer: { x: "低" } },
      ],
    },
  };
  vi.spyOn(codeApi, "results").mockResolvedValue(record);
  const parts = vi
    .spyOn(codeApi, "part")
    .mockImplementation(async (_, __, ___, pointer) => ({
      value: pointer === "/1" ? value : { from: "selected answer" },
    }));
  serveRows(
    "language,code\nOther,1\nTarget,\n",
  );
  render(
    <ScientificReadingPanel
      researchId="s"
      runId="run"
      artifact={{ name: record.name, url: "/download" } as CodeArtifact}
    />,
  );
  expect(await screen.findByText("原文暂不可用")).toBeTruthy();
  expect(screen.getByText("范围未变")).toBeTruthy();
  expect(screen.queryByText(/假设下概率/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /原文 = 高/ }));
  expect(await screen.findByText(/selected answer/)).toBeTruthy();
  expect(
    parts.mock.calls.some((c) => c[3] === "/1/detail/outcomes/0"),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "返回逐项结果" }));
  fireEvent.click(await screen.findByRole("button", { name: "查看原记录" }));
  expect(await screen.findByText("Target")).toBeTruthy();
  expect(screen.queryByText("Other")).toBeNull();
});
