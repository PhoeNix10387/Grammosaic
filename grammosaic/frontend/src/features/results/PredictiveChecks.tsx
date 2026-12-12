import {
  PredictiveGroups,
  PredictiveMembers,
  savedPredictionGroupLabels,
} from "./PredictiveGroups";
import {
  PredictiveInterval,
  PredictiveLegend,
  PredictiveCurve,
  PredictiveCheckDetail,
  PredictiveCheckList,
} from "./PredictiveStatistics";
import { ScientificTable, ScientificFields } from "./ScientificTable";
import { ResearchElement } from "../../shared/ResearchElement";
import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useState,
  type CSSProperties,
  type ReactNode,
} from "react";
import type { components } from "../../shared/api/generated";
import { relationshipApi } from "../../shared/api/relationships";
import type { AdditiveResultValue } from "../analysis/relationshipModel";
import { formatNumber } from "../../shared/formatNumber";
import {
  effectColors,
  plotColors,
  predictiveColors,
} from "../../shared/scientificVisuals";
import "./predictive-checks.css";
import { EChart } from "../../shared/EChart";
import { savedHistogramOption } from "../../shared/chartOptions";
import { useFrozenOptions } from "../samples/useFrozenOptions";
import { useDiagnosticScroll } from "../../shared/useDiagnosticScroll";
import type { Study } from "../../shared/study";
import { ContinuityControls } from "../analysis/ContinuityControls";
import {
  RelationshipReading,
  sameRelationshipFocus,
} from "./RelationshipReading";
import {
  largestPredictionGroup,
  PredictiveOverview,
  type PredictiveReading as Reading,
} from "./PredictiveOverview";

type Schema = components["schemas"];
type Review = Schema["PredictiveReview"];
type Group = Schema["PredictiveGroup"];
const percent = (v: number) => `${formatNumber(v * 100)}%`;
const dimensions = {
  overall: "总体比例",
  family: "语系",
  society_area: "社会地区",
  nominal_x: "变量类别",
};
const readingQuestions: Record<Reading, string> = {
  overall: "模拟能重现总体事件比例吗？",
  relationship: "模拟能重现不同类别或取值范围的事件率差异吗？",
  groups: "模拟能重现语系或社会地区之间的事件率差异吗？",
  structure: "模拟能重现不同距离下，两种语言响应不同的比例吗？",
};
function checkReading(check: Schema["PredictiveCheck"]): Reading {
  if (check.kind === "group_dispersion") return "groups";
  if (check.kind === "category_contrast" || check.kind === "continuous_bin")
    return "relationship";
  return "structure";
}
function groupReading(dimension: Group["dimension"]): Reading {
  if (dimension === "overall") return "overall";
  if (dimension === "nominal_x") return "relationship";
  return "groups";
}
function checkGroupDimension(check?: Schema["PredictiveCheck"]) {
  return check?.kind === "group_dispersion"
    ? check.check_id.endsWith(":society_area")
      ? "society_area"
      : "family"
    : undefined;
}
function checkSupport(check: Schema["PredictiveCheck"]) {
  const support = check.support;
  const fields =
    check.kind === "category_contrast"
      ? [
          ["denominator_a", "列类别贡献权重和"],
          ["denominator_b", "行类别贡献权重和"],
        ]
      : check.kind === "phylogenetic_disagreement" ||
          check.kind === "spatial_disagreement"
        ? [
            ["pair_weight_sum", "配对权重和"],
            ["pair_count", "不同语言配对数（非独立样本量）"],
          ]
        : [
            ["denominator", "原贡献权重和"],
            ["group_count", "组数"],
            ["language_count", "不同语言数"],
          ];
  return fields.flatMap(([key, label]) =>
    typeof support?.[key] === "number"
      ? [`${label} ${formatNumber(support[key])}`]
      : [],
  );
}

