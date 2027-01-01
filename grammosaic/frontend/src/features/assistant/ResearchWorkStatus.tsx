import { useEffect, useId, useRef, useState, type MouseEvent } from "react";
import { flushSync } from "react-dom";
import type { components } from "../../shared/api/generated";
import type { PathTarget } from "../../shared/api/workspace";
import { Delegations } from "./Delegations";
import { calculationProgress, calculationState, isCalculationActive, isCalculationFailure } from "../code/runStatus";
import { StopCalculation } from "../code/StopCalculation";
import { CalculationPreview } from "../code/CalculationPreview";
import { published } from "../code/runOutputs";
import type { CodeRunSummary } from "../../shared/api/code";
import {
  researchActionsApi,
  type ResearchQuestion,
} from "../../shared/api/researchActions";
import type { Study } from "../../shared/study";
import { interruptedOriginal } from "./pairedReadings";
import { isReviewCall } from "./researchProgress";
import {
  useAssistantPhase,
  WorkBrief,
  timestamp,
  LastConfirmation,
  AssistantOperationHistory,
  AssistantWebSources,
  interimActivityEvents,
  stageReplies,
  savedWorkOnFailure,
  type AssistantEventState,
} from "./AssistantActivity";
import { Icon, type IconName } from "../../shared/Icon";
import { ResearchMarkdown } from "./ResearchMarkdown";
import {
  activeTask,
  deliveredAnswerText,
  labels,
  readableWorkLabel,
  type Event,
  type Task,
} from "./taskState";
import "./research-work-status.css";

type Delegation = components["schemas"]["ResearchDelegation"];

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

