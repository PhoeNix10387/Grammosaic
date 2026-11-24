import { Modal } from "../../shared/Modal";
import { ContinuousProbabilityExplorer } from "./ContinuousProbabilityExplorer";
import { CategoryProbabilityExplorer } from "./CategoryProbabilityExplorer";
import { ResearchElement } from "../../shared/ResearchElement";
import { useEffect, useId, useState } from "react";
import type { RelationshipResult } from "../../shared/api/relationships";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import type { components } from "../../shared/api/generated";
import { formatNumber } from "../../shared/formatNumber";
import { oddsRatioScale } from "./oddsRatioScale";
import "./result-exploration.css";
import { EChart } from "../../shared/EChart";
import { oddsIntervalOption } from "../../shared/chartOptions";

type SavedValue = RelationshipResult["value"];
type Contrast = SavedValue["contrasts"][number];
type CategorySelection = components["schemas"]["CategoryDifferenceSelection"];

function SavedInterval({
  contrast,
  label,
  scale,
}: {
  contrast: Contrast;
  label: string;
  scale: ReturnType<typeof oddsRatioScale>;
}) {
  const odds = contrast.odds_ratio;
  const valid =
    [odds.q025, odds.median, odds.q975].every(
      (v) => Number.isFinite(v) && v > 0,
    ) &&
    odds.q025 <= odds.median &&
    odds.median <= odds.q975;
  if (!valid)
    return (
      <p role="status">原值不满足正值区间要求，无法绘制；保存数值仍可查看。</p>
    );
  return (
    <EChart
      label={`${label}：OR ${formatNumber(odds.median)}，95%区间 ${formatNumber(odds.q025)}至${formatNumber(odds.q975)}，对数刻度`}
      height={125}
      option={oddsIntervalOption(
        odds,
        [
          Math.max(Number.MIN_VALUE, 10 ** scale.low),
          Math.min(Number.MAX_VALUE, 10 ** scale.high),
        ],
        label,
      )}
    />
  );
}

