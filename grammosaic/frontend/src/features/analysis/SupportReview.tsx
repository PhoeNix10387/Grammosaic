import { formatNumber } from "../../shared/formatNumber";
import { useState } from "react";
import type { RelationshipPlan } from "../../shared/api/relationships";
import { frozenRead, frozenReviewApi } from "../../shared/api/frozenReviews";
import { checkFrozenIdentity } from "../samples/useFrozenOptions";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useRelationshipRead } from "./useRelationships";
import type { PreparedRelationship } from "./RelationshipSpecification";

const checkLabel = (stage: string) =>
  (
    ({
      bindings: "资料绑定",
      codebooks: "类别定义",
      groups: "群体",
      observations: "原观察",
      wide_rows: "共同资料行",
      common_design: "共同设计",
      full_tree_and_classification_resource_bytes: "完整谱系与分类资源",
      bm_basis: "谱系 BM 基础",
      spde_mesh_and_projection: "空间网格与投影",
      numerical_execution: "数值运行",
      posterior_predictive: "后验预测",
      prior_sensitivity: "先验敏感性",
      interval_calibration: "区间校准",
      measurement_applicability: "测量适用性",
      source_supported_interpretation: "来源支持的解释",
      researcher_use: "研究使用判断",
      "source-support": "来源支持",
      prior: "先验",
      "numerical-input": "数值输入",
      "posterior-checks": "后验检查",
    }) as Record<string, string>
  )[stage] ?? stage;

