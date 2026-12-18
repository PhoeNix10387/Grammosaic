// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  workspaceApi,
  type ExplorationResult,
  type Material,
  type ReductionSummary,
  type TransformSummary,
} from "../../shared/api/workspace";
import type { Study } from "../../shared/study";
import {
  MaterialProcessingWorkspace,
  type MaterialProcessingDraft,
} from "./MaterialProcessingWorkspace";

vi.mock("../../shared/api/workspace", () => ({
  workspaceApi: {
    explore: vi.fn(),
    materialScopeOptions: vi.fn(),
    scopeMaterials: vi.fn(),
    transformMaterials: vi.fn(),
    transformComparison: vi.fn(),
    reduction: vi.fn(),
    selectMaterialReductionComponents: vi.fn(),
  },
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
const study = {
  server: { id: "research", reductions: [] },
  flush: vi.fn().mockResolvedValue(undefined),
  refresh: vi.fn().mockResolvedValue(undefined),
} as unknown as Study;

const language: Material = {
  id: "exact-language-id",
  name: "语言 A",
  measurement: { id: "grambank:A", sha256: "a" },
  scope: { kind: "language", family_roots: null },
};
const society: Material = {
  id: "exact-society-id",
  name: "社会 B",
  measurement: { id: "dplace:B", sha256: "b" },
  scope: { kind: "society", society_areas: null },
};

const numericDefinition = {
  value_domain: { unit: "days", categories: [] },
};

it("waits for new harmonized materials before requesting a joint sample preview", async () => {
  const scoped = {
    ...language,
    id: "scoped-language",
    scope: { kind: "language" as const, family_roots: ["family"] },
  };
  vi.mocked(workspaceApi.materialScopeOptions).mockResolvedValue({
    nodes: [{ id: "family", name: "Family A", parent_id: null }],
    areas: [],
  });
  vi.mocked(workspaceApi.explore).mockResolvedValue({} as ExplorationResult);
  const props = {
    study,
    mode: "scope" as const,
    onDraftChange: vi.fn(),
    onOpenMaterials: vi.fn(),
  };
  const view = render(
    <MaterialProcessingWorkspace
      {...props}
      materials={[language, scoped, society]}
    />,
  );
  const languageMode = await screen.findByLabelText("语言包含范围");
  expect(screen.queryByRole("checkbox", { name: "纳入 Family A" })).toBeNull();
  expect(screen.queryByRole("checkbox", { name: "排除 Family A" })).toBeNull();
  expect(props.onDraftChange).not.toHaveBeenCalled();
  fireEvent.change(languageMode, { target: { value: "groups" } });
  fireEvent.click(screen.getByLabelText("纳入 Family A"));
  expect(screen.getByText(/同侧材料的保存范围不同/)).toBeTruthy();
  expect(workspaceApi.explore).not.toHaveBeenCalled();
  expect(
    screen.getByText(
      "待按草稿范围保存 · 语言 A（Grambank A，全部来源）、语言 A（Grambank A，Family A）",
    ),
  ).toBeTruthy();
  expect(props.onDraftChange).toHaveBeenLastCalledWith({
    input_materials: [language, scoped, society],
    scopes: {
      language: {
        kind: "language",
        family_roots: ["family"],
        excluded_family_roots: [],
      },
    },
  });

  const harmonized = {
    ...language,
    id: "harmonized-language",
    scope: { ...scoped.scope, excluded_family_roots: [] },
  };
  view.rerender(
    <MaterialProcessingWorkspace {...props} materials={[harmonized, scoped]} />,
  );
  await waitFor(() =>
    expect(workspaceApi.explore).toHaveBeenCalledExactlyOnceWith(
      "research",
      {
        variables: [harmonized.id, scoped.id],
        input_materials: [harmonized, scoped],
        sample_variables: [harmonized.id, scoped.id],
        offset: 0,
        limit: 1,
      },
      expect.any(AbortSignal),
    ),
  );
});

it("preserves the input group and draft through failure, then shows the saved comparison and reuses its material", async () => {
  vi.mocked(workspaceApi.explore).mockImplementation(
    async (_, query) =>
      ({
        variables: [
          {
            measurement: numericDefinition,
            distribution_kind: "continuous",
            recode_code_ids: [],
          },
        ],
        descriptive: {
          variables: [
            { variable_id: query.variables[0], valid: 2, categories: [] },
          ],
        },
      }) as unknown as ExplorationResult,
  );
  const result = {
    ...society,
    id: "returned-id",
    name: "合成指标",
    measurement: { id: "saved:derived", sha256: "derived" },
  };
  const transform = vi
    .mocked(workspaceApi.transformMaterials)
    .mockRejectedValueOnce(new Error("暂时无法加工"))
    .mockResolvedValue({
      material: result,
      product: {
        name: result.name,
        measurement: result.measurement,
        input_variable_ids: [society.measurement.id, language.measurement.id],
        method: { kind: "formula", expression: "x1 + x2" },
        counts: {},
        fixed_parameters: {},
      } as TransformSummary,
    });
  vi.mocked(workspaceApi.transformComparison).mockResolvedValue({
    variable_id: result.measurement.id,
    scope: null,
    unit: "original_society_record",
    method: { kind: "formula", expression: "x1 + x2", unit: "days" },
    conditions: [],
    variables: [
      { id: society.measurement.id, name: society.name },
      { id: language.measurement.id, name: language.name },
      { id: result.measurement.id, name: result.name },
    ].map(({ id, name }) => ({
      variable_id: id,
      name,
      measurement_unit: "days",
      distribution: {
        variable_id: id,
        column_id: id,
        kind: "continuous",
        valid_units: 1,
        excluded_units: 0,
        weight: 1,
      },
    })),
    rows: [
      {
        object_key: "society:one",
        name: "实际原对象",
        unit: "original_society_record",
        values: {
          [society.measurement.id]: {
            value: 1,
            reason: "usable",
            observations: [],
          },
          [language.measurement.id]: {
            value: 2,
            reason: "usable",
            observations: [],
          },
          [result.measurement.id]: {
            value: 3,
            reason: "usable",
            observations: [],
          },
        },
      },
    ],
  });
  const onOpenMaterials = vi.fn();
  const onDraftChange = vi.fn();
  const view = render(
    <MaterialProcessingWorkspace
      study={study}
      materials={[society, language]}
      mode="transform"
      onDraftChange={onDraftChange}
      onOpenMaterials={onOpenMaterials}
    />,
  );
  fireEvent.click(await screen.findByRole("button", { name: /^公式 / }));
  fireEvent.change(screen.getByLabelText("加工公式"), {
    target: { value: "x1 + x2" },
  });
  fireEvent.click(screen.getByRole("button", { name: "原分布" }));
  fireEvent.change(screen.getByLabelText("查看原输入分布"), {
    target: { value: language.id },
  });
  expect(screen.getByLabelText<HTMLInputElement>("加工公式").value).toBe(
    "x1 + x2",
  );
  fireEvent.click(screen.getByRole("button", { name: "生成并存入材料架" }));
  await waitFor(() =>
    expect(workspaceApi.transformMaterials).toHaveBeenCalledWith(
      "research",
      expect.objectContaining({
        input_variable_ids: [society.id, language.id],
        method: expect.objectContaining({ expression: "x1 + x2" }),
      }),
    ),
  );
  expect((await screen.findByRole("alert")).textContent).toContain(
    "草稿已保留",
  );
  expect(screen.getByLabelText<HTMLInputElement>("加工公式").value).toBe(
    "x1 + x2",
  );
  expect(screen.getByLabelText<HTMLSelectElement>("查看原输入分布").value).toBe(
    language.id,
  );
  fireEvent.click(screen.getByRole("button", { name: "生成并存入材料架" }));
  expect(await screen.findByText("已存入材料架")).toBeTruthy();
  expect(transform.mock.calls[1][1]).toEqual(transform.mock.calls[0][1]);
  expect(await screen.findByLabelText("原对象加工前后配对图")).toBeTruthy();
  expect(screen.getByRole("region", { name: "加工前后变化" })).toBeTruthy();
  expect(
    document.querySelector(".material-processing-output > details"),
  ).toBeNull();
  expect(screen.queryByText("加工规则、参数与依据")).toBeNull();
  expect(screen.queryByRole("button", { name: "探索共同分布" })).toBeNull();
  expect(workspaceApi.transformComparison).toHaveBeenCalledExactlyOnceWith(
    "research",
    result.measurement.id,
    expect.any(AbortSignal),
  );
  expect(screen.queryByRole("button", { name: "已存入材料架" })).toBeNull();
  expect(screen.queryByRole("button", { name: "生成并存入材料架" })).toBeNull();
  expect(onOpenMaterials).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole("button", { name: "观察产物" }));
  expect(onOpenMaterials).toHaveBeenCalledWith(["returned-id"]);
  const completed = onDraftChange.mock.calls.at(-1)![0];
  expect(completed.output_material_id).toBe(result.id);
  expect(completed.editor).toContain("x1 + x2");
  view.unmount();
  vi.mocked(workspaceApi.explore).mockClear();
  const response = await transform.mock.results[1].value;
  const refreshed = {
    ...study,
    server: {
      ...study.server,
      materials: [society, language, result],
      products: [response.product],
    },
  };
  const reopen = (snapshot: MaterialProcessingDraft) => (
    <MaterialProcessingWorkspace
      study={refreshed}
      materials={[society, language]}
      mode="transform"
      draft={snapshot}
      onDraftChange={onDraftChange}
      onOpenMaterials={onOpenMaterials}
    />
  );
  const reopened = render(reopen(completed));
  expect(await screen.findByLabelText("原对象加工前后配对图")).toBeTruthy();
  expect(workspaceApi.explore).not.toHaveBeenCalled();
  expect(screen.queryByLabelText("加工公式")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "调整加工" }));
  const editing = onDraftChange.mock.calls.at(-1)![0];
  expect(editing.output_material_id).toBeNull();
  reopened.rerender(reopen(editing));
  expect(await screen.findByLabelText("加工公式")).toHaveProperty(
    "value",
    "x1 + x2",
  );
  expect(transform).toHaveBeenCalledTimes(2);
});

