// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { syntheticResultValue } from "./syntheticResult.fixture";
import { ModelComparison, ModelComparisonValue } from "./ModelComparison";
import { relationshipApi } from "../../shared/api/relationships";
import { request } from "../../shared/api/client";
import { workspaceApi } from "../../shared/api/workspace";
import type { Study } from "../../shared/study";
import type { components } from "../../shared/api/generated";
vi.mock("../../shared/api/relationships", () => ({
  relationshipApi: { compare: vi.fn() },
}));
vi.mock("../../shared/api/workspace", () => ({
  workspaceApi: { startCommonSample: vi.fn() },
}));
vi.mock("../../shared/api/client", async (original) => ({
  ...(await original<object>()),
  request: vi.fn(),
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
const result = {
  ...syntheticResultValue,
  input: {
    ...syntheticResultValue.input,
    specification: {
      ...syntheticResultValue.input.specification,
      parameters: { phylogeny: null, spatial: null },
      terms: [],
    },
  },
  contrasts: syntheticResultValue.contrasts.map((contrast) => ({
    ...contrast,
    log_odds: { mean: 0, sd: 0.2, median: 0, q025: -0.4, q975: 0.4 },
  })),
};
const value = () =>
  ({
    old: result,
    new: {
      ...result,
      result_id: "new",
      input: { ...result.input, input_id: "new-input" },
    },
    comparable: false,
    reasons: ["社会权重不同"],
    differences: [],
    elpd_new_minus_old: null,
    paired_se: null,
    pointwise: [],
    limitations: ["不能唯 LOOIC 论"],
  }) as unknown as components["schemas"]["ModelComparison"];
it("does not display a score difference when samples differ, preserves separate relationships", () => {
  render(<ModelComparisonValue value={value()} />);
  expect(screen.getByText("同样本条件未确认，见下方评估条件")).toBeTruthy();
  fireEvent.click(screen.getByText("无可比的配对预测分数 · 查看评估条件"));
  expect(screen.getByText("社会权重不同")).toBeTruthy();
  expect(screen.queryByText(/ΔELPD/)).toBeNull();
  expect(screen.getByText("关键关系与不确定性")).toBeTruthy();
});
it("leads with saved changes and relationships, before the prediction assessment", () => {
  const comparison = structuredClone(value());
  comparison.comparable = true;
  comparison.reasons = [];
  comparison.differences = [
    {
      field: "parameters",
      old: { phylogeny: null, spatial: null },
      new: { phylogeny: { sigma: 2, probability: 0.05 }, spatial: null },
    },
    {
      field: "intercept_prior",
      old: { center: -1, sd: 2 },
      new: { center: 0, sd: 2 },
    },
  ];
  render(<ModelComparisonValue value={comparison} />);
  const regions = screen.getAllByRole("region");
  expect(regions.map((region) => region.getAttribute("aria-label"))).toEqual([
    "模型改动与对照条件",
    "关键关系与不确定性",
    "按语言留一预测表现",
  ]);
  expect(
    within(regions[0]).getByText(/谱系 BM启用.*共同截距先验有变化/),
  ).toBeTruthy();
  expect(within(regions[0]).getByText("两侧使用相同的冻结样本")).toBeTruthy();
  expect(within(regions[0]).getByText("3 项关系的对比定义相同")).toBeTruthy();
  const details = within(regions[0]).getByText("查看有变化的保存设置");
  expect(details.parentElement?.hasAttribute("open")).toBe(false);
  fireEvent.click(details);
  const prior = within(regions[0]).getByRole("row", { name: /共同截距先验/ });
  expect(within(prior).getByText("-1")).toBeTruthy();
  expect(within(prior).getByText("0")).toBeTruthy();
});
it("shows paired uncertainty alongside original two estimates without ranking", () => {
  render(
    <ModelComparisonValue
      value={{
        ...value(),
        comparable: true,
        reasons: [],
        elpd_new_minus_old: 2,
        paired_se: 3,
        new: {
          ...value().new,
          loo: {
            status: "complete",
            result: {
              elpd_loo: -12,
              looic: 24,
              p_loo: 3,
              observations: 10,
              draws: 1000,
              seed: 1,
              pareto_k_threshold: 0.7,
              bad_pareto_k_count: 1,
              nonfinite_pareto_k_count: 0,
              reliable: false,
              mcse_elpd_loo: null,
              method: "psis_loo",
              observation_unit: "language",
              posterior_approximation: "INLA_joint_configuration_posterior",
              relative_efficiency: 1,
              loo_version: "synthetic",
              source: {
                input_id: "original-input",
                result_id: "new",
                artifact: "result",
                pointer: "/loo",
              },
            },
          },
        },
      }}
    />,
  );
  const readout = within(screen.getByLabelText("预测分数差、不确定性与可靠性"));
  expect(readout.getByText(/ΔELPD/)).toBeTruthy();
  expect(readout.getByText("2")).toBeTruthy();
  expect(readout.getByText("3")).toBeTruthy();
  expect(readout.getByText("B 需检查")).toBeTruthy();
  expect(screen.getByText(/配对标准误（SE）衡量/)).toBeTruthy();
  expect(screen.queryByText(/最佳模型/)).toBeNull();
});
it("starts only the explicit selected current plans, without reading or fitting on open", async () => {
  const study = {
    server: {
      id: "s",
      plans: [
        { id: "a", title: "共同关联", version: 2 },
        { id: "b", title: "语系关联", version: 3 },
      ],
    },
    refresh: vi.fn(),
  } as unknown as Study;
  vi.mocked(workspaceApi.startCommonSample).mockResolvedValue({
    preparation: { id: "p", status: "stopped", analysis_stopped: true },
  } as never);
  render(<ModelComparison study={study} jobs={[]} refresh={vi.fn()} />);
  expect(relationshipApi.compare).not.toHaveBeenCalled();
  expect(workspaceApi.startCommonSample).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("在共同样本上拟合两个当前方案"));
  fireEvent.change(screen.getByLabelText("方案 A"), { target: { value: "a" } });
  fireEvent.change(screen.getByLabelText("方案 B"), { target: { value: "b" } });
  fireEvent.click(
    screen.getByRole("button", { name: "在共同样本上拟合这两个方案" }),
  );
  await waitFor(() =>
    expect(workspaceApi.startCommonSample).toHaveBeenCalledWith(
      "s",
      expect.objectContaining({
        plans: [
          { plan_id: "a", expected_version: 2 },
          { plan_id: "b", expected_version: 3 },
        ],
      }),
    ),
  );
});

const study = {
  server: {
    id: "s",
    plans: [
      { id: "a", title: "A", version: 1 },
      { id: "b", title: "B", version: 1 },
    ],
  },
  refresh: vi.fn(),
} as unknown as Study;
async function startCommon(
  jobs: Parameters<typeof ModelComparison>[0]["jobs"] = [],
) {
  render(<ModelComparison study={study} jobs={jobs} refresh={vi.fn()} />);
  fireEvent.click(screen.getByText("在共同样本上拟合两个当前方案"));
  fireEvent.change(screen.getByLabelText("方案 A"), { target: { value: "a" } });
  fireEvent.change(screen.getByLabelText("方案 B"), { target: { value: "b" } });
  fireEvent.click(
    screen.getByRole("button", { name: "在共同样本上拟合这两个方案" }),
  );
  await waitFor(() =>
    expect(workspaceApi.startCommonSample).toHaveBeenCalled(),
  );
}
it("shows an input failure instead of silently reporting completion", async () => {
  vi.mocked(workspaceApi.startCommonSample).mockResolvedValue({
    preparation: {
      id: "p",
      status: "ready",
      comparison_input_job_ids: ["i1", "i2"],
    },
  } as never);
  await startCommon([
    { id: "i1", kind: "input", status: "failed", error: "共同输入资料不可用" },
    { id: "i2", kind: "input", status: "failed", error: "准备失败" },
  ] as never);
  expect(await screen.findByText(/共同输入资料不可用/)).toBeTruthy();
});
it("keeps progress active until linked run jobs are visible and supports retry after a read failure", async () => {
  vi.mocked(workspaceApi.startCommonSample).mockResolvedValue({
    preparation: {
      id: "p",
      status: "ready",
      comparison_input_job_ids: ["i1", "i2"],
    },
  } as never);
  vi.mocked(request).mockRejectedValueOnce(new Error("临时读取失败"));
  await startCommon([
    { id: "i1", kind: "input", status: "ready", run_job_id: "r1" },
    { id: "i2", kind: "input", status: "ready", run_job_id: "r2" },
  ] as never);
  expect(
    await screen.findByRole("button", { name: "停止共同任务" }),
  ).toBeTruthy();
  expect(
    await screen.findByRole("alert", {}, { timeout: 2500 }),
  ).toHaveProperty("textContent", expect.stringContaining("临时读取失败"));
  vi.mocked(request).mockResolvedValue({
    id: "p",
    status: "stopped",
    analysis_stopped: true,
  });
  fireEvent.click(screen.getByRole("button", { name: "重试读取进度" }));
  expect(
    await screen.findByText("已停止共同任务", {}, { timeout: 2500 }),
  ).toBeTruthy();
  expect(screen.queryByRole("button", { name: "停止共同任务" })).toBeNull();
});

it("stops the common task using its actual preparation generation", async () => {
  vi.mocked(workspaceApi.startCommonSample).mockResolvedValue({
    preparation: {
      id: "p",
      status: "running",
      generation: 7,
    },
  } as never);
  vi.mocked(request).mockResolvedValue({
    id: "p",
    status: "stopped",
    analysis_stopped: true,
  });
  await startCommon();
  fireEvent.click(await screen.findByRole("button", { name: "停止共同任务" }));
  expect(await screen.findByText("已停止共同任务")).toBeTruthy();
  expect(request).toHaveBeenCalledWith("/researches/s/preparations/p/stop", {
    method: "POST",
    body: expect.any(String),
  });
  expect(
    JSON.parse(vi.mocked(request).mock.calls[0][1]!.body as string),
  ).toMatchObject({ expected_generation: 7 });
});

it("does not restore running state from a late poll after stopping", async () => {
  let finishPoll!: (value: unknown) => void;
  const latePoll = new Promise((resolve) => {
    finishPoll = resolve;
  });
  vi.mocked(workspaceApi.startCommonSample).mockResolvedValue({
    preparation: {
      id: "p",
      status: "running",
      generation: 7,
    },
  } as never);
  vi.mocked(request).mockImplementation((path) =>
    path.endsWith("/stop")
      ? (Promise.resolve({
          id: "p",
          status: "stopped",
          analysis_stopped: true,
        }) as never)
      : (latePoll as never),
  );
  await startCommon();
  await waitFor(
    () => expect(request).toHaveBeenCalledWith("/researches/s/preparations/p"),
    { timeout: 2500 },
  );
  fireEvent.click(screen.getByRole("button", { name: "停止共同任务" }));
  expect(await screen.findByText("已停止共同任务")).toBeTruthy();
  await act(async () => {
    finishPoll({ id: "p", status: "running", generation: 7 });
  });
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "停止共同任务" })).toBeNull(),
  );
  expect(screen.getByText("已停止共同任务")).toBeTruthy();
});

