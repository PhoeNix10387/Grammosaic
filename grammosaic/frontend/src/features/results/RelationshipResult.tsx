import { SavedSampleDistribution } from "../samples/SavedSampleDistribution";
import { ScientificFields, ScientificTable } from "./ScientificTable";
import { DecompositionResult } from "./DecompositionResult";
import { FamilyComparisons } from "./FamilyComparisons";
import { useContext, useEffect, useRef, useState } from "react";
import { ComparisonReturnContext } from "./comparisonNavigation";
import { Icon } from "../../shared/Icon";
import { Modal } from "../../shared/Modal";
import { ResearchElement } from "../../shared/ResearchElement";
import type { components } from "../../shared/api/generated";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import type { RelationshipResult as OwnedResult } from "../../shared/api/relationships";
import type {
  AdditiveInputValue,
  AdditiveResultValue,
} from "../analysis/relationshipModel";
import {
  RelationshipReading,
  sameRelationshipFocus,
  targetFromPosition,
  type ReadingContinuityProps,
  type RelationshipReadingTarget,
  type RelationshipPosition,
} from "./RelationshipReading";
import { ContinuityControls } from "../analysis/ContinuityControls";
import { formatNumber } from "../../shared/formatNumber";
import { AdditiveResultExplorer } from "./AdditiveResultExplorer";
import { PredictiveChecks } from "./PredictiveChecks";
import { ModelPerformance } from "./ModelPerformance";

export function additiveContrastLabel(
  input: AdditiveInputValue,
  contrast: AdditiveResultValue["contrasts"][number],
) {
  const definition = contrast.definition;
  if (definition.kind === "continuous_increment")
    return `增加 ${formatNumber(definition.original_delta)} ${definition.unit}`;
  const term = input.terms.find(
    (term) => term.variable_id === definition.variable_id,
  );
  const label = (code: string) =>
    term && term.kind !== "continuous"
      ? (term.levels.find((level) => level.code_id === code)?.label ?? code)
      : code;
  return `${label(definition.numerator_code_id)} 相对于 ${label(definition.denominator_code_id)}`;
}

function outcomeCategoryLabel(
  category: AdditiveInputValue["outcome"]["event"],
) {
  const label = category.label ?? category.code_id;
  return category.definition && category.definition !== label
    ? `${label} · ${category.definition}`
    : label;
}

export function RelationshipInputSummary({
  input,
}: {
  input: AdditiveInputValue;
}) {
  return (
    <>
      <h3>{input.outcome.name} · 共同分析样本</h3>
      <p>
        事件：{outcomeCategoryLabel(input.outcome.event)}
        （1）；补集：
        {outcomeCategoryLabel(input.outcome.complement)}
        （0）。
      </p>
      <dl className="relationship-sample">
        <div>
          <dt>语言数</dt>
          <dd>{input.sample.languages}</dd>
        </div>
        <div>
          <dt>{input.sample.societies > 0 ? "语言与社会的配对记录" : "语言记录"}</dt>
          <dd>{input.sample.contributions}</dd>
        </div>
        <div>
          <dt>权重和</dt>
          <dd>{formatNumber(input.sample.weight_sum)}</dd>
        </div>
      </dl>
      <p>
        各项测量使用同一批语言。每种语言只计一次。
        {input.sample.multi_society_languages > 0 &&
          "同一种语言对应多个社会时，这些社会在该语言内平分权重。"}
      </p>
      <RelationshipInputDetails input={input} />
    </>
  );
}

