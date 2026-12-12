import {
  ScientificTable,
  ScientificValue,
  ScientificFields,
} from "./ScientificTable";
import { useState } from "react";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import type { components } from "../../shared/api/generated";
import { Modal } from "../../shared/Modal";
import {
  ResearchElement,
  requestResearchAttachment,
} from "../../shared/ResearchElement";
import type { RelationshipResult } from "../../shared/api/relationships";
import { CategoryDifferenceMatrix } from "./CategoryDifferenceMatrix";
import {
  DifferencePlot,
  intervalPosition,
  ProbabilityDifference,
  probabilityDifferenceExtent,
} from "./ProbabilityDifference";
import { formatNumber } from "../../shared/formatNumber";
import { categoryColor } from "../../shared/scientificVisuals";

type SavedValue = RelationshipResult["value"];
type CategorySelection = components["schemas"]["CategoryDifferenceSelection"];
const percent = (value: number) => `${formatNumber(100 * value)}%`;

function categoryDifferenceSummary(
  target: string,
  reference: string,
  median: number,
  eventLabel?: string,
) {
  const probability = eventLabel ? `“${eventLabel}”的概率` : "事件概率";
  if (median === 0)
    return `模型估计，“${target}”与“${reference}”两类的${probability}相差 0 个百分点。`;
  const magnitude = 100 * Math.abs(median);
  const rounded =
    magnitude >= 1 ? Math.round(magnitude) : Number(magnitude.toPrecision(2));
  const direction = median > 0 ? "高" : "低";
  return `模型估计，“${target}”类别下${probability}比“${reference}”类别下${direction}约 ${rounded} 个百分点。`;
}

