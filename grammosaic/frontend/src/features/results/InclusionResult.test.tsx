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
import { inclusions } from "../../shared/api/inclusions";
import { InclusionResult } from "./InclusionResult";
vi.mock("../../shared/api/inclusions", () => ({
  inclusions: {
    result: vi.fn(),
    members: vi.fn(),
    source: vi.fn(),
    predictive: vi.fn(),
  },
}));
vi.mock("../../shared/EChart", () => ({
  EChart: ({ label }: { label: string }) => (
    <div role="img" aria-label={label} />
  ),
}));
type Schema = components["schemas"];
const job = {
  id: "inclusion-job",
  research_id: "research",
  kind: "inclusion",
  status: "succeeded",
  input_job_id: "original-input-job",
  input_id: "relationship-input",
  inclusion_input_id: "inclusion-input",
  content_result_id: "inclusion-result",
  result_handle: "inclusion-job",
} as Schema["JobOut"];
const source = {
  input_id: "inclusion-input",
  result_id: "inclusion-result",
  artifact: "result",
  pointer: "/posterior/y",
} as const;
const input = {
  input_id: "inclusion-input",
  relationship_input_id: "relationship-input",
  source_preparation_id: "preparation",
  catalog_context_id: "catalog",
  language_observations: 2,
  included_languages: 1,
  y_id: "GB059",
  y_codes: { absent: 0, present: 1 },
  reference: "absent",
  source: { input_id: "inclusion-input", artifact: "input", pointer: "/" },
} as unknown as Schema["InclusionInputView"];
const posterior = { mean: 0.25, median: 0.2, q025: 0.1, q975: 0.4 };
const estimate = {
  posterior,
  unit: "log_odds",
  meaning: "保存的原参数",
  source,
};
const value = {
  input,
  result_id: "inclusion-result",
  inclusion_rate: 0.5,
  intercept: estimate,
  y_log_odds: estimate,
  y_odds_ratio: estimate,
  y_probability_positive: 0.75,
  phylogeny_sigma: estimate,
  spatial_sigma: estimate,
  spatial_range: estimate,
  by_y: [],
  by_family: [
    {
      key: "Family",
      languages: 2,
      included: 1,
      observed_rate: 0.5,
      posterior_mean_probability: 0.25,
    },
  ],
  by_area: [
    {
      area: "Oceania",
      languages: 2,
      included: 1,
      not_included: 1,
      observed_rate: 0.5,
      posterior_mean_probability: 0.25,
    },
    {
      area: "Empty",
      languages: 0,
      included: 0,
      not_included: 0,
      observed_rate: null,
      posterior_mean_probability: null,
    },
  ],
  area_catalog_id: "catalog",
  area_options: ["Oceania", "Empty"],
  area_unknown_languages: 0,
  warnings: [],
  limitations: [],
  prior_predictive: "complete",
  posterior_predictive: "failed",
} as unknown as Schema["InclusionResultView"];
const member = {
  language_key: "language-key",
  language_id: "language-id",
  language_name: "Original language",
  family_root: "Family",
  language_area: "Oceania",
  language_area_state: "assigned",
  area_source: {
    source_preparation_id: "preparation",
    catalog_context_id: "catalog",
    artifact: "catalog",
    pointer: "/objects/language-key/geography",
  },
  y_code: "present",
  y: 1,
  included: false,
  paired_societies: 0,
  usable_societies: 0,
  probability: posterior,
  phylogeny_effect_mean: 0,
  spatial_effect_mean: 0,
  latitude: 0,
  longitude: 0,
  phylogeny_reference_id: "original-tree-reference",
  source: { ...source, artifact: "members", pointer: "/0" },
} as Schema["InclusionMember"];
const page = (offset = 0) =>
  ({
    job_id: job.id,
    value: {
      input_id: input.input_id,
      result_id: value.result_id,
      area_catalog_id: "catalog",
      unit: "original_language_record",
      population_languages: 2,
      filtered_languages: 2,
      offset,
      limit: 50,
      next_offset: offset === 0 ? 50 : null,
      members: [member],
    },
  }) as Schema["OwnedInclusionMembers"];
const distribution = {
  draws: [0, 1, 2],
  median: 1,
  interval: [0, 2] as [number, number],
  interval_probability: 0.95,
  observed: 1,
};
const review = (kind: "prior" | "posterior") =>
  ({
    kind,
    input,
    result_id: kind === "prior" ? null : value.result_id,
    draw_count: 3,
    seed: 1,
    components: ["fixed", "phylogeny", "spatial"],
    area_catalog_id: "catalog",
    groups: [
      {
        dimension: "overall",
        key: null,
        languages: 2,
        observed_included: 1,
        observed_rate: 0.5,
        included_count: distribution,
        inclusion_rate: posterior,
      },
    ],
    members: [],
    probability_histogram: {
      edges: [0, 0.5, 1],
      counts_by_draw: [[1, 1]],
      denominator: 2,
    },
    extreme_probability_share: {
      ...distribution,
      draws: [0, 0.5, 1],
      interval: [0, 1],
    },
    geographic_clustering: {
      neighbors: 5,
      defined_draws: 2,
      undefined_draws: 1,
      distribution: null,
      unavailable_reason: "constant simulated S",
    },
    limitations: [],
    source: {
      input_id: input.input_id,
      result_id: kind === "prior" ? null : value.result_id,
      artifact: "predictive",
      kind,
      pointer: "/",
    },
  }) as unknown as Schema["InclusionPredictiveReview"];