/** Render saved draws and domain summaries; never sample or aggregate scientific quantities here. */
export function SavedPrediction({
  group,
  label,
  showLegend = true,
}: {
  group: Group;
  label: string;
  showLegend?: boolean;
}) {
  const d = group.event_fraction;
  const [drawTableOpen, setDrawTableOpen] = useState(false);
  return (
    <section className="prediction-group" aria-label={label}>
      <div className="prediction-group-heading">
        <h4>{label}</h4>
        <p>
          {group.unit === "language" ? "原语言" : "社会贡献"} · 分母{" "}
          {formatNumber(group.denominator)}
          {group.denominator_kind === "original_contribution_weight_sum"
            ? "（原贡献权重和）"
            : "（不同语言数）"}
        </p>
      </div>
      <PredictiveInterval distribution={d} label={label} />
      {showLegend && <PredictiveLegend has50={!!d.interval50} />}
      <p className="prediction-key">
        观察 {d.observed == null ? "未提供" : percent(d.observed)} · 复制中位数{" "}
        {percent(d.median)} · 95%预测区间 {d.interval.map(percent).join("–")}
      </p>
      {d.interval[0] === 0 && d.interval[1] === 1 && (
        <p>这一统计量的区间检查辨别力有限。</p>
      )}
      <details onToggle={(event) => setDrawTableOpen(event.currentTarget.open)}>
        <summary>模拟数值与样本量</summary>
        <dl>
          <dt>模拟中位数</dt>
          <dd>{formatNumber(d.median)}</dd>
          <dt>模拟区间</dt>
          <dd>[{d.interval.map(formatNumber).join(", ")}]</dd>
          <dt>50%模拟区间</dt>
          <dd>
            {d.interval50
              ? `[${d.interval50.map(formatNumber).join(", ")}]`
              : "未保存"}
          </dd>
          <dt>包含等号的尾比例（≤／≥观察）</dt>
          <dd>
            {d.fraction_at_or_below_observed == null
              ? "未提供"
              : formatNumber(d.fraction_at_or_below_observed)}
            ／
            {d.fraction_at_or_above_observed == null
              ? "未提供"
              : formatNumber(d.fraction_at_or_above_observed)}
          </dd>
          <dt>观察事件率</dt>
          <dd>{d.observed == null ? "未提供" : formatNumber(d.observed)}</dd>
        </dl>
        <p>
          分组可以重叠，不能相加成总体；模拟区间不是参数后验区间或校准保证。
        </p>
        <div className="prediction-table">
          <p>
            原语言 {group.language_object_keys.length} 种；原社会{" "}
            {group.society_object_keys.length} 个；社会贡献{" "}
            {group.contribution_indices.length} 条。
          </p>
          {drawTableOpen && (
            <ScientificTable
              rows={d.draws}
              columns={[
                { label: "抽样", value: (_, index) => index + 1 },
                { label: "模拟事件率", value: (value) => value },
              ]}
            />
          )}
        </div>
      </details>
    </section>
  );
}

function PredictiveHeading({ question, controls, actions }: {
  question: string;
  controls: ReactNode;
  actions: ReactNode;
}) {
  return (
    <header className="predictive-reading-heading">
      <h3>{question}</h3>
      <div className="predictive-toolbar">{controls}{actions}</div>
    </header>
  );
}