it("reports a saved calculation before any component save, and retries the original component request", async () => {
  vi.mocked(workspaceApi.explore).mockResolvedValue({
    variables: [
      {
        measurement: numericDefinition,
        distribution_kind: "continuous",
        recode_code_ids: [],
      },
    ],
  } as unknown as ExplorationResult);
  const summary: ReductionSummary = {
    id: "saved-fit",
    name: "PCA",
    input_variable_ids: [language.measurement.id, society.measurement.id],
    input_materials: [language, society],
    method: { kind: "reduction", algorithm: "pca" },
    component_count: 1,
    counts: {},
    estimation_scope: null,
  };
  vi.mocked(workspaceApi.transformMaterials).mockResolvedValue({
    reduction: summary,
  });
  vi.mocked(workspaceApi.reduction).mockResolvedValue({
    id: summary.id,
    request: {
      input_variable_ids: summary.input_variable_ids,
      method: summary.method,
      estimation_basis: "common_sample",
    },
    read_assets_id: "assets",
    source_variable_ids: summary.input_variable_ids,
    estimation_status: "estimated",
    estimation_members: ["a", "b"],
    counts: {},
    input_definitions: [],
    fixed_parameters: {},
    scores: [],
    observations: [],
    operation_chain: [],
    components: [
      {
        index: 1,
        name: "PCA 1",
        eigenvalue: 1,
        explained_ratio: 1,
        cumulative_ratio: 1,
        coefficients: [],
      },
    ],
  });
  const saveComponents = vi
    .mocked(workspaceApi.selectMaterialReductionComponents)
    .mockRejectedValueOnce(new Error("成分暂时无法保存"))
    .mockResolvedValueOnce({
      reduction_id: summary.id,
      products: [],
      materials: [{ ...language, id: "saved-component", name: "成分材料" }],
    });
  const onOpenMaterials = vi.fn();
  render(
    <MaterialProcessingWorkspace
      study={study}
      materials={[language, society]}
      mode="reduction"
      onDraftChange={vi.fn()}
      onOpenMaterials={onOpenMaterials}
    />,
  );
  fireEvent.click(await screen.findByRole("button", { name: /^降维 / }));
  expect(workspaceApi.transformMaterials).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "计算降维" }));
  expect(
    screen.getByText("正在计算降维…", { selector: "[role=status]" }),
  ).toBeTruthy();
  expect(await screen.findByText("降维计算已保存 · 1 个成分")).toBeTruthy();
  expect(screen.queryByText(/已存入材料架/)).toBeNull();
  expect(saveComponents).not.toHaveBeenCalled();
  const choice = await screen.findByRole<HTMLInputElement>("checkbox", {
    name: "取用 PCA 1",
  });
  fireEvent.click(choice);
  const save = screen.getByRole("button", { name: "将选中成分保存为材料 · 1" });
  fireEvent.click(save);
  expect(screen.getByText("正在保存选中成分…")).toBeTruthy();
  expect(await screen.findByText(/成分暂时无法保存/)).toBeTruthy();
  expect(choice.checked).toBe(true);
  fireEvent.click(save);
  expect(
    await screen.findByText("降维成分 · 已存入材料架 · 1 项"),
  ).toBeTruthy();
  expect(saveComponents.mock.calls[1]).toEqual(saveComponents.mock.calls[0]);
  expect(workspaceApi.transformMaterials).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button", { name: "观察产物" }));
  expect(onOpenMaterials).toHaveBeenCalledWith(["saved-component"]);
});

