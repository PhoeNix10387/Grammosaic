import type { RelationshipResult as OwnedResult } from "../../shared/api/relationships";
type Saved = Extract<
  OwnedResult["value"],
  { version: "relationship-result-view-v3" }
>;
// Synthetic UI fixture: not prepared data or a fitted multi-X posterior.
const source = (index: number) => ({
  input_id: "original-input",
  result_id: "original-content",
  artifact: "result",
  pointer: `/contrasts/${index}`,
});
const category = (
  variable_id: string,
  numerator: string,
  denominator: string,
  median: number,
  index: number,
) => ({
  definition: {
    kind: "category_comparison",
    variable_id,
    numerator_code_id: numerator,
    denominator_code_id: denominator,
  },
  interval: {
    kind: "bayesian_posterior",
    mass: 0.95,
    construction: "equal_tailed",
    calibration: "not_established",
  },
  odds_ratio: { median, q025: median / 3, q975: median * 3 },
  source: source(index),
});
export const syntheticResultValue = {
  version: "relationship-result-view-v3",
  result_id: "original-content",
  input: {
    specification: {
      observation_model: "language-mean-linear-predictor-v1",
      source_preparation_id: "synthetic-source",
    },
    contract: "wide-additive-binary-relationship-v3",
    input_id: "original-input",
    outcome: {
      variable_id: "y",
      name: "事件变量",
      event: { code_id: "event", label: "出现" },
      complement: { code_id: "none", label: "未出现" },
    },
    sample: { languages: 5, contributions: 7, weight_sum: 5 },
    measurements: [
      { variable_id: "x", name: "社会类别" },
      { variable_id: "z", name: "观察距离" },
      { variable_id: "empty", name: "未估计项" },
    ],
    limitations: [],
    terms: [
      {
        variable_id: "x",
        kind: "nominal",
        levels: [
          { code_id: "a", label: "类别甲" },
          { code_id: "b", label: "类别乙" },
        ],
        prior: { pairwise_log_odds_sd: 1.5 },
        category_support: [],
      },
      {
        variable_id: "z",
        kind: "continuous",
        resolved_scale: {
          original_delta: 10,
          original_unit: "km",
          reference: 100,
        },
      },
      {
        variable_id: "empty",
        kind: "continuous",
        resolved_scale: {
          original_delta: 1,
          original_unit: "年",
          reference: 0,
        },
      },
    ],
  },
  contrasts: [
    category("x", "a", "b", 1.1, 0), // Interval crosses 1; not displaced by stronger-looking result.
    category("x", "b", "a", 8.987654321098765, 1),
    {
      definition: {
        kind: "continuous_increment",
        variable_id: "z",
        original_delta: 10,
        unit: "km",
      },
      interval: {
        kind: "bayesian_posterior",
        mass: 0.95,
        construction: "equal_tailed",
        calibration: "not_established",
      },
      odds_ratio: { median: 2, q025: 0.7, q975: 4 },
      source: source(2),
    },
  ],
} as unknown as Saved;
export const syntheticOwnedResult = (id = "original-handle") =>
  ({
    id,
    plan: { id: "original-plan", revision: 2 },
    input_job_id: "original-job",
    value: syntheticResultValue,
    current_selection_matches: true,
    current_specification_matches: true,
  }) as unknown as Omit<OwnedResult, "value"> & { value: Saved };

const posterior = { mean: 0.3, sd: 0.01, median: 0.3, q025: 0.2, q975: 0.4 };
syntheticResultValue.category_probabilities = {
  status: "complete",
  reason: null,
  result: {
    input_id: "original-input",
    result_id: "original-content",
    categories: [
      { variable_id: "x", code_id: "a", posterior },
      {
        variable_id: "x",
        code_id: "b",
        posterior: { ...posterior, median: 0.5, q025: 0.4, q975: 0.6 },
      },
    ],
    differences: [
      {
        variable_id: "x",
        from_code_id: "b",
        to_code_id: "a",
        posterior: { ...posterior, median: -0.2, q025: -0.3, q975: -0.1 },
      },
      {
        variable_id: "x",
        from_code_id: "a",
        to_code_id: "b",
        posterior: { ...posterior, median: 0.2, q025: 0.1, q975: 0.3 },
      },
    ],
    continuous: [
      {
        variable_id: "z",
        unit: "km",
        observed_min: 10,
        observed_max: 90,
        q25: 30,
        q75: 70,
        points: [
          { value: 10, posterior },
          {
            value: 90,
            posterior: { ...posterior, median: 0.5, q025: 0.4, q975: 0.6 },
          },
        ],
        difference: { ...posterior, median: 0.2, q025: 0.1, q975: 0.3 },
        difference_reason: null,
      },
    ],
  },
} as Saved["category_probabilities"];