/** Parameter and contribution detail, shared by input and result reading. */
function RelationshipInputDetails({ input }: { input: AdditiveInputValue }) {
  const names = new Map(
    input.measurements.map((measurement) => [
      measurement.variable_id,
      measurement.name,
    ]),
  );
  return (
    <>
      {input.terms.map((term) => (
        <section key={term.variable_id}>
          <h4>
            {names.get(term.variable_id) ?? term.label ?? term.variable_id}
          </h4>
          <p>
            源声明：{term.source_declared_type ?? "未声明"}；采用
            {term.kind === "continuous"
              ? "连续项"
              : term.kind === "ordinal"
                ? "有序类别自由索引"
                : "名义类别自由索引"}
            。
          </p>
          {term.kind === "continuous" ? (
            <>
              <p>
                对比增量：{formatNumber(term.resolved_scale.original_delta)}{" "}
                {term.resolved_scale.original_unit}；参考值：
                {formatNumber(term.resolved_scale.reference)}
                。固定其他X及依赖效应。
              </p>
              <section>
                <h4>原数值分布、尺度与先验</h4>
                <ScientificFields
                  rows={[
                    ["原尺度", term.resolved_scale],
                    ["原分布均值", term.distribution?.mean],
                    ["原分布标准差", term.distribution?.sd],
                    ["先验", term.prior],
                  ]}
                />
                <ScientificTable
                  rows={term.distribution?.points ?? []}
                  columns={[
                    { label: "原取值", value: (item) => item.value },
                    {
                      label: "社会贡献数",
                      value: (item) => item.contributions,
                    },
                    {
                      label: "语言权重",
                      value: (item) => item.language_weight,
                    },
                    {
                      label: "累计权重占比",
                      value: (item) => item.cumulative_weight_fraction,
                    },
                  ]}
                />
              </section>
            </>
          ) : (
            <>
              <p>
                实际纳入类别等权零和；两两log-odds差的先验标准差为
                {formatNumber(term.prior.pairwise_log_odds_sd)}。
                {term.kind === "ordinal" &&
                  "原顺序只用于呈现，不施加平滑或单调。"}
              </p>
              <table>
                <caption>原类别与共同样本贡献</caption>
                <thead>
                  <tr>
                    <th>原类别</th>
                    <th>语言数（可重叠）</th>
                    <th>权重和</th>
                    <th>纳入共同样本</th>
                  </tr>
                </thead>
                <tbody>
                  {term.category_support.map((category) => (
                    <tr key={category.code_id}>
                      <td>{category.label ?? category.code_id}</td>
                      <td>{category.languages}</td>
                      <td>{formatNumber(category.weight_sum)}</td>
                      <td>{category.included_in_candidate ? "是" : "否"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <ScientificFields
                rows={[
                  ["类别顺序", term.ordered_code_ids],
                  ["顺序依据", term.order_source],
                  ["联合先验边际标准差", term.centered_prior?.marginal_sd],
                  ["联合先验协方差", term.centered_prior?.covariance],
                ]}
              />
            </>
          )}
          <p>{term.representation_reason}</p>
        </section>
      ))}
      <section>
        <h4>共同样本与模型参数</h4>
        <ScientificFields
          rows={[
            ["语言数", input.sample.languages],
            ["社会数", input.sample.societies],
            ["社会贡献数", input.sample.contributions],
            ["权重和", input.sample.weight_sum],
            ["多社会语言数", input.sample.multi_society_languages],
            ["每语言最多社会数", input.sample.maximum_societies_per_language],
            ["语言范围", input.specification.scope?.family_roots],
            ["社会地区范围", input.specification.scope?.society_areas],
            ["截距先验", input.specification.intercept_prior],
            ["谱系参数", input.specification.parameters?.phylogeny],
            ["社会空间参数", input.specification.parameters?.spatial],
            [
              "语系间分解先验",
              input.specification.family_decomposition?.between_prior,
            ],
            [
              "语系截距先验",
              input.specification.family_heterogeneity?.intercept_prior,
            ],
            [
              "语系内关系先验",
              input.specification.family_heterogeneity?.coefficient?.prior,
            ],
          ]}
        />
      </section>
    </>
  );
}

function ResultDiagnostics({
  value,
  onSource,
}: {
  value: AdditiveResultValue;
  onSource: (location: components["schemas"]["ArtifactLocation"]) => void;
}) {
  const name = (id: string | null) =>
    value.input.measurements.find((item) => item.variable_id === id)?.name ??
    id;
  const rows = [
    ...(value.parameters ?? []).map((item) => ({
      label:
        item.role === "global_intercept"
          ? "总体截距"
          : `${item.estimand === "within_family" ? "语系内部 · " : item.estimand === "between_family" ? "语系之间 · " : ""}${name(item.variable_id)}${item.code_id ? ` · ${value.input.terms.flatMap((term) => (term.kind === "continuous" ? [] : term.levels)).find((level) => level.code_id === item.code_id)?.label ?? item.code_id}` : ""}`,
      ...item,
    })),
    ...Object.entries(value.dependence ?? {})
      .filter(
        (entry): entry is [string, NonNullable<(typeof entry)[1]>] =>
          entry[1] != null,
      )
      .map(([key, item]) => ({
        label:
          (
            {
              phylogeny_sd: "谱系标准差",
              spatial_sd: "社会空间标准差",
              spatial_nominal_range: "社会空间名义范围",
            } as Record<string, string>
          )[key] ?? key,
        ...item,
      })),
  ];
  return (
    <section className="result-diagnostics" aria-label="参数后验与依赖状态">
      <h3>参数后验与依赖</h3>
      <p>中位数与 95% 等尾后验区间。</p>
      {value.diagnostics && (
        <p role="status">
          数值计算{value.diagnostics.ok ? "完成" : "需检查"} · 后端权重
          {value.diagnostics.backend_weights_verified ? "已核验" : "未核验"} ·
          拟合耗时 {formatNumber(value.diagnostics.fit_seconds)} 秒
        </p>
      )}
      <div className="result-diagnostic-table">
        <table>
          <thead>
            <tr>
              <th>参数／依赖项</th>
              <th>中位数</th>
              <th>95% 等尾区间</th>
              <th>单位</th>
              <th>来源</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((item, index) => (
              <tr key={index}>
                <th>{item.label}</th>
                <td>{formatNumber(item.posterior.median)}</td>
                <td>
                  [{formatNumber(item.posterior.q025)},{" "}
                  {formatNumber(item.posterior.q975)}]
                </td>
                <td>
                  {item.unit === "log_odds"
                    ? "对数优势"
                    : item.unit === "km"
                      ? "千米"
                      : item.unit}
                </td>
                <td>
                  <button onClick={() => onSource(item.source)}>定位</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!rows.length && <p>此保存结果未提供参数后验。</p>}
    </section>
  );
}

export function RelationshipResult({
  result,
  onResultReference,
  research,
  predictiveProgress,
  onRunPrior,
  requestedPosition,
  diagnosticPosition,
  position,
  focus,
  study,
  preparation,
  returnTo,
}: {
  result: OwnedResult;
  onResultReference?: (reference: ResearchObjectReference | null) => void;
  research: string;
  requestedPosition?: RelationshipPosition;
  diagnosticPosition?: components["schemas"]["DiagnosticPosition"];
  onRunPrior?: () => void;
  predictiveProgress?: components["schemas"]["RunPredictiveProgress"] | null;
} & ReadingContinuityProps) {
  const [distributionId, setDistributionId] = useState<string>();
  const value = result.value;
  const input = value.input;
  const sampleCount = `${input.sample.languages} 种语言，${input.sample.contributions} 条${input.sample.societies > 0 ? "语言与社会的配对记录" : "语言记录"}`;
  const originalFocus = focus ?? {
    analysis_contract: input.contract,
    analysis_plan: result.plan.id,
    analysis_revision: result.plan.revision,
    analysis_input_job: result.input_job_id,
    analysis_input_id: input.input_id,
    analysis_result: result.id,
    analysis_content_result_id: value.result_id,
  };
  const initialReading = useRef(study?.context.continuity?.reading);
  const currentReading = study?.context.continuity?.reading;
  const previousReadingKind = useRef(currentReading?.kind);
  // A reference/source return is explicit navigation even when this result
  // remains mounted. Autosaves within the diagnostic must not reset its reader.
  if (
    currentReading?.kind === "diagnostic" &&
    previousReadingKind.current !== "diagnostic"
  )
    initialReading.current = currentReading;
  previousReadingKind.current = currentReading?.kind;
  const diagnosticCandidate =
    diagnosticPosition ??
    (initialReading.current?.kind === "diagnostic"
      ? initialReading.current
      : initialReading.current &&
          (initialReading.current.kind !== "relationship" ||
            initialReading.current.mode !== "result") &&
          returnTo?.kind === "diagnostic"
        ? returnTo
        : undefined);
  const predictivePosition =
    diagnosticCandidate?.request.kind === "predictive" &&
    diagnosticCandidate.focus &&
    sameRelationshipFocus(diagnosticCandidate.focus, originalFocus)
      ? diagnosticCandidate
      : undefined;
  const [predictionActive, setPredictionActive] = useState(false);
  const [view, setView] = useState<"main" | "probability" | "family">("main");
  const [predictiveReference, setPredictiveReference] =
    useState<components["schemas"]["PredictiveDiscussion"]>();
  const [detail, setDetail] = useState<"method" | "predictive" | undefined>(
    predictivePosition ? "predictive" : undefined,
  );
  const [methodVisited, setMethodVisited] = useState(false);
  const openMethod = () => {
    setMethodVisited(true);
    setDetail("method");
  };
  useEffect(() => {
    if (diagnosticPosition && predictivePosition) setDetail("predictive");
  }, [diagnosticPosition]);

  const candidate = requestedPosition ?? position;
  const originalPosition =
    candidate && sameRelationshipFocus(candidate.focus, originalFocus)
      ? candidate
      : undefined;
  const [reading, setReadingState] = useState<
    RelationshipReadingTarget | undefined
  >(() => targetFromPosition(originalPosition));
  const [autoSaveReading, setAutoSaveReading] = useState(false);
  const setReading = (target: RelationshipReadingTarget | undefined) => {
    setAutoSaveReading(false);
    setPredictionActive(false);
    setReadingState(target);
  };
  const restoredResult =
    originalPosition?.mode === "result"
      ? originalPosition
      : returnTo?.kind === "relationship" &&
          returnTo.mode === "result" &&
          sameRelationshipFocus(returnTo.focus, originalFocus)
        ? returnTo
        : undefined;
  const firstTerm = input.terms[0];
  const order = firstTerm?.kind === "ordinal" ? firstTerm.ordered_code_ids : null;
  const endpoint = order?.length ? value.contrasts.findIndex(({ definition }) =>
    definition.kind === "category_comparison" && definition.variable_id === firstTerm.variable_id &&
    definition.denominator_code_id === order[0] && definition.numerator_code_id === order.at(-1)
  ) : -1;
  const defaultIndex = endpoint >= 0 ? endpoint : 0;
  const indexForCategorySelection = (
    selection: components["schemas"]["CategoryDifferenceSelection"],
  ) => {
    const first = selection.cells[0];
    return value.contrasts.findIndex(
      ({ definition }) =>
        definition.kind === "category_comparison" &&
        definition.variable_id === selection.variable_id &&
        definition.denominator_code_id === first.from_code_id &&
        definition.numerator_code_id === first.to_code_id,
    );
  };
  const restoredCategorySelection = restoredResult?.category_difference_selection;
  const restoredIndex = restoredCategorySelection
    ? indexForCategorySelection(restoredCategorySelection)
    : (restoredResult?.contrast_index ?? defaultIndex);
  const [categorySelectionState, setCategorySelectionState] = useState({
    result: result.id,
    selection: restoredCategorySelection ?? undefined,
  });
  const [familySelection, setFamilySelection] = useState<
    components["schemas"]["FamilyComparisonRequest"] | undefined
  >(restoredResult?.family_comparison ?? undefined);
  useEffect(() => {
    setFamilySelection(restoredResult?.family_comparison ?? undefined);
    if (restoredResult?.family_comparison) setView("family");
  }, [result.id, JSON.stringify(restoredResult?.family_comparison)]);
  const [selection, setSelection] = useState({
    result: result.id,
    index: value.contrasts[restoredIndex] ? restoredIndex : -1,
  });
  const selected = selection.result === result.id ? selection.index : defaultIndex;
  const categorySelection =
    categorySelectionState.result === result.id ? categorySelectionState.selection : undefined;
  const [focusedVariable, setFocusedVariable] = useState(
    restoredCategorySelection?.variable_id ??
      value.contrasts[selected]?.definition.variable_id ??
      input.terms[0]?.variable_id ??
      "",
  );
  useEffect(() => {
    setFocusedVariable(
      restoredCategorySelection?.variable_id ??
        value.contrasts[selected]?.definition.variable_id ??
        input.terms[0]?.variable_id ??
        "",
    );
  }, [result.id]);
  const setSelected = (index: number) => {
    const variable = value.contrasts[index]?.definition.variable_id;
    if (variable) setFocusedVariable(variable);
    setAutoSaveReading(true);
    setPredictionActive(false);
    setSelection({ result: result.id, index });
  };
  const setCategorySelection = (selection: typeof categorySelection) => {
    setCategorySelectionState({ result: result.id, selection });
    setAutoSaveReading(true);
    setPredictionActive(false);
  };
  useEffect(() => {
    if (
      requestedPosition &&
      sameRelationshipFocus(requestedPosition.focus, originalFocus)
    ) {
      setReading(targetFromPosition(requestedPosition));
      if (requestedPosition.mode === "result") {
        const categorySelection = requestedPosition.category_difference_selection ?? undefined;
        const index = categorySelection
          ? indexForCategorySelection(categorySelection)
          : (requestedPosition.contrast_index ?? defaultIndex);
        const contrast = value.contrasts[index];
        const variable = contrast?.definition.variable_id;
        setView(
          requestedPosition.family_comparison
            ? "family"
            : requestedPosition.contrast_index != null &&
                variable &&
                value.family_decomposition?.focal_variable_id === variable
              ? "probability"
              : "main",
        );
        setFamilySelection(requestedPosition.family_comparison ?? undefined);
        setCategorySelectionState({ result: result.id, selection: categorySelection });
        setSelection({ result: result.id, index: contrast ? index : -1 });
        setFocusedVariable(categorySelection?.variable_id ?? variable ?? input.terms[0]?.variable_id ?? "");
      }
    }
  }, [requestedPosition]);
  const decomposed =
    value.family_decomposition?.focal_variable_id === focusedVariable;
  const displayedVariable =
    view === "family"
      ? (value.family_heterogeneity?.focal_variable_id ?? focusedVariable)
      : focusedVariable;
  useEffect(() => {
    if (!decomposed && view === "probability") setView("main");
  }, [decomposed, view]);
  const activeCategorySelection =
    view !== "family" && categorySelection?.variable_id === focusedVariable
      ? categorySelection
      : undefined;
  const resultPosition: RelationshipPosition = {
    kind: "relationship",
    focus: originalFocus,
    mode: "result",
    contrast_index: view !== "family" && !activeCategorySelection && selected >= 0 ? selected : undefined,
    category_difference_selection: activeCategorySelection,
    family_comparison: view === "family" ? familySelection : undefined,
    offset: 0,
    limit: 20,
    scroll: originalPosition?.mode === "result" ? originalPosition.scroll : 0,
  };
  const showProbabilities =
    (view === "main" && !decomposed) || view === "probability";
  const resultReference: components["schemas"]["ResultDiscussion"] = {
    kind: "result",
    result_handle: result.id,
    input_id: input.input_id,
    content_result_id: value.result_id,
    ...(showProbabilities && activeCategorySelection
      ? { category_difference_selection: activeCategorySelection }
      : showProbabilities && selected >= 0 ? { contrast_index: selected } : {}),
    ...(view === "family" && familySelection
      ? { family_comparison: familySelection }
      : {}),
  };
  const referenceKey = JSON.stringify(resultReference);
  const returnToComparison = useContext(ComparisonReturnContext)(resultReference);
  const singlePredictor = input.terms.length === 1 ? input.terms[0] : undefined;
  const predictorTitle = singlePredictor && (
    input.measurements.find(item => item.variable_id === singlePredictor.variable_id)?.name
    || singlePredictor.label || singlePredictor.variable_id
  );
  useEffect(() => {
    onResultReference?.(resultReference);
  }, [referenceKey, onResultReference]);
  const reviewPrediction =
    value.loo?.status === "complete" &&
    value.loo.result &&
    !value.loo.result.reliable;
  const openLocation = (location: components["schemas"]["ArtifactLocation"]) =>
    setReading({ kind: "location", location });
  if (distributionId === result.id) return <SavedSampleDistribution title={input.outcome.name}
    origin="结果" back={() => setDistributionId(undefined)}
    path={`/researches/${encodeURIComponent(research)}/relationships/inputs/${encodeURIComponent(result.input_job_id)}/distribution?input_id=${encodeURIComponent(input.input_id)}`} />;
  return (
    <section className="relationship-result" aria-label="冻结关系模型结果">
      <header className="result-identity">
        {returnToComparison && (
          <button type="button" className="text-button result-comparison-back" onClick={returnToComparison}>
            <Icon name="arrow-left" size={14} />返回共同样本比较
          </button>
        )}
        <h2 className="result-title scientific-reading-title">{predictorTitle || input.outcome.name}</h2>
        {predictorTitle && <p className="result-outcome-name">预测的语言特征 · {input.outcome.name}</p>}
        <div className="result-identity-meta">
          <p
            className="result-event-definition"
            title={`事件：${outcomeCategoryLabel(input.outcome.event)}（Y=1） · 对照：${outcomeCategoryLabel(input.outcome.complement)}（Y=0）`}
          >
            预测的情况：{outcomeCategoryLabel(input.outcome.event)}
            {" · 对照情况："}
            {outcomeCategoryLabel(input.outcome.complement)}
          </p>
          <button
            type="button"
            className="text-button result-reading-action result-sample-reading"
            aria-label={`查看样本：${sampleCount}`}
            title="查看本结果的实际样本"
            aria-haspopup="dialog"
            onClick={() => setReading({ kind: "contributions" })}
          >
            {sampleCount}
          </button>
          <button className="text-button result-reading-action" onClick={() => setDistributionId(result.id)}>探索分布</button>
        </div>
      </header>
      <header className="result-command-bar">
        <div className="result-command-actions">
          {input.terms.length > 1 && (
            <label>
              比较的特征
              <select
                aria-label="比较的特征"
                value={displayedVariable}
                onChange={(event) => {
                  if (view === "family") setView("main");
                  setCategorySelection(undefined);
                  setFocusedVariable(event.target.value);
                  const index = value.contrasts.findIndex(
                    (contrast) =>
                      contrast.definition.variable_id === event.target.value,
                  );
                  setSelected(index);
                }}
              >
                {input.terms.map((term) => (
                  <option key={term.variable_id} value={term.variable_id}>
                    {input.measurements.find(
                      (m) => m.variable_id === term.variable_id,
                    )?.name ??
                      term.label ??
                      term.variable_id}
                  </option>
                ))}
              </select>
            </label>
          )}
          {(decomposed || value.family_heterogeneity) && (
            <select
              aria-label="关系图"
              value={view}
              onChange={(event) => {
                const next = event.target.value;
                if (
                  next === "main" ||
                  next === "probability" ||
                  next === "family"
                )
                  setView(next);
              }}
            >
              <option value="main">
                {decomposed ? "组间—组内关系" : "总体关系"}
              </option>
              {decomposed && <option value="probability">概率与概率差</option>}
              {value.family_heterogeneity && (
                <option value="family">语系差异</option>
              )}
            </select>
          )}
          {reviewPrediction && (
            <span className="result-quality-warning" role="alert">
              个别语言的预测评分可能不稳定
            </span>
          )}
          <div className="result-reading-actions">
            <button
              type="button"
              className="text-button result-reading-action"
              aria-haspopup="dialog"
              onClick={() => setDetail("predictive")}
            >
              预测检查
            </button>
            <button
              type="button"
              className="text-button result-reading-action"
              aria-haspopup="dialog"
              onClick={openMethod}
            >
              方法与诊断
            </button>
          </div>
        </div>
      </header>
      {!result.current_specification_matches && (
        <p className="relationship-stale">
          当前方案已改变，本结果保留原参数和样本。
        </p>
      )}
      {selected < 0 &&
        input.terms.length > 0 &&
        view === "main" &&
        !value.family_decomposition && (
          <p role="alert">原结果未提供保存的对比；请选择此原结果中的比较。</p>
        )}
      {study && (selected >= 0 || familySelection || activeCategorySelection) && (
        <ContinuityControls
          study={study}
          autoSave={autoSaveReading && !reading && !detail}
          followChanges
          quiet
          value={{
            ...study.context.continuity,
            version: "research-continuity-v1",
            reading: resultPosition,
          }}
        />
      )}
      {view === "main" && decomposed && (
        <div className="result-reading-body result-page-reading">
          <DecompositionResult value={value} variable={focusedVariable} />
        </div>
      )}
      {view === "family" && (
        <div className="result-reading-body result-page-reading">
          <FamilyComparisons
            key={result.id}
            value={value}
            research={research}
            resultHandle={result.id}
            initialSelection={familySelection}
            onSelectionChange={(next) => {
              setFamilySelection(next);
              setAutoSaveReading(!!next);
            }}
          />
        </div>
      )}
      <div className="result-reading-body" hidden={!showProbabilities}>
        <AdditiveResultExplorer
          key={result.id}
          value={value}
          showFocusControl={false}
          focusedVariable={focusedVariable}
          selected={selected}
          onSelect={setSelected}
          categorySelection={activeCategorySelection}
          onCategorySelection={setCategorySelection}
          categoryDiscussionReference={activeCategorySelection ? resultReference : undefined}
          contrastLabel={(contrast) => additiveContrastLabel(input, contrast)}
          research={research}
          reference={(index) => ({
            kind: "result",
            result_handle: result.id,
            input_id: input.input_id,
            content_result_id: value.result_id,
            contrast_index: index,
          })}
        />
      </div>
      {methodVisited && (
        <Modal
          layout="reading"
          open={detail === "method"}
          title="方法与诊断"
          discussionReference={resultReference}
          close={() => setDetail(undefined)}
        >
          <details>
            <summary>原方法、输入与来源</summary>
            <ResearchElement
              researchId={research}
              label="实际分析输入"
              reference={{
                kind: "input",
                input_job_id: result.input_job_id,
                input_id: input.input_id,
              }}
            />
            <RelationshipInputSummary input={input} />
          </details>
          <ModelPerformance value={value} onSource={openLocation} />
          {!!value.diagnostics?.warnings.length && (
            <ul aria-label="数值诊断">
              {value.diagnostics.warnings.map((warning, index) => (
                <li key={index}>{warning}</li>
              ))}
            </ul>
          )}
          {!!input.limitations.length && (
            <section aria-label="适用限制">
              <h3>适用限制</h3>
              {input.limitations.map((item) => (
                <p key={item.code}>{item.message}</p>
              ))}
            </section>
          )}
          <ResultDiagnostics value={value} onSource={openLocation} />
        </Modal>
      )}
      {detail && detail !== "method" && (
        <Modal
          discussionReference={
            detail === "predictive" && predictiveReference
              ? predictiveReference
              : {
                  kind: "result",
                  result_handle: result.id,
                  input_id: input.input_id,
                  content_result_id: value.result_id,
                }
          }
          layout="reading"
          title="先验与后验预测检查"
          close={() => {
            if (detail === "predictive" && predictionActive)
              setAutoSaveReading(true);
            setPredictionActive(false);
            setDetail(undefined);
          }}
        >
          {detail === "predictive" && (
            <PredictiveChecks
              heading={false}
              focusedVariable={displayedVariable}
              onDiscussionReference={setPredictiveReference}
              study={study}
              focus={originalFocus}
              position={predictivePosition}
              active={predictionActive && !reading}
              onReadingChange={() => {
                setPredictionActive(true);
                setAutoSaveReading(false);
              }}
              progress={predictiveProgress}
              onRunPrior={onRunPrior}
              value={value}
              research={research}
              inputJob={result.input_job_id}
              resultHandle={result.id}
              preparation={preparation}
            />
          )}
        </Modal>
      )}
      {reading && (
        <RelationshipReading
          key={JSON.stringify([result.id, reading, requestedPosition])}
          research={research}
          inputJob={result.input_job_id}
          inputId={input.input_id}
          resultHandle={result.id}
          target={reading}
          close={() => setReading(undefined)}
          study={study}
          focus={originalFocus}
          position={originalPosition}
          returnTo={returnTo ?? resultPosition}
          preparation={preparation}
        />
      )}
    </section>
  );
}
