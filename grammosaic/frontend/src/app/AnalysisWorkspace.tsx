import { RunScripts } from "../features/code/RunScripts";
import { progressFor, useGroupProgress } from "../features/analysis/groupProgress";
import {
  useCallback,
  useEffect,
  useState,
  type ComponentProps,
  type ReactNode,
} from "react";
import { AnalysisPlan } from "../features/analysis/AnalysisPlan";
import { Relationships } from "../features/analysis/Relationships";
import type { RelationshipController } from "../features/analysis/useRelationships";
import { ResearchResults } from "../features/analysis/ResearchResults";
import type {
  ResearchObjectReference,
  ResearchAnalysis,
} from "../shared/api/workspace";
import type { Study } from "../shared/study";
import type { ReadingPosition } from "../features/sources/evidenceNavigation";
import type { RelationshipJob } from "../shared/api/relationships";
import { Icon } from "../shared/Icon";
import { codeApi, type CodeRun, type CodeRunSummary } from "../shared/api/code";
import type { components } from "../shared/api/generated";

type Results = ComponentProps<typeof ResearchResults>;
type Preparation = components["schemas"]["PreparationOut"];

function CodeMethod({ run }: { run: CodeRunSummary }) {
  const [open, setOpen] = useState(false);
  const [detail, setDetail] = useState<CodeRun>();
  const [error, setError] = useState("");
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setDetail(undefined);
    setError("");
    codeApi.read(run.research_id, run.id, controller.signal).then(
      (value) => {
        if (!controller.signal.aborted) setDetail(value);
      },
      (cause) => {
        if (!controller.signal.aborted)
          setError(cause instanceof Error ? cause.message : "原代码读取失败");
      },
    );
    return () => controller.abort();
  }, [open, run.research_id, run.id]);
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>{run.title}</summary>
      {open &&
        (error ? (
          <p role="alert">{error}</p>
        ) : detail ? (
          <>
            {!!detail.resolved_files?.length && (
              <ul>
                {detail.resolved_files.map((file) => (
                  <li key={file.name}>{file.name}</li>
                ))}
              </ul>
            )}
            <RunScripts run={detail} />
          </>
        ) : (
          <p role="status">正在读取原代码…</p>
        ))}
    </details>
  );
}

