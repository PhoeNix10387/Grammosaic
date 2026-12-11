import { taskProgress, useGroupProgress } from "../analysis/groupProgress";
import { useEffect, useId, useRef, useState, type MouseEvent } from "react";
import { flushSync } from "react-dom";
import type { components } from "../../shared/api/generated";
import type { CodeRunSummary } from "../../shared/api/code";
import type { RelationshipJob } from "../../shared/api/relationships";
import {
  researchActionsApi,
  type ResearchQuestion,
} from "../../shared/api/researchActions";
import type { Study } from "../../shared/study";
import { predictiveActive } from "../analysis/useRelationships";
import {
  assistantPhase,
  interimActivityEvents,
  savedWorkOnFailure,
  type AssistantEventState,
} from "./AssistantActivity";
import { FloatingWorkHud } from "./FloatingWorkHud";
import { ResearchMarkdown } from "./ResearchMarkdown";
import { activeTask, comparisonDeliveryLabel, labels, readableWorkLabel, type Event, type Task } from "./taskState";
import "./research-work-status.css";

type Delegation = components["schemas"]["ResearchDelegation"];
type Preparation = components["schemas"]["PreparationOut"];

// Creation order describes the discussion sequence. An older task's later stop
// or failure update must not replace the continuation that superseded it.
function newest<T extends { created_at: string }>(items: T[]) {
  return items.reduce<T | undefined>((latest, item) => {
    if (!latest) return item;
    const at = Date.parse(item.created_at);
    const previous = Date.parse(latest.created_at);
    return !Number.isFinite(at) || !Number.isFinite(previous) || at >= previous
      ? item
      : latest;
  }, undefined);
}

const liveTask = (task: Task) =>
  ["queued", "running", "stopping"].includes(task.status);

function workerPhase(task: Task) {
  const review = task.worker?.review;
  if (review && typeof review === "object" && "subject" in review && review.subject === "report") {
    if (task.status === "queued") return "报告独立审阅排队中";
    if (task.status === "stopping") return "报告独立审阅正在停止";
    return "正在独立审阅报告";
  }
  if (task.status === "queued") return "研究子任务排队中";
  if (task.status === "stopping") return "研究子任务正在停止";
  return "研究子任务进行中";
}

export function selectCurrentTask(tasks: Task[], delegations: Delegation[]) {
  tasks = tasks.filter((task) => !task.worker);
  const executing = tasks.filter((item) => item.status === "running" || item.status === "stopping");
  const inProgress = newest(executing.filter((item) => item.origin === "user")) ?? newest(executing);
  if (inProgress) return inProgress;
  const superseded = new Set(
    tasks.flatMap((task) => (task.parent_id ? [task.parent_id] : [])),
  );
  for (const delegation of delegations) {
    if (
      !delegation.task_id ||
      !tasks.some((task) => task.id === delegation.task_id)
    )
      continue;
    const current = tasks.find((task) => task.id === delegation.task_id)!;
    for (const task of tasks) {
      if (
        task.id !== current.id &&
        task.delegation_id === delegation.id &&
        Date.parse(task.created_at) <= Date.parse(current.created_at)
      )
        superseded.add(task.id);
    }
  }
  const current = tasks.filter((task) => !superseded.has(task.id));
  return (
    newest(current.filter(liveTask)) ??
    newest(current.filter(activeTask)) ??
    newest(current)
  );
}

// Only saved relationships retire prior work; dates and matching titles do not.
function retiredWorker(item: Task, workers: Task[]) {
  return (
    !!item.worker_continuation_task_id ||
    !!item.review_resolution ||
    workers.some(
      (next) =>
        next.id !== item.id &&
        next.status === "succeeded" &&
        next.worker?.review &&
        typeof next.worker.review === "object" &&
        (next.worker.review as Record<string, unknown>).retry_of === item.id,
    )
  );
}

function latestMessage(task: Task | undefined, events: Event[]) {
  if (task?.result?.text?.trim()) return task.result.text;
  for (const event of interimActivityEvents(task, events).reverse()) {
    if (event.kind !== "model_completed" || !Array.isArray(event.data.messages))
      continue;
    const message = [...event.data.messages]
      .reverse()
      .find((value) => typeof value === "string" && value.trim());
    if (typeof message === "string") return message;
  }
  return "";
}