/** Temporary exploration of saved contrasts only; no new estimate or adopted scope. */
export function AdditiveResultExplorer({
  value,
  showFocusControl = true,
  focusedVariable,
  selected,
  onSelect,
  contrastLabel,
  research,
  reference,
  categorySelection,
  onCategorySelection,
  categoryDiscussionReference,
}: {
  value: SavedValue;
  showFocusControl?: boolean;
  focusedVariable?: string;
  selected: number;
  onSelect: (index: number) => void;
  contrastLabel: (contrast: Contrast) => string;
  research: string;
  reference: (
    index: number,
  ) => import("../../shared/api/workspace").ResearchObjectReference;
  categorySelection?: CategorySelection;
  onCategorySelection?: (selection: CategorySelection | undefined) => void;
  categoryDiscussionReference?: ResearchObjectReference;
}) {
  const id = useId();
  const [window, setWindow] = useState<"technical">();
  const { input, contrasts } = value;
  const [variable, setVariable] = useState(
    () =>
      focusedVariable ??
      contrasts[selected]?.definition.variable_id ??
      input.terms[0]?.variable_id ??
      "",
  );
  useEffect(() => {
    if (focusedVariable) setVariable(focusedVariable);
  }, [focusedVariable]);
  useEffect(() => {
    const chosenVariable = contrasts[selected]?.definition.variable_id;
    if (!focusedVariable && chosenVariable) setVariable(chosenVariable);
  }, [selected, contrasts, focusedVariable]);
  const term = input.terms.find((term) => term.variable_id === variable);
  const names = new Map(
    input.measurements.map((measurement) => [
      measurement.variable_id,
      measurement.name,
    ]),
  );
  const name = (variable: string) =>
    names.get(variable) ??
    input.terms.find((term) => term.variable_id === variable)?.label ??
    variable;
  const scale = oddsRatioScale(
    contrasts.flatMap(({ odds_ratio }) => [
      odds_ratio.q025,
      odds_ratio.median,
      odds_ratio.q975,
    ]),
  );
  const indexed = contrasts.map((contrast, index) => ({ contrast, index }));
  const choices = indexed.filter(
    ({ contrast }) => contrast.definition.variable_id === variable,
  );
  const current = choices.find(({ index }) => index === selected);
  const discussionReference = current ? reference(current.index) : null;
  const ess = value.ess && "version" in value.ess ? value.ess : undefined;
  const currentESS = current ? ess?.estimates[current.index] : undefined;
  const categorical = term && term.kind !== "continuous";
  const decomposed = value.family_decomposition?.focal_variable_id === variable;
  const showSavedAssociation =
    !decomposed && value.category_probabilities?.status !== "complete";
  const choose = (index: number) => {
    setVariable(contrasts[index].definition.variable_id);
    onSelect(index);
  };
  return (
    <section className="result-explorer" aria-label="选择原结果对比">
      <div className="result-explorer-controls">
        {showFocusControl && (
          <label htmlFor={`${id}-x`}>
            查看的 X
            <select
              id={`${id}-x`}
              value={variable}
              onChange={(event) => {
                const variable = event.target.value;
                setVariable(variable);
                const first = indexed.find(
                  ({ contrast }) =>
                    contrast.definition.variable_id === variable,
                );
                if (first) onSelect(first.index);
              }}
            >
              {input.terms.map((term) => (
                <option key={term.variable_id} value={term.variable_id}>
                  {name(term.variable_id)}
                </option>
              ))}
            </select>
          </label>
        )}
        {!decomposed &&
          (showSavedAssociation || !categorical) &&
          choices.length !== 1 && (
            <label htmlFor={`${id}-contrast`}>
              比较方向
              <select
                id={`${id}-contrast`}
                disabled={!choices.length}
                value={current?.index ?? ""}
                onChange={(event) => choose(Number(event.target.value))}
              >
                {!choices.length && (
                  <option value="">此 X 没有已保存对比</option>
                )}
                {choices.map(({ contrast, index }) => (
                  <option key={index} value={index}>
                    {contrastLabel(contrast)}
                  </option>
                ))}
              </select>
            </label>
          )}
      </div>
      {showSavedAssociation && current ? (
        <section
          className="result-saved-association"
          aria-label="已保存关联估计"
        >
          <h3>已保存关联估计 · 优势比</h3>
          <p>
            {name(variable)} · {contrastLabel(current.contrast)}
          </p>
          <SavedInterval
            scale={scale}
            contrast={current.contrast}
            label={contrastLabel(current.contrast)}
          />
          <p className="result-association-value">
            OR {formatNumber(current.contrast.odds_ratio.median)}
          </p>
          <p>
            95% 等尾后验区间 [{formatNumber(current.contrast.odds_ratio.q025)},{" "}
            {formatNumber(current.contrast.odds_ratio.q975)}]
          </p>
          <p className="result-explorer-note">
            1 表示此对比无差异；优势比不是概率差。概率图尚未保存完成。
          </p>
        </section>
      ) : term?.kind === "continuous" ? (
        <ContinuousProbabilityExplorer
          value={value}
          variable={variable}
          discussionReference={discussionReference}
        />
      ) : (
        <CategoryProbabilityExplorer
          key={variable}
          discussionReference={discussionReference}
          categoryDiscussionReference={categoryDiscussionReference}
          categorySelection={categorySelection}
          onCategorySelection={onCategorySelection}
          research={research}
          value={value}
          variable={variable}
          selected={selected}
          onSelect={choose}
        />
      )}
      <footer className="result-explorer-footer">
        {current && (
          <ResearchElement
            researchId={research}
            reference={reference(current.index)}
            label={`${current.contrast.definition.kind === "continuous_increment" ? "OR · " : ""}${contrastLabel(current.contrast)}`}
          />
        )}
        <div className="result-low-frequency-actions">
          {!decomposed && (
            <button
              aria-label="OR 对比与近似 ESS"
              title="OR 对比与近似 ESS"
              onClick={() => setWindow("technical")}
            >
              OR / ESS
            </button>
          )}
        </div>
      </footer>
      {window === "technical" && (
        <Modal
          discussionReference={discussionReference}
          layout="reading"
          title="OR 对比与近似 ESS"
          close={() => setWindow(undefined)}
        >
          {current ? (
            <section
              className="result-explorer-current"
              aria-label="当前原保存对比"
            >
              <h3>
                {name(variable)} · {contrastLabel(current.contrast)}
              </h3>
              <p>
                {current.contrast.definition.kind === "category_comparison"
                  ? "比较类别相对于对照类别；保持原保存方向。"
                  : `原单位增量；参照值${term?.kind === "continuous" ? ` ${formatNumber(term.resolved_scale.reference)} ${term.resolved_scale.original_unit}` : "见原输入"}。`}
              </p>
              <p className="result-explorer-note">
                OR 是事件优势的比值：1
                表示此对比无差异。区间显示估计的不确定性；
                这不是风险比、概率差或因果效应，区间校准尚未建立。
              </p>
              <SavedInterval
                scale={scale}
                contrast={current.contrast}
                label={`${name(variable)} · ${contrastLabel(current.contrast)}`}
              />
              <p className="result-explorer-note">
                OR · 共用对数刻度；虚线为 1。
              </p>
              <dl className="result-explorer-values">
                <div>
                  <dt>OR 中位数</dt>
                  <dd>{formatNumber(current.contrast.odds_ratio.median)}</dd>
                </div>
                <div>
                  <dt>
                    95% 等尾
                    {current.contrast.interval.kind === "bayesian_posterior"
                      ? "贝叶斯后验区间"
                      : "广义贝叶斯后验区间"}
                  </dt>
                  <dd>
                    [{formatNumber(current.contrast.odds_ratio.q025)},{" "}
                    {formatNumber(current.contrast.odds_ratio.q975)}]
                  </dd>
                </div>
              </dl>
              {currentESS?.reason && <p>{currentESS.reason.message}</p>}
              {currentESS?.above_languages && (
                <p>
                  此对比的近似 ESS
                  高于语言数，表示相对指定独立参照的精度优势，不表示更多独立语言。
                </p>
              )}
              {ess && (
                <section>
                  <h4>近似 ESS 的含义与条件</h4>
                  <p>
                    近似 ESS：
                    {currentESS?.status === "available" &&
                    currentESS.ess != null
                      ? formatNumber(currentESS.ess)
                      : "尚无可用估计"}
                    {ess && ` · 实际语言数 ${ess.language_observations}`}
                  </p>
                  <p>{ess.meaning}</p>
                  <p>{ess.independent_reference}</p>
                  <p>
                    针对当前比较，固定依赖参数并使用局部近似；不保证代表性或区间覆盖率。反向比较的
                    ESS 相同。
                  </p>
                </section>
              )}
            </section>
          ) : (
            <p role="status">
              此 X 没有已保存对比；可阅读原输入，不补算或推断结果。
            </p>
          )}
        </Modal>
      )}
    </section>
  );
}
