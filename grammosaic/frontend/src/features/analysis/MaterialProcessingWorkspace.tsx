import { useCallback, useEffect, useRef, useState } from "react";
import type { Study } from "../../shared/study";
import type { components } from "../../shared/api/generated";
import { operationId } from "../../shared/api/client";
import {
  workspaceApi,
  type ExplorationResult,
  type Material,
  type ResearchObjectReference,
  type ReductionSummary,
  type TransformSummary,
} from "../../shared/api/workspace";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { materialSelectionScope } from "../../shared/researchVariables";
import { restrictedScope, sourceNumber } from "../../shared/materials";
import { MaterialScopeEditor } from "./MaterialScopeEditor";
import { ReductionResult } from "./ReductionResult";
import { SavedTransformComparison } from "./SavedTransformComparison";
import {
  TransformEditor,
  type TransformEditorDraft,
  type TransformLayoutDraft,
} from "./TransformEditor";
import { useObjectRead } from "../../shared/useObjectRead";
import "./MaterialProcessingWorkspace.css";

type Scope = Material["scope"];
type Side = Scope["kind"];
type Scopes = components["schemas"]["ProcessingScopesDraft"];
const sides = ["language", "society"] as const;
const sideLabel = { language: "语言 · 谱系", society: "社会 · Area" };

export type MaterialProcessingDraft =
  components["schemas"]["MaterialProcessingDraft"];

type Saved = {
  label: string;
  materials: Material[];
  product?: TransformSummary;
};

function savedTransform(study: Study, id?: string | null): Saved | undefined {
  if (!id) return;
  const material = study.server.materials.find((item) => item.id === id);
  if (!material) return;
  const product = study.server.products?.find(
    (item) =>
      item.measurement.id === material.measurement.id &&
      item.measurement.sha256 === material.measurement.sha256,
  );
  if (product) return { label: "加工产物", materials: [material], product };
}

function savedComponents(study: Study, ids?: string[]): Saved | undefined {
  if (!ids?.length) return;
  const materials = study.server.materials.filter((item) => ids.includes(item.id));
  if (materials.length === ids.length) return { label: "降维成分", materials };
}

type ScopeAttempt = {
  side: Side;
  input: string;
  body: Parameters<typeof workspaceApi.scopeMaterials>[1];
  error?: string;
  result?: Saved;
};

const pendingLabel = {
  transform: "正在生成并保存加工产物…",
  reduction: "正在计算降维…",
  components: "正在保存选中成分…",
  scope: "正在保存材料范围…",
};

const errorMessage = (cause: unknown) =>
  cause instanceof Error ? cause.message : String(cause);

const editorSeed = (draft?: MaterialProcessingDraft | null) =>
  JSON.stringify([
    draft?.editor ?? draft?.transform ?? null,
    draft?.layout ?? null,
  ]);

const scopeSeed = (draft?: MaterialProcessingDraft | null) => {
  const language = draft?.scopes?.language;
  const society = draft?.scopes?.society;
  return JSON.stringify([
    language
      ? [language.family_roots ?? null, language.excluded_family_roots ?? []]
      : null,
    society
      ? [society.society_areas ?? null, society.excluded_society_areas ?? []]
      : null,
  ]);
};