function backgroundStatus(
  delegation: Delegation | undefined,
  jobs: RelationshipJob[],
  preparations: Preparation[],
  continuing: boolean,
) {
  const waiting = delegation?.waiting;
  if (!waiting) return undefined;
  const label = { preparation: "资料准备", input: "分析输入", run: "分析计算" }[
    waiting.kind
  ];
  const work = (waiting.kind === "preparation" ? preparations : jobs).find(
    (value) =>
      value.id === waiting.id && value.generation === waiting.generation,
  );
  if (!work) return { text: `${label}状态尚未读取，尚不能确认完成` };
  if (work.status === "queued" || work.status === "running")
    return {
      status: work.status,
      text: `后台${label}${work.status === "queued" ? "排队中" : "进行中"}`,
    };
  const next = continuing ? "" : "，等待研究接续";
  const state = {
    ready: `已就绪${next}`,
    succeeded: `已完成${next}`,
    failed: "失败",
    stopped: "已停止",
    interrupted: "已中断",
  }[work.status];
  const problem = work.status === "failed" || work.status === "interrupted";
  const brief = `${problem || work.status === "stopped" ? "后台" : ""}${label}${state}`;
  return {
    status: work.status,
    problem,
    brief,
    text: `${brief}${problem && work.error ? `：${work.error}` : ""}`,
  };
}

function taskSummary(
  task: Task | undefined,
  delegation: Delegation | undefined,
  backgroundKnown = false,
) {
  if (task?.status === "queued")
    return task.origin === "host_continuation"
      ? "研究任务排队中"
      : "已收到请求，正在排队";
  if (task?.status === "running") return labels.running;
  if (task?.status === "stopping") return "研究任务正在停止";
  if (task?.status === "failed") return "研究任务失败，尚未完成";
  if (task?.status === "interrupted") return "研究任务已中断";
  if (task?.status === "stale") return "研究输入已变化，原任务未接续";
  if (task?.status === "waiting_for_input") return "等待补充回答";
  if (task?.status === "stopped") return "研究任务已停止";
  if (delegation?.status === "completed")
    return delegation.deliverable === "research" ? "研究已交付" : "本段已完成";
  if (delegation?.status === "failed") return "研究委托失败，尚未完成";
  if (delegation?.status === "interrupted") return "研究委托已中断";
  if (delegation?.status === "stopped") return "研究委托已停止";
  if (delegation?.status === "needs_input") return "等待补充回答";
  if (task?.result?.disposition === "blocked") return "研究遇到阻碍，尚未完成";
  if (task?.result?.report_review_wait) return "报告草稿已保存，等待独立审阅";
  if (task?.result?.disposition === "wait_background")
    return backgroundKnown ? "等待后台工作，完成后继续" : "等待后台反馈接续";
  if (task?.result?.disposition === "answer" && delegation?.status === "active")
    return "本次答复已完成，研究尚未结束";
  if (
    task?.status === "succeeded" &&
    task.result?.disposition !== "wait_researcher"
  )
    return "本段已完成";
  if (delegation?.waiting) return "研究等待后台工作接续";
  if (delegation && ["active", "delivering"].includes(delegation.status))
    return "研究尚未交付，等待接续";
  return task ? labels[task.status] : "暂无研究工作记录";
}

const jobLabels = {
  input: "准备分析输入",
  run: "拟合模型",
  inclusion: "计算纳入分析",
};

const postprocessingLabels = {
  loo: "计算留一预测评分",
  probability: "计算类别概率",
  ess: "计算局部 ESS",
  predictive: "运行预测检查",
};

function jobActivity(job: RelationshipJob) {
  const hasResult =
    job.kind === "run" &&
    !!job.input_job_id &&
    !!job.input_id &&
    !!job.result_handle &&
    !!job.content_result_id;
  const prior = job.predictive?.prior === "running";
  const posterior = job.predictive?.posterior === "running";
  const work = prior && posterior ? "运行先验与后验预测检查"
    : prior ? "运行先验预测检查"
    : posterior ? "运行后验预测检查"
    : job.ess_status === "running"
      ? postprocessingLabels.ess
      : job.postprocessing_stage && job.status === "running"
        ? postprocessingLabels[job.postprocessing_stage]
        : jobLabels[job.kind];
  return {
    key: `job:${job.id}`,
    title: undefined,
    status: job.status === "queued" ? "queued" : "running",
    text:
      job.status === "queued"
        ? `${work}排队中`
        : `${hasResult ? "拟合结果可读 · " : ""}正在${work}`,
  } as const;
}

