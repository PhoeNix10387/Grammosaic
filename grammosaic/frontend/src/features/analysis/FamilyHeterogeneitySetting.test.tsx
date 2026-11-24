// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  FamilyHeterogeneitySetting,
  applyModelPreset,
} from "./FamilyHeterogeneitySetting";
import {
  definitionForm,
  definitionFromForm,
  emptyDefinition,
} from "./planDefinition";
afterEach(cleanup);
const initial = () => ({
  ...definitionForm(emptyDefinition()),
  terms: [{ variable_id: "x", kind: "nominal" }],
});
it("adds baseline by recommendation and lets coefficient remain independently", () => {
  const onChange = vi.fn();
  const props = { names: { x: "居住方式" }, disabled: false, onChange };
  const { rerender } = render(
    <FamilyHeterogeneitySetting {...props} form={initial()} />,
  );
  fireEvent.click(screen.getByRole("checkbox", { name: "语系变系数" }));
  const enabled = onChange.mock.calls[0][0];
  expect(enabled.familyHeterogeneity.intercept_prior).toEqual({
    sigma: "1",
    probability: "0.05",
  });
  expect(enabled.familyHeterogeneity.coefficient.focal_variable_id).toBe("x");
  rerender(<FamilyHeterogeneitySetting {...props} form={enabled} />);
  fireEvent.click(screen.getByRole("checkbox", { name: "语系变截距" }));
  const independent = onChange.mock.calls[1][0];
  const definition = definitionFromForm(independent);
  expect(definition.family_heterogeneity?.intercept_prior).toBeNull();
  expect(definition.family_heterogeneity?.coefficient?.focal_variable_id).toBe(
    "x",
  );
  expect(definitionForm(definition).familyHeterogeneity).toEqual(
    independent.familyHeterogeneity,
  );
  expect(definition.parameters).toEqual(emptyDefinition().parameters);
});
it("four presets fill the shared configuration without computation", () => {
  const form = initial();
  for (const preset of ["common", "baseline", "association"] as const) {
    const next = applyModelPreset(form, preset);
    expect(next.terms).toEqual(form.terms);
    expect(next.phylogenyEnabled && next.spatialEnabled).toBe(true);
    expect(!!next.familyHeterogeneity?.intercept_prior).toBe(
      preset !== "common",
    );
    expect(!!next.familyHeterogeneity?.coefficient).toBe(
      preset === "association",
    );
  }
  const background = applyModelPreset(form, "background");
  expect(background.terms).toEqual([]);
  expect(background.familyHeterogeneity).toBeUndefined();
});
it("empty X permits independent background blocks and disables coefficient", () => {
  const form = {
    ...definitionForm(emptyDefinition()),
    phylogenyEnabled: false,
    spatialEnabled: false,
  };
  render(
    <FamilyHeterogeneitySetting
      form={form}
      names={{}}
      disabled={false}
      onChange={vi.fn()}
    />,
  );
  expect(
    (screen.getByRole("checkbox", { name: "语系变系数" }) as HTMLInputElement)
      .disabled,
  ).toBe(true);
  const definition = definitionFromForm(form);
  expect(definition.terms).toEqual([]);
  expect(definition.parameters).toEqual({ phylogeny: null, spatial: null });
});