/** Only saved summaries and presentation-unit conversion; no new estimate. */
export function CategoryProbabilityExplorer({
  value,
  variable,
  discussionReference,
  selected,
  onSelect,
  categorySelection,
  onCategorySelection,
  categoryDiscussionReference,
  research,
}: {
  value: SavedValue;
  variable: string;
  discussionReference?: ResearchObjectReference | null;
  selected: number;
  onSelect: (index: number) => void;
  categorySelection?: CategorySelection;
  onCategorySelection?: (selection: CategorySelection | undefined) => void;
  categoryDiscussionReference?: ResearchObjectReference;
  research?: string;
}) {
  const [details, setDetails] = useState(false);
  const [query, setQuery] = useState("");
  const [localSelection, setLocalSelection] = useState<CategorySelection>();
  const selection = onCategorySelection ? categorySelection : localSelection;
  const setSelection = onCategorySelection ?? setLocalSelection;
  const probability = value.category_probabilities;
  const term = value.input.terms.find((item) => item.variable_id === variable);
  if (!probability || probability.status !== "complete" || !probability.result)
    return (
      <p className="result-explorer-note">
        此原结果未计算类别概率与概率差。{probability?.reason} 原保存 OR
        仍可查看。
      </p>
    );
  if (!term || term.kind === "continuous")
    return <p>此 X 未提供类别概率；可查看原保存增量对比。</p>;
  const result = probability.result;
  if (
    result.input_id !== value.input.input_id ||
    result.result_id !== value.result_id
  )
    return <p role="alert">概率产物与本结果身份不一致，无法展示。</p>;
  if (value.family_decomposition?.focal_variable_id === variable)
    return (
      <p className="result-explorer-note">
        {(result.unavailable ?? [])
          .filter((item) => item.variable_id === variable)
          .map((item, index) => (
            <span key={index}>{String(item.reason)}</span>
          ))}{" "}
        类别组成概率转移须有明确合法份额与观察支持；当前请读取上方两层系数与
        OR。
      </p>
    );
  const levels =
    term.kind === "ordinal" && term.ordered_code_ids?.length
      ? term.ordered_code_ids
          .map((code) => term.levels.find((item) => item.code_id === code)!)
          .filter(Boolean)
      : term.levels;
  const label = (code: string) =>
    term.levels.find((item) => item.code_id === code)?.label ?? code;
  const categories = levels.flatMap((level) => {
    const item = result.categories.find(
      (item) => item.variable_id === variable && item.code_id === level.code_id,
    );
    return item ? [{ ...item, label: label(level.code_id) }] : [];
  });
  const differences = result.differences.filter(
    (item) => item.variable_id === variable,
  );
  const definition = value.contrasts[selected]?.definition;
  const event = value.input.outcome?.event;
  const labelText = event?.label?.trim();
  const eventLabel = labelText && !/^[-+]?\d+(?:\.\d+)?$/.test(labelText) && labelText !== event?.code_id
    ? labelText
    : event?.definition?.trim() || undefined;
  const firstSelected =
    selection?.variable_id === variable ? selection.cells[0] : undefined;
  const current = firstSelected
    ? differences.find(
        (item) =>
          item.to_code_id === firstSelected.to_code_id &&
          item.from_code_id === firstSelected.from_code_id,
      )
    : definition?.kind === "category_comparison" &&
        definition.variable_id === variable
      ? differences.find(
          (item) =>
            item.to_code_id === definition.numerator_code_id &&
            item.from_code_id === definition.denominator_code_id,
        )
      : undefined;
  const contrastIndex = (to: string | undefined, from: string | undefined) =>
    value.contrasts.findIndex(
      (item) =>
        item.definition.kind === "category_comparison" &&
        item.definition.variable_id === variable &&
        item.definition.numerator_code_id === to &&
        item.definition.denominator_code_id === from,
    );
  const choose = (to: string | undefined, from: string | undefined) => {
    const index = contrastIndex(to, from);
    if (index >= 0) onSelect(index);
  };
  const codes = new Set(levels.map((level) => level.code_id));
  const hasMatrix =
    levels.length > 2 &&
    differences.some(
      (item) => codes.has(item.from_code_id) && codes.has(item.to_code_id),
    );
  const isBinary = levels.length === 2;
  const otherDirection = isBinary
    ? differences.find(
        (item) =>
          item !== current &&
          contrastIndex(item.to_code_id, item.from_code_id) >= 0,
      )
    : undefined;
  const directionLabel = otherDirection
    ? `${current ? "反向查看" : "查看"} ${label(otherDirection.to_code_id)} − ${label(otherDirection.from_code_id)}`
    : undefined;
  const directionAction = otherDirection && (
    <button
      type="button"
      className="text-button probability-reading-action category-reverse-direction"
      aria-label={directionLabel}
      title={directionLabel}
      onClick={() =>
        choose(otherDirection.to_code_id, otherDirection.from_code_id)
      }
    >
      {current ? "反向查看" : directionLabel}
    </button>
  );
  const target = categories.find(
    ({ code_id }) => code_id === current?.to_code_id,
  );
  const reference = categories.find(
    ({ code_id }) => code_id === current?.from_code_id,
  );
  const endpointSupport = [target, reference]
    .filter((item) => item !== undefined)
    .flatMap(({ code_id, label, observation_support }) =>
      observation_support
        ? [{ code_id, label, support: observation_support }]
        : [],
    );
  const quoteSelection =
    selection?.variable_id === variable && selection.cells.length
      ? selection
      : current && {
          variable_id: variable,
          cells: [
            {
              from_code_id: current.from_code_id,
              to_code_id: current.to_code_id,
            },
          ],
        };
  const quoteReference =
    categoryDiscussionReference ??
    (discussionReference?.kind === "result" && quoteSelection
      ? {
          kind: "result" as const,
          result_handle: discussionReference.result_handle,
          input_id: discussionReference.input_id,
          content_result_id: discussionReference.content_result_id,
          category_difference_selection: quoteSelection,
        }
      : undefined);
  const extent = probabilityDifferenceExtent(differences.map((item) => item.posterior));
  const interval = current && (
    <ProbabilityDifference
      posterior={current.posterior}
      target={{ label: label(current.to_code_id) }}
      reference={{ label: label(current.from_code_id) }}
      extent={extent}
      statusLabel="当前概率差"
      chartLabel="概率差"
      endpointAction={directionAction}
      summary={categoryDifferenceSummary(
        label(current.to_code_id),
        label(current.from_code_id),
        current.posterior.median,
        eventLabel,
      )}
    />
  );
  const comparison = levels.length > 1 && (
    <section className="category-current-comparison" aria-label="所选概率差" data-supported={endpointSupport.length > 0 || undefined}>
      {!hasMatrix && <h3>所选概率差</h3>}
      {current ? (
        hasMatrix ? (
          <div className="category-contrast-reading">
            <div className="category-contrast-summary" aria-live="polite">
              <p className="category-contrast-estimate">
                <strong>
                  {current.posterior.median > 0 ? "+" : ""}
                  {formatNumber(100 * current.posterior.median)}
                </strong>
                <span>个百分点</span>
              </p>
              <div className="category-contrast-endpoints">
                {quoteSelection && quoteSelection.cells.length > 1 && (
                  <small>所选 {quoteSelection.cells.length} 格中的第一项</small>
                )}
                <p className="category-contrast-direction">{eventLabel ? `“${eventLabel}”的预测概率` : "预测事件概率"} · 后验中位估计</p>
                <h3>
                  {current.posterior.median === 0
                    ? `${label(current.to_code_id)} 与 ${label(current.from_code_id)} 的差值中位数为零`
                    : `${label(current.to_code_id)} 比 ${label(current.from_code_id)} ${current.posterior.median > 0 ? "高" : "低"}`}
                </h3>
                <p>
                  95% 等尾后验区间 [{formatNumber(100 * current.posterior.q025)}
                  , {formatNumber(100 * current.posterior.q975)}] 个百分点
                </p>
                <span className="probability-zero-reading">
                  {intervalPosition(current.posterior)}
                  {current.posterior.q025 <= 0 && current.posterior.q975 >= 0 && "，方向仍不确定"}
                </span>
              </div>
            </div>
            {research && quoteReference && (
              <ResearchElement
                researchId={research}
                reference={quoteReference}
                label="引用到讨论"
                detail={
                  quoteSelection && quoteSelection.cells.length > 1
                    ? `所选 ${quoteSelection.cells.length} 格`
                    : undefined
                }
                onOpen={() =>
                  requestResearchAttachment(research, quoteReference)
                }
              />
            )}
          </div>
        ) : (
          interval
        )
      ) : (
        <p className="category-matrix-note" role="status">
          {differences.length
            ? "请选择已保存的对比方向。"
            : "此 X 未保存概率差。"}
        </p>
      )}
      {hasMatrix && interval && (
        <div className="category-contrast-scale">
          <DifferencePlot posterior={current.posterior} extent={extent} />
          <details className="category-contrast-details">
            <summary>概率差区间图</summary>
            {interval}
          </details>
        </div>
      )}
      {!current && directionAction}
      {!isBinary && !hasMatrix && (
        <div className="result-explorer-controls">
          {(["to", "from"] as const).map((direction) => (
            <label key={direction}>
              {direction === "to" ? "目标类别" : "参照类别"}
              <select
                value={
                  (direction === "to"
                    ? current?.to_code_id
                    : current?.from_code_id) ?? ""
                }
                onChange={(event) => {
                  let to =
                    direction === "to"
                      ? event.target.value
                      : current?.to_code_id;
                  let from =
                    direction === "from"
                      ? event.target.value
                      : current?.from_code_id;
                  if (to === from) {
                    if (direction === "to") from = current?.to_code_id;
                    else to = current?.from_code_id;
                  }
                  choose(to, from);
                }}
              >
                <option value="" disabled>
                  选择类别
                </option>
                {levels.map((item) => (
                  <option key={item.code_id} value={item.code_id}>
                    {label(item.code_id)}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
      )}
      {current && !endpointSupport.length && (
        <p className="category-support-absent">此次结果没有保存两端的实际观察量。</p>
      )}
      {current && endpointSupport.length > 0 && (
        <div className="category-observation-support">
          <table className="probability-support-table">
            <caption>端点观察支持</caption>
            <thead>
              <tr>
                <td></td>
                <th scope="col">目标 · {label(current.to_code_id)}</th>
                <th scope="col">参照 · {label(current.from_code_id)}</th>
              </tr>
            </thead>
            <tbody>
              {(
                [
                  ["语言数", "languages"],
                  ["贡献数", "observations"],
                  ["权重和", "weight_sum"],
                ] as const
              ).map(([name, field]) => (
                <tr key={field}>
                  <th scope="row">{name}</th>
                  {[target, reference].map((item, index) => (
                    <td key={index}>
                      {item?.observation_support
                        ? formatNumber(item.observation_support.total[field])
                        : "未保存"}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          <details>
            <summary>分组观察明细</summary>
            {endpointSupport.map(({ code_id, label, support }) => (
              <section key={code_id}>
                <h4>{label}</h4>
                <p>{support.note}</p>
                <ScientificTable
                  caption={label}
                  rows={[
                    ...Object.entries(support.by_family).map(
                      ([name, counts]) => ({
                        name: `语系 · ${name}`,
                        ...counts,
                      }),
                    ),
                    ...Object.entries(support.by_society_area).map(
                      ([name, counts]) => ({
                        name: `社会 Area · ${name}`,
                        ...counts,
                      }),
                    ),
                  ]}
                  columns={[
                    { label: "分组", value: (item) => item.name },
                    { label: "语言数", value: (item) => item.languages },
                    { label: "贡献数", value: (item) => item.observations },
                    { label: "权重和", value: (item) => item.weight_sum },
                  ]}
                />
              </section>
            ))}
          </details>
        </div>
      )}
    </section>
  );
  return (
    <section
      className="category-probabilities"
      aria-label="原保存类别概率与概率差"
    >
      <p className="category-probability-condition">
        每一行都用同一批 {value.input.sample.languages}{" "}
        种语言。模型依次把它们设为该行类别，
        保留各语言的其他条件，再按语言等权平均预测概率。{" "}
        <button
          type="button"
          className="text-button probability-reading-action"
          aria-haspopup="dialog"
          onClick={() => setDetails(true)}
        >
          参照与数值
        </button>
      </p>
      <div
        className={`category-probability-reading${hasMatrix ? " has-category-matrix" : ""}`}
      >
        {hasMatrix && comparison}
        {hasMatrix && (
          <CategoryDifferenceMatrix
            levels={levels.map((level) => ({
              code_id: level.code_id,
              label: label(level.code_id),
            }))}
            differences={differences}
            current={current}
            selectedCells={
              selection?.variable_id === variable ? selection.cells : undefined
            }
            onSelectCells={(cells) => {
              setSelection(
                cells.length ? { variable_id: variable, cells } : undefined,
              );
              const first = cells[0];
              if (first) choose(first.to_code_id, first.from_code_id);
            }}
          />
        )}
        <div className="category-probability-plot">
          <div className="result-plot-heading">
            <div>
              <h3>
                {eventLabel ? `“${eventLabel}”的预测概率` : "各类别的预测概率"}
              </h3>
              <p>中位数 · 95% 等尾后验区间</p>
            </div>
          </div>
          {categories.length > 20 && (
            <input
              aria-label="查找结果类别"
              placeholder="查找类别"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          )}
          <table className="category-probability-table">
            <thead>
              <tr>
                <th scope="col">
                  {hasMatrix ? "类别" : (value.input.measurements?.find(
                    (item) => item.variable_id === variable,
                  )?.name ?? "原类别")}
                </th>
                <th scope="col">
                  <span className="probability-scale">
                    <span>0%</span>
                    <span>50%</span>
                    <span>100%</span>
                  </span>
                </th>
                <th scope="col">中位数</th>
              </tr>
            </thead>
            <tbody>
              {categories
                .filter((item) =>
                  item.label.toLowerCase().includes(query.toLowerCase()),
                )
                .map((item) => {
                  const from =
                    item.code_id === current?.from_code_id
                      ? current?.to_code_id
                      : current?.from_code_id;
                  const saved = differences.find(
                    ({ to_code_id, from_code_id }) =>
                      to_code_id === item.code_id && from_code_id === from,
                  );
                  const Point = (hasMatrix ? saved : levels.length > 2)
                    ? "button"
                    : "div";
                  return (
                    <tr
                      key={item.code_id}
                      className={
                        current?.to_code_id === item.code_id
                          ? "probability-selected"
                          : current?.from_code_id === item.code_id
                            ? "probability-reference"
                            : undefined
                      }
                    >
                      <th scope="row">
                        {item.label}
                        {current?.to_code_id === item.code_id ? (
                          <small className="probability-role">目标</small>
                        ) : current?.from_code_id === item.code_id ? (
                          <small className="probability-role">参照</small>
                        ) : null}
                      </th>
                      <td>
                        <Point
                          className={
                            Point === "button"
                              ? "probability-point-button"
                              : "probability-point"
                          }
                          {...(Point === "button" && {
                            type: "button" as const,
                            "aria-label": `选择目标类别 ${item.label}`,
                            onClick: () => {
                              if (hasMatrix && saved) {
                                setSelection({
                                  variable_id: variable,
                                  cells: [
                                    {
                                      from_code_id: saved.from_code_id,
                                      to_code_id: saved.to_code_id,
                                    },
                                  ],
                                });
                              }
                              choose(item.code_id, from);
                            },
                          })}
                        >
                          <svg
                            color={categoryColor(item.code_id, variable)}
                            role="img"
                            aria-label={`${item.label}：${percent(item.posterior.median)}，95% 等尾区间 ${percent(item.posterior.q025)} 至 ${percent(item.posterior.q975)}`}
                            viewBox="0 0 104 12"
                            preserveAspectRatio="xMidYMid meet"
                          >
                            {[2, 52, 102].map((tick) => (
                              <line
                                key={tick}
                                x1={tick}
                                x2={tick}
                                y1="2"
                                y2="10"
                                className="probability-axis"
                              />
                            ))}
                            <line
                              x1="2"
                              x2="102"
                              y1="6"
                              y2="6"
                              className="probability-axis"
                            />
                            <line
                              x1={2 + 100 * item.posterior.q025}
                              x2={2 + 100 * item.posterior.q975}
                              y1="6"
                              y2="6"
                              className="probability-interval"
                            />
                            {[item.posterior.q025, item.posterior.q975].map(
                              (bound, index) => (
                                <line
                                  key={index}
                                  x1={2 + 100 * bound}
                                  x2={2 + 100 * bound}
                                  y1="4"
                                  y2="8"
                                  className="probability-cap"
                                />
                              ),
                            )}
                            <circle
                              cx={2 + 100 * item.posterior.median}
                              cy="6"
                              r="2"
                            />
                          </svg>
                        </Point>
                      </td>
                      <td
                        className="probability-value"
                        title={`95% 等尾区间 ${percent(item.posterior.q025)} 至 ${percent(item.posterior.q975)}`}
                      >
                        {percent(item.posterior.median)}
                      </td>
                    </tr>
                  );
                })}
            </tbody>
          </table>
        </div>
        {!hasMatrix && comparison}
      </div>
      {details && (
        <Modal
          discussionReference={discussionReference}
          layout="reading"
          title="概率条件与保存数值"
          close={() => setDetails(false)}
        >
          <p>
            每一档都保留这 {value.input.sample.languages}{" "}
            种语言原有的其他特征、谱系和地理背景。
            一种语言对应多个社会时，先按原权重合并这些社会的线性预测值，再算出该语言的概率。
            最后对各语言的概率取平均，每种语言权重相同。
          </p>
          <p>
            点是上述平均概率在各次后验抽样中的中位数。线段给出该档概率的 95%
            等尾后验区间。
            {term.kind === "ordinal"
              ? "类别保持原顺序。"
              : "类别保持原标签顺序，不按概率排序。"}
          </p>
          <ScientificFields
            rows={[
              ["联合抽样数", result.draws],
              ["随机种子", result.seed],
            ]}
          />
          <ScientificTable
            caption="各类别保存概率"
            rows={result.categories.filter(
              (item) => item.variable_id === variable,
            )}
            columns={[
              { label: "类别", value: (item) => label(item.code_id) },
              {
                label: "概率后验",
                value: (item) => <ScientificValue value={item.posterior} />,
              },
            ]}
          />
          <ScientificTable
            caption="全部保存概率差"
            rows={result.differences.filter(
              (item) => item.variable_id === variable,
            )}
            columns={[
              {
                label: "方向",
                value: (item) =>
                  `${label(item.from_code_id)} → ${label(item.to_code_id)}`,
              },
              {
                label: "概率差后验",
                value: (item) => <ScientificValue value={item.posterior} />,
              },
            ]}
          />
        </Modal>
      )}
    </section>
  );
}
