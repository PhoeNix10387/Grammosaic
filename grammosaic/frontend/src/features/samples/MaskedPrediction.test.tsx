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
import { MaskedPrediction, type ValidationSummary } from "./MaskedPrediction";
vi.mock("../../shared/api/client", async (importOriginal) => ({
  ...(await importOriginal<object>()),
  request: vi.fn(),
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
const row = {
  group_key: "family",
  training_membership: "other_partition_same_group",
  masked_units: 5,
  paired_scored_units: 3,
  excluded_unknown_group_units: 1,
  unsupported_units: 2,
  unsupported_reasons: { no_training_targets: 1, no_comparable_predictors: 1 },
  paired_baseline: { accuracy: 0.7, brier_score: 0.2 },
  paired_informative: { accuracy: 0.65, brier_score: 0.18 },
} as const;
const info: ValidationSummary = {
  target: { measurement_id: "X", name: "Outcome" },
  predictors: [{ measurement_id: "A", name: "Profile" }],
  target_kind: "categorical",
  target_units: 7,
  known_target_units: 6,
  seed: 3,
  neighbor_count: 5,
  protocols: { within_group: row },
};
it("does not read members until requested and follows a held-out record to the same split", async () => {
  vi.mocked(request)
    .mockResolvedValueOnce({
      total: 3,
      members: [
        {
          unit_id: "a",
          original: { label: "Alpha" },
          observed: 0,
          baseline: { value: "Ref" },
          informative: { value: "Candidate" },
          fold: 13,
        },
      ],
    })
    .mockResolvedValueOnce({
      total: 1,
      training_count: 1,
      test_count: 4,
      members: [{ unit_id: "b", original: { label: "Beta" }, observed: 1 }],
    });
  render(<MaskedPrediction value={info} research="one" resultRef="result:f" />);
  const summary = within(
    screen.getByRole("table", { name: "同一批记录上的预测比较" }),
  );
  expect(summary.getByText("越高越好")).toBeTruthy();
  expect(summary.getByText("越低越好")).toBeTruthy();
  expect(summary.getByText("70%")).toBeTruthy();
  expect(summary.getByText("0.18")).toBeTruthy();
  expect(request).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("3 / 5"));
  await screen.findByText("Alpha");
  expect(screen.getByText("0")).toBeTruthy();
  fireEvent.click(screen.getByText("查看划分"));
  await screen.findByText("Beta");
  expect(screen.queryByText("Candidate")).toBeNull();
  const [path, args] = vi.mocked(request).mock.calls[1];
  expect(path).toBe("/researches/one/samples/validation/read");
  expect(JSON.parse(String(args?.body))).toMatchObject({
    fold: 13,
    protocol: "within_group",
    scope: "training",
    result_ref: "result:f",
  });
});
it("reports only absolute error for numeric data and does not turn an absent score into zero", () => {
  render(
    <MaskedPrediction
      research="one"
      resultRef="result:g"
      value={{
        ...info,
        target_kind: "numeric",
        protocols: {
          held_out_area: {
            ...row,
            group_key: "area",
            training_membership: "other_groups",
            paired_baseline: { mae: 0 },
            paired_informative: { mae: null },
          },
        },
      }}
    />,
  );
  expect(screen.getByText("留出整个地区")).toBeTruthy();
  expect(screen.getByText("无法比较")).toBeTruthy();
  expect(screen.queryByText("越高越好")).toBeNull();
});