it("keeps original overall and decomposed within relationships as distinct comparison rows", () => {
  const comparison = structuredClone(value());
  const original = comparison.old.contrasts[0];
  comparison.new.contrasts = [];
  comparison.new.family_decomposition = {
    focal_variable_id: original.definition.variable_id,
    kind: "continuous",
    support: {},
    conditioning: "Fixed other terms",
    method: "same_joint_posterior_draws",
    reference_language_keys: [],
    contrasts: [
      {
        contrast_id: "increment",
        estimand: "within_family",
        parameter_weights: {},
        log_odds: original.log_odds,
        odds_ratio: original.odds_ratio,
        identified_by_design: true,
        has_focal_direction_support: true,
        information_reason: null,
        unit: "km",
        original_delta: 1,
      },
    ],
  };
  render(<ModelComparisonValue value={comparison} />);
  expect(
    screen.getByRole("table", { name: "两模型关联与不确定性" }),
  ).toBeTruthy();
  expect(screen.getByRole("rowheader", { name: /语系内部/ })).toBeTruthy();
  expect(screen.getAllByRole("rowheader", { name: /整体关系/ })).toHaveLength(
    comparison.old.contrasts.length,
  );
  expect(screen.getAllByText(/此模型未估计此关系/)).toHaveLength(
    comparison.old.contrasts.length + 1,
  );
  expect(screen.getByText(/整体、组内和组间是不同估计对象/)).toBeTruthy();
});
it("binds discussion to both selected result identities in their A/B direction and clears invalid pairs", async () => {
  const onDiscussionReference = vi.fn();
  vi.mocked(relationshipApi.compare).mockImplementation(
    () => new Promise(() => {}),
  );
  const jobs = ["one", "two"].map((id, index) => ({
    id,
    kind: "run",
    status: index === 0 ? "stopped" : "running",
    postprocessing_stage: index === 0 ? null : "loo",
    result_handle: `handle-${id}`,
    input_id: `input-${id}`,
    content_result_id: `content-${id}`,
  }));
  const props = { study, refresh: vi.fn(), onDiscussionReference };
  const view = render(<ModelComparison {...props} jobs={jobs as never} />);
  fireEvent.change(screen.getByLabelText("A · 参照结果"), {
    target: { value: "two" },
  });
  fireEvent.change(screen.getByLabelText("B · 比较结果"), {
    target: { value: "one" },
  });
  await waitFor(() =>
    expect(onDiscussionReference).toHaveBeenLastCalledWith({
      kind: "comparison",
      left: {
        result_id: "handle-two",
        input_id: "input-two",
        content_result_id: "content-two",
      },
      right: {
        result_id: "handle-one",
        input_id: "input-one",
        content_result_id: "content-one",
      },
    }),
  );
  expect(relationshipApi.compare).toHaveBeenCalledExactlyOnceWith(
    study.server.id,
    {
      left: {
        result_id: "handle-two",
        input_id: "input-two",
        content_result_id: "content-two",
      },
      right: {
        result_id: "handle-one",
        input_id: "input-one",
        content_result_id: "content-one",
      },
    },
    expect.any(AbortSignal),
  );
  view.rerender(
    <ModelComparison
      {...props}
      jobs={
        [jobs[0], { ...jobs[1], postprocessing_stage: "probability" }] as never
      }
    />,
  );
  await waitFor(() => expect(relationshipApi.compare).toHaveBeenCalledTimes(2));
  expect(vi.mocked(relationshipApi.compare).mock.calls[1].slice(0, 2)).toEqual(
    vi.mocked(relationshipApi.compare).mock.calls[0].slice(0, 2),
  );
  fireEvent.change(screen.getByLabelText("B · 比较结果"), {
    target: { value: "two" },
  });
  await waitFor(() =>
    expect(onDiscussionReference).toHaveBeenLastCalledWith(null),
  );
});