export function selectCurrentTask(tasks: Task[], delegations: Delegation[]) {
  const executing = tasks.filter(
    (item) => item.status === "running" || item.status === "stopping",
  );
  const inProgress =
    newest(executing.filter((item) => item.origin === "user")) ??
    newest(executing);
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

function latestMessage(task: Task | undefined, events: Event[], stage?: ReturnType<typeof stageReplies>[number]) {
  const answer = deliveredAnswerText(task, events);
  if (answer?.trim()) return { text: answer, links: task?.reply_links };
  for (const event of interimActivityEvents(task, events).reverse()) {
    if (event.kind !== "model_completed" || !Array.isArray(event.data.messages))
      continue;
    const message = [...event.data.messages]
      .reverse()
      .find((value) => typeof value === "string" && value.trim());
    if (typeof message === "string") return { text: message, links: undefined };
  }
  return stage?.revision ? undefined : stage;
}

function hasResult(run: CodeRunSummary) {
  return published(run) && !!run.artifacts?.length;
}

function waitingProblem(settled: CodeRunSummary[]) {
  const incomplete = settled.filter((run) => run.status !== "succeeded");
  if (!incomplete.length) return;
  if (incomplete.some((run) => run.interrupted_at))
    return { state: "failed", label: "后台计算已中断" };
  const failed = incomplete.some((run) => isCalculationFailure(run.status));
  return {
    state: failed ? "failed" : "stopped",
    label: settled.some(hasResult)
      ? "部分计算未完成，已有结果可查看"
      : failed ? "后台计算未成功" : "后台计算已停止",
  };
}

function taskSummary(
  task: Task | undefined,
  delegation: Delegation | undefined,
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
  if (delegation?.status === "completed") return "研究已交付";
  if (delegation?.status === "failed") return "研究委托失败，尚未完成";
  if (delegation?.status === "interrupted") return "研究委托已中断";
  if (delegation?.status === "stopped") return "研究委托已停止";
  if (delegation?.status === "needs_input") return "等待补充回答";
  if (delegation?.status === "blocked" || task?.result?.disposition === "blocked")
    return "研究遇到阻碍，尚未完成";
  if (task?.result?.disposition === "wait_background")
    return "助手正在等后台结果";
  if (task?.status === "succeeded" && delegation?.status === "active" &&
      delegation.requested_outputs?.includes("report"))
    return "已有阶段成果，研究报告尚未交付";
  if (task?.result?.disposition === "answer" && delegation?.status === "active")
    return "本次答复已完成，研究尚未结束";
  if (
    task?.status === "succeeded" &&
    task.result?.disposition !== "wait_researcher"
  )
    return "本段已完成";
  if (delegation?.status === "waiting") return "助手正在等后台结果";
  if (delegation && ["active", "delivering"].includes(delegation.status))
    return "研究尚未交付，等待接续";
  return task ? labels[task.status] : "暂无研究工作记录";
}

export type ResearchWorkStatusProps = {
  visibleDiscussionId?: string;
  submitting?: boolean;
  connectionError?: string;
  onStopTask?: (task: Task) => void | Promise<unknown>;
  onContinueTask?: (task: Task) => void | Promise<unknown>;
  onResumeDelegation?: (delegationId: string) => void | Promise<unknown>;
  stopDisabled?: boolean;
  study: Study;
  task?: Task;
  tasks: Task[];
  codeRuns?: CodeRunSummary[];
  onRefreshRuns?: () => void;
  activity: AssistantEventState;
  onOpenTask: (taskId: string, questionId?: string) => void;
  onOpenProduct?: (target: PathTarget) => void;
};

const statusIcons: Record<string, IconName> = {
  queued: "history", waiting: "pause", stopped: "stop",
  completed: "check", failed: "info", unknown: "info",
};

/** Research-wide work summary with the original discussion and records on demand. */
export function ResearchWorkStatus({
  visibleDiscussionId,
  submitting = false,
  connectionError,
  onStopTask,
  onContinueTask,
  onResumeDelegation,
  stopDisabled = false,
  study,
  task,
  tasks,
  codeRuns = [],
  onRefreshRuns,
  activity,
  onOpenTask,
  onOpenProduct,
}: ResearchWorkStatusProps) {
  const research = study.server.id;
  const questionListId = useId();
  const detailsId = useId();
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
  const delegations = study.server.delegations ?? [];
  const currentDelegation = task
    ? delegations.find((value) => value.id === task.delegation_id || value.task_id === task.id ||
        (value.delivered_reply?.task_id === task.id && value.delivered_reply.generation === task.generation))
    : newest(delegations);
  const foreground = task && liveTask(task) ? task : undefined;
  const phase = useAssistantPhase(foreground, activity.events, {
    materials: Object.fromEntries(
      (study.server.materials ?? []).map((item) => [item.id, item.name]),
    ),
  }, workUnknown);
  const discussionVisible = !!task && visibleDiscussionId === task.id;
  const queuedQuestions = foreground?.status === "running"
    ? tasks.filter(item => item.research_id === foreground.research_id &&
        item.origin === "user" && item.status === "queued")
    : [];
  const queuedQuestion = queuedQuestions[0];
  const awaitingHandoff = foreground && queuedQuestions.some(
    item => interruptedOriginal(item, [foreground]) === foreground,
  );
  const showQueue = queuedQuestion &&
    (queuedQuestions.length > 1 || visibleDiscussionId !== queuedQuestion.id);
  const stage = stageReplies(task, activity.events).at(-1);
  const message = latestMessage(task, activity.events, stage);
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
  const waitingForExpert =
    task?.status === "waiting_for_input" ||
    (!foreground && currentDelegation?.status === "needs_input");
  const expected = new Set(
    task?.result?.delivery?.items
      .filter((item) => item.state === "blocked")
      .flatMap((item) => item.expected_ids ?? []),
  );
  const ownRuns = codeRuns.filter((run) => run.research_id === study.server.id);
  const runningCode = ownRuns.filter((run) => isCalculationActive(run.status));
  const promised = ownRuns.filter((run) => expected.has(run.id));
  const settled = promised.filter((run) => !isCalculationActive(run.status));
  const waitingOnRuns =
    task?.status === "succeeded" &&
    task.result?.disposition === "wait_background" &&
    !foreground;
  const problem = waitingOnRuns ? waitingProblem(settled) : undefined;
  const outcome = problem?.label;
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
  const allBackground = runningCode.every((run) => run.background);
  const workLabel = allBackground ? "后台工作" : "计算进度";
  const workCount = `${allBackground ? "后台" : "计算"} ${runningCode.length} 项`;
  const awaited = waitingOnRuns && promised.length > 0 && promised.length === expected.size
    ? settled.length === expected.size
      ? "本轮等待的计算已完成，等待助手继续"
      : `本轮等待 ${expected.size} 项计算，已完成 ${settled.length} 项`
    : undefined;
  const summary = outcome ?? awaited ?? taskSummary(task, currentDelegation);
  const activeCalculation =
    runningCode.find((item) => item.status === "running") ??
    runningCode.at(0);
  const currentProgress = activeCalculation && calculationProgress(activeCalculation);
  const taskWarning =
    outcome ??
    (task?.status === "interrupted" ||
    (delegationProblem && currentDelegation?.status === "interrupted")
      ? "任务已中断"
      : task?.status === "stale"
        ? "输入已变化"
        : taskFailure || delegationProblem
          ? "任务失败"
          : "");
  const pendingSubmission = submitting && !foreground;
  const foregroundSummary =
    phase?.event && foreground?.status === "running"
      ? phase.label
      : foreground?.status === "running" && foreground.background_delivery
        ? "正在整理后台计算结果"
        : summary;
  const activePhase =
    phase?.event &&
    foreground?.status === "running" &&
    (isReviewCall(phase.event) ||
      ["model_progress", "tool_started", "tool_completed", "code_work"].includes(phase.event.kind));
  const receivedEnd = phase?.event && ["result", "error", "stopped"].includes(phase.event.kind);
  const primary = workUnknown
    ? activeCalculation ? "暂时无法确认助手进度" : "暂时无法确认工作状态"
    : pendingSubmission
      ? "正在确认发送"
      : foreground
        ? (!receivedEnd && !activePhase && !phase?.quietSince &&
            !discussionVisible &&
            readableWorkLabel(foreground)) ||
          foregroundSummary
        : (!discussionVisible && !outcome && !activeCalculation &&
            task?.status === "interrupted" && readableWorkLabel(task)) ||
          taskWarning ||
          currentProgress ||
          summary;
  const state = workUnknown
    ? "unknown"
    : pendingSubmission
      ? "queued"
      : foreground?.status === "running" && phase && (!phase.active || phase.quietSince)
        ? "waiting"
        : (foreground?.status ?? problem?.state ??
          (taskWarning ? "failed" : activeCalculation?.status) ??
          (task?.result?.disposition === "blocked" || currentDelegation?.status === "blocked"
            ? "failed"
            : stopped
              ? "stopped"
              : waitingForExpert ||
                  pending.some((question) => question.blocking) ||
                  task?.result?.disposition === "wait_researcher" ||
                  task?.result?.disposition === "wait_background" ||
                  currentDelegation?.status === "waiting"
                ? "waiting"
                : task?.status === "succeeded" ||
                    currentDelegation?.status === "completed"
                  ? "completed"
                  : "idle"));
  const lastSavedAt = [
    task?.updated_at,
    activity.events.at(-1)?.at,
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
    currentDelegation &&
    currentDelegation.status === "stopped" &&
    currentDelegation.task_id === task.id
      ? currentDelegation.id
      : undefined;
  const continueTask =
    onContinueTask &&
    !(task?.status === "stopped" && task.background_delivery) &&
    !(
      currentDelegation &&
      (currentDelegation.status === "stopped" ||
        currentDelegation.status === "completed" ||
        currentDelegation.task_id !== task?.id)
    );
  const canContinue =
    recoveryLabel &&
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
    if (!continueKey || !task || stopDisabled || recovery?.pending) return;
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
    (receivedEnd ? undefined : foreground) ??
    (task?.status === "waiting_for_input" ? task : undefined);
  const stopKey = stopTarget
    ? JSON.stringify([research, stopTarget.id, stopTarget.generation])
    : undefined;
  const stop =
    stopTarget?.status !== "stopping" && stopRequest?.key === stopKey
      ? stopRequest
      : undefined;
  const showStop = stopTarget && stopTarget.status !== "stopping" && onStopTask;
  const stopDelegation = showStop && currentDelegation?.task_id === stopTarget.id &&
    currentDelegation.id === stopTarget.delegation_id ? currentDelegation.id : undefined;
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
    !workUnknown && !submitting && !foreground && activeCalculation
      ? stopped
        ? summary
        : undefined
      : undefined;
  const secondaryWork =
    !workUnknown && !submitting && !foreground && taskWarning
      ? currentProgress
      : undefined;
  const mainSummary = (
    <>
      {primary}
      {phase?.quietSince && !discussionVisible && (
        <> <LastConfirmation at={phase.quietSince} /></>
      )}
      {workUnknown && lastUpdatedAt && (
        <>
          {" "}
          上次更新{" "}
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
  const queuedLabel = queuedQuestions.length > 1 ? `另有 ${queuedQuestions.length} 条消息排队中`
    : awaitingHandoff ? "追问已排队" : "下一条消息已排队";
  const extraStatus = [
    submitting && foreground ? "正在确认发送" : "",
    showQueue ? queuedLabel : "",
    runningCode.length && !workUnknown ? secondaryWork ?? workCount : "",
    pending.length ? `有 ${pending.length} 项待回答` : "",
    questionError ? "待答状态待确认" : "",
    secondaryWarning,
    stop?.error ? "停止未确认" : "",
  ].filter(Boolean);
  const waitingHere = waitingForExpert && !activeCalculation && pending.find(question =>
    question.origin.task_id === task?.id && question.origin.generation === task?.generation && question.blocking,
  );
  const showSummary = workUnknown || pendingSubmission || receivedEnd || !!showQueue ||
    (!waitingHere && !(discussionVisible && foreground?.status === "running"));
  // The conversation already shows the live operation. Keep the outstanding
  // agreement visible when a readable first answer could look like the end.
  const stageStatus = !showSummary && discussionVisible && foreground?.status === "running" &&
    stage && !awaitingHandoff && currentDelegation?.status !== "completed"
    ? currentDelegation?.requested_outputs?.includes("report")
      ? "阶段答复已发，研究报告待交付"
      : phase?.quietSince ? "阶段答复已发，等待后续进展" : "阶段答复已发，正在继续研究"
    : undefined;
  const discussionStatus = !showSummary && !stageStatus && foreground?.status === "running"
    ? state === "waiting" ? "等待下一步进展" : "本轮处理中"
    : undefined;
  const latest = phase?.progress.latest;
  const connectionAt = phase?.progress.connectionAt;
  const startedAt = foreground?.created_at;
  const openProduct = onOpenProduct && ((target: PathTarget) => {
    flushSync(() => closeDetails(false));
    onOpenProduct(target);
  });
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!detailsOpen) return;
    panel.current?.focus({ preventScroll: true });
    const outside = (event: EventTarget | null) => {
      if (event instanceof Node && !panel.current?.contains(event) && !detailsOrigin.current?.contains(event))
        setDetailsFor(undefined);
    };
    const click = (event: PointerEvent) => outside(event.target);
    const focus = (event: FocusEvent) => outside(event.target);
    document.addEventListener("pointerdown", click);
    document.addEventListener("focusin", focus);
    return () => {
      document.removeEventListener("pointerdown", click);
      document.removeEventListener("focusin", focus);
    };
  }, [detailsOpen]);

  const label = [stageStatus ?? discussionStatus ?? primary, ...extraStatus].join("，");
  // Only a change of task outcome or attention needed should show a notice.
  // Heartbeats and progress updates still update the button description.
  const milestone = JSON.stringify([
    research, task?.id, task?.generation, task?.status, outcome,
    pending.map(q => q.id), workUnknown, !!questionError,
  ]);
  const inProgress = !!(foreground || activeCalculation || pendingSubmission || waitingOnRuns);
  const previous = useRef({milestone, research, inProgress});
  const [notice, setNotice] = useState<string>();
  useEffect(() => {
    const prior = previous.current;
    previous.current = {milestone, research, inProgress};
    if (prior.milestone === milestone) return;
    // Opening an existing study can load an already delivered answer after its shell.
    const alreadyDone = state === "completed" && (prior.research !== research || !prior.inProgress);
    if (detailsOpen || (!pending.length && !workUnknown && !questionError && !outcome &&
        (alreadyDone || discussionVisible || state === "running" || state === "queued"))) {
      setNotice(undefined);
      return;
    }
    setNotice(milestone);
  }, [milestone, research, inProgress, detailsOpen, pending.length, workUnknown, questionError,
      outcome, discussionVisible, state]);
  useEffect(() => {
    if (!notice) return;
    if (detailsOpen) {
      setNotice(undefined);
      return;
    }
    const timeout = window.setTimeout(() => setNotice(undefined), 4500);
    return () => window.clearTimeout(timeout);
  }, [notice, detailsOpen]);

  const details = detailsOpen && (
    <div className="research-work-details-body">
      <div className="research-work-actions">
        {continueKey && !(discussionVisible && task?.status === "failed") && (
          <button
            type="button"
            className="research-work-attention"
            title={task?.status === "failed" ? "重新尝试未完成的请求，保留已保存的成果" : "接着处理未完成的请求"}
            disabled={stopDisabled || recovery?.pending}
            onClick={() => void continueWork()}
          >
            {recovery?.pending ? "正在确认" : recoveryLabel}
          </button>
        )}
        {task && !discussionVisible && (
          <button type="button" onClick={() => openDiscussion(task.id)}>
            打开对应讨论
          </button>
        )}
        {showStop && (
          <button
            type="button"
            title={stopDelegation
              ? "停止此委托及其后台计算，保留已保存的成果" + (queuedQuestion ? "，排队的消息仍会处理" : "")
              : queuedQuestion ? "停止当前任务，保留已保存的成果，排队的消息仍会处理"
              : stopTarget.status === "waiting_for_input" ? "结束这轮等待，已有成果仍可查看"
              : "停止当前讨论任务，保留已保存的成果"}
            disabled={stopDisabled || stop?.pending}
            onClick={() => void stopWork()}
          >
            {stop?.pending
              ? "正在确认停止"
              : awaitingHandoff ? "停止原任务"
              : queuedQuestion ? "停止当前任务"
              : activeCalculation && !foreground
                ? "停止讨论"
                : "停止"}
          </button>
        )}
      </div>
      <p role="status">
        {workUnknown
          ? mainSummary
          : queuedQuestion
            ? `等待接续：${queuedQuestion.question}`
            : foreground
              ? foregroundSummary
              : summary}
      </p>
      {phase && !queuedQuestion && !discussionVisible && (
        <WorkBrief progress={phase.progress} onOpenProduct={openProduct} />
      )}
      {foreground && !discussionVisible && foreground.origin !== "host_continuation" && (
        <p className="research-work-request">{foreground.question}</p>
      )}
      {(latest || connectionAt || startedAt) && (
        <div className="research-work-times">
          {startedAt && Number.isFinite(Date.parse(startedAt)) && (
            <span>发起 {timestamp(startedAt)}</span>
          )}
          {latest && <span>{latest.label} {timestamp(latest.at)}</span>}
          {connectionAt && <span>最近连接记录 {timestamp(connectionAt)}</span>}
        </div>
      )}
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
        <p role="alert">
          {recoveryLabel}失败。{recovery.error}
        </p>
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
      <Delegations study={study} tasks={tasks} openTask={openDiscussion} resume={onResumeDelegation}
        openProduct={openProduct} panel={{
          taskId: task?.id,
          stopDelegation,
          resumeDelegation: onResumeDelegation ? resumeDelegation : undefined,
          failedDelegation: delegationProblem && currentDelegation?.status === "failed" ? currentDelegation.id : undefined,
        }} />
      {task && <AssistantOperationHistory task={task} events={activity.events} full />}
      {task && <AssistantWebSources events={activity.events} completed />}
      {settled.length > 0 && (
        <ul aria-label="本次等待的计算结果" className="research-work-runs">
          {settled.map((run) => {
            const readable = hasResult(run);
            const canInspect = readable || run.status === "succeeded" || !!run.recovery_file_count;
            return (
              <li key={run.id}>
                <span>{run.title}</span>
                <div>
                  <span>{run.status === "stopped" && !run.interrupted_at && run.error
                    ? run.error
                    : calculationState(run) + (run.error ? "。" + run.error : "")}</span>
                  {openProduct && canInspect && (
                    <button type="button" className="text-button"
                      aria-label={`${readable ? "查看计算结果" : "查看运行记录"}《${run.title}》`}
                      onClick={() => openProduct({kind: "code", id: run.id})}>
                      {readable ? "查看结果" : "查看运行记录"}
                    </button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {runningCode.length > 0 && (
        <div aria-label={workLabel}>
          <p>{workLabel}（{runningCode.length} 项）</p>
          <ul className="research-work-runs">
            {runningCode.map((item) => (
              <li key={item.id}>
                <span>{item.title}</span>
                <div>
                  <span>{calculationProgress(item)}</span>
                  {onRefreshRuns && (
                    <StopCalculation research={research} id={item.id}
                      title={item.title} refresh={onRefreshRuns} />
                  )}
                </div>
                <CalculationPreview run={item} />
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
      {message && !problem && (
        <div className="research-work-message" aria-label="最新助手说明">
          <ResearchMarkdown text={message.text} task={{ research_id: research, reply_links: message.links }}
            onOpenDelivery={openProduct} />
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
  if (
    state === "idle" &&
    !task &&
    !currentDelegation &&
    !knownQuestions.length &&
    !questionError
  ) {
    return null;
  }
  // A delivered answer already lives in the discussion. Keep an open panel
  // stable during delivery and retain access to any outstanding work.
  if (
    state === "completed" && !detailsOpen && !questionError && !pending.length &&
    (!currentDelegation || currentDelegation.status === "completed")
  ) {
    return notice === milestone
      ? <div className="research-work-notice" role="status">{summary}</div>
      : null;
  }
  return (
    <section
      className="research-work-status"
      aria-label="当前研究工作"
      data-state={state}
      data-needs-answer={!!pending.length || waitingForExpert || undefined}
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !detailsOpen) return;
        event.preventDefault();
        event.stopPropagation();
        closeDetails(true);
      }}
    >
      <button type="button" className="icon-button" aria-label="工作详情"
        title={`工作详情（${label}）`} aria-controls={detailsOpen ? detailsId : undefined}
        aria-expanded={detailsOpen} aria-describedby={detailsOpen ? undefined : detailsId + "-summary"}
        onClick={detailsOpen ? () => closeDetails(true) : openDetails}>
        <Icon name={pending.length || questionError ? "info" : statusIcons[state] ?? "chart"} size={17} />
      </button>
      {!detailsOpen && (
        <div id={detailsId + "-summary"} className={notice === milestone ? "research-work-notice" : "sr-only"}>
          {discussionStatus && <span>{discussionStatus}</span>}
          {stageStatus && <span role="status">{stageStatus}</span>}
          {showSummary && <span role="status">
            {showQueue && discussionVisible && !workUnknown ? queuedLabel : <>
              {mainSummary}
              {showQueue && !workUnknown && `，${queuedLabel}`}
            </>}
          </span>}
          {submitting && foreground && <span>正在确认发送</span>}
          {pending.length > 0 && <span>有 {pending.length} 项待回答</span>}
          {questionError && <span>待答状态待确认</span>}
          {secondaryWarning && <span>{secondaryWarning}</span>}
          {runningCode.length > 0 && !workUnknown && <span>{secondaryWork ?? workCount}</span>}
        </div>
      )}
      {detailsOpen && (
        <section className="research-work-details" aria-label="工作状态" ref={panel} id={detailsId} tabIndex={-1}>
          <header className="research-work-details-heading">
            <h2>工作状态</h2>
            <button type="button" className="icon-button" aria-label="收起工作详情" onClick={() => closeDetails(true)}>
              <Icon name="close" size={16} />
            </button>
          </header>
          {details}
        </section>
      )}
    </section>
  );
}
