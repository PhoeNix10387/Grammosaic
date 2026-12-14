import { WebReadings } from "../evidence/WebReadings";
import { samplingTableTitle } from "../../shared/samplingArtifacts";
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
import { AssistantHistoryRound, type DiscussionRound } from "./AssistantHistory";
import { AssistantPageLinks } from "./AssistantPageLinks";
import {
  assistantDiscussionReferences,
  taskMessageReferences,
  userDiscussionMessage,
} from "./discussionMessages";
import { Icon } from "../../shared/Icon";
import { WebSearchPermission } from "../../shared/WebSearchPermission";
import { activeTask, deliveredAnswerText } from "./taskState";
import { TraceButton } from "../evidence/EvidenceReader";
import type { Task } from "./taskState";
import {
  AssistantActivity,
  showAssistantActivity,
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
  researchReferenceKey,
  type ResearchAttachment,
} from "../../shared/ResearchElement";
import type { CodeRunSummary } from "../../shared/api/code";
import { useResearchActions } from "./useResearchActions";
import { ResearchActions } from "./ResearchActions";
import { AssistantDetail, DiscussionContext } from "./DiscussionContext";
import type { RelationshipJob } from "../../shared/api/relationships";
import { AssistantSources } from "./AssistantSources";
import { AssistantMessageEditor, UnsentRevision } from "./AssistantMessageEditor";
import type {
  EvidenceNavigation,
  ReadingPosition,
} from "../sources/evidenceNavigation";
import { ResultInterpretations } from "./ResultInterpretations";
import { RecommendationInput } from "./RecommendationInput";

import { useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import { AssistantInModalContext } from "../../shared/ModalAssistant";
import type { Study } from "../../shared/study";

export type RecommendationDraft = {
  parentTaskId: string;
  recommendationIndex: number;
  references: ResearchObjectReference[];
};

type QuestionDraft = { text: string; references: ResearchObjectReference[] };
const emptyQuestionDraft: QuestionDraft = { text: "", references: [] };

function appendReferences(existing: ResearchObjectReference[], additions: ResearchObjectReference[]) {
  const unique = new Map(existing.map((reference) => [researchReferenceKey(reference), reference]));
  for (const reference of additions) {
    const key = researchReferenceKey(reference);
    if (!unique.has(key)) unique.set(key, reference);
  }
  return [...unique.values()];
}

export function Assistant({
  study,
  webSearchAvailable,
  assistance,
  openCard,
  openSource,
  onExplore,
  prompt,
  setPrompt,
  onComposeEdit,
  onMessageAccepted,
  quick,
  onRequireDiscussion,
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
  inquiryAtSend,
  onOpenDirection,
  recommendationDraft,
  setRecommendationDraft,
  newDiscussion = false,
  onNewDiscussionChange,
  onOpenJob,
  beforeReply,
  requestedTask,
  deliveredTaskId,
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
  webSearchAvailable?: boolean;
  variableNames?: Record<string, string>;
  activityNames?: Record<string, string>;
  requestedTask?: { id: string; questionId?: string };
  deliveredTaskId?: string;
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
  inquiryAtSend?: string;
  onOpenDirection?: (id: string) => void;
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
  quick?: boolean;
  onRequireDiscussion?: () => void;
  onOpenCoverage?: (taskId: string) => void;
}) {
  const inModal = useContext(AssistantInModalContext);
  const [focused, setFocused] = useState<string>();
  const [dismissedDelivery, setDismissedDelivery] = useState<string>();
  const [acceptedTaskId, setAcceptedTaskId] = useState<string>();
  const [quotation, setQuotation] = useState<{
    taskId: string; excerpt: string; references: ResearchObjectReference[];
  }>();
  const discussionOrigin = quotation?.taskId;
  const [historyCount, setHistoryCount] = useState(0);
  useEffect(() => {
    setFocused(undefined);
    setDismissedDelivery(undefined);
    setAcceptedTaskId(undefined);
    setQuotation(undefined);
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
  const [draftLabels, setDraftLabels] = useState(new Map<string, string>());
  useEffect(() => {
    if (requestedTask) {
      setFocused(requestedTask.id);
      setReplyQuestionId(undefined);
    }
  }, [requestedTask]);
  const tasks = assistance.tasks;
  const focusedTask = tasks.find((item) => item.id === focused);
  const conversation = currentConversationTask(tasks, study.server.delegations);
  // Tasks are in creation order. A newly delivered background turn may follow
  // the conversation, but an old delivery cannot take over a newer question.
  const delivery = conversation && deliveredTaskId && deliveredTaskId !== dismissedDelivery
    ? tasks.slice(tasks.indexOf(conversation) + 1).find(item => item.id === deliveredTaskId)
    : undefined;
  const task = focusedTask ?? delivery ?? conversation;
  const previousRounds = discussionRoundsBefore(tasks, task, study.server.delegations);
  const history = previousRounds.slice(Math.max(0, previousRounds.length - historyCount));
  const showPreviousRound = (keepPosition: boolean) => {
    const anchor = outputRef.current?.querySelector<HTMLElement>(
      ".assistant-history-round, .assistant-current-message",
    );
    if (keepPosition && anchor) historyAnchor.current = { top: anchor.getBoundingClientRect().top, element: anchor };
    setHistoryCount((count) => count + 1);
  };
  useLayoutEffect(() => {
    const anchor = historyAnchor.current;
    historyAnchor.current = null;
    const output = outputRef.current;
    if (!output || historyCount === 0) return;
    if (!anchor) {
      output.scrollTop = 0;
      output.querySelector<HTMLElement>(".assistant-history-round")?.focus({ preventScroll: true });
      return;
    }
    const top = output.scrollTop + anchor.element.getBoundingClientRect().top - anchor.top;
    const spacer = historySpacer.current;
    // Keep short conversations at the same position even when they cannot scroll yet.
    const missing = Math.ceil(top - output.scrollHeight + output.clientHeight);
    if (spacer && output.clientHeight > 0 && missing > 0)
      spacer.style.height = `${spacer.offsetHeight + missing}px`;
    output.scrollTop = top;
  }, [historyCount]);
  const returnFromHistory = () => {
    setHistoryCount(0);
    if (historySpacer.current) historySpacer.current.style.height = "";
    if (outputRef.current) outputRef.current.scrollTop = 0;
    requestAnimationFrame(() => outputRef.current?.querySelector<HTMLButtonElement>(".assistant-previous-round")?.focus({ preventScroll: true }));
  };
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
    assistance.pollTag,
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
  const independentSteps =
    formalQuestions.length > 0 && formalQuestions.every((question) => !question.blocking);
  const [replyQuestionId, setReplyQuestionId] = useState<string>();
  const [replyDrafts, setReplyDrafts] = useState<Record<string, QuestionDraft>>({});
  const separateDiscussion = newDiscussion || !!discussionOrigin;
  const replyQuestion = !newDiscussion
    ? formalQuestions.find((question) => question.id === replyQuestionId)
    : undefined;
  const replyKey = replyQuestion
    ? JSON.stringify([study.server.id, task?.id, task?.generation, replyQuestion.id])
    : "";
  const answerDraft = replyKey ? replyDrafts[replyKey] ?? emptyQuestionDraft : undefined;
  const updateAnswerDraft = (change: (draft: QuestionDraft) => QuestionDraft) => {
    setReplyDrafts((drafts) => ({
      ...drafts, [replyKey]: change(drafts[replyKey] ?? emptyQuestionDraft),
    }));
  };
  // A filled recommendation can explicitly have no references.
  const ordinaryReferences =
    recommendationDraft?.references.filter(hasDiscussionReference) ?? attachedReferences;
  useEffect(() => {
    if (!draftLabels.size) return;
    const active = new Set(ordinaryReferences.map(researchReferenceKey));
    const retained = [...draftLabels].filter(([key]) => active.has(key));
    if (retained.length !== draftLabels.size) setDraftLabels(new Map(retained));
  }, [ordinaryReferences, draftLabels]);
  const editingRecommendation = !replyQuestion && recommendationDraft;
  const discussionReferences = quotation
    ? appendReferences(ordinaryReferences, quotation.references)
    : ordinaryReferences;
  const submittedReferences = answerDraft?.references ?? discussionReferences;
  const addOrdinaryReferences = (values: ResearchObjectReference[]) => {
    if (recommendationDraft) {
      setRecommendationDraft?.({
        ...recommendationDraft, references: appendReferences(ordinaryReferences, values),
      });
    } else if (addReference) values.forEach(addReference);
  };
  const addComposerReferences = (values: ResearchObjectReference[]) => {
    const additions = values.filter(hasDiscussionReference);
    if (answerDraft) {
      updateAnswerDraft((draft) => ({ ...draft, references: appendReferences(draft.references, additions) }));
    } else addOrdinaryReferences(additions);
  };
  const discussMessage = (source: Task, text: string, originalReferences: ResearchObjectReference[]) => {
    if (source.research_id !== study.server.id) return;
    setReplyQuestionId(undefined);
    onComposeEdit?.();
    setQuotation({ taskId: source.id, excerpt: text, references: originalReferences.filter(hasDiscussionReference) });
    requestAnimationFrame(() => {
      const input = composerRef.current;
      input?.focus({ preventScroll: true });
      if (input) input.setSelectionRange(input.value.length, input.value.length);
    });
  };
  const removeComposerReference = (index: number) => {
    if (answerDraft) {
      updateAnswerDraft((draft) => ({ ...draft, references: draft.references.filter((_, i) => i !== index) }));
      return;
    }
    if (quotation) {
      const key = researchReferenceKey(submittedReferences[index]);
      setQuotation({ ...quotation, references: quotation.references.filter(ref => researchReferenceKey(ref) !== key) });
    }
    if (index >= ordinaryReferences.length) return;
    if (editingRecommendation) {
      setRecommendationDraft?.({
        ...editingRecommendation,
        references: ordinaryReferences.filter((_, at) => at !== index),
      });
    } else {
      const reference = explicitReferences[index];
      if (reference) removeReference?.(reference.index);
    }
  };
  const submitLabel = assistance.submitting
    ? "发送中…"
    : researchActions.busy
    ? "提交中…"
    : replyQuestion
      ? "提交回答"
      : submittedReferences.length || separateDiscussion
        ? "发送并讨论"
        : "发送";
  const composerText = answerDraft?.text ?? prompt;
  const outgoingText = quotation
    ? `${quotation.excerpt.split("\n").map(line => `> ${line}`).join("\n")}\n\n${prompt}`
    : prompt;
  const messageTooLong = (answerDraft ? composerText : outgoingText).length > 20000;
  const setComposerText = (value: string) => {
    if (answerDraft) updateAnswerDraft((draft) => ({ ...draft, text: value }));
    else setPrompt(value);
  };
  const busy = assistance.busy || researchActions.busy;
  useEffect(() => {
    if (outputRef.current) outputRef.current.scrollTop = 0;
    if (historySpacer.current) historySpacer.current.style.height = "";
    setHistoryCount(0);
  }, [task?.id]);
  const shownQuestionRequest = useRef<typeof requestedTask>(undefined);
  useEffect(() => {
    if (
      !requestedTask?.questionId ||
      requestedTask.id !== task?.id ||
      !formalQuestions.some((question) => question.id === requestedTask.questionId) ||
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
  }, [requestedTask, researchActions.state, task?.id]);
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
  const editableSource = tasks.find((item) => item.id === originalQuestion?.source.id);
  const editableMessage = editableSource && "editable_message" in editableSource
    ? editableSource.editable_message : undefined;
  const [messageEdit, setMessageEdit] = useState<{
    event_id: number;
    text: string;
    references: ResearchObjectReference[];
  }>();
  useLayoutEffect(() => setMessageEdit(undefined), [study.server.id]);
  const editingMessage = messageEdit && editableMessage?.event_id === messageEdit.event_id;
  const unsentRevision = messageEdit && !editingMessage && !busy && !assistance.loadingTasks &&
    !tasks.some(item => "editable_message" in item && item.editable_message?.event_id === messageEdit.event_id);
  const [questionWhileEditing, setQuestionWhileEditing] = useState(false);
  useLayoutEffect(() => {
    if (!editingMessage) setQuestionWhileEditing(false);
    if (quick && (editingMessage || replyQuestion)) onRequireDiscussion?.();
  }, [quick, editingMessage, replyQuestion, onRequireDiscussion]);
  const editButtonRef = useRef<HTMLButtonElement>(null);
  const restoreEditFocus = useRef(false);
  useLayoutEffect(() => {
    if (!editingMessage && restoreEditFocus.current) {
      restoreEditFocus.current = false;
      editButtonRef.current?.focus({ preventScroll: true });
    }
  }, [editingMessage]);
  const userMessage = originalQuestion
    ? userDiscussionMessage(
      originalQuestion.source,
      originalQuestion.source.id === task?.id ? activity.events : [],
      originalQuestion.text,
    )
    : undefined;
  const savedOnFailure = savedWorkOnFailure(task, activity.events);
  useEffect(() => {
    if (task) assistance.observeMessages?.(task, activity.events);
  }, [task, activity.events, assistance.observeMessages]);
  const draft = { outgoingText, references: discussionReferences, recommendationDraft, discussionOrigin };
  const currentDraft = useRef(draft);
  currentDraft.current = draft;
  const clearOrdinaryDraft = () => {
    onMessageAccepted?.();
    setPrompt("");
    setQuotation(undefined);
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
    if (
      currentDraft.current.outgoingText === message.question &&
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
  const stopTask =
    task && activeTask(task) ? task : [...tasks].reverse().find(activeTask);
  const replyLocked =
    assistance.usagePaused || busy || researchActions.unknown || !researchActions.state?.applicable;
  const composerLocked = assistance.usagePaused || busy ||
    (!!replyQuestion && (replyLocked || !replyQuestion.free_response));
  const reply = async () => {
    if (!replyQuestion || replyLocked || !replyQuestion.free_response || !composerText.trim()) return;
    try {
      await researchActions.reply({
        question_id: replyQuestion.id,
        outcome: "free_text",
        option_id: null,
        text: composerText,
        references: submittedReferences,
      });
      setReplyDrafts((drafts) => {
        if (drafts[replyKey] !== answerDraft) return drafts;
        const next = { ...drafts };
        delete next[replyKey];
        return next;
      });
    } catch {
      /* Keep this question's text and the original operation for retry. */
    }
  };
  const submit = async () => {
    if (!composerText.trim() || assistance.loadingTasks || composerLocked || messageTooLong) return;
    if (replyQuestion) {
      await reply();
      return;
    }
    try {
      const result = await assistance.send(outgoingText, {
        references: submittedReferences,
        ...(!inModal && !discussionReference && !separateDiscussion && !recommendationDraft && inquiryAtSend
          ? { inquiry_id: inquiryAtSend } : {}),
        ...(!quotation && discussionReference ? {viewing: discussionReference} : {}),
        parentTaskId: discussionOrigin ?? (newDiscussion
          ? null
          : (recommendationDraft?.parentTaskId ?? task?.id ?? null)),
        ...(!separateDiscussion && recommendationDraft
          ? { recommendationIndex: recommendationDraft.recommendationIndex }
          : {}),
      });
      if (result) {
        setFocused(current => current === focused ? undefined : current);
        setAcceptedTaskId((result as Task).id);
      }
      if (
        currentDraft.current.outgoingText === outgoingText &&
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
    (!formalQuestions.length || independentSteps) &&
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
  const recommendationLocked = independentSteps
    ? assistance.usagePaused || busy || researchActions.unknown
    : composerLocked;
  const useRecommendation = (recommendationIndex: number) => {
    const step = recommendationSteps?.[recommendationIndex];
    if (
      !step ||
      !recommendationTask ||
      !setRecommendationDraft ||
      recommendationLocked ||
      advancingDelegation
    )
      return;
    if (!recommendationDraft && references.length) clearReferences?.();
    setReplyQuestionId(undefined);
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
    !!replyQuestion || addReference || (editingRecommendation && setRecommendationDraft);
  const receiveAttachment = (attachment: ResearchAttachment) => {
    if (attachment.researchId !== study.server.id) {
      setDropError("此对象属于另一项研究，不能加入当前消息。");
      return;
    }
    setDropError("");
    // An explicit new question belongs to the discussion draft. An ordinary
    // attachment still targets whichever editor the researcher is using.
    if (attachment.intent === "ask") {
      setReplyQuestionId(undefined);
      const [first] = attachment.references;
      if (first?.kind === "activity" && first.source?.kind === "message" && attachment.selectionLabel) {
        const label = attachment.selectionLabel;
        setDraftLabels((prev) => new Map(prev).set(researchReferenceKey(first), label));
      }
      if (first?.kind === "code" && first.row_indices?.length && attachment.selectionLabel) {
        // The workspace clones and deduplicates attachments. Key the display
        // label by its saved source and rows, outside the submission payload.
        const key = researchReferenceKey(first);
        const label = `${attachment.selectionLabel} · ${first.row_indices.length} 条记录`;
        setDraftLabels((prev) => new Map(prev).set(key, label));
      }
      addOrdinaryReferences(attachment.references.filter(hasDiscussionReference));
      if (editingMessage) setQuestionWhileEditing(true);
      else requestAnimationFrame(() => composerRef.current?.focus({ preventScroll: true }));
      return;
    }
    if (messageEdit && messageEdit.event_id === editableMessage?.event_id) {
      setMessageEdit((draft) => {
        if (!draft) return draft;
        return { ...draft, references: appendReferences(draft.references, attachment.references) };
      });
      return;
    }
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
  const pages = task && <AssistantPageLinks task={task} readingHistory={history.length > 0}
    onOpenCandidates={openCandidates} onOpenCoverage={onOpenCoverage} onOpenDelivery={onOpenDelivery} />;
  const canonicalResultQuestion = researchActions.state?.questions.some(
    (question) => question.question === result?.question,
  );
  const answerText = deliveredAnswerText(task, activity.events);
  const findings = result?.claims?.filter((c) => c.basis !== "operation");
  const showActivity = task && showAssistantActivity(
    task, activity.events, answerText, activity.error, assistance.connectionError,
  );
  const interrupted = task?.interrupted_work;
  const linkedTask = interrupted && tasks.find((item) =>
    item.id === interrupted.task_id && item.research_id === task?.research_id,
  );
  const originalWork = linkedTask?.generation === interrupted?.generation ? linkedTask : undefined;
  const resolution = linkedTask?.work_resolution;
  const settledHere = interrupted && resolution && resolution.generation === interrupted.generation
    && resolution.by.task_id === task?.id && resolution.by.generation === task.generation
    ? resolution.disposition : undefined;
  const fulfillmentTask = (original: Task) => {
    const handoff = original.work_resolution;
    return handoff?.disposition === "fulfilled" && handoff.generation === original.generation
      ? tasks.find(item => item.id === handoff.by.task_id && item.generation === handoff.by.generation)
      : undefined;
  };
  const deliveredBy = task && fulfillmentTask(task);
  const readableSources = result?.sources ?? task?.partial_sources ?? [];
  const codeReferenceLabel = (value: Extract<ResearchObjectReference, { kind: "code" }>) => {
    const run = codeRuns.find(({ id }) => id === value.run_id);
    const artifact = run?.artifacts?.find(({ name }) => name === value.artifact_name);
    const title = artifact?.view?.title ?? (artifact && samplingTableTitle(artifact.name, run?.artifacts));
    const table = title || value.artifact_name || "数表";
    if (value.selection_ids?.length)
      return `${title || "图形"}（选中 ${value.selection_ids.length} 项）`;
    if (value.row_indices?.length === 1)
      return `${table}（第 ${value.row_indices[0] + 1} 条记录）`;
    if (value.row_indices?.length)
      return `${table}（选中 ${value.row_indices.length} 条记录）`;
    if (!value.artifact_name) return run?.title ?? "代码运行";
    return title || (value.artifact_name.endsWith(".view.json") ? "研究图形" : value.artifact_name);
  };
  const referenceLabel = (value: ResearchObjectReference) => {
    if (value.kind === "activity") {
      if (value.source?.kind === "message") return "所选消息";
      if (value.source?.kind === "record") return "所选记录原文";
      return value.activity_id ? activityNames[value.activity_id] || "研究活动" : "研究记录";
    }
    return value.kind === "material"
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
            readableSources.find((item) => item.work_id === value.work_id)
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
                        common_sample: "共同样本",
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
                      }[value.kind];
  };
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
              研究助手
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
        {task?.id !== conversation?.id && (
          <button
            type="button"
            className="assistant-return-current"
            onClick={() => {
              setDismissedDelivery(deliveredTaskId);
              setFocused(undefined);
            }}
          >
            返回当前讨论
          </button>
        )}
      </div>
      <div className="assistant-output" role="region" aria-label="讨论内容" ref={outputRef} onWheel={(event) => {
        if (editingMessage || event.deltaY >= 0 || event.ctrlKey || event.currentTarget.scrollTop > 1 ||
            historyCount >= previousRounds.length) return;
        const now = performance.now();
        // Momentum from a single trackpad gesture should open only one round.
        const elapsed = now - lastWheelRound.current;
        lastWheelRound.current = now;
        if (elapsed > 220) showPreviousRound(true);
      }}>
        {!editingMessage && historyCount < previousRounds.length && (
          <button type="button" className="assistant-previous-round" onClick={() => showPreviousRound(false)}>
            <Icon name="history" size={14} /> 查看上一轮
          </button>
        )}
        {!editingMessage && history.map((round) => (
          <AssistantHistoryRound
            key={round.request.id}
            round={round}
            fulfillmentTask={fulfillmentTask(round.request)}
            onFocusTask={id => { setFocused(id); returnFromHistory(); }}
            onNavigate={onNavigate}
            onOpenCandidates={openCandidates}
            onOpenCoverage={onOpenCoverage}
            onReturn={returnFromHistory}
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
        {unsentRevision && (
          <UnsentRevision draft={messageEdit} referenceLabel={referenceLabel}
            onDismiss={() => setMessageEdit(undefined)} />
        )}
        {task && userMessage && originalQuestion ? (
          <>
            <div className="assistant-message assistant-current-message">
              {editingMessage && questionWhileEditing && (
                <p role="status">选区已加入提问草稿。完成或取消本次编辑后可继续提问。</p>
              )}
              {editingMessage ? (
                <AssistantMessageEditor key={messageEdit.event_id}
                  original={editableMessage} draft={messageEdit} busy={busy}
                  onChange={(next) => setMessageEdit({ ...next, event_id: messageEdit.event_id })}
                  onDropAttachment={receiveAttachment} referenceLabel={referenceLabel}
                  onCancel={() => {
                    restoreEditFocus.current = true;
                    setMessageEdit(undefined);
                  }}
                  onSubmit={async () => {
                    if (!assistance.replaceMessage) return;
                    const replacement = await assistance.replaceMessage(
                      messageEdit.event_id, messageEdit.text, messageEdit.references,
                    );
                    setMessageEdit(undefined);
                    setFocused(current => current === focused ? undefined : current);
                    setAcceptedTaskId(replacement.id);
                  }}
                />
              ) : <>
                <div className="user-question">{editableMessage?.text ?? userMessage.text}</div>
              <AssistantMessageActions
                key={`${task.id}:${task.generation}:user`}
                editButtonRef={editButtonRef}
                text={editableMessage?.text ?? userMessage.text}
                onDiscuss={(excerpt) => discussMessage(originalQuestion.source, excerpt, editableMessage?.references ?? userMessage.references)}
                onEdit={!messageEdit && editableMessage && assistance.replaceMessage
                  ? () => setMessageEdit(editableMessage)
                  : undefined}
              />
              </>}
            </div>
            {!editingMessage && <>
            {showActivity && (
              <AssistantActivity
                task={task}
                events={activity.events}
                error={activity.error}
                connectionError={assistance.connectionError}
                onRefreshStatus={() => { void assistance.refresh().catch(() => {}); }}
                onRetry={activity.retry}
                onRetryTask={task.status === "failed" ? () => assistance.command(task, "continue") : undefined}
                retryTaskDisabled={assistance.usagePaused || busy || !!assistance.connectionError}
                names={{
                  variables: variableNames,
                  materials: Object.fromEntries(
                    (study.server.materials ?? []).map((item) => [item.id, item.name]),
                  ),
                }}
              />
            )}
            {task.status === "running" && pages}
            {savedOnFailure && <p className="assistant-task-error">{savedOnFailure}</p>}
            {!answerText && <AssistantWebSources events={activity.events} />}
            {interimEvents.length > 0 && (
              <AssistantMessages
                events={interimEvents}
                finalText={answerText}
                onDiscuss={(text) => discussMessage(task, text, taskMessageReferences(task))}
              />
            )}
            {result?.direction && onOpenDirection && (
              <button type="button" className="assistant-direction" title="在研究图中定位这个问题"
                onClick={() => onOpenDirection(result.direction!.id)}>
                <Icon name="locate" size={15} />
                <span>{result.direction.text}</span>
                <Icon name="arrow-right" size={15} />
              </button>
            )}
            {result?.direction_notice && <p role="status" className="direction-notice">{result.direction_notice}</p>}
            {answerText && (
              <div className="assistant-answer assistant-message">
                <ResearchMarkdown text={answerText} task={task} onOpenDelivery={onOpenDelivery} />
                {(/https?:\/\//i.test(answerText) || result?.claims?.some(c => c.basis === "source")) && <WebReadings
                  research={study.server.id} literature={study.server.literature}
                  task={task.id} text={answerText}
                  citations={result?.claims?.flatMap(c => c.evidence_refs)}
                />}
                {(task.has_citations || Object.keys(task.reply_links ?? {}).length > 0) &&
                  <TraceButton research={study.server.id} target={{kind: "task", id:task.id}} label="查看答复依据" />}
                <AssistantMessageActions
                  key={`${task.id}:${task.generation}:answer`}
                  text={answerText}
                  onDiscuss={(excerpt) => discussMessage(task, excerpt, assistantDiscussionReferences(task))}
                />
              </div>
            )}
            {deliveredBy && (
              <button type="button" className="text-button" onClick={() => setFocused(deliveredBy.id)}>
                查看完成原请求的追问答复
              </button>
            )}
            {answerText && task.status === "succeeded" && settledHere && (
              <small role="status">{{ fulfilled: "这条答复已完成原请求", stopped: "原任务已停止", superseded: "原任务已由这次请求取代" }[settledHere]}</small>
            )}
            {answerText && task.status === "succeeded" && originalWork && !settledHere && (
              <button type="button" className="text-button" onClick={() => setFocused(originalWork.id)}>
                {originalWork.status === "running" ? "原任务正在继续" :
                  originalWork.status === "succeeded" ? "原任务已完成" :
                  originalWork.status === "queued" ? "原任务等待继续" : "查看原任务"}
              </button>
            )}
            {result?.question && !canonicalResultQuestion && (
              <div className="clarification assistant-message">
                  <strong>{result.question}</strong>
                  <p>{formatNumberText(result.reason ?? "")}</p>
                <AssistantMessageActions
                  text={result.question}
                  onDiscuss={(excerpt) => discussMessage(task, excerpt, taskMessageReferences(task))}
                />
                </div>
              )}
            {findings?.length && answerText && result?.direction ? (
              <details className="direction-findings">
                <summary>查看判断及适用条件</summary>
                {findings.map((claim, index) => <div key={index} className="assistant-claim">
                  <ResearchMarkdown text={claim.text} />
                  {claim.qualification && <small>{formatNumberText(claim.qualification)}</small>}
                </div>)}
              </details>
            ) : findings?.map((c, i) => (
              <div className="assistant-claim" key={i}>
                <ResearchMarkdown text={c.text} />
                {c.qualification && (
                  <small>{formatNumberText(c.qualification ?? "")}</small>
                )}

              </div>
            ))}
            {answerText && <AssistantWebSources completed events={activity.events} />}
            <ResultInterpretations
              onNavigate={onNavigate}
              study={study}
              task={task}
              sources={readableSources}
              openCard={openCard}
            />
            <AssistantSources study={study} task={task.id} sources={readableSources}
              openSource={openSource} onNavigate={onNavigate} />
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
            {task.status !== "running" && pages}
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
              answeringQuestionId={replyQuestion?.id}
              onWriteReply={(id) => {
                setReplyQuestionId(id);
                onNewDiscussionChange?.(false);
                requestAnimationFrame(() => composerRef.current?.focus());
              }}
            />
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
                independent={independentSteps}
                disabled={!!recommendationLocked}
                hasDraft={
                  !!prompt ||
                  (recommendationDraft?.references.length ?? references.length) > 0
                }
                onUse={useRecommendation}
              />
            ) : null}
            </>}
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
          {task && !editingMessage && (
            <>
              {!!result?.plan_reviews?.length && (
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

                </div>
              )}
            </>
          )}
        </div>
        <div ref={historySpacer} aria-hidden="true" />
      </div>
      {!editingMessage && <form
        aria-label={replyQuestion ? "回答问题" : "撰写消息"}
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
        {!quotation && !replyQuestion && discussionReference && hasDiscussionReference(discussionReference) &&
          !submittedReferences.some(item => researchReferenceKey(item) === researchReferenceKey(discussionReference)) && (
          <div className="assistant-viewing">
            <strong>当前查看</strong> {referenceLabel(discussionReference)}
          </div>
        )}
        {quotation && !replyQuestion && (
          <div className="assistant-quoted-origin" role="group" aria-label="正在回复">
            <Icon name="reply" size={15} />
            <span title={quotation.excerpt}>{quotation.excerpt}</span>
            <button type="button" title="取消引用" aria-label="取消引用" onClick={() => {
              setQuotation(undefined);
              composerRef.current?.focus();
            }}><Icon name="close" size={13} /></button>
          </div>
        )}
        <div className="workspace-reference-list" aria-label="消息引用">
          {quick && submittedReferences.length > 0 && <strong>随消息发送</strong>}
          {submittedReferences.slice(0, 2).map((value, index) => (
            <span
              key={JSON.stringify(value)}
              title={
                value.kind === "variable" ? value.measurement.id
                  : value.kind === "code" ? value.artifact_name ?? undefined : undefined
              }
            >
              {hasObjectDetail(value) ? <AssistantDetail
                title={draftLabels.get(researchReferenceKey(value)) ?? referenceLabel(value)}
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
                  {submittedReferences.slice(2).map((value, extraIndex) => (
                    <div key={JSON.stringify(value)}>
                      <strong>{draftLabels.get(researchReferenceKey(value)) ?? referenceLabel(value)}</strong>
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
                        aria-label={`移除引用 ${extraIndex + 3}`}
                        onClick={() => removeComposerReference(extraIndex + 2)}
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
        {replyQuestion && (
          <div className="assistant-compose-mode">
            <label htmlFor="assistant-free-reply">回答：{replyQuestion.question}</label>
            <button type="button" onClick={() => {
              setReplyQuestionId(undefined);
              composerRef.current?.focus();
            }}>退出回答</button>
          </div>
        )}
        <textarea
          ref={composerRef}
          style={{ height: composerHeight, maxHeight: "min(220px, 35vh)", resize: "none" }}
          id="assistant-free-reply"
          aria-label="助手消息"
          placeholder={
            replyQuestion
              ? replyQuestion.free_response
                ? "填写你的回答…"
                : "请选择上方建议"
              : task?.status === "running" && !newDiscussion
                ? "向助手追问…"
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
          <small role="status">{assistance.usagePauseReason === "usage-unavailable"
            ? "本研究有一次调用的用量暂时无法核对，助手已暂停。"
            : "本研究的助手调用已达用量上限，已暂停。"}已有成果仍可查看。请联系管理员。</small>
        )}
        {!assistance.usagePaused && assistance.error && assistance.error !== task?.error && (
          <small role="alert" className="inline-error">
            {assistance.error}
          </small>
        )}
        {!showActivity && assistance.connectionError && (
          <small role="status" className="connection-status">
            {assistance.connectionError}
          </small>
        )}
        <div className="compose-actions">
          <WebSearchPermission enabled={study.server.web_search_enabled} available={webSearchAvailable}
            locked={!!stopTask || busy || assistance.loadingTasks || !!study.error}
            saving={study.draft?.web_search_enabled !== study.server.web_search_enabled && !study.error}
            change={(enabled) => {
              study.edit({ web_search_enabled: enabled });
              void study.flush().catch(() => {}); // The workbench owns save errors and retry.
            }} />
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
          <button
            type="submit"
            title={`${submitLabel}（Ctrl / ⌘ Enter）`}
            className="primary"
            disabled={assistance.loadingTasks || !!composerLocked || !composerText.trim() || messageTooLong}
          >
            {submitLabel}
            <Icon
              name={assistance.submitting || researchActions.busy ? "loader" : "arrow-right"}
              size={15}
            />
          </button>
        </div>
      </form>}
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