it("decomposition preset uses separate priors and common within slope, and round trips", () => {
  const form = {
    ...initial(),
    terms: [
      {
        variable_id: "x",
        kind: "continuous",
        prior: { version: "independent-gaussian-v1", center: 0.2, sd: 0.7 },
      },
    ],
  };
  const next = applyModelPreset(form, "decomposition");
  expect(next.familyHeterogeneity?.intercept_prior).toBeTruthy();
  expect(next.familyHeterogeneity?.coefficient).toBeNull();
  expect(next.familyDecomposition?.between_prior).toEqual(form.terms[0].prior);
  next.phylogenyEnabled = false;
  next.spatialEnabled = false;
  const saved = definitionFromForm(next);
  expect(saved.family_decomposition?.focal_variable_id).toBe("x");
  expect(definitionForm(saved).familyDecomposition).toEqual(
    next.familyDecomposition,
  );
  expect(
    definitionFromForm({ ...next, terms: [] }).family_decomposition,
  ).toBeNull();
  expect(applyModelPreset(next, "common").familyDecomposition).toBeUndefined();
});
it("categorical decomposition keeps distinct centered priors across saved state", () => {
  const form = applyModelPreset(
    {
      ...initial(),
      terms: [
        {
          variable_id: "x",
          kind: "ordinal",
          code_ids: ["a", "b"],
          prior: {
            version: "symmetric-centered-index-gaussian-v1",
            pairwise_log_odds_sd: 0.8,
          },
        },
      ],
    },
    "decomposition",
  );
  form.phylogenyEnabled = false;
  form.spatialEnabled = false;
  form.familyDecomposition!.between_prior = {
    version: "symmetric-centered-index-gaussian-v1",
    pairwise_log_odds_sd: "1.3",
  };
  const saved = definitionFromForm(form);
  expect(saved.family_decomposition?.between_prior).toEqual({
    version: "symmetric-centered-index-gaussian-v1",
    pairwise_log_odds_sd: 1.3,
  });
  expect(saved.terms[0].prior).toEqual({
    version: "symmetric-centered-index-gaussian-v1",
    pairwise_log_odds_sd: 0.8,
  });
  expect(definitionFromForm(definitionForm(saved))).toEqual(saved);
});
it("decomposition focal and varying coefficient stay aligned and between prior is editable", () => {
  const form = applyModelPreset(
    {
      ...initial(),
      terms: [
        {
          variable_id: "x",
          kind: "nominal",
          prior: {
            version: "symmetric-centered-index-gaussian-v1",
            pairwise_log_odds_sd: 1,
          },
        },
        {
          variable_id: "z",
          kind: "continuous",
          prior: { version: "independent-gaussian-v1", center: 0, sd: 2 },
        },
      ],
    },
    "decomposition",
  );
  const onChange = vi.fn();
  const props = { names: { x: "类别", z: "数值" }, disabled: false, onChange };
  const { rerender } = render(
    <FamilyHeterogeneitySetting {...props} form={form} />,
  );
  fireEvent.click(screen.getByRole("checkbox", { name: "语系变系数" }));
  const varying = onChange.mock.calls[0][0];
  rerender(<FamilyHeterogeneitySetting {...props} form={varying} />);
  fireEvent.change(screen.getByRole("combobox", { name: "分解对应的 X" }), {
    target: { value: "z" },
  });
  const changed = onChange.mock.calls[1][0];
  expect(changed.familyDecomposition.focal_variable_id).toBe("z");
  expect(changed.familyHeterogeneity.coefficient.focal_variable_id).toBe("z");
  rerender(<FamilyHeterogeneitySetting {...props} form={changed} />);
  fireEvent.change(screen.getByLabelText("组间先验标准差"), {
    target: { value: "3" },
  });
  const edited = onChange.mock.calls[2][0];
  expect(edited.familyDecomposition.between_prior.sd).toBe("3");
  expect(edited.terms[1].prior.sd).toBe(2);
  fireEvent.click(screen.getByRole("checkbox", { name: "语系组间—组内分解" }));
  expect(onChange.mock.calls[3][0].familyDecomposition).toBeUndefined();
});

it("previews a replacement without changing the method until applied", () => {
  const onChange = vi.fn();
  const onPreset = vi.fn();
  render(
    <FamilyHeterogeneitySetting
      form={initial()}
      names={{ x: "Residence" }}
      disabled={false}
      onChange={onChange}
      onPreset={onPreset}
    />,
  );
  fireEvent.change(screen.getByLabelText("选择推荐配置"), {
    target: { value: "background" },
  });
  expect(screen.getByRole("status").textContent).toContain("移出全部 1 项 X");
  expect(onChange).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "应用配置" }));
  expect(onChange.mock.calls[0][0].terms).toEqual([]);
  expect(onPreset).toHaveBeenCalledWith("background");
});
