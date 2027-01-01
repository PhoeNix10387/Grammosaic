import { expect, it } from "vitest";
import {
  readResearchElementsDrop,
  researchReferenceKey,
  RESEARCH_ELEMENT_MIME,
} from "./ResearchElement";
function drop(reference: object) {
  return readResearchElementsDrop({
    types: [RESEARCH_ELEMENT_MIME],
    getData: () =>
      JSON.stringify({ researchId: "study", references: [reference] }),
  });
}
it("requires an exact version when attaching a research project", () => {
  const ref = { kind:"project" as const, project_id:"p", revision:"a" };
  expect(drop(ref)?.references).toEqual([ref]);
  expect(drop({...ref, revision:""})).toBeNull();
  expect(drop({...ref, project_id:""})).toBeNull();
  expect(researchReferenceKey(ref)).not.toBe(researchReferenceKey({...ref, revision:"b"}));
});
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
{kind:"code",run_id:"saved",artifact_name:"comparison.science.json"},
{kind:"code",run_id:"other",artifact_name:"comparison.science.json"},
    { kind: "reduction", calculation_id: "fit", component_index: 2 },
  ])
    expect(drop(ref)?.references).toEqual([ref]);
});
it("rejects incomplete comparison and invalid reduction identities at drop", () => {
  for (const ref of [
{kind:"code",run_id:"",artifact_name:"comparison.csv"},
    { kind: "report", report_id: "" },
    { kind: "reduction", calculation_id: "fit", component_index: 0 },
  ])
    expect(drop(ref)).toBeNull();
});

it("requires an inline processing draft with a valid focus", () => {
  const draft = {
    variables: [],
    focus: { variable_ids: [], sample_variables: null },
    transform_draft: null,
  };
  expect(drop({ kind: "processing_draft", draft })?.references).toEqual([
    { kind: "processing_draft", draft },
  ]);
  expect(drop({ kind: "processing_draft" })).toBeNull();
  expect(drop({ kind: "processing_draft", draft: { ...draft, focus: null } })).toBeNull();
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

it("uses set identity for code evidence but preserves order, population and role in the citation", () => {
  const chart = { kind: "code" as const, run_id: "a", artifact_name: "x.view.json", selection_ids: ["B", "A"] };
  const focus = { run_id: "b", artifact_name: "sample.csv", row_indices: [12, 3],
    role: "numerator" as const, reference_rows: [30, 3, 12] };
  const original = { ...chart, member_focus: focus };
  const key = researchReferenceKey(original);
  expect(researchReferenceKey({...chart, selection_ids:["A", "B"], member_focus: {
    ...focus, row_indices: [3, 12], reference_rows: [3, 12, 30],
  }})).toBe(key);
  expect(researchReferenceKey({...chart, member_focus: {...focus, reference_rows:[3, 12, 29]}})).not.toBe(key);
  expect(researchReferenceKey({...chart, member_focus: {...focus, role:"records"}})).not.toBe(key);
  expect(original.selection_ids).toEqual(["B", "A"]);
  expect(focus.row_indices).toEqual([12, 3]);
  expect(focus.reference_rows).toEqual([30, 3, 12]);
  const table = {kind:"code" as const,run_id:"b",artifact_name:"sample.csv"};
  expect(researchReferenceKey({...table, row_indices: [3, 12]}))
    .toBe(researchReferenceKey({...table, row_indices:[12, 3]}));
});

it("admits zero-count chart cells but rejects malformed member coordinates at drop time", () => {
  const chart = {kind:"code", run_id:"a", artifact_name:"x.view.json", selection_ids:["A"]};
  const focus = {run_id:"b", artifact_name:"sample.csv", role:"numerator", row_indices:[], reference_rows:[2,7]};
  const ref = {...chart, member_focus:focus};
  expect(drop(ref)?.references).toEqual([ref]);
  expect(drop({...ref, selection_ids:null})).toBeNull();
  for (const bad of [{row_indices:null}, {role:"invalid"}, {row_indices:[1,-1]}, {reference_rows:[7,7]}, {run_id:""}])
    expect(drop({...chart, member_focus:{...focus,...bad}})).toBeNull();
});

it("accepts one verified upload for a chart focus and rejects mixed original identities", () => {
  const upload={file_id:"first",sha256:"c".repeat(64),filename:"survey.tsv"};
  const chart={kind:"code",run_id:"run",artifact_name:"summary.view.json",selection_ids:["bar"]};
  const member_focus={upload,role:"numerator",row_indices:[],reference_rows:[0,8]};
  expect(drop({...chart,member_focus})?.references).toEqual([{...chart,member_focus}]);
  for (const bad of [{run_id:"run"},{artifact_name:upload.filename},{upload:{...upload,filename:""}},
    {upload:{...upload,sha256:"bad"}},{upload:{...upload,file_id:""}},{upload:null}])
    expect(drop({...chart,member_focus:{...member_focus,...bad}})).toBeNull();
});

it("retains an exact family comparison and refuses ambiguous result selections", () => {
const ref = {kind:"code",run_id:"saved",artifact_name:"contrasts.view.json",selection_ids:["a:b:x→y"]};
expect(drop(ref)?.references).toEqual([ref]);
expect(drop({...ref,row_indices:[0]})).toBeNull();
expect(drop({...ref,selection_ids:[""]})).toBeNull();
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
