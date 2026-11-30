import { hasDiscussionReference, hasObjectDetail } from "./DiscussionContext";
import { formatNumberText } from "../../shared/formatNumberText";
import { ModalDiscussionContext } from "../../shared/ModalAssistant";
import {
  PendingReferenceReading,
  type OpenExploration,
} from "./ReferenceReading";
import "../samples/research-visuals.css";
import { ResearchMarkdown } from "./ResearchMarkdown";
import { AssistantMessageActions } from "./AssistantMessageActions";
import { AssistantUserMessage, type MessageEditing } from "./AssistantUserMessage";
import { editedPrefixIds, messageVersions } from "./discussionBranches";
import { AssistantHistoryRound, type DiscussionRound } from "./AssistantHistory";
import { AssistantPageLinks } from "./AssistantPageLinks";
import {
  assistantDiscussionReferences,
  taskMessageReferences,
  userDiscussionMessage,
} from "./discussionMessages";
import { Icon } from "../../shared/Icon";
import { activeTask } from "./taskState";
import type { Task } from "./taskState";
import {
  AssistantActivity,
  AssistantWebSources,
  AssistantMessages,
  interimActivityEvents,
  savedWorkOnFailure,
  useAssistantEvents,
  type SharedAssistantActivity,
} from "./AssistantActivity";
import type { Assistance } from "./useAssistant";
import type { PathTarget, ResearchObjectReference } from "../../shared/api/workspace";
import {
  hasResearchElementDrag,
  readResearchElementsDrop,
  ResearchElement,
  type ResearchAttachment,
} from "../../shared/ResearchElement";
import type { CodeRunSummary } from "../../shared/api/code";
import { useResearchActions } from "./useResearchActions";
import { ResearchActions } from "./ResearchActions";
import { AssistantDetail, DiscussionContext } from "./DiscussionContext";
import type { RelationshipJob } from "../../shared/api/relationships";
import { LocatedEvidence } from "../sources/LocatedEvidence";
import type {
  EvidenceNavigation,
  ReadingPosition,
} from "../sources/evidenceNavigation";
import { ResultInterpretations } from "./ResultInterpretations";
import { SaveLiterature } from "../sources/SaveLiterature";
import { literatureAuthors } from "../../shared/literature";
import { RecommendationInput } from "./RecommendationInput";

import { useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { AssistantInModalContext } from "../../shared/ModalAssistant";
import type { Study } from "../../shared/study";

export type RecommendationDraft = {
  parentTaskId: string;
  recommendationIndex: number;
  references: ResearchObjectReference[];
};

export function Assistant({
  study,
  assistance,
  openCard,
  openSource,
  onExplore,
  prompt,
  setPrompt,
  onComposeEdit,
  onMessageAccepted,
  onOpenCoverage,
  openCandidates,
  onNavigate,
  onOpenDelivery,
  onResumePosition,
  references = [],
  addReference,
  attachmentRequest,
  codeRuns = [],
  removeReference,
  clearReferences,
  recommendationDraft,
  setRecommendationDraft,
  newDiscussion = false,
  onNewDiscussionChange,
  onOpenJob,
  beforeReply,
  requestedTask,
  onResearchAction,
  variableNames = {},
  activityNames = {},
  onExpand,
  embeddedHeader,
  expanded = false,
  sharedActivity,
  workStatusManaged = false,
}: {
  sharedActivity?: SharedAssistantActivity;
  workStatusManaged?: boolean;
  onExpand?: () => void;
  embeddedHeader?: boolean;
  expanded?: boolean;
  study: Study;
  variableNames?: Record<string, string>;
  activityNames?: Record<string, string>;
  requestedTask?: { id: string; questionId?: string };
  onResearchAction?: () => void;
  beforeReply?: () => Promise<void>;
  onNavigate?: EvidenceNavigation;
  onOpenDelivery?: (target: PathTarget) => void;
  onResumePosition?: (position: ReadingPosition) => void;
  references?: ResearchObjectReference[];
  addReference?: (value: ResearchObjectReference) => void;
  attachmentRequest?: ResearchAttachment;
  codeRuns?: CodeRunSummary[];
  removeReference?: (index: number) => void;
  clearReferences?: () => void;
  recommendationDraft?: RecommendationDraft | null;
  setRecommendationDraft?: (draft: RecommendationDraft | null) => void;
  newDiscussion?: boolean;
  onNewDiscussionChange?: (value: boolean) => void;
  onOpenJob?: (job: RelationshipJob) => void;
  openCandidates?: (task: Task) => void;
  assistance: Assistance;
  openCard: (id: string) => void;
  openSource?: (source: { document_id: string; release: string }) => void;
  onExplore?: OpenExploration;
  prompt: string;
  setPrompt: (v: string) => void;
  onComposeEdit?: () => void;
  onMessageAccepted?: () => void;
  onOpenCoverage?: (taskId: string) => void;
}) {
  const inModal = useContext(AssistantInModalContext);
  const [focused, setFocused] = useState<string>();
  const [editingKey, setEditing] = useState<string>();
  const [acceptedTaskId, setAcceptedTaskId] = useState<string>();
  const [discussionOrigin, setDiscussionOrigin] = useState<string>();
  const [historyCount, setHistoryCount] = useState(0);
  const editedHistory = useRef<{ source: string; visible: Set<string> } | undefined>(undefined);
  useEffect(() => {
    setFocused(undefined);
    setEditing(undefined);
    editedHistory.current = undefined;
    setAcceptedTaskId(undefined);
    setDiscussionOrigin(undefined);
  }, [study.server.id]);
  const [deliveryActions, setDeliveryActions] = useState<HTMLDivElement | null>(
    null,
  );
  const [dropError, setDropError] = useState("");
  const [receivingObject, setReceivingObject] = useState(false);
  useEffect(() => setDropError(""), [study.server.id]);
  const outputRef = useRef<HTMLDivElement>(null);
  const historyAnchor = useRef<{ top: number; element: HTMLElement }>(null);
  const lastWheelRound = useRef(-Infinity);
  const historySpacer = useRef<HTMLDivElement>(null);
  const [composerHeight, setComposerHeight] = useState(44);
  const dragOrigin = useRef<{ y: number; height: number } | null>(null);
  const composerRef = useRef<HTMLTextAreaElement>(null);
  const handledAttachment = useRef<ResearchAttachment>(undefined);
  const openedRequest = useRef<typeof requestedTask>(undefined);
  const tasks = assistance.tasks;
  const allTasks = assistance.allTasks ?? tasks;
  useEffect(() => {
    if (!requestedTask) {
      openedRequest.current = undefined;
      return;
    }
    if (openedRequest.current === requestedTask) return;
    const source = allTasks.find(task => task.id === requestedTask.id);
    if (!source) return;
    openedRequest.current = requestedTask;
    finishBranchChange();
    if ((source.branch_id ?? null) !== (assistance.branchId ?? null)) assistance.showTaskBranch(source.id);
    setFocused(source.id);
    setReplyQuestionId(requestedTask.questionId);
  }, [requestedTask, allTasks, assistance.branchId]);
  const focusedTask = tasks.find((item) => item.id === focused);
  const task =
    focusedTask ?? currentConversationTask(tasks, study.server.delegations);
  const previousRounds = discussionRoundsBefore(tasks, task, study.server.delegations);
  const history = previousRounds.slice(Math.max(0, previousRounds.length - historyCount));
  const showPreviousRound = () => {
    const anchor = outputRef.current?.querySelector<HTMLElement>(
      ".assistant-history-round, .assistant-current-message",
    );
    if (anchor) historyAnchor.current = { top: anchor.getBoundingClientRect().top, element: anchor };
    setHistoryCount((count) => count + 1);
  };
  useLayoutEffect(() => {
    const anchor = historyAnchor.current;
    historyAnchor.current = null;
    const output = outputRef.current;
    if (!anchor || !output) return;
    const top = output.scrollTop + anchor.element.getBoundingClientRect().top - anchor.top;
    const spacer = historySpacer.current;
    // Keep short conversations at the same position even when they cannot scroll yet.
    const missing = Math.ceil(top - output.scrollHeight + output.clientHeight);
    if (spacer && output.clientHeight > 0 && missing > 0)
      spacer.style.height = `${spacer.offsetHeight + missing}px`;
    output.scrollTop = top;
  }, [historyCount]);
  const taskQuestion = (item: Task): { source: Task; text: string } => {
    if (item.origin !== "host_continuation") return { source: item, text: item.question };
    const delegation = study.server.delegations?.find(
      (value) => value.id === item.delegation_id,
    );
    const delegatedFrom = delegation?.source_task_id &&
      tasks.find((candidate) => candidate.id === delegation.source_task_id &&
        candidate.research_id === item.research_id && candidate.origin !== "host_continuation");
    if (delegatedFrom)
      return { source: delegatedFrom, text: delegation?.request || delegatedFrom.question };
    const seen = new Set<string>();
    let parent = item;
    while (parent.parent_id && !seen.has(parent.id)) {
      seen.add(parent.id);
      const previous = tasks.find((value) => value.id === parent.parent_id && value.research_id === item.research_id);
      if (!previous) break;
      if (previous.origin !== "host_continuation")
        return { source: previous, text: delegation?.request || previous.question };
      parent = previous;
    }
    return { source: item, text: delegation?.request || "继续原研究" };
  };
  const researchActions = useResearchActions(
    study.server.id,
    task,
    beforeReply,
  );
  useEffect(() => {
    if (researchActions.last) {
      onResearchAction?.();
      void study.refresh().catch((cause: Error) => setDropError(cause.message));
    }
  }, [researchActions.last]);
  const discussionReference = useContext(ModalDiscussionContext);
  const explicitReferences = references.flatMap((reference, index) =>
    hasDiscussionReference(reference) ? [{reference, index}] : []
  );
  const attachedReferences = explicitReferences.map(({reference}) => reference);
  const formalQuestions =
    researchActions.state?.questions.filter(
      (question) =>
        question.origin.task_id === task?.id &&
        question.origin.generation === task.generation &&
        !researchActions.state?.choices.some(
          (choice) => choice.question_id === question.id,
        ),
    ) ?? [];
  const [replyQuestionId, setReplyQuestionId] = useState<string>();
  const [replyDrafts, setReplyDrafts] = useState<Record<string, string>>({});
  const separateDiscussion = newDiscussion || !!discussionOrigin;
  const replyQuestion = !separateDiscussion
    ? (formalQuestions.find((question) => question.id === replyQuestionId) ??
      formalQuestions[0])
    : undefined;
  const repliesToDiscussion =
    !!replyQuestion || (task?.status === "waiting_for_input" && !separateDiscussion);
  const replyKey = replyQuestion
    ? JSON.stringify([
        study.server.id,
        replyQuestion.origin.task_id,
        replyQuestion.origin.generation,
        replyQuestion.id,
      ])
    : repliesToDiscussion && recommendationDraft
      ? JSON.stringify([study.server.id, task?.id, task?.generation])
      : "";
  // A filled recommendation can explicitly have no references.
  const ordinaryReferences =
    recommendationDraft?.references.filter(hasDiscussionReference) ?? attachedReferences;
  const editingRecommendation = !repliesToDiscussion && recommendationDraft;
  const submittedReferences = repliesToDiscussion
    ? attachedReferences
    : ordinaryReferences;
  const addComposerReferences = (values: ResearchObjectReference[]) => {
    values = values.filter(hasDiscussionReference);
    if (editingRecommendation) {
      const next = [...ordinaryReferences];
      for (const value of values) {
        const identity = JSON.stringify(value);
        if (!next.some((item) => JSON.stringify(item) === identity))
          next.push(structuredClone(value));
      }
      setRecommendationDraft?.({ ...editingRecommendation, references: next });
    } else if (addReference) values.forEach(addReference);
  };
  const discussMessage = (source: Task, text: string, originalReferences: ResearchObjectReference[]) => {
    if (source.research_id !== study.server.id) return;
    const quote = text.split("\n").map((line) => `> ${line}`).join("\n");
    const previous = replyKey && composerText && composerText !== prompt
      ? [prompt, composerText].filter(Boolean).join("\n\n")
      : prompt;
    setPrompt(previous ? `${previous}\n\n${quote}\n\n` : `${quote}\n\n`);
    if (recommendationDraft && setRecommendationDraft) {
      const next = [...ordinaryReferences];
      for (const reference of [...attachedReferences, ...originalReferences]) {
        if (hasDiscussionReference(reference) &&
            !next.some((item) => JSON.stringify(item) === JSON.stringify(reference)))
          next.push(structuredClone(reference));
      }
      setRecommendationDraft({ ...recommendationDraft, references: next });
    } else addComposerReferences(originalReferences);
    onComposeEdit?.();
    setDiscussionOrigin(source.id);
    requestAnimationFrame(() => {
      const input = composerRef.current;
      input?.focus({ preventScroll: true });
      if (input) input.setSelectionRange(input.value.length, input.value.length);
    });
  };
  const removeComposerReference = (index: number) => {
    if (editingRecommendation) {
      setRecommendationDraft?.({
        ...editingRecommendation,
        references: ordinaryReferences.filter((_, at) => at !== index),
      });
    } else if (explicitReferences.length) {
      const reference = explicitReferences[index];
      if (reference) removeReference?.(reference.index);
    }

  };
  const submitLabel = researchActions.busy
    ? "提交中…"
    : repliesToDiscussion
      ? "回复"
      : submittedReferences.length || separateDiscussion
        ? "发送并讨论"
        : "发送";
  const composerText = replyKey ? (replyDrafts[replyKey] ?? "") : prompt;
  const messageTooLong = composerText.length > 20000;
  const setComposerText = (value: string) => {
    if (replyKey) setReplyDrafts((old) => ({ ...old, [replyKey]: value }));
    else setPrompt(value);
  };
  const busy = assistance.busy || researchActions.busy;
  useEffect(() => {
    if (outputRef.current) outputRef.current.scrollTop = 0;
    if (historySpacer.current) historySpacer.current.style.height = "";
    const saved = editedHistory.current;
    const retain = saved && task?.edit_of_task_id === saved.source
      ? previousRounds.filter(round => saved.visible.has(round.request.id)).length : 0;
    const prefixes = editedPrefixIds(task, allTasks);
    const firstPrefix = previousRounds.findIndex(round => prefixes.has(round.request.id));
    setHistoryCount(Math.max(retain, firstPrefix < 0 ? 0 : previousRounds.length - firstPrefix));
    editedHistory.current = undefined;
  }, [task?.id]);
  const shownQuestionRequest = useRef<typeof requestedTask>(undefined);
  useEffect(() => {
    if (
      !requestedTask?.questionId ||
      requestedTask.id !== task?.id ||
      requestedTask.questionId !== replyQuestion?.id ||
      shownQuestionRequest.current === requestedTask
    )
      return;
    const output = outputRef.current;
    const question =
      output &&
      Array.from(
        output.querySelectorAll<HTMLElement>("[data-question-id]"),
      ).find(
        (element) => element.dataset.questionId === requestedTask.questionId,
      );
    if (!output || !question) return;
    output.scrollTop +=
      question.getBoundingClientRect().top - output.getBoundingClientRect().top;
    question.querySelector("h3")?.focus({ preventScroll: true });
    shownQuestionRequest.current = requestedTask;
  }, [requestedTask, replyQuestion?.id, task?.id]);
  const matchingActivity =
    sharedActivity?.researchId === study.server.id &&
    sharedActivity.taskId === task?.id &&
    sharedActivity.generation === task?.generation
      ? sharedActivity
      : undefined;
  const ownActivity = useAssistantEvents(
    study.server.id,
    task,
    !matchingActivity,
  );
  const activity = matchingActivity ?? ownActivity;
  const interimEvents = interimActivityEvents(task, activity.events);
  const originalQuestion = task && taskQuestion(task);
  const originalActivity = useAssistantEvents(study.server.id, originalQuestion?.source,
    !!originalQuestion && originalQuestion.source.id !== task?.id);
  const userMessage = originalQuestion
    ? userDiscussionMessage(
      originalQuestion.source,
      originalQuestion.source.id === task?.id ? activity.events : originalActivity.events,
      originalQuestion.text,
    )
    : undefined;
  const savedOnFailure = savedWorkOnFailure(task, activity.events);
  useEffect(() => {
    if (task) assistance.observeMessages?.(task, activity.events);
  }, [task, activity.events, assistance.observeMessages]);
  const draft = { prompt, references: ordinaryReferences, recommendationDraft, discussionOrigin };
  const currentDraft = useRef(draft);
  currentDraft.current = draft;
  const clearOrdinaryDraft = () => {
    onMessageAccepted?.();
    setPrompt("");
    setDiscussionOrigin(undefined);
    if (currentDraft.current.recommendationDraft) {
      setRecommendationDraft?.(null);
      if (newDiscussion) onNewDiscussionChange?.(false);
    } else clearReferences?.();
  };
  const acknowledged = useRef<string | undefined>(undefined);
  useEffect(() => {
    const message = assistance.acceptedMessage;
    if (!message || acknowledged.current === message.operationId) return;
    acknowledged.current = message.operationId;
    if (message.editOfTaskId) {
      finishBranchChange();
      return;
    }
    if (
      currentDraft.current.prompt === message.question &&
      JSON.stringify(currentDraft.current.references) ===
        JSON.stringify(message.references) &&
      message.recommendationIndex ===
        (separateDiscussion
          ? undefined
          : recommendationDraft?.recommendationIndex) &&
      (!recommendationDraft ||
        tasks.find((item) => item.id === message.taskId)?.parent_id ===
          (discussionOrigin ?? (newDiscussion ? null : recommendationDraft.parentTaskId)))
    ) {
      clearOrdinaryDraft();
    }
  }, [assistance.acceptedMessage]);
  const canStop = (item: Task) => (item.branch_id ?? null) === (assistance.branchId ?? null) && activeTask(item);
  const stopTask = task && canStop(task) ? task : [...tasks].reverse().find(canStop);
  const replyLocked =
    assistance.usagePaused || busy || researchActions.unknown || !researchActions.state?.applicable;
  const composerLocked =
    assistance.usagePaused || busy ||
    researchActions.unknown ||
    (replyQuestion
      ? replyLocked || !replyQuestion.free_response
      : task?.status === "waiting_for_input" &&
        Number.isInteger(task.generation) &&
        !separateDiscussion &&
        !researchActions.state);
  const reply = async (outcome: "free_text" | "refuse" | "defer") => {
    if (
      !replyQuestion ||
      replyLocked ||
      (outcome === "free_text" &&
        (!replyQuestion.free_response || !composerText.trim()))
    )
      return;
    try {
      await researchActions.reply({
        question_id: replyQuestion.id,
        outcome,
        option_id: null,
        text: composerText,
        references: submittedReferences,
      });
      clearReferences?.();
      setReplyDrafts((old) =>
        old[replyKey] === composerText ? { ...old, [replyKey]: "" } : old,
      );
    } catch {
      /* Keep this question's text and the original operation for retry. */
    }
  };
  const submit = async () => {
    if (!composerText.trim() || composerLocked || messageTooLong) return;
    if (replyQuestion) {
      await reply("free_text");
      return;
    }
    try {
      const result =
        task?.status === "waiting_for_input" && !separateDiscussion
          ? await assistance.command(
              task,
              "reply",
              composerText,
              submittedReferences,
              discussionReference ?? undefined,
            )
          : await assistance.send(prompt, {
              references: submittedReferences,
              ...(discussionReference ? {viewing: discussionReference} : {}),
              parentTaskId: discussionOrigin ?? (newDiscussion
                ? null
                : (recommendationDraft?.parentTaskId ?? task?.id ?? null)),
              ...(!separateDiscussion && recommendationDraft
                ? {
                    recommendationIndex:
                      recommendationDraft.recommendationIndex,
                  }
                : {}),
            });
      if (result) {
        setFocused(undefined);
        setAcceptedTaskId((result as Task).id);
      }
      if (replyKey) {
        setReplyDrafts((old) =>
          old[replyKey] === composerText ? { ...old, [replyKey]: "" } : old,
        );
        clearReferences?.();
      } else if (
        currentDraft.current.prompt === prompt &&
        JSON.stringify(currentDraft.current.references) ===
          JSON.stringify(submittedReferences) &&
        currentDraft.current.recommendationDraft?.parentTaskId ===
          recommendationDraft?.parentTaskId &&
        currentDraft.current.recommendationDraft?.recommendationIndex ===
          recommendationDraft?.recommendationIndex &&
        currentDraft.current.discussionOrigin === discussionOrigin
      ) {
        clearOrdinaryDraft();
      }
    } catch {
      /* Keep input for retry. */
    }
  };
  const recommendationTask =
    acceptedTaskId && !tasks.some((item) => item.id === acceptedTaskId)
      ? undefined
      : task;
  const recommendationSteps =
    recommendationTask?.research_id === study.server.id &&
    recommendationTask.status === "succeeded" &&
    !recommendationTask.result?.question &&
    !formalQuestions.length &&
    !repliesToDiscussion &&
    !separateDiscussion
      ? recommendationTask.result?.next_steps
      : undefined;
  const advancingDelegation =
    study.server.delegations?.some(
      (delegation) =>
        delegation.id === recommendationTask?.delegation_id &&
        delegation.deliverable === "research" &&
        ["active", "waiting", "delivering", "needs_input"].includes(
          delegation.status,
        ),
    ) ?? false;
  const useRecommendation = (recommendationIndex: number) => {
    const step = recommendationSteps?.[recommendationIndex];
    if (
      !step ||
      !recommendationTask ||
      !setRecommendationDraft ||
      composerLocked ||
      advancingDelegation
    )
      return;
    if (!recommendationDraft && references.length) clearReferences?.();
    setRecommendationDraft({
      parentTaskId: recommendationTask.id,
      recommendationIndex,
      references: structuredClone(step.references ?? []),
    });
    onComposeEdit?.();
    setPrompt(step.message);
    composerRef.current?.focus({ preventScroll: true });
  };
  const canDropReference =
    addReference || (editingRecommendation && setRecommendationDraft);
  const receiveAttachment = (attachment: ResearchAttachment) => {
    if (attachment.researchId !== study.server.id) {
      setDropError("此对象属于另一项研究，不能加入当前消息。");
      return;
    }
    setDropError("");
    addComposerReferences(attachment.references);
    requestAnimationFrame(() => composerRef.current?.focus({ preventScroll: true }));
  };
  useEffect(() => {
    if (!attachmentRequest || handledAttachment.current === attachmentRequest)
      return;
    handledAttachment.current = attachmentRequest;
    if (canDropReference) receiveAttachment(attachmentRequest);
  }, [attachmentRequest, canDropReference]);
  const result = task?.result;
  const versions = useMemo(() => messageVersions(allTasks), [allTasks]);
  const finishBranchChange = () => {
    setFocused(undefined);
    setEditing(undefined);
    setDiscussionOrigin(undefined);
    setAcceptedTaskId(undefined);
    setReplyQuestionId(undefined);
    setRecommendationDraft?.(null);
    if (newDiscussion) onNewDiscussionChange?.(false);
  };
  const editing: MessageEditing = {
    versions, editingKey, setEditing,
    quote: (source, text, refs) => discussMessage(
      tasks.some(item => item.id === source.id) ? source : (task ?? source), text, refs),
    disabled: busy || !!assistance.usagePaused,
    select: id => {
      assistance.showTaskBranch(id);
      finishBranchChange();
    },
    resend: async (source, message, text) => {
      editedHistory.current = { source: source.id, visible: new Set(history.map(round => round.request.id)) };
      await assistance.send(text, {
        editOfTaskId: source.id,
        editOfEventId: message.eventId,
        references: message.references,
      });
      finishBranchChange();
    },
  };
  const readableSources = result?.sources ?? task?.partial_sources ?? [];
  const literatureMaterials = Array.from(
    new Map(readableSources.map((source) => [source.work_id, source])).values(),
  );
  const codeReferenceLabel = (value: Extract<ResearchObjectReference, { kind: "code" }>) => {
    const run = codeRuns.find(({ id }) => id === value.run_id);
    const artifact = run?.artifacts?.find(({ name }) => name === value.artifact_name);
    const title = artifact?.view?.title;
    if (value.selection_ids?.length)
      return `${title ?? "图形"} · 所选 ${value.selection_ids.length} 个对象`;
    if (value.row_indices?.length)
      return `数表 · 所选 ${value.row_indices.length} 条记录`;
    if (!value.artifact_name) return run?.title ?? "代码运行";
    if (title) return title;
    if (artifact?.media_type === "text/csv" || value.artifact_name.endsWith(".csv"))
      return "原始数表（整表）";
    return artifact?.media_type.startsWith("image/") ? "研究图形" : "代码产物";
  };
  const referenceLabel = (value: ResearchObjectReference) =>
    value.kind === "material"
      ? (study.server.materials?.find((item) => item.id === value.material_id)
          ?.name ?? "研究材料")
      : value.kind === "variable"
        ? (variableNames[value.measurement.id] ??
          study.server.products?.find(
            (product) => product.measurement.id === value.measurement.id,
          )?.name ??
          value.measurement.id)
        : value.kind === "literature"
          ? (study.server.literature?.find(
              (item) => item.work_id === value.work_id,
            )?.title ??
            literatureMaterials.find((item) => item.work_id === value.work_id)
              ?.title ??
            "文献")
          : value.kind === "plan"
            ? (study.server.plans.find((plan) => plan.id === value.plan_id)
                ?.title ?? value.plan_id)
            : value.kind === "exploration"
              ? value.selection_label ||
                (value.object_keys?.length
                  ? `所选探索对象 · ${value.object_keys.length} 个`
                  : `探索 · ${value.query.variables.length} 个变量`)
              : value.kind === "visualization"
                ? value.selection_label ||
                  `领域视图${value.object_keys?.length ? ` · 所选 ${value.object_keys.length} 个对象` : ""}`
                : value.kind === "code"
                  ? codeReferenceLabel(value)
                  : value.kind === "wide" && value.row_ids?.length
                    ? `所选资料记录 · ${value.row_ids.length} 条`
                    : {
                        wide: "资料视图",
                        inclusion: "纳入分析",
                        predictive: "预测检查",
                        input: "分析输入",
                        result: value.kind === "result" && value.category_difference_selection
                          ? `所选概率差 · ${value.category_difference_selection.cells.length} 格`
                          : "分析结果",
                        report: "研究报告",
                        comparison: "两个模型比较",
                        reduction: "降维计算",
                        transform: "加工前后",
                        trial: "试验材料与加工草稿",
                        research_path: "研究图",
                        activity: value.kind === "activity" && value.activity_id ? activityNames[value.activity_id] || "研究活动" : "研究历程",
                      }[value.kind];
  return (
    <section
      className="assistant-panel"
      data-expanded={(!inModal && expanded) || undefined}
      aria-label="研究助手"
    >
      <div className="assistant-chrome">
        {(!embeddedHeader || inModal) && (
          <header className="assistant-toolbar">
            <strong>
              {inModal ? "研究助手" : task ? "当前讨论" : "研究讨论"}
            </strong>
            {onExpand && !inModal && (
              <button
                type="button"
                aria-label={expanded ? "缩小阅读" : "放大阅读"}
                title={expanded ? "缩小阅读" : "放大阅读"}
                onClick={onExpand}
              >
                <Icon name={expanded ? "contract" : "expand"} size={16} />
              </button>
            )}
          </header>
        )}
        {focused &&
          task?.id !==
            currentConversationTask(tasks, study.server.delegations)?.id && (
            <button
              type="button"
              className="assistant-return-current"
              onClick={() => setFocused(undefined)}
            >
              返回当前讨论
            </button>
          )}
        {historyCount < previousRounds.length && (
          <button type="button" className="assistant-previous-round" onClick={showPreviousRound}>
            查看上一轮
          </button>
        )}
      </div>
      <div className="assistant-output" ref={outputRef} onWheel={(event) => {
        if (event.deltaY >= 0 || event.ctrlKey || event.currentTarget.scrollTop > 1 ||
            historyCount >= previousRounds.length) return;
        const now = performance.now();
        // Momentum from a single trackpad gesture should open only one round.
        const elapsed = now - lastWheelRound.current;
        lastWheelRound.current = now;
        if (elapsed > 220) showPreviousRound();
      }}>
        {history.map((round) => (
          <AssistantHistoryRound
            key={round.request.id}
            round={round}
            editing={editing}
            beforeEvent={assistance.eventCutoffs?.get(round.request.id)}
            onDiscuss={discussMessage}
            study={study}
            onResume={onResumePosition}
            variableNames={variableNames}
            openCard={openCard}
            openSource={openSource}
            onExplore={onExplore}
            onOpenDelivery={onOpenDelivery}
          />
        ))}
        {task && userMessage && originalQuestion ? (
          <>
            <AssistantUserMessage key={originalQuestion.source.id} task={originalQuestion.source}
              message={userMessage} editing={editing} current />
            {(activeTask(task) ||
                task.result?.disposition === "wait_background" ||
                task.result?.disposition === "wait_researcher") && (
              <AssistantActivity
                task={task}
                events={activity.events}
                error={activity.error}
                onRetry={activity.retry}
                names={
                  workStatusManaged && matchingActivity
                    ? undefined
                    : {
                        variables: variableNames,
                        materials: Object.fromEntries(
                          (study.server.materials ?? []).map((item) => [item.id, item.name]),
                        ),
                      }
                }
              />
            )}
            {task.error && (
              <p role="alert" className="assistant-task-error inline-error">
                {task.error}
              </p>
            )}
            {savedOnFailure && <p className="assistant-task-error">{savedOnFailure}</p>}
            {task.status === "stopped" && <AssistantWebSources events={activity.events} />}
            {interimEvents.length > 0 && (
              <AssistantMessages
                events={interimEvents}
                finalText={result?.text}
                onDiscuss={(text) => discussMessage(task, text, taskMessageReferences(task))}
              />
            )}
            {result?.text && (
              <div className="assistant-answer assistant-message">
                <ResearchMarkdown text={result.text} />
                <AssistantMessageActions
                  key={`${task.id}:${task.generation}:answer`}
                  text={result.text}
                  onDiscuss={() => discussMessage(task, result.text!, assistantDiscussionReferences(task))}
                />
              </div>
            )}
            {result?.question &&
              !formalQuestions.some(
                (question) => question.question === result.question,
              ) && (
              <div className="clarification assistant-message">
                  <strong>{result.question}</strong>
                  <p>{formatNumberText(result.reason ?? "")}</p>
                <AssistantMessageActions
                  text={result.question}
                  onDiscuss={() => discussMessage(task, result.question!, taskMessageReferences(task))}
                />
                </div>
              )}
            {result?.question &&
              formalQuestions.some(
                (question) => question.question === result.question,
              ) &&
              result.reason && <p>{formatNumberText(result.reason ?? "")}</p>}
            {result?.claims?.map((c, i) => (
              <div className="assistant-claim" key={i}>
                <ResearchMarkdown text={c.text} />
                {c.qualification && (
                  <small>{formatNumberText(c.qualification ?? "")}</small>
                )}

              </div>
            ))}
            <ResultInterpretations
              onNavigate={onNavigate}
              study={study}
              task={task}
              sources={readableSources}
              openCard={openCard}
            />
            {!!literatureMaterials.length && (
              <section className="assistant-literature" aria-label="讨论文献">
                {literatureMaterials.map((source) => (
                  <div key={source.work_id}>
                    <ResearchElement
                      researchId={study.server.id}
                      reference={{
                        kind: "literature",
                        work_id: source.work_id,
                        release: source.release,
                      }}
                      label={source.title || "文献"}
                      detail={[
                        literatureAuthors(source.authors ?? []),
                        source.year,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                      onOpen={openSource ? () => openSource(source) : undefined}
                    />
                    <SaveLiterature study={study} material={source} />
                  </div>
                ))}
              </section>
            )}
            {result?.analysis_gaps?.map((v, i) => (
              <p key={"gap" + i}>{formatNumberText(v.explanation)}</p>
            ))}
            <DiscussionContext
              task={task}
              study={study}
              onResume={onResumePosition}
              variableNames={variableNames}
              openCard={openCard}
              openSource={openSource}
              onExplore={onExplore}
            />
            <ResearchActions
              key={`${study.server.id}:${task.id}`}
              deliveryActions={deliveryActions}
              study={study}
              task={task}
              actions={{ ...researchActions, busy }}
              followTaskId={assistance.followedTaskId}
              onFollow={async (id) => {
                const actual = await assistance.followContinuation(id);
                setFocused(actual ?? id);
              }}
              onOpenJob={onOpenJob}
              onNavigate={onNavigate}
            />
          </>
        ) : (
          <div className="assistant-empty">
            <Icon name="chat" size={24} />
            <strong>从一个研究问题开始</strong>
          </div>
        )}
        <div className="assistant-action-strip" aria-label="当前讨论操作">
          <div
            className="assistant-delivery-actions"
            ref={setDeliveryActions}
          />
          {task && (
            <>
              {(!!result?.plan_reviews?.length || !!readableSources.length) && (
                <div className="assistant-details assistant-supplement">
                  {result?.plan_reviews?.map((n, i) => (
                    <AssistantDetail
                      className="prepared-note"
                      key={i}
                      title={<> 模型说明 </>}
                    >
                      {n.claims.map((c, j) => (
                        <p key={j}>
                          {c.text}{" "}
                          <small>
                            {formatNumberText(c.qualification ?? "")}
                          </small>
                        </p>
                      ))}
                      {n.unresolved.map((v, j) => (
                        <p key={j}>{v}</p>
                      ))}
                    </AssistantDetail>
                  ))}
                  {!!readableSources.length && (
                    <div
                      className="source-links assistant-details"
                      aria-label="回答来源"
                    >
                      {readableSources.map((s) => (
                        <div key={s.result_ref}>
                          <LocatedEvidence
                            mode="object"
                            label={`${s.title || "查看文献"} · 第 ${s.page} 页`}
                            study={study}
                            research={study.server.id}
                            task={task.id}
                            reference={s.result_ref}
                            onNavigate={onNavigate}
                          />
                        </div>
                      ))}
                    </div>
                  )}

                </div>
              )}
            </>
          )}
        </div>
        {recommendationTask &&
        recommendationSteps?.length &&
        setRecommendationDraft ? (
          <RecommendationInput
            key={JSON.stringify([
              study.server.id,
              recommendationTask.id,
              recommendationTask.generation,
              advancingDelegation,
              recommendationSteps,
            ])}
            steps={recommendationSteps}
            progressing={advancingDelegation}
            disabled={!!composerLocked}
            hasDraft={
              !!prompt ||
              (recommendationDraft?.references.length ?? references.length) > 0
            }
            onUse={useRecommendation}
          />
        ) : null}
        <div ref={historySpacer} aria-hidden="true" />
      </div>
      {task && (
        <AssistantPageLinks
          task={task}
          onOpenCandidates={openCandidates}
          onOpenCoverage={onOpenCoverage}
          onOpenDelivery={onOpenDelivery}
        />
      )}
      <form
        className={`assistant-compose${receivingObject ? " receiving-object" : ""}`}
        onDragEnter={(event) => {
          if (canDropReference && hasResearchElementDrag(event.dataTransfer))
            setReceivingObject(true);
        }}
        onDragLeave={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node | null))
            setReceivingObject(false);
        }}
        onDragOver={(event) => {
          if (canDropReference && hasResearchElementDrag(event.dataTransfer)) {
            event.preventDefault();
            event.dataTransfer.dropEffect = "copy";
          }
        }}
        onDrop={(event) => {
          setReceivingObject(false);
          if (!canDropReference || !hasResearchElementDrag(event.dataTransfer))
            return;
          event.preventDefault();
          const dropped = readResearchElementsDrop(event.dataTransfer);
          if (dropped) receiveAttachment(dropped);
        }}
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <div className="composer-resize" role="separator" tabIndex={0} aria-label="调整输入框高度"
          aria-orientation="horizontal" aria-valuemin={44} aria-valuemax={220} aria-valuenow={composerHeight}
          onPointerDown={event => {
            if (event.button !== 0) return;
            event.preventDefault();
            dragOrigin.current = { y: event.clientY, height: composerHeight };
            event.currentTarget.setPointerCapture(event.pointerId);
          }}
          onPointerMove={event => {
            const start = dragOrigin.current;
            if (start) setComposerHeight(Math.max(44, Math.min(220, start.height + start.y - event.clientY)));
          }}
          onLostPointerCapture={() => { dragOrigin.current = null; }}
          onKeyDown={event => {
            if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
            event.preventDefault();
            setComposerHeight(h => Math.max(44, Math.min(220, h + (event.key === "ArrowUp" ? 16 : -16))));
          }}
        />
        {receivingObject && <small>放在这里，随下一条消息发送</small>}
        {dropError && (
          <small role="alert" className="inline-error">
            {dropError}
          </small>
        )}
        {messageTooLong && <small role="alert">消息超过 20000 字，请缩短后发送。</small>}
        {discussionReference && hasDiscussionReference(discussionReference) && (
          <div className="assistant-viewing">
            <strong>当前查看</strong> {referenceLabel(discussionReference)}
          </div>
        )}
        {discussionOrigin && (
          <div className="assistant-quoted-origin">
            <span>接续所选消息</span>
            <button type="button" onClick={() => setDiscussionOrigin(undefined)}>取消接续</button>
          </div>
        )}
        <div className="workspace-reference-list" aria-label="消息引用">
          {submittedReferences.slice(0, 2).map((value, index) => (
            <span
              key={JSON.stringify(value)}
              title={
                value.kind === "variable" ? value.measurement.id : undefined
              }
            >
              {hasObjectDetail(value) ? <AssistantDetail
                title={referenceLabel(value)}
                discussionReference={value}
              >
                {(close) => (
                  <PendingReferenceReading
                    research={study.server.id}
                    measurementVersion={study.server.updated_at}
                    onResearchChanged={() => study.refresh()}
                    reference={value}
                    variableNames={variableNames}
                    openCard={openCard}
                    openSource={openSource}
                    onExplore={
                      onExplore &&
                      ((reference) => {
                        close();
                        onExplore(reference);
                      })
                    }
                  />
                )}
              </AssistantDetail> : <span>{referenceLabel(value)}</span>}
              <button
                type="button"
                aria-label={`移除引用 ${index + 1}`}
                onClick={() => removeComposerReference(index)}
              >
                <Icon name="close" size={12} />
              </button>
            </span>
          ))}
          {submittedReferences.length > 2 && (
            <AssistantDetail title={`另 ${submittedReferences.length - 2} 项`}>
              {(closeList) => (
                <div className="assistant-attachment-window">
                  {submittedReferences.map((value, index) => (
                    <div key={JSON.stringify(value)}>
                      <strong>{referenceLabel(value)}</strong>
                      {hasObjectDetail(value) && <AssistantDetail
                        title="查看原对象"
                        discussionReference={value}
                      >
                        {(close) => (
                          <PendingReferenceReading
                            research={study.server.id}
                            measurementVersion={study.server.updated_at}
                            onResearchChanged={() => study.refresh()}
                            reference={value}
                            variableNames={variableNames}
                            openCard={openCard}
                            openSource={openSource}
                            onExplore={
                              onExplore &&
                              ((reference) => {
                                close();
                                closeList();
                                onExplore(reference);
                              })
                            }
                          />
                        )}
                      </AssistantDetail>}
                      <button
                        type="button"
                        aria-label={`移除引用 ${index + 1}`}
                        onClick={() => removeComposerReference(index)}
                      >
                        移除
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </AssistantDetail>
          )}
        </div>
        <div
          className="assistant-compose-mode"
          data-reply={repliesToDiscussion || undefined}
        >
          <label className="free-reply-label" htmlFor="assistant-free-reply">
            {replyQuestion
              ? "回复建议"
              : repliesToDiscussion
                ? "回复当前讨论"
                : "想法、疑问或下一步"}
          </label>
          {onNewDiscussionChange &&
            (formalQuestions.length > 0 ||
              task?.status === "waiting_for_input") && (
              <button
                type="button"
                disabled={busy || researchActions.unknown}
                onClick={() => onNewDiscussionChange(!newDiscussion)}
              >
                {newDiscussion ? "返回回答" : "另开讨论"}
              </button>
            )}
        </div>
        {replyQuestion && formalQuestions.length > 1 && (
          <select
            aria-label="回复哪项建议"
            value={replyQuestion.id}
            onChange={(event) => setReplyQuestionId(event.target.value)}
          >
            {formalQuestions.map((question) => (
              <option key={question.id} value={question.id}>
                {question.question}
              </option>
            ))}
          </select>
        )}
        <textarea
          ref={composerRef}
          style={{ height: composerHeight, maxHeight: "min(220px, 35vh)", resize: "none" }}
          id="assistant-free-reply"
          aria-label="助手消息"
          placeholder={
            replyQuestion
              ? replyQuestion.free_response
                ? "其他想法、问题或下一步…"
                : "请选择上方建议"
              : "讨论研究问题…"
          }
          value={composerText}
          maxLength={20000}
          disabled={!!composerLocked}
          onChange={(e) => {
            onComposeEdit?.();
            setComposerText(e.target.value);
          }}
          onKeyDown={(e) => {
            if (
              (e.ctrlKey || e.metaKey) &&
              e.key === "Enter" &&
              !e.nativeEvent.isComposing
            ) {
              e.preventDefault();
              void submit();
            }
          }}
        />
        {assistance.usagePaused && (
          <small role="status">本研究的助手调用已达用量上限，已暂停。已有成果仍可查看。请联系管理员。</small>
        )}
        {!assistance.usagePaused && assistance.error && assistance.error !== task?.error && (
          <small role="alert" className="inline-error">
            {assistance.error}
          </small>
        )}
        {assistance.connectionError && (
          <small role="status" className="connection-status">
            {assistance.connectionError}
          </small>
        )}
        <div className="compose-actions">
          <small className="compose-shortcut">⌘ / Ctrl ↵</small>
          {stopTask && !workStatusManaged && (
            <button
              type="button"
              aria-label="停止"
              title="停止"
              disabled={busy || researchActions.unknown}
              onClick={() => {
                void assistance.command(stopTask, "stop").catch(() => {});
              }}
            >
              <Icon name="stop" size={15} />
            </button>
          )}
          {replyQuestion?.allow_refusal && (
            <button
              type="button"
              disabled={replyLocked}
              onClick={() => void reply("refuse")}
            >
              不采用
            </button>
          )}
          {replyQuestion?.allow_defer && (
            <button
              type="button"
              disabled={replyLocked}
              onClick={() => void reply("defer")}
            >
              暂缓
            </button>
          )}
          <button
            type="submit"
            title={`${submitLabel} · Ctrl / ⌘ Enter`}
            className="primary"
            disabled={!!composerLocked || !composerText.trim() || messageTooLong}
          >
            {submitLabel}
            <Icon
              name={researchActions.busy ? "loader" : "arrow-right"}
              size={15}
            />
          </button>
        </div>
      </form>
    </section>
  );
}

/** Follow only continuations linked to the newest user request; history is pinned separately. */
export function currentConversationTask(
  tasks: Task[],
  delegations: Study["server"]["delegations"] = [],
): Task | undefined {
  const request = [...tasks]
    .reverse()
    .find((item) => item.origin !== "host_continuation");
  if (!request) return tasks.at(-1);
  const related = new Set([request.id]);
  const delegationIds = new Set(
    (delegations ?? [])
      .filter(
        (item) =>
          item.source_task_id === request.id || item.task_id === request.id,
      )
      .map((item) => item.id),
  );
  if (request.delegation_id) delegationIds.add(request.delegation_id);
  let latest = request;
  for (const item of tasks.slice(tasks.indexOf(request) + 1)) {
    if (item.origin !== "host_continuation" || item.worker) continue;
    if (
      (item.parent_id && related.has(item.parent_id)) ||
      (item.delegation_id && delegationIds.has(item.delegation_id))
    ) {
      related.add(item.id);
      if (item.delegation_id) delegationIds.add(item.delegation_id);
      latest = item;
    }
  }
  return latest;
}

function discussionRoundsBefore(
  tasks: Task[],
  current: Task | undefined,
  delegations: Study["server"]["delegations"],
): DiscussionRound[] {
  if (!current) return [];
  const visible = tasks.filter((task) => task.research_id === current.research_id && !task.worker);
  const currentIndex = visible.findIndex((task) => task.id === current.id);
  const requests = visible
    .map((task, index) => ({ task, index }))
    .filter(({ task }) => task.origin !== "host_continuation");
  const requestCount = requests.filter(({ index }) => index <= currentIndex).length - 1;
  return requests.slice(0, Math.max(0, requestCount)).map(({ task, index }, round) => ({
    request: task,
    answer: currentConversationTask(visible.slice(index, requests[round + 1].index), delegations) ?? task,
  }));
}
