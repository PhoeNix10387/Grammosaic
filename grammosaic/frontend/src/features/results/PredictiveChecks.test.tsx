// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { components } from "../../shared/api/generated";
import type { AdditiveResultValue } from "../analysis/relationshipModel";
import { RESEARCH_ELEMENT_MIME } from "../../shared/ResearchElement";
import { PredictiveChecks } from "./PredictiveChecks";

vi.mock("../../shared/EChart", () => ({
  EChart: ({ label }: { label: string }) => (
    <span role="img" aria-label={label} />
  ),
}));
type S = components["schemas"];
// Synthetic presentation fixture. No fit, simulation or replacement statistics.
const value = {
  input: {
    input_id: "original-input",
    specification: { source_preparation_id: "source" },
    terms: [],
    measurements: [],
  },
  result_id: "original-result",
} as unknown as AdditiveResultValue;
const review = {
  input_id: "original-input",
  result_id: null,
  kind: "prior",
  status: "replicated_data_check",
  groups: [
    {
      dimension: "overall",
      variable_id: null,
      value: null,
      unit: "language",
      denominator: 2,
      denominator_kind: "distinct_languages",
      contribution_indices: [7, 41],
      language_object_keys: ["l1", "l2"],
      society_object_keys: ["s1", "s2"],
      event_fraction: {
        median: 0.5,
        interval: [0.1, 0.9],
        interval_probability: 0.95,
        observed: 0.5,
        draws: [0.2, 0.8],
      },
    },
  ],
  probability_histogram: {
    edges: [0, 0.5, 1],
    denominator: 2,
    counts_by_draw: [[1, 1]],
  },
  draw_count: 1,
  language_count: 2,
  model_scope: "full_model",
  components: [],
  warnings: [],
  replication_law: "saved",
} as unknown as S["PredictiveReview"];
const requests: { path: string; body: Record<string, any> }[] = [];
let available = true;
let unavailableStatus = "not_performed";
let readError = false;
let phaseReview: (kind: "prior" | "posterior") => S["PredictiveReview"];
beforeEach(() => {
  requests.length = 0;
  available = true;
  unavailableStatus = "not_performed";
  readError = false;
  phaseReview = () => review;
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value() {
      this.open = true;
    },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true,
    value() {
      this.open = false;
    },
  });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url, init) => {
      const body = JSON.parse(String(init?.body ?? "{}"));
      const path = String(url);
      requests.push({ path, body });
      const endpoint = new URL(path, "http://localhost");
      const kind = endpoint.pathname.split("/").at(-1);
      const posterior = kind === "posterior";
      if (readError && posterior) throw new Error("原检查读取失败");
      const result = endpoint.pathname.endsWith("/location")
        ? {
            input_id: "original-input",
            location: body.location,
            value: { language_name: "原贡献语言", weight: 0.5 },
          }
        : {
            input_job_id: "original-job",
            input_id: "original-input",
            kind,
            ...(posterior && {
              result_handle: "original-handle",
              content_result_id: "original-result",
            }),
            status: available ? "complete" : unavailableStatus,
            value: available
              ? {
                  ...phaseReview(posterior ? "posterior" : "prior"),
                  kind,
                  result_id: posterior ? "original-result" : null,
                }
              : null,
          };
      return new Response(JSON.stringify(result), {
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
});

it("previews saved dimensions and clears the exact group when entering an empty dimension", async () => {
  const family = {
    ...review.groups[0],
    dimension: "family" as const,
    value: "f1",
  };
  const distance: S["PredictiveCheck"] = {
    check_id: "spatial_disagreement:0",
    kind: "spatial_disagreement",
    label: "Saved distance",
    unit: "disagreement_fraction",
    status: "available",
    statistic: review.groups[0].event_fraction,
    support: {
      lower: 5,
      upper: 20,
      distance_unit: "km",
      pair_weight_sum: 14,
      pair_count: 21,
    },
    definition: "Saved pair support",
  };
  phaseReview = (kind) => ({
    ...review,
    groups: [
      ...review.groups,
      family,
      { ...family, denominator: 1, value: "f2" },
    ],
    checks: kind === "posterior" ? [distance] : [],
  });
  const reference = vi.fn();
  render(
    <PredictiveChecks
      value={value}
      research="owned"
      inputJob="original-job"
      resultHandle="original-handle"
      onDiscussionReference={reference}
    />,
  );
  const overview = await screen.findByRole("region", {
    name: "已保存预测检查概览",
  });
  const read = (name: string) => within(overview).getByRole("button", { name });
  expect(within(overview).getAllByRole("button")).toHaveLength(4);
  expect(
    within(read("总体比例")).getByRole("img", { name: /观察50%/ }),
  ).toBeTruthy();
  expect(within(read("变量差异")).getByText("未保存")).toBeTruthy();
  expect(
    within(read("语系与地区")).getByText(/2 组中分母最大 · f1/),
  ).toBeTruthy();
  expect(
    within(read("距离结构")).getByRole("img", { name: /社会位置距离/ }),
  ).toBeTruthy();
  expect(within(read("距离结构")).getByText("谱系距离 · 未保存")).toBeTruthy();

  fireEvent.click(read("语系与地区"));
  expect(reference.mock.lastCall?.[0]).toMatchObject({
    group: { dimension: "family", value: "f1" },
  });
  expect(screen.getByRole("region", { name: "组别预测并置" })).toBeTruthy();
  fireEvent.click(read("变量差异"));
  expect(reference.mock.lastCall?.[0]).not.toHaveProperty("group");
  expect(reference.mock.lastCall?.[0]).not.toHaveProperty("check_id");
  expect(screen.queryByText("当前预测分组")).toBeNull();

  fireEvent.click(read("距离结构"));
  expect(
    screen.getByText(/配对权重和 14 · 不同语言配对数（非独立样本量） 21/),
  ).toBeTruthy();
  expect(reference.mock.lastCall?.[0]).toMatchObject({
    check_id: distance.check_id,
  });
  fireEvent.click(screen.getByRole("button", { name: "先验预测" }));
  await screen.findByText(/先验预测 · 1 次已保存抽样/);
  expect(
    screen
      .getByRole("button", { name: "距离结构" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
  expect(reference.mock.lastCall?.[0]).not.toHaveProperty("check_id");
  expect(screen.queryByText("当前预测统计检查")).toBeNull();
  expect(requests.map((r) => r.path)).toEqual([
    expect.stringContaining("/predictive/posterior"),
    expect.stringContaining("/predictive/prior"),
  ]);
});

it("distinguishes a probability-only save from an available replication check", async () => {
  phaseReview = () => ({
    ...review,
    status: "probabilities_only",
    groups: [],
    checks: [],
  });
  render(
    <PredictiveChecks
      value={value}
      research="owned"
      inputJob="original-job"
      resultHandle="original-handle"
    />,
  );
  await screen.findByText(/目前仅保存概率模拟/);
  const overview = screen.getByRole("region", { name: "已保存预测检查概览" });
  expect(within(overview).getAllByText("尚未生成资料复制检查")).toHaveLength(4);
  expect(within(overview).queryByRole("img")).toBeNull();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
it("opens saved predictive group contributions through the original current artifact location", async () => {
  render(
    <PredictiveChecks
      value={value}
      research="owned"
      inputJob="original-job"
      resultHandle="original-handle"
    />,
  );
  const members = await screen.findByText("回查本组原成员与来源");
  const setData = vi.fn();
  fireEvent.dragStart(screen.getByText("当前预测分组"), {
    dataTransfer: { setData },
  });
  expect(setData).toHaveBeenCalledWith(
    RESEARCH_ELEMENT_MIME,
    expect.any(String),
  );
  expect(JSON.parse(setData.mock.calls[0][1])).toEqual({
    researchId: "owned",
    references: [
      {
        kind: "predictive",
        input_job_id: "original-job",
        input_id: "original-input",
        prediction_kind: "posterior",
        result_handle: "original-handle",
        content_result_id: "original-result",
        group: {
          dimension: review.groups[0].dimension,
          variable_id: review.groups[0].variable_id,
          value: review.groups[0].value,
        },
      },
    ],
  });
  (members.closest("details") as HTMLDetailsElement).open = true;
  fireEvent.click(screen.getByRole("button", { name: "原贡献 42" }));
  await screen.findByText(/原贡献语言/);
  const located = requests.find((r) => r.path.includes("/location?"));
  expect(located?.path).toContain("/inputs/original-job/location");
  expect(located?.body).toMatchObject({
    location: {
      input_id: "original-input",
      artifact: "contributions",
      pointer: "/41",
    },
  });
  expect(located?.path).toContain("result_handle=original-handle");
  expect(
    requests.every(
      (r) =>
        !r.path.includes("/coverage") &&
        !r.path.includes("/tables/") &&
        !r.path.includes("contribution-sources"),
    ),
  ).toBe(true);
});
it("shows a check that was not performed without rendering a replacement group", async () => {
  available = false;
  render(
    <PredictiveChecks
      value={value}
      research="owned"
      inputJob="original-job"
      resultHandle="original-handle"
    />,
  );
  await screen.findByText(/尚未执行/);
  expect(screen.queryByText("回查本组原成员与来源")).toBeNull();
  await waitFor(() => expect(requests).toHaveLength(1));
});

it.each<[string, RegExp]>([
  ["running", /正在计算/],
  ["not_ready", /尚未就绪/],
  ["failed", /计算未完成/],
  ["stopped", /已停止/],
])(
  "shows the saved %s status without treating it as missing evidence",
  async (status, label) => {
    available = false;
    unavailableStatus = status;
    render(
      <PredictiveChecks
        value={value}
        research="owned"
        inputJob="original-job"
        resultHandle="original-handle"
      />,
    );
    await screen.findByText(label);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText("回查本组原成员与来源")).toBeNull();
  },
);

it("refreshes the selected original check when its retry completes without resetting its mode", async () => {
  available = false;
  const props = {
    value,
    research: "owned",
    inputJob: "original-job",
    resultHandle: "original-handle",
  };
  const progress = {
    draws: 300,
    seed: 1,
    prior: "available" as const,
    posterior: "failed" as const,
    errors: {},
  };
  const view = render(<PredictiveChecks {...props} progress={progress} />);
  await screen.findByText(/计算未完成/);
  view.rerender(
    <PredictiveChecks
      {...props}
      progress={{ ...progress, posterior: "running" }}
    />,
  );
  await screen.findByText(/正在计算/);
  available = true;
  view.rerender(
    <PredictiveChecks
      {...props}
      progress={{ ...progress, posterior: "available" }}
    />,
  );
  await screen.findByText("回查本组原成员与来源");
  expect(
    requests
      .filter((request) => request.path.includes("/predictive/"))
      .every((request) => request.path.includes("/predictive/posterior")),
  ).toBe(true);
});

it.each([false, true])(
  "offers one read action for an available check (request error: %s)",
  async (requestError) => {
    available = false;
    readError = requestError;
    render(
      <PredictiveChecks
        value={value}
        research="owned"
        inputJob="original-job"
        resultHandle="original-handle"
        progress={{
          draws: 300,
          seed: 1,
          prior: "not_computed",
          posterior: "available",
          errors: {},
        }}
      />,
    );
    const read = await screen.findByRole("button", { name: "重新读取检查" });
    expect(screen.getAllByRole("button", { name: /读取/ })).toEqual([read]);
    expect(screen.queryByRole("button", { name: /运行|停止/ })).toBeNull();
    available = true;
    readError = false;
    fireEvent.click(read);
    await screen.findByText("回查本组原成员与来源");
    expect(requests).toHaveLength(2);
    expect(requests[1]).toEqual(requests[0]);
  },
);

it("publishes the exact predictive mode as the discussion object", async () => {
  available = false;
  const changed = vi.fn();
  render(
    <PredictiveChecks
      value={value}
      research="owned"
      inputJob="original-job"
      resultHandle="original-handle"
      onDiscussionReference={changed}
    />,
  );
  await waitFor(() =>
    expect(changed).toHaveBeenLastCalledWith({
      kind: "predictive",
      input_job_id: "original-job",
      input_id: "original-input",
      prediction_kind: "posterior",
      result_handle: "original-handle",
      content_result_id: "original-result",
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "先验预测" }));
  await waitFor(() =>
    expect(changed).toHaveBeenLastCalledWith({
      kind: "predictive",
      input_job_id: "original-job",
      input_id: "original-input",
      prediction_kind: "prior",
    }),
  );
});

it("opens the original prior position before the posterior default", async () => {
  const focus: S["RelationshipFocus"] = {
    analysis_contract: "wide-additive-binary-relationship-v3",
    analysis_plan: "original-plan",
    analysis_revision: 1,
    analysis_input_job: "original-job",
    analysis_input_id: "original-input",
    analysis_result: "original-handle",
    analysis_content_result_id: "original-result",
  };
  const prior: S["PredictiveDiscussion"] = {
    kind: "predictive",
    input_job_id: "original-job",
    input_id: "original-input",
    prediction_kind: "prior",
    group: { dimension: "overall", value: null },
  };
  const reference = vi.fn();
  render(
    <PredictiveChecks
      value={value}
      research="owned"
      inputJob="original-job"
      resultHandle="original-handle"
      focus={focus}
      position={{ kind: "diagnostic", focus, request: prior, scroll: 0 }}
      onDiscussionReference={reference}
    />,
  );
  await screen.findByRole("heading", { name: "总体事件率" });
  expect(requests.map((r) => r.path)).toEqual([
    expect.stringContaining("/predictive/prior"),
  ]);
  await waitFor(() => expect(reference).toHaveBeenLastCalledWith(prior));
  expect(
    screen
      .getByRole("button", { name: "先验预测" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
});

it("uses the exact saved family name without preparation and keeps overall to one plot", async () => {
  const originalGroups = review.groups;
  const originalContributions = review.contributions;
  review.groups = [
    ...originalGroups,
    { ...originalGroups[0], dimension: "family", value: "f001" },
  ];
  review.contributions = [
    {
      family_root: "f001",
      language_classification: {
        language_classification_root_name: "Saved family name",
      },
    },
  ];
  try {
    render(
      <PredictiveChecks
        value={value}
        research="owned"
        inputJob="original-job"
        resultHandle="original-handle"
      />,
    );
    await screen.findByText("回查本组原成员与来源");
    expect(screen.queryByLabelText("搜索组别")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "语系与地区" }));
    expect(
      screen.getByRole("button", { name: /Saved family name/ }),
    ).toBeTruthy();
  } finally {
    review.groups = originalGroups;
    review.contributions = originalContributions;
  }
});

it.each([true, false])(
  "reuses a check only after validating the destination phase (available=%s)",
  async (destinationAvailable) => {
    const check = {
      check_id: "category_contrast:x:0:1",
      kind: "category_contrast",
      status: "available",
      label: "A − B",
      variable_id: "x",
      unit: "rate_difference",
      statistic: {
        draws: [-0.1, 0.1],
        median: 0,
        interval: [-0.1, 0.1],
        interval50: [-0.05, 0.05],
        interval_probability: 0.95,
        observed: 0.15,
      },
      support: {
        category_a: "A",
        category_b: "B",
        category_a_index: 0,
        category_b_index: 1,
        category_a_label: "A",
        category_b_label: "B",
        observed_minus_median: 0.15,
      },
      definition: "shared replication",
    } as S["PredictiveCheck"];
    const previous = review.checks;
    review.checks = [check];
    const reference = vi.fn();
    try {
      render(
        <PredictiveChecks
          value={value}
          research="owned"
          inputJob="original-job"
          resultHandle="original-handle"
          onDiscussionReference={reference}
        />,
      );
      fireEvent.click(await screen.findByRole("button", { name: "A − B" }));
      expect(screen.queryByLabelText("检查变量")).toBeNull();
      expect(reference).toHaveBeenLastCalledWith(
        expect.objectContaining({
          check_id: check.check_id,
          prediction_kind: "posterior",
        }),
      );
      expect(reference.mock.calls.at(-1)?.[0].group).toBeUndefined();
      available = destinationAvailable;
      unavailableStatus = "failed";
      reference.mockClear();
      fireEvent.click(screen.getByRole("button", { name: "先验预测" }));
      expect(reference.mock.calls[0]?.[0]).toMatchObject({
        prediction_kind: "prior",
      });
      expect(reference.mock.calls[0]?.[0]).not.toHaveProperty("check_id");
      if (destinationAvailable) {
        await waitFor(() =>
          expect(reference).toHaveBeenLastCalledWith(
            expect.objectContaining({
              check_id: check.check_id,
              prediction_kind: "prior",
            }),
          ),
        );
      } else {
        await screen.findByText(/计算未完成/);
        expect(reference.mock.calls.at(-1)?.[0]).not.toHaveProperty("check_id");
        expect(screen.queryByText("预测检查", { selector: ".research-element-label" })).toBeNull();
      }
    } finally {
      review.checks = previous;
    }
  },
);

it("switches one relationship variable across curves, details and the check directory", async () => {
  const previous = review.checks;
  review.checks = ["x1", "x2"].map((variable) => ({
    check_id: `continuous_bin:${variable}:0`,
    kind: "continuous_bin",
    status: "available",
    label: variable,
    variable_id: variable,
    unit: "event_fraction",
    statistic: {
      draws: [0.2, 0.4],
      median: 0.3,
      interval: [0.1, 0.5],
      interval50: [0.2, 0.4],
      interval_probability: 0.95,
      observed: 0.2,
    },
    support: { lower: 0, upper: 1, unit: "years" },
    definition: "saved bin",
  }));
  const reference = vi.fn();
  try {
    render(
      <PredictiveChecks
        value={value}
        research="owned"
        inputJob="original-job"
        resultHandle="original-handle"
        focusedVariable="x2"
        onDiscussionReference={reference}
      />,
    );
    const selector = await screen.findByLabelText("检查变量");
    expect((selector as HTMLSelectElement).value).toBe("x2");
    expect(
      screen.getByRole("group", { name: /x2 观察范围事件率：沿保存区间/ }),
    ).toBeTruthy();
    expect(
      screen.queryByRole("group", { name: /x1 观察范围事件率：沿保存区间/ }),
    ).toBeNull();
    fireEvent.change(selector, { target: { value: "x1" } });
    expect(
      screen.getByRole("group", { name: /x1 观察范围事件率：沿保存区间/ }),
    ).toBeTruthy();
    expect(
      screen.queryByRole("group", { name: /x2 观察范围事件率：沿保存区间/ }),
    ).toBeNull();
    expect(reference).toHaveBeenLastCalledWith(
      expect.objectContaining({ check_id: "continuous_bin:x1:0" }),
    );
    expect(
      screen.getByRole("heading", { name: "x1 观察范围事件率 · 0–1 years" }),
    ).toBeTruthy();
  } finally {
    review.checks = previous;
  }
});

it("starts an uncomputed prior check only when explicitly requested in its own reading", async () => {
  available = false;
  const run = vi.fn();
  render(<PredictiveChecks value={value} research="owned" inputJob="original-job" resultHandle="original-handle" onRunPrior={run} />);
  await screen.findByText(/预测检查尚未执行/);
  expect(screen.queryByRole("button", {name:"运行先验预测检查"})).toBeNull();
  fireEvent.click(screen.getByRole("button", {name:/^先验/}));
  const start = await screen.findByRole("button", {name:"运行先验预测检查"});
  expect(run).not.toHaveBeenCalled();
  fireEvent.click(start);
  expect(run).toHaveBeenCalledOnce();
});
