import { ScientificValue, ScientificFields } from "./ScientificTable";
import { useEffect, useState } from "react";
import type { components } from "../../shared/api/generated";
import {
  relationshipApi,
  type RelationshipJob,
} from "../../shared/api/relationships";
import { ResearchElement } from "../../shared/ResearchElement";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import { workspaceApi } from "../../shared/api/workspace";
import { operationId, request } from "../../shared/api/client";
import type { Study } from "../../shared/study";
import { useRelationshipRead } from "../analysis/useRelationships";
import { additiveContrastLabel } from "./RelationshipResult";
import { formatNumber } from "../../shared/formatNumber";
import { publishedFitReference } from "./publishedFit";
import "./model-comparison.css";

type Comparison = components["schemas"]["ModelComparison"];
type Result = components["schemas"]["ResultView"];

function Estimate({
  posterior,
  low,
  high,
}: {
  posterior: components["schemas"]["Posterior"];
  low: number;
  high: number;
}) {
  const x = (v: number) => 8 + ((v - low) / (high - low || 1)) * 284;
  return (
    <span className="comparison-estimate">
      <svg
        viewBox="0 0 300 24"
        role="img"
        aria-label={`中位数 ${formatNumber(posterior.median)}，95% 区间 ${formatNumber(posterior.q025)} 至 ${formatNumber(posterior.q975)}`}
      >
        <line
          x1={x(0)}
          x2={x(0)}
          y1="2"
          y2="22"
          stroke="var(--color-plot-reference)"
          strokeDasharray="2 2"
        />
        <line
          x1={x(posterior.q025)}
          x2={x(posterior.q975)}
          y1="12"
          y2="12"
          stroke="currentColor"
          strokeWidth="3"
        />
        <circle cx={x(posterior.median)} cy="12" r="4" fill="currentColor" />
      </svg>
      <small
        title={`${posterior.median} [${posterior.q025}, ${posterior.q975}]`}
      >
        {formatNumber(posterior.median)} [{formatNumber(posterior.q025)},{" "}
        {formatNumber(posterior.q975)}]
      </small>
    </span>
  );
}

function outcomeIdentity({ input: { outcome, specification } }: Result) {
  return JSON.stringify([
    outcome.variable_id,
    outcome.database,
    outcome.source_version,
    outcome.event.code_id,
    outcome.complement.code_id,
    outcome.unit,
    specification.observation_model,
  ]);
}

function comparisonRelationships(value: Result) {
  const outcome = outcomeIdentity(value);
  const variableLabel = (id: string) =>
    value.input.measurements.find((item) => item.variable_id === id)?.name ||
    id;
  const variableIdentity = (id: string) => {
    const measurement = value.input.measurements.find(
      (item) => item.variable_id === id,
    );
    return [id, measurement?.database, measurement?.source_version];
  };
  const codeLabel = (id: string, code: string) => {
    const term = value.input.terms.find((item) => item.variable_id === id);
    return term && term.kind !== "continuous"
      ? term.levels.find((level) => level.code_id === code)?.label || code
      : code;
  };
  const overall = value.contrasts.map((contrast) => ({
    key: JSON.stringify([
      outcome,
      "overall",
      variableIdentity(contrast.definition.variable_id),
      contrast.definition.kind,
      contrast.definition.kind === "continuous_increment"
        ? [contrast.definition.original_delta, contrast.definition.unit]
        : [
            contrast.definition.numerator_code_id,
            contrast.definition.denominator_code_id,
          ],
    ]),
    variable: contrast.definition.variable_id,
    variableLabel: variableLabel(contrast.definition.variable_id),
    label: `整体关系 · ${additiveContrastLabel(value.input, contrast)}`,
    log_odds: contrast.log_odds,
  }));
  const decomposition = value.family_decomposition;
  return [
    ...overall,
    ...(decomposition?.contrasts ?? []).map((contrast) => ({
      key: JSON.stringify([
        outcome,
        contrast.estimand,
        decomposition!.conditioning,
        variableIdentity(decomposition!.focal_variable_id),
        contrast.contrast_id,
        contrast.from_code_id,
        contrast.to_code_id,
        contrast.original_delta,
        contrast.unit,
      ]),
      variable: decomposition!.focal_variable_id,
      variableLabel: variableLabel(decomposition!.focal_variable_id),
      label: `${contrast.estimand === "within_family" ? "语系内部" : contrast.estimand === "between_family" ? "语系之间" : "之间 − 内部"} · ${
        contrast.original_delta != null
          ? `增加 ${formatNumber(contrast.original_delta)} ${contrast.unit}`
          : (() => {
              const codes =
                contrast.from_code_id && contrast.to_code_id
                  ? [contrast.from_code_id, contrast.to_code_id]
                  : contrast.contrast_id.split("→");
              return codes.length === 2
                ? `${codeLabel(decomposition!.focal_variable_id, codes[1])} 相对于 ${codeLabel(decomposition!.focal_variable_id, codes[0])}`
                : contrast.contrast_id;
            })()
      }`,
      log_odds: contrast.log_odds,
    })),
  ];
}