/** A reading page for actual work. All computation still uses the original services. */
export function AnalysisWorkspace({
  analysis,
  readingTitle,
  study,
  active,
  controller,
  preparations,
  results,
  requestedPosition,
  requestedJob,
  variableNames,
  onOpenJob,
  onOpenCode,
  onOpenChoices,
  onReference,
}: {
  analysis: ResearchAnalysis;
  readingTitle?: string;
  onReference?: (reference: ResearchObjectReference | null) => void;
  study: Study;
  active: boolean;
  controller: RelationshipController;
  preparations: Preparation[];
  results: Omit<
    Results,
    | "model"
    | "hasModelResults"
    | "question"
    | "analysisId"
    | "visualizationIds"
    | "active"
  >;
  requestedPosition?: ReadingPosition;
  requestedJob?: RelationshipJob;
  variableNames: Record<string, string>;
  onOpenJob: (job: RelationshipJob) => void;
  onOpenCode: (id: string, artifact?: string | null) => void;
  onOpenChoices?: () => void;
}) {
  const plans = study.server.plans.filter((p) =>
    analysis.workspace_plan_ids.includes(p.id),
  );
  const related = {
    ...controller,
    plans: controller.plans.filter((p) =>
      analysis.relationship_plan_ids.includes(p.id),
    ),
    jobs: controller.jobs.filter((j) =>
      analysis.relationship_plan_ids.includes(j.plan_id),
    ),
  };
  const progress = progressFor(useGroupProgress(), [
    ...(requestedJob ? [{kind: "job", id: requestedJob.id}] : related.plans.map(plan => ({kind: "plan", id: plan.id}))),
    ...plans.map(plan => plan.preparation_job_id ? {kind: "preparation", id: plan.preparation_job_id} : undefined),
  ]);
  const runs = results.runs.filter((r) => analysis.code_run_ids.includes(r.id));
  const section = study.context.analysis_section ?? "results";
  const activePlan = plans.find((plan) => plan.id === study.context.active_plan_id) ?? plans[0];
  const preparation = preparations.find((item) => item.id === activePlan?.preparation_job_id);
  const savedModelReference: ResearchObjectReference | null =
    study.context.analysis_result &&
    study.context.analysis_input_id &&
    study.context.analysis_content_result_id &&
    related.jobs.some(
      (job) =>
        job.plan_id === study.context.analysis_plan &&
        job.revision === study.context.analysis_revision &&
        job.result_handle === study.context.analysis_result &&
        job.input_job_id === study.context.analysis_input_job &&
        job.input_id === study.context.analysis_input_id &&
        job.content_result_id === study.context.analysis_content_result_id,
    )
      ? {
          kind: "result",
          result_handle: study.context.analysis_result,
          input_id: study.context.analysis_input_id,
          content_result_id: study.context.analysis_content_result_id,
          ...(study.context.continuity?.reading?.kind === "relationship" &&
          study.context.continuity.reading.focus.analysis_result ===
            study.context.analysis_result
            ? {
                contrast_index: study.context.continuity.reading.contrast_index,
                family_comparison:
                  study.context.continuity.reading.family_comparison,
                category_difference_selection:
                  study.context.continuity.reading.category_difference_selection,
              }
            : {}),
        }
      : null;
  const referenceScope = JSON.stringify([
    study.server.id,
    analysis.id,
    study.context.analysis_result,
    study.context.analysis_input_id,
    study.context.analysis_content_result_id,
  ]);
  const [liveReading, setLiveReading] = useState<{
    scope: string;
    reference: ResearchObjectReference | null;
  }>();
  const onResultReference = useCallback(
    (reference: ResearchObjectReference | null) =>
      setLiveReading({ scope: referenceScope, reference }),
    [referenceScope],
  );
  const modelReference =
    savedModelReference && liveReading?.scope === referenceScope
      ? liveReading.reference
      : savedModelReference;
  useEffect(() => {
    if (active && section !== "results") {
      onReference?.(section === "method" && activePlan
        ? { kind: "plan", plan_id: activePlan.id }
        : null);
    }
  }, [active, section, activePlan?.id]);
  const model = (visible: boolean, toolbarTarget?: HTMLElement | null) => (
    <Relationships
      study={study}
      toolbarTarget={toolbarTarget}
      onResultReference={onResultReference}
      active={visible}
      analysisId={analysis.id}
      controller={related}
      variableNames={variableNames}
      requestedJob={requestedJob}
      requestedPosition={
        requestedPosition?.kind === "relationship"
          ? requestedPosition
          : undefined
      }
      diagnosticPosition={
        requestedPosition?.kind === "diagnostic" ? requestedPosition : undefined
      }
    />
  );
  const status: Record<string, string> = {
    queued: "排队中",
    running: "计算中",
    ready: "已就绪",
    succeeded: "已完成",
    failed: "失败",
    stopped: "已停止",
    interrupted: "已中断",
    timed_out: "超时",
  };
  const noRuns = (
    <div className="analysis-start">
      <h3>还没有计算记录</h3>
      <p>{activePlan
        ? "打开已保存的方案，先核对观察单位、样本范围和比较方向。"
        : "可在研究助手中描述想比较的变量和范围，例如「比较两组语言中后置介词的比例，并列出各组有效语言数」。"}</p>
      {activePlan && <button onClick={() => study.updateContext({ analysis_section: "method" })}>核对方案</button>}
    </div>
  );
  const execution: ReactNode = (
    <div className="analysis-executions">
      {related.jobs.map((job) => (
        <button key={job.id} onClick={() => onOpenJob(job)}>
          <Icon name="chart" />
          <span>
            {related.plans.find((p) => p.id === job.plan_id)?.workspace_plan
              ?.title ?? analysis.title}{" "}
            ·{" "}
            {job.kind === "input"
              ? "模型输入"
              : job.kind === "inclusion"
                ? "纳入分析"
                : "模型运行"}
          </span>
          <span>{status[job.status] ?? job.status}</span>
          <Icon name="arrow-right" />
        </button>
      ))}
      {runs.map((run) => (
        <button key={run.id} onClick={() => onOpenCode(run.id)}>
          <Icon name="table" />
          <span>{run.title}</span>
          <span>{status[run.status] ?? run.status}</span>
          <Icon name="arrow-right" />
        </button>
      ))}
      {!related.jobs.length && !runs.length && noRuns}
    </div>
  );
  const detailActions = (
    <nav className="analysis-detail-actions" aria-label="分析详情">
      {section !== "results" && (
        <button
          onClick={() => study.updateContext({ analysis_section: "results" })}
        >
          <Icon name="arrow-left" />
          主要发现
        </button>
      )}
      {activePlan && section === "method" && onOpenChoices && (
        <button className="icon-button" title="研究目标、指导与建议"
          aria-label="研究目标、指导与建议" onClick={onOpenChoices}>
          <Icon name="chat" />
        </button>
      )}
      {(
        [
          ["method", plans.length ? "查看方案" : "查看方法", "book"],
          ["execution", "运行记录", "history"],
        ] as const
      ).map(([id, label, icon]) => (
        <button
          key={id}
          className="analysis-detail-link"
          aria-label={label}
          title={label}
          aria-pressed={section === id}
          onClick={() =>
            study.updateContext({
              center: "analysis",
              analysis_section: section === id ? "results" : id,
            })
          }
        >
          <Icon name={icon} /><span>{label}</span>
        </button>
      ))}
    </nav>
  );
  return (
    <section
      className="workspace-page analysis-workspace"
      hidden={!active}
      role="tabpanel"
      id={`workspace-panel-${analysis.id}`}
      aria-labelledby={`workspace-tab-${analysis.id}`}
    >
      {section !== "results" && (
        <header className="analysis-local-navigation">
          <h2 className="sr-only">{readingTitle || analysis.title}</h2>
          {detailActions}
        </header>
      )}
      <div
        className="analysis-section plan-page-content"
        hidden={section !== "method"}
      >
        {activePlan && section === "method" && (
          <>
            {plans.length > 1 && (
              <nav className="analysis-plan-options" aria-label="已保存方案">
                {plans.map((plan) => (
                  <button key={plan.id} aria-pressed={plan.id === activePlan.id}
                    onClick={() => study.updateContext({ active_plan_id: plan.id })}>
                    {plan.title}
                  </button>
                ))}
              </nav>
            )}
            <AnalysisPlan plan={activePlan} researchId={study.server.id} names={variableNames}
              sampleStatus={preparation && ({
                queued: "样本准备排队中",
                running: "正在准备样本",
                ready: "样本已准备",
                failed: "样本准备失败",
                stopped: "样本准备已停止",
                interrupted: "样本准备已中断",
              })[preparation.status]}
            />
          </>
        )}
        {!plans.length && (
          <div className="analysis-code-method">
            {analysis.question && analysis.question !== analysis.title && <p>{analysis.question}</p>}
            {!runs.length && <p>这里还没有保存的方法说明。可在研究助手中明确样本范围、分组方式和预期读数。</p>}
            {runs.map((run) => (
              <CodeMethod key={run.id} run={run} />
            ))}
          </div>
        )}
      </div>
      <div className="analysis-section" hidden={section !== "execution"}>
        {execution}
      </div>
      <div className="analysis-section" hidden={section !== "results"}>
        {progress && <small>{progress.label}</small>}
        <ResearchResults
          {...results}
          emptyAction={activePlan && (
            <button onClick={() => study.updateContext({ analysis_section: "method" })}>核对分析方案</button>
          )}
          actions={section === "results" ? detailActions : undefined}
          onReference={onReference}
          modelReference={modelReference}
          requestedReading={requestedPosition ?? requestedJob}
          active={active && section === "results"}
          runs={runs}
          analysisId={analysis.id}
          visualizationIds={analysis.visualization_ids}
          title={readingTitle || analysis.title}
          titleInTab
          question={analysis.question || readingTitle || analysis.title}
          model={model}
          hasModelResults={!!related.plans.length}
          hasSavedFit={related.jobs.some((job) => !!(job.result_handle && job.content_result_id && job.input_id))}
        />
      </div>
    </section>
  );
}