it("keeps the frozen comparison readable when a saved fit has no completed LOO", () => {
  const comparison = structuredClone(value());
  comparison.new.input.input_id = comparison.old.input.input_id;
  render(
    <ModelComparisonValue
      value={{ ...comparison, reasons: ["原结果尚未保存语言级 PSIS-LOO"] }}
      looErrors={["逐语言预测计算失败", undefined]}
    />,
  );
  expect(screen.getByText("关键关系与不确定性")).toBeTruthy();
  expect(screen.getByText("两侧使用相同的冻结样本")).toBeTruthy();
  expect(screen.getByText("PSIS-LOO 不可用：逐语言预测计算失败")).toBeTruthy();
  expect(screen.getByText("PSIS-LOO 未保存")).toBeTruthy();
  expect(screen.queryByText(/ΔELPD/)).toBeNull();
});

it("matches the same contrast despite changed design weights, but separates different original units", () => {
  const comparison = structuredClone(value());
  const a = comparison.old.contrasts[0];
  comparison.old.contrasts = [
    { ...a, definition: { ...a.definition, parameter_weights: { a: 1 } } },
  ];
  comparison.new.contrasts = [
    { ...a, definition: { ...a.definition, parameter_weights: { b: 2 } } },
  ];
  const { unmount } = render(<ModelComparisonValue value={comparison} />);
  expect(screen.getAllByRole("rowheader")).toHaveLength(1);
  expect(screen.queryByText(/此模型未估计此关系/)).toBeNull();
  unmount();
  comparison.old.contrasts[0].definition = {
    ...a.definition,
    kind: "continuous_increment",
    original_delta: 1,
    unit: "km",
  } as typeof a.definition;
  comparison.new.contrasts[0].definition = {
    ...a.definition,
    kind: "continuous_increment",
    original_delta: 1,
    unit: "m",
  } as typeof a.definition;
  render(<ModelComparisonValue value={comparison} />);
  expect(screen.getAllByRole("rowheader")).toHaveLength(2);
  expect(screen.getByText("无相同对比定义 · 2 项仅一侧估计")).toBeTruthy();
  expect(screen.getAllByText(/此模型未估计此关系/)).toHaveLength(2);
});

