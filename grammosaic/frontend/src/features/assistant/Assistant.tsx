import { useBrowserDrafts } from "../../shared/browserDrafts";
import { readComposer, writeComposer, type QuestionDraft, type LocalComposer } from "./composerDraft";
import { interruptedAnswer, linkedWork, pairedReadings, questionPosition } from "./pairedReadings";
import { locatedSampleTitle } from "../samples/sampleReadings";
import { memberFocusLabel } from "../code/chartMemberTables";
import { TraceButton } from "../evidence/EvidenceReader";
import type { ReadingCaption } from "../../shared/ResearchElement";
import { samplingTableTitle } from "../../shared/samplingArtifacts";
import { hasDiscussionReference, hasObjectDetail, SampleHistory } from "./DiscussionContext";
import type { ComposerTarget } from "../../shared/ResearchElement";
import { formatNumberText } from "../../shared/formatNumberText";
import { ModalDiscussionContext } from "../../shared/ModalAssistant";
import {
  PendingReferenceReading,
  type OpenExploration,
} from "./ReferenceReading";
import { ResearchMarkdown } from "./ResearchMarkdown";
import { AssistantMessageActions } from "./AssistantMessageActions";
import { AssistantHistoryRound, type DiscussionRound } from "./AssistantHistory";
import { AssistantPageLinks, ReplyEvidence, ReplyFindings } from "./AssistantPageLinks";
import {
  assistantMessageId,
  userDiscussionMessage,
} from "./discussionMessages";
import type { MessageCommands } from "../../shared/MessageDiscussion";
import { Icon } from "../../shared/Icon";
import { WebSearchPermission } from "../../shared/WebSearchPermission";
import { activeTask, deliveredAnswerText } from "./taskState";
import type { Task } from "./taskState";
import {
  AssistantActivity,
  showAssistantActivity,
  AssistantWebSources,
  AssistantMessages,
  StageReplies,
  stageReplies,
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
  isMessageCitation,
  type ResearchAttachment,
} from "../../shared/ResearchElement";
import type { CodeRunSummary } from "../../shared/api/code";
import { useResearchActions } from "./useResearchActions";
import { unansweredQuestions, ResearchActions } from "./ResearchActions";
import { AssistantDetail, DiscussionContext } from "./DiscussionContext";
import { DraftReadingNotice, withDiscussion, readingKey, type DraftReading } from "./DraftReading";
import { AssistantSources } from "./AssistantSources";
import { AssistantMessageEditor, UnsentRevision } from "./AssistantMessageEditor";
import type {
  EvidenceNavigation,
  ReadingPosition,
} from "../sources/evidenceNavigation";
import { fileTitle, selectedFile, type DraftAddition } from "../files/discussionFiles";
import { DiscussionFiles } from "../files/DiscussionFiles";
import { RecommendationInput } from "./RecommendationInput";
import type { DiscussionSurface } from "./DiscussionSketch";

import { useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AssistantModalContext } from "../../shared/ModalAssistant";
import type { Study } from "../../shared/study";

