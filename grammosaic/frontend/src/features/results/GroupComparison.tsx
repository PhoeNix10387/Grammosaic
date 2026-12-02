import { request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import { formatNumber } from "../../shared/formatNumber";
import { useRelationshipRead } from "../analysis/useRelationships";
import "./group-comparison.css";

type ResultReference = components["schemas"]["ResultDiscussion"];
type LooDiagnostic = components["schemas"]["ComparisonLOO"];
type PairedComparison = components["schemas"]["PairedComparisonReading"];
type Group = components["schemas"]["CommonSampleReading"];

const branchStatus = {
  ready: "原结果已保存",
  pending: "等待原结果",
  failed: "执行失败",
  stopped: "已停止",
  interrupted: "已中断",
  stale: "结果已失效",
};

function finite(value: number | null): value is number {
  return value !== null && Number.isFinite(value);
}

function estimate(comparison: PairedComparison | null | undefined) {
  if (!comparison?.comparable || !finite(comparison.elpd_new_minus_old))
    return null;
  const delta = comparison.elpd_new_minus_old;
  const se = comparison.paired_se;
  return { delta, se: finite(se) && se >= 0 ? se : null };
}

function Diagnostic({ value }: { value?: LooDiagnostic | null }) {
  if (!value) return null;
  const counts = [
    value.bad_pareto_k_count == null
      ? null
      : `${value.bad_pareto_k_count} 种语言超阈值`,
    value.nonfinite_pareto_k_count == null
      ? null
      : `${value.nonfinite_pareto_k_count} 种语言的 k 非有限`,
  ].filter(Boolean);
  const detail =
    value.reliable === false
      ? "PSIS 近似需谨慎解读"
      : value.reliable === true
        ? "Pareto k 未提示异常"
        : value.status === "uncomputed"
          ? "留一预测评分未保存"
          : "PSIS 近似诊断未提供";
  return (
    <small
      className={
        value.reliable === false ? "group-comparison-warning" : undefined
      }
    >
      {detail}
      {counts.length > 0 && `（Pareto k：${counts.join("，")}）`}
    </small>
  );
}

function Estimate({
  delta,
  se,
  extent,
}: {
  delta: number;
  se: number | null;
  extent: number;
}) {
  const position = (number: number) => 50 + (number / extent) * 45;
  return (
    <>
      <div className="group-comparison-track" aria-hidden="true">
        {se !== null && (
          <span
            className="group-comparison-interval"
            style={{
              left: `${position(delta - se)}%`,
              width: `${position(delta + se) - position(delta - se)}%`,
            }}
          />
        )}
        <span
          className="group-comparison-point"
          style={{ left: `${position(delta)}%` }}
        />
      </div>
      <small className="group-comparison-numbers">
        ΔELPD {delta > 0 ? "+" : ""}
        {formatNumber(delta)} · 配对 SE{" "}
        {se === null ? "未提供" : formatNumber(se)}
      </small>
    </>
  );
}

function GroupChart({
  group,
  onOpenResult,
}: {
  group: Group;
  onOpenResult: (reference: ResultReference) => void;
}) {
  const baseline = group.branches.find(({ role }) => role === "baseline");
  const baselineResult = baseline?.result;
  const candidates = group.branches.filter(
    ({ role }) => role === "alternative",
  );
  const rows = candidates.map((branch) => ({
    branch,
    value: branch.status === "ready" ? estimate(branch.comparison) : null,
  }));
  const plotted = rows.flatMap(({ value }) => (value ? [value] : []));
  const extent = plotted.length
    ? Math.max(
        ...plotted.map(({ delta, se }) => Math.abs(delta) + (se ?? 0)),
      ) || 1
    : 1;
  const limits = [
    ...new Set(
      candidates.flatMap(({ comparison }) => comparison?.limitations ?? []),
    ),
  ];
  const count = [
    group.languages == null ? null : `${group.languages} 种语言`,
    group.contributions == null ? null : `${group.contributions} 条贡献`,
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <>
      <p className="group-comparison-caption">
        {count && <strong>{count}。 </strong>}
        每次留出一种语言，在相同样本上比较各候选方案与共享基线的预测分数。
        图上每个点表示候选减基线（ΔELPD），正值表示该候选的留一预测分数更高。
        虚线表示与基线同分，线段表示点估计两侧各一个配对标准误（SE）。
      </p>
      {baseline && (
        <div className="group-comparison-baseline">
          <div>
            <strong>{baseline.label.startsWith("基线：") ? baseline.label : `共享基线 · ${baseline.label}`}</strong>
            <small>
              {baseline.status === "pending" && baseline.result ? "正在准备评分" : branchStatus[baseline.status]}
              {baseline.reason && ` · ${baseline.reason}`}
            </small>
            <Diagnostic value={baseline.loo} />
          </div>
          {baselineResult && (
            <button
              type="button"
              aria-label={`打开原结果：${baseline.label}`}
              onClick={() => onOpenResult(baselineResult)}
            >
              打开原结果
            </button>
          )}
        </div>
      )}
      {plotted.length > 0 && (
        <div className="group-comparison-axis" aria-hidden="true">
          <div className="group-comparison-axis-labels">
            <span>{formatNumber(-extent)}</span>
            <span>0</span>
            <span>{formatNumber(extent)}</span>
          </div>
        </div>
      )}
      <ul
        className="group-comparison-rows"
        aria-label="候选方案相对共享基线的预测分数"
      >
        {rows.map(({ branch, value }) => {
          const { result, comparison } = branch;
          return (
            <li key={branch.plan_id} className="group-comparison-row">
              <strong>{branch.label}</strong>
              <div className="group-comparison-estimate">
                {value ? (
                  <Estimate {...value} extent={extent} />
                ) : (
                  <small>
                    {branch.status !== "ready"
                      ? (branch.status === "pending" && result ? "正在准备评分" : branchStatus[branch.status])
                      : baseline?.status === "pending"
                        ? "原结果已保存"
                        : "无可比的配对预测分数"}
                    {branch.reason && ` · ${branch.reason}`}
                  </small>
                )}
                {comparison && !value && comparison.reasons.length > 0 && (
                  <ul className="group-comparison-reasons">
                    {comparison.reasons.map((reason) => (
                      <li key={reason}>{reason}</li>
                    ))}
                  </ul>
                )}
                <Diagnostic value={branch.loo} />
              </div>
              {result && (
                <button
                  type="button"
                  aria-label={`打开原结果：${branch.label}`}
                  onClick={() => onOpenResult(result)}
                >
                  打开原结果
                </button>
              )}
            </li>
          );
        })}
      </ul>
      {limits.length > 0 && (
        <details className="group-comparison-limitations">
          <summary>评估条件与解释限制</summary>
          <ul>
            {limits.map((limit) => (
              <li key={limit}>{limit}</li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}

export function GroupComparison({
  researchId,
  comparisonId,
  readVersion,
  deliveryLabel,
  onOpenDiscussion,
  onOpenResult,
}: {
  researchId: string;
  comparisonId: string;
  readVersion?: string;
  deliveryLabel?: string;
  onOpenDiscussion?: () => void;
  onOpenResult: (reference: ResultReference) => void;
}) {
  const path = `/researches/${encodeURIComponent(researchId)}/common-sample/${encodeURIComponent(comparisonId)}`;
  const { value, pending, error, retry } = useRelationshipRead(
    path,
    (signal) => request<Group>(path, { signal }),
    readVersion,
  );
  return (
    <section className="group-comparison" aria-label="共同样本模型比较">
      <header className="group-comparison-header">
        <h2>共同样本模型比较</h2>
        {deliveryLabel && <small>{deliveryLabel}</small>}
        {onOpenDiscussion && <button className="text-button" onClick={onOpenDiscussion}>打开对应讨论</button>}
      </header>
      {pending && !value && <p role="status">正在读取共同样本比较…</p>}
      {error && (
        <p role="alert">
          读取共同样本比较失败：{error}{" "}
          <button type="button" onClick={retry}>
            重试读取
          </button>
        </p>
      )}
      {value && <GroupChart group={value} onOpenResult={onOpenResult} />}
    </section>
  );
}