it("shows a partial scope save and retries only the failed side with the same operation ID", async () => {
  vi.mocked(workspaceApi.explore).mockResolvedValue({
    descriptive: {
      family_composition: [{ root: "family", units: 7 }],
      area_composition: [{ area: "Area B", units: 3 }],
    },
  } as unknown as ExplorationResult);
  vi.mocked(workspaceApi.materialScopeOptions).mockResolvedValue({
    nodes: [{ id: "family", name: "Family A", parent_id: null }],
    areas: ["Area B"],
  });
  const output = { ...language, id: "scoped-language", name: "语言范围变体" };
  const scope = vi
    .mocked(workspaceApi.scopeMaterials)
    .mockResolvedValueOnce({ materials: [output] })
    .mockRejectedValueOnce(new Error("暂时不可用"))
    .mockResolvedValueOnce({
      materials: [{ ...society, id: "scoped-society" }],
    });
  render(
    <MaterialProcessingWorkspace
      study={study}
      materials={[language, society]}
      mode="scope"
      onDraftChange={vi.fn()}
      onOpenMaterials={vi.fn()}
    />,
  );
  fireEvent.click(await screen.findByLabelText("排除 Family A"));
  expect(workspaceApi.explore).toHaveBeenCalledWith(
    "research",
    {
      variables: [language.id, society.id],
      input_materials: [language, society],
      sample_variables: [language.id, society.id],
      offset: 0,
      limit: 1,
    },
    expect.anything(),
  );
  expect(screen.getByText("列表计数来自原保存范围的共同样本。")).toBeTruthy();
  expect(screen.getByText("待按草稿范围保存 · 语言 A")).toBeTruthy();
  expect(
    screen.getByRole("button", { name: "保存材料范围 · 1 项" }),
  ).toBeTruthy();
  fireEvent.click(screen.getByLabelText("排除 Area B"));
  expect(screen.getByText("待按草稿范围保存 · 语言 A、社会 B")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "保存材料范围 · 2 项" }));
  expect(await screen.findByText("语言范围变体")).toBeTruthy();
  expect((await screen.findByRole("alert")).textContent).toContain(
    "社会 · Area · 1 项保存失败",
  );
  expect(scope.mock.calls[0][1]).toMatchObject({
    material_ids: [language.id],
    scope: {
      kind: "language",
      family_roots: null,
      excluded_family_roots: ["family"],
    },
  });
  expect(scope.mock.calls[1][1]).toMatchObject({
    material_ids: [society.id],
    scope: {
      kind: "society",
      society_areas: null,
      excluded_society_areas: ["Area B"],
    },
  });
  expect(
    screen.queryByRole("button", { name: "保存材料范围 · 1 项" }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "重试保存 社会 · Area" }));
  await waitFor(() => expect(scope).toHaveBeenCalledTimes(3));
  expect(scope.mock.calls[2][1]).toEqual(scope.mock.calls[1][1]);
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
});