export type RecommendationDraft = {
  parentTaskId: string;
  recommendationIndex: number;
  references: ResearchObjectReference[];
};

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
  discussionSurface,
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
  questionHost,
  onRequireDiscussion,
  onComposerTarget,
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
  replaceReferences,
  clearReferences,
  inquiryAtSend,
  inquiryTitle,
  onOpenDirection,
  recommendationDraft,
  setRecommendationDraft,
  newDiscussion = false,
  onNewDiscussionChange,
  beforeReply,
  requestedTask,
  resumeDiscussion = true,
  onDisplayedDiscussion,
  onReadHistory,
  visibleReading,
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
  discussionSurface?: DiscussionSurface;
  workStatusManaged?: boolean;
  onExpand?: () => void;
  embeddedHeader?: boolean;
  expanded?: boolean;
  study: Study;
  webSearchAvailable?: boolean;
  variableNames?: Record<string, string>;
  activityNames?: Record<string, string>;
  requestedTask?: { id: string; questionId?: string; pair?: number };
  resumeDiscussion?: boolean;
  onReadHistory?: () => void;
  visibleReading?: { reference: ResearchObjectReference | null; caption?: ReadingCaption };
  onDisplayedDiscussion?: (taskId?: string) => void;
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
  replaceReferences?: (values: ResearchObjectReference[]) => void;
  clearReferences?: () => void;
  inquiryAtSend?: string;
  inquiryTitle?: (id: string) => string | undefined;
  onOpenDirection?: (id: string) => void;
  recommendationDraft?: RecommendationDraft | null;
  setRecommendationDraft?: (draft: RecommendationDraft | null) => void;
  newDiscussion?: boolean;
  onNewDiscussionChange?: (value: boolean) => void;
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
  questionHost?: HTMLElement | null;
  onRequireDiscussion?: () => void;
  onComposerTarget?: (value: ComposerTarget) => void;
  onOpenCoverage?: (taskId: string) => void;
}) {
  const modal = useContext(AssistantModalContext);
  const inModal = !!modal;
  const sketchSurface = modal
    ? modal.panel && { ...modal.panel, blank: false }
    : discussionSurface;
  const { book, status: draftStatus } = useBrowserDrafts();
  const restored = useMemo(() => readComposer(book, study.server.id), [book, study.server.id]);
  const [focused, setFocused] = useState<string>();
  const savedDiscussion = useRef(resumeDiscussion ? study.context?.reading_place?.discussion : null);
  const [replacedReading, setReplacedReading] = useState(false);
  const [dismissedDelivery, setDismissedDelivery] = useState<string>();
  const [acceptedTaskId, setAcceptedTaskId] = useState<string>();
  const [draftReading, setDraftReading] = useState<DraftReading | undefined>(restored?.reading);
  const [choosingFile, setChoosingFile] = useState(false);
  const [scopeUndo, setScopeUndo] = useState<{
    reading: DraftReading;
    references: ResearchObjectReference[];
    labels: Map<string, string>;
  }>();
  const [historyOwner, setHistoryOwner] = useState<string>();
  const [historyCount, setHistoryCount] = useState(0);
  const loadedStudy = useRef(study.server.id);
  useEffect(() => {
    // On mount the initializers already restored this draft. Replaying it
    // here could overwrite a parent resolved during the first layout.
    if (loadedStudy.current === study.server.id) return;
    loadedStudy.current = study.server.id;
    setFocused(undefined);
    setHistoryCount(0);
    setDismissedDelivery(undefined);
    setAcceptedTaskId(undefined);
    setDraftReading(restored?.reading);
    setScopeUndo(undefined);
  }, [study.server.id]);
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
  const [draftLabels, setDraftLabels] = useState(new Map<string, string>(restored?.labels));
  const tasks = assistance.tasks;
  const conversation = currentConversationTask(tasks, study.server.delegations);
  const rememberDiscussion = (id?: string) => {
    const target = tasks.find(item => item.id === id);
    const discussion = target?.generation
      ? { task_id: target.id, generation: target.generation } : null;
    if (discussion || study.context?.reading_place?.discussion)
      study.updateContext({ reading_place: { discussion } });
    setReplacedReading(false);
  };
  const readTask = (id?: string) => {
    savedDiscussion.current = null;
    setFocused(id);
    rememberDiscussion(id);
  };
  useEffect(() => {
    if (requestedTask) {
      setHistoryCount(0);
      readTask(requestedTask.id);
      setReplyQuestionId(undefined);
    }
  }, [requestedTask]);
  useEffect(() => {
    const saved = savedDiscussion.current;
    if (!saved || assistance.loadingTasks || !tasks.length) return;
    savedDiscussion.current = null;
    const match = tasks.find(item => item.id === saved.task_id && item.generation === saved.generation);
    if (!match) setReplacedReading(true);
    else if (match.id !== conversation?.id) setFocused(match.id);
  }, [tasks, assistance.loadingTasks, conversation?.id]);
  const focusedTask = tasks.find((item) => item.id === focused);
  // Tasks are in creation order. A newly delivered background turn may follow
  // the conversation, but an old delivery cannot take over a newer question.
  const delivery = conversation && deliveredTaskId && deliveredTaskId !== dismissedDelivery
    ? tasks.slice(tasks.indexOf(conversation) + 1).find(item => item.id === deliveredTaskId)
    : undefined;
  const readingHistory = historyCount ? tasks.find(item => item.id === historyOwner) : undefined;
  const task = focusedTask ?? readingHistory ?? delivery ?? conversation;
  useEffect(() => {
    onDisplayedDiscussion?.(historyCount ? undefined : task?.id);
    return () => onDisplayedDiscussion?.(undefined);
  }, [task?.id, historyCount, onDisplayedDiscussion]);
  const previousRounds = discussionRoundsBefore(tasks, task, study.server.delegations);
  const history = previousRounds.slice(Math.max(0, previousRounds.length - historyCount));
  const showPreviousRound = (keepPosition: boolean) => {
    const anchor = outputRef.current?.querySelector<HTMLElement>(
      ".assistant-history-round, .assistant-current-message",
    );
    if (keepPosition && anchor) historyAnchor.current = { top: anchor.getBoundingClientRect().top, element: anchor };
    if (!historyCount) {
      setHistoryOwner(task?.id);
      onReadHistory?.();
    }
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
  const unanswered = unansweredQuestions(researchActions.state, task);
  const formalQuestions = researchActions.state?.applicable ? unanswered : [];
  const independentSteps =
    formalQuestions.length > 0 && formalQuestions.every((question) => !question.blocking);
  const [replyQuestionId, setReplyQuestionId] = useState<string>();
  const [replyDrafts, setReplyDrafts] = useState<Record<string, QuestionDraft>>(restored?.replies ?? {});
  const replyQuestion = !newDiscussion
    ? unanswered.find((question) => question.id === replyQuestionId)
    : undefined;
  const answerKey = (id: string) => JSON.stringify([study.server.id, task?.id, task?.generation, id]);
  const replyKey = replyQuestion ? answerKey(replyQuestion.id) : "";
  const answerDraft = replyKey ? replyDrafts[replyKey] ?? emptyQuestionDraft : undefined;
  const updateAnswerDraft = (change: (draft: QuestionDraft) => QuestionDraft) => {
    setReplyDrafts((drafts) => ({
      ...drafts, [replyKey]: change(drafts[replyKey] ?? emptyQuestionDraft),
    }));
  };
  // A filled recommendation can explicitly have no references.
  const ordinaryReferences =
    recommendationDraft?.references.filter(hasDiscussionReference) ?? attachedReferences;
  const editingRecommendation = !replyQuestion && recommendationDraft;
  const submittedReferences = answerDraft?.references ?? ordinaryReferences;
  const hasEvidence = ordinaryReferences.some(ref => !isMessageCitation(ref));
  // An old answer or background delivery can be on screen while a new
  // question belongs to the current conversation. Existing drafts and
  // explicit replies keep their own destinations below.
  const currentParent = {
    parentTaskId: newDiscussion ? null : conversation?.id ?? null,
    ...(!newDiscussion && assistance.loadingTasks && { pendingParent: true }),
  };
  const currentReading: DraftReading = {
    ...currentParent,
    caption: visibleReading?.reference && discussionReference &&
      researchReferenceKey(visibleReading.reference) === researchReferenceKey(discussionReference)
      ? visibleReading.caption : undefined,
    ...(!inModal && !discussionReference && !newDiscussion && inquiryAtSend
      ? { inquiry_id: inquiryAtSend } : {}),
    ...(discussionReference && hasDiscussionReference(discussionReference)
      ? { viewing: discussionReference } : {}),
  };
  const savedReading = draftReading ?? (recommendationDraft && !newDiscussion
    ? { ...currentReading, parentTaskId: recommendationDraft.parentTaskId }
    : currentReading);
  // Persist the distinction between waiting for the list and deliberately
  // starting without a parent, even if the tab closes before loading ends.
  useLayoutEffect(() => {
    if (assistance.loadingTasks || !draftReading?.pendingParent) return;
    setDraftReading({ ...draftReading, pendingParent: undefined, parentTaskId: currentParent.parentTaskId });
  }, [assistance.loadingTasks, draftReading, currentParent.parentTaskId]);
  const destination = {
    parentTaskId: savedReading.parentTaskId,
    ...(savedReading.parentEventId != null && { parentEventId: savedReading.parentEventId }),
    ...(savedReading.viewing && { viewing: savedReading.viewing }),
    ...(!savedReading.explicitParent && savedReading.inquiry_id && { inquiry_id: savedReading.inquiry_id }),
    ...(savedReading.reading_cleared && !hasEvidence && { reading_cleared: true }),
  };
  const currentReadingKey = readingKey(currentReading);
  const selectedTask = savedReading.parentEventId == null
    ? undefined : tasks.find(item => item.id === savedReading.parentTaskId);
  // A retry can keep the task id but change the question. Do not display the
  // later question or submit its recommendation for an earlier utterance.
  const earlierMessage = !!selectedTask && selectedTask.generation > 1 && !(
    ("user_message_event_id" in selectedTask && selectedTask.user_message_event_id === savedReading.parentEventId) ||
    ("assistant_message_event_id" in selectedTask && selectedTask.assistant_message_event_id === savedReading.parentEventId)
  );
  const separateDiscussion = newDiscussion ||
    (!!recommendationDraft && (earlierMessage || destination.parentTaskId !== recommendationDraft.parentTaskId));
  // A saved result can add a host turn to the same discussion. Compare the
  // researcher's message for display only. The draft keeps its exact parent.
  const draftDiscussion = (id: string | null) => {
    const item = tasks.find(value => value.id === id);
    return item && taskQuestion(item);
  };
  const discussionKey = (id: string | null) => draftDiscussion(id)?.source.id ?? id;
  const changedParent = !savedReading.pendingParent && !assistance.loadingTasks &&
    (earlierMessage || discussionKey(savedReading.parentTaskId) !== discussionKey(currentParent.parentTaskId));
  const selectedQuestion = earlierMessage ? "选定的原消息" : draftDiscussion(savedReading.parentTaskId)?.text;
  const readingChanged = !savedReading.reading_cleared &&
    readingKey(withDiscussion(savedReading, currentParent)) !== currentReadingKey;
  const viewing = currentReading.viewing;
  const showViewing = viewing && (!!prompt.trim() || (viewing.kind === "code"
    ? !!(viewing.row_indices?.length || viewing.selection_ids?.length)
    : viewing.kind === "visualization" || viewing.kind === "exploration"
      ? !!(viewing.object_keys?.length || viewing.selection_label)
      : true));
  const viewingCited = viewing && submittedReferences.some(item =>
    researchReferenceKey(item) === researchReferenceKey(viewing));
  const rememberScope = () => setScopeUndo({
    reading: savedReading,
    references: ordinaryReferences,
    labels: draftLabels,
  });
  const detachReading = () => {
    rememberScope();
    setDraftReading(withDiscussion({ parentTaskId: null, reading_cleared: true }, savedReading));
    composerRef.current?.focus({ preventScroll: true });
  };
  const changeReading = () => {
    rememberScope();
    setDraftReading(withDiscussion(currentReading, savedReading));
    composerRef.current?.focus({ preventScroll: true });
  };
  const undoScope = () => {
    if (!scopeUndo) return;
    setDraftReading(withDiscussion(scopeUndo.reading, savedReading));
    if (recommendationDraft) {
      setRecommendationDraft?.({ ...recommendationDraft, references: scopeUndo.references });
    } else if (replaceReferences) replaceReferences(scopeUndo.references);
    else {
      for (let i = references.length - 1; i >= 0; --i) removeReference?.(i);
      scopeUndo.references.forEach(value => addReference?.(value));
    }
    setDraftLabels(scopeUndo.labels);
    setScopeUndo(undefined);
    composerRef.current?.focus({ preventScroll: true });
  };
  const canReplace = (item: ResearchObjectReference) => !answerDraft &&
    (replaceReferences || editingRecommendation) && !viewingCited && viewing?.kind === "code" &&
    item.kind === "code" && (viewing.selection_ids?.length || viewing.row_indices?.length) &&
    item.run_id === viewing.run_id && item.artifact_name === viewing.artifact_name;
  const replaceSelection = (at: number) => {
    if (!viewing || !canReplace(ordinaryReferences[at])) return;
    rememberScope();
    const updated = ordinaryReferences.map((item, index) => index === at ? structuredClone(viewing) : item);
    if (editingRecommendation) setRecommendationDraft?.({ ...editingRecommendation, references: updated });
    else replaceReferences?.(updated);
    const label = currentReading.caption?.label;
    if (label) setDraftLabels(prev => new Map(prev).set(researchReferenceKey(viewing), label));
    composerRef.current?.focus({ preventScroll: true });
  };
  const addOrdinaryReferences = (values: ResearchObjectReference[]) => {
    if (!values.length) return;
    // A quote leaves the selected row alone. When adding another data source
    // to an existing draft, retain its pinned selection as an explicit citation.
    const addingData = values.some(ref => !isMessageCitation(ref));
    const pinned = !hasEvidence && addingData && draftReading?.viewing;
    const updated = appendReferences(ordinaryReferences, pinned ? [pinned, ...values] : values);
    if (updated.length === ordinaryReferences.length) return;
    rememberScope();
    if (addingData) setDraftReading(withDiscussion(currentParent, savedReading));
    else if (!draftReading) setDraftReading(savedReading);
    const label = savedReading.caption?.label;
    if (pinned && label) setDraftLabels(prev => new Map(prev).set(researchReferenceKey(pinned), label));
    if (recommendationDraft) setRecommendationDraft?.({ ...recommendationDraft, references: updated });
    else if (addReference) updated.slice(ordinaryReferences.length).forEach(addReference);
  };
  const addComposerReferences = (values: ResearchObjectReference[]) => {
    const additions = values.filter(hasDiscussionReference);
    if (answerDraft) {
      updateAnswerDraft((draft) => ({ ...draft, references: appendReferences(draft.references, additions) }));
    } else addOrdinaryReferences(additions);
  };
  const focusOrdinary = () => {
    setReplyQuestionId(undefined);
    onComposeEdit?.();
    requestAnimationFrame(() => composerRef.current?.focus({ preventScroll: true }));
  };
  const commands: MessageCommands = {
    onContinue(taskId, eventId) {
      onNewDiscussionChange?.(false);
      setDraftReading(withDiscussion(savedReading, { parentTaskId: taskId, explicitParent: true, parentEventId: eventId }));
      focusOrdinary();
    },
    onQuote(reference, label) {
      setDraftLabels(prev => new Map(prev).set(researchReferenceKey(reference), label));
      addOrdinaryReferences([reference]);
      focusOrdinary();
    },
  };
  const removeComposerReference = (index: number) => {
    if (answerDraft) {
      updateAnswerDraft((draft) => ({ ...draft, references: draft.references.filter((_, i) => i !== index) }));
      return;
    }
    const removed = ordinaryReferences[index];
    if (!removed) return;
    if (!isMessageCitation(removed) &&
        !ordinaryReferences.some((ref, at) => index !== at && !isMessageCitation(ref))) detachReading();
    else rememberScope();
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
  const outgoingText = prompt;
  const messageTooLong = composerText.length > 20000;
  const setComposerText = (value: string) => {
    if (answerDraft) updateAnswerDraft((draft) => ({ ...draft, text: value }));
    else {
      const keepReading = value.trim() || savedReading.reading_cleared || savedReading.explicitParent || ordinaryReferences.length;
      setDraftReading(keepReading ? savedReading : undefined);
      if (!keepReading) setScopeUndo(undefined);
      setPrompt(value);
    }
  };
  const writeReply = (id: string, addition?: DraftAddition) => {
    setReplyQuestionId(id);
    onNewDiscussionChange?.(false);
    if (addition) {
      const key = answerKey(id);
      setReplyDrafts(drafts => {
        const prior = drafts[key] ?? emptyQuestionDraft;
        return {...drafts, [key]: {
          references: appendReferences(prior.references, addition.references),
          text: [prior.text, addition.text].filter(Boolean).join("\n"),
        }};
      });
    }
    requestAnimationFrame(() => composerRef.current?.focus({ preventScroll: true }));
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
    const disclosure = question.closest("details");
    if (disclosure) disclosure.open = true;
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
  const latestInput = editableSource && "editable_message" in editableSource
    ? editableSource.editable_message : undefined;
  const editableMessage = latestInput && latestInput.references.every(isMessageCitation) && editableSource?.viewing
    ? { ...latestInput, references: [...latestInput.references, editableSource.viewing] } : latestInput;
  const [messageEdit, setMessageEdit] = useState<LocalComposer["revision"]>(restored?.revision);
  const [draftWeb,setDraftWeb] = useState(restored?.web);
  useLayoutEffect(() => {
    setMessageEdit(restored?.revision);
    setDraftWeb(restored?.web);
    setDraftLabels(new Map(restored?.labels));
    setReplyDrafts(restored?.replies ?? {});
  }, [study.server.id]);
  const web = draftWeb ?? study.draft?.web_search_enabled ?? study.server.web_search_enabled;
  const changedWeb = draftWeb !== undefined && webSearchAvailable !== false &&
    study.server.web_search_enabled !== draftWeb && study.server.web_search_enabled === study.draft?.web_search_enabled;
  useLayoutEffect(() => {
    if (!book) return;
    writeComposer(book, study.server.id, {prompt, references, web, labels:[...draftLabels], reading:draftReading,
      revision:messageEdit, recommendation:recommendationDraft, newDiscussion, replies:replyDrafts});
  }, [book,study.server.id,prompt,references,draftLabels,draftReading,messageEdit,recommendationDraft,
      newDiscussion,replyDrafts,web]);
  const editingMessage = messageEdit && editableMessage?.event_id === messageEdit.event_id;
  useEffect(() => {
    if (!draftLabels.size) return;
    const active = new Set([...ordinaryReferences, ...(messageEdit?.references ?? []),
      ...Object.values(replyDrafts).flatMap(draft => draft.references)].map(researchReferenceKey));
    const retained = [...draftLabels].filter(([key]) => active.has(key));
    if (retained.length !== draftLabels.size) setDraftLabels(new Map(retained));
  }, [ordinaryReferences, messageEdit, replyDrafts, draftLabels]);
  useLayoutEffect(() => {
    onComposerTarget?.(editingMessage ? "edit" : replyQuestion ? "answer" : "ordinary");
    return () => onComposerTarget?.("ordinary");
  }, [onComposerTarget, editingMessage, replyQuestion?.id]);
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
  const originalEvents = useAssistantEvents(study.server.id, editableSource,
    !!editableSource && editableSource.id !== task?.id &&
    (editableSource.generation > 1 || editableSource.question !== originalQuestion?.text));
  const userMessage = originalQuestion
    ? userDiscussionMessage(
      originalQuestion.source,
      originalQuestion.source.id === task?.id ? activity.events : originalEvents.events,
      originalQuestion.text,
    )
    : undefined;
  const savedOnFailure = savedWorkOnFailure(task, activity.events);
  useEffect(() => {
    if (task) assistance.observeMessages?.(task, activity.events);
  }, [task, activity.events, assistance.observeMessages]);
  const destinationKey = readingKey(destination);
  const draft = { outgoingText, references: ordinaryReferences, recommendationDraft, destinationKey };
  const currentDraft = useRef(draft);
  currentDraft.current = draft;
  const clearOrdinaryDraft = () => {
    setHistoryCount(0);
    onMessageAccepted?.();
    setDraftReading(undefined);
    setScopeUndo(undefined);
    setPrompt("");
    setDraftWeb(undefined);
    if (currentDraft.current.recommendationDraft) {
      setRecommendationDraft?.(null);
      if (newDiscussion) onNewDiscussionChange?.(false);
    } else clearReferences?.();
  };
  const acknowledged = useRef<string | undefined>(undefined);
  const sentLabels = useRef(new Map<string, string>());
  const verifying = useRef(false);
  const [recoveredReceipt, setRecoveredReceipt] = useState(false);
  useEffect(() => {
    if (assistance.unconfirmed) verifying.current = true;
    else if (!assistance.submitting && !assistance.acceptedMessage) verifying.current = false;
  }, [assistance.unconfirmed, assistance.submitting]);
  useEffect(() => {
    if (!recoveredReceipt) return;
    const timeout = window.setTimeout(() => setRecoveredReceipt(false), 5500);
    return () => window.clearTimeout(timeout);
  }, [recoveredReceipt]);
  useEffect(() => {
    const message = assistance.acceptedMessage;
    if (!message || acknowledged.current === message.operationId) return;
    acknowledged.current = message.operationId;
    if (verifying.current) {
      setRecoveredReceipt(true);
      verifying.current = false;
    }
    if (
      currentDraft.current.outgoingText === message.question &&
      (!message.destinationKey || currentDraft.current.destinationKey === message.destinationKey) &&
      JSON.stringify(currentDraft.current.references) ===
        JSON.stringify(message.references) &&
      message.recommendationIndex ===
        (separateDiscussion
          ? undefined
          : recommendationDraft?.recommendationIndex) &&
      (!recommendationDraft ||
        tasks.find((item) => item.id === message.taskId)?.parent_id ===
          destination.parentTaskId)
    ) {
      clearOrdinaryDraft();
    }
  }, [assistance.acceptedMessage]);
  const stopTask =
    task && activeTask(task) ? task : [...tasks].reverse().find(activeTask);
  const webLocked = busy || assistance.loadingTasks || !!study.error ||
    (!!stopTask && !study.server.web_search_enabled);
  const webNotice = study.error ? "请先处理工作台中的保存错误，再核对网页搜索设置。"
    : !stopTask ? undefined
    : !study.server.web_search_enabled ? "网页搜索已关闭。已发出的请求无法撤回。任务结束后可重新开启。"
    : webLocked ? undefined
    : "关闭并保存后，从下一次请求起禁用网页搜索。已发出的请求无法撤回。";
  const replyLocked =
    busy || researchActions.unknown || !researchActions.state?.applicable;
  const composerLocked = busy ||
    (!!replyQuestion && (replyLocked || !replyQuestion.free_response));
  const replyText = answerDraft && !composerText.trim() &&
      answerDraft.references.some(r => r.kind === "upload")
    ? "请使用这条回答所附的文件。" : composerText;
  const missingUpload = [...submittedReferences, ...(!answerDraft && destination.viewing ? [destination.viewing] : [])]
    .some(ref => ref.kind === "upload" && !selectedFile(ref, study.server.files ?? []));
  const sendDisabled = missingUpload || changedWeb || assistance.loadingTasks || composerLocked || !replyText.trim() || messageTooLong ||
    !!assistance.unconfirmed;
  const reply = async () => {
    if (!replyQuestion || replyLocked || !replyQuestion.free_response || !replyText.trim()) return;
    try {
      await researchActions.reply({
        question_id: replyQuestion.id,
        outcome: "free_text",
        option_id: null,
        text: replyText,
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
    if (sendDisabled) return;
    if (replyQuestion) {
      await reply();
      return;
    }
    try {
      setRecoveredReceipt(false);
      sentLabels.current = new Map(draftLabels);
      if (destination.viewing && savedReading.caption?.label)
        sentLabels.current.set(researchReferenceKey(destination.viewing), savedReading.caption.label);
      const result = await assistance.send(outgoingText, {
        references: submittedReferences,
        ...destination,
        ...(!separateDiscussion && recommendationDraft
          ? { recommendationIndex: recommendationDraft.recommendationIndex }
          : {}),
      });
      if (result) {
        setFocused(current => current === focused ? undefined : current);
        if (focused || study.context?.reading_place?.discussion) rememberDiscussion();
        setAcceptedTaskId((result as Task).id);
      }
      if (
        currentDraft.current.outgoingText === outgoingText &&
        currentDraft.current.destinationKey === destinationKey &&
        JSON.stringify(currentDraft.current.references) ===
          JSON.stringify(submittedReferences) &&
        currentDraft.current.recommendationDraft?.parentTaskId ===
          recommendationDraft?.parentTaskId &&
        currentDraft.current.recommendationDraft?.recommendationIndex ===
          recommendationDraft?.recommendationIndex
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
        ["active", "waiting", "delivering", "needs_input"].includes(
          delegation.status,
        ),
    ) ?? false;
  const recommendationLocked = independentSteps
    ? busy || researchActions.unknown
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
    const existing = ordinaryReferences;
    const continuing = (!draftReading && !prompt.trim()) || savedReading.parentTaskId === recommendationTask.id;
    if (!recommendationDraft && references.length && continuing) clearReferences?.();
    setReplyQuestionId(undefined);
    if (continuing) setRecommendationDraft({
      parentTaskId: recommendationTask.id,
      recommendationIndex,
      references: appendReferences(existing, structuredClone(step.references ?? [])),
    });
    else if (recommendationDraft) {
      setRecommendationDraft({ ...recommendationDraft, references: appendReferences(existing, step.references ?? []) });
    } else {
      step.references?.forEach(ref => addReference?.(ref));
    }
    onComposeEdit?.();
    setDraftReading(continuing ? withDiscussion(savedReading, { parentTaskId: recommendationTask.id }) : savedReading);
    setScopeUndo(undefined);
    setPrompt(prompt.trim() ? prompt + "\n" + step.message : step.message);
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
    const [first] = attachment.references;
    if (first && attachment.selectionLabel && (
      first.kind === "common_sample" ||
      (first.kind === "literature" && first.identity) ||
      (first.kind === "activity" && first.source?.kind === "message") ||
      (first.kind === "code" && (first.row_indices?.length || first.selection_ids?.length))
    )) {
      const label = first.kind === "code" && first.row_indices && first.row_indices.length > 1
        ? `${attachment.selectionLabel}（${first.row_indices.length} 条记录）` : attachment.selectionLabel;
      setDraftLabels(prev => new Map(prev).set(researchReferenceKey(first), label));
    }
    // An explicit new question belongs to the discussion draft. An ordinary
    // attachment still targets whichever editor the researcher is using.
    if (attachment.intent === "ask") {
      setReplyQuestionId(undefined);
      if (attachment.continueFrom) commands.onContinue?.(attachment.continueFrom.taskId, attachment.continueFrom.eventId);
      else addOrdinaryReferences(attachment.references.filter(hasDiscussionReference));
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
    if (canDropReference || attachmentRequest.continueFrom) receiveAttachment(attachmentRequest);
  }, [attachmentRequest, canDropReference]);
  const result = task?.result;
  const answerText = deliveredAnswerText(task, activity.events);
  const pages = task && <AssistantPageLinks task={task} readingHistory={history.length > 0}
    stageLinks={!answerText ? stageReplies(task, activity.events).at(-1)?.links : undefined}
    onOpenCandidates={openCandidates} onOpenCoverage={onOpenCoverage} onOpenDelivery={onOpenDelivery} />;
  const canonicalResultQuestion = researchActions.state?.questions.some(
    (question) => question.question === result?.question,
  );
  const checks = [...new Set(activity.events.flatMap(({ kind, data }) =>
    kind === "tool_completed" && data.tool === "exploration.masked_prediction" &&
    data.status === "ok" && typeof data.result_ref === "string" ? [data.result_ref] : []))];
  const hasWorkDetails = workStatusManaged && !!matchingActivity;
  const showActivity = task && showAssistantActivity(
    task, activity.events, answerText, activity.error, assistance.connectionError,
  );
  const interrupted = task?.interrupted_work;
  const originalWork = interruptedAnswer(task, tasks);
  // Stopping an operation advances its generation. Its resolution still names
  // the generation interrupted by this question, even though it cannot reopen.
  const resolution = linkedWork(task, tasks)?.work_resolution;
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
  const choices = originalWork && onOpenDelivery ? pairedReadings(originalWork) : [];
  const [returnToQuestion, setReturnToQuestion] = useState<{
    question: string; generation: number; research: string;
    original: string; revision: number; scroll: number;
    position?: ReadingPosition;
  }>();
  const back = returnToQuestion;
  const returnTask = back && task?.id === back.original && task.generation === back.revision &&
    task.research_id === back.research &&
    tasks.find(item => item.id === back.question && item.generation === back.generation &&
      item.research_id === back.research && interruptedAnswer(item, tasks) === task);
  const pairButton = useRef<HTMLElement>(null);
  const chooseReading = useRef<HTMLElement>(null);
  const backButton = useRef<HTMLButtonElement>(null);
  const pairFocus = useRef<"question" | "answer" | undefined>(undefined);
  const openPair = (product?: typeof choices[number]) => {
    if (!task || !originalWork) return;
    const position = questionPosition(task);
    setReturnToQuestion({
      research: task.research_id, question: task.id, generation: task.generation,
      original: originalWork.id, revision: originalWork.generation,
      scroll: outputRef.current?.scrollTop ?? 0, position,
    });
    setHistoryCount(0);
    readTask(originalWork.id);
    pairFocus.current = "answer";
    if (product) onOpenDelivery?.(product.target);
  };
  const openedPair = useRef<typeof requestedTask>(undefined);
  useEffect(() => {
    if (!requestedTask || requestedTask.pair === undefined || openedPair.current === requestedTask ||
      requestedTask.id !== task?.id || requestedTask.pair !== originalWork?.generation) return;
    openedPair.current = requestedTask;
    if (choices.length === 1) openPair(choices[0]);
    else if (choices.length > 1) {
      const chooser = chooseReading.current?.closest("details");
      if (chooser) chooser.open = true;
      chooseReading.current?.focus();
    }
  }, [requestedTask, task?.id, originalWork?.generation]);
  useEffect(() => {
    if (!pairFocus.current || !back) return;
    if (pairFocus.current === "answer" && returnTask) {
      backButton.current?.focus({ preventScroll: true });
      pairFocus.current = undefined;
    } else if (pairFocus.current === "question" && task?.id === back.question) {
      if (outputRef.current) outputRef.current.scrollTop = back.scroll;
      pairButton.current?.focus({ preventScroll: true });
      pairFocus.current = undefined;
      setReturnToQuestion(undefined);
    }
  }, [task?.id, back, returnTask]);
  const readableSources = result?.sources ?? task?.partial_sources ?? [];
  const codeReferenceLabel = (
    value: Extract<ResearchObjectReference, { kind: "code" }>,
    usage: "viewing" | "reference",
  ) => {
    const run = codeRuns.find(({ id }) => id === value.run_id);
    const artifact = run?.artifacts?.find(({ name }) => name === value.artifact_name);
    const title = artifact?.science?.title ?? artifact?.view?.title ?? (artifact && samplingTableTitle(artifact.name, run?.artifacts));
    const table = title || value.artifact_name || "数表";
    if (value.member_focus) {
      const focus = value.member_focus;
      const label = memberFocusLabel(focus, (value.selection_ids?.length ?? 0) > 1);
      return label + "，" + (focus.role === "records" && focus.row_indices.length === 1 ? focus.artifact_name : title || "原图");
    }
    if (value.selection_ids?.length)
      return `${title || "图形"}（选中 ${value.selection_ids.length} 项）`;
    if (value.row_indices?.length === 1)
      return `${table}（第 ${value.row_indices[0] + 1} 条记录）`;
    if (value.row_indices?.length)
      return usage === "viewing" ? `${table}（${value.row_indices.length} 条记录）`
        : `${table}（选中 ${value.row_indices.length} 条记录）`;
    if (!value.artifact_name) return run?.title ?? "代码运行";
    return title || (value.artifact_name.endsWith(".view.json") ? "研究图形" : value.artifact_name.endsWith(".science.json") ? "逐项结果" : value.artifact_name);
  };
  const referenceLabel = (value: ResearchObjectReference, usage: "viewing" | "reference" = "reference") => {
    const label = draftLabels.get(researchReferenceKey(value));
    if (label && usage === "reference") return label;
    if (value.kind === "literature" && value.identity) {
      const source = readableSources.find(item =>
        item.document_id === value.document_id && item.release === value.release &&
        item.identity === value.identity);
      return String(source?.chapter?.title || source?.title || "所选原文");
    }
    if (value.kind === "upload") {
      const files = study.server.files ?? [];
      const file = selectedFile(value, files);
      return file ? fileTitle(file, files, value) : "无法核对这份文件";
    }
    if (value.kind === "activity") {
      if (value.source?.kind === "message") return value.excerpt ? "原话「" + value.excerpt + "」" : "所选消息";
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
            : value.kind === "exploration"
              ? value.selection_label ||
                (value.object_keys?.length
                  ? `所选探索对象（${value.object_keys.length} 个）`
                  : `探索（${value.query.variables.length} 个变量）`)
              : value.kind === "visualization"
                ? value.selection_label ||
                  `领域视图${value.object_keys?.length ? `（所选 ${value.object_keys.length} 个对象）` : ""}`
                : value.kind === "code"
                  ? codeReferenceLabel(value, usage)
                    : {
                        common_sample: value.kind === "common_sample" ? locatedSampleTitle(value.sample_ref, value.sample_reading) : "共同样本",
                        report: "研究报告",
                        reduction: "降维计算",
                        transform: "加工前后",
                        trial: "试验材料与加工草稿",
                        research_path: "研究图",
                      }[value.kind];
  };
  const preview = (
    reference: ResearchObjectReference,
    title: string,
    options?: { inherit?: boolean; closeList?: () => void },
  ) => {
    if (!hasObjectDetail(reference)) return <span>{title}</span>;
    if (reference.kind === "common_sample")
      return <SampleHistory study={study.server.id} reference={reference} title={title} />;
    return (
      <AssistantDetail
        title={options?.inherit ? <span>{title}</span> : title}
        discussionReference={options?.inherit ? "inherit" : reference}
      >
        {(close) => (
          <PendingReferenceReading
            research={study.server.id}
            measurementVersion={study.server.updated_at}
            onResearchChanged={() => study.refresh()}
            reference={reference}
            variableNames={variableNames}
            openCard={openCard}
            openSource={openSource}
            onExplore={!options?.inherit && onExplore ? (value) => {
              close();
              options?.closeList?.();
              onExplore(value);
            } : undefined}
          />
        )}
      </AssistantDetail>
    );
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
        {/* Looking back in the current discussion already has a return action.
            A late continuation must not add another toolbar above the reader. */}
        {replacedReading && <button className="assistant-return-current" type="button"
          onClick={() => readTask()}>上次阅读的答复已更改或移除，回到当前讨论</button>}
        {returnTask && back ? (
          <button ref={backButton} type="button" className="assistant-return-current" onClick={() => {
            setHistoryCount(0);
            readTask(returnTask.id);
            pairFocus.current = "question";
            if (back.position) onResumePosition?.(back.position);
          }}>
            {back.position && onResumePosition ? "返回追问和原选区" : "返回刚才的追问"}
          </button>
        ) : task?.id !== conversation?.id && (!history.length || focusedTask || task === delivery) && (
          <button
            type="button"
            className="assistant-return-current"
            onClick={() => {
              setHistoryCount(0);
              setDismissedDelivery(deliveredTaskId);
              readTask();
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
            selectedSteps={tasks.flatMap(t =>
              t.parent_id === round.answer.id && t.recommendation_index != null ? [t.recommendation_index] : [])}
            fulfillmentTask={fulfillmentTask(round.request)}
            onFocusTask={id => { readTask(id); returnFromHistory(); }}
            onNavigate={onNavigate}
            onOpenCandidates={openCandidates}
            onOpenCoverage={onOpenCoverage}
            onReturn={returnFromHistory}
            onOpenDirection={onOpenDirection}
            commands={commands}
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
                    rememberDiscussion();
                    setAcceptedTaskId(replacement.id);
                  }}
                />
              ) : <>
                <div className="user-question">{editableMessage?.text ?? userMessage.text}</div>
              <AssistantMessageActions
                key={`${task.id}:${task.generation}:user`}
                editButtonRef={editButtonRef}
                text={editableMessage?.text ?? userMessage.text}
                commands={commands} taskId={originalQuestion.source.id}
                eventId={editableMessage?.event_id ?? userMessage.eventId} researcher
                onEdit={!messageEdit && editableMessage && assistance.replaceMessage
                  ? () => setMessageEdit(editableMessage)
                  : undefined}
              />
              </>}
            </div>
            {!editingMessage && <>
            <DiscussionContext
              task={task}
              study={study}
              onResume={onResumePosition}
              variableNames={variableNames}
              openCard={openCard}
              openSource={openSource}
              onExplore={onExplore}
            />
            {showActivity && !(hasWorkDetails && formalQuestions.length && task.status === "waiting_for_input" &&
              !activity.error && !assistance.connectionError) && (
              <AssistantActivity
                managed={hasWorkDetails}
                task={task}
                events={activity.events}
                error={activity.error}
                connectionError={assistance.connectionError}
                onRefreshStatus={() => { void assistance.refresh().catch(() => {}); }}
                onRetry={activity.retry}
                waitingOnOriginal={task.status === "queued" && !!originalWork &&
                  ["running", "queued"].includes(originalWork.status)}
                onStop={workStatusManaged && !matchingActivity &&
                  (task.status === "queued" || task.status === "running") ? () => {
                  void assistance.command(task, "stop").catch(() => {});
                } : undefined}
                stopDisabled={busy}
                onRetryTask={task.status === "failed" ? () => assistance.command(task, "continue") : undefined}
                retryTaskDisabled={busy || !!assistance.connectionError}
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
            {!answerText && !hasWorkDetails && <AssistantWebSources events={activity.events} />}
            <StageReplies
              task={task}
              events={activity.events}
              finalText={answerText}
              onOpenDelivery={onOpenDelivery}
              commands={commands}
            />
            {interimEvents.length > 0 && (
              <AssistantMessages
                events={interimEvents}
                showTime={!hasWorkDetails}
                finalText={answerText}
                commands={commands} taskId={task.id}
              />
            )}
            {!answerText && result?.direction &&
              <ReplyEvidence task={task} study={study} onOpenDirection={onOpenDirection} />}
            {result?.direction_notice && <p role="status" className="direction-notice">{result.direction_notice}</p>}
            {answerText && (
              <div className="assistant-answer assistant-message">
                <ResearchMarkdown verbatim text={answerText} task={task} onOpenDelivery={onOpenDelivery} />
                <ReplyEvidence task={task} study={study} text={answerText} onOpenDirection={onOpenDirection} />
                <AssistantMessageActions
                  key={`${task.id}:${task.generation}:answer`}
                  text={answerText}
                  onAttach={!replyQuestion && canDropReference ? () => setChoosingFile(true) : undefined}
                  commands={commands} taskId={task.id} eventId={assistantMessageId(task, activity.events)}
                />
              </div>
            )}
            {deliveredBy && (
              <button type="button" className="text-button" onClick={() => readTask(deliveredBy.id)}>
                查看完成原请求的追问答复
              </button>
            )}
            {answerText && task.status === "succeeded" && settledHere && (
              <small role="status">{{ fulfilled: "这条答复已完成原请求", stopped: "原任务已停止", superseded: "原任务已由这次请求取代" }[settledHere]}</small>
            )}
            {answerText && task.status === "succeeded" && originalWork &&
              (!resolution || resolution.generation !== originalWork.generation) &&
              (choices.length === 1 ? (
                <button type="button" className="assistant-paired-result" ref={el => { pairButton.current = el; }}
                  onClick={() => openPair(choices[0])}>
                  <span>一起看{choices[0].noun === "报告" ? "报告" : "新" + choices[0].noun}和原问题的答复</span>
                  <small>{choices[0].title}</small>
                </button>
              ) : choices.length > 1 ? (
                <div className="assistant-paired-actions">
                  <button type="button" className="text-button" ref={el => { pairButton.current = el; }}
                    onClick={() => openPair()}>
                    {originalWork.result?.disposition === "wait_background" ? "查看原任务进展" : "查看原问题的答复"}
                  </button>
                  <details className="assistant-paired-results">
                    <summary ref={chooseReading}>一起看成果（{choices.length}）</summary>
                    {choices.map(p => <button type="button" key={JSON.stringify(p.target)}
                      onClick={() => openPair(p)}>{p.title}</button>)}
                  </details>
                </div>
              ) : (
                <button type="button" className="text-button" ref={el => { pairButton.current = el; }}
                  onClick={() => openPair()}>
                  {originalWork.result?.disposition === "wait_background" ? "查看原任务进展" :
                    originalWork.status === "running" ? "原任务正在继续" :
                    originalWork.status === "succeeded" && originalWork.result?.text ? "查看原问题的答复" :
                    originalWork.status === "succeeded" ? "原任务已完成" :
                    originalWork.status === "queued" ? "原任务等待继续" : "查看原任务"}
                </button>
              ))}
            {result?.question && !canonicalResultQuestion && (
              <div className="clarification assistant-message">
                  <strong>{result.question}</strong>
                  <p>{formatNumberText(result.reason ?? "")}</p>
                <AssistantMessageActions
                  text={result.question}
                  commands={commands} taskId={task.id} eventId={assistantMessageId(task, activity.events)}
                />
                </div>
              )}
            <ReplyFindings task={task} answer={!!answerText} onOpenDelivery={onOpenDelivery} />
            {checks.map((id, i) => <div key={id} className="mask-action"><TraceButton
              research={study.server.id}
              target={{kind:"observation",id,pointer:"/data/value"}}
              label={"查看预测检验" + (checks.length > 1 ? " " + (i+1) : "")}
            /></div>)}
            {answerText && !hasWorkDetails && <AssistantWebSources completed events={activity.events} />}
            <AssistantSources study={study} task={task.id} sources={readableSources}
              openSource={openSource} onNavigate={onNavigate} />
            {task.status !== "running" && pages}
            <ResearchActions
              key={`${study.server.id}:${task.id}`}
              study={study}
              task={task}
              actions={{ ...researchActions, busy }}
              followTaskId={assistance.followedTaskId}
              onFollow={async (id) => {
                const actual = await assistance.followContinuation(id);
                readTask(actual ?? id);
              }}
              answeringQuestionId={replyQuestion?.id}
              onWriteReply={writeReply}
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
                surface={!replyQuestion && sketchSurface ? {
                  ...sketchSurface,
                  blank: sketchSurface.blank && recommendationTask.result?.discussion_only === true &&
                    !viewing && !readingHistory && !focusedTask,
                } : undefined}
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
        <div ref={historySpacer} aria-hidden="true" />
      </div>
      {!editingMessage && <ComposerLocation host={questionHost}><form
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
        {!replyQuestion && changedParent && (
          <div className="assistant-discussion-origin" role="group" aria-label="接续讨论">
            <Icon name="reply" size={15} />
            <span title={selectedQuestion}>
              {savedReading.parentTaskId ? "接着问　" + (selectedQuestion || "此前讨论") : "单独提问"}
            </span>
            <button type="button" className="text-button" title={draftDiscussion(currentParent.parentTaskId)?.text}
              onClick={() => {
                setDraftReading(withDiscussion(savedReading, currentParent));
                focusOrdinary();
              }}>接回当前讨论</button>
          </div>
        )}
        {!replyQuestion && readingChanged && !hasEvidence ? (
          <DraftReadingNotice key={currentReadingKey}
            saved={savedReading} current={currentReading} inquiryTitle={inquiryTitle}
            label={value => referenceLabel(value, "viewing")}
            inspect={(value, text) => preview(value, text, { inherit: true })}
            detach={detachReading}
            change={changeReading}
            cancel={() => composerRef.current?.focus()}
          />
        ) : !replyQuestion && !savedReading.reading_cleared && showViewing && viewing && !viewingCited && (!readingChanged || hasEvidence) && (
          <div className="assistant-viewing">
            <strong>{currentReading.caption?.fixed ? "固定依据" : "当前查看"}</strong>
            <span title={currentReading.caption?.label || referenceLabel(viewing, "viewing")}>{currentReading.caption?.label || referenceLabel(viewing, "viewing")}</span>
            {hasEvidence && (addReference || recommendationDraft) &&
              <button type="button" className="text-button" title="当前查看的内容没有附到消息，点击一起发送"
                onClick={() => {
                  addComposerReferences([viewing]);
                  const label = currentReading.caption?.label;
                  if (label) setDraftLabels(labels => new Map(labels).set(researchReferenceKey(viewing), label));
                  composerRef.current?.focus({ preventScroll: true });
                }}>一并引用</button>}
            {!hasEvidence && <button type="button" className="text-button" onClick={detachReading}
              aria-label="本条消息不带入当前查看的内容" title="本条消息不带入当前查看的内容">
              <Icon name="close" size={13} />
            </button>}
          </div>
        )}
        {!replyQuestion && (!quick || !submittedReferences.length) && (scopeUndo || savedReading.reading_cleared) && (
          <div className="draft-reference-feedback" role="status">
            {savedReading.reading_cleared && !hasEvidence && (
              <>本条不引用画布{viewing &&
                <button type="button" className="text-button" onClick={changeReading}>引用当前</button>}</>
            )}
            {scopeUndo && <button type="button" className="text-button" onClick={undoScope}>撤销引用变更</button>}
          </div>
        )}
        <div className="workspace-reference-list" aria-label="消息引用">
          {!quick && showViewing && !viewingCited && !replyQuestion && !savedReading.reading_cleared
            && hasEvidence && <strong>随消息发送</strong>}
          {submittedReferences.slice(0, 2).map((value, index) => (
            <span
              key={JSON.stringify(value)}
              title={
                value.kind === "variable" ? value.measurement.id
                  : value.kind === "code"
                    ? value.artifact_name?.endsWith(".csv") ? value.artifact_name : referenceLabel(value)
                    : undefined
              }
            >
              {preview(value, referenceLabel(value))}
              {!!canReplace(value) && <button type="button" className="replace-selection"
                aria-label={`用当前选区替换引用 ${index + 1}`}
                onClick={() => replaceSelection(index)}>换为当前</button>}
              <button
                type="button"
                aria-label={`移除引用 ${index + 1}`}
                onClick={() => removeComposerReference(index)}
              >
                <Icon name="close" size={12} />
              </button>
            </span>
          ))}
          {quick && !replyQuestion && scopeUndo && submittedReferences.length > 0 && (
            <button type="button" className="text-button" aria-label="撤销引用变更" title="撤销引用变更" onClick={undoScope}>撤销</button>
          )}
          {submittedReferences.length > 2 && (
            <AssistantDetail title={`另 ${submittedReferences.length - 2} 项`}>
              {(closeList) => (
                <div className="assistant-attachment-window">
                  {submittedReferences.slice(2).map((value, extraIndex) => (
                    <div key={JSON.stringify(value)}>
                      <strong>{referenceLabel(value)}</strong>
                      {hasObjectDetail(value) && preview(value, "查看原对象", { closeList })}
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
          style={{ height: quick ? undefined : composerHeight, maxHeight: quick ? undefined : "min(220px, 35vh)", resize: "none" }}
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
          disabled={!!composerLocked && !replyQuestion}
          readOnly={!!composerLocked && !!replyQuestion}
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
        {draftStatus === "unavailable" && !!composerText &&
          <small role="status">本机无法保存草稿，关闭前请复制文字。</small>}
        {missingUpload && <small role="alert">有一份文件已无法核对，请移除后重新选择。文字仍保留。</small>}
        {changedWeb && <div className="assistant-unconfirmed">
          <p>起草时网页搜索{draftWeb ? "开启" : "关闭"}，研究的设置已有变化。</p>
          <button type="button" onClick={() => setDraftWeb(study.server.web_search_enabled)}>沿用研究设置</button>
          <button type="button" disabled={webLocked} onClick={() => {
            study.edit({web_search_enabled:web});
            void study.flush().catch(()=>{});
          }}>恢复起草时的设置</button>
        </div>}
        {recoveredReceipt && !assistance.unconfirmed && (
          <small role="status">上一条消息已收到，无需再发。</small>
        )}
        {assistance.unconfirmed && (
          <div className="assistant-unconfirmed">
            <span role="status">上一条消息尚未确认送达。核对时只补发原消息，保留之后的修改。</span>
            {assistance.unconfirmed.references.map(reference =>
              <span key={researchReferenceKey(reference)}>
                {preview(reference, sentLabels.current.get(researchReferenceKey(reference)) ?? referenceLabel(reference), { inherit: true })}
              </span>)}
            <details>
              <summary>查看原消息</summary>
              <p>{assistance.unconfirmed.question}</p>
            </details>
            <button type="button" disabled={busy}
              onClick={() => void assistance.unconfirmed?.reconcile().catch(() => {})}>
              {assistance.submitting ? "正在核对" : "核对并补发"}
            </button>
          </div>
        )}
        {!assistance.unconfirmed && assistance.error && assistance.error !== task?.error && (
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
          {canDropReference && <button type="button" aria-label="附文件或粘贴示例" title="附文件或粘贴示例"
            className="attach-message" disabled={busy} onClick={() => setChoosingFile(true)}>
            <Icon name="clip" size={17} />
          </button>}
          {choosingFile && <DiscussionFiles study={study} answering={!!replyQuestion} host={composerRef.current?.ownerDocument.body}
            onAdd={addition => {
              if (replyQuestion) writeReply(replyQuestion.id, addition);
              else {
                addOrdinaryReferences(addition.references);
                if (addition.text) setComposerText([prompt,addition.text].filter(Boolean).join("\n"));
                requestAnimationFrame(() => composerRef.current?.focus({preventScroll:true}));
              }
            }} close={() => setChoosingFile(false)} />}
          <WebSearchPermission enabled={study.server.web_search_enabled} available={webSearchAvailable}
            locked={webLocked} notice={webNotice}
            saving={study.draft?.web_search_enabled !== study.server.web_search_enabled && !study.error}
            change={(enabled) => {
              setDraftWeb(enabled);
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
            disabled={!!sendDisabled}
          >
            {submitLabel}
            <Icon
              name={assistance.submitting || researchActions.busy ? "loader" : "arrow-right"}
              size={15}
            />
          </button>
        </div>
      </form></ComposerLocation>}
    </section>
  );
}

function ComposerLocation({ host, children }: { host?: HTMLElement | null; children: React.ReactNode }) {
  return host ? createPortal(children, host) : children;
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
