import type { components } from "../../shared/api/generated";
import type { AdditiveResultValue } from "../analysis/relationshipModel";
import { formatNumber } from "../../shared/formatNumber";

export function ModelPerformance({
  value,
  onSource,
}: {
  value: AdditiveResultValue;
  onSource: (location: components["schemas"]["ArtifactLocation"]) => void;
}) {
  const summary = value.loo?.status === "complete" ? value.loo.result : null;
  return (
    <details className="result-model-performance">
      <summary>
        模型表现 · LOOIC {summary ? formatNumber(summary.looic) : "未计算"}
        {summary && <span> · 越低越好（相同观察条件下）</span>}
        {summary && !summary.reliable && <span> · PSIS 近似需检查</span>}
      </summary>
      {summary ? (
        <>
          <dl className="relationship-sample">
            <div>
              <dt>ELPD_LOO</dt>
              <dd>{formatNumber(summary.elpd_loo)}</dd>
            </div>
            <div>
              <dt>p_loo（有效参数数）</dt>
              <dd>{formatNumber(summary.p_loo)}</dd>
            </div>
            <div>
              <dt>后验抽样数</dt>
              <dd>{summary.draws}</dd>
            </div>
            <div>
              <dt>观察数</dt>
              <dd>{summary.observations}</dd>
            </div>
            <div>
              <dt>观察单位</dt>
              <dd>语言（每语言一次 Bernoulli）</dd>
            </div>
          </dl>
          <p role={summary.reliable ? "status" : "alert"}>
            PSIS 近似{summary.reliable ? "诊断通过" : "需检查"} · 高／无效
            Pareto k 语言数（阈值 {formatNumber(summary.pareto_k_threshold)}
            ）：
            {summary.bad_pareto_k_count} 种语言
            {summary.nonfinite_pareto_k_count > 0 &&
              ` · 非有限 k：${summary.nonfinite_pareto_k_count} 种语言`}
          </p>
          <p>
            基于 INLA 联合后验近似、按语言留一的
            PSIS-LOO；仅在观察对象、响应定义与似然相同时参照高低，不表示因果效应或对未见语系的泛化能力。
          </p>

          <button onClick={() => onSource(summary.source)}>
            完整 PSIS-LOO 与逐语言数值
          </button>
        </>
      ) : (
        <p>此保存结果没有 PSIS-LOO；未重新计算。</p>
      )}
    </details>
  );
}