it("restores an unfinished transform instead of replacing it with a valid default", async () => {
  vi.mocked(workspaceApi.explore).mockResolvedValue({
    variables: [
      {
        measurement: numericDefinition,
        distribution_kind: "continuous",
        recode_code_ids: [],
      },
    ],
  } as unknown as ExplorationResult);
  let draft: MaterialProcessingDraft | undefined;
  const onDraftChange = (value: MaterialProcessingDraft) => {
    draft = value;
  };
  const props = {
    study,
    materials: [society],
    mode: "transform" as const,
    onDraftChange,
    onOpenMaterials: vi.fn(),
  };
  const view = render(<MaterialProcessingWorkspace {...props} />);
  fireEvent.click(await screen.findByRole("button", { name: /^单位换算/ }));
  fireEvent.change(screen.getByLabelText("倍数"), { target: { value: "" } });
  fireEvent.change(screen.getByLabelText("产物名称"), {
    target: { value: "未完成加工" },
  });
  view.unmount();
  expect(draft?.transform).toBeNull();
  render(<MaterialProcessingWorkspace {...props} draft={draft} />);
  expect((await screen.findByLabelText<HTMLInputElement>("倍数")).value).toBe(
    "",
  );
  expect(screen.getByLabelText<HTMLInputElement>("产物名称").value).toBe(
    "未完成加工",
  );
  expect(
    screen.getByRole<HTMLButtonElement>("button", { name: "生成并存入材料架" })
      .disabled,
  ).toBe(true);
});