export function MaterialProcessingWorkspace({
  study,
  materials: currentMaterials,
  mode,
  draft,
  onDraftChange,
  onOpenMaterials,
  onDiscussionReference,
  reductionId,
  active: visible = true,
}: {
  study: Study;
  materials: Material[];
  mode: "transform" | "scope" | "reduction";
  draft?: MaterialProcessingDraft | null;
  onDraftChange: (draft: MaterialProcessingDraft) => void;
  onOpenMaterials: (materialIds: string[]) => void;
  onDiscussionReference?: (reference: ResearchObjectReference | null) => void;
  reductionId?: string;
  active?: boolean;
}) {
  const materials = draft?.input_materials ?? currentMaterials;
  const research = study.server.id;
  const materialIds = materials.map((material) => material.id);
  const identity = JSON.stringify([research, mode, materials]);
  const opened = useRef(false);
  if (visible) opened.current = true;
  const draftRef = useRef<MaterialProcessingDraft>(draft ?? {});
  const changeDraft = useRef(onDraftChange);
  changeDraft.current = onDraftChange;
  const patchDraft = useCallback(
    (patch: Partial<MaterialProcessingDraft>) => {
      const next = {
        ...draftRef.current,
        input_materials: draftRef.current.input_materials ?? currentMaterials,
        ...patch,
      };
      if (JSON.stringify(next) === JSON.stringify(draftRef.current)) return;
      draftRef.current = next;
      changeDraft.current(next);
    },
    [currentMaterials],
  );
  const updateLayout = useCallback(
    (layout: TransformLayoutDraft) => {
      if (
        layout.groups.length ||
        layout.selected.length ||
        draftRef.current.layout
      )
        patchDraft({ layout, output_material_id: null, component_material_ids: [] });
    },
    [patchDraft],
  );

  const [scopes, setScopes] = useState<Scopes>(draft?.scopes ?? {});
  const [scopeAttempts, setScopeAttempts] = useState<ScopeAttempt[]>([]);
  const [calculation, setCalculation] = useState<{
    summary: ReductionSummary;
    request: string;
  }>();
  const [calculationId, setCalculationId] = useState(
    reductionId ?? draft?.reductionId,
  );
  // Keep the receipt available until the new material is in the catalogue.
  const [receipt, setReceipt] = useState<Saved>();
  const [adjusting, setAdjusting] = useState(false);
  const updateEditor = useCallback(
    (editor: string, transform: TransformEditorDraft | null) => {
      // Component indices are local to a specific computation, even when a
      // new method happens to have axes with the same numbers.
      setCalculation(undefined);
      setCalculationId(null);
      setReceipt(undefined);
      patchDraft({
        editor,
        transform,
        output_material_id: null,
        reductionId: null,
        selected_components: [],
        component_material_ids: [],
      });
    },
    [patchDraft],
  );
  const seedKey = JSON.stringify([
    editorSeed(draft),
    scopeSeed(draft),
    draft?.input_materials,
    draft?.saved_scope_sides,
    draft?.selected_components,
    draft?.component_material_ids,
    reductionId ?? draft?.reductionId,
    draft?.output_material_id,
  ]);
  const [seenSeed, setSeenSeed] = useState(seedKey);
  const [editorRevision, setEditorRevision] = useState(0);
  if (seenSeed !== seedKey) {
    setSeenSeed(seedKey);
    if (draftRef.current.output_material_id !== draft?.output_material_id)
      setReceipt(undefined);
    // A local edit returns through the saved draft as an acknowledgement. Only an
    // external change to the actual editor seed should replace its controls.
    if (editorSeed(draftRef.current) !== editorSeed(draft))
      setEditorRevision((revision) => revision + 1);
    if (scopeSeed(draftRef.current) !== scopeSeed(draft)) {
      setScopes(draft?.scopes ?? {});
      setScopeAttempts([]);
    }
    const nextCalculationId = reductionId ?? draft?.reductionId;
    if (nextCalculationId !== calculationId) {
      setCalculation(undefined);
      setCalculationId(nextCalculationId);
    }
    draftRef.current = draft ?? {};
  }
  const outputId = mode === "transform" && !adjusting ? draft?.output_material_id : null;
  const saved =
    mode === "scope" || (mode !== "transform" && receipt?.product)
      ? undefined
      : (savedTransform(study, outputId) ??
        savedComponents(study, draft?.component_material_ids) ??
        receipt);
  const readingResult = !!saved?.product;
  const [pending, setPending] = useState<keyof typeof pendingLabel>();
  const busy = pending !== undefined;
  const [error, setError] = useState("");
  const errorNotice = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (visible && error)
      errorNotice.current?.scrollIntoView?.({ block: "nearest" });
  }, [visible, error]);
  const [refreshError, setRefreshError] = useState("");
  const active = useRef(false);
  const previousOperation = useRef<{ key: string; id: string } | undefined>(
    undefined,
  );

  // Definitions and descriptive previews belong to each exact input, including its own scope.
  const inputsRead = useObjectRead<Record<string, ExplorationResult>>(
    opened.current && mode !== "scope" && !readingResult && materialIds.length
      ? identity
      : null,
    (signal) =>
      Promise.all(
        materialIds.map(
          async (id) =>
            [
              id,
              await workspaceApi.explore(
                research,
                {
                  variables: [id],
                  input_materials: materials.filter((item) => item.id === id),
                  sample_variables: null,
                  offset: 0,
                  limit: 1,
                },
                signal,
              ),
            ] as const,
        ),
      ).then(Object.fromEntries),
  );
  const scopeOptions = useObjectRead(
    opened.current &&
      (mode === "scope" ||
        materials.some(
          ({ scope }) =>
            scope.kind === "language" &&
            (scope.family_roots?.length || scope.excluded_family_roots?.length),
        ))
      ? research
      : null,
    (signal) => workspaceApi.materialScopeOptions(research, signal),
  );
  const bySide = {
    language: materials.filter((item) => item.scope.kind === "language"),
    society: materials.filter((item) => item.scope.kind === "society"),
  };
  const compatible = {
    language: materialSelectionScope(bySide.language) !== null,
    society: materialSelectionScope(bySide.society) !== null,
  };
  const jointScope = compatible.language && compatible.society;
  const scopeSample = useObjectRead(
    opened.current && mode === "scope" && materialIds.length && jointScope
      ? identity
      : null,
    (signal) =>
      workspaceApi.explore(
        research,
        {
          variables: materialIds,
          input_materials: materials,
          sample_variables: materialIds,
          offset: 0,
          limit: 1,
        },
        signal,
      ),
  );
  const summary =
    study.server.reductions?.find((item) => item.id === calculationId) ??
    calculation?.summary;
  const reductionRead = useObjectRead(
    opened.current && calculationId
      ? JSON.stringify([research, calculationId])
      : null,
    (signal) => workspaceApi.reduction(research, calculationId!, signal),
  );
  const source = inputsRead.value?.[materialIds[0]];
  const sourceVariable = source?.variables[0];
  const original = sourceVariable?.measurement;
  const codes = (original?.value_domain.categories ?? [])
    .filter((code) =>
      sourceVariable?.recode_code_ids?.includes(String(code.code)),
    )
    .map((code) => ({ ID: String(code.code), Name: code.label ?? undefined }));

  const refresh = async () => {
    setRefreshError("");
    try {
      await study.refresh();
    } catch (cause) {
      setRefreshError(errorMessage(cause));
    }
  };
  const run = async (
    kind: keyof typeof pendingLabel,
    action: () => Promise<boolean>,
  ) => {
    if (active.current) return;
    active.current = true;
    setPending(kind);
    setError("");
    try {
      await study.flush();
      if (await action()) await refresh();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      active.current = false;
      setPending(undefined);
    }
  };
  const operationFor = (key: string) => {
    if (previousOperation.current?.key !== key)
      previousOperation.current = { key, id: operationId() };
    return previousOperation.current.id;
  };
  const execute = (request: TransformEditorDraft) =>
    void run(
      request.method.kind === "reduction" ? "reduction" : "transform",
      async () => {
        const command = {
          ...request,
          input_variable_ids: materialIds,
          input_materials: materials,
        };
        const result = await workspaceApi.transformMaterials(research, {
          ...command,
          operation_id: operationFor(JSON.stringify(command)),
        });
        previousOperation.current = undefined;
        if ("reduction" in result) {
          setCalculation({
            summary: result.reduction,
            request: JSON.stringify(request),
          });
          setCalculationId(result.reduction.id);
          setReceipt(undefined);
          patchDraft({
            transform: request,
            reductionId: result.reduction.id,
            selected_components: [],
            component_material_ids: [],
          });
        } else {
          setAdjusting(false);
          setReceipt({
            label: "加工产物",
            materials: [result.material],
            product: result.product,
          });
          patchDraft({ output_material_id: result.material.id });
        }
        return true;
      },
    );
  const take = (components: number[]) =>
    void run("components", async () => {
      if (!calculationId || reductionRead.value?.id !== calculationId) return false;
      const result = await workspaceApi.selectMaterialReductionComponents(
        research,
        calculationId,
        {
          components,
          operation_id: operationFor(
            JSON.stringify([calculationId, components]),
          ),
        },
      );
      previousOperation.current = undefined;
      patchDraft({
        selected_components: [],
        component_material_ids: result.materials.map(item => item.id),
      });
      setReceipt({ label: "降维成分", materials: result.materials });
      return true;
    });

  const commonScope = <K extends Side>(side: K) => {
    const scope =
      scopes[side] ?? (compatible[side] ? bySide[side][0]?.scope : undefined);
    return scope?.kind === side ? (scope as Extract<Scope, { kind: K }>) : null;
  };
  const changeScope = (scope: Scope) => {
    const next =
      scope.kind === "language"
        ? { ...scopes, language: scope }
        : { ...scopes, society: scope };
    setScopes(next);
    setScopeAttempts((old) => old.filter((item) => item.side !== scope.kind));
    patchDraft({
      scopes: next,
      saved_scope_sides: draftRef.current.saved_scope_sides?.filter(side => side !== scope.kind) ?? [],
    });
  };
  const scopeCommands = sides.flatMap((side) => {
    const scope = scopes[side];
    const material_ids = bySide[side].map((item) => item.id);
    if (!scope || !material_ids.length || draft?.saved_scope_sides?.includes(side)) return [];
    const existing = scopeAttempts.find(
      (attempt) =>
        attempt.side === side &&
        attempt.input === JSON.stringify(bySide[side]) &&
        JSON.stringify(attempt.body.scope) === JSON.stringify(scope) &&
        JSON.stringify(attempt.body.material_ids) ===
          JSON.stringify(material_ids),
    );
    return [{ side, scope, material_ids, existing }];
  });
  const pendingScopeIds = new Set(
    scopeCommands.flatMap(({ existing, material_ids }) =>
      existing?.result ? [] : material_ids,
    ),
  );
  const pendingScopeMaterials = materials.filter(({ id }) =>
    pendingScopeIds.has(id),
  );
  const scopeRetryIsOnlyAction =
    scopeCommands.filter(({ existing }) => !existing?.result).length === 1 &&
    scopeCommands.some(({ existing }) => existing?.error);
  const saveScopes = (retry?: ScopeAttempt, saveAsNew = false) =>
    void run("scope", async () => {
      const previous = retry ? scopeAttempts : [];
      const attempts = retry
        ? [retry]
        : scopeCommands.map(
            ({ side, scope, material_ids, existing }) =>
              (!saveAsNew ? existing : undefined) ?? {
                side,
                input: JSON.stringify(bySide[side]),
                body: {
                  material_ids,
                  scope,
                  input_materials: bySide[side],
                  save_as_new: saveAsNew,
                  operation_id: operationId(),
                },
              },
          );
      const completed: ScopeAttempt[] = await Promise.all(
        attempts.map(async (attempt) => {
          if (attempt.result) return attempt;
          try {
            const result = await workspaceApi.scopeMaterials(
              research,
              attempt.body,
            );
            return {
              ...attempt,
              result: {
                label: sideLabel[attempt.side],
                materials: result.materials,
              },
              error: undefined,
            };
          } catch (cause) {
            return { ...attempt, error: errorMessage(cause) };
          }
        }),
      );
      setScopeAttempts(
        retry
          ? previous.map((attempt) =>
              attempt === retry ? completed[0] : attempt,
            )
          : completed,
      );
      const prior = draftRef.current;
      const next = { ...prior.scopes };
      const saved = new Set(prior.saved_scope_sides);
      const applied = new Map<string, Material>();
      for (const { side, body, result } of completed) {
        if (!result || JSON.stringify(prior.scopes?.[side]) !== JSON.stringify(body.scope))
          continue;
        // A separate copy is available from its receipt. Only an in-place
        // save can advance the source used for the next edit or calculation.
        if (!body.save_as_new) {
          for (const material of result.materials) applied.set(material.id, material);
        }
        delete next[side];
        saved.add(side);
      }
      if (!completed.some((attempt) => !!attempt.result)) return false;
      const inputs = materials.map((item) => applied.get(item.id) ?? item);
      const changed = inputs.some((item, i) =>
        item.adoption?.digest !== materials[i].adoption?.digest ||
        JSON.stringify(item.scope) !== JSON.stringify(materials[i].scope));
      const patch: MaterialProcessingDraft = {
        scopes: next,
        input_materials: inputs,
        saved_scope_sides: [...saved],
      };
      if (changed) {
        // A saved result still belongs to its original study inputs. Keep an
        // unfinished rule, but never attach a previous fit to the new scope.
        if (prior.output_material_id || prior.component_material_ids?.length) {
          patch.editor = patch.layout = patch.transform = null;
          patch.output_material_id = null;
          patch.component_material_ids = [];
        }
        patch.reductionId = null;
        patch.selected_components = [];
        setCalculation(undefined);
        setCalculationId(null);
        setReceipt(undefined);
        setAdjusting(false);
      }
      setScopes(next);
      patchDraft(patch);
      return true;
    });

  const savedMaterials = (result: Saved) => {
    const unique = [
      ...new Map(
        result.materials.map((material) => [material.id, material]),
      ).values(),
    ];
    return (
      <div className="material-processing-receipt">
        <p className="material-processing-receipt-status" role="status">
          {result.product
            ? "已保存到研究"
            : `${result.label}已保存到研究，共 ${unique.length} 项`}
        </p>
        <ul>
          {unique.map((material) => (
            <li key={material.id}>
              <div>
                {!result.product && <strong>{material.name}</strong>}
                <small>{scopeLabel(material)}</small>
              </div>
            </li>
          ))}
        </ul>
        <div className="material-processing-actions">
          {result.product && (
            <button
              className="text-button"
              type="button"
              disabled={busy || !!refreshError}
              onClick={() => {
                setReceipt(undefined);
                setAdjusting(true);
              }}
            >
              调整加工
            </button>
          )}
          <button
            type="button"
            disabled={busy || !!refreshError}
            onClick={() =>
              onOpenMaterials(unique.map((material) => material.id))
            }
          >
            观察产物
          </button>
        </div>
      </div>
    );
  };
  const inputNames = materials.map((material) => material.name);
  const scopeDescription = (scope: Scope) => {
    const language = scope.kind === "language";
    const included = language ? scope.family_roots : scope.society_areas;
    const excluded = language
      ? scope.excluded_family_roots
      : scope.excluded_society_areas;
    const groupNames = (ids: string[]) =>
      ids
        .map((id) =>
          language
            ? (scopeOptions.value?.nodes.find((node) => node.id === id)?.name ??
              id)
            : id === "__unknown__"
              ? "未知 Area"
              : id,
        )
        .join("、");
    const original =
      included == null
        ? "全部来源"
        : included.length
          ? groupNames(included)
          : "空范围";
    const exclusions = excluded?.length ? `，排除 ${groupNames(excluded)}` : "";
    return `${original}${exclusions}`;
  };
  const scopeLabel = ({ scope, included_codes }: Material) => {
    const label = scope.kind === "language" ? "语言" : "社会";
    const range = restrictedScope(scope)
      ? `${label}范围：${scopeDescription(scope)}`
      : `全部来源${label}`;
    return included_codes != null
      ? `${range}，仅纳入 ${included_codes.length} 类`
      : range;
  };
  const scopeMaterialLabel = ({ name, scope, measurement }: Material) => {
    if (inputNames.indexOf(name) === inputNames.lastIndexOf(name)) return name;
    return `${name}（${[sourceNumber(measurement.id), scopeDescription(scope)].filter(Boolean).join("，")}）`;
  };
  return (
    <section
      className="material-processing-workspace"
      data-mode={mode}
      aria-label="材料加工"
    >
      {saved && (
        <section
          className="material-processing-output"
          aria-label="已保存的加工产物"
        >
          {savedMaterials(saved)}
          {saved.product && (
            <section aria-label="加工前后变化">
              <SavedTransformComparison
                key={saved.product.measurement.id}
                variableId={saved.product.measurement.id}
                research={research}
                onReferenceChange={onDiscussionReference}
                active={visible}
              />
            </section>
          )}
        </section>
      )}
      {mode === "scope" ? (
        <>
          <ReadFeedback label="范围选项" {...scopeOptions} />
          <ReadFeedback label="原保存范围的共同样本" {...scopeSample} />
          {!jointScope && (
            <p role="status">
              同侧材料的保存范围不同。保存统一范围后，可查看共同样本。
            </p>
          )}
          {scopeOptions.value && (
            <>
              <div className="material-processing-scope-context">
                <ul
                  className="material-processing-inputs"
                  aria-label="范围调整材料"
                >
                  {materials.map((material) => (
                    <li key={material.id}>{scopeMaterialLabel(material)}</li>
                  ))}
                </ul>
                {scopeSample.value?.descriptive && (
                  <p>列表计数来自原保存范围的共同样本。</p>
                )}
              </div>
              <MaterialScopeEditor
                options={scopeOptions.value}
                sampleComposition={scopeSample.value?.descriptive ?? undefined}
                languageScope={commonScope("language")}
                societyScope={commonScope("society")}
                languageCount={bySide.language.length}
                societyCount={bySide.society.length}
                onLanguageChange={changeScope}
                onSocietyChange={changeScope}
                disabled={busy}
              />
              {!scopeRetryIsOnlyAction && (
                <div className="material-processing-scope-save">
                  {!!pendingScopeMaterials.length && (
                    <p>
                      待按草稿范围保存 ·{" "}
                      {pendingScopeMaterials.map(scopeMaterialLabel).join("、")}
                    </p>
                  )}
                  <button
                    type="button"
                    disabled={busy || !scopeCommands.length}
                    onClick={() => saveScopes(undefined, true)}
                  >
                    另存范围材料
                  </button>
                  <button
                    className="primary"
                    type="button"
                    disabled={busy || !pendingScopeMaterials.length}
                    onClick={() => saveScopes()}
                  >
                    保存材料范围
                    {!!pendingScopeMaterials.length &&
                      ` · ${pendingScopeMaterials.length} 项`}
                  </button>
                </div>
              )}
            </>
          )}
          {scopeAttempts.map((attempt) => (
            <div key={attempt.side}>
              {attempt.result && savedMaterials(attempt.result)}
              {attempt.error && (
                <>
                  <p role="alert">
                    {sideLabel[attempt.side]} ·{" "}
                    {attempt.body.material_ids.length} 项保存失败：
                    {attempt.error}
                  </p>
                  <button
                    className={scopeRetryIsOnlyAction ? "primary" : undefined}
                    type="button"
                    disabled={busy}
                    onClick={() => saveScopes(attempt)}
                  >
                    重试保存 {sideLabel[attempt.side]}
                  </button>
                </>
              )}
            </div>
          ))}
        </>
      ) : (
        !readingResult && (
          <>
            <ReadFeedback label="加工输入" {...inputsRead} />
            {inputsRead.value &&
              materials.some(
                (material) =>
                  !inputsRead.value?.[material.id]?.variables[0]?.measurement,
              ) && (
                <p role="alert">
                  加工输入缺少测量定义，请在“全部材料”中核对原材料。
                </p>
              )}
            {original &&
              inputsRead.value &&
              materials.every(
                (material) =>
                  inputsRead.value?.[material.id]?.variables[0]?.measurement,
              ) && (
                <TransformEditor
                  key={editorRevision}
                  busy={busy}
                  generating={
                    pending === "transform" || pending === "reduction"
                  }
                  execute={execute}
                  numeric={sourceVariable?.distribution_kind === "continuous"}
                  codes={codes}
                  source={source}
                  sources={inputsRead.value}
                  sourceName={materials[0].name}
                  unit={original.value_domain.unit}
                  inputs={materials.map((material) => ({
                    id: material.id,
                    name: material.name,
                    sourceNumber: sourceNumber(material.measurement.id),
                    unit: inputsRead.value?.[material.id]?.variables[0]
                      ?.measurement?.value_domain.unit,
                    scopeLabel: scopeLabel(material),
                    numeric:
                      inputsRead.value?.[material.id]?.variables[0]
                        ?.distribution_kind === "continuous",
                  }))}
                  scopeLabel="所选材料的保存范围"
                  calculatedRequest={calculation?.request}
                  initialDraft={draft?.transform ?? undefined}
                  initialLayout={draft?.layout ?? undefined}
                  onLayoutChange={updateLayout}
                  editorState={draft?.editor ?? undefined}
                  onEditorState={updateEditor}
                  reductionOnly={mode === "reduction"}
                />
              )}
            {calculationId && (
              <ReadFeedback label="保存的降维计算" {...reductionRead} />
            )}
            {summary && (
              <p className="material-processing-receipt-status" role="status">
                降维计算已保存 · {summary.component_count} 个成分
              </p>
            )}
            {summary && reductionRead.value && reductionRead.value.id === calculationId && (
              <ReductionResult
                key={calculationId}
                summary={summary}
                fit={reductionRead.value}
                busy={busy}
                take={take}
                selection={draft?.selected_components}
                onSelectionChange={(selected_components) => patchDraft({selected_components})}
              />
            )}
          </>
        )
      )}
      {pending && <p role="status">{pendingLabel[pending]}</p>}
      {error && (
        <p ref={errorNotice} role="alert">
          加工未完成，草稿已保留。{error}
        </p>
      )}
      {refreshError && (
        <p role="alert">
          材料列表刷新失败。{refreshError}{" "}
          <button
            className="text-button"
            type="button"
            onClick={() => void refresh()}
          >
            重试刷新
          </button>
        </p>
      )}
    </section>
  );
}