type ComparisonRelationship = ReturnType<
  typeof comparisonRelationships
>[number];
type ComparisonRow = {
  definition: ComparisonRelationship;
  estimates: [
    ComparisonRelationship["log_odds"] | undefined,
    ComparisonRelationship["log_odds"] | undefined,
  ];
};

function comparisonRows(old: Result, next: Result) {
  const rows = new Map<string, ComparisonRow>();
  [old, next].forEach((side, index) => {
    for (const definition of comparisonRelationships(side)) {
      const row = rows.get(definition.key);
      if (row) {
        row.estimates[index] = definition.log_odds;
      } else {
        const estimates: ComparisonRow["estimates"] = [undefined, undefined];
        estimates[index] = definition.log_odds;
        rows.set(definition.key, { definition, estimates });
      }
    }
  });
  const paired = [...rows.values()].filter(({ estimates }) =>
    estimates.every(Boolean),
  );
  const separate = [...rows.values()].filter(
    ({ estimates }) => !estimates.every(Boolean),
  );
  return { paired, separate };
}

function Relationships({ rows }: { rows: ComparisonRow[] }) {
  const [variable, setVariable] = useState("");
  const [page, setPage] = useState(0);
  const definitions = rows.map(({ definition }) => definition);
  const variables = [...new Set(definitions.map((item) => item.variable))];
  const filtered = rows.filter(
    ({ definition }) => !variable || definition.variable === variable,
  );
  const pages = Math.ceil(filtered.length / 8);
  const currentPage = Math.min(page, Math.max(0, pages - 1));
  const visible = filtered.slice(currentPage * 8, currentPage * 8 + 8);
  const shared = filtered.filter(({ estimates }) => estimates.every(Boolean));
  const pairedPosteriors = shared.flatMap(({ estimates }) =>
    estimates.filter((estimate) => estimate !== undefined),
  );
  const low = Math.min(0, ...pairedPosteriors.map((estimate) => estimate.q025));
  const high = Math.max(
    0,
    ...pairedPosteriors.map((estimate) => estimate.q975),
  );
  return (
    <section
      className="comparison-relationships"
      aria-label="关键关系与不确定性"
    >
      <div className="comparison-section-head">
        <h3>关键关系与不确定性</h3>
        {variables.length > 1 && (
          <label className="comparison-filter">
            筛选变量
            <select
              value={variable}
              onChange={(event) => {
                setVariable(event.target.value);
                setPage(0);
              }}
            >
              <option value="">全部变量</option>
              {variables.map((id) => (
                <option key={id} value={id}>
                  {definitions.find((item) => item.variable === id)
                    ?.variableLabel || id}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      <p className="comparison-description">
        log-odds · 点为后验中位数，线为 95% 区间，虚线标记 0。
        整体、组内和组间是不同估计对象。每侧保留其原模型条件与区间。
      </p>
      {definitions.length ? (
        <>
          <div
            className="comparison-forest"
            role="table"
            aria-label="两模型关联与不确定性"
          >
            <div
              className="comparison-forest-row comparison-forest-head"
              role="row"
            >
              <span role="columnheader">估计对象 · 原尺度对比</span>
              <span role="columnheader" className="comparison-side-a">
                A · 参照结果
              </span>
              <span role="columnheader" className="comparison-side-b">
                B · 比较结果
              </span>
            </div>
            {visible.map(({ definition: item, estimates }, rowIndex) => (
              <div className="comparison-forest-row" role="row" key={item.key}>
                <span
                  role="rowheader"
                  title={`${item.variableLabel} · ${item.label}`}
                >
                  {visible[rowIndex - 1]?.definition.variable !==
                    item.variable && (
                    <small className="comparison-variable">
                      {item.variableLabel}
                    </small>
                  )}
                  {item.label}
                </span>
                {estimates.map((estimate, index) => (
                  <span
                    role="cell"
                    key={index}
                    className={
                      index ? "comparison-side-b" : "comparison-side-a"
                    }
                  >
                    {estimate ? (
                      <Estimate
                        posterior={estimate}
                        low={
                          estimates.every(Boolean)
                            ? low
                            : Math.min(0, estimate.q025)
                        }
                        high={
                          estimates.every(Boolean)
                            ? high
                            : Math.max(0, estimate.q975)
                        }
                      />
                    ) : (
                      <small>此模型未估计此关系</small>
                    )}
                  </span>
                ))}
              </div>
            ))}
          </div>
          <div className="comparison-axis">
            {shared.length > 0 && (
              <small>
                配对行共用 log-odds 尺度 · {formatNumber(low)} 至{" "}
                {formatNumber(high)}
              </small>
            )}
            {filtered.length > shared.length && (
              <small>只有一侧的关系使用自己的尺度，区间数值见图下。</small>
            )}
          </div>
          {pages > 1 && (
            <nav className="comparison-pages" aria-label="关系分页">
              <button
                disabled={!currentPage}
                onClick={() => setPage(currentPage - 1)}
              >
                上一页
              </button>
              <span>
                {currentPage + 1} / {pages} · {filtered.length} 个估计对象
              </span>
              <button
                disabled={currentPage + 1 >= pages}
                onClick={() => setPage(currentPage + 1)}
              >
                下一页
              </button>
            </nav>
          )}
        </>
      ) : (
        <p>两侧均无已保存的 X 关系区间。</p>
      )}
    </section>
  );
}

function ModelSummary({ result, label }: { result: Result; label: string }) {
  const { outcome, sample, specification: spec } = result.input;
  const family = spec.family_heterogeneity;
  const blocks = [
    "共同截距",
    ...(spec.parameters.phylogeny ? ["谱系 BM"] : []),
    ...(spec.parameters.spatial ? ["社会空间"] : []),
    ...(family?.intercept_prior ? ["语系截距"] : []),
    ...(family?.coefficient
      ? [spec.family_decomposition ? "语系组内变系数" : "语系变系数"]
      : []),
    ...(spec.family_decomposition ? ["语系之间／内部的关联"] : []),
  ];
  return (
    <div>
      <strong>
        {label} · {outcome.name}（{outcome.event.label ?? outcome.event.code_id}{" "}
        相对于 {outcome.complement.label ?? outcome.complement.code_id}）
      </strong>
      <small className="comparison-sample">
        {sample.languages} 种语言 · {sample.contributions} 条
        {sample.denominator === "unique_frozen_languages_within_scope"
          ? "语言"
          : "社会"}
        贡献 · 权重和 {formatNumber(sample.weight_sum)}
      </small>
      <small className="comparison-sample">{blocks.join(" · ")}</small>
      <small className="comparison-sample">
        {spec.terms.length
          ? `X · ${spec.terms
              .map(
                (term) =>
                  result.input.measurements.find(
                    ({ variable_id }) => variable_id === term.variable_id,
                  )?.name ||
                  term.label ||
                  term.variable_id,
              )
              .join("、")}`
          : "无社会 X"}
      </small>
    </div>
  );
}
const fields: Record<string, string> = {
  terms: "X 表示与先验",
  intercept_prior: "共同截距先验",
  parameters: "谱系与空间",
  family_heterogeneity: "语系效应",
  family_decomposition: "语系组间—组内分解与组间先验",
  resolved_terms: "实际 X 记录",
};

function settingRecord(item: unknown): Record<string, unknown> {
  return item && typeof item === "object" && !Array.isArray(item)
    ? (item as Record<string, unknown>)
    : {};
}

function changedComponents(value: Comparison) {
  const changes: string[] = [];
  if (outcomeIdentity(value.old) !== outcomeIdentity(value.new)) {
    changes.push("Y 事件定义或观察单位改变");
  }
  const names = new Map(
    [value.old, value.new].flatMap(({ input }) =>
      input.measurements.map(
        ({ variable_id, name }) => [variable_id, name] as const,
      ),
    ),
  );
  const termSets = [value.old, value.new].map(
    ({ input }) =>
      new Set(input.specification.terms.map(({ variable_id }) => variable_id)),
  );
  const removed = [...termSets[0]].filter((id) => !termSets[1].has(id));
  const added = [...termSets[1]].filter((id) => !termSets[0].has(id));
  for (const [verb, ids] of [
    ["增加 X", added],
    ["移除 X", removed],
  ] as const) {
    if (ids.length)
      changes.push(
        `${verb} ${ids.map((id) => names.get(id) || id).join("、")}`,
      );
  }
  for (const { field, old, new: next } of value.differences) {
    if (field === "parameters") {
      for (const [key, name] of [
        ["phylogeny", "谱系 BM"],
        ["spatial", "社会空间"],
      ]) {
        const a = settingRecord(old)[key],
          b = settingRecord(next)[key];
        if (JSON.stringify(a) === JSON.stringify(b)) continue;
        changes.push(
          `${name}${a == null ? "启用" : b == null ? "移除" : "设置改变"}`,
        );
      }
    } else if (
      field === "family_heterogeneity" ||
      field === "family_decomposition"
    ) {
      changes.push(
        `${fields[field]}${old == null ? "启用" : next == null ? "移除" : "设置改变"}`,
      );
    } else {
      changes.push(`${fields[field] ?? field}有变化`);
    }
  }
  return changes;
}

function SettingValue({ field, value }: { field: string; value: unknown }) {
  const current = settingRecord(value);
  if (value == null) return <span>未启用</span>;
  if (field === "parameters") {
    const phylogeny = settingRecord(current.phylogeny);
    return (
      <ScientificFields
        rows={[
          ["谱系", current.phylogeny],
          ["谱系标准差超越概率", phylogeny.probability],
          ["空间", current.spatial],
        ]}
      />
    );
  }
  if (field === "intercept_prior")
    return (
      <ScientificFields
        rows={[
          ["中心", current.center],
          ["标准差", current.sd],
        ]}
      />
    );
  if (field === "family_heterogeneity") {
    const coefficient = settingRecord(current.coefficient);
    return (
      <ScientificFields
        rows={[
          ["语系截距先验", current.intercept_prior],
          [
            "语系截距标准差超越概率",
            settingRecord(current.intercept_prior).probability,
          ],
          ["语系变系数变量", coefficient.focal_variable_id],
          ["语系变系数先验", coefficient.prior],
          [
            "语系变系数标准差超越概率",
            settingRecord(coefficient.prior).probability,
          ],
        ]}
      />
    );
  }
  if (field === "family_decomposition")
    return (
      <ScientificFields
        rows={[
          ["关注变量", current.focal_variable_id],
          ["组间先验", current.between_prior],
          ["组间先验中心", settingRecord(current.between_prior).center],
        ]}
      />
    );
  if ((field === "terms" || field === "resolved_terms") && Array.isArray(value))
    return value.length ? (
      <>
        {value.map((item, index) => {
          const term = settingRecord(item);
          return (
            <ScientificFields
              key={index}
              rows={[
                ["变量", term.label ?? term.variable_id],
                ["表示", term.kind],
                ["单位", term.unit],
                ["原尺度", term.resolved_scale ?? term.scale],
                [
                  "尺度设定",
                  settingRecord(term.scale).kind === "language_weighted_sd"
                    ? "语言加权标准差"
                    : undefined,
                ],
                ["类别", term.levels],
                ["类别顺序", term.ordered_code_ids],
                ["先验", term.prior],
                ["先验中心", settingRecord(term.prior).center],
              ]}
            />
          );
        })}
      </>
    ) : (
      "无 X"
    );
  return <ScientificValue value={value} />;
}

function PredictionComparison({
  value,
  looErrors,
}: {
  value: Comparison;
  looErrors?: [string | null | undefined, string | null | undefined];
}) {
  const scores = [value.old, value.new].map((side) =>
    side.loo?.status === "complete" ? side.loo.result : null,
  );
  const unreliable = scores.flatMap((score, index) =>
    score?.reliable === false ? [index ? "B" : "A"] : [],
  );
  return (
    <section className="comparison-prediction" aria-label="按语言留一预测表现">
      <h3>按语言留一预测表现</h3>
      {!value.comparable ? (
        value.reasons.length > 0 ? (
          <details className="comparison-evaluation-status">
            <summary>无可比的配对预测分数 · 查看评估条件</summary>
            <ul>
              {value.reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          </details>
        ) : (
          <p role="status">无可比的配对预测分数。</p>
        )
      ) : value.elpd_new_minus_old != null ? (
        <dl
          className="comparison-delta"
          aria-label="预测分数差、不确定性与可靠性"
        >
          <div>
            <dt>预测总分差（B − A，ΔELPD）</dt>
            <dd>{formatNumber(value.elpd_new_minus_old)}</dd>
          </div>
          <div>
            <dt>配对标准误（SE）</dt>
            <dd>
              {value.paired_se == null
                ? "不可用"
                : formatNumber(value.paired_se)}
            </dd>
          </div>
          <div>
            <dt>PSIS 近似诊断</dt>
            <dd>
              {unreliable.length
                ? `${unreliable.join("、")} 需检查`
                : scores.every((score) => score?.reliable)
                  ? "A、B 无高或非有限 Pareto k"
                  : "诊断未提供"}
            </dd>
          </div>
        </dl>
      ) : (
        <p role="status">尚无两模型的配对预测分数差。</p>
      )}
      {unreliable.length > 0 && (
        <p role="status" className="comparison-warning">
          {unreliable.join("、")} 的 Pareto k 诊断提示 PSIS 近似可能不可靠。
        </p>
      )}
      <div className="comparison-pair">
        {scores.map((loo, i) => (
          <div key={i}>
            <strong>{i ? "B" : "A"}</strong>
            {loo ? (
              <>
                <span> · 预测总分（ELPD） {formatNumber(loo.elpd_loo)}</span>
                <small className="comparison-sample">
                  Pareto k：{loo.bad_pareto_k_count} 种语言超阈值，
                  {loo.nonfinite_pareto_k_count} 种非有限（阈值{" "}
                  {formatNumber(loo.pareto_k_threshold)}）
                </small>
                <details>
                  <summary>原分数与诊断数值</summary>
                  <dl>
                    <dt>LOOIC</dt>
                    <dd>{formatNumber(loo.looic)}</dd>
                    <dt>p_LOO · 有效预测复杂度</dt>
                    <dd>{formatNumber(loo.p_loo)}</dd>
                    <dt>语言数</dt>
                    <dd>{loo.observations}</dd>
                  </dl>
                </details>
              </>
            ) : (
              <p>
                {looErrors?.[i]
                  ? `PSIS-LOO 不可用：${looErrors[i]}`
                  : "PSIS-LOO 未保存"}
              </p>
            )}
          </div>
        ))}
      </div>
      {value.comparable && value.pointwise.length > 0 && (
        <details>
          <summary>逐语言差异与 Pareto k</summary>
          <div className="comparison-table">
            <table>
              <thead>
                <tr>
                  <th>语言</th>
                  <th>ΔELPD · B − A</th>
                  <th>k · A</th>
                  <th>k · B</th>
                </tr>
              </thead>
              <tbody>
                {value.pointwise.map((p) => (
                  <tr key={p.language_object_key}>
                    <th>{p.language_object_key}</th>
                    <td>{formatNumber(p.elpd_new_minus_old)}</td>
                    <td>
                      {p.old_pareto_k === null
                        ? "非有限"
                        : formatNumber(p.old_pareto_k)}
                    </td>
                    <td>
                      {p.new_pareto_k === null
                        ? "非有限"
                        : formatNumber(p.new_pareto_k)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
      <details>
        <summary>评估任务与解释限制</summary>
        <p>PSIS-LOO 每次留出一种语言。{value.score_semantics ? `此处合计 ${value.score_semantics.observations} 种语言的预测评分差。` : "逐语言的预测评分差相加得到总分差。"}</p>
        <p>配对标准误（SE）衡量按同一语言配对后，预测分数差的抽样不确定性。</p>
        <ul>
          {value.limitations.map((text) => (
            <li key={text}>{text}</li>
          ))}
        </ul>
      </details>
    </section>
  );
}

export function ModelComparisonValue({
  value,
  looErrors,
}: Parameters<typeof PredictionComparison>[0]) {
  const changes = changedComponents(value);
  const { paired, separate } = comparisonRows(value.old, value.new);
  const sameSample =
    value.comparable || value.old.input.input_id === value.new.input.input_id;
  return (
    <div className="model-comparison comparison-readout">
      <section className="comparison-overview" aria-label="模型改动与对照条件">
        <h3>模型改动与对照条件</h3>
        <dl className="comparison-conditions">
          <div>
            <dt>A 到 B 的改动</dt>
            <dd>
              {changes.length ? changes.join(" · ") : "保存的模型设置一致"}
            </dd>
          </div>
          <div>
            <dt>冻结样本</dt>
            <dd>
              {sameSample
                ? "两侧使用相同的冻结样本"
                : "同样本条件未确认，见下方评估条件"}
            </dd>
          </div>
          <div>
            <dt>估计对象</dt>
            <dd>
              {paired.length > 0 && `${paired.length} 项关系的对比定义相同`}
              {paired.length > 0 && separate.length > 0 && " · "}
              {!paired.length && separate.length > 0 && "无相同对比定义 · "}
              {separate.length > 0 && `${separate.length} 项仅一侧估计`}
              {!paired.length && !separate.length && "两侧均无已保存的 X 对比"}
            </dd>
          </div>
        </dl>
        <div className="comparison-pair">
          <ModelSummary result={value.old} label="A" />
          <ModelSummary result={value.new} label="B" />
        </div>
        {value.differences.length > 0 && (
          <details className="comparison-methods">
            <summary>查看有变化的保存设置</summary>
            <div className="comparison-table">
              <table>
                <thead>
                  <tr>
                    <th>保存设置</th>
                    <th>A</th>
                    <th>B</th>
                  </tr>
                </thead>
                <tbody>
                  {value.differences.map((d) => (
                    <tr key={d.field}>
                      <th>{fields[d.field] ?? d.field}</th>
                      <td>
                        <SettingValue field={d.field} value={d.old} />
                      </td>
                      <td>
                        <SettingValue field={d.field} value={d.new} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        )}
      </section>
      <Relationships
        key={JSON.stringify([
          value.old.input.input_id,
          value.old.result_id,
          value.new.input.input_id,
          value.new.result_id,
        ])}
        rows={[...paired, ...separate]}
      />
      <PredictionComparison value={value} looErrors={looErrors} />
    </div>
  );
}

export function ModelComparison({
  study,
  jobs,
  refresh,
  analysisPlans = [],
  onDiscussionReference,
}: {
  study: Study;
  onDiscussionReference?: (reference: ResearchObjectReference | null) => void;
  jobs: RelationshipJob[];
  refresh: () => Promise<void>;
  analysisPlans?: components["schemas"]["RelationshipPlanOut"][];
}) {
  const [left, setLeft] = useState("");
  const [right, setRight] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [pollError, setPollError] = useState("");
  const [pollAttempt, setPollAttempt] = useState(0);
  const [planA, setPlanA] = useState("");
  const [planB, setPlanB] = useState("");
  const [preparation, setPreparation] =
    useState<components["schemas"]["PreparationOut"]>();
  const children = jobs.filter(
    (j) =>
      preparation?.comparison_input_job_ids?.includes(j.id) ||
      preparation?.comparison_input_job_ids?.includes(j.input_job_id ?? ""),
  );
  const active =
    !!preparation &&
    !preparation.analysis_stopped &&
    !preparation.analysis_error &&
    !["failed", "stopped", "interrupted"].includes(preparation.status) &&
    (preparation.status !== "ready" ||
      (preparation.comparison_input_job_ids ?? []).some(
        (id) => !children.some((job) => job.id === id),
      ) ||
      children.some(
        (j) => j.kind === "input" && j.status === "ready" && !j.run_job_id,
      ) ||
      children.some(
        (j) =>
          j.kind === "input" &&
          j.run_job_id &&
          !children.some((run) => run.id === j.run_job_id),
      ) ||
      children.some((j) => ["queued", "running"].includes(j.status)));
  useEffect(() => {
    if (!preparation || !active || pollError) return;
    let cancelled = false;
    const timer = setTimeout(async () => {
      try {
        const latest = await request<components["schemas"]["PreparationOut"]>(
          `/researches/${study.server.id}/preparations/${preparation.id}`,
        );
        if (cancelled) return;
        await refresh();
        if (!cancelled)
          setPreparation((current) =>
            current?.id === preparation.id &&
            !current.analysis_stopped &&
            current.status !== "stopped"
              ? latest
              : current,
          );
      } catch (error) {
        if (!cancelled) setPollError((error as Error).message);
      }
    }, 1500);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [preparation, active, pollError, pollAttempt]);
  const available = jobs.flatMap((job) => {
    const reference = publishedFitReference(job);
    return reference ? [{ job, reference }] : [];
  });
  const a = available.find(({ job }) => job.id === left);
  const b = available.find(({ job }) => job.id === right);
  const pair =
    a && b && left !== right ? { left: a.reference, right: b.reference } : null;
  const identity = pair ? JSON.stringify([study.server.id, pair]) : null;
  const looInProgress = (job?: RelationshipJob) =>
    job?.status === "running" && job.postprocessing_stage === "loo";
  const read = useRelationshipRead(
    identity,
    (signal) => relationshipApi.compare(study.server.id, pair!, signal),
    JSON.stringify([looInProgress(a?.job), looInProgress(b?.job)]),
  );
  const discussionReference: ResearchObjectReference | null = pair
    ? { kind: "comparison", ...pair }
    : null;
  const discussionIdentity = JSON.stringify(discussionReference);
  useEffect(() => {
    onDiscussionReference?.(discussionReference);
    return () => onDiscussionReference?.(null);
  }, [discussionIdentity, onDiscussionReference]);
  const plans = [planA, planB].map((id) =>
    study.server.plans.find((plan) => plan.id === id),
  );
  async function start() {
    if (!plans[0] || !plans[1] || busy) return;
    setBusy(true);
    setMessage("");
    setPollError("");
    try {
      const result = await workspaceApi.startCommonSample(study.server.id, {
        operation_id: operationId(),
        plans: [
          { plan_id: plans[0].id, expected_version: plans[0].version },
          { plan_id: plans[1].id, expected_version: plans[1].version },
        ],
      });
      setPreparation(result.preparation);
      setMessage("共同样本任务已提交，原结果保留。");
      await Promise.all([study.refresh(), refresh()]);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="model-comparison">
      <div className="comparison-pair">
        {[
          { value: left, set: setLeft, label: "A · 参照结果" },
          { value: right, set: setRight, label: "B · 比较结果" },
        ].map(({ value, set, label }) => (
          <label key={label}>
            {label}
            <select
              value={value}
              onChange={(e) => {
                set(e.target.value);
                setMessage("");
              }}
            >
              <option value="">选择一个已保存结果</option>
              {available.map(({ job }, index) => (
                <option key={job.id} value={job.id}>
                  {analysisPlans.find((p) => p.id === job.plan_id)
                    ?.workspace_plan?.title ??
                    study.server.plans.find(
                      (p) => p.analysis_plan_id === job.plan_id,
                    )?.title ??
                    "分析结果"}{" "}
                  · 第 {index + 1} 次结果{" "}
                  {job.updated_at
                    ? new Date(job.updated_at).toLocaleString("zh-CN", {
                        month: "2-digit",
                        day: "2-digit",
                        hour: "2-digit",
                        minute: "2-digit",
                      })
                    : ""}
                </option>
              ))}
            </select>
          </label>
        ))}
      </div>
      {discussionReference && (
        <ResearchElement
          researchId={study.server.id}
          reference={discussionReference}
          label="所选两个模型比较"
        />
      )}
      {left && left === right && <p role="status">请选择两个不同结果。</p>}
      {read.pending && <p role="status">读取所选两个原结果…</p>}
      {read.error && (
        <p role="alert">
          {read.error}
          <button onClick={read.retry}>重试读取</button>
        </p>
      )}
      {read.value && (
        <ModelComparisonValue
          value={read.value.value}
          looErrors={[a?.job.loo_error, b?.job.loo_error]}
        />
      )}
      <details>
        <summary>在共同样本上拟合两个当前方案</summary>
        <div className="comparison-pair">
          {[
            { value: planA, set: setPlanA, label: "方案 A" },
            { value: planB, set: setPlanB, label: "方案 B" },
          ].map(({ value, set, label }) => (
            <label key={label}>
              {label}
              <select
                aria-label={label}
                value={value}
                disabled={busy || active}
                onChange={(e) => set(e.target.value)}
              >
                <option value="">选择当前保存的方案</option>
                {study.server.plans.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.title}
                  </option>
                ))}
              </select>
            </label>
          ))}
        </div>
        <button
          disabled={
            busy ||
            active ||
            !plans[0] ||
            !plans[1] ||
            plans[0].id === plans[1].id
          }
          onClick={() => void start()}
        >
          在共同样本上拟合这两个方案
        </button>
        {preparation && (
          <div role="status">
            {preparation.analysis_stopped
              ? "已停止共同任务"
              : preparation.analysis_error ||
                preparation.error ||
                (active ? "共同样本分析进行中" : "共同样本分析已结束")}
            {children
              .filter((job) => job.kind === "run" || !job.run_job_id)
              .map((job) => (
                <p key={job.id}>
                  {job.kind === "input" ? "准备模型输入" : "模型拟合"} ·{" "}
                  {job.status}
                  {job.error && `：${job.error}`}
                </p>
              ))}
            {active && (
              <button
                onClick={async () => {
                  try {
                    setPreparation(
                      await request<components["schemas"]["PreparationOut"]>(
                        `/researches/${study.server.id}/preparations/${preparation.id}/stop`,
                        {
                          method: "POST",
                          body: JSON.stringify({
                            operation_id: operationId(),
                            expected_generation: preparation.generation,
                          }),
                        },
                      ),
                    );
                    await refresh();
                  } catch (error) {
                    setMessage((error as Error).message);
                  }
                }}
              >
                停止共同任务
              </button>
            )}
          </div>
        )}
      </details>
      {pollError && (
        <p role="alert">
          读取共同任务进度失败：{pollError}
          <button
            onClick={() => {
              setPollError("");
              setPollAttempt((v) => v + 1);
            }}
          >
            重试读取进度
          </button>
        </p>
      )}
      {message && <p role="status">{message}</p>}
    </div>
  );
}
