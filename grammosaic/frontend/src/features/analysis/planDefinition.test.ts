import { expect, it } from "vitest";
import {
  definitionForm,
  definitionFromForm,
  emptyDefinition,
} from "./planDefinition";

it("keeps undecided configuration empty through editing and adoption", () => {
  const definition = emptyDefinition();
  const form = definitionForm(definition);
  expect(form.interceptCenter).toBe("");
  expect(form.parameters?.mesh_globe).toBe("");
  expect(definitionFromForm(form)).toEqual(definition);
});
it("rejects malformed numeric text instead of silently clearing adopted configuration", () => {
  const form = definitionForm(emptyDefinition());
  expect(() =>
    definitionFromForm({
      ...form,
      phylogenyEnabled: true,
      parameters: { ...form.parameters!, phylo_sigma: "not a number" },
    }),
  ).toThrow("无效数字");
});
it("preserves all adopted Y codes when editing unrelated fields", () => {
  const definition = {
    ...emptyDefinition(),
    y_id: "grambank:GB001",
    y_codes: { yes: 1, maybe: 1, no: 0 },
  };
  expect(
    definitionFromForm(
      {
        ...definitionForm(definition),
        interceptCenter: "0",
        interceptSd: "1.5",
      },
      definition,
    ).y_codes,
  ).toEqual(definition.y_codes);
});
it("adopts source-free representation choices and numeric prior values", () => {
  const form = {
    ...definitionForm(emptyDefinition()),
    terms: [
      {
        kind: "nominal",
        variable_id: "dplace:EA001",
        levels: [
          { code_id: "a", label: "A", source: { pointer: "original" } },
          { code_id: "b", label: "B" },
        ],
        prior: { pairwise_log_odds_sd: "0.7" },
        representation_reason: "比较原类别",
      },
    ],
  };
  expect(definitionFromForm(form).terms).toEqual([
    {
      kind: "nominal",
      variable_id: "dplace:EA001",
      code_ids: ["a", "b"],
      ordered_code_ids: null,
      prior: {
        version: "symmetric-centered-index-gaussian-v1",
        pairwise_log_odds_sd: 0.7,
      },
      representation_reason: "比较原类别",
    },
  ]);
});

it("retains a partially decided intercept through save and reload", () => {
  const form = {
    ...definitionForm(emptyDefinition()),
    interceptCenter: "2",
    interceptSd: "",
  };
  const adopted = definitionFromForm(form);
  expect(adopted.intercept_prior).toEqual({
    version: "independent-gaussian-v1",
    center: 2,
    sd: null,
  });
  const restored = definitionForm(adopted);
  expect(restored.interceptCenter).toBe("2");
  expect(restored.interceptSd).toBe("");
  expect(definitionFromForm(restored)).toEqual(adopted);
});
it("retains partial continuous priors and natural scales through save and reload", () => {
  const form = {
    ...definitionForm(emptyDefinition()),
    terms: [
      {
        kind: "continuous",
        variable_id: "dplace:EA001",
        transform: "identity",
        unit: "year",
        prior: { center: "", sd: "0.8" },
        scale: {
          kind: "natural_unit",
          reference: "2",
          amount: "",
          unit: "year",
        },
      },
    ],
  };
  const adopted = definitionFromForm(form);
  expect(adopted.terms[0]).toMatchObject({
    prior: { center: null, sd: 0.8 },
    scale: { kind: "natural_unit", reference: 2, amount: null, unit: "year" },
  });
  expect(definitionFromForm(definitionForm(adopted))).toEqual(adopted);
});
it("retains an explicitly chosen natural-unit scale before its numbers are decided", () => {
  const form = {
    ...definitionForm(emptyDefinition()),
    terms: [
      {
        kind: "continuous",
        variable_id: "dplace:EA001",
        scale: { kind: "natural_unit", reference: "", amount: "" },
      },
    ],
  };
  expect(definitionFromForm(form).terms[0]).toMatchObject({
    scale: { kind: "natural_unit", reference: null, amount: null, unit: null },
  });
});
