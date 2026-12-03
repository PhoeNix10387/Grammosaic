import { useEffect, useRef, type ReactNode } from "react";
import { request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import { formatNumber } from "../../shared/formatNumber";
import { useRelationshipRead } from "../analysis/useRelationships";
import "./group-comparison.css";

type ResultReference = components["schemas"]["ResultDiscussion"];
type LooDiagnostic = components["schemas"]["ComparisonLOO"];
type PairedComparison = components["schemas"]["PairedComparisonReading"];
type Group = components["schemas"]["CommonSampleReading"];

type Branch = Group["branches"][number];
type OpenResult = (reference: ResultReference, row: Pick<Branch, "plan_id" | "label">) => void;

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

function scoreLabel(delta: number) {
  return `${delta > 0 ? "+" : ""}${formatNumber(delta)}`;
}

function scorePosition(value: number, extent: number) {
  return 50 + (value / extent) * 45;
}

function ScoreTrack({
  value,
  extent,
}: {
  value: ReturnType<typeof estimate>;
  extent: number;
}) {
  const position = (n: number) => scorePosition(n, extent);
  return (
    <span className="group-comparison-track" aria-hidden="true">
      {value?.se != null && (
        <span
          className="group-comparison-interval"
          style={{
            left: `${position(value.delta - value.se)}%`,
            width: `${position(value.delta + value.se) - position(value.delta - value.se)}%`,
          }}
        />
      )}
      {value && (
        <span
          className="group-comparison-point"
          style={{ left: `${position(value.delta)}%` }}
        />
      )}
    </span>
  );
}

function resultStatus(branch: Branch) {
  return branch.status === "pending" && branch.result
    ? "正在准备评分"
    : branchStatus[branch.status];
}

function ResultRow({
  branch,
  onOpenResult,
  children,
  className,
  description,
}: {
  branch: Branch;
  onOpenResult: OpenResult;
  children: ReactNode;
  className: string;
  description?: string;
}) {
  const { result, plan_id, label } = branch;
  if (!result) return <div className={className}>{children}</div>;
  return (
    <button
      type="button"
      className={className}
      data-comparison-plan={plan_id}
      aria-label={`打开原结果：${label}`}
      aria-description={description}
      onClick={() => onOpenResult(result, { plan_id, label })}
    >
      {children}
      <span className="group-comparison-arrow" aria-hidden="true">
        ↗
      </span>
    </button>
  );
}

function GroupChart({
  group,
  onOpenResult,
  restorePlanId,
}: {
  group: Group;
  onOpenResult: OpenResult;
  restorePlanId?: string;
}) {
  const chart = useRef<HTMLDivElement>(null);
  const restoredPlanId = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (!restorePlanId || restoredPlanId.current === restorePlanId) return;
    const row = Array.from(
      chart.current?.querySelectorAll<HTMLButtonElement>(
        "[data-comparison-plan]",
      ) ?? [],
    ).find((button) => button.dataset.comparisonPlan === restorePlanId);
    if (!row) return;
    restoredPlanId.current = restorePlanId;
    if (
      document.activeElement !== document.body &&
      document.activeElement !== row
    )
      return;
    row.focus({ preventScroll: true });
    row.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [group, restorePlanId]);

  const baseline = group.branches.find(({ role }) => role === "baseline");
  const candidates = group.branches.filter(
    ({ role }) => role === "alternative",
  );
  const rows = candidates.map((branch) => ({
    branch,
    value: branch.status === "ready" ? estimate(branch.comparison) : null,
  }));
  const plotted = rows.flatMap(({ value }) => (value ? [value] : []));
  const gains = plotted.filter(({ delta }) => delta > 0);
  const extent = plotted.length
    ? Math.ceil(
        Math.max(
          ...plotted.map(({ delta, se }) => Math.abs(delta) + (se ?? 0)),
        ),
      ) || 1
    : 1;
  const limits = [
    ...new Set(
      candidates.flatMap(({ comparison }) => comparison?.limitations ?? []),
    ),
  ];
  return (
    <div ref={chart}>
      <p className="group-comparison-intro">
        {plotted.length
          ? `在同一批语言上取得预测评分的 ${plotted.length} 项方案中，${gains.length ? `${gains.length} 项得分高于共享基线` : "没有一项得分高于共享基线"}。`
          : "在同一批语言上，比较各候选方案和共享基线的预测表现。"}
        {gains.length > 0 && gains.every(({ delta, se }) => se !== null && delta <= se) &&
          "这些方案的领先幅度均未超过各自的估计误差（一个标准误）。"}
      </p>
      <div className="group-comparison-scope">
        {group.languages != null && <span><b>{group.languages}</b> 种语言</span>}
        {group.contributions != null && <span><b>{group.contributions}</b> 条语言与社会的配对记录</span>}
      </div>
      {plotted.length > 0 && (
        <div
          className="group-comparison-grid group-comparison-axis"
          aria-hidden="true"
        >
          <span>候选方案</span>
          <span className="group-comparison-directions">
            <span>← 基线预测较好</span>
            <span>候选方案较好 →</span>
          </span>
          <span className="group-comparison-score">预测总分差</span>
        </div>
      )}
      {rows.length === 0 && (
        <p className="group-comparison-note">暂无候选方案。</p>
      )}
      <ul
        className="group-comparison-rows"
        aria-label="候选方案相对共享基线的预测分数"
      >
        {rows.map(({ branch, value }) => {
          const { comparison } = branch;
          const status =
            branch.status !== "ready"
              ? resultStatus(branch)
              : baseline?.status === "pending"
                ? "原结果已保存，等待基线评分"
                : "无可比的配对预测分数";
          const unreliable = value && branch.loo?.reliable === false;
          const description = value
            ? [
                `预测总分差 ${scoreLabel(value.delta)}`,
                value.se === null && "未提供估计误差",
                unreliable && "个别语言的预测评分可能不稳定",
              ]
                .filter(Boolean)
                .join("，")
            : [status, branch.reason, ...(comparison?.reasons ?? [])]
                .filter(Boolean)
                .join("，");
          return (
            <li key={branch.plan_id}>
              <ResultRow
                branch={branch}
                onOpenResult={onOpenResult}
                className="group-comparison-grid group-comparison-row"
                description={description}
              >
                <span className="group-comparison-name">
                  <strong>{branch.label}</strong>
                  {unreliable && (
                    <small className="group-comparison-warning">
                      个别语言的预测评分可能不稳定
                    </small>
                  )}
                  {!value && (
                    <span className="group-comparison-status">
                      <small>
                        {status}
                        {branch.reason && ` · ${branch.reason}`}
                      </small>
                      {comparison?.reasons.map((reason) => (
                        <small key={reason}>{reason}</small>
                      ))}
                    </span>
                  )}
                </span>
                {plotted.length > 0 && (
                  <ScoreTrack value={value} extent={extent} />
                )}
                {value && (
                  <span className="group-comparison-score">
                    <span className="group-comparison-number">
                      {scoreLabel(value.delta)}
                    </span>
                    {value.se === null && <small>未提供估计误差</small>}
                  </span>
                )}
              </ResultRow>
            </li>
          );
        })}
      </ul>
      {plotted.length > 0 && (
        <>
          <div
            className="group-comparison-grid group-comparison-tick-row"
            aria-hidden="true"
          >
            <div className="group-comparison-ticks">
              {[-extent, 0, extent].map((tick) => (
                <span
                  key={tick}
                  style={{ left: `${scorePosition(tick, extent)}%` }}
                >
                  {scoreLabel(tick)}
                </span>
              ))}
            </div>
          </div>
          <p className="group-comparison-note">
            每次留出一种语言检验预测。横线为分数差两侧各一个配对标准误，零线表示与基线同分。比较时也需考虑评分的可靠性。
          </p>
        </>
      )}
      {baseline && (
        <ResultRow
          branch={baseline}
          onOpenResult={onOpenResult}
          className="group-comparison-baseline"
          description={[
            group.baseline_description,
            resultStatus(baseline),
            baseline.reason,
            baseline.loo?.reliable === false &&
              "基线对个别语言的预测评分可能不稳定，所有比较都受影响。",
          ]
            .filter(Boolean)
            .join("，")}
        >
          <span>
            <strong>
              共享基线 · {group.baseline_description ?? baseline.label}
            </strong>
            <small>
              {resultStatus(baseline)}
              {baseline.reason && ` · ${baseline.reason}`}
            </small>
            {baseline.loo?.reliable === false && (
              <small className="group-comparison-warning">
                基线对个别语言的预测评分可能不稳定，所有比较都受影响。
              </small>
            )}
          </span>
        </ResultRow>
      )}
      {group.branches.some((branch) => branch.loo || branch.comparison) && (
        <details className="group-comparison-limitations">
          <summary>评分方法与诊断</summary>
          <p>
            每种语言各留出一次，将候选方案与基线的预测评分差相加。点表示总分差（ΔELPD），线段表示两侧各一个配对标准误（SE）。
          </p>
          <ul>
            {group.branches.map((branch) => {
              const score =
                branch.status === "ready" ? estimate(branch.comparison) : null;
              return (
                <li key={branch.plan_id}>
                  {branch.label}
                  {score &&
                    ` · ΔELPD ${formatNumber(score.delta)} · 配对 SE ${score.se === null ? "未提供" : formatNumber(score.se)}`}
                  <Diagnostic value={branch.loo} />
                </li>
              );
            })}
            {limits.map((limit) => (
              <li key={limit}>{limit}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

export function GroupComparison({
  researchId,
  comparisonId,
  readVersion,
  deliveryLabel,
  restorePlanId,
  onOpenDiscussion,
  onOpenResult,
}: {
  researchId: string;
  comparisonId: string;
  readVersion?: string;
  deliveryLabel?: string;
  restorePlanId?: string;
  onOpenDiscussion?: () => void;
  onOpenResult: OpenResult;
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
        <strong>分析结果</strong>
        <span aria-hidden="true">／</span>
        <span>共同样本比较</span>
        {deliveryLabel && <small>{deliveryLabel}</small>}
        {onOpenDiscussion && (
          <button
            type="button"
            className="text-button"
            onClick={onOpenDiscussion}
          >
            打开对应讨论
          </button>
        )}
      </header>
      <h2>{value?.outcome_name?.trim() || "哪些方案能更好地预测语言特征？"}</h2>
      {pending && !value && <p role="status">正在读取共同样本比较…</p>}
      {error && (
        <p role="alert">
          读取共同样本比较失败：{error}{" "}
          <button type="button" onClick={retry}>
            重试读取
          </button>
        </p>
      )}
      {value && <GroupChart key={path} group={value} onOpenResult={onOpenResult} restorePlanId={restorePlanId} />}
    </section>
  );
}
