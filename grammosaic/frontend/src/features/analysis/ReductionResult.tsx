import {
  estimationDescription,
  applicationDescription,
} from "./derivedCoverage";
import { formatNumber } from "../../shared/formatNumber";
import { useState } from "react";
import type {
  ReductionFit,
  ReductionSummary,
} from "../../shared/api/workspace";
import { transformScopeLabel } from "./TransformEditor";
import "./ReductionResult.css";

const percent = (value: number) => `${formatNumber(value * 100)}%`;
type ReadingSummary = Pick<
  ReductionSummary,
  "name" | "method" | "estimation_scope" | "outputs"
>;
export function reductionTitle(
  summary: Pick<ReductionSummary, "name" | "method">,
) {
  const algorithm = summary.method.algorithm.toUpperCase();
  return summary.name.trim().toUpperCase() === algorithm
    ? algorithm
    : `${algorithm} · ${summary.name}`;
}
export function ReductionResult({
  fit,
  summary,
  busy,
  take,
  initialComponent,
  onActiveComponent,
}: {
  fit: ReductionFit;
  summary: ReadingSummary;
  busy?: boolean;
  take?: (components: number[]) => void;
  initialComponent?: number;
  onActiveComponent?: (index: number | null) => void;
}) {
  const [selected, setSelected] = useState<number[]>([]);
  const [active, setActive] = useState(
    initialComponent ?? fit.components[0]?.index ?? 1,
  );
  const [details, setDetails] = useState(false);
  const component = fit.components.find((item) => item.index === active);
  const retained = fit.components
    .filter((item) => selected.includes(item.index))
    .reduce((sum, item) => sum + item.explained_ratio, 0);
  const isPca = summary.method.algorithm === "pca";
  const ratio = take ? (selected.length ? retained : undefined) : component?.explained_ratio;
  const summaryLabel = take ? "已选保留" : component?.name;
  return (
    <section className="reduction-result" aria-label="降维计算结果">
      <div className="reduction-command">
        <strong>{reductionTitle(summary)}</strong>
        <button
          className="text-button"
          type="button"
          aria-expanded={details}
          onClick={() => {
            setDetails(!details);
            onActiveComponent?.(details ? active : null);
          }}
        >
          输入与方法
        </button>
      </div>
      <div className="reduction-retained">
        <strong>
          {ratio === undefined
            ? (take ? "尚未选择成分" : "暂无成分结果")
            : `${summaryLabel} ${percent(ratio)}`}
        </strong>
        {ratio !== undefined && (
          <span>占输入{isPca ? "方差" : "惯量"}的比例</span>
        )}
      </div>
      {!details ? (
        <div className="reduction-charts">
          <section aria-label="成分与碎石图">
            <h3>{isPca ? "方差" : "惯量"}分解</h3>
            <div className="reduction-axis-list">
              {fit.components.map((axis) => (
                <div
                  key={axis.index}
                  className={active === axis.index ? "is-active" : ""}
                >
                  <label>
                    {take && (
                      <input
                        type="checkbox"
                        aria-label={`取用 ${axis.name}`}
                        disabled={busy || !take}
                        checked={selected.includes(axis.index)}
                        onChange={(event) =>
                          setSelected(
                            event.target.checked
                              ? [...selected, axis.index].sort((a, b) => a - b)
                              : selected.filter((id) => id !== axis.index),
                          )
                        }
                      />
                    )}
                    <span title={axis.name}>成分 {axis.index}</span>
                  </label>
                  <button
                    type="button"
                    aria-label={`查看 ${axis.name} 贡献`}
                    aria-pressed={active === axis.index}
                    onClick={() => {
                      setActive(axis.index);
                      onActiveComponent?.(axis.index);
                    }}
                  >
                    <span className="reduction-bar-track">
                      <i style={{ width: `${axis.explained_ratio * 100}%` }} />
                    </span>
                    <span>{percent(axis.explained_ratio)}</span>
                  </button>
                  <small title="按顺序累计保留">
                    累计 {percent(axis.cumulative_ratio)}
                  </small>
                </div>
              ))}
            </div>
          </section>
          <section aria-label="变量贡献">
            <h3>{component?.name} · 系数与贡献</h3>
            <div className="reduction-coefficients">
              {component?.coefficients.map((value, index) => (
                <div key={`${value.variable_id}:${value.category}:${index}`}>
                  <span
                    title={`${fit.input_definitions.find((input) => input.id === value.variable_id)?.name ?? value.variable_id}${value.category === null ? "" : ` · ${value.label}`}`}
                  >
                    {value.category !== null && (
                      <small className="reduction-input-name">
                        {fit.input_definitions.find(
                          (input) => input.id === value.variable_id,
                        )?.name ?? value.variable_id}
                      </small>
                    )}
                    {value.label}
                  </span>
                  <span className="reduction-bar-track">
                    <i style={{ width: `${value.contribution * 100}%` }} />
                  </span>
                  <span>{percent(value.contribution)}</span>
                  <small title="原成分系数">
                    {formatNumber(value.coefficient)}
                  </small>
                </div>
              ))}
            </div>
          </section>
        </div>
      ) : (
        <section className="reduction-details" aria-label="保存的降维依据">
          <p>
            {estimationDescription(fit)}；
            {applicationDescription(fit.application_members)}；输出观察：
            {fit.observations.length}
          </p>
          <p>估计范围：{transformScopeLabel(summary.estimation_scope)}</p>
          <p>
            输入：
            {fit.input_definitions.map((input) => input.name).join("、")}
          </p>
          <p>
            计算与坐标取自保存结果；取用成分生成普通加工变量，采用到方案仍由研究者明确操作。
          </p>
          <p>
            按原对象等权；缺失不插补，重复输入不合并。有序类别按无序类别处理。
          </p>
          {!isPca && (
            <p>
              占比读取原始输入惯量，未作校正；类别频率与混合输入权重已固定。
            </p>
          )}
          {Array.isArray(fit.fixed_parameters.tied_eigenvalue_axes) &&
            fit.fixed_parameters.tied_eigenvalue_axes.length > 0 && (
              <p>
                存在相同或近同特征值，相关轴的方向可能旋转；单轴系数不具有唯一性。
              </p>
            )}
          <dl>
            {Object.entries(fit.counts).map(([key, value]) => (
              <div key={key}>
                <dt>
                  {(
                    {
                      usable: "有效得分",
                      fitted: "实际估计对象",
                      estimation_candidates: "范围内候选对象",
                      estimation_excluded: "估计排除",
                      ambiguous_duplicate_inputs: "输入存在重复观察",
                      nonfinite_projection: "投影得分非有限",
                      source_missing: "来源缺失",
                      no_observation: "无原观察",
                      duplicate_observation: "重复观察",
                      transform_undefined: "无法加工",
                    } as Record<string, string>
                  )[key] ??
                    (key.startsWith("estimation_excluded:")
                      ? "估计排除 · "
                      : "") +
                      (key.includes("ambiguous_duplicate_inputs")
                        ? "输入重复"
                        : key.includes("outside_common_sample")
                          ? "不属共同样本"
                          : key.includes("unavailable_input")
                            ? "输入不可用"
                            : key.includes("unseen_category")
                              ? "未见类别"
                              : "其他原因")}
                </dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
          {Array.isArray(fit.fixed_parameters.features) && (
            <table>
              <caption>固定的输入中心与尺度</caption>
              <thead>
                <tr>
                  <th>输入</th>
                  <th>中心</th>
                  <th>尺度</th>
                </tr>
              </thead>
              <tbody>
                {fit.fixed_parameters.features.map((item, index) => {
                  const feature = item as {
                    variable_id: string;
                    label: string;
                    category: string | null;
                    center: number;
                    scale: number;
                  };
                  const name = fit.input_definitions.find(
                    (input) => input.id === feature.variable_id,
                  )?.name;
                  return (
                    <tr key={index}>
                      <th>
                        {name && feature.category !== null
                          ? `${name} · ${feature.label}`
                          : feature.label}
                      </th>
                      <td>{formatNumber(feature.center)}</td>
                      <td>{formatNumber(feature.scale)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
          <p>
            成分方向以绝对值最大的编码系数为正；中心与尺度取自原估计对象，连续输入使用总体标准差。
          </p>
        </section>
      )}
      {take && (
        <div className="reduction-save">
          <button
            className="primary"
            type="button"
            title="每个成分保存为独立材料，随后可在方案中选择。"
            disabled={busy || !selected.length}
            onClick={() => take(selected)}
          >
            将选中成分保存为材料{selected.length ? ` · ${selected.length}` : ""}
          </button>
        </div>
      )}
      {!!summary.outputs?.length && (
        <small>
          已取用：
          {summary.outputs
            .map((output) => `成分 ${output.component}`)
            .join("、")}
        </small>
      )}
    </section>
  );
}
