// @vitest-environment jsdom
import React from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { SupportReview } from "./SupportReview";
import { frozenReviewApi } from "../../shared/api/frozenReviews";
import type { RelationshipPlan } from "../../shared/api/relationships";
import type { PreparedRelationship } from "./RelationshipSpecification";
vi.mock("../../shared/api/frozenReviews", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../shared/api/frozenReviews")>()),
  frozenReviewApi: { support: vi.fn() },
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
const binding = {
  source_preparation_id: "ordinary",
  catalog_context_id: "catalog",
};
const prepared = {
  id: "job",
  status: "ready",
  generation: 7,
  source_preparation_id: "ordinary",
  preparation_id: "readable",
  catalog_context_id: "catalog",
  frozen_binding: binding,
} as PreparedRelationship;
const plan = {
  id: "plan",
  revision: 2,
  preparation: {
    preparation_job_id: "job",
    source_preparation_id: "ordinary",
    preparation_id: "readable",
    catalog_context_id: "catalog",
  },
  specification: { version: "wide-additive-binary-relationship-v3" },
} as RelationshipPlan;
function response() {
  return {
    plan,
    preparation_job_id: "job",
    generation: 7,
    read_only: true,
    execution_authorized: false,
    current_selection_matches: true,
    current_specification_matches: true,
    value: {
      status: "blocked",
      binding,
      input_id: null,
      numerical_input_created: false,
      execution_authorized: false,
      issues: [{ code: "missing_prior", message: "类别先验尚未填写" }],
      checks: {
        completed_stages: ["source-support"],
        scanned_wide_rows: 11,
        total_wide_rows: 25,
        stopped_stage: "prior",
        exhaustive_within_support_checks: false,
        not_checked: ["numerical-input", "posterior-checks"],
      },
      counts: null,
      x_inventory: [],
      y_inventory: [],
      parameters: [],
    },
  };
}
it("checks only explicitly saved original revision without producing or authorizing an input", async () => {
  vi.mocked(frozenReviewApi.support).mockResolvedValue(response() as never);
  render(
    <SupportReview
      research="r"
      plan={plan}
      prepared={prepared}
      disabled={false}
    />,
  );
  expect(frozenReviewApi.support).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button"));
  fireEvent.click(screen.getByRole("button"));
  await screen.findByText("支持检查受阻");
  expect(frozenReviewApi.support).toHaveBeenCalledOnce();
  expect(frozenReviewApi.support).toHaveBeenCalledWith(
    "r",
    "plan",
    {
      source_preparation_id: "ordinary",
      preparation_id: "readable",
      expected_generation: 7,
      revision: 2,
    },
    expect.any(AbortSignal),
  );
  expect(screen.getByText(/检查宽行 11 \/ 25/)).toBeTruthy();
  expect(screen.getByText(/后验检查/)).toBeTruthy();
  expect(screen.getByText("类别先验尚未填写")).toBeTruthy();
  expect(screen.queryByText(/missing_prior/)).toBeNull();
  expect(document.querySelector("pre")).toBeNull();
});
it("rejects a different plan at the same revision and preserves explicit retry", async () => {
  vi.mocked(frozenReviewApi.support).mockResolvedValue({
    ...response(),
    plan: { ...plan, id: "other" },
  } as never);
  render(
    <SupportReview
      research="r"
      plan={plan}
      prepared={prepared}
      disabled={false}
    />,
  );
  fireEvent.click(screen.getByRole("button"));
  await screen.findByRole("alert");
  expect(screen.queryByText("支持检查受阻")).toBeNull();
  vi.mocked(frozenReviewApi.support).mockResolvedValue(response() as never);
  fireEvent.click(screen.getByRole("button", { name: "重试读取" }));
  await waitFor(() => expect(screen.getByText("支持检查受阻")).toBeTruthy());
});

it("keeps saved scientific support and prior values readable", async () => {
  const value = response();
  vi.mocked(frozenReviewApi.support).mockResolvedValue({
    ...value,
    plan: {
      ...plan,
      specification: {
        ...plan.specification,
        y_codes: { yes: 1, no: 0 },
        intercept_prior: { center: -1, sd: 2 },
        parameters: {
          phylogeny: { sigma: 1.5, probability: 0.1 },
          spatial: null,
        },
      },
    },
    value: {
      ...value.value,
      counts: {
        candidate_rows: 30,
        languages: 15,
        societies: 20,
        contributions: 25,
        weight_sum: 15,
      },
      terms: [
        {
          variable_id: "internal-term",
          label: "家庭结构",
          representation_reason: "按原类别表示",
          kind: "nominal",
          prior: { pairwise_log_odds_sd: 1.25 },
          category_support: [
            {
              code_id: "one",
              label: "单一家庭",
              languages: 9,
              weight_sum: 7.5,
              included_in_candidate: true,
            },
          ],
        },
      ],
    },
  } as never);
  render(
    <SupportReview
      research="r"
      plan={plan}
      prepared={prepared}
      disabled={false}
    />,
  );
  fireEvent.click(screen.getByRole("button"));
  await screen.findByText("家庭结构");
  expect(screen.getByText(/单一家庭：9 语言；权重 7.5/)).toBeTruthy();
  expect(screen.getByText(/类别差先验标准差：1.25/)).toBeTruthy();
  expect(screen.getByText(/纳入语言 15/)).toBeTruthy();
  expect(screen.getByText(/截距先验中心 -1；标准差 2/)).toBeTruthy();
  expect(screen.queryByText(/internal-term/)).toBeNull();
});