it("retains local editor controls on acknowledgement and reloads an external draft", async () => {
  vi.mocked(workspaceApi.explore).mockResolvedValue({
    variables: [
      {
        measurement: numericDefinition,
        distribution_kind: "continuous",
        recode_code_ids: [],
      },
    ],
  } as unknown as ExplorationResult);
  let draft: MaterialProcessingDraft | undefined;
  const props = {
    study,
    materials: [society],
    mode: "transform" as const,
    onDraftChange: (value: MaterialProcessingDraft) => {
      draft = value;
    },
    onOpenMaterials: vi.fn(),
  };
  const view = render(<MaterialProcessingWorkspace {...props} />);
  fireEvent.click(await screen.findByRole("button", { name: /^对数尺度/ }));
  fireEvent.click(screen.getByRole("button", { name: "原分布" }));
  view.rerender(<MaterialProcessingWorkspace {...props} draft={draft} />);
  expect(
    screen
      .getByRole("button", { name: "原分布" })
      .getAttribute("aria-expanded"),
  ).toBe("true");
  view.rerender(
    <MaterialProcessingWorkspace
      {...props}
      draft={{
        transform: {
          estimation_basis: "variable",
          name: "共同草稿",
          method: { kind: "affine", multiplier: 3, offset: 1, unit: "days" },
        },
      }}
    />,
  );
  expect(screen.getByLabelText<HTMLInputElement>("产物名称").value).toBe(
    "共同草稿",
  );
  expect(screen.getByLabelText<HTMLInputElement>("倍数").value).toBe("3");
});

it("saves a scope draft from its captured adoption and can save a separate material", async () => {
  const original = {
    ...language,
    adoption: { id: language.id, digest: "original" },
  };
  const current = {
    ...original,
    adoption: { id: language.id, digest: "current" },
  };
  vi.mocked(workspaceApi.explore).mockResolvedValue({
    descriptive: {},
  } as ExplorationResult);
  vi.mocked(workspaceApi.materialScopeOptions).mockResolvedValue({
    nodes: [],
    areas: [],
  });
  vi.mocked(workspaceApi.scopeMaterials).mockResolvedValue({
    materials: [original],
  });
  render(
    <MaterialProcessingWorkspace
      study={study}
      materials={[current]}
      mode="scope"
      draft={{
        input_materials: [original],
        scopes: { language: { kind: "language", family_roots: ["family"] } },
      }}
      onDraftChange={vi.fn()}
      onOpenMaterials={vi.fn()}
    />,
  );
  fireEvent.click(await screen.findByRole("button", { name: "另存范围材料" }));
  await waitFor(() => expect(workspaceApi.scopeMaterials).toHaveBeenCalled());
  expect(vi.mocked(workspaceApi.scopeMaterials).mock.calls[0][1]).toMatchObject(
    {
      material_ids: [language.id],
      input_materials: [original],
      save_as_new: true,
    },
  );
});
