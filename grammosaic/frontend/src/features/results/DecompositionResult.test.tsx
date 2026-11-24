// @vitest-environment jsdom
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { DecompositionResult } from "./DecompositionResult";
import { syntheticResultValue } from "./syntheticResult.fixture";

it("keeps both layers and their joint difference beside design support, with all category pairs selectable", () => {
  const value = structuredClone(syntheticResultValue);
  value.parameters = [];
  const posterior = { mean: 0, sd: 1, q025: -1, median: 0, q975: 1 };
  value.family_decomposition = {
    focal_variable_id: value.input.terms[0].variable_id,
    kind: "nominal",
    support: { within_rank: 0 },
    conditioning: "Frozen family composition",
    reference_language_keys: ["L1"],
    method: "same_joint_posterior_draws",
    contrasts: ["a→b", "a→c"].flatMap((contrast_id) =>
      (
        ["within_family", "between_family", "between_minus_within"] as const
      ).map((estimand) => ({
        contrast_id,
        estimand,
        parameter_weights: {},
        log_odds: posterior,
        odds_ratio: { mean: 1, sd: 1, q025: 0.3, median: 1, q975: 3 },
        identified_by_design: false,
        has_focal_direction_support: false,
        information_reason: "No within variation",
        unit: "log_odds",
      })),
    ),
  };
  render(
    <DecompositionResult
      value={value}
      variable={value.input.terms[0].variable_id}
    />,
  );
  expect(screen.getAllByText("层间差 · 之间 − 内部").length).toBeGreaterThan(0);
  expect(
    screen.getAllByRole("cell", { name: /No within variation/ }),
  ).toHaveLength(9);
  fireEvent.change(screen.getByLabelText("两层关系对比"), {
    target: { value: "a→c" },
  });
  expect(
    (screen.getByLabelText("两层关系对比") as HTMLSelectElement).value,
  ).toBe("a→c");
  expect(screen.getByText("全部类别对比、原始类别系数与支持")).toBeTruthy();
});
