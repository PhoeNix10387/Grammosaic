import type { ResearchObjectReference } from "../../shared/api/workspace";
import { createPortal } from "react-dom";
import { Modal } from "../../shared/Modal";
import { useEffect, useRef, useState } from "react";
import { ApiError, operationId, request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import type { Study } from "../../shared/study";
import {
  relationshipApi,
  type RelationshipJob,
  type RelationshipSpecification as Specification,
} from "../../shared/api/relationships";
import { ResearchElement } from "../../shared/ResearchElement";
import { ReadFeedback } from "../../shared/ReadFeedback";
import {
  RelationshipResult,
  RelationshipInputSummary,
} from "../results/RelationshipResult";
import {
  RelationshipReading,
  type RelationshipReadingTarget,
  type RelationshipPosition,
  sameRelationshipFocus,
  targetFromPosition,
} from "../results/RelationshipReading";
import {
  relationshipActive,
  predictiveActive,
  readSignal,
  useRelationshipRead,
  type RelationshipController,
} from "./useRelationships";
import "./relationships.css";
import { additiveContract, predictorIds } from "./relationshipModel";
import { InclusionResult } from "../results/InclusionResult";
import { ModelComparison } from "../results/ModelComparison";
import { publishedFitReference } from "../results/publishedFit";

export const emptyRelationshipFocus = {
  analysis_contract: additiveContract,
  analysis_plan: null,
  analysis_revision: null,
  analysis_result: null,
  analysis_input_job: null,
  analysis_input_id: null,
  analysis_content_result_id: null,
};
const labels: Record<RelationshipJob["status"], string> = {
  queued: "排队中",
  running: "执行中",
  ready: "输入已就绪",
  succeeded: "执行成功",
  failed: "失败",
  stopped: "已停止",
  interrupted: "已中断",
};
type Retry = { submit: () => Promise<void> };

export function Relationships({
  study,
  controller,
  variableNames,
  requestedPosition,
  diagnosticPosition,
  requestedJob,
  analysisId,
  active = true,
  onResultReference,
  toolbarTarget,
}: {
  toolbarTarget?: HTMLElement | null;
  onResultReference?: (reference: ResearchObjectReference | null) => void;
  analysisId?: string;
  active?: boolean;
  study: Study;
  controller: RelationshipController;
  variableNames?: Record<string, string>;
  requestedJob?: RelationshipJob;
  requestedPosition?: RelationshipPosition;
  diagnosticPosition?: components["schemas"]["DiagnosticPosition"];
}) {
  const research = study.server.id;
  const ownsPlan = (id: string | null | undefined) =>
    !!id &&
    (controller.plans.some((plan) => plan.id === id) ||
      controller.jobs.some((job) => job.plan_id === id));
  const localFocus = useRef(study.context);
  const contextOwned =
    analysisId === undefined || ownsPlan(study.context.analysis_plan);
  if (contextOwned && active) localFocus.current = study.context;
  const focus =
    contextOwned && active
      ? study.context
      : {
          ...localFocus.current,
          ...(ownsPlan(localFocus.current.analysis_plan)
            ? {}
            : emptyRelationshipFocus),
        };
  const latest = useRef(study);
  latest.current = study;
  const activeRef = useRef(active);
  activeRef.current = active;
  useEffect(() => {
    if (!active) {
      focusRequest.current++;
      focusController.current?.abort();
    }
  }, [active]);
  const alive = useRef(true);
  const focusRequest = useRef(0);
  const focusController = useRef<AbortController | null>(null);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      focusRequest.current++;
      focusController.current?.abort();
    };
  }, []);
  const [comparisonReference, setComparisonReference] =
    useState<ResearchObjectReference | null>(null);
  const [comparisonOpen, setComparisonOpen] = useState(false);
  const [runtimeOpen, setRuntimeOpen] = useState(false);
  const [choice, setChoice] = useState<string | null>(null);
  const [selectedJobId, setSelectedJobId] = useState<string>();
  const [inclusionSelection, setInclusionSelection] =
    useState<RelationshipJob>();
  const inclusionJob =
    inclusionSelection &&
    (controller.jobs.find((job) => job.id === inclusionSelection.id) ??
      inclusionSelection);
  const inclusionReturnScroll = useRef(0);
  const scrollTouched = useRef(false);
  useEffect(() => setInclusionSelection(undefined), [research]);
  const selectedId = choice ?? focus.analysis_plan ?? controller.plans[0]?.id;
  const plan = controller.plans.find((value) => value.id === selectedId);
  const [busy, setBusy] = useState(false);
  const guard = useRef(false);
  const [error, setError] = useState("");
  const errorRef = useRef<HTMLParagraphElement>(null);
  const retry = useRef<Retry | null>(null);
  const pendingInput = useRef<string | null>(null);
  const [canRetry, setCanRetry] = useState(false);
  const [reading, setReading] = useState<RelationshipReadingTarget>();
  const [requestedReading, setRequestedReading] =
    useState<RelationshipPosition>();
  useEffect(() => {
    if (
      !active ||
      !requestedPosition ||
      (analysisId !== undefined &&
        !ownsPlan(requestedPosition.focus.analysis_plan))
    )
      return;
    setRequestedReading(requestedPosition);
    setSelectedJobId(undefined);
    setChoice(requestedPosition.focus.analysis_plan);
  }, [requestedPosition, active]);
  const panel = useRef<HTMLElement>(null);
  const jobs = controller.jobs.filter((job) => job.plan_id === selectedId);
  const inputJob = focus.analysis_input_job;
  const inputId = focus.analysis_input_id;
  const resultHandle = focus.analysis_result;
  const contentResult = focus.analysis_content_result_id;
  const ownsResult =
    analysisId === undefined ||
    controller.jobs.some(
      (job) =>
        job.plan_id === focus.analysis_plan &&
        job.revision === focus.analysis_revision &&
        job.result_handle === resultHandle &&
        job.input_job_id === inputJob &&
        job.input_id === inputId &&
        job.content_result_id === contentResult,
    );
  const ownsInput =
    analysisId === undefined ||
    controller.jobs.some(
      (job) =>
        job.plan_id === focus.analysis_plan &&
        job.revision === focus.analysis_revision &&
        job.id === inputJob &&
        job.input_id === inputId,
    );
  const resultKey =
    ownsResult &&
    resultHandle &&
    inputId &&
    contentResult &&
    inputJob &&
    focus.analysis_plan &&
    focus.analysis_revision
      ? JSON.stringify([
          research,
          resultHandle,
          inputId,
          contentResult,
          inputJob,
          focus.analysis_plan,
          focus.analysis_revision,
          focus.analysis_contract,
          plan?.revision,
        ])
      : null;
  const visibleRun = controller.jobs.find(
    (job) => job.kind === "run" && job.result_handle === resultHandle,
  );
  const selectedJob =
    inclusionJob ??
    visibleRun ??
    jobs.find((job) => job.id === selectedJobId) ??
    jobs.find((job) => job.id === inputJob);
  const progressJob = selectedJob ?? jobs.find(relationshipActive);
  const runLabel = (job: RelationshipJob) => {
    const original = controller.plans.find(
      (value) => value.id === job.plan_id && value.revision === job.revision,
    );
    const model = original?.workspace_plan?.title || "原模型";
    const kind =
      job.kind === "input"
        ? "分析输入"
        : job.kind === "inclusion"
          ? "纳入分析"
          : job.result_handle && job.content_result_id
            ? "模型结果"
            : "模型拟合";
    const state =
      job.kind === "run" &&
      job.result_handle &&
      job.content_result_id &&
      ["failed", "stopped", "interrupted"].includes(job.status)
        ? "结果已保存，后续未完成"
        : labels[job.status];
    return `${model} · ${kind} · ${job.created_at.slice(0, 16).replace("T", " ")} · ${state}`;
  };
  const result = useRelationshipRead(
    active ? resultKey : null,
    async (signal) => {
      const value = await relationshipApi.result(
        research,
        resultHandle!,
        inputId!,
        contentResult!,
        signal,
      );
      if (
        value.id !== resultHandle ||
        value.input_job_id !== inputJob ||
        value.value.input.input_id !== inputId ||
        value.value.result_id !== contentResult ||
        value.plan.id !== focus.analysis_plan ||
        value.plan.revision !== focus.analysis_revision ||
        value.value.input.contract !== focus.analysis_contract ||
        value.plan.specification.version !== focus.analysis_contract
      )
        throw new Error("结果身份与冻结焦点不一致，请重新选择原任务结果。");
      return value;
    },
    visibleRun?.updated_at,
  );
  const input = useRelationshipRead(
    active &&
      ownsInput &&
      !resultHandle &&
      inputJob &&
      inputId &&
      focus.analysis_plan &&
      focus.analysis_revision
      ? JSON.stringify([
          research,
          inputJob,
          inputId,
          focus.analysis_plan,
          focus.analysis_revision,
          focus.analysis_contract,
          plan?.revision,
        ])
      : null,
    async (signal) => {
      const value = await relationshipApi.input(
        research,
        inputJob!,
        inputId!,
        signal,
      );
      if (
        value.job.id !== inputJob ||
        value.value.input_id !== inputId ||
        value.plan.id !== focus.analysis_plan ||
        value.plan.revision !== focus.analysis_revision ||
        value.value.contract !== focus.analysis_contract ||
        value.plan.specification.version !== focus.analysis_contract
      )
        throw new Error("输入身份与冻结焦点不一致，请重新选择原输入任务。");
      return value;
    },
  );
  useEffect(() => {
    if (error) errorRef.current?.focus();
  }, [error]);
  useEffect(() => {
    setReading(undefined);
  }, [inputJob, inputId, resultHandle]);
  useEffect(() => {
    scrollTouched.current = false;
  }, [selectedId, resultHandle, inputJob, inputId]);
  useEffect(() => {
    if (panel.current && !scrollTouched.current && !inclusionJob)
      panel.current.scrollTop = study.context.analysis_scroll ?? 0;
  }, [selectedId, resultHandle, result.value?.id, input.value?.value.input_id]);
  const openJob = async (job: RelationshipJob, followStart = false) => {
    if (
      !active ||
      !alive.current ||
      latest.current.server.id !== research ||
      (analysisId !== undefined &&
        (!ownsPlan(job.plan_id) ||
          !controller.jobs.some((item) => item.id === job.id)))
    )
      return;
    if (job.kind === "inclusion") {
      if (job.research_id !== research) {
        setError("纳入任务不属于当前研究；保留原关系焦点。");
        return;
      }
      focusRequest.current++;
      focusController.current?.abort();
      pendingInput.current = null;
      setReading(undefined);
      inclusionReturnScroll.current = panel.current?.scrollTop ?? 0;
      setInclusionSelection(job);
      setSelectedJobId(job.id);
      return;
    }
    setInclusionSelection(undefined);
    const generation = ++focusRequest.current;
    const abort = new AbortController();
    focusController.current?.abort();
    focusController.current = abort;
    let originalPlan = controller.plans.find(
      (p) => p.id === job.plan_id && p.revision === job.revision,
    );
    try {
      if (!originalPlan)
        originalPlan = await relationshipApi.plan(
          research,
          job.plan_id,
          job.revision,
          readSignal(abort),
        );
      if (
        abort.signal.aborted ||
        generation !== focusRequest.current ||
        !alive.current ||
        !activeRef.current ||
        latest.current.server.id !== research
      )
        return;
      if (
        originalPlan.id !== job.plan_id ||
        originalPlan.revision !== job.revision
      )
        throw new Error("任务原规格身份不一致；保留原焦点，不改用最新规格。");
    } catch (error) {
      if (
        !abort.signal.aborted &&
        generation === focusRequest.current &&
        alive.current &&
        latest.current.server.id === research
      )
        setError((error as Error).message);
      return;
    }
    const readyInput =
      job.kind === "input" && job.status === "ready" && !!job.input_id;
    const runInput = job.kind === "run" && !!job.input_job_id && !!job.input_id;
    const completedResult =
      runInput && !!job.result_handle && !!job.content_result_id;
    pendingInput.current =
      relationshipActive(job) ||
      (job.kind === "input" && followStart && job.run_requested && !job.error)
        ? job.id
        : null;
    setChoice(job.plan_id);
    setSelectedJobId(job.id);
    latest.current.updateContext({
      ...emptyRelationshipFocus,
      analysis_contract: originalPlan.specification.version,
      center: "analysis",
      analysis_plan: job.plan_id,
      analysis_revision: job.revision,
      analysis_input_job: readyInput
        ? job.id
        : runInput
          ? job.input_job_id!
          : null,
      analysis_input_id: readyInput || runInput ? job.input_id! : null,
      analysis_result: completedResult ? job.result_handle! : null,
      analysis_content_result_id: completedResult
        ? job.content_result_id!
        : null,
      analysis_scroll: 0,
    });
  };
  useEffect(() => {
    if (!active) return;
    const completed = jobs.find((job) => job.id === pendingInput.current);
    if (completed?.kind === "input" && completed.run_requested) {
      if (completed.run_job_id) {
        const run = jobs.find((job) => job.id === completed.run_job_id);
        if (run) void openJob(run, true);
      } else if (
        !relationshipActive(completed) &&
        (completed.status !== "ready" || completed.error)
      )
        pendingInput.current = null;
    } else if (completed?.status === "ready" && completed.input_id)
      void openJob(completed);
    else if (
      completed?.result_handle &&
      completed.result_handle !== resultHandle
    )
      void openJob(completed);
    else if (completed && !relationshipActive(completed))
      pendingInput.current = null;
  }, [controller.jobs, active]);
  // Recover saved numerical output once, retaining the exact original input binding.
  const recoveredResearch = useRef<string | null>(null);
  useEffect(() => {
    if (
      !active ||
      !controller.loaded ||
      requestedJob ||
      requestedPosition ||
      resultHandle ||
      pendingInput.current ||
      choice ||
      recoveredResearch.current === research
    )
      return;
    recoveredResearch.current = research;
    const saved = controller.jobs
      .filter(
        (job) =>
          job.kind === "run" &&
          job.result_handle &&
          job.content_result_id &&
          (!inputJob || job.input_job_id === inputJob) &&
          (!inputId || job.input_id === inputId) &&
          (!focus.analysis_plan ||
            (job.plan_id === focus.analysis_plan &&
              job.revision === focus.analysis_revision)),
      )
      .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
    if (saved) void openJob(saved);
  }, [
    active,
    controller.loaded,
    controller.jobs,
    research,
    resultHandle,
    inputJob,
    inputId,
    requestedJob,
    requestedPosition,
    choice,
  ]);
  const submit = async (task: () => Promise<void>, isRetry = false) => {
    if (guard.current) return;
    guard.current = true;
    setBusy(true);
    setError("");
    if (!isRetry) {
      retry.current = null;
      setCanRetry(false);
    }
    try {
      await task();
      retry.current = null;
      setCanRetry(false);
    } catch (e) {
      const message =
        e instanceof ApiError && e.status === 404
          ? "研究或冻结产物不可访问（404）。请检查所属研究；不会改用其他结果。"
          : e instanceof ApiError && e.status === 409
            ? `操作未完成：${e.message}`
            : (e as Error).message;
      setError(message);
      if (e instanceof ApiError && [404, 409, 422].includes(e.status))
        retry.current = null;
      setCanRetry(!!retry.current);
    } finally {
      guard.current = false;
      setBusy(false);
    }
  };
  const stop = (job: RelationshipJob) => {
    setSelectedJobId(job.id);
    void submit(async () => {
      const command = {
        operation_id: operationId(),
        expected_generation: job.generation,
      };
      const execute = async () => {
        await relationshipApi.stop(research, job.id, command);
        await latest.current.refresh();
        await relationshipApi.job(research, job.id);
        await controller.refresh(true);
      };
      retry.current = { submit: execute };
      await execute();
    });
  };

  const retryPredictive = (job: RelationshipJob, kind: "prior" | "posterior") =>
    void submit(async () => {
      const command = {
        operation_id: operationId(),
        expected_generation: job.generation,
      };
      const execute = async () => {
        await relationshipApi.retryPredictive(research, job.id, kind, command);
        await controller.refresh(true);
      };
      retry.current = { submit: execute };
      await execute();
    });

  const navigate = (action: () => void | Promise<void>) =>
    void submit(async () => {
      await action();
    });
  useEffect(() => {
    if (
      !active ||
      !requestedJob ||
      (analysisId !== undefined && !ownsPlan(requestedJob.plan_id))
    )
      return;
    if (busy || canRetry) {
      setError("当前操作尚未完成，请稍后打开对应模型；编辑内容保留。");
      return;
    }
    navigate(() => openJob(requestedJob));
  }, [requestedJob, active]);
  const frozenFocus: components["schemas"]["RelationshipFocus"] | undefined =
    focus.analysis_plan &&
    focus.analysis_revision &&
    focus.analysis_contract === additiveContract
      ? {
          analysis_contract:
            focus.analysis_contract as Specification["version"],
          analysis_plan: focus.analysis_plan,
          analysis_revision: focus.analysis_revision,
          analysis_input_job: inputJob ?? null,
          analysis_input_id: inputId ?? null,
          analysis_result: resultHandle ?? null,
          analysis_content_result_id: contentResult ?? null,
        }
      : undefined;
  const contextPosition = study.context.continuity?.reading;
  const originalPosition =
    requestedReading &&
    frozenFocus &&
    sameRelationshipFocus(requestedReading.focus, frozenFocus)
      ? requestedReading
      : contextPosition?.kind === "relationship" &&
          frozenFocus &&
          sameRelationshipFocus(contextPosition.focus, frozenFocus)
        ? contextPosition
        : undefined;
  const focusIdentity = JSON.stringify(frozenFocus);
  useEffect(() => {
    // Only a new focus or explicit reading action opens a reader. Saving its
    // closing checkpoint must not reopen it through the continuity receipt.
    if (!resultHandle) setReading(targetFromPosition(originalPosition));
  }, [focusIdentity, requestedReading]);
  const preparationBinding =
    result.value?.plan.preparation ?? input.value?.plan.preparation;
  const originalPreparation = useRelationshipRead(
    active && preparationBinding
      ? JSON.stringify([research, preparationBinding])
      : null,
    async (signal) => {
      const binding = preparationBinding!;
      const value = await request<components["schemas"]["PreparationOut"]>(
        `/researches/${encodeURIComponent(research)}/preparations/${encodeURIComponent(binding.preparation_job_id)}`,
        { signal },
      );
      if (
        value.id !== binding.preparation_job_id ||
        value.research_id !== research ||
        value.preparation_id !== binding.preparation_id ||
        value.source_preparation_id !== binding.source_preparation_id ||
        value.catalog_context_id !== binding.catalog_context_id
      )
        throw new Error("原准备资料身份与此输入或结果的冻结绑定不一致。");
      return value;
    },
  );

  const showingResult = active && !!result.value && !inclusionJob;
  useEffect(() => {
    if (active && !showingResult) onResultReference?.(null);
  }, [active, showingResult, onResultReference]);

  const savedResults = controller.jobs
    .filter((job) => publishedFitReference(job))
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
  const runtimeJobs = showingResult && savedResults.length > 1
    ? controller.jobs.filter((job) => !publishedFitReference(job))
    : controller.jobs;
  const toolbar = (
    <div className="relationship-reading-identity">
      {showingResult &&
        visibleRun &&
        (savedResults.length > 1 ? (
          <select
            aria-label="已保存的模型结果"
            value={visibleRun.id}
            disabled={busy || canRetry || controller.busy}
            onChange={(event) => {
              const job = savedResults.find(
                (item) => item.id === event.target.value,
              );
              if (job) navigate(() => openJob(job));
            }}
          >
            {savedResults.map((job) => (
              <option key={job.id} value={job.id}>
                {runLabel(job)}
              </option>
            ))}
          </select>
        ) : (
          <strong
            title={result.value?.plan?.workspace_plan?.title || "已保存模型"}
          >
            已保存 · {visibleRun.created_at.slice(0, 16).replace("T", " ")}
          </strong>
        ))}
      {(savedResults.length > 1 || study.server.plans.length > 1) && !inclusionJob && (
        <button onClick={() => setComparisonOpen(true)}>比较两个模型</button>
      )}
      {analysisId === undefined && runtimeJobs.length > 0 && (
        <button onClick={() => setRuntimeOpen(true)}>运行记录</button>
      )}
    </div>
  );

  return (
    <section
      className="relationship-panel"
      ref={panel}
      onScroll={(event) => {
        if (inclusionJob) return;
        scrollTouched.current = true;
        study.updateContext({ analysis_scroll: event.currentTarget.scrollTop });
      }}
    >
      {toolbarTarget
        ? active
          ? createPortal(toolbar, toolbarTarget)
          : null
        : toolbar}
      {runtimeOpen && (
        <Modal
          layout="reading"
          title="运行记录"
          close={() => setRuntimeOpen(false)}
        >
          <div className="relationship-run-navigation">
            {runtimeJobs.length > 0 && (
              <label>
                已保存的输入与结果
                <select
                  aria-label="已保存的输入与结果"
                  value={runtimeJobs.some((job) => job.id === selectedJob?.id)
                    ? selectedJob!.id
                    : ""}
                  disabled={busy || canRetry || controller.busy}
                  onChange={(event) => {
                    const job = runtimeJobs.find(
                      (item) => item.id === event.target.value,
                    );
                    if (job) {
                      setRuntimeOpen(false);
                      navigate(() => openJob(job));
                    }
                  }}
                >
                  <option value="" disabled>
                    选择已保存的输入或结果
                  </option>
                  {[...runtimeJobs]
                    .sort((a, b) => b.created_at.localeCompare(a.created_at))
                    .map((job) => (
                      <option key={job.id} value={job.id}>
                        {runLabel(job)}
                      </option>
                    ))}
                </select>
              </label>
            )}
          </div>
        </Modal>
      )}
      {inclusionJob && (
        <>
          <header className="relationship-actions">
            <h1>纳入分析</h1>
            <button
              onClick={() => {
                setInclusionSelection(undefined);
                setSelectedJobId(undefined);
                requestAnimationFrame(() => {
                  if (panel.current)
                    panel.current.scrollTop = inclusionReturnScroll.current;
                });
              }}
            >
              返回原关系视图
            </button>
          </header>
          {relationshipActive(inclusionJob) ? (
            <>
              <p role="status">纳入分析 · {labels[inclusionJob.status]}</p>
              <button disabled={busy} onClick={() => stop(inclusionJob)}>
                停止纳入分析
              </button>
            </>
          ) : inclusionJob.status === "succeeded" &&
            inclusionJob.result_handle &&
            inclusionJob.content_result_id ? (
            <InclusionResult
              key={inclusionJob.id}
              research={research}
              job={inclusionJob}
            />
          ) : (
            <p role="status">
              纳入分析 · {labels[inclusionJob.status]}
              {inclusionJob.error && `：${inclusionJob.error}`}
            </p>
          )}
          {error && <p role="alert">{error}</p>}
        </>
      )}
      <div className="relationship-original-view" hidden={!!inclusionJob}>
        {comparisonOpen && (
          <Modal
            title="比较两个模型"
            discussionReference={comparisonReference}
            className="relationship-modal"
            close={() => setComparisonOpen(false)}
          >
            <ModelComparison
              onDiscussionReference={setComparisonReference}
              study={study}
              jobs={controller.jobs}
              analysisPlans={controller.plans}
              refresh={() => controller.refresh(true)}
            />
          </Modal>
        )}
        {controller.error && (
          <p role="alert">
            {controller.error}
            <button
              disabled={busy}
              onClick={() => void controller.refresh(true).catch(() => {})}
            >
              重试读取
            </button>
          </p>
        )}
        {!controller.loaded && !controller.error && (
          <p role="status">正在读取模型运行…</p>
        )}
        {error && (
          <p
            className="relationship-error"
            ref={errorRef}
            tabIndex={-1}
            role="alert"
          >
            {error}
          </p>
        )}
        {canRetry && (
          <button
            disabled={busy}
            onClick={() =>
              retry.current && void submit(retry.current.submit, true)
            }
          >
            重试同一提交
          </button>
        )}
        {busy && <p role="status">提交并读取实际状态…</p>}
        {progressJob && relationshipActive(progressJob) && (
          <div
            className="relationship-stale relationship-actions"
            role="status"
          >
            <span>
              当前运行：
              {progressJob.kind === "input"
                ? "输入准备"
                : progressJob.kind === "inclusion"
                  ? "纳入分析"
                  : "数值运行"}
              ，{labels[progressJob.status]}
            </span>
            <button disabled={busy} onClick={() => stop(progressJob)}>
              停止
              {progressJob.kind === "input"
                ? "输入准备"
                : progressJob.kind === "inclusion"
                  ? "纳入分析"
                  : "数值运行"}
            </button>
          </div>
        )}
        {selectedJob &&
          !relationshipActive(selectedJob) &&
          !selectedJob.result_handle &&
          selectedJob.kind !== "inclusion" && (
            <div className="relationship-run-status">
              <p role="status">{labels[selectedJob.status]}</p>
              {selectedJob.error && <p role="alert">{selectedJob.error}</p>}
            </div>
          )}
        {controller.jobs
          .filter(
            (job) =>
              job.kind === "run" &&
              job.result_handle === resultHandle &&
              job.input_id === inputId &&
              job.content_result_id === contentResult,
          )
          .map((job) => (
            <section
              key={`predictive-${job.id}`}
              aria-label={`预测检查 · ${job.id}`}
            >
              {(["prior", "posterior"] as const).map((kind) => {
                const state = job.predictive?.[kind];
                const label = kind === "prior" ? "先验" : "后验";
                return (
                  <div key={kind}>
                    {state === "running" && (
                      <p role="status">
                        {label}预测检查执行中；原结果仍可阅读。
                      </p>
                    )}
                    {(state === "failed" || state === "stopped") && (
                      <>
                        <p>
                          {label}预测检查
                          {state === "failed" ? "失败" : "已停止"}
                          ；未保存完整检查。
                          {job.predictive?.errors?.[kind]}
                        </p>
                        {job.status === "succeeded" && (
                          <button
                            disabled={busy || canRetry || predictiveActive(job)}
                            onClick={() => retryPredictive(job, kind)}
                          >
                            重新运行{label}预测检查
                          </button>
                        )}
                      </>
                    )}
                  </div>
                );
              })}
              {predictiveActive(job) && (
                <button disabled={busy} onClick={() => stop(job)}>
                  停止预测检查
                </button>
              )}
            </section>
          ))}
        {preparationBinding && (
          <ReadFeedback label="原准备资料" {...originalPreparation} />
        )}
        {resultHandle && (
          <>
            {visibleRun?.status === "running" && (
              <p role="status">
                模型结果已可阅读 ·{" "}
                {
                  {
                    loo: "留一预测评分",
                    probability: "概率与概率差",
                    ess: "有效信息量",
                    predictive: "预测检查",
                  }[visibleRun.postprocessing_stage ?? "loo"]
                }
                正在计算中
              </p>
            )}
            {visibleRun?.loo_error && (
              <p role="alert">{visibleRun.loo_error}</p>
            )}
            {visibleRun &&
              ["failed", "stopped", "interrupted"].includes(
                visibleRun.status,
              ) && (
                <p role="status">
                  后续计算{visibleRun.status === "failed" ? "未完成" : "已停止"}
                  ，已保存的模型结果仍可阅读。
                </p>
              )}
            {!resultKey && (
              <p role="alert">冻结结果绑定不完整，请从原任务重新打开结果。</p>
            )}
            <ReadFeedback label="已保存结果" {...result} />
            {result.value && (
              <RelationshipResult
                onResultReference={
                  showingResult ? onResultReference : undefined
                }
                diagnosticPosition={diagnosticPosition}
                onRunPrior={visibleRun?.status === "succeeded" && visibleRun.predictive?.prior === "not_computed" &&
                  !busy && !canRetry && !predictiveActive(visibleRun)
                  ? () => retryPredictive(visibleRun, "prior") : undefined}
                predictiveProgress={
                  controller.jobs.find(
                    (job) =>
                      job.result_handle === result.value!.id &&
                      job.input_id === result.value!.value.input.input_id &&
                      job.content_result_id === result.value!.value.result_id,
                  )?.predictive
                }
                key={result.value.id}
                result={result.value}
                research={research}
                study={study}
                focus={frozenFocus}
                preparation={originalPreparation.value}
                position={originalPosition}
                requestedPosition={requestedReading}
                returnTo={study.context.continuity?.return_to}
              />
            )}
          </>
        )}
        {!resultHandle && inputJob && inputId && (
          <details aria-label="冻结数值输入">
            <summary>已准备的分析输入与来源</summary>
            <ReadFeedback label="数值输入" {...input} />
            {input.value && (
              <>
                <p>
                  比较{" "}
                  {input.value.value.outcome.name ??
                    input.value.value.outcome.variable_id}{" "}
                  的事件与补集，和{" "}
                  {input.value.value.measurements
                    .filter(
                      (m) =>
                        m.variable_id !==
                        input.value!.value.outcome.variable_id,
                    )
                    .map((m) => m.name)
                    .join("、")}{" "}
                  的关联。
                </p>
                <ResearchElement
                  researchId={research}
                  label="实际分析输入"
                  detail={input.value.value.input_id}
                  reference={{
                    kind: "input",
                    input_job_id: input.value.job.id,
                    input_id: input.value.value.input_id,
                  }}
                />
                {!input.value.current_specification_matches && (
                  <p className="relationship-stale">
                    模型规格已变化；此输入保留原范围和参数。
                  </p>
                )}
                <details>
                  <summary>输入、参数与来源明细</summary>
                  <RelationshipInputSummary input={input.value.value} />
                  <div className="relationship-actions">
                    <button
                      onClick={() =>
                        setReading({
                          kind: "measurement",
                          variable: input.value!.value.outcome.variable_id,
                        })
                      }
                    >
                      Y 原定义与代码
                    </button>
                    {predictorIds(input.value.plan.specification).map(
                      (variable) => (
                        <button
                          key={variable}
                          onClick={() =>
                            setReading({ kind: "measurement", variable })
                          }
                        >
                          X 原定义与代码
                          {` · ${variableNames?.[variable] ?? variable}`}
                        </button>
                      ),
                    )}
                    <button
                      onClick={() => setReading({ kind: "contributions" })}
                    >
                      浏览原贡献
                    </button>
                  </div>
                </details>
              </>
            )}
          </details>
        )}
        {reading && inputJob && inputId && (
          <RelationshipReading
            key={JSON.stringify([inputJob, inputId, reading, requestedReading])}
            research={research}
            inputJob={inputJob}
            inputId={inputId}
            target={reading}
            study={study}
            focus={frozenFocus}
            preparation={originalPreparation.value}
            position={originalPosition}
            returnTo={
              study.context.continuity?.return_to ??
              (frozenFocus
                ? {
                    kind: "relationship",
                    focus: frozenFocus,
                    mode: "input",
                    offset: 0,
                    limit: 20,
                    scroll: study.context.analysis_scroll ?? 0,
                  }
                : undefined)
            }
            close={() => setReading(undefined)}
          />
        )}
      </div>
    </section>
  );
}