function SavedReview({
  review,
  value,
  groupLabels = {},
  research,
  reference,
  initialGroup,
  initialCheck,
  initialReading,
  focusedVariable,
  stageControls,
  toolbar,
  stageQuestion,
  onCheckChange,
  onGroupChange,
  onReadingSelect,
  openContribution,
}: {
  review: Review;
  value: AdditiveResultValue;
  groupLabels?: Record<string, string>;
  initialGroup?: Schema["PredictiveDiscussion"]["group"];
  initialCheck?: string | null;
  initialReading?: Reading;
  focusedVariable?: string;
  stageControls: ReactNode;
  toolbar?: ReactNode;
  stageQuestion: string;
  onCheckChange?: (check: Schema["PredictiveCheck"]) => void;
  onGroupChange?: (group: Group) => void;
  onReadingSelect?: (level: Reading) => void;
  research: string;
  reference: (group?: Group) => Schema["PredictiveDiscussion"];
  openContribution?: (index: number) => void;
}) {
  const presentedChecks = useMemo(
    () =>
      (review.checks ?? []).map((c) => {
        if (c.kind !== "category_contrast") return c;
        const term = value.input.terms.find(
          (t) => t.variable_id === c.variable_id,
        );
        const categoryLabel = (code: unknown) =>
          term && term.kind !== "continuous"
            ? (term.levels.find((l) => l.code_id === String(code))?.label ??
              String(code))
            : String(code);
        const a = categoryLabel(c.support?.category_a),
          b = categoryLabel(c.support?.category_b);
        return {
          ...c,
          label: `${a} − ${b}`,
          support: { ...c.support, category_a_label: a, category_b_label: b },
        };
      }),
    [review.checks, value.input.terms],
  );
  const variables = [
    ...new Set(
      [
        ...value.input.terms.map((t) => t.variable_id),
        ...presentedChecks.map((c) => c.variable_id),
        ...review.groups
          .filter((g) => g.dimension === "nominal_x")
          .map((g) => g.variable_id),
      ].filter((v): v is string => !!v),
    ),
  ];
  const check = presentedChecks.find((c) => c.check_id === initialCheck);
  const [selectedVariable, setSelectedVariable] = useState(
    check?.variable_id ??
      initialGroup?.variable_id ??
      focusedVariable ??
      variables[0],
  );
  const activeVariable = variables.includes(selectedVariable ?? "")
    ? selectedVariable
    : variables[0];
  // Synchronize external focus before the user can change the visible selector.
  useLayoutEffect(() => {
    if (focusedVariable && !initialCheck && !initialGroup)
      setSelectedVariable(focusedVariable);
  }, [focusedVariable]);
  const [level, setLevel] = useState<Reading>(() =>
    check
      ? checkReading(check)
      : initialGroup
        ? groupReading(initialGroup.dimension)
        : (initialReading ?? (variables.length ? "relationship" : "overall")),
  );
  const groupDimensions = (["family", "society_area"] as const).filter(
    (kind) =>
      review.groups.some((g) => g.dimension === kind) ||
      presentedChecks.some((c) => checkGroupDimension(c) === kind),
  );
  const [groupDimension, setGroupDimension] = useState<
    "family" | "society_area"
  >(
    initialGroup?.dimension === "family" ||
      initialGroup?.dimension === "society_area"
      ? initialGroup.dimension
      : (checkGroupDimension(check) ??
          groupDimensions.find((kind) =>
            review.groups.some((g) => g.dimension === kind),
          ) ??
          groupDimensions[0] ??
          "family"),
  );
  const dimension =
    level === "overall"
      ? "overall"
      : level === "relationship"
        ? "nominal_x"
        : groupDimension;
  const checks = presentedChecks.filter(
    (c) =>
      checkReading(c) === level &&
      (level !== "relationship" || c.variable_id === activeVariable) &&
      (level !== "groups" || checkGroupDimension(c) === groupDimension),
  );
  const activeCheck = check && checks.includes(check) ? check : undefined;
  const activeCheckSupport = activeCheck ? checkSupport(activeCheck) : [];
  const [draw, setDraw] = useState(0);
  const groups = review.groups.filter(
    (g) =>
      g.dimension === dimension &&
      (dimension !== "nominal_x" || g.variable_id === activeVariable),
  );
  const group =
    initialGroup?.dimension === dimension
      ? groups.find(
          (g) =>
            (g.variable_id ?? null) === (initialGroup.variable_id ?? null) &&
            JSON.stringify(g.value) === JSON.stringify(initialGroup.value),
        )
      : largestPredictionGroup(groups);
  function chooseReading(
    next: Reading,
    variable = activeVariable,
    grouping = groupDimension,
  ) {
    const candidatesForCheck = presentedChecks.filter(
      (c) =>
        checkReading(c) === next &&
        (next !== "relationship" || c.variable_id === variable) &&
        (next !== "groups" || checkGroupDimension(c) === grouping),
    );
    const nextCheck =
      candidatesForCheck.find((c) => c.status === "available" && c.statistic) ??
      candidatesForCheck[0];
    const candidates = review.groups.filter((g) =>
      next === "overall"
        ? g.dimension === "overall"
        : next === "relationship"
          ? g.dimension === "nominal_x" && g.variable_id === variable
          : next === "groups" && g.dimension === grouping,
    );
    const nextGroup = largestPredictionGroup(candidates);
    if (nextGroup && (next === "groups" || !nextCheck))
      onGroupChange?.(nextGroup);
    else if (nextCheck) onCheckChange?.(nextCheck);
    else onReadingSelect?.(next);
  }
  const savedGroupLabels = useMemo(
    () => ({
      ...savedPredictionGroupLabels(review.contributions ?? []),
      ...groupLabels,
    }),
    [review.contributions, groupLabels],
  );
  const label = (g: Group) => {
    if (g.dimension === "overall") return "总体事件率";
    if (g.value == null) return "未知组";
    if (savedGroupLabels[`${g.dimension}:${String(g.value)}`])
      return savedGroupLabels[`${g.dimension}:${String(g.value)}`];
    const term = value.input.terms.find((t) => t.variable_id === g.variable_id);
    const code = String(g.value);
    const category =
      term && term.kind !== "continuous"
        ? term.levels.find((l) => l.code_id === code)?.label
        : undefined;
    const variable = value.input.measurements.find(
      (m) => m.variable_id === g.variable_id,
    )?.name;
    return `${variable ? `${variable} · ` : ""}${
      category ??
      (typeof g.value === "object" && g.value !== null
        ? (() => {
            const bounds = g.value as Record<string, unknown>;
            return typeof bounds.lower === "number" &&
              typeof bounds.upper === "number"
              ? `${formatNumber(bounds.lower)}–${formatNumber(bounds.upper)}`
              : "所选分组";
          })()
        : code)
    }`;
  };
  const variableLabel = (variable?: string) =>
    value.input.measurements.find((m) => m.variable_id === variable)?.name ??
    variable;
  const histogram = review.probability_histogram;
  const counts = histogram.counts_by_draw[draw] ?? [];
  // Geometry scales saved counts only; no rebinning, averaging, quantiles or new simulation.
  return (
    <>
      <PredictiveHeading question={stageQuestion} controls={stageControls} actions={toolbar} />
      {review.status === "probabilities_only" && (
        <p className="predictive-unavailable">
          目前仅保存概率模拟。资料复制及其检查尚未完成。
        </p>
      )}
      {!!review.warnings.length && (
        <details className="predictive-warning">
          <summary>保存检查的说明（{review.warnings.length}）</summary>
          {review.warnings.map((warning, index) => (
            <p key={index}>{warning}</p>
          ))}
        </details>
      )}
      <PredictiveOverview
        level={level}
        onSelect={(next) => {
          if (next === level) return;
          setLevel(next);
          chooseReading(next);
        }}
        groups={review.groups}
        checks={presentedChecks}
        variable={activeVariable}
        variableLabel={variableLabel(activeVariable)}
        groupLabel={label}
        replicated={review.status !== "probabilities_only"}
      />
      <div className="predictive-detail-bar">
        <p className="predictive-question">
          {readingQuestions[level]}
          {level === "relationship" && variables.length === 1 && (
            <small> {variableLabel(activeVariable)}</small>
          )}
        </p>
        {level === "relationship" && variables.length > 1 && (
          <label>
            检查变量
            <select
              value={activeVariable}
              onChange={(event) => {
                const next = event.target.value;
                setSelectedVariable(next);
                chooseReading("relationship", next);
              }}
            >
              {variables.map((variable) => (
                <option key={variable} value={variable}>
                  {variableLabel(variable)}
                </option>
              ))}
            </select>
          </label>
        )}
        {level === "groups" && groupDimensions.length > 1 && (
          <label>
            分组依据
            <select
              value={dimension}
              onChange={(e) => {
                const next = e.target.value as "family" | "society_area";
                setGroupDimension(next);
                chooseReading("groups", activeVariable, next);
              }}
            >
              {groupDimensions.map((kind) => (
                <option key={kind} value={kind}>
                  {dimensions[kind]}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      <p className="prediction-key">
        {review.kind === "prior" ? "先验预测" : "后验预测"} ·{" "}
        {review.draw_count} 次已保存抽样 · {review.language_count} 种原语言。
        {review.status !== "probabilities_only" && (
          <>
            沿冻结观察设计复制，每种语言一次响应，跨组贡献共享该响应。
            {level === "groups" && " 社会地区沿原社会位置来源。"}
          </>
        )}
      </p>
      {(level === "relationship" || level === "structure") &&
        [
          ...new Set(
            checks
              .filter((c) => c.kind !== "category_contrast")
              .map((c) => `${c.kind}:${c.variable_id ?? ""}`),
          ),
        ].map((key) => (
          <PredictiveCurve
            key={key}
            checks={checks.filter(
              (c) => `${c.kind}:${c.variable_id ?? ""}` === key,
            )}
            selected={check?.check_id}
            onSelect={(c) => onCheckChange?.(c)}
          />
        ))}
      {initialCheck && !check && (
        <p role="alert">此阶段未保存原选中的统计检查。</p>
      )}
      {level !== "overall" && (
        <div
          className={
            checks.some((c) => c.kind === "category_contrast")
              ? "predictive-contrast-reading"
              : undefined
          }
        >
          <div>
            <PredictiveCheckList
              checks={checks}
              selected={initialCheck ?? undefined}
              onSelect={(c) => onCheckChange?.(c)}
            />
          </div>
          {activeCheck && (
            <div>
              {activeCheckSupport.length > 0 && (
                <p className="prediction-key">
                  {activeCheckSupport.join(" · ")}
                </p>
              )}
              <PredictiveCheckDetail check={activeCheck} />
              <ResearchElement
                researchId={research}
                reference={reference()}
                label="当前预测统计检查"
              />
            </div>
          )}
        </div>
      )}
      {level !== "structure" &&
        (level !== "relationship" ||
          !checks.length ||
          review.groups.some(
            (g) =>
              g.dimension === "nominal_x" && g.variable_id === activeVariable,
          )) && (
          <>
            <div
              className={
                dimension === "overall" ? undefined : "predictive-overview"
              }
            >
              {dimension !== "overall" && !!groups.length && (
                <PredictiveGroups
                  groups={groups}
                  selected={group}
                  label={label}
                  onSelect={(next) => onGroupChange?.(next)}
                />
              )}
              {group ? (
                <SavedPrediction
                  group={group}
                  label={label(group)}
                  showLegend={false}
                />
              ) : (
                <p role={initialGroup ? "alert" : undefined}>
                  {initialGroup
                    ? "此检查未保存原选中组。"
                    : "此读法未保存分组事件率。"}
                </p>
              )}
            </div>
            {group && (
              <ResearchElement
                researchId={research}
                reference={reference(group)}
                label="当前预测分组"
              />
            )}
            {group && openContribution && (
              <PredictiveMembers
                key={JSON.stringify([
                  group.dimension,
                  group.variable_id,
                  group.value,
                ])}
                group={group}
                contributions={review.contributions ?? []}
                openContribution={openContribution}
              />
            )}
          </>
        )}
      <details>
        <summary>语言概率分布</summary>
        <p>
          每根柱是该次已保存抽样落在区间内的语言数；分母 {histogram.denominator}{" "}
          原语言。
        </p>
        {!!histogram.counts_by_draw.length && (
          <label>
            已保存抽样 {draw + 1}
            <input
              aria-label="查看哪次已保存概率抽样"
              type="range"
              min={0}
              max={histogram.counts_by_draw.length - 1}
              value={draw}
              onChange={(e) => setDraw(Number(e.target.value))}
            />
          </label>
        )}
        {counts.length ? (
          <EChart
            height={210}
            label={`第 ${draw + 1} 次模拟的语言概率分布，分母 ${histogram.denominator} 原语言`}
            option={savedHistogramOption(histogram.edges, counts)}
          />
        ) : (
          <p>未保存此抽样的概率区间计数。</p>
        )}
        <details>
          <summary>原区间与计数</summary>
          <div className="prediction-table">
            <table>
              <thead>
                <tr>
                  <th>概率区间</th>
                  <th>原语言数</th>
                </tr>
              </thead>
              <tbody>
                {counts.map((count, i) => (
                  <tr key={i}>
                    <td>
                      {formatNumber(histogram.edges[i])}–
                      {formatNumber(histogram.edges[i + 1])}
                    </td>
                    <td>{count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      </details>
      <details>
        <summary>模拟条件</summary>
        <p>
          {review.model_scope === "full_model" ? "完整模型" : "部分模型"} ·{" "}
          {review.components.join(" / ")}。尾部比例是描述性预测比例，不是校准 p
          值。
        </p>
        <p>{review.replication_law}</p>
        <div className="prediction-table">
          <ScientificFields rows={[["随机种子", review.seed]]} />
        </div>
      </details>
    </>
  );
}

function NamedSavedReview({
  reference,
  review,
  value,
  preparation,
  research,
  initialGroup,
  initialCheck,
  initialReading,
  focusedVariable,
  stageControls,
  toolbar,
  stageQuestion,
  onCheckChange,
  onGroupChange,
  onReadingSelect,
  openContribution,
}: {
  review: Review;
  value: AdditiveResultValue;
  preparation: Schema["PreparationOut"];
  research: string;
  reference: (group?: Group) => Schema["PredictiveDiscussion"];
  initialGroup?: Schema["PredictiveDiscussion"]["group"];
  initialCheck?: string | null;
  initialReading?: Reading;
  focusedVariable?: string;
  stageControls: ReactNode;
  toolbar?: ReactNode;
  stageQuestion: string;
  onCheckChange?: (check: Schema["PredictiveCheck"]) => void;
  onGroupChange?: (group: Group) => void;
  onReadingSelect?: (level: Reading) => void;
  openContribution?: (index: number) => void;
}) {
  const { options } = useFrozenOptions(research, preparation);
  const groupLabels = Object.fromEntries(
    (options?.groups ?? []).map((g) => [
      `${g.dimension === "family_roots" ? "family" : "society_area"}:${g.key}`,
      g.label ?? g.key,
    ]),
  );
  return (
    <SavedReview
      review={review}
      value={value}
      openContribution={openContribution}
      groupLabels={groupLabels}
      initialGroup={initialGroup}
      focusedVariable={focusedVariable}
      stageControls={stageControls}
      toolbar={toolbar}
      stageQuestion={stageQuestion}
      initialCheck={initialCheck}
      initialReading={initialReading}
      onCheckChange={onCheckChange}
      onGroupChange={onGroupChange}
      onReadingSelect={onReadingSelect}
      research={research}
      reference={reference}
    />
  );
}

export function PredictiveChecks({
  onRunPrior,
  progress,
  value,
  research,
  inputJob,
  resultHandle,
  preparation,
  study,
  focus,
  position,
  active = true,
  onReadingChange,
  heading = true,
  toolbar,
  onDiscussionReference,
  focusedVariable,
}: {
  value: AdditiveResultValue;
  focusedVariable?: string;
  onDiscussionReference?: (reference?: Schema["PredictiveDiscussion"]) => void;
  heading?: boolean;
  toolbar?: ReactNode;
  study?: Study;
  focus?: Schema["RelationshipFocus"];
  position?: Schema["DiagnosticPosition"];
  active?: boolean;
  onReadingChange?: () => void;
  research: string;
  inputJob: string;
  resultHandle: string;
  onRunPrior?: () => void;
  progress?: Schema["RunPredictiveProgress"] | null;
  preparation?: Schema["PreparationOut"];
}) {
  const [contribution, setContribution] = useState<number>();
  const original =
    position?.request.kind === "predictive" ? position.request : undefined;
  const validPosition =
    !original ||
    (!!focus &&
      !!position?.focus &&
      sameRelationshipFocus(position.focus, focus) &&
      original.input_job_id === inputJob &&
      original.input_id === value.input.input_id &&
      (original.prediction_kind !== "posterior" ||
        (original.result_handle === resultHandle &&
          original.content_result_id === value.result_id)));
  const [mode, setMode] = useState<"prior" | "posterior">(
    original?.prediction_kind ?? "posterior",
  );
  const [selectedGroup, setSelectedGroup] = useState(original?.group);
  const [selectedCheck, setSelectedCheck] = useState(original?.check_id);
  const [selectedReading, setSelectedReading] = useState<Reading>();
  const [touched, setTouched] = useState(false);
  const positionKey = JSON.stringify(position);
  useEffect(() => {
    setMode(original?.prediction_kind ?? "posterior");
    setSelectedGroup(original?.group);
    setSelectedCheck(original?.check_id);
    setSelectedReading(undefined);
    setTouched(false);
  }, [positionKey]);
  const [retry, setRetry] = useState(0);
  const key = JSON.stringify([
    research,
    inputJob,
    value.input.input_id,
    resultHandle,
    value.result_id,
    mode,
  ]);
  const [state, setState] = useState<{
    key: string;
    loading?: boolean;
    error?: string;
    response?: Schema["OwnedPredictiveReview"];
  }>({ key: "" });
  useEffect(() => {
    if (!validPosition) return;
    const abort = new AbortController();
    setState({ key, loading: true });
    void relationshipApi
      .predictive(
        research,
        inputJob,
        value.input.input_id,
        mode,
        mode === "posterior"
          ? { handle: resultHandle, contentId: value.result_id }
          : undefined,
        abort.signal,
      )
      .then((response) => {
        if (
          response.input_job_id !== inputJob ||
          response.input_id !== value.input.input_id ||
          response.kind !== mode ||
          (mode === "posterior" &&
            (response.result_handle !== resultHandle ||
              response.content_result_id !== value.result_id)) ||
          (response.value &&
            (response.value.input_id !== value.input.input_id ||
              response.value.kind !== mode ||
              (mode === "posterior" &&
                response.value.result_id !== value.result_id))) ||
          (response.status === "complete" && !response.value)
        )
          throw Error("预测检查不属于当前原输入或结果。");
        if (!abort.signal.aborted) setState({ key, response });
      })
      .catch((error) => {
        if (!abort.signal.aborted)
          setState({
            key,
            error: error instanceof Error ? error.message : "预测检查读取失败",
          });
      });
    return () => abort.abort();
  }, [key, retry, validPosition, progress?.[mode]]);
  const visible = state.key === key ? state : undefined;
  const status = progress?.[mode] ?? visible?.response?.status;
  const incomplete = visible?.response && visible.response.status !== "complete";
  const canReadAgain = !!visible?.error || (incomplete && status === "available");
  const missingLabel =
    status === "failed"
      ? "计算未完成，未保存完整检查。"
      : status === "stopped"
        ? "已停止，未保存完整检查。"
        : status === "running"
          ? "正在计算，还没有保存的完整检查。"
          : status === "available"
            ? "尚未读取到已保存检查。"
            : status === "not_ready"
              ? "尚未就绪，后台检查尚未开始。"
              : "尚未执行。";
  const baseRequest: Schema["PredictiveDiscussion"] = {
    kind: "predictive",
    input_job_id: inputJob,
    input_id: value.input.input_id,
    prediction_kind: mode,
    ...(mode === "posterior"
      ? { result_handle: resultHandle, content_result_id: value.result_id }
      : {}),
  };
  const request = (
    group?: Schema["PredictiveDiscussion"]["group"],
  ): Schema["PredictiveDiscussion"] => ({
    ...baseRequest,
    ...(group ? { group } : selectedCheck ? { check_id: selectedCheck } : {}),
  });
  const groupRequest = (group: Group) => ({
    dimension: group.dimension,
    variable_id: group.variable_id,
    value: group.value,
  });
  const groupReference = (group?: Group) =>
    request(group ? groupRequest(group) : undefined);
  const changeReading = (next: Reading) => {
    setSelectedReading(next);
    setSelectedGroup(undefined);
    setSelectedCheck(undefined);
    setTouched(true);
    onReadingChange?.();
  };
  const chooseGroup = (group: Group) => {
    changeReading(groupReading(group.dimension));
    setSelectedGroup(groupRequest(group));
  };
  const chooseCheck = (check: Schema["PredictiveCheck"]) => {
    changeReading(checkReading(check));
    setSelectedCheck(check.check_id);
  };
  const groupExists = selectedCheck
    ? !!visible?.response?.value?.checks?.some(
        (c) => c.check_id === selectedCheck,
      )
    : !selectedGroup ||
      !!visible?.response?.value?.groups.some(
        (g) =>
          g.dimension === selectedGroup.dimension &&
          (g.variable_id ?? null) === (selectedGroup.variable_id ?? null) &&
          JSON.stringify(g.value) === JSON.stringify(selectedGroup.value),
      );
  const discussionReference = validPosition
    ? groupExists
      ? request(selectedGroup)
      : baseRequest
    : undefined;
  const discussionKey = JSON.stringify(discussionReference);
  useEffect(() => {
    onDiscussionReference?.(discussionReference);
  }, [discussionKey, onDiscussionReference]);
  const showSelection = groupExists || mode === original?.prediction_kind;
  const { root, scroll } = useDiagnosticScroll({
    identity: JSON.stringify([
      research,
      inputJob,
      value.input.input_id,
      resultHandle,
      value.result_id,
      positionKey,
    ]),
    initial: position?.scroll,
    ready: validPosition && !!visible?.response,
    enabled: !!study,
    changed: () => {
      setTouched(true);
      onReadingChange?.();
    },
  });
  const stageQuestion =
    mode === "prior"
      ? "观察资料前，模型允许出现怎样的资料？"
      : "结合资料后，模型能否重现观察特征？";
  const stageControls = (
    <div
      className="view-segment"
      role="group"
      aria-label="预测检查类型"
    >
      {(["posterior", "prior"] as const).map((kind) => (
        <button
          key={kind}
          type="button"
          aria-pressed={mode === kind}
          onClick={() => {
            if (mode === kind) return;
            const check = visible?.response?.value?.checks?.find(
              (c) => c.check_id === selectedCheck,
            );
            if (check) setSelectedReading(checkReading(check));
            else if (selectedGroup)
              setSelectedReading(groupReading(selectedGroup.dimension));
            setMode(kind);
            setTouched(true);
            onReadingChange?.();
          }}
        >
          {kind === "prior" ? "先验预测" : "后验预测"}
        </button>
      ))}
    </div>
  );
  if (!validPosition)
    return <p role="alert">原预测位置不属于该输入或结果，未替换为当前检查。</p>;
  return (
    <section
      ref={root}
      className="predictive-checks"
      style={
        {
          "--ppc-observed": predictiveColors.observed,
          "--ppc-replicated": predictiveColors.predicted,
          "--ppc-band-50": predictiveColors.band50,
          "--ppc-band-95": predictiveColors.band95,
          "--ppc-grid": plotColors.grid,
          "--ppc-label": plotColors.text,
          "--ppc-paper": plotColors.surface,
          "--ppc-negative": effectColors.negative,
          "--ppc-zero": effectColors.zero,
          "--ppc-positive": effectColors.positive,
        } as CSSProperties
      }
      aria-label="先验与后验预测检查"
    >
      {heading && <h3>预测检查</h3>}
      {study && focus && (
        <ContinuityControls
          study={study}
          followChanges
          quiet
          autoSave={
            active &&
            touched &&
            !!visible?.response &&
            !!discussionReference &&
            (groupExists || mode !== original?.prediction_kind)
          }
          value={{
            ...study.context.continuity,
            version: "research-continuity-v1",
            reading: {
              kind: "diagnostic",
              focus,
              request: discussionReference ?? baseRequest,
              scroll,
            },
          }}
        />
      )}
      {!visible?.response?.value && (
        <>
          <PredictiveHeading question={stageQuestion} controls={stageControls} actions={toolbar} />
        </>
      )}
      {visible?.loading && <p role="status">读取已保存预测检查…</p>}
      {(visible?.error || incomplete) && (
        <div className="predictive-unavailable">
          {visible?.error ? (
            <p role="alert">{visible.error}</p>
          ) : (
            <p>
              此{mode === "prior" ? "输入的先验" : "原结果的后验"}
              预测检查{missingLabel}
            </p>
          )}
          {mode === "prior" && visible?.response?.status === "not_performed" && onRunPrior && (
            <button type="button" onClick={onRunPrior}>运行先验预测检查</button>
          )}
          {incomplete && progress?.errors?.[mode] && (
            <details>
              <summary>计算说明</summary>
              <p>{progress.errors[mode]}</p>
            </details>
          )}
          {canReadAgain && (
            <button
              type="button"
              className="text-button"
              onClick={() => setRetry((n) => n + 1)}
            >
              重新读取检查
            </button>
          )}

        </div>
      )}
      {visible?.response?.value &&
        (preparation?.source_preparation_id ===
        value.input.specification.source_preparation_id ? (
          <NamedSavedReview
            openContribution={setContribution}
            initialGroup={showSelection ? selectedGroup : undefined}
            focusedVariable={focusedVariable}
            stageControls={stageControls}
            toolbar={toolbar}
            stageQuestion={stageQuestion}
            initialCheck={showSelection ? selectedCheck : undefined}
            initialReading={selectedReading}
            onCheckChange={chooseCheck}
            onGroupChange={chooseGroup}
            onReadingSelect={changeReading}
            reference={groupReference}
            key={JSON.stringify([key, positionKey])}
            review={visible.response.value}
            value={value}
            preparation={preparation}
            research={research}
          />
        ) : (
          <SavedReview
            research={research}
            openContribution={setContribution}
            initialGroup={showSelection ? selectedGroup : undefined}
            focusedVariable={focusedVariable}
            stageControls={stageControls}
            toolbar={toolbar}
            stageQuestion={stageQuestion}
            initialCheck={showSelection ? selectedCheck : undefined}
            initialReading={selectedReading}
            onCheckChange={chooseCheck}
            onGroupChange={chooseGroup}
            onReadingSelect={changeReading}
            reference={groupReference}
            key={JSON.stringify([key, positionKey])}
            review={visible.response.value}
            value={value}
          />
        ))}
      {contribution !== undefined && (
        <RelationshipReading
          research={research}
          inputJob={inputJob}
          inputId={value.input.input_id}
          resultHandle={resultHandle}
          target={{
            kind: "location",
            location: {
              input_id: value.input.input_id,
              artifact: "contributions",
              pointer: `/${contribution}`,
            },
          }}
          close={() => setContribution(undefined)}
          study={study}
          focus={focus}
        />
      )}
    </section>
  );
}