it("paginates multiple contrasts while keeping filtering local to the saved results", () => {
  const comparison = structuredClone(value());
  comparison.old.contrasts = Array.from({ length: 10 }, (_, i) => ({
    ...comparison.old.contrasts[0],
    definition: {
      ...comparison.old.contrasts[0].definition,
      variable_id: `variable-${i}`,
    },
  }));
  comparison.new.contrasts = structuredClone(comparison.old.contrasts);
  render(<ModelComparisonValue value={comparison} />);
  expect(screen.getAllByRole("rowheader")).toHaveLength(8);
  fireEvent.click(screen.getByRole("button", { name: "下一页" }));
  expect(screen.getAllByRole("rowheader")).toHaveLength(2);
  fireEvent.change(screen.getByLabelText("筛选变量"), {
    target: { value: "variable-0" },
  });
  expect(screen.getAllByRole("rowheader")).toHaveLength(1);
  expect(screen.queryByRole("navigation", { name: "关系分页" })).toBeNull();
  expect(relationshipApi.compare).not.toHaveBeenCalled();
});

it("pairs the same outcome across distinct input artifacts and display names", () => {
  const comparison = structuredClone(value());
  comparison.new.input.input_id = "different-input";
  comparison.new.input.outcome.name = "另一个显示名称";
  comparison.new.input.outcome.event.label = "另一事件名称";
  comparison.new.input.outcome.event.source = {
    input_id: "different-input",
    pointer: "/different",
  } as typeof comparison.new.input.outcome.event.source;
  render(<ModelComparisonValue value={comparison} />);
  expect(screen.getAllByRole("rowheader")).toHaveLength(
    comparison.old.contrasts.length,
  );
  expect(screen.queryByText(/此模型未估计此关系/)).toBeNull();
  expect(screen.getByRole("option", { name: "社会类别" })).toBeTruthy();
});

it("keeps figure readouts short without hiding small nonzero estimates or original precision", () => {
  const comparison = structuredClone(value());
  comparison.old.contrasts = [
    {
      ...comparison.old.contrasts[0],
      log_odds: {
        mean: 0.0000123456789,
        sd: 0.1,
        median: 0.0000123456789,
        q025: -0.123456789,
        q975: 0.987654321,
      },
    },
  ];
  comparison.new.contrasts = [];
  render(<ModelComparisonValue value={comparison} />);
  expect(screen.getByText("1.235e-5 [-0.123, 0.988]")).toBeTruthy();
  expect(
    screen.getByTitle("0.0000123456789 [-0.123456789, 0.987654321]"),
  ).toBeTruthy();
  expect(
    screen.getByRole("img", {
      name: "中位数 1.235e-5，95% 区间 -0.123 至 0.988",
    }),
  ).toBeTruthy();
});