export type ResearchWorkStatusProps = {
  usagePaused?: boolean;
  usagePauseReason?: string;
  discussionVisible?: boolean;
  submitting?: boolean;
  connectionError?: string;
  onStopTask?: (task: Task) => void | Promise<unknown>;
  onContinueTask?: (task: Task) => void | Promise<unknown>;
  onResumeDelegation?: (delegationId: string) => void | Promise<unknown>;
  stopDisabled?: boolean;
  study: Study;
  task?: Task;
  tasks: Task[];
  workerTasks?: Task[];
  jobs: RelationshipJob[];
  preparations?: Preparation[];
  codeRuns?: CodeRunSummary[];
  activity: AssistantEventState;
  onOpenTask: (taskId: string, questionId?: string) => void;
};

/** Research-wide work summary with the original discussion and records on demand. */
export function ResearchWorkStatus({
  usagePaused = false,
  usagePauseReason,
  discussionVisible = false,
  submitting = false,
  connectionError,
  onStopTask,
  onContinueTask,
  onResumeDelegation,
  stopDisabled = false,
  study,
  task,
  tasks,
  workerTasks = [],
  jobs,
  preparations = [],
  codeRuns = [],
  activity,
  onOpenTask,
}: ResearchWorkStatusProps) {
  const research = study.server.id;
  const questionListId = useId();
  const detailsId = useId();
  const [workerDetail, setWorkerDetail] = useState<string>();
  const [attempt, setAttempt] = useState(0);
  const [detailsFor, setDetailsFor] = useState<string>();
  const detailsOrigin = useRef<HTMLButtonElement>(null);
  const [stopRequest, setStopRequest] = useState<{
    key: string;
    pending: boolean;
    error?: string;
  }>();
  const [continueRequest, setContinueRequest] = useState<{
    key: string;
    pending: boolean;
    error?: string;
  }>();
  const detailsOpen = detailsFor === research;
  const openDetails = (event: MouseEvent<HTMLButtonElement>) => {
    detailsOrigin.current = event.currentTarget;
    setDetailsFor(research);
  };
  const closeDetails = (restoreFocus: boolean) => {
    setDetailsFor(undefined);
    if (restoreFocus) detailsOrigin.current?.focus({ preventScroll: true });
  };
  const openDiscussion = (taskId: string, questionId?: string) => {
    if (detailsOpen) flushSync(() => closeDetails(false));
    if (questionId) onOpenTask(taskId, questionId);
    else onOpenTask(taskId);
  };
  const [questions, setQuestions] = useState<{
    research: string;
    value: ResearchQuestion[];
    error: boolean;
  }>();
  const taskVersion = JSON.stringify(
    tasks.map((item) => [
      item.id,
      item.generation,
      item.status,
      item.updated_at,
    ]),
  );
  // The endpoint is authoritative about whether a question still accepts a
  // reply. Read on saved changes; do not create a second action scheduler.
  useEffect(() => {
    const controller = new AbortController();
    void researchActionsApi.questions(research, controller.signal).then(
      (value) => {
        if (controller.signal.aborted) return;
        if (
          !Array.isArray(value) ||
          value.some((question) => question.research_id !== research)
        ) {
          setQuestions((old) => ({
            research,
            value: old?.research === research ? old.value : [],
            error: true,
          }));
          return;
        }
        setQuestions({ research, value, error: false });
      },
      () => {
        if (!controller.signal.aborted)
          setQuestions((old) => ({
            research,
            value: old?.research === research ? old.value : [],
            error: true,
          }));
      },
    );
    return () => controller.abort();
  }, [research, study.server.version, taskVersion, attempt]);
  const knownQuestions =
    questions?.research === research ? questions.value : [];
  const questionError = questions?.research === research && questions.error;
  const pending = questionError ? [] : knownQuestions;
  const workUnknown = !!(connectionError || activity.error);
  const currentDelegation =
    (study.server.delegations ?? []).find(
      (value) => value.id === task?.delegation_id || value.task_id === task?.id,
    ) ?? (!task ? newest(study.server.delegations ?? []) : undefined);
  const foreground = task && liveTask(task) ? task : undefined;
  const phase = foreground && assistantPhase(foreground, activity.events, {
    materials: Object.fromEntries((study.server.materials ?? []).map(item => [item.id, item.name])),
  });
  const queuedQuestion = foreground?.status === "running" && tasks.find(
    (item) => item.origin === "user" && !item.worker && item.status === "queued",
  );
  const background = backgroundStatus(
    currentDelegation,
    jobs,
    preparations,
    !!foreground,
  );
  const associatedInputs = new Set(
    preparations
      .filter(
        (value) =>
          value.id === currentDelegation?.preparation_job_id ||
          (currentDelegation?.waiting?.kind === "preparation" &&
            value.id === currentDelegation.waiting.id &&
            value.generation === currentDelegation.waiting.generation),
      )
      .flatMap((value) => [
        value.analysis_input_job_id,
        ...(value.comparison_input_job_ids ?? []),
      ])
      .filter((id): id is string => !!id),
  );
  const readyInputs = jobs.filter(
    (job) =>
      associatedInputs.has(job.id) &&
      job.kind === "input" &&
      job.status === "ready",
  );
  const message = latestMessage(task, activity.events);
  const savedOnFailure = savedWorkOnFailure(task, activity.events);
  const taskFailure =
    task && ["failed", "interrupted", "stale"].includes(task.status);
  const delegationProblem =
    !foreground &&
    task?.status !== "waiting_for_input" &&
    (currentDelegation?.status === "failed" ||
      currentDelegation?.status === "interrupted");
  const stopped =
    task?.status === "stopped" ||
    (!foreground && currentDelegation?.status === "stopped");
  const sharedProgress = taskProgress(useGroupProgress(), task);
  const groupSummary = comparisonDeliveryLabel(task);
  const waitingForExpert =
    task?.status === "waiting_for_input" ||
    (!foreground && currentDelegation?.status === "needs_input");
  const runningJobs = jobs.filter(
    (job) =>
      ["queued", "running"].includes(job.status) ||
      predictiveActive(job) ||
      job.ess_status === "running",
  );
  const runningPreparations = preparations.filter((value) =>
    ["queued", "running"].includes(value.status),
  );
  const runningCode = codeRuns.filter((value) =>
    ["queued", "running"].includes(value.status),
  );
  const mainLineage = new Set<string>();
  let ancestor = task;
  while (ancestor && !mainLineage.has(ancestor.id)) {
    mainLineage.add(ancestor.id);
    ancestor = tasks.find((item) => item.id === ancestor?.parent_id);
  }
  const belongsToCurrent = (item: Task) => {
    const delegation = item.delegation_id ?? item.worker?.delegation_id;
    if (delegation && currentDelegation)
      return delegation === currentDelegation.id;
    const parent = item.worker?.parent_task_id ?? item.parent_id;
    return typeof parent !== "string" || mainLineage.has(parent);
  };
  const currentWorkers = workerTasks.filter(
    (item) =>
      belongsToCurrent(item) &&
      !retiredWorker(item, workerTasks) &&
      !(item.worker_consumed_by && !item.worker?.review),
  );
  const historicalWorkers = workerTasks.filter(
    (item) => !currentWorkers.includes(item),
  );
  const runningWorkers = workerTasks.filter(
    (item) => liveTask(item) && !retiredWorker(item, workerTasks),
  );
  const failureReasons = [
    ...new Set(
      [
        taskFailure ? task?.error?.trim() : undefined,
        delegationProblem && currentDelegation?.status === "failed"
          ? currentDelegation.feedback?.trim()
          : undefined,
      ].filter((value): value is string => !!value),
    ),
  ];
  const backgroundWork = [
    ...runningJobs.map(jobActivity),
    ...runningPreparations.map((item) => ({
      key: `preparation:${item.id}`,
      title: undefined,
      status: item.status,
      text: item.status === "queued" ? "资料准备排队中" : "正在准备资料",
    })),
    ...runningCode.map((item) => ({
      key: `code:${item.id}`,
      title: item.title,
      status: item.status,
      text: item.status === "queued" ? "代码排队中" : "正在执行代码",
    })),
    ...runningWorkers.map((item) => ({
      key: `worker:${item.id}`,
      title:
        typeof item.worker?.title === "string"
          ? item.worker.title
          : item.question,
      status: item.status,
      text: workerPhase(item),
    })),
  ];
  const backgroundCount = backgroundWork.length;
  const backgroundStopped = background?.status === "stopped";
  const summary = groupSummary ?? (task?.status === "succeeded" && ["answer", "deliver"].includes(task.result?.disposition ?? "")
    ? sharedProgress?.label : undefined) ?? taskSummary(
    task,
    currentDelegation,
    background?.status === "queued" || background?.status === "running",
  );
  const backgroundDeterminesSummary =
    background &&
    (backgroundStopped || background.problem) &&
    !foreground &&
    !taskFailure &&
    !delegationProblem &&
    !stopped &&
    !waitingForExpert;
  const boundBackground = currentDelegation?.waiting;
  const boundWork = backgroundWork.find(
    (item) =>
      item.key ===
        `${boundBackground?.kind === "preparation" ? "preparation" : "job"}:${boundBackground?.id}` &&
      (background?.status === "queued" || background?.status === "running"),
  );
  const activeBackground =
    boundWork ??
    backgroundWork.find((item) => item.status === "running") ??
    backgroundWork.at(0);
  const taskWarning =
    task?.status === "interrupted" ||
    (delegationProblem && currentDelegation?.status === "interrupted")
      ? "任务已中断"
      : task?.status === "stale"
        ? "输入已变化"
        : taskFailure || delegationProblem
          ? "任务失败"
          : "";
  const backgroundWarning =
    !foreground && (background?.problem || backgroundStopped)
      ? background?.brief
      : undefined;
  const pendingSubmission = submitting && !foreground;
  const foregroundSummary = phase?.event && foreground?.status === "running"
    ? phase.label
    : foreground?.status === "running" &&
        foreground.background_delivery &&
        currentDelegation?.deliverable === "analysis_result"
      ? "正在解释已保存的拟合结果"
      : summary;
  const activePhase = phase?.event && foreground?.status === "running" &&
    ["model_progress", "tool_started", "tool_completed", "code_work"].includes(phase.event.kind);
  const primary = workUnknown
    ? "暂时无法确认工作状态"
    : pendingSubmission
      ? "正在确认发送"
      : groupSummary && !pending.some(question => question.blocking) && !stopped
        ? groupSummary
      : foreground
        ? (!activePhase && !discussionVisible && readableWorkLabel(foreground)) || foregroundSummary
        : taskWarning ||
          (task?.result?.report_review_wait ? summary : undefined) ||
          activeBackground?.text || backgroundWarning || summary;
  const state = workUnknown
    ? "unknown"
    : pendingSubmission
      ? "queued"
      : (foreground?.status === "running" && phase && !phase.active
          ? "waiting"
          : foreground?.status ??
        (taskWarning ? "failed" : activeBackground?.status) ??
        (background?.problem || task?.result?.disposition === "blocked"
          ? "failed"
          : stopped || backgroundStopped
            ? "stopped"
            : waitingForExpert ||
                pending.some((question) => question.blocking) ||
                task?.result?.disposition === "wait_researcher" ||
                task?.result?.disposition === "wait_background" ||
                (currentDelegation?.waiting &&
                  currentDelegation.status !== "completed")
              ? "waiting"
              : task?.status === "succeeded" ||
                  currentDelegation?.status === "completed"
                ? "completed"
                : "idle"));
  const workTitle =
    workUnknown || pendingSubmission
      ? undefined
      : foreground
        ? foreground.origin === "host_continuation"
          ? undefined
          : foreground.question
        : taskWarning
          ? undefined
          : (activeBackground?.title ??
            (task?.status === "succeeded" && !taskWarning && !backgroundWarning
              ? task.result?.data_overview
                ? "材料概览"
                : task.result?.candidate_groups?.length
                  ? "变量候选"
                  : task.result?.result_interpretations?.length
                    ? "结果解释"
                    : undefined
              : undefined));
  const lastSavedAt = [
    task?.updated_at,
    activity.events.at(-1)?.at,
    ...jobs.map((job) => job.updated_at),
    ...preparations.map((item) => item.updated_at),
    ...workerTasks.map((item) => item.updated_at),
    ...codeRuns.map((item) => item.finished_at ?? item.created_at),
  ]
    .filter((at): at is string => !!at && Number.isFinite(Date.parse(at)))
    .sort()
    .at(-1);
  const lastUpdatedAt = connectionError
    ? lastSavedAt
    : (activity.lastUpdatedAt ?? lastSavedAt);
  const recoveryLabel =
    task?.status === "failed"
      ? "重试"
      : task?.status === "interrupted" || task?.status === "stopped"
        ? "继续"
        : undefined;
  const resumeDelegation =
    task?.status === "stopped" &&
    currentDelegation?.deliverable === "research" &&
    currentDelegation.status === "stopped" &&
    currentDelegation.task_id === task.id
      ? currentDelegation.id
      : undefined;
  const continueTask =
    onContinueTask &&
    !(task?.status === "stopped" && task.background_delivery) &&
    !(
      currentDelegation?.deliverable === "research" &&
      (currentDelegation.status === "stopped" ||
        currentDelegation.status === "completed" ||
        currentDelegation.task_id !== task?.id)
    );
  const canContinue =
    !usagePaused && recoveryLabel &&
    !workUnknown &&
    !pendingSubmission &&
    (resumeDelegation ? onResumeDelegation : continueTask);
  const continueKey =
    canContinue && task
      ? JSON.stringify([research, task.id, task.generation])
      : undefined;
  const recovery =
    continueKey && continueRequest?.key === continueKey
      ? continueRequest
      : undefined;
  const continueWork = async () => {
    if (!continueKey || !task || stopDisabled || recovery?.pending)
      return;
    setContinueRequest({ key: continueKey, pending: true });
    try {
      if (resumeDelegation) await onResumeDelegation?.(resumeDelegation);
      else await onContinueTask?.(task);
      setContinueRequest((previous) =>
        previous?.key === continueKey ? undefined : previous,
      );
    } catch (error) {
      setContinueRequest((previous) =>
        previous?.key === continueKey
          ? {
              key: continueKey,
              pending: false,
              error: error instanceof Error ? error.message : String(error),
            }
          : previous,
      );
    }
  };
  const stopTarget =
    (phase?.event && ["result", "error", "stopped"].includes(phase.event.kind)
      ? undefined
      : foreground) ??
    (task?.status === "waiting_for_input" ? task : undefined) ??
    runningWorkers.find(
      (item) => activeBackground?.key === `worker:${item.id}`,
    );
  const stopKey = stopTarget
    ? JSON.stringify([research, stopTarget.id, stopTarget.generation])
    : undefined;
  const stop =
    stopTarget?.status !== "stopping" && stopRequest?.key === stopKey
      ? stopRequest
      : undefined;
  const showStop = stopTarget && stopTarget.status !== "stopping" && onStopTask;
  const stopWork = async () => {
    if (!showStop || !stopKey || stop?.pending || stopDisabled) return;
    setStopRequest({ key: stopKey, pending: true });
    try {
      await onStopTask(stopTarget);
      setStopRequest((previous) =>
        previous?.key === stopKey ? undefined : previous,
      );
    } catch (error) {
      setStopRequest((previous) =>
        previous?.key === stopKey
          ? {
              key: stopKey,
              pending: false,
              error: error instanceof Error ? error.message : String(error),
            }
          : previous,
      );
    }
  };
  const secondaryWarning =
    !workUnknown && !submitting && !foreground && activeBackground
      ? backgroundWarning || (stopped ? summary : undefined)
      : undefined;
  const secondaryWork =
    !workUnknown && !submitting && !foreground && taskWarning
      ? activeBackground?.text
      : undefined;
  const mainSummary = (
    <>
      {usagePaused && !activeBackground && !foreground && !workUnknown
        ? [groupSummary, usagePauseReason === "usage-unavailable" ? "调用用量待核对，助手已暂停" : "助手已达用量上限，已暂停"].filter(Boolean).join("，")
        : primary}
      {workUnknown && lastUpdatedAt && (
        <>
          {" "}
          · 上次更新{" "}
          <time dateTime={lastUpdatedAt}>
            {new Date(lastUpdatedAt).toLocaleTimeString([], {
              hour: "2-digit",
              minute: "2-digit",
              second: "2-digit",
            })}
          </time>
        </>
      )}
    </>
  );
  const extraStatus = [
    submitting && foreground ? "正在确认发送" : "",
    queuedQuestion ? "你的消息已收到，等待接续" : "",
    pending.length ? `有 ${pending.length} 项待回答` : "",
    questionError ? "待答状态待确认" : "",
    secondaryWarning,
    secondaryWork,
    stop?.error ? "停止未确认" : "",
  ].filter(Boolean);
  const compactAttention = !!(
    pending.length ||
    questionError ||
    secondaryWarning ||
    stop?.error
  );
  const details = detailsOpen && (
    <div className="research-work-details-body">
      <p role="status">
        {workUnknown
          ? primary
          : queuedQuestion
            ? `等待接续：${queuedQuestion.question}`
          : backgroundDeterminesSummary
            ? background.text
            : foreground
              ? foregroundSummary
              : summary}
      </p>
      {knownQuestions.length > 0 && (
        <div
          className="research-work-questions"
          role="group"
          aria-label={questionError ? "上次读取的问题" : "待回答的研究问题"}
        >
          <strong>
            {questionError ? "上次读取的问题" : `有 ${pending.length} 项待回答`}
          </strong>
          <ul>
            {knownQuestions.map((question) => (
              <li key={question.id}>
                <p id={`${questionListId}-${question.id}`}>
                  {question.question}
                </p>
                {!questionError && (
                  <button
                    type="button"
                    aria-describedby={`${questionListId}-${question.id}`}
                    onClick={() =>
                      openDiscussion(question.origin.task_id, question.id)
                    }
                  >
                    {question.blocking ? "回答此问题" : "补充意见（可稍后）"}
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {connectionError && <p role="alert">{connectionError}</p>}
      {stop?.error && <p role="alert">停止未确认。{stop.error}</p>}
      {recovery?.error && (
        <p role="alert">{recoveryLabel}失败。{recovery.error}</p>
      )}
      {task?.result?.disposition === "blocked" && task.result.reason && (
        <p>{task.result.reason}</p>
      )}
      {failureReasons.map((reason) => (
        <p role="alert" key={reason}>
          {reason}
        </p>
      ))}
      {savedOnFailure && <p>{savedOnFailure}</p>}
      {background && !backgroundDeterminesSummary && <p>{background.text}</p>}
      {workerTasks.length > 0 && (
        <details
          aria-label="研究子任务"
          className="research-work-workers"
          onToggle={(event) => {
            if (!event.currentTarget.open) setWorkerDetail(undefined);
          }}
        >
          <summary>后台子任务</summary>
          {[
            { title: "当前工作", items: currentWorkers },
            { title: "历史工作与处理", items: historicalWorkers },
          ]
            .filter((group) => group.items.length > 0)
            .map((group) => (
              <section
                key={group.title}
                className="research-work-group"
                aria-label={group.title}
              >
                <h4>{group.title}</h4>
                {group.items.map((item) => (
                  <div key={item.id} className="research-work-card">
                    <button
                      type="button"
                      className="research-work-card-toggle"
                      aria-expanded={workerDetail === item.id}
                      onClick={() =>
                        setWorkerDetail(
                          workerDetail === item.id ? undefined : item.id,
                        )
                      }
                    >
                      {typeof item.worker?.title === "string"
                        ? item.worker.title
                        : item.question}
                      {" · "}
                      {item.worker_continuation_task_id
                        ? "已接续计算"
                        : item.result?.disposition === "wait_background"
                          ? "等待计算"
                          : item.status === "succeeded"
                            ? item.worker_consumed_by
                              ? "助手已读取"
                              : item.worker_completion_task_id
                                ? "已交回原讨论"
                                : "已返回，供助手核对"
                            : labels[item.status]}
                    </button>
                    {workerDetail === item.id && (
                      <div className="research-work-delivery">
                        {typeof item.worker?.title === "string" &&
                          item.worker.title !== item.question && (
                            <p>{item.question}</p>
                          )}
                        {typeof item.result?.worker_output?.summary ===
                          "string" && (
                          <ResearchMarkdown
                            text={item.result.worker_output.summary}
                          />
                        )}
                        {typeof item.error === "string" && item.error && (
                          <p role="alert">{item.error}</p>
                        )}
                        {typeof item.result?.worker_output?.summary !==
                          "string" &&
                          typeof item.reviewer_initial?.summary ===
                            "string" && <p>{item.reviewer_initial.summary}</p>}
                        {Array.isArray(
                          item.result?.worker_output?.review_concerns,
                        ) &&
                          item.result.worker_output.review_concerns.map(
                            (concern, index) => {
                              if (
                                !concern ||
                                typeof concern !== "object" ||
                                Array.isArray(concern)
                              )
                                return null;
                              return (
                                <div key={index}>
                                  {typeof concern.question === "string" && (
                                    <p>{concern.question}</p>
                                  )}
                                  {typeof concern.possible_answer_change ===
                                    "string" && (
                                    <p>{concern.possible_answer_change}</p>
                                  )}
                                </div>
                              );
                            },
                          )}
                        {typeof item.review_resolution?.summary ===
                          "string" && (
                          <p>已处理：{item.review_resolution.summary}</p>
                        )}
                      </div>
                    )}
                  </div>
                ))}
              </section>
            ))}
        </details>
      )}
      {!!readyInputs.length && currentDelegation?.status !== "completed" && (
        <p>当前准备的分析输入：{readyInputs.length} 项已就绪。</p>
      )}
      {backgroundCount > 0 && (
        <div aria-label="后台工作">
          <p>
            后台工作：
            {[
              runningPreparations.length
                ? `${runningPreparations.length} 项资料准备`
                : "",
              runningJobs.length ? `${runningJobs.length} 项分析／检查` : "",
              runningCode.length ? `${runningCode.length} 项代码执行` : "",
              runningWorkers.length
                ? `${runningWorkers.length} 项资料核查／计算子任务`
                : "",
            ]
              .filter(Boolean)
              .join("、")}
            。
          </p>
          <ul>
            {backgroundWork.map((item) => (
              <li key={item.key}>
                {item.key.startsWith("code:") || item.key.startsWith("worker:")
                  ? `${item.title} · ${item.text}`
                  : item.text}
              </li>
            ))}
          </ul>
        </div>
      )}
      {activity.error && task && (
        <p role="alert">
          暂时无法读取工作进展；已收到的说明仍保留。
          <button type="button" onClick={activity.retry}>
            重试读取进展
          </button>
        </p>
      )}
      {message && (
        <div className="research-work-message" aria-label="最新助手说明">
          <ResearchMarkdown text={message} />
        </div>
      )}
      {questionError && (
        <p role="alert">
          暂时无法核对待回答的问题；不能确认是否仍有未答问题。
          <button
            type="button"
            onClick={() => setAttempt((value) => value + 1)}
          >
            重试读取问题
          </button>
        </p>
      )}
    </div>
  );
  if (state === "idle" && !task && !currentDelegation && !background &&
      !workerTasks.length && !knownQuestions.length && !questionError && !usagePaused && !groupSummary) {
    return null;
  }
  return (
    <FloatingWorkHud
      state={state}
      compactLabel={[primary, ...extraStatus].join(" · ")}
      compactStatus={
        <>
          {mainSummary}
          {extraStatus.length > 0 && ` · ${extraStatus.join(" · ")}`}
        </>
      }
      needsAnswer={waitingForExpert || pending.some((q) => q.blocking) || task?.result?.disposition === "wait_researcher"}
      compactAttention={compactAttention}
      detailsId={detailsId}
      onCloseDetails={closeDetails}
      details={details}
    >
      <div className="research-work-primary">
        <span className="research-work-dot" aria-hidden="true" />
        <span className="research-work-summary" role="status">
          {mainSummary}{queuedQuestion && " · 你的消息已收到，等待接续"}
        </span>
        {continueKey && (
          <button
            type="button"
            className="research-work-attention"
            disabled={stopDisabled || recovery?.pending}
            onClick={() => void continueWork()}
          >
            {recovery?.pending ? "正在确认" : recoveryLabel}
          </button>
        )}
        {workUnknown && !lastUpdatedAt && (
          <span className="research-work-note">尚未收到状态</span>
        )}
        {workTitle && (
          <span className="research-work-name" title={workTitle}>
            {workTitle}
          </span>
        )}
      </div>
      <div className="research-work-actions">
        {submitting && foreground && (
          <span role="status" className="research-work-note">
            正在确认发送
          </span>
        )}
        {pending.length > 0 && (
          <button
            type="button"
            className="research-work-attention"
            aria-controls={pending.length > 1 ? detailsId : undefined}
            aria-expanded={pending.length > 1 ? detailsOpen : undefined}
            onClick={
              pending.length === 1
                ? () => openDiscussion(pending[0].origin.task_id, pending[0].id)
                : openDetails
            }
          >
            有 {pending.length} 项待回答
          </button>
        )}
        {questionError && (
          <span className="research-work-note" role="status">
            待答状态待确认
          </span>
        )}
        {secondaryWarning && (
          <span
            className={
              taskWarning || background?.problem
                ? "research-work-failed"
                : undefined
            }
          >
            {secondaryWarning}
          </span>
        )}
        {backgroundCount > 0 && !workUnknown && (
          <span className="research-work-note">
            {secondaryWork ?? `后台 ${backgroundCount} 项`}
          </span>
        )}
        {stop?.error && (
          <span className="research-work-failed" role="alert">
            停止未确认
          </span>
        )}
        {recovery?.error && (
          <span
            className="research-work-failed"
            role="alert"
            title={recovery.error}
          >
            {recoveryLabel}失败
          </span>
        )}
        {showStop && (
          <button
            type="button"
            disabled={stopDisabled || stop?.pending}
            onClick={() => void stopWork()}
          >
            {stop?.pending
              ? "正在确认停止"
              : stopTarget.worker
                ? "停止子任务"
                : activeBackground && !foreground
                  ? "停止讨论"
                  : "停止"}
          </button>
        )}
        <button
          type="button"
          aria-controls={detailsId}
          aria-expanded={detailsOpen}
          onClick={detailsOpen ? () => closeDetails(true) : openDetails}
        >
          工作详情
        </button>
        {task && !discussionVisible && (
          <button type="button" onClick={() => openDiscussion(task.id)}>
            打开对应讨论
          </button>
        )}
      </div>
    </FloatingWorkHud>
  );
}