beforeEach(() => {
  vi.mocked(inclusions.result).mockResolvedValue({
    job,
    relationship_input_id: job.input_id!,
    value,
  });
  vi.mocked(inclusions.members).mockImplementation(
    async (_research, _job, body) => page(body.offset),
  );
  vi.mocked(inclusions.source).mockResolvedValue({
    job_id: job.id,
    value: { observed: 0 },
  });
  vi.mocked(inclusions.predictive).mockImplementation(
    async (_research, _job, body) => ({
      job_id: job.id,
      status: "complete",
      value: review(body.kind),
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
it("reads the independent original identities and preserves zero/empty Area values", async () => {
  render(<InclusionResult research="research" job={job} />);
  await screen.findByText("保存的纳入估计");
  expect(inclusions.result).toHaveBeenCalledWith(
    "research",
    job.id,
    {
      inclusion_input_id: "inclusion-input",
      content_result_id: "inclusion-result",
    },
    expect.any(AbortSignal),
  );
  expect(screen.getByText("2 种语言有结局记录，其中 1 种进入分析")).toBeTruthy();
  const empty = screen.getByRole("row", { name: /Empty/ });
  expect(within(empty).getAllByText("0")).toHaveLength(3);
  expect(within(empty).getAllByText("无语言分母，未定义")).toHaveLength(2);
  expect(inclusions.members).not.toHaveBeenCalled();
  expect(inclusions.predictive).not.toHaveBeenCalled();
});
it.each([
  "input_job_id",
  "input_id",
  "inclusion_input_id",
  "content_result_id",
] as const)("rejects a result job with different %s", async (field) => {
  vi.mocked(inclusions.result).mockResolvedValue({
    job: { ...job, [field]: "other" },
    relationship_input_id: job.input_id!,
    value,
  });
  render(<InclusionResult research="research" job={job} />);
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.queryByText("保存的纳入估计")).toBeNull();
});
it("keeps member filters, pagination and scroll when reading sources and switching tabs", async () => {
  render(<InclusionResult research="research" job={job} />);
  await screen.findByText("保存的纳入估计");
  fireEvent.click(screen.getByRole("button", { name: "原语言成员" }));
  await screen.findByText("Original language");
  fireEvent.change(screen.getByLabelText("纳入 S"), {
    target: { value: "false" },
  });
  await waitFor(() =>
    expect(inclusions.members).toHaveBeenLastCalledWith(
      "research",
      job.id,
      expect.objectContaining({ query: { included: false }, offset: 0 }),
      expect.any(AbortSignal),
    ),
  );
  await screen.findByText("Original language");
  fireEvent.click(screen.getByRole("button", { name: "下一页" }));
  await waitFor(() =>
    expect(inclusions.members).toHaveBeenLastCalledWith(
      "research",
      job.id,
      expect.objectContaining({ query: { included: false }, offset: 50 }),
      expect.any(AbortSignal),
    ),
  );
  await screen.findByText("Original language");
  const panel = screen
    .getByText("Original language")
    .closest(".inclusion-panel")!;
  panel.scrollTop = 130;
  fireEvent.click(screen.getByRole("button", { name: "语言 Area 来源" }));
  const aside = await screen.findByRole("complementary", {
    name: "原纳入来源",
  });
  await waitFor(() => expect(within(aside).getByText("原观察")).toBeTruthy());
  expect(inclusions.source).toHaveBeenCalledWith(
    "research",
    job.id,
    {
      inclusion_input_id: input.input_id,
      content_result_id: value.result_id,
      location: member.area_source,
    },
    expect.any(AbortSignal),
  );
  fireEvent.click(screen.getByRole("button", { name: "返回阅读" }));
  fireEvent.click(screen.getByRole("button", { name: "估计与语言 Area" }));
  fireEvent.click(screen.getByRole("button", { name: "原语言成员" }));
  expect((screen.getByLabelText("纳入 S") as HTMLSelectElement).value).toBe(
    "false",
  );
  expect(panel.scrollTop).toBe(130);
  expect(screen.getByText(/起点 51/)).toBeTruthy();
});
it("retries original source failures without replacing the saved location", async () => {
  vi.mocked(inclusions.source).mockRejectedValueOnce(
    Error("source unavailable"),
  );
  render(<InclusionResult research="research" job={job} />);
  fireEvent.click(await screen.findByRole("button", { name: "读取截距来源" }));
  await screen.findByText(/source unavailable/);
  fireEvent.click(screen.getByRole("button", { name: "重试读取" }));
  await screen.findByText("原观察");
  expect(inclusions.source).toHaveBeenCalledTimes(2);
  expect(
    vi.mocked(inclusions.source).mock.calls.map((call) => call[2].location),
  ).toEqual([source, source]);
});
it("shows saved S simulations and distinguishes failed from uncomputed checks", async () => {
  vi.mocked(inclusions.predictive).mockImplementation(
    async (_research, _job, body) =>
      body.kind === "prior"
        ? { job_id: job.id, status: "complete", value: review("prior") }
        : { job_id: job.id, status: "not_performed", value: null },
  );
  render(<InclusionResult research="research" job={job} />);
  await screen.findByText("保存的纳入估计");
  fireEvent.click(screen.getByRole("button", { name: "预测检查 S" }));
  await screen.findByRole("img", { name: /总体 模拟 S=1 语言数/ });
  fireEvent.click(screen.getByRole("button", { name: "后验预测 S" }));
  await screen.findByText("检查计算失败，未保存完整检查。");
  expect(inclusions.predictive).toHaveBeenLastCalledWith(
    "research",
    job.id,
    {
      inclusion_input_id: input.input_id,
      content_result_id: value.result_id,
      kind: "posterior",
    },
    expect.any(AbortSignal),
  );
  expect(screen.queryByText("此项检查尚未计算。")).toBeNull();
});
it("rejects a posterior review attached to another result", async () => {
  vi.mocked(inclusions.predictive).mockResolvedValue({
    job_id: job.id,
    status: "complete",
    value: { ...review("posterior"), result_id: "other-result" },
  });
  render(<InclusionResult research="research" job={job} />);
  await screen.findByText("保存的纳入估计");
  fireEvent.click(screen.getByRole("button", { name: "预测检查 S" }));
  fireEvent.click(screen.getByRole("button", { name: "后验预测 S" }));
  await waitFor(() =>
    expect(screen.getAllByRole("alert").length).toBeGreaterThan(0),
  );
  expect(screen.queryByText(/3 次已保存完整模型/)).toBeNull();
});
it("aborts a previous job read and ignores its late response", async () => {
  let finish!: (response: Schema["OwnedInclusion"]) => void;
  vi.mocked(inclusions.result).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const { rerender } = render(
    <InclusionResult research="research" job={job} />,
  );
  const previousSignal = vi.mocked(inclusions.result).mock.calls[0][3]!;
  const nextJob = {
    ...job,
    id: "new-job",
    input_id: "new-relationship",
    inclusion_input_id: "new-inclusion",
    content_result_id: "new-result",
    result_handle: "new-job",
  };
  vi.mocked(inclusions.result).mockResolvedValue({
    job: nextJob,
    relationship_input_id: "new-relationship",
    value: {
      ...value,
      input: {
        ...input,
        input_id: "new-inclusion",
        relationship_input_id: "new-relationship",
        y_id: "NEW_Y",
      },
      result_id: "new-result",
    },
  });
  rerender(<InclusionResult research="research" job={nextJob} />);
  await screen.findByText(/原 Y：NEW_Y/);
  expect(previousSignal.aborted).toBe(true);
  finish({ job, relationship_input_id: job.input_id!, value });
  await waitFor(() => expect(screen.queryByText(/原 Y：GB059/)).toBeNull());
});

it("shows a not-computed saved check separately from a calculation failure", async () => {
  vi.mocked(inclusions.result).mockResolvedValue({
    job,
    relationship_input_id: job.input_id!,
    value: { ...value, prior_predictive: "not_performed" },
  });
  vi.mocked(inclusions.predictive).mockResolvedValue({
    job_id: job.id,
    status: "not_performed",
    value: null,
  });
  render(<InclusionResult research="research" job={job} />);
  await screen.findByText("保存的纳入估计");
  fireEvent.click(screen.getByRole("button", { name: "预测检查 S" }));
  await screen.findByText("此项检查尚未计算。");
  expect(screen.queryByText("检查计算失败，未保存完整检查。")).toBeNull();
});

it("rejects another catalog source before sending a source request", async () => {
  vi.mocked(inclusions.members).mockResolvedValue({
    ...page(),
    value: {
      ...page().value,
      members: [
        {
          ...member,
          area_source: {
            ...member.area_source,
            catalog_context_id: "other-catalog",
          },
        },
      ],
    },
  });
  render(<InclusionResult research="research" job={job} />);
  await screen.findByText("保存的纳入估计");
  fireEvent.click(screen.getByRole("button", { name: "原语言成员" }));
  await screen.findByText("Original language");
  fireEvent.click(screen.getByRole("button", { name: "语言 Area 来源" }));
  await screen.findByText(/语言 Area 来源不属于原准备或固定目录。/);
  expect(inclusions.source).not.toHaveBeenCalled();
});
