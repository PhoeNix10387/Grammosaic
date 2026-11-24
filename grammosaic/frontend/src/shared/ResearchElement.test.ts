import { expect, it } from "vitest";
import {
  readResearchElementsDrop,
  RESEARCH_ELEMENT_MIME,
} from "./ResearchElement";
const result = {
  result_id: "saved-result",
  input_id: "actual-input",
  content_result_id: "content",
};
function drop(reference: object) {
  return readResearchElementsDrop({
    types: [RESEARCH_ELEMENT_MIME],
    getData: () =>
      JSON.stringify({ researchId: "study", references: [reference] }),
  });
}
it("accepts a research overview or one exact graph selection", () => {
  for (const ref of [
    { kind: "research_path" },
    { kind: "research_path", node_id: "work" },
    { kind: "research_path", edge_id: "reason" },
  ])
    expect(drop(ref)?.references).toEqual([ref]);
  expect(
    drop({ kind: "research_path", node_id: "work", edge_id: "reason" }),
  ).toBeNull();
  expect(drop({ kind: "research_path", node_id: "" })).toBeNull();
});
it("accepts saved report, two original results and a saved reduction axis", () => {
  for (const ref of [
    { kind: "report", report_id: "report" },
    {
      kind: "comparison",
      left: result,
      right: { ...result, result_id: "other" },
    },
    { kind: "reduction", calculation_id: "fit", component_index: 2 },
  ])
    expect(drop(ref)?.references).toEqual([ref]);
});
it("rejects incomplete comparison and invalid reduction identities at drop", () => {
  for (const ref of [
    { kind: "comparison", left: result, right: { result_id: "other" } },
    { kind: "report", report_id: "" },
    { kind: "reduction", calculation_id: "fit", component_index: 0 },
  ])
    expect(drop(ref)).toBeNull();
});

it("accepts inline trial drafts and rejects retired live trial references", () => {
  const draft = {
    variables: [],
    focus: { variable_ids: [], sample_variables: null },
    transform_draft: null,
  };
  expect(drop({ kind: "trial", draft })?.references).toEqual([
    { kind: "trial", draft },
  ]);
  expect(
    drop({ kind: "trial", trial_id: "old", expected_version: 1 }),
  ).toBeNull();
  expect(drop({ kind: "trial", draft: { ...draft, focus: null } })).toBeNull();
});

it("retains the exact saved transform and selected original objects", () => {
  const ref = {
    kind: "transform",
    variable_id: "dplace:derived",
    input_variable_id: "dplace:EA012",
    object_keys: ["society:one"],
  };
  expect(drop(ref)?.references).toEqual([ref]);
  expect(
    drop({ ...ref, object_keys: ["society:one", "society:one"] }),
  ).toBeNull();
  expect(drop({ ...ref, object_keys: [] })).toBeNull();
  expect(drop({ ...ref, variable_id: "" })).toBeNull();
});

it("retains an exact family comparison and refuses ambiguous result selections", () => {
  const ref = {
    kind: "result",
    result_handle: "saved",
    input_id: "input",
    content_result_id: "result",
    family_comparison: {
      family_root: "a",
      comparison_family_root: "b",
      contrast_id: "x→y",
    },
  };
  expect(drop(ref)?.references).toEqual([ref]);
  expect(drop({ ...ref, contrast_index: 0 })).toBeNull();
  expect(drop({ ...ref, family_comparison: { family_root: "a" } })).toBeNull();
});

it("preserves code execution and artifact identities and rejects incomplete references", () => {
  for (const artifact_name of [null, "plots/figure.svg"]) {
    const ref = { kind: "code", run_id: "original-run", artifact_name };
    expect(drop(ref)?.references).toEqual([ref]);
  }
  expect(
    drop({ kind: "code", run_id: "", artifact_name: "figure.png" }),
  ).toBeNull();
  expect(
    drop({ kind: "code", run_id: "original-run", artifact_name: 3 }),
  ).toBeNull();
});

it("validates exact original CSV row selections at drag boundary", () => {
  const ref = { kind: "code", run_id: "run", artifact_name: "table.csv" };
  expect(drop({ ...ref, row_indices: [0, 3] })?.references).toEqual([
    { ...ref, row_indices: [0, 3] },
  ]);
  for (const row_indices of [[], [-1], [0.5], [0, 0], ["0"]])
    expect(drop({ ...ref, row_indices })).toBeNull();
  expect(drop({ ...ref, artifact_name: null, row_indices: [0] })).toBeNull();
});

it("validates manifest object IDs and rejects mixed selection identities", () => {
  const ref = { kind: "code", run_id: "run", artifact_name: "plot.view.json" };
  expect(drop({ ...ref, selection_ids: ["a", "b"] })?.references).toEqual([
    { ...ref, selection_ids: ["a", "b"] },
  ]);
  for (const selection_ids of [[], ["a", "a"], [""], [1]])
    expect(drop({ ...ref, selection_ids })).toBeNull();
  expect(drop({ ...ref, selection_ids: ["a"], row_indices: [0] })).toBeNull();
  expect(
    drop({ ...ref, artifact_name: null, selection_ids: ["a"] }),
  ).toBeNull();
});