export function SupportReview({
  research,
  plan,
  prepared,
  disabled,
}: {
  research: string;
  plan: RelationshipPlan;
  prepared?: PreparedRelationship;
  disabled: boolean;
}) {
  const [open, setOpen] = useState(false);
  const identity =
    open && prepared && prepared.status === "ready"
      ? JSON.stringify([
          research,
          plan.id,
          plan.revision,
          plan.specification,
          prepared.id,
          prepared.generation,
        ])
      : null;
  const read = useRelationshipRead(identity, async (signal) => {
    if (
      !prepared ||
      prepared.id !== plan.preparation.preparation_job_id ||
      prepared.source_preparation_id !==
        plan.preparation.source_preparation_id ||
      prepared.preparation_id !== plan.preparation.preparation_id ||
      prepared.catalog_context_id !== plan.preparation.catalog_context_id
    )
      throw new Error("缺少此原规格的完整准备身份；不能用当前准备替代。");
    const value = await frozenReviewApi.support(
      research,
      plan.id,
      { ...frozenRead(prepared), revision: plan.revision },
      signal,
    );
    checkFrozenIdentity(prepared, value, value.value.binding);
    if (
      value.plan.id !== plan.id ||
      value.plan.revision !== plan.revision ||
      value.plan.specification.version !== plan.specification.version ||
      value.execution_authorized ||
      value.value.execution_authorized ||
      value.value.numerical_input_created ||
      value.value.input_id
    )
      throw new Error("支持预检与原规格或只读契约不一致。");
    return value;
  });
  return (
    <section aria-label="原规格支持预检">
      <button
        disabled={disabled || read.pending || !prepared}
        onClick={() => {
          if (open) read.retry();
          else setOpen(true);
        }}
      >
        检查分析支持
      </button>
      <p>读取已保存方案及其原准备资料。</p>
      <ReadFeedback label="支持预检" {...read} />
      {read.value && (
        <>
          <h3>
            {read.value.value.status === "supported"
              ? "支持检查通过"
              : "支持检查受阻"}
          </h3>
          <p>
            当前规格
            {read.value.current_specification_matches ? "一致" : "已变化"}
            。此检查尚未生成可运行的输入。
          </p>
          <p>
            检查宽行 {read.value.value.checks.scanned_wide_rows} /{" "}
            {read.value.value.checks.total_wide_rows}；
            {read.value.value.checks.exhaustive_within_support_checks
              ? "已完成支持检查范围内全体读取"
              : "部分读取"}
            。
          </p>
          <p>
            完成：
            {read.value.value.checks.completed_stages
              .map(checkLabel)
              .join("、") || "无"}
            。停止阶段：
            {read.value.value.checks.stopped_stage
              ? checkLabel(read.value.value.checks.stopped_stage)
              : "无"}
            。
          </p>
          <p>
            未检查：
            {read.value.value.checks.not_checked.map(checkLabel).join("、") ||
              "未列出其他检查"}
          </p>
          {read.value.value.issues.map((issue, i) => (
            <p key={i} role="status">
              {issue.message}
            </p>
          ))}
          {read.value.value.counts && (
            <p>
              候选 {read.value.value.counts.candidate_rows}；纳入语言{" "}
              {read.value.value.counts.languages}；社会{" "}
              {read.value.value.counts.societies}；贡献{" "}
              {read.value.value.counts.contributions}；权重合计{" "}
              {formatNumber(read.value.value.counts.weight_sum)}。
            </p>
          )}
          {read.value.value.terms?.map((term) => (
            <section key={term.variable_id}>
              <h4>{term.label || "解释变量"}</h4>
              <p>{term.representation_reason}</p>
              {term.kind === "continuous" ? (
                <p>
                  参考值 {formatNumber(term.resolved_scale.reference)}；增量{" "}
                  {formatNumber(term.resolved_scale.original_delta)} {term.unit}
                  ；斜率先验中心 {formatNumber(term.prior.center)}、标准差{" "}
                  {formatNumber(term.prior.sd)}。
                </p>
              ) : (
                <>
                  <p>
                    类别差先验标准差：
                    {formatNumber(term.prior.pairwise_log_odds_sd)}
                  </p>
                  <ul>
                    {term.category_support.map((category) => (
                      <li key={category.code_id}>
                        {category.label || category.code_id}：
                        {category.languages} 语言；权重{" "}
                        {formatNumber(category.weight_sum)}；
                        {category.included_in_candidate
                          ? "纳入候选"
                          : "未纳入候选"}
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </section>
          ))}
          {read.value.plan.specification.y_codes && (
            <p>
              结果编码：
              {Object.entries(read.value.plan.specification.y_codes)
                .map(
                  ([code, value]) =>
                    `${code} → ${value === 1 ? "事件" : "非事件"}`,
                )
                .join("；")}
            </p>
          )}
          {read.value.plan.specification.intercept_prior && (
            <p>
              截距先验中心{" "}
              {formatNumber(
                read.value.plan.specification.intercept_prior.center,
              )}
              ；标准差{" "}
              {formatNumber(read.value.plan.specification.intercept_prior.sd)}。
            </p>
          )}
          {read.value.plan.specification.parameters?.phylogeny && (
            <p>
              谱系效应先验：P(σ &gt;{" "}
              {formatNumber(
                read.value.plan.specification.parameters.phylogeny.sigma,
              )}
              ) ={" "}
              {formatNumber(
                read.value.plan.specification.parameters.phylogeny.probability,
              )}
              。
            </p>
          )}
          {read.value.plan.specification.parameters?.spatial && (
            <p>
              空间先验：P(范围 &lt;{" "}
              {formatNumber(
                read.value.plan.specification.parameters.spatial.range_km,
              )}{" "}
              km) ={" "}
              {formatNumber(
                read.value.plan.specification.parameters.spatial
                  .range_probability,
              )}
              ；P(σ &gt;{" "}
              {formatNumber(
                read.value.plan.specification.parameters.spatial.sigma,
              )}
              ) ={" "}
              {formatNumber(
                read.value.plan.specification.parameters.spatial
                  .sigma_probability,
              )}
              ；球面网格参数{" "}
              {read.value.plan.specification.parameters.spatial.mesh_globe}。
            </p>
          )}
        </>
      )}
    </section>
  );
}
