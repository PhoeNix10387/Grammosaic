import { ReadingControls } from "./ReadingControls";
import { ReaderChanges, ReaderPlaceProvider } from "../shared/readerPlace";
import { cannotReopen, fileAt, savedDigest, type PageAddress, type Stop, type startReading } from "./readingTrail";
import { useReadingTrail } from "./useReadingTrail";
import { followingKey, useBrowserDrafts } from "../shared/browserDrafts";
import { readComposer } from "../features/assistant/composerDraft";
import { interruptedAnswer, pairedReadings } from "../features/assistant/pairedReadings";
import type { ReadingCaption, ShowReference } from "../shared/ResearchElement";
import { useAssistantExpansion } from "../features/assistant/useAssistantExpansion";
import { SelectionQuestion } from "../features/assistant/SelectionQuestion";
import fieldJournal from "../assets/field-journal.svg";
import {applyPairing,loadTables,type SavedSample,type PairingReference} from "./tableInputs";
import type {TableActions} from "./TableBrowser";
import { judgmentSource, selectedSource, type DeskSource } from "./DeskEvidence";
import { useMaterialRelations } from "./materialRelations";
import { MaterialDesk } from "./MaterialDesk";
import { questionMaterials, useMaterialDesk, useMaterialReadings, type ResourceTab } from "./useMaterialDesk";
import type { WorkPage } from "./WorkPageTabs";
import { WorkspaceNavigation } from "./WorkspaceNavigation";
import { LayoutMenu } from "./LayoutMenu";
import { AssistantWindowBar, useAssistantWindow } from "./AssistantWindow";
import { useWorkbenchLayout } from "./useWorkbenchLayout";
import { ParallelSampleContext, ReadingStage, pinForVisit, readingPin, useParallelReading, type ReadingPin } from "./ParallelReading";
import { analysisPageTitles, labelPages } from "./workPageTitles";
import { useHistoryCatalog } from "../features/research-history/useHistoryCatalog";
import { bagMaterials, databaseName, materialExcluded, sourceMaterialState } from "../shared/materials";
import { Icon } from "../shared/Icon";
import { useAnalysisSessions } from "./useAnalysisSessions";
import { AnalysisWorkspace } from "./AnalysisWorkspace";
import { graphOverview, ResearchOverview } from "./ResearchOverview";
import { ResearchHistoryWindow } from "../features/research-history/ResearchHistoryWindow";
import { GraphProgress } from "../features/research-history/GraphProgress";
import {
  otherChanges,
  useGraphChanges,
  type GraphChange,
} from "../features/research-history/graphChanges";
import { useResearchGraph } from "../features/research-history/useResearchGraph";
import { InquiryEditor } from "../features/research-history/InquiryEditor";
import { QuestionLinks } from "../features/research-history/QuestionLink";
import { AnalysisPurposes } from "../features/research-history/AnalysisPurposes";
import { useHistoryWindow } from "../features/research-history/useHistoryWindow";
import {
  codeLocator,
  type CodeLocator,
  nodeDestination,
  originalDestination,
  pathDestination,
  type WorkspaceDestination,
  type WorkspaceSource,
} from "./workspaceNavigation";
import type { FindingOriginal } from "../features/research-history/ResearchHistoryView";
import { StandaloneReading } from "./StandaloneReading";
import { VariableBag } from "../features/measurements/VariableBag";
import { ExplorationWorkspace } from "./ExplorationWorkspace";
import {
  changeExplorationMaterials,
  explorationIdentity,
  explorationLabel,
  explorationTitle,
  materialExploration,
  pinnedSubject,
  type ExplorationReference,
} from "./explorationPages";
import { ResearchChoices } from "../features/analysis/ResearchChoices";
import {
  ResearchWorkStatus,
  selectCurrentTask,
} from "../features/assistant/ResearchWorkStatus";
import {
  candidateGroupsForTask,
  pendingInterpretations,
} from "../features/assistant/taskState";
import { useAssistantEvents } from "../features/assistant/AssistantActivity";
import {
  selectResearchFollowingTargets,
  deliveredReading,
  turnOwnsPresentation,
  productMatchesPresentation,
  useTurnDelivery,
  type ResearchFollowingTarget,
} from "./researchFollowing";
import {
  visualizationsApi,
  type VisualizationSummary,
} from "../shared/api/visualizations";
import {
  operationLabel,
  TransformProvenance,
} from "../features/analysis/TransformEditor";
import {
  MaterialProcessingWorkspace,
  type MaterialProcessingDraft,
} from "../features/analysis/MaterialProcessingWorkspace";
import { SavedTransformComparison } from "../features/analysis/SavedTransformComparison";
import { editLabel, processingId, unfinished, type ProcessingPage } from "../shared/processingEdits";
import { processingReference, resumeMaterialIds, productInputs } from "./processingPages";
import { ArtifactRuns } from "../features/code/CsvSessionNotice";
import { useCodeRuns } from "../features/code/useCodeRuns";
import type { ProgressReport } from "../shared/api/report";
import { ReadingChanges } from "../features/report/ReadingChanges";
import type { ReadingUpdate } from "../shared/api/report";
import { reportCaption } from "../features/report/reportEdition";
import {
  researchReferenceKey,
  ResearchElement,
  RESEARCH_ATTACHMENT_EVENT,
  askAboutSelection,
  dispatchResearchAttachment,
  requestResearchAttachment,
  allowResearchAttachmentDrop,
  dropResearchAttachment,
  type ResearchAttachment,
  AttachmentTarget, type ComposerTarget,
} from "../shared/ResearchElement";
import {
  workspaceApi,
  type Material,
  type ResearchObjectReference,
  type ResearchAnalysis,
  type PathNode,
  type PathTarget,
  type ResearchDelivery,
} from "../shared/api/workspace";
import { Card } from "../features/measurements/VariableDefinition";
import { Modal } from "../shared/Modal";
import { WorkspacePanel } from "../shared/WorkspacePanel";
import {
  AssistantHome,
  ModalAssistantProvider,
} from "../shared/ModalAssistant";
import { Candidates } from "../features/measurements/Candidates";
import {
  applyReadingPosition,
  analysisForReading,
  type ReadingPosition,
} from "../features/sources/evidenceNavigation";
import {
  Assistant,
  currentConversationTask,
  type RecommendationDraft,
} from "../features/assistant/Assistant";
import { questionForTask } from "../features/assistant/discussionMessages";
import { useAssistant } from "../features/assistant/useAssistant";
import { ReplyReading, type UploadReading } from "../features/assistant/ReplyReading";
import { FileReader } from "../features/files/FileShelf";
import {
  currentReportWork,
  reportRequest,
} from "../features/report/reportWork";
import { operationId, request } from "../shared/api/client";
import type { Research, ViewState } from "../shared/api/client";
import React, { useEffect, useRef, useState } from "react";
import type { CardRef } from "../shared/contracts";

import type { WorkspaceData } from "../shared/data";
import type { Study } from "../shared/study";

import { lazyReading } from "../shared/LazyReading";

import { readingModule } from "../shared/readingModule";

const ReportPanel = lazyReading("报告", (attempt) =>
  readingModule(
    "ReportPanel",
    () => import("../features/report/ReportPanel"),
    attempt,
  ).then((m) => m.ReportPanel),
);
const SourceReader = lazyReading("来源", (attempt) =>
  readingModule(
    "SourceReader",
    () => import("../features/sources/SourceReader"),
    attempt,
  ).then((m) => m.SourceReader),
);

import {
  EvidenceReader,
  PersonalNoteReader,
  VisitOriginal,
  ScriptRevisionReader,
} from "../features/evidence/EvidenceReader";
import { CommonSampleDialog } from "../features/samples/CommonSampleDialog";
import { ChartOverlapProvider } from "../features/code/ChartOverlap";
import { MemberListManager } from "./MemberListManager";
import { useMemberListTitles } from "./useMemberListTitles";
import { JointCoverageFigure } from "../features/samples/JointCoverageFigure";

type GraphReturn = { kind: "graph"; questionId?: string };
type ReaderExit = "returnable" | "close" | "keep" | GraphReturn;

export function Workspace({
  start,
  data,
  study,
  choose,
  switching,
  logout,
  username,
  webSearchAvailable,
  initialOriginal,
  initialUpload,
}: {
  start?: ReturnType<typeof startReading>;
  data: WorkspaceData;
  study: Study;
  choose: (unsentMessage: boolean) => void;
  switching?: boolean;
  logout: () => void;
  username: string;
  webSearchAvailable?: boolean;
  initialOriginal?: FindingOriginal;
  initialUpload?: string;
}) {
  const {book} = useBrowserDrafts();
  const restored = React.useMemo(() => readComposer(book,study.server.id),[book,study.server.id]);
  const saved = start?.saved;
  const startingStop = saved?.pages.find((stop) => stop.id === saved.active);
  const savedPage = (id?: string) =>
    saved?.pages.find((stop) => stop.id === id)?.page;
  const startingPage = startingStop?.page;
  const startingGraph = savedPage("overview");
  const startingReport = savedPage("report");
  const startingIndependent = savedPage("reading");
  const [resume, setResume] = useState(start?.resume);
  const [coverageId, setCoverageId] = useState<string | undefined>(
    startingPage?.kind === "coverage" ? startingPage.task : undefined,
  );
  const [openCoverageIds, setOpenCoverageIds] = useState<string[]>(
    () =>
      saved?.pages.flatMap((p) =>
        p.page.kind === "coverage" ? [p.page.task] : [],
      ) ?? [],
  );
  const draftPausedFollow = useRef(false);
  const [standaloneOpen, setStandaloneOpen] = useState(startingPage?.kind === "reading");
  // The independent page owns its current file and selection even while hidden.
  // Only opening an explicit location should replay a citation in the reader.
  const [independent, setIndependent] = useState<{
    position: ReadingPosition;
    requested: boolean;
  } | undefined>(() => startingIndependent?.kind === "reading"
    ? { position: startingIndependent.position, requested: true } : undefined);
  const savedStandalone = independent?.position;
  const [candidatePageOpen, setCandidatePageOpen] = useState(
    study.context.center === "candidates" || !!savedPage("candidates"),
  );
  const [candidateVisited, setCandidateVisited] = useState(
    study.context.center === "candidates" || !!savedPage("candidates"),
  );
  const [requestedCandidateGroup, setRequestedCandidateGroup] = useState<{
    id: string;
  }>();
  const followPreference = followingKey(book?.owner, study.server.id);
  const [reviewingOverview, setReviewingOverview] = useState(false);
  const [following, setFollowing] = useState(
    () => {
      if (initialOriginal || initialUpload || start?.resume || saved ||
          start && study.server.analyses?.length) return false;
      try { return !restored?.prompt && localStorage.getItem(followPreference) !== "paused"; }
      catch { return !restored?.prompt; }
    },
  );
  const [presented, markPresented] = useState("");
  // Version one is the untouched default. A saved overview is a reading
  // position even when an analysis remains open in another tab.
  const restoredOverview = useRef(
    study.server.view_version > 1 && study.context.center === "overview",
  ).current;
  const restoredFile = useRef(
    study.context.center === "analysis" ? study.context.code_reading : null,
  ).current;
  const firstSeenCandidates = useRef<Record<string, string>>({});
  const candidateInventoryLoaded = useRef(false);
  const pauseFollowing = () => {
    draftPausedFollow.current = false;
    setFollowing(false);
  };
  const pauseForReading = (event: { target: EventTarget | null }) => {
    if (
      event.target instanceof Element &&
      event.target.closest(
        ".workspace-follow, .research-work-status, .directory-pages, [data-preserve-following]",
      )
    )
      return;
    if (
      event.target instanceof Element &&
      event.target.closest(".research-overview")
    )
      setReviewingOverview(true);
    pauseFollowing();
  };
  const [visualizations, setVisualizations] = useState<VisualizationSummary[]>(
    [],
  );
  const [visualizationError, setVisualizationError] = useState("");
  const [choicesOpen, setChoicesOpen] = useState(false);
  const [assistantExpanded, setAssistantExpanded] = useAssistantExpansion();
  const workStatusHome = useRef<HTMLDivElement>(null);
  const [graphToolbar, setGraphToolbar] = useState<HTMLDivElement | null>(null);
  const [pageTools, setPageTools] = useState<HTMLDivElement | null>(null);
  const [commonSample, setCommonSample] = useState<Stop["sample"]>(
    initialOriginal || initialUpload ? undefined : startingStop?.sample,
  );
  const [evidence, setEvidence] = useState<{
    target: Extract<WorkspaceDestination, { kind: "evidence" }>["target"];
    reportId?: string;
  }>();
  // Reading a report is local to this desk. Keep the underlying work page
  // intact, including a partially edited transformation or selected rows.
  const [reopen] = useState(() => initialOriginal || initialUpload ? null : study.context.reading_place);
  const [reportTab, setReportTab] = useState<"active" | "background" | "closed" | undefined>(
    reopen?.report ? "active" : startingReport ? "background" : undefined,
  );
  const reportOpen = reportTab === "active";
  const closeReportWindow = useRef<() => void>(null);
  const [inspection, setInspection] = useState<{
    reportId: string;
    pin: ReadingPin;
    target: FindingOriginal;
  } | undefined>(startingPage?.kind==="report" ? startingPage.citation : undefined);
  const leaveReport = () => {
    if (reportOpen && study.context.reading_place?.report)
      study.updateContext({ reading_place: { report: null } });
    setReportTab(tab => tab === "active" ? "background" : tab);
    setInspection(undefined);
  };
  const [requestedEdition, setRequestedEdition] = useState<{manual: boolean; id?: string}>(
    { manual: false, id: reopen?.report?.report_id ?? (startingReport?.kind==="report" ? startingReport.report : undefined) },
  );
  const [reportReturn, setReportReturn] = useState<{
    id: string;
    title: string;
  }>();
  const openReport = (id?: string, manual = true) => {
    if (manual) trail.begin();
    // The assistant can be opened inside the source reader. Only an explicit
    // navigation should dismiss it, without reopening its materials shelf.
    if (manual && card) setCard(undefined);
    else if (manual && context.center === "source") closeSourceReading(false);
    setReportReturn(undefined);
    setInspection(undefined);
    setRequestedEdition({ id, manual });
    setReportTab("active");
  };
  const [displayedReport, setDisplayedReport] = useState<ProgressReport | null>(
    null,
  );
  useEffect(() => {
    // While an explicitly requested edition is loading, its original is
    // already pinned. Only a different, loaded report invalidates that pin.
    if (displayedReport)
      setInspection(previous => previous?.reportId === displayedReport.id ? previous : undefined);
  }, [displayedReport?.id]);
  const [sourceFromShelf, setSourceFromShelf] = useState(false);
  const display = useRef<HTMLElement>(null);
  const centralStage = useRef<HTMLElement>(null);
  const [requestedTask, setRequestedTask] = useState<{
    id: string;
    pair?: number;
    questionId?: string;
  }>();
  const [researchActionVersion, setResearchActionVersion] = useState(0);
  const [shelfFocus, setShelfFocus] = useState<string[]>();
  const [remote, setRemote] = useState<Research>();
  const [commandError, setCommandError] = useState(start?.notice ?? "");
  const context = study.context;
  const latestContext = useRef(context);
  latestContext.current = context;
  const explorationPages = context.explorations ?? [];
  const listTitles = useMemberListTitles(
    study.server.id,
    explorationPages.flatMap(({ reference: { query } }) => query.member_list_ref ?? []),
  );
  const activeExploration = explorationPages.find(
    (page) => page.id === context.active_exploration_id,
  );
  const processing = study.processing;
  const processingPages = processing.pages;
  const draftPages = processingPages.filter(p => unfinished(p) && processing.edited(p.id));
  const openedEditors = context.open_processing_ids ?? [];
  const [discardPage, setDiscardPage] = useState<ProcessingPage>();
  const activeProcessing = processingPages.find(
    (page) => openedEditors.includes(page.id) && page.id === context.active_processing_id,
  );
  const viewedCenter =
    context.center === "source" ? context.reader_return : context.center;
  useEffect(() => {
    if (viewedCenter === "candidates") {
      setCandidatePageOpen(true);
      setCandidateVisited(true);
    }
  }, [viewedCenter]);
  const analyses = study.server.analyses ?? [];
  const currentAnalysis = analyses.find(
    (a) => a.id === context.active_analysis_id,
  );
  const workTab =
    viewedCenter === "overview"
      ? coverageId
        ? "coverage:" + coverageId
        : "overview"
      : viewedCenter === "candidates"
        ? "candidates"
        : standaloneOpen
          ? "reading"
          : viewedCenter === "analysis"
            ? (currentAnalysis?.id ?? "overview")
            : viewedCenter === "processing"
              ? (activeProcessing?.id ?? "overview")
              : viewedCenter === "exploration" && activeExploration
                ? activeExploration.id
                : "overview";
  const activeTab = reportOpen ? "report" : workTab;
  const blockedWindowMessage =
    "浏览器未能打开独立窗口。助手已留在工作台，可以继续讨论。";
  const assistantWindow = useAssistantWindow(study.server.id, (blocked) => {
    showLocalAssistant(true);
    if (blocked) setCommandError(blockedWindowMessage);
  });
  const detached = !!assistantWindow.view;
  const layout = useWorkbenchLayout(
    reportOpen
      ? "analyses"
      : activeTab === "overview"
      ? "overview"
      : activeTab === "candidates" ||
          activeTab.startsWith("coverage:") ||
          viewedCenter === "exploration"
        ? "materials"
        : viewedCenter === "processing"
          ? "processing"
          : "analyses",
    !!context.inspector_collapsed,
    detached,
    centralStage,
  );
  const { focused, setFocused, assistantOpen } = layout;
  const desk = useMaterialDesk();
  const setMaterialsOpen = (open: boolean) => {
    if (open) {
      pauseFollowing();
      if (layout.narrow) layout.show(false);
      desk.full();
    } else desk.leave();
  };
  const [asking, setAsking] = useState<"short" | "full">();
  const [questionHost, setQuestionHost] = useState<HTMLDivElement | null>(null);
  const questionTrigger = useRef<HTMLElement | null>(null);
  const closeQuestion = () => {
    setAsking(undefined);
    const trigger = questionTrigger.current;
    if (
      trigger?.isConnected &&
      document.activeElement?.closest(".selection-question, #workspace-assistant")
    ) {
      trigger.focus({ preventScroll: true });
    }
  };
  // The assistant form is a portal. Listen after local menus, selections and
  // IME composition have had a chance to consume Escape.
  useEffect(() => {
    if (!asking && !focused) return;
    const escape = (event: KeyboardEvent) => {
      if (
        event.key !== "Escape" ||
        event.defaultPrevented ||
        event.isComposing ||
        (document.querySelector("dialog[open]") && !(event.target instanceof Element && event.target.closest(".selection-question"))) ||
        (event.target instanceof Element && event.target.closest("[role=menu]"))
      )
        return;
      event.preventDefault();
      if (asking) closeQuestion();
      else {
        setFocused(false);
        document.getElementById("workspace-focus")?.focus();
      }
    };
    window.addEventListener("keydown", escape);
    return () => window.removeEventListener("keydown", escape);
  }, [asking, focused]);
  const quick = asking === "short";
  const toggleQuestion = () => {
    setAsking(quick ? "full" : "short");
    requestAnimationFrame(() => document.querySelector<HTMLTextAreaElement>(
      quick ? "#workspace-assistant textarea" : ".selection-question textarea",
    )?.focus({ preventScroll: true }));
  };
  const showLocalAssistant = (open: boolean) => {
    if (!open && asking) {
      closeQuestion();
      return;
    }
    setAsking(undefined);
    layout.show(open);
    if (!layout.narrow) study.updateContext({ inspector_collapsed: !open });
  };
  const setAssistantOpen = (open: boolean) => {
    if (detached && open) assistantWindow.focus();
    else showLocalAssistant(open);
  };
  const recallAssistant = () => assistantWindow.release();
  const closeReadingWindows = () => {
    assistantWindow.release(false);
    closeReportWindow.current?.();
  };
  const detachAssistant = () => {
    if (commandError === blockedWindowMessage) setCommandError("");
    setAsking(undefined);
    assistantWindow.open();
  };
  const placeAssistant = (position: typeof layout.assistant) => {
    assistantWindow.release(false);
    layout.place(position);
    if (position !== "floating") setAssistantExpanded(false);
    showLocalAssistant(true);
  };
  const { openAnalyses, readingForOpen, studyForAnalysis } =
    useAnalysisSessions(study, currentAnalysis, activeTab, saved?.pages);
  // Keep visited readers mounted so opening another page preserves its reading position.
  const run = (fn: () => Promise<unknown>) => {
    setCommandError("");
    void fn().catch((e) => {
      // A draft with an uncertain receipt already has a specific retry action.
      if (!processing.failures.some(({error}) => error === e)) setCommandError(e.message);
    });
  };
  const navigateDisplay = (patch: Partial<ViewState>) => {
    trail.begin();
    leaveReport();
    if (layout.narrow) {
      layout.show(false);
      setAsking(undefined);
    }
    setCoverageId(undefined);
    setStandaloneOpen(false);
    if (centralStage.current) centralStage.current.scrollTop = 0;
    study.updateContext({ card: null, card_material_id: null, card_adoption_digest: null, ...patch });
  };
  const openAnalysis = (
    analysis: ResearchAnalysis,
    patch: Partial<ViewState> = {},
  ) => {
    const reading = readingForOpen(analysis);
    navigateDisplay({
      ...reading,
      center: "analysis",
      active_analysis_id: analysis.id,
      open_analysis_ids: [
        ...new Set([...(study.context.open_analysis_ids ?? []), analysis.id]),
      ],
      ...patch,
    });
    const previous = trail.last(analysis.id)?.page;
    setRequestedPosition(patch.code_reading === undefined && previous?.kind === "analysis"
      ? previous.visualization : undefined);
  };
  const openExploration = (
    reference: ExplorationReference,
    restoreSelection = true,
  ) => {
    if (!reference.query.variables.length) return;
    pauseFollowing();
    const pages = latestContext.current.explorations ?? [];
    const existing = pages.find(
      (page) =>
        explorationIdentity(page.reference) === explorationIdentity(reference),
    );
    const page = existing
      ? {
          ...existing,
          reference: restoreSelection
            ? reference
            : { ...existing.reference, reading: reference.reading },
        }
      : {
          id: `exploration:${operationId()}`,
          title: explorationTitle(reference,study.snapshot().materials),
          reference,
        };
    navigateDisplay({
      center: "exploration",
      active_exploration_id: page.id,
      explorations: existing
        ? pages.map((p) => (p.id === page.id ? page : p))
        : [...pages, page],
    });
    setMaterialsOpen(false);
  };
  const openMaterialsExploration = (ids: string[]) =>
    openExploration(materialExploration(ids), false);
  const updateExploration = (id: string, reference: ExplorationReference) => {
    const pages = latestContext.current.explorations ?? [];
    const current = pages.find((page) => page.id === id);
    if (
      !current ||
      JSON.stringify(current.reference) === JSON.stringify(reference)
    )
      return;
    study.updateContext({
      explorations: pages.map((page) =>
        page.id === id ? { ...page, reference, title: explorationTitle(reference,study.snapshot().materials) } : page,
      ),
    });
  };
  const closeExploration = (id: string) => {
    const pages = latestContext.current.explorations ?? [];
    // Removing a reader does not delete its scientific materials or a processing draft.
    const patch = {
      explorations: pages.filter((page) => page.id !== id),
      ...(latestContext.current.active_exploration_id === id
        ? { active_exploration_id: null }
        : {}),
    };
    study.updateContext(patch);
  };
  const returnFromProcessing = (source?: string | null) =>
    navigateDisplay(
      source &&
        latestContext.current.explorations?.some((page) => page.id === source)
        ? { center: "exploration", active_exploration_id: source }
        : { center: "overview" },
    );
  const openProcessing = (
    ids: string[],
    mode: "transform" | "scope" | "reduction" = "transform",
    seed?: MaterialProcessingDraft,
    sourceTrial?: string,
    sourceExploration?: string,
  ) => {
    if (seed?.input_materials) {
      const inputs = seed.input_materials;
      seed = {
        ...seed,
        input_materials: ids.flatMap((id) => {
          const material = inputs.find((item) => item.id === id);
          return material ? [material] : [];
        }),
      };
    }
    pauseFollowing();
    const pages = processing.pages;
    const savedMaterials = study.snapshot().materials;
    const inputs =
      seed?.input_materials ??
      ids.flatMap((id) => {
        const material = savedMaterials.find((item) => item.id === id);
        return material ? [material] : [];
      });
    const matches = pages.filter(
      (page) =>
        JSON.stringify(page.material_ids) === JSON.stringify(ids) &&
        (page.draft?.input_materials == null ||
          JSON.stringify(page.draft?.input_materials) ===
            JSON.stringify(inputs)) &&
        (page.source_trial_id ?? null) === (sourceTrial ?? null),
    );
    // Matching inputs may have several independent rules. Never choose a different
    // window's rule by array order when the user has several versions.
    const existing = matches.find(p => p.id === context.active_processing_id && openedEditors.includes(p.id))
      ?? (matches.length === 1 ? matches[0] : undefined);
    const names = ids.map(
      (id) => inputs.find((item) => item.id === id)?.name ?? id,
    );
    const page = existing
      ? {
          ...existing,
          mode,
          source_exploration_id:
            sourceExploration ?? existing.source_exploration_id,
        }
      : {
          id: processingId(),
          revision: 0,
          title: `加工 ${names.join("、")}`,
          material_ids: ids,
          mode,
          draft: { ...seed, input_materials: inputs },
          source_trial_id: sourceTrial ?? null,
          source_exploration_id: sourceExploration ?? null,
        };
    viewEditor(page);
  };
  const viewEditor = (page: ProcessingPage) => {
    if (processing.removing(page.id)) {
      setCommandError("正在确认是否已放弃这份草稿，请稍后再打开。");
      return;
    }
    processing.open(page);
    navigateDisplay({
      center: "processing",
      active_processing_id: page.id,
      open_processing_ids: [...new Set([...(latestContext.current.open_processing_ids ?? []), page.id])],
    });
  };
  const changeProcessingMode = (id: string, mode: "transform" | "scope") => {
    const page = processing.find(id);
    if (page) processing.open({ ...page, mode });
  };
  const closeProcessing = (id: string, fallback: string) => {
    const page = processing.find(id);
    study.updateContext({
      open_processing_ids: (latestContext.current.open_processing_ids ?? []).filter((key) => key !== id),
      ...(latestContext.current.active_processing_id === id ? { active_processing_id: null } : {}),
    });
    if (activeTab !== id) return;
    if (fallback === "overview")
      returnFromProcessing(page?.source_exploration_id);
    else selectWorkPage(fallback);
  };
  const resumeExistingDraft = () =>
    run(async () => {
      const trial = study.snapshot().trial;
      if (!trial?.variables.length) return;
      const ids =
        trial.transform_draft?.input_variable_ids ??
        (trial.focus.variable_ids.length
          ? trial.focus.variable_ids
          : trial.variables.map((m) => m.id));
      const saved = await workspaceApi.saveTrialMaterials(study.server.id, {
        operation_id: operationId(),
        expected_trial_version: trial.version,
        save_as_new: false,
        item_ids: ids,
      });
      const recovered = resumeMaterialIds(
        saved.trial?.variables ?? trial.variables,
        ids,
        saved.materials,
      );
      const materialIds = trial.transform_draft
        ? recovered
        : [...new Set(recovered)];
      await study.refresh();
      const transform = trial.transform_draft;
      openProcessing(
        materialIds,
        transform?.method.kind === "reduction" ? "reduction" : "transform",
        transform
          ? {
              transform: {
                method: transform.method,
                name: transform.name,
                estimation_basis: transform.estimation_basis,
              },
            }
          : {},
        trial.id,
      );
    });
  const saveRemainingDraftMaterials = () =>
    run(async () => {
      const trial = study.snapshot().trial;
      if (!trial?.variables.length) return;
      await workspaceApi.saveTrialMaterials(study.server.id, {
        operation_id: operationId(),
        expected_trial_version: trial.version,
        save_as_new: false,
        item_ids: trial.variables.map((item) => item.id),
      });
      await study.refresh();
      setMaterialsOpen(true);
    });
  const variableCards: CardRef[] = [
    ...data.manifest.cards,
    ...(study.server.products ?? []).map((product) => ({
      ...product.measurement,
      name: product.name,
      database: "加工产物",
      description: `来源 ${product.input_variable_ids.join("、")}；加工 ${product.method.kind}`,
      path: "",
    })),
  ];
  const findVariable = (id: string) =>
    variableCards.find((value) => value.id === id);
  const variableNames = Object.fromEntries(
    variableCards.flatMap((value) => [
      [value.id, value.name],
      [`${value.id}@${value.sha256}`, value.name],
    ]),
  );
  const card = variableCards.find(
    (c) => c.id === context.card?.id && c.sha256 === context.card.sha256,
  );
  const cardPositionKey = JSON.stringify([card?.id, context.card_material_id, context.card_adoption_digest]);
  const viewedMaterial = context.card_material_id
    ? study.server.materials.find(
        (item) => item.id === context.card_material_id,
      )
    : undefined;
  const [comparisonReading, setComparisonReading] =
    useState<ResearchObjectReference | null>(null);
  const cardReference: ResearchObjectReference | undefined = card
    ? context.card_material_id
      ? {
          kind: "material",
          material_id: context.card_material_id,
          adoption_digest: context.card_adoption_digest ?? undefined,
          concept: study.draft.question,
        }
      : {
          kind: "variable",
          measurement: { id: card.id, sha256: card.sha256 },
          concept: study.draft.question,
        }
    : undefined;
  const product = study.server.products?.find(
    (value) =>
      value.measurement.id === card?.id &&
      value.measurement.sha256 === card.sha256,
  );
  const setCard = (value?: CardRef, materialId?: string, adoptionDigest?: string) => {
    pauseFollowing();
    study.updateContext({
      card: value ? { id: value.id, sha256: value.sha256 } : null,
      card_material_id: value ? (materialId ?? null) : null,
      card_adoption_digest: value && materialId ? (adoptionDigest ?? null) : null,
      ...(!value && context.center === "source" && context.card
        ? {
            center: context.reader_return ?? "overview",
            reader: null,
          }
        : {}),
    });
  };
  const adjustProduct = async () => {
    if (!product || !card) return;
    const original = card;
    const {command} = await workspaceApi.transformProduct(study.server.id, product.measurement.id);
    if (latestContext.current.card?.id !== original.id ||
        latestContext.current.card.sha256 !== original.sha256) return;
    if (command.method.kind === "code") return;
    const inputs = product.input_materials;
    const source = productInputs(inputs, study.snapshot().materials);
    const ids = source.map(item => item.id);
    const inUse = processing.pages.find(page =>
      page.draft?.output_material_id === viewedMaterial?.id && viewedMaterial);
    const page:ProcessingPage = {
      id: processingId(), revision: 0, mode: "transform", material_ids:ids,
      title: "调整 " + product.name,
      draft: {
        input_materials: source, editor: inUse?.draft?.editor, layout: inUse?.draft?.layout,
        transform: {method:command.method, estimation_basis:command.estimation_basis, name:command.name},
      },
    };
    pauseFollowing();
    setMaterialsOpen(false);
    viewEditor(page);
  };
  const assistance = useAssistant(study);
  const { arrival, latestTurn, replyKey, turnKey, working, opened } =
    useTurnDelivery(study.server.id, assistance.tasks);
  const [readReply, setReadReply] = useState<string>();
  const [upload, setUpload] = useState<UploadReading | undefined>(() => {
    const reading = study.server.files?.find(file => file.id === initialUpload);
    return reading && { reading };
  });
  const manualReading =
    !!upload ||
    reportOpen ||
    (!following &&
      (activeTab !== "overview" ||
        focused ||
        reviewingOverview ||
        draftPausedFollow.current ||
        !!requestedTask));
  const graph = useResearchGraph(
    study.server.id,
    latestTurn?.result?.direction?.id,
    !following,
    startingGraph?.kind==="graph" ? startingGraph.location : undefined,
  );
  const [inDirectory, setInDirectory] = useState(false);
  const [inspected, setInspected] = useState<import("../features/research-history/InquiryDossier").Dossier>();
  const [editingInquiry, setEditingInquiry] = useState<string>();
  const [returnReader, setReturnReader] = useState<
    GraphReturn | "records" | "detail" | undefined
  >(startingStop?.via ? {kind:"graph", questionId:startingStop.via} : undefined);
  const history = useHistoryWindow(study.server.id,
    initialOriginal || initialUpload ? undefined : startingStop?.records);
  const openRecords = () => {
    if (returnReader === "records") setReturnReader(undefined);
    history.open();
  };
  const discussionTask = currentConversationTask(
    assistance.tasks,
    study.server.delegations ?? [],
  );
  const activeWork = selectCurrentTask(
    assistance.tasks,
    study.server.delegations ?? [],
  );
  // A background delivery can finish after the user has opened a different discussion.
  const foregroundOrNewDelivery =
    activeWork &&
    (["running", "stopping", "queued"].includes(activeWork.status) ||
      (activeWork.background_delivery &&
        activeWork.products?.length &&
        (!discussionTask ||
          Date.parse(activeWork.updated_at) >=
            Date.parse(discussionTask.updated_at))));
  const currentTask = foregroundOrNewDelivery ? activeWork : discussionTask;
  const activity = useAssistantEvents(study.server.id, currentTask);
  const codeEvent = [...activity.events]
    .reverse()
    .find(
      (e) =>
        e.generation === currentTask?.generation &&
        e.kind === "tool_completed" &&
        ["chart.save", "code.execute"].includes(String(e.data.tool)) &&
        e.data.status === "ok",
    );
  const codeRuns = useCodeRuns(
    study.server.id,
    JSON.stringify([
      [...assistance.tasks, ...(assistance.workerTasks ?? [])].map((t) => [
        t.id,
        t.generation,
        t.status,
        t.products?.filter((p) => p.target.kind === "code"),
      ]),
      codeEvent?.id,
    ]),
    viewedCenter === "analysis" || activeTab === "reading",
    assistance.productSettled,
    assistance.latestWorkbenchPoll,
  );
  const interpretationTargets = pendingInterpretations(
    currentTask ?? undefined,
    activity.events,
  );
  useEffect(() => {
    if (currentTask) assistance.observeMessages?.(currentTask, activity.events);
  }, [currentTask, activity.events, assistance.observeMessages]);
  const reportSaved = activity.events
    .filter(
      (event) =>
        event.kind === "tool_completed" &&
        ["workspace.report.generate", "workspace.report.progress"].includes(
          String(event.data.tool),
        ) &&
        event.data.status === "ok",
    )
    .at(-1);
  const reportTaskId = activity.events.some(
    (event) =>
      event.kind === "tool_started" &&
      event.data.tool === "workspace.report.generate",
  )
    ? currentTask?.id
    : undefined;
  const workVersion = JSON.stringify([
    study.server.version,
    assistance.tasks.map((t) => [
      t.id,
      t.generation,
      t.status,
      t.updated_at,
      t.primary_activity_id,
    ]),
  ]);
  const latestMandate = [...(study.server.delegations ?? [])].sort((a, b) =>
    b.created_at.localeCompare(a.created_at),
  )[0];
  const [savedDelivery, setSavedDelivery] = useState<ResearchDelivery | null>(
    null,
  );
  const [deliveryError, setDeliveryError] = useState("");
  const [deliveryRetry, setDeliveryRetry] = useState(0);
  const currentDelivery =
    latestMandate?.status === "completed" &&
    savedDelivery?.research_id === study.server.id &&
    savedDelivery.delegation_id === latestMandate.id
      ? savedDelivery
      : null;
  const delivery = currentDelivery && "report_id" in currentDelivery ? currentDelivery : null;
  const deliveredReply = currentDelivery && "task_id" in currentDelivery ? currentDelivery : null;
  useEffect(() => {
    setDeliveryError("");
    if (latestMandate?.status !== "completed") {
      setSavedDelivery(null);
      return;
    }
    const controller = new AbortController();
    workspaceApi.delivery(study.server.id, controller.signal).then(
      (value) => {
        if (!controller.signal.aborted) setSavedDelivery(value);
      },
      (error: Error) => {
        if (!controller.signal.aborted) setDeliveryError(error.message);
      },
    );
    return () => controller.abort();
  }, [
    study.server.id,
    study.server.version,
    latestMandate?.id,
    latestMandate?.status,
    deliveryRetry,
  ]);
  const findingVersion = JSON.stringify([
    researchActionVersion,
    study.server.updated_at,
    workVersion,
  ]);
  const pathVersion = JSON.stringify([
    workVersion,
    researchActionVersion,
    study.server.updated_at,
    codeRuns.runs.map((run) => [run.id, run.status, run.finished_at]),
  ]);
  const catalog = useHistoryCatalog(
    study.server.id,
    pathVersion,
    history.isOpen || activeTab === "overview",
    JSON.stringify([researchActionVersion, replyKey, study.server.version]),
  );
  const inquiry = catalog.value?.inquiry;
  const questions = questionMaterials(inquiry);
  const activeQuestion = activeTab === "overview" && (inspected?.question || graph.focus.explicit) && !inDirectory
    ? questions.find(question => question.id === (inspected?.question ?? graph.focus.questionId))
    : undefined;
  const registered = study.server.materials.filter(material => !material.reference_only);
  const available = registered.filter(material => !materialExcluded(study.server, material));
  const readings = useMaterialReadings(study.server.id, registered, questions,
    desk.mode !== "closed" || !!editingInquiry || activeTab === "candidates" || !!card,
    explorationPages.flatMap(page => pinnedSubject(page.reference) ?? []));
  const catalogueState = card ? sourceMaterialState(study.server,card,readings.values) : undefined;
  const cardAction = card && !viewedMaterial && !readings.pending &&
    catalogueState !== "pinned" && catalogueState !== "saved" &&
    (catalogueState === "excluded" ? (
    <small>已排除。可在全部材料的「已排除」中恢复。</small>
  ) : (
    <button onClick={() => run(async () => {
      await study.flush();
      await workspaceApi.add(study.server.id, [{ id: card.id, sha256: card.sha256 }]);
      await study.refresh();
    })}>加入研究</button>
  ));


  const progress = useGraphChanges(study.server.id, inquiry, turnKey, saved?.changes);
  const [visibleComparisons, setVisibleComparisons] = useState<ReadingUpdate[]>();
  const headerChanges = otherChanges(progress.changes, visibleComparisons);
  const savedTrial = study.server.trial?.variables.length
    ? study.server.trial
    : undefined;
  const pendingTrial=savedTrial && !processingPages.some(p =>
    p.source_trial_id === savedTrial.id && processing.edited(p.id));
  const draftCount = draftPages.length + Number(!!pendingTrial);
  const overviewContent =
    draftCount ||
    (catalog.value && analyses.length) ||
    graphOverview(catalog.value) ||
    catalog.value?.activities.length ||
    catalog.value?.items.length ||
    catalog.value?.research_path?.findings.length ||
    Object.keys(catalog.value?.research_path?.pending_judgments ?? {}).length;
  useEffect(() => {
    const controller = new AbortController();
    visualizationsApi
      .list(study.server.id, controller.signal)
      .then((items) => {
        if (!controller.signal.aborted) {
          setVisualizations(items);
          setVisualizationError("");
        }
      })
      .catch((error) => {
        if (!controller.signal.aborted) setVisualizationError(error.message);
      });
    return () => controller.abort();
  }, [study.server.id, workVersion]);
  // Only the reader that opened this destination owns the return action.
  const leaveReader = (exit: ReaderExit) => {
    if (exit === "keep") return;
    setUpload(undefined);
    if (exit === "returnable" || typeof exit === "object") {
      if (history.isOpen)
        setReturnReader(history.activityMode ? "detail" : "records");
      else if (activeTab === "overview") {
        graph.leaveForEvidence();
        setReturnReader(typeof exit === "object" ? exit : { kind: "graph" });
      }
    }
    if (history.isOpen) history.close();
  };
  const openWorkspaceDestination = (
    destination: WorkspaceDestination,
    readerExit: ReaderExit = "close",
    fromReport?: string,
  ) => {
    if (destination.kind === "evidence") {
      setEvidence({ target: destination.target, reportId: fromReport });
      return;
    }
    if (destination.kind !== "task" && destination.kind !== "common_sample") trail.begin();
    leaveReader(readerExit);
    pauseFollowing();
    if (destination.kind === "reading") {
      resumePosition(destination.position);
      return;
    }
    if (destination.kind === "source") {
      setCommandError("");
      showSource(destination.source);
      return;
    }
    const { id } = destination;
    switch (destination.kind) {
      case "analysis": {
        const analysis = study
          .snapshot()
          .analyses?.find((item) => item.id === id);
        if (analysis) openAnalysis(analysis, {
          analysis_section: "results", code_reading: null, analysis_scroll: 0, continuity: null,
        });
        else setCommandError("这项分析已无法打开。");
        break;
      }
      case "common_sample":
        setCommonSample(destination);
        break;
      case "report":
        openReport(id);
        break;
      case "task":
        openDiscussion(id, destination.questionId);
        break;
      case "material": {
        const material = study.snapshot().materials.find(m => m.id === id);
        const {version} = destination;
        if (material && !version) {
          openMaterialsExploration([id]);
        } else if (version) {
          run(async () => {
            let saved = material?.adoption?.digest === version
              ? material : readings.values.get(version)?.material;
            if (!saved) {
              const loaded = await trail.whileCurrent(
                workspaceApi.materialReadings(study.server.id, [{id, digest: version}]));
              if (!loaded) return;
              saved = loaded.value[0]?.material;
            }
            if (!saved || saved.id !== id || saved.adoption?.digest !== version)
              throw new Error("无法读取这次保存的材料版本。");
            const measurement = saved.measurement;
            const variable = variableCards.find(c =>
              c.id === measurement.id && c.sha256 === measurement.sha256);
            if (!variable) throw new Error("无法读取这次保存的材料版本。");
            setCard(variable, id, version);
          });
        } else setCommandError("找不到这份材料。");
        break;
      }
    }
  };
  const initialOpened = useRef<FindingOriginal>(undefined);
  useEffect(() => {
    if (initialOriginal && initialOriginal !== initialOpened.current) {
      initialOpened.current = initialOriginal;
      study.updateContext({ inspector_collapsed: true });
      openWorkspaceDestination(originalDestination(initialOriginal));
    }
  }, [initialOriginal]);
  const openPathTarget = (target: PathTarget) =>
    openWorkspaceDestination(pathDestination(target));
  const openPathNode = (node: PathNode, questionId?: string) => {
    const destination = nodeDestination(node);
    if (destination) openWorkspaceDestination(
      destination, questionId ? { kind: "graph", questionId } : "returnable",
    );
  };
  const openFindingOriginal = (target: FindingOriginal) =>
    openWorkspaceDestination(originalDestination(target), "returnable");
  const openCode = (runId: string, artifactName: string | null = null, location: CodeLocator = {}) =>
    openWorkspaceDestination(
      pathDestination({ kind: "code", id: runId, artifact_name: artifactName, ...codeLocator(location) }),
      "keep",
    );

  const [requestedPosition, setRequestedPosition] = useState<ReadingPosition | undefined>(
    startingPage?.kind==="analysis" ? startingPage.visualization : undefined,
  );
  const openStandalone = (position: ReadingPosition, restore = false) => {
    navigateDisplay({ center: "analysis", active_analysis_id: null });
    // Returning to an unchanged page keeps its live filters and member table.
    if (!restore || JSON.stringify(savedStandalone) !== JSON.stringify(position))
      setIndependent({ position: { ...position }, requested: true });
    setStandaloneOpen(true);
  };
  const resumePosition = (position: ReadingPosition) =>
    run(async () => {
      trail.begin();
      pauseFollowing();
      let owner = analysisForReading(study.snapshot().analyses ?? [], position);
      const product =
        position.kind === "code" || position.kind === "visualization";
      if (!owner && product) {
        if (!await trail.whileCurrent(study.refresh())) return;
        owner = analysisForReading(study.snapshot().analyses ?? [], position);
      }
      if (owner)
        openAnalysis(owner, {
          analysis_section: "results",
        });
      else if (product) {
        openStandalone(position);
        return;
      }
      if (product || position.kind === "source") navigateDisplay({});
      applyReadingPosition(study, position);
      setRequestedPosition({ ...position });
    });
  const latestCandidates = [...assistance.tasks]
    .reverse()
    .find(
      (task) =>
        (task.result?.candidate_groups?.length ?? 0) > 0 ||
        (task.partial_candidate_groups?.length ?? 0) > 0,
    );
  const openCandidates = (
    task = assistance.tasks.find(
      (item) => item.id === context.candidates?.task_id,
    ) ?? latestCandidates,
  ) => {
    trail.begin();
    leaveReport();
    setCoverageId(undefined);
    setRequestedCandidateGroup(undefined);
    setCandidatePageOpen(true);
    setCandidateVisited(true);
    setStandaloneOpen(false);
    const savedDraft = context.candidates;
    const taskId = task?.id ?? "";
    const sameTask = savedDraft?.task_id === taskId;
    study.updateContext({
      center: "candidates",
      card: null,
      card_material_id: null, card_adoption_digest: null,
      candidates: sameTask
        ? { ...savedDraft }
        : {
            task_id: taskId,
            selected: [],
            query: "",
            scroll: 0,
            group_id: "",
            page: 0,
            active: null,
            reading_scroll: 0,
            detail: false,
          },
    });
  };
  const cardPositions = useRef<Record<string, number>>({});
  const targets = selectResearchFollowingTargets({
    researchId: study.server.id,
    analyses,
    tasks: assistance.tasks,
    codeRuns: codeRuns.runs,
    visualizations,
    candidateFirstSeenAt: firstSeenCandidates.current,
  });
  for (const target of targets) {
    if (
      target.kind === "candidates" &&
      !firstSeenCandidates.current[target.key]
    ) {
      firstSeenCandidates.current[target.key] = candidateInventoryLoaded.current
        ? new Date().toISOString()
        : target.presentedAt;
      target.presentedAt = firstSeenCandidates.current[target.key];
    }
  }
  if (assistance.tasks.length) candidateInventoryLoaded.current = true;
  // New candidates use their first appearance, not a task's changing tool log.
  targets.sort((a, b) => Date.parse(b.presentedAt) - Date.parse(a.presentedAt));
  const latestTarget = targets[0];
  const targetSignature = latestTarget
    ? JSON.stringify([
        latestTarget.key,
        latestTarget.kind === "candidates"
          ? latestTarget.groupId
          : latestTarget.kind === "coverage"
            ? latestTarget.taskId
            : latestTarget.position,
      ])
    : "";
  const openCoverage = (id: string) => {
    navigateDisplay({ center: "overview" });
    setOpenCoverageIds((ids) => (ids.includes(id) ? ids : [...ids, id]));
    setCoverageId(id);
  };
  const coverageTask = assistance.tasks.find((task) => task.id === coverageId);
  const showTarget = (target: ResearchFollowingTarget) => {
    if (target.kind === "coverage") {
      openCoverage(target.taskId);
      return;
    }
    if (target.kind === "candidates") {
      openCandidates(
        assistance.tasks.find((task) => task.id === target.taskId),
      );
      setRequestedCandidateGroup({ id: target.groupId });
      return;
    }
    const owner = analyses.find(
      (analysis) => analysis.id === target.analysisId,
    );
    if (owner) {
      openAnalysis(owner, { analysis_section: "results" });
      applyReadingPosition(study, target.position);
      setRequestedPosition({ ...target.position });
    } else {
      openStandalone(target.position);
    }
  };
  const followDelivery =
    delivery &&
    (!latestTarget ||
      Date.parse(delivery.created_at) >= Date.parse(latestTarget.presentedAt));
  const progressTarget =
    latestTurn &&
    targets.find((target) => turnOwnsPresentation(latestTurn, target));
  const progressProduct =
    latestTurn?.products?.find((item) => item.target.kind === "report") ??
    (progressTarget
      ? latestTurn?.products?.find(
          (item) =>
            (item.target.kind !== "code" || item.target.artifact_name) &&
            productMatchesPresentation(item.target, progressTarget),
        )
      : latestTurn?.products?.[0]);
  const openProgressTarget = (target: ResearchFollowingTarget) => {
    leaveReader("returnable");
    pauseFollowing();
    showTarget(target);
  };
  const newestDestination = progressProduct
    ? pathDestination(progressProduct.target)
    : progressTarget
      ? undefined
      : latestTurn
        ? pathDestination({ kind: "task", id: latestTurn.id })
        : delivery
          ? pathDestination({ kind: "report", id: delivery.report_id })
          : undefined;
  const newestFollowingTarget = progressTarget ?? latestTarget;
  const newestPage = newestDestination
    ? () => openWorkspaceDestination(newestDestination, "returnable")
    : newestFollowingTarget &&
      (() => openProgressTarget(newestFollowingTarget));
  const completedReport =
    arrival &&
    latestTurn?.products?.find((item) => item.target.kind === "report");
  const deliverySignature = followDelivery
    ? "delivery:" + delivery.report_id
    : "";
  const previousWork = interruptedAnswer(discussionTask, assistance.tasks);
  const followingInterruption = previousWork && (previousWork.id === latestTurn?.id || previousWork.id === working?.id);
  const autoReading =
    !followingInterruption &&
    following &&
    !draftPausedFollow.current &&
    !upload &&
    !reportOpen &&
    !history.isOpen &&
    !editingInquiry &&
    !evidence &&
    !commonSample &&
    !card &&
    context.center !== "source";
  // Follow the presentation itself. Its inventory can arrive before or after
  // the turn receipt. A late receipt must not open the same chart twice.
  useEffect(() => {
    if (!autoReading) return;
    if (completedReport && readReply !== replyKey) {
      setReadReply(replyKey);
      openReport(completedReport.target.id, false);
      pauseFollowing();
      return;
    }
    if (deliverySignature) {
      markPresented(deliverySignature);
      return;
    }
    if (!latestTarget || presented === targetSignature) return;
    markPresented(targetSignature);
    const reading = context.code_reading;
    // A late inventory of existing results must not displace a restored
    // reading position. A new delivery can still take it over.
    const stillReadingFile =
      restoredFile?.artifact_name &&
      activeTab === context.active_analysis_id &&
      reading?.run_id === restoredFile.run_id &&
      reading.artifact_name === restoredFile.artifact_name;
    if (
      (stillReadingFile || (restoredOverview && activeTab === "overview")) &&
      Date.parse(latestTarget.presentedAt) < opened &&
      !(arrival && latestTurn && turnOwnsPresentation(latestTurn, latestTarget))
    )
      return;
    // Reopening a whole-file link would erase a more precise selection.
    if (
      latestTarget.kind === "code" &&
      activeTab === latestTarget.analysisId &&
      (reading?.selection_ids?.length || reading?.row_indices?.length) &&
      reading.run_id === latestTarget.position.run_id &&
      reading.artifact_name === latestTarget.position.artifact_name
    )
      return;
    if (activeTab === "overview" && graphOverview(catalog.value)) {
      graph.leaveForEvidence();
      setReturnReader({ kind: "graph" });
    }
    trail.unchanged();
    showTarget(latestTarget);
  }, [
    autoReading,
    targetSignature,
    deliverySignature,
    presented,
    replyKey,
    readReply,
    completedReport?.target.id,
  ]);

  // The first readable result can precede the reply. An old figure mentioned
  // in an explanation must never be announced as a fresh publication.
  const interim =
    working &&
    latestTarget &&
    !autoReading &&
    presented !== targetSignature &&
    Date.parse(latestTarget.presentedAt) >= opened
      ? latestTarget
      : undefined;
  const [visibleReferences, setVisibleReferences] = useState<
    Record<string, { reference: ResearchObjectReference | null; caption?: ReadingCaption }>
  >({});
  const visibleReading = reportOpen && displayedReport ? {
    reference: { kind: "report" as const, report_id: displayedReport.id },
    caption: { label: reportCaption(displayedReport) },
  } : visibleReferences[activeTab];
  const newProduct = !!(arrival && (progressProduct || progressTarget));
  // The researcher can also open the exact edition from the reply, history,
  // or version picker. A request to open it is not yet a successful reading.
  const seenOnCanvas = !history.isOpen && !upload && !evidence && !commonSample &&
    deliveredReading(progressProduct?.target, visibleReading?.reference);
  const alreadyShown = seenOnCanvas || (
    !!progressTarget &&
    progressTarget === latestTarget &&
    (presented === targetSignature || (autoReading && !deliverySignature)) &&
    (!progressProduct ||
      productMatchesPresentation(progressProduct.target, progressTarget)));
  const [displayedDiscussion, setDisplayedDiscussion] = useState<string>();
  const visibleDiscussionId =
    !quick &&
    !history.isOpen &&
    returnReader !== "records" &&
    (assistantOpen || detached) ? displayedDiscussion : undefined;
  const replyVisible = !manualReading && !!currentTask &&
    visibleDiscussionId === currentTask.id && visibleDiscussionId === latestTurn?.id;
  useEffect(() => {
    if (replyKey && (newProduct ? alreadyShown : replyVisible))
      setReadReply(replyKey);
  }, [replyKey, newProduct, alreadyShown, replyVisible]);
  const seeResult = interim
    ? () => {
        markPresented(targetSignature);
        openProgressTarget(interim);
      }
    : newProduct && !alreadyShown && replyKey && readReply !== replyKey
      ? () => {
          setReadReply(replyKey);
          if (discussionTask && previousWork && previousWork.id === latestTurn?.id && pairedReadings(previousWork).length) {
            setRequestedTask({ id: discussionTask.id, pair: previousWork.generation });
            if (detached) assistantWindow.focus();
            else if (focused || asking) setAsking("full");
            else setAssistantOpen(true);
          } else {
            newestPage();
            if (latestTurn && progressProduct && progressProduct.target.kind !== "report")
              openDiscussion(latestTurn.id);
          }
        }
      : undefined;

  const resumeFollowing = () => {
    setReviewingOverview(false);
    setReadReply(replyKey);
    markPresented("");
    try { localStorage.removeItem(followPreference); } catch { /* This tab only. */ }
    setFollowing(true);
    if (followDelivery) {
      markPresented(deliverySignature);
      if (delivery) openReport(delivery.report_id);
    } else if (latestTarget) {
      markPresented(targetSignature);
      showTarget(latestTarget);
    }
  };
  const [prompt, setPrompt] = useState(restored?.prompt ?? "");
  const [recommendationDraft, setRecommendationDraft] =
    useState<RecommendationDraft | null>(restored?.recommendation ?? null);
  const [references, setReferences] = useState<ResearchObjectReference[]>(restored?.references ?? []);
  const [composerTarget, setComposerTarget] = useState<ComposerTarget>("ordinary");
  const [attachmentRequest, setAttachmentRequest] =
    useState<ResearchAttachment>();
  const seeReply = !interim && !newProduct && latestTurn && replyKey && readReply !== replyKey
    ? () => {
        setReadReply(replyKey);
        setAttachmentRequest(undefined);
        setRequestedTask({ id: latestTurn.id });
        if (detached) assistantWindow.focus();
        else if (focused || asking) setAsking("full");
        else setAssistantOpen(true);
      }
    : undefined;
  useEffect(() => {
    const attach = (event: Event) => {
      const request = (event as CustomEvent<ResearchAttachment>).detail;
      if (request.researchId !== study.server.id) return;
      setAttachmentRequest(request);
      if (detached) {
        if (request.intent === "ask") pauseFollowing();
        assistantWindow.focus();
      } else if (request.intent === "ask") {
        questionTrigger.current = event.target instanceof HTMLElement
          ? event.target : document.activeElement instanceof HTMLElement ? document.activeElement : null;
        setAsking("short");
        pauseFollowing();
      } else setAssistantOpen(true);
    };
    window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attach);
    return () => window.removeEventListener(RESEARCH_ATTACHMENT_EVENT, attach);
  }, [
    study.updateContext,
    layout.narrow,
    assistantOpen,
    study.server.id,
    detached,
  ]);
  const addReference = (value: ResearchObjectReference) => {
    setReferences((old) =>
      old.some(
        (item) => researchReferenceKey(item) === researchReferenceKey(value),
      )
        ? old
        : [...old, structuredClone(value)],
    );
  };
  const showReference = (id: string): ShowReference => (reference, caption) => {
    const value = { reference, caption };
    setVisibleReferences(old => JSON.stringify(old[id]) === JSON.stringify(value)
      ? old : { ...old, [id]: value });
  };
  const [candidateReference, setCandidateReference] =
    useState<ResearchObjectReference | null>(null);
  const [newDiscussion, setNewDiscussion] = useState(restored?.newDiscussion ?? false);
  const openDiscussion = (id: string, questionId?: string) => {
    setAttachmentRequest(undefined);
    setRequestedTask({ id, questionId });
    setAssistantOpen(true);
  };
  const loadedStudy = useRef(study.server.id);
  useEffect(() => {
    if (loadedStudy.current === study.server.id) return;
    loadedStudy.current = study.server.id;
    setReferences(restored?.references ?? []);
    setAsking(undefined);
    setReadReply(undefined);
    setReportReturn(undefined);
    setInspection(undefined);
    setReviewingOverview(false);
    setEditingInquiry(undefined);
    setShelfFocus(undefined);
    setReturnReader(undefined);
    setAttachmentRequest(undefined);
    setPrompt(restored?.prompt ?? "");
    setRecommendationDraft(restored?.recommendation ?? null);
    setVisibleReferences({});
    setNewDiscussion(restored?.newDiscussion ?? false);
  }, [study.server.id]);
  const openSource = (source: WorkspaceSource) =>
    openWorkspaceDestination({ kind: "source", source }, "keep");
  const showSource = (source: WorkspaceSource) => {
    trail.begin();
    study.updateContext({
      center: "source",
      inspector_collapsed: false,
      inspector: "assistant",
      reader_return:
        activeTab === "candidates"
          ? "candidates"
          : context.center === "source"
            ? context.reader_return
            : context.center,
      reader: {
        document_id: source.document_id,
        release: source.release,
        identity: source.identity ?? null,
        page: source.page ?? 1,
        mode: "text",
        zoom: 1,
        scroll: 0,
        offset: source.offset ?? 0,
      },
    });
  };
  const closeSourceReading = (returnToShelf = true) => {
    if (!context.reader || context.center !== "source") return;
    study.updateContext({
      center: context.reader_return ?? "overview",
      reader: null,
    });
    if (returnToShelf && sourceFromShelf) desk.full("literature");
    setSourceFromShelf(false);
  };
  const openResearchGraph = (questionId?: string, analysisId?: string, judgment = false) => {
    trail.begin();
    desk.leave();
    setUpload(undefined);
    pauseFollowing();
    setReviewingOverview(true);
    if (history.isOpen) history.close();
    setReturnReader(undefined);
    if (questionId) graph.locate(questionId, analysisId, judgment);
    if (activeTab !== "overview" || context.center !== "overview")
      navigateDisplay({ center: "overview" });
  };
  const visitGraphFromPage = () => openResearchGraph();
  const revealChange = (change: GraphChange) => {
    if (change.report) {
      pauseFollowing();
      openReport(change.report);
      return;
    }
    visitGraphFromPage();
    if (
      change.analysis &&
      !change.question &&
      inquiry?.items.some((i) => i.content.kind === "question")
    ) {
      graph.openUnassigned(change.analysis);
    } else graph.reveal(change);
  };
  const openReplyTarget = (target: PathTarget) =>
    openWorkspaceDestination(pathDestination(target), "returnable");
  const assistant = (
    <Assistant
      study={study}
      discussionSurface={
        !history.isOpen && !editingInquiry && !inDirectory && context.center !== "source" && !card &&
        (assistantOpen || detached) && !layout.narrow
          ? {
              stage: centralStage, page: activeTab,
              blank: activeTab === "overview" && !analyses.length && !draftCount &&
                !inquiry?.items.some(item => item.content.kind === "question") &&
                !inquiry?.analyses.length && !inquiry?.reports?.length && !inquiry?.findings?.length &&
                !catalog.value?.activities.length && !study.server.materials.length &&
                !study.server.files?.length,
            }
          : undefined
      }
      onComposerTarget={setComposerTarget}
      webSearchAvailable={webSearchAvailable}
      inquiryTitle={id => {
        const item = inquiry?.items.find(item => item.id === id);
        return item?.content.kind === "question" ? item.content.text : undefined;
      }}
      inquiryAtSend={graph.inquiryAtSend(
        activeTab === "overview" &&
          !history.isOpen &&
          !reportOpen &&
          !editingInquiry &&
          !inDirectory,
        inquiry,
      )}
      onOpenDirection={(id) => {
        openResearchGraph(id, undefined, true);
        if (detached) window.focus();
      }}
      onExplore={openExploration}
      expanded={
        !detached &&
        layout.assistant === "floating" &&
        !layout.narrow &&
        assistantExpanded
      }
      embeddedHeader
      quick={quick}
      questionHost={quick ? questionHost : null}
      onRequireDiscussion={() =>
        detached ? assistantWindow.focus() : setAsking("full")
      }
      activityNames={Object.fromEntries(
        (catalog.value?.activities ?? []).map((item) => [item.id, item.title]),
      )}
      variableNames={variableNames}
      requestedTask={requestedTask}
      resumeDiscussion={!initialOriginal && !initialUpload}
      visibleReading={visibleReading}
      onDisplayedDiscussion={setDisplayedDiscussion}
      onReadHistory={pauseFollowing}
      deliveredTaskId={manualReading ? undefined : arrival?.taskId}
      attachmentRequest={attachmentRequest}
      codeRuns={codeRuns.runs}
      onResearchAction={() => setResearchActionVersion((value) => value + 1)}
      beforeReply={async () => {
        await study.flush();
      }}
      onNavigate={(value) => {
        if (value.target)
          openWorkspaceDestination(
            { kind: "reading", position: value.target },
            "returnable",
          );
      }}
      onResumePosition={(position) =>
        openWorkspaceDestination({ kind: "reading", position }, "returnable")
      }
      onOpenDelivery={openReplyTarget}
      assistance={assistance}
      sharedActivity={
        currentTask
          ? {
              researchId: study.server.id,
              taskId: currentTask.id,
              generation: currentTask.generation,
              ...activity,
            }
          : undefined
      }
      openCard={(id) => setCard(findVariable(id))}
      openSource={openSource}
      prompt={prompt}
      recommendationDraft={recommendationDraft}
      setRecommendationDraft={setRecommendationDraft}
      workStatusManaged
      setPrompt={setPrompt}
      onComposeEdit={() => {
        if (following) {
          setFollowing(false);
          draftPausedFollow.current = true;
        }
      }}
      onMessageAccepted={() => {
        if (quick) closeQuestion();
        if (!draftPausedFollow.current) return;
        draftPausedFollow.current = false;
        setFollowing(true);
      }}
      onOpenCoverage={(id) => {
        pauseFollowing();
        openCoverage(id);
      }}
      references={references}
      replaceReferences={setReferences}
      addReference={addReference}
      removeReference={(index) =>
        setReferences((old) => old.filter((_, at) => at !== index))
      }
      newDiscussion={newDiscussion}
      onNewDiscussionChange={setNewDiscussion}
      clearReferences={() => {
        setReferences([]);
        setNewDiscussion(false);
      }}
      openCandidates={(task) => {
        pauseFollowing();
        openCandidates(task);
        const first = candidateGroupsForTask(task)[0];
        if (first) setRequestedCandidateGroup({ id: first.branch.id });
      }}
    />
  );
  const [passage, setPassage] = useState<ResearchObjectReference | null>(null);
  const reader =
    context.center === "source" && context.reader ? (
      <SourceReader
        study={study}
        onResume={resumePosition}
        onPassage={setPassage}
        openMeasurement={(id) => {
          const measurement = findVariable(id);
          if (!measurement) return;
          pauseFollowing();
          setSourceFromShelf(false);
          study.updateContext({
            card: { id: measurement.id, sha256: measurement.sha256 },
            card_material_id: null, card_adoption_digest: null,
            center: context.reader_return ?? "overview",
            reader: null,
          });
        }}
        embedded={!!card}
        returnLabel={sourceFromShelf ? "文献资料" : reportOpen ? "报告" : undefined}
        onReturn={sourceFromShelf ? closeSourceReading : undefined}
      />
    ) : undefined;
  function readingTitle(analysis: ResearchAnalysis) {
    const reading = readingForOpen(analysis);
    const chart = reading.code_reading;
    if (
      !chart?.artifact_name ||
      reading.analysis_section !== "results" ||
      analysis.code_run_ids.length !== 1 ||
      analysis.question
    )
      return analysis.title;
    const first = codeRuns.runs.find(
      (run) => run.id === analysis.code_run_ids[0],
    );
    if (first?.title !== analysis.title) return analysis.title;
    const run = codeRuns.runs.find((item) => item.id === chart.run_id);
    return (
      run?.artifacts?.find((item) => item.name === chart.artifact_name)?.view
        ?.title || analysis.title
    );
  }
  const titles = analysisPageTitles(study.server, codeRuns.runs, readingTitle);
  function sourceFile(ref: ViewState["code_reading"]) {
    if (!ref?.artifact_name) return;
    return codeRuns.runs
      .find((run) => run.id === ref.run_id)
      ?.artifacts?.find((file) => file.name === ref.artifact_name);
  }
  function sourceLabel(id: string, ref: ViewState["code_reading"]) {
    const file = sourceFile(ref);
    const prior = savedPage(id);
    const digest = savedDigest(prior, ref);
    const original =
      digest && prior && "original" in prior ? prior.original : undefined;
    return {
      original: original ?? file?.science?.title ?? file?.view?.title,
      digest: digest ?? file?.sha256,
    };
  }
  const independentTitle =
    savedStandalone?.kind === "visualization"
      ? (visualizations.find((v) => v.id === savedStandalone.visualization_id)
          ?.title ?? "分析视图")
      : savedStandalone?.kind === "code"
        ? sourceLabel("reading", savedStandalone).original ||
          savedStandalone.artifact_name ||
          codeRuns.runs.find((run) => run.id === savedStandalone.run_id)?.title
        : undefined;
  const discussionTitle = (task: typeof working) =>
    task && questionForTask(task, assistance.tasks, study.server.delegations).text?.trim();
  const entries: WorkPage[] = [
    ...openCoverageIds.map((id) => ({
      id: "coverage:" + id,
      title: discussionTitle(assistance.tasks.find((t) => t.id === id)) || "共同样本",
      tooltip: "共同样本",
      group: "materials" as const,
    })),
    ...explorationPages.map((page) => ({
      id: page.id,
      ...explorationLabel(
        page.reference, study.server.materials, readings.values,
        listTitles.get(page.reference.query.member_list_ref),
      ),
      group: "materials" as const,
    })),
    ...processingPages
      .filter((page) => openedEditors.includes(page.id))
      .map((page) => ({
        id: page.id,
        title: page.draft?.transform?.name?.trim() ? "加工 "+editLabel(page) : page.title,
        tooltip: page.title,
        group: "processing" as const,
      })),
    ...(candidatePageOpen
      ? [
          {
            id: "candidates",
            title: "查找变量",
            group: "materials" as const,
          },
        ]
      : []),
    ...openAnalyses.map((page) => {
      const title = titles.get(page.id) ?? page.title;
      return {
        ...page,
        title,
        tooltip: title !== page.title ? page.title : page.question || undefined,
        group: "analyses" as const,
      };
    }),
    ...(savedStandalone
      ? [
          {
            id: "reading",
            title: independentTitle || "研究产物",
            group: "analyses" as const,
          },
        ]
      : []),
    ...(reportTab && reportTab !== "closed"
      ? [{ id: "report", title: "研究报告", tooltip: displayedReport?.title, group: "reports" as const }]
      : []),
  ];
  const pageNames=useRef(new Map(saved?.pages.map(stop=>[stop.id,stop.title])));
  const navigationItems=labelPages(entries,pageNames.current);
  React.useLayoutEffect(()=>{
    pageNames.current=new Map(navigationItems.map(page=>[page.id,page.title]));
  });
  const selectWorkPage = (id: string) => {
    trail.begin();
    desk.leave();
    if (id === "overview") return openResearchGraph();
    const via = trail.last(id)?.via;
    setReturnReader(via ? {kind: "graph", questionId: via} : undefined);
    pauseFollowing();
    if (id === "report") openReport();
    else if (reportOpen && id === workTab) leaveReport();
    else if (id.startsWith("coverage:")) openCoverage(id.slice(9));
    else if (processing.find(id)) viewEditor(processing.find(id)!);
    else if (explorationPages.some((page) => page.id === id))
      navigateDisplay({ center: "exploration", active_exploration_id: id });
    else if (id === "candidates") openCandidates();
    else if (id === "reading") {
      if (savedStandalone) openStandalone(savedStandalone, true);
    } else openAnalysis(openAnalyses.find((page) => page.id === id)!);
  };
  const resultReference =
    activeTab === activeExploration?.id
      ? activeExploration.reference
      : activeTab === "reading" ||
          (activeTab === currentAnalysis?.id &&
            (context.analysis_section ?? "results") === "results")
        ? (visibleReferences[activeTab]?.reference ?? null)
        : null;
  const currentReference: ResearchObjectReference | null =
    reportOpen
      ? displayedReport ? { kind: "report", report_id: displayedReport.id } : null
      : activeTab === "candidates"
      ? candidateReference
      : activeProcessing && activeTab === activeProcessing.id
        ? (visibleReferences[activeTab]?.reference ??
          processingReference(activeProcessing, study.server.materials))
        : resultReference;
  const openReportOriginal = (target: FindingOriginal, report: ProgressReport, enter = false) => {
    pauseFollowing();
    const destination = originalDestination(target);
    const reference: ResearchObjectReference | null =
      target.kind === "code" && target.artifact_name
        ? { kind: "code", run_id: target.id, artifact_name: target.artifact_name,
            ...codeLocator(target) }
        : target.kind === "visualization" && destination.kind === "reading" && destination.position.kind === "visualization"
          ? destination.position : null;
    const pin = !enter && readingPin(study.server.id, reference, codeRuns.runs);
    if (pin) {
      trail.begin();
      setInspection({ reportId: report.id, pin, target });
      return;
    }
    setInspection(undefined);
    if (destination.kind === "reading") {
      setReportReturn({ id: report.id, title: report.title });
    }
    openWorkspaceDestination(destination, "keep", report.id);
  };
  const citation = reportOpen && displayedReport && inspection?.reportId === displayedReport.id
    ? {
        pin: inspection.pin,
        close: () => setInspection(undefined),
        open: (reading: ResearchObjectReference) => {
          const target: FindingOriginal = reading.kind === "code"
            ? { kind: "code", id: reading.run_id, artifact_name: reading.artifact_name,
                ...codeLocator(reading) }
            : reading.kind === "visualization"
              ? { kind: "visualization", id: reading.visualization_id, reading }
              : inspection.target;
          openReportOriginal(target, displayedReport, true);
        },
      }
    : undefined;
  const comparison = useParallelReading(resultReference, {
    study,
    runs: codeRuns.runs,
    cards: data.manifest.cards,
    openMaterials: () => setMaterialsOpen(true),
  }, layout.sideBySide, citation, activeTab, saved?.pages.find(p=>p.id===saved.active)?.pin);
  function stopAt(id: string): Stop | undefined {
    const title =
      navigationItems.find((page) => page.id === id)?.title ?? "研究图";
    const at = id === activeTab;
    const analysis = analyses.find((a) => a.id === id);
    const exploration = explorationPages.find((p) => p.id === id);
    const editor = processing.find(id);
    const visible = at ? visibleReferences[id]?.reference : undefined;
    let page: PageAddress;
    if (id === "overview")
      page = {
        kind: "graph",
        location: {
          question: graph.focus.questionId,
          explicit: graph.focus.explicit,
          reader: graph.reader,
        },
      };
    else if (id === "report") {
      const place = context.reading_place?.report;
      const report =
        place?.report_id ?? displayedReport?.id ?? requestedEdition.id;
      page = { kind: "report", report, place, citation: inspection };
    } else if (exploration) page = { kind: "exploration", page: exploration };
    else if (editor)
      page = {
        kind: "processing",
        mode: editor.mode,
        from: editor.source_exploration_id,
      };
    else if (id.startsWith("coverage:"))
      page = { kind: "coverage", task: id.slice(9) };
    else if (id === "candidates")
      page = { kind: "candidates", position: context.candidates };
    else if (id === "reading" && savedStandalone) {
      const position: ReadingPosition =
        savedStandalone.kind === "visualization" && visible?.kind === "visualization" &&
        savedStandalone.visualization_id === visible.visualization_id
          ? { ...visible, scroll: 0 }
          : savedStandalone;
      page = {
        kind: "reading",
        position,
        ...sourceLabel(id, position.kind === "code" ? position : null),
      };
    } else if (analysis) {
      const { analysis_section, code_reading, analysis_scroll } = at
        ? context
        : readingForOpen(analysis);
      const visualization: ReadingPosition | undefined =
        visible?.kind === "visualization"
          ? { ...visible, scroll: 0 }
          : at && !code_reading && requestedPosition?.kind === "visualization"
            ? requestedPosition
            : undefined;
      page = {
        kind: "analysis",
        reading: { analysis_section, code_reading, analysis_scroll },
        visualization,
        ...sourceLabel(id, code_reading),
      };
    } else return;
    return {
      id,
      title,
      page,
      source: at && context.center === "source" ? context.reader : undefined,
      sample: at ? commonSample : undefined,
      pin: comparison.pin,
      via:
        at && typeof returnReader === "object"
          ? returnReader.questionId
          : undefined,
    };
  }
  const here = stopAt(activeTab) ?? stopAt("overview")!;
  const trail = useReadingTrail({
    book,
    research: study.server.id,
    view: context,
    current: here,
    processing,
    initial: saved,
    changes: progress.stamp,
    opened: navigationItems.map((page) => page.id),
    waiting: (target) => {
      const ref = fileAt(target.page);
      if (!ref || !ref.artifact_name || sourceFile(ref)) return;
      if (codeRuns.busy) return "正在读取原件目录，请稍后再试。";
      if (codeRuns.error) return "暂时无法读取原件目录，请稍后重试。";
    },
    unavailable: (target) =>
      cannotReopen(
        target,
        study.snapshot(),
        codeRuns.runs,
        !!processing.find(target.id),
      ),
    captureRecords: () =>
      history.isOpen
        ? {
            selection: history.selection,
            detail: history.activityMode,
            place: history.reader.capture?.() ?? history.reader.place,
          }
        : undefined,
    restore: restoreStop,
    warn: setCommandError,
  });
  React.useLayoutEffect(() =>
    processing.onDiscard((id) => {
      trail.discard(id);
      setDiscardPage((page) => (page?.id === id ? undefined : page));
      if (openedEditors.includes(id)) closeProcessing(id, "overview");
    }),
  );
  function restoreStop(target: Stop, reopen: boolean) {
    const { page, id } = target;
    setCommandError("");
    setReturnReader(
      target.via ? { kind: "graph", questionId: target.via } : undefined,
    );
    setReportReturn(undefined);
    setUpload(undefined);
    setEvidence(undefined);
    setCommonSample(target.sample);
    setRequestedPosition(undefined);
    desk.leave();
    pauseFollowing();
    if (history.isOpen) history.close();
    const fixed = pinForVisit(comparison.pin, target.pin, reopen);
    if (fixed !== comparison.pin) comparison.restorePin(fixed);
    switch (page.kind) {
      case "graph":
        graph.restore(page.location);
        setReviewingOverview(true);
        navigateDisplay({ center: "overview" });
        break;
      case "analysis": {
        const reading = page.reading;
        navigateDisplay({
          ...reading,
          center: "analysis",
          active_analysis_id: id,
          open_analysis_ids: [
            ...new Set([...(context.open_analysis_ids ?? []), id]),
          ],
        });
        setRequestedPosition(
          page.visualization ??
            (reading.code_reading
              ? {
                  kind: "code",
                  ...reading.code_reading,
                  scroll: reading.analysis_scroll ?? 0,
                }
              : undefined),
        );
        break;
      }
      case "reading":
        openStandalone(page.position, true);
        break;
      case "processing":
        viewEditor({
          ...processing.find(id)!,
          mode: page.mode,
          source_exploration_id: page.from,
        });
        break;
      case "exploration":
        navigateDisplay({
          center: "exploration",
          active_exploration_id: id,
          explorations: explorationPages.some((p) => p.id === id)
            ? explorationPages.map((p) => (p.id === id ? page.page : p))
            : [...explorationPages, page.page],
        });
        break;
      case "report":
        openReport(page.report);
        setInspection(page.citation);
        study.updateContext({ reading_place: { report: page.place ?? null } });
        break;
      case "candidates":
        navigateDisplay({ center: "candidates", candidates: page.position });
        setCandidatePageOpen(true);
        break;
      case "coverage":
        openCoverage(page.task);
        break;
    }
    if (target.source)
      study.updateContext({
        center: "source",
        reader: target.source,
        reader_return:
          page.kind === "reading"
            ? "analysis"
            : page.kind === "graph" ||
                page.kind === "coverage" ||
                page.kind === "report"
              ? "overview"
              : page.kind,
      });
    if (target.records) history.restore(target.records);
  }
  const recentPages = useRef<string[]>([]);
  const graphNavigation =
    activeTab === "overview" && !!graphOverview(catalog.value);
  // In focus mode even the active tab is hidden, but its panel still needs a label.
  const hiddenLabels = new Map(
    [...processingPages, ...openAnalyses, { id: "candidates", title: "查找变量" }]
      .map((page) => [page.id, page.title] as const),
  );
  if (reportTab) hiddenLabels.set("report", "研究报告");
  for (const page of navigationItems) {
    if (focused) hiddenLabels.set(page.id, page.title);
    else hiddenLabels.delete(page.id);
  }
  const openResource = (kind: ResourceTab | "all") => {
    pauseFollowing();
    setShelfFocus(undefined);
    if (layout.narrow) layout.show(false);
    if (kind === "variables") {
      desk.leave();
      openCandidates();
    } else desk.full(kind === "all" ? "variables" : kind);
  };
  const tableHere = activeExploration?.id === activeTab ? activeExploration : undefined;
  const addToExploration = (materials: Material[]) => {
    if (!tableHere) return;
    const current = latestContext.current.explorations?.find((page) => page.id === tableHere.id);
    if (!current || explorationIdentity(current.reference) !== explorationIdentity(tableHere.reference))
      throw new Error("原探索已变化，请回到工作页核对后再加入。");
    const ref = current.reference;
    const variables = [...new Set([...ref.query.variables, ...materials.map((item) => item.id)])];
    const next = changeExplorationMaterials(ref, variables, study.server.materials, materials);
    if (next !== ref) updateExploration(tableHere.id, next);
    setCommandError("");
    if (desk.mode === "full") desk.leave();
  };
  const applyTable = (sample: SavedSample, ref: PairingReference, here: boolean) => {
    try {
      if (here && (!tableHere || !latestContext.current.explorations?.some(
        (p) => p.id === tableHere.id && explorationIdentity(p.reference) === explorationIdentity(tableHere.reference)
      ))) return;
      const next = applyPairing(sample, ref, available, here ? tableHere?.reference : undefined);
      setCommandError("");
      setCommonSample(undefined);
      if (here && tableHere) {
        setMaterialsOpen(false);
        updateExploration(tableHere.id, next);
      } else openExploration(next, false);
    } catch (e) {
      setCommandError((e as Error).message);
    }
  };
  const reuseTable = async (ref: PairingReference, here: boolean) => {
    try {
      const {samples} = await loadTables(study.server.id);
      const sample = samples?.find(s=>s.sample_ref === ref.sample_ref);
      if (!sample) throw new Error("在这项研究中没有找到原配对表。");
      applyTable(sample,ref,here);
    } catch (e) {
      setCommandError((e as Error).message);
    }
  };
  // Only the visible page can name the run. Reopening an analysis from
  // the directory does not inherit yesterday's question about the same table.
  const materialReading = comparison.visibleReference ?? (reportOpen ? undefined : resultReference);
  const graphVisible = !reportOpen && activeTab === "overview" && !inDirectory && !history.isOpen;
  const deskSource: DeskSource | undefined =
    selectedSource(materialReading, !!citation) ??
    (reportOpen && displayedReport
      ? { title: "报告依据", target: { kind: "report", id: displayedReport.id } }
      : graphVisible ? judgmentSource(inspected, inquiry) : undefined);
  const materialRun = materialReading?.kind === "code" ? materialReading.run_id : undefined;
  const materialAnalysis = graphVisible ? inspected?.analysis
    : !reportOpen && activeTab === currentAnalysis?.id && !comparison.visibleReference
      ? currentAnalysis.id : undefined;
  const materialQuestion = activeQuestion?.id ??
    (typeof returnReader === "object" && materialAnalysis ? returnReader.questionId : undefined);
  const materialInput = materialRun || materialAnalysis ? {
    analysisId: materialAnalysis, runId: materialRun, questionId:materialQuestion,
    title: analyses.find(a=>a.id===materialAnalysis)?.title ??
      codeRuns.runs.find(r=>r.id===materialRun)?.title,
  } : undefined;
  const materialRefresh = JSON.stringify([study.server.version, researchActionVersion, replyKey]);
  const { relations, inputs } = useMaterialRelations(desk, questions, study.server.id, materialRefresh);
  const locateMaterial = (material: Material) => {
    openResearchGraph();
    if (focused) setFocused(false);
    desk.reveal(material);
  };
  const tableActions:TableActions = {
    research:study.server.id, refresh:materialRefresh, inputs,
    locate:(sample)=>{
      openResearchGraph();
      if (focused) setFocused(false);
      desk.revealTable(sample);
    },
    canApply:!!tableHere,
    browse:({kind,id,artifact,questionId,reading,scenario,...location})=>{
      if(kind==="sample") return openWorkspaceDestination({kind:"common_sample",id,sample_reading:reading,scenario_ref:scenario});
      desk.leave();
      if(kind==="question") return openResearchGraph(id);
      if(kind==="run") return openCode(id,artifact,location);
      if (questionId) return openResearchGraph(questionId, id);
      openWorkspaceDestination({kind:"analysis",id});
    },
    open:(sample,formation)=>setCommonSample({kind:"common_sample",id:sample.sample_ref,formation}),
    apply:(sample,here)=>applyTable(sample,{sample_ref:sample.sample_ref},here),
  };
  const closeWorkPage = (id:string, fallback:string) => {
    trail.close(id,stopAt(id));
    if (activeTab === id) pauseFollowing();
    if (id === "report") {
      leaveReport();
      setReportTab("closed");
      setInspection(undefined);
      setReportReturn(undefined);
      if (returnReader === "records") history.open();
      if (returnReader === "detail") history.openAt();
      setReturnReader(undefined);
      return;
    }
    if (processingPages.some((page) => page.id === id)) {
      closeProcessing(id, fallback);
      return;
    } else if (id.startsWith("coverage:")) {
      setOpenCoverageIds((ids) =>
        ids.filter((key) => "coverage:" + key !== id),
      );
    } else if (explorationPages.some((page) => page.id === id))
      closeExploration(id);
    else if (id === "candidates") setCandidatePageOpen(false);
    else if (id === "reading") {
      setIndependent(undefined);
      setStandaloneOpen(false);
    } else {
      const remaining = openAnalyses.filter((page) => page.id !== id);
      const openIds = remaining.map((page) => page.id);
      const next = remaining.find((page) => page.id === fallback);
      if (activeTab === id && next) {
        openAnalysis(next, { open_analysis_ids: openIds });
        return;
      }
      study.updateContext({
        open_analysis_ids: openIds,
        ...(currentAnalysis?.id === id
          ? { active_analysis_id: null }
          : {}),
      });
    }
    if (activeTab === id) selectWorkPage(fallback);
  };
  const currentPage = navigationItems.find(page => page.id === activeTab);
  const tabNavigation = (
    <div
      className="research-page-navigation"
      hidden={focused || graphNavigation || !currentPage}
    >
      {Array.from(hiddenLabels, ([id, title]) => (
        <span hidden key={id} id={`workspace-tab-${id}`}>{title}</span>
      ))}
      {!focused && !graphNavigation && currentPage && (
        <span className="work-page-place" title={currentPage.tooltip}>{currentPage.title}</span>
      )}
      {!focused && !graphNavigation && !comparison.primaryHidden && (
        <div className="work-page-tools" ref={setPageTools} />
      )}
    </div>
  );
  const candidateTask =
    assistance.tasks.find((task) => task.id === context.candidates?.task_id) ??
    latestCandidates;
  return (
    <QuestionLinks.Provider value={{
      research: study.server.id, inquiry, refresh: catalog.retry,
      saved: (item) => {
        catalog.saved(item);
        setResearchActionVersion(v => v + 1);
      },
      open: id => {
        setEvidence(undefined);
        setCommonSample(undefined);
        openResearchGraph(id);
      },
      history: id => {
        pauseFollowing();
        setReviewingOverview(true);
        setReturnReader(undefined);
        history.openQuestion(id);
      },
    }}>
    <MemberListManager key={study.server.id} research={study.server.id}
      active={tableHere?.reference} available={available}
      sample={ref => setCommonSample({kind:"common_sample",id:ref})}
      open={(source, list) => {
        if (list) listTitles.remember(list);
        desk.leave();
        setCommonSample(undefined);
        if (source.kind === "exploration") openExploration(source);
        else openCode(source.run_id, source.artifact_name, source);
      }}>
    <ChartOverlapProvider>
    <ParallelSampleContext.Provider value={comparison.samples}>
    <VisitOriginal.Provider
      value={(target, source) => {
        setCommonSample(undefined);
        if (source) {
          openSource({ document_id: source.document_id, release: source.release,
            page: source.page ?? undefined, identity: source.identity });
          return;
        }
        if (target.kind === "upload") {
          const reading = study.server.files?.find(file =>
            file.id === target.id && (!target.version || file.sha256 === target.version),
          );
          if (reading) {
            pauseFollowing();
            const first = target.row_indices?.[0];
            setUpload({ reading, row: first == null ? undefined : first + 2 });
          }
        } else if (target.kind === "code" || target.kind === "common_sample")
          openFindingOriginal({ ...target, kind: target.kind });
        else if (target.kind === "report")
          openWorkspaceDestination({ kind: target.kind, id: target.id });
      }}
    >
      <ReaderChanges.Provider value={trail.saveSoon}>
      <ArtifactRuns.Provider value={codeRuns.runs}>
      <ReplyReading.Provider value={{
        research: study.server.id, files: study.server.files, tasks: assistance.tasks, inquiry,
        openTarget: openReplyTarget,
        openMessage: (id) => {
          pauseFollowing();
                setReturnReader(undefined);
          history.openMessage(id);
          window.focus();
        },
        openTable: value => {
          pauseFollowing();
          setUpload(value);
          if (detached) window.focus();
        },
      }}>
      <AttachmentTarget.Provider value={composerTarget}>
      <ModalAssistantProvider
        windowSlot={assistantWindow.view?.slot}
        onRecall={recallAssistant}
        homeCollapsed={!assistantOpen && !asking}
        workStatusHome={workStatusHome}
        assistant={assistant}
        discussionRequest={requestedTask}
        attachmentRequest={attachmentRequest?.intent === "ask" ? undefined : attachmentRequest}
        workStatus={
          <ResearchWorkStatus
            study={study}
            visibleDiscussionId={visibleDiscussionId}
            task={currentTask}
            tasks={assistance.tasks}
            workerTasks={assistance.workerTasks}
            codeRuns={codeRuns.runs}
            onRefreshRuns={codeRuns.refresh}
            activity={activity}
            connectionError={assistance.connectionError || undefined}
            onStopTask={(task) => assistance.command(task, "stop")}
            onContinueTask={(task) => assistance.command(task, "continue")}
            onResumeDelegation={async (id) => {
              const researchId = study.server.id;
              const saved = await request<Research>(
                `/researches/${encodeURIComponent(researchId)}/delegations/${encodeURIComponent(id)}/resume`,
                {
                  method: "POST",
                  body: JSON.stringify({ operation_id: operationId() }),
                },
              );
              const next = saved.delegations?.find(
                (entry) => entry.id === id,
              )?.task_id;
              if (saved.id !== researchId || !next)
                throw new Error("未收到原研究委托的接续任务。");
              const followed = await assistance.followContinuation(next);
              if (followed) openDiscussion(followed);
              await study.refresh();
            }}
            stopDisabled={assistance.busy}
            submitting={assistance.submitting}
            onOpenTask={openDiscussion}
            onOpenProduct={openReplyTarget}
          />
        }
      >
        {upload && <FileReader key={JSON.stringify([upload.reading.id, upload.row])} research={study.server.id}
        {...upload} close={() => setUpload(undefined)} />}
        {assistantWindow.view && (
          <AssistantWindowBar
            view={assistantWindow.view}
            title={study.server.title || study.server.question || "新研究"}
            onReturn={recallAssistant}
            onReply={seeReply}
            onResult={seeResult}
          />
        )}
        {switching && <div className="save-warning" role="status">正在保存当前工作…</div>}
        <div
          className="app-shell research-shell"
          inert={switching}
          aria-busy={switching || undefined}
          data-focused={focused || undefined}
          data-view-saving={study.viewPending || undefined}
          onPointerDownCapture={(event) => {
            if (
              (event.target as HTMLElement).closest("#workspace-materials .bag-item, #workspace-materials .desk-row")
            )
              pauseFollowing();
          }}
          onChangeCapture={(event) => {
            const target = event.target as HTMLElement;
            if (
              !target.closest(".assistant-dock-content") &&
              target.closest("#workspace-materials, dialog")
            )
              pauseFollowing();
          }}
        >
          <ResearchChoices
            study={study}
            open={choicesOpen}
            onClose={() => setChoicesOpen(false)}
            cards={data.manifest.cards}
            onInspectVariable={(id) => setCard(findVariable(id))}
            onAdopted={(proposal) => {
              if (proposal.kind !== "measurements") return;
              const selected = bagMaterials(study.snapshot()).filter(
                (material) =>
                  proposal.measurements?.some(
                    (ref) =>
                      ref.id === material.measurement.id &&
                      ref.sha256 === material.measurement.sha256,
                  ) &&
                  (material.scope.kind === "language"
                    ? material.scope.family_roots == null &&
                      !material.scope.excluded_family_roots?.length
                    : material.scope.society_areas == null &&
                      !material.scope.excluded_society_areas?.length),
              );
              setChoicesOpen(false);
              setShelfFocus(selected.map((m) => m.id));
              desk.full("variables");
            }}
            beforeAdopt={study.flush}
          />
          {editingInquiry && inquiry && (
            <Modal
              title="整理问题与概念"
              layout="reading"
              className="inquiry-edit-window"
              close={() => setEditingInquiry(undefined)}
            >
              <InquiryEditor
                research={study.server.id}
                overview={inquiry}
                initial={editingInquiry}
                materials={available}
                readings={readings.values}
                onRefresh={catalog.retry}
                onClose={() => setEditingInquiry(undefined)}
                onSaved={(item) => {
                  catalog.saved(item);
                  if (item.content.kind === "question") graph.locate(item.id);
                  if (inquiry.judgment_questions?.length)
                    setResearchActionVersion((v) => v + 1);
                  setEditingInquiry(undefined);
                }}
              />
            </Modal>
          )}
          {history.isOpen && (
            <ResearchHistoryWindow
              close={history.close}
              pathError={catalog.error}
              reader={history.reader}
              activityMode={history.activityMode}
              onLocate={openResearchGraph}
              retryPath={catalog.retry}
              deliveryError={deliveryError}
              retryDelivery={() => setDeliveryRetry((value) => value + 1)}
              research={study.server.id}
              question={study.server.question}
              version={pathVersion}
              replyKey={replyKey}
              catalog={catalog.value}
              selection={history.selection}
              onSelect={(selection) => {
                pauseFollowing();
                history.select(selection);
              }}
              onOpen={openPathNode}
              onOpenFinding={openFindingOriginal}
              onOpenSource={(source) => {
                setSourceFromShelf(false);
                openWorkspaceDestination(
                  { kind: "source", source },
                  "returnable",
                );
              }}
              onContinue={(taskId, eventId) => dispatchResearchAttachment({
                researchId: study.server.id, intent: "ask", references: [], continueFrom: { taskId, eventId },
              })}
              onDiscuss={(reference, label) => {
                if (label)
                  askAboutSelection(study.server.id, reference, { label });
                else requestResearchAttachment(study.server.id, reference);
              }}
            />
          )}
          <WorkspaceNavigation
            title={study.server.title || study.server.question || "新研究"}
            active={activeTab}
            pages={navigationItems}
            readingTools={<ReadingControls trail={trail} resume={resume && activeTab === "overview" && !trail.back ? () => {
              if (trail.reopen(resume)) setResume(undefined);
            } : undefined}/>}
            username={username}
            statusRef={workStatusHome}
            graphToolbarRef={
              focused && graphNavigation && !layout.narrow
                ? setGraphToolbar
                : undefined
            }
            focused={focused}
            onFocus={() => {
              desk.leave();
              if (!focused) pauseFollowing();
              setFocused(!focused);
            }}
            following={following}
            onFollow={() => {
              if (following) {
                try { localStorage.setItem(followPreference, "paused"); } catch { /* This tab only. */ }
                pauseFollowing();
              } else resumeFollowing();
            }}
            onChoose={() =>
              run(async () => {
                closeReadingWindows();
                await study.flush();
                choose(!!prompt.trim() || references.length > 0 || !!recommendationDraft);
              })
            }
            onLogout={() =>
              run(async () => {
                closeReadingWindows();
                await study.flush();
                logout();
              })
            }
            onSelect={(id) => {
              desk.leave();
              if (id === "overview") visitGraphFromPage();
              else if (id !== activeTab) selectWorkPage(id);
            }}
            historyOpen={history.isOpen && !history.activityMode}
            onHistory={openRecords}
            returnReport={
              evidence?.reportId ? undefined : reportReturn && {
                title: reportReturn.title,
                open: () => {
                  pauseFollowing();
                  openReport(reportReturn.id);
                },
              }
            }
            onReport={() => {
              desk.leave();
              pauseFollowing();
              openReport();
            }}
            questions={questions}
            activeQuestion={activeQuestion?.id}
            onQuestion={id => openResearchGraph(id)}
            onResource={openResource}
            recentPages={recentPages}
            onClosePage={closeWorkPage}
            running={working ? {label: discussionTitle(working) || "助手正在处理", open: () => openDiscussion(working.id)} : undefined}
            assistantOpen={assistantOpen || !!asking}
            progress={
              headerChanges.length > 0 && (
                <GraphProgress
                  changes={headerChanges}
                  clear={progress.clear}
                  onGraph={activeTab === "overview"}
                  visit={revealChange}
                />
              )
            }
            onResult={seeResult}
            onReply={seeReply}
            onAssistant={setAssistantOpen}
            onRecall={detached ? recallAssistant : undefined}
            pinned={comparison.pending}
            layout={
              !layout.narrow &&
              !focused && (
                <LayoutMenu
                  comparison={comparison.action}
                  placement={layout.assistant}
                  detached={detached}
                  onDetach={detachAssistant}
                  onPlace={placeAssistant}
                  onReset={() => {
                    if (detached) {
                      assistantWindow.release(false);
                      showLocalAssistant(true);
                    }
                    layout.reset();
                    setAssistantExpanded(false);
                  }}
                  hasWindows={layout.hasWindows}
                  hidden={layout.hiddenWindows}
                  onHide={() => layout.setHiddenWindows(!layout.hiddenWindows)}
                />
              )
            }
            onDragOver={allowResearchAttachmentDrop}
            onDrop={dropResearchAttachment}
          />
          <div
            className="workbench"
            data-front={
              layout.narrow && asking === "full"
                ? "assistant"
                : layout.narrow &&
                    !focused &&
                    !quick &&
                    !(detached && layout.front === "assistant")
                  ? layout.front
                  : undefined
            }
          >
            <div className="canvas-desk">
            <main
              ref={centralStage}
              className="central-stage"
              inert={desk.mode === "full"}
              onPointerDownCapture={pauseForReading}
              onWheelCapture={pauseForReading}
              onChangeCapture={pauseForReading}
              onKeyDownCapture={(event) => {
                if (
                  ![
                    "Tab",
                    "Escape",
                    "Shift",
                    "Control",
                    "Meta",
                    "Alt",
                  ].includes(event.key)
                )
                  pauseForReading(event);
              }}
            >
              {!graphNavigation && tabNavigation}
              {assistance.connectionError &&
                !assistantOpen &&
                !asking &&
                !detached && (
                  <p role="alert">
                    助手进展暂未更新：{assistance.connectionError}
                  </p>
                )}
              {visualizationError && (
                <p role="alert">图形读取失败：{visualizationError}</p>
              )}
              {codeRuns.error && (
                <p role="alert">
                  图表与代码产物暂未更新：{codeRuns.error}
                  <button disabled={codeRuns.busy} onClick={codeRuns.refresh}>
                    重试读取
                  </button>
                </p>
              )}
              {(currentReference?.kind === "report" ||
                (currentReference?.kind === "code" && currentReference.artifact_name)) &&
                <ReadingChanges study={study} revision={findingVersion} onComparisons={setVisibleComparisons} target={
                  currentReference.kind === "report" ? {report_id: currentReference.report_id}
                  : {run_id: currentReference.run_id, artifact_name: currentReference.artifact_name!}
                } openEdition={openReport} openChart={chart => {
                  openWorkspaceDestination({kind: "reading", position: {kind: "code", ...chart, scroll: 0}}, "returnable");
                }} />}
              <ReadingStage ref={display} comparison={comparison}>
                {reportTab && (
                  <section className="workspace-page report-reading" role="tabpanel"
                    id="workspace-panel-report" aria-labelledby="workspace-tab-report" hidden={!reportOpen}>
                    <ReportPanel
                      key={trail.version("report")}
                      study={study}
                      initialPlace={startingReport?.kind === "report" ? startingReport.place : undefined}
                      closeWindowRef={closeReportWindow}
                      active={reportOpen}
                      findingVersion={findingVersion}
                      savedEvent={JSON.stringify([
                        workVersion,
                        currentTask?.id,
                        reportSaved?.id,
                      ])}
                      reportId={requestedEdition.id}
                      request={requestedEdition}
                      onLeave={leaveReport}
                      onEdit={() => setResearchActionVersion(value => value + 1)}
                      keepReading
                      onOriginal={openReportOriginal}
                      checking={!!citation || !!evidence?.reportId || !!commonSample || !!upload || history.isOpen}
                      onEscape={() => {
                        if (citation) citation.close();
                        else if (focused) {
                          setFocused(false);
                          document.getElementById("workspace-focus")?.focus();
                        }
                      }}
                      work={currentReportWork(
                        study.server.id,
                        assistance.tasks,
                        reportTaskId,
                      )}
                      onGenerate={() =>
                        assistance.send(reportRequest(), {
                          requested_output: "report",
                          references: [],
                        })
                      }
                      onReportChange={setDisplayedReport}
                    />
                  </section>
                )}
                {activeTab === "overview" &&
                  (currentDelivery ||
                  latestTarget ||
                  overviewContent ||
                  (catalog.error && !history.isOpen) ? (
                    <ResearchOverview
                      literature={study.server.literature}
                      workPages={graphNavigation ? tabNavigation : undefined}
                      toolbarHome={focused ? graphToolbar : null}
                      changes={progress.changes}
                      key={graph.key}
                      reader={graph.reader}
                      inquiryFocus={graph.focus}
                      runs={codeRuns.runs}
                      onEdit={setEditingInquiry}
                      research={study.server.id}
                      version={pathVersion}
                      analyses={analyses}
                      onDirectoryChange={setInDirectory}
                      materialHighlights={relations?.highlights}
                      locateMaterial={relations && (desk.located ?? desk.locatedTable)}
                      onNavigate={desk.clearLocation}
                      onInspect={setInspected}
                      drafts={
                        draftCount
                          ? {
                              count: draftCount,
                              content: (
                                <section
                                  aria-label="材料加工草稿"
                                  className="directory-list"
                                >
                                  {draftPages.map((page) => (
                                    <div className="processing-draft-row" key={page.id}>
                                      <button
                                        type="button"
                                        className="directory-row"
                                        data-evidence={page.id}
                                        disabled={processing.removing(page.id)}
                                        onClick={() => {
                                          pauseFollowing();
                                          leaveReader("returnable");
                                          viewEditor(page);
                                        }}
                                      >
                                        <span>
                                          <strong>{editLabel(page)}</strong>
                                          {editLabel(page) !== page.title && (
                                            <small>{page.material_ids.map(id =>
                                              page.draft?.input_materials?.find(m=>m.id===id)?.name ??
                                              study.server.materials.find(m=>m.id===id)?.name,
                                            ).filter(Boolean).join("、")}</small>
                                          )}
                                        </span>
                                        <Icon name="arrow-right" size={17} />
                                      </button>
                                      <button className="text-button" type="button"
                                        aria-label={"放弃草稿 " + editLabel(page)}
                                        disabled={processing.removing(page.id)}
                                        onClick={() => setDiscardPage(page)}>{processing.removing(page.id) ? "确认中" : "放弃"}</button>
                                    </div>
                                  ))}
                                  {pendingTrial && (
                                      <button
                                        type="button"
                                        className="directory-row"
                                        onClick={resumeExistingDraft}
                                      >
                                        保存原输入并继续已有加工{" "}
                                        <Icon name="arrow-right" size={17} />
                                      </button>
                                    )}
                                  {savedTrial && (
                                    <button
                                      type="button"
                                      className="directory-row"
                                      onClick={saveRemainingDraftMaterials}
                                    >
                                      保存原草稿中的全部材料{" "}
                                      <Icon name="folder" size={17} />
                                    </button>
                                  )}
                                </section>
                              ),
                            }
                          : undefined
                      }
                      onJudgmentSaved={() =>
                        setResearchActionVersion((v) => v + 1)
                      }
                      question={
                        study.server.question?.trim() || study.server.title
                      }
                      catalog={catalog.value}
                      delivery={delivery}
                      onDelivery={deliveredReply ? () => openDiscussion(deliveredReply.task_id) : undefined}
                      error={history.isOpen ? "" : catalog.error}
                      retry={catalog.retry}
                      onHistory={(place) => {
                        pauseFollowing();
                        setReviewingOverview(true);
                        setReturnReader(undefined);
                        history.openAt(place);
                      }}
                      onEvidence={openPathNode}
                      onOpen={(target) =>
                        openWorkspaceDestination(
                          pathDestination(target),
                          "returnable",
                        )
                      }
                      onResume={
                        latestTarget
                          ? () => openProgressTarget(latestTarget)
                          : undefined
                      }
                      onDiscussion={
                        latestTurn && latestTurn.id !== deliveredReply?.task_id
                          ? () =>
                              openPathTarget({
                                kind: "task",
                                id: latestTurn.id,
                              })
                          : undefined
                      }
                    />
                  ) : (
                    <section
                      className="workspace-start"
                      data-preserve-following
                    >
                      <div className="workbench-frontispiece">
                        <div className="frontispiece-copy">
                          {study.server.question?.trim() && (
                            <span className="frontispiece-label">研究问题</span>
                          )}
                          {study.server.question?.trim() ? (
                            <h1>{study.server.question}</h1>
                          ) : (
                            <button
                              className="frontispiece-prompt"
                              onClick={() => {
                                setNewDiscussion(false);
                                setAssistantOpen(true);
                                requestAnimationFrame(() =>
                                  document
                                    .querySelector<HTMLTextAreaElement>(
                                      "#workspace-assistant textarea",
                                    )
                                    ?.focus(),
                                );
                              }}
                            >
                              你想研究什么语言现象？
                            </button>
                          )}
                          {inquiry && (
                            <button
                              className="text-button"
                              onClick={() => setEditingInquiry("question")}
                            >
                              <Icon name="edit" size={15} />
                              整理问题与概念
                            </button>
                          )}
                          {context.inspector_collapsed &&
                            latestTurn?.status === "succeeded" && (
                              <button
                                className="text-button"
                                onClick={() =>
                                  openPathTarget({
                                    kind: "task",
                                    id: latestTurn.id,
                                  })
                                }
                              >
                                阅读助手回复 <Icon name="arrow-right" />
                              </button>
                            )}
                        </div>
                        <div className="frontispiece-plate" aria-hidden="true">
                          <img
                            src={fieldJournal}
                            alt=""
                            className="frontispiece-notebook"
                          />
                        </div>
                      </div>
                    </section>
                  ))}
                {activeTab.startsWith("coverage:") &&
                  coverageTask?.result?.sample_coverage && (
                    <section
                      className="workspace-page"
                      role="tabpanel"
                      id={"workspace-panel-" + activeTab}
                      aria-labelledby={"workspace-tab-" + activeTab}
                    >
                      <JointCoverageFigure
                        figure={coverageTask.result.sample_coverage}
                        onOpen={openExploration}
                      />
                    </section>
                  )}
                {explorationPages.map((page) => (
                  <section
                    key={page.id}
                    className="workspace-page object-exploration-page"
                    role="tabpanel"
                    id={`workspace-panel-${page.id}`}
                    aria-labelledby={`workspace-tab-${page.id}`}
                    hidden={activeTab !== page.id}
                  >
                    <ReaderPlaceProvider value={trail.cursors(page.id)}>
                    <ExplorationWorkspace
                      key={trail.version(page.id)}
                      onReusePairing={(ref,here)=>void reuseTable(ref,here)}
                      readings={readings.values}
                      study={study}
                      cards={data.manifest.cards}
                      reference={page.reference}
                      active={activeTab === page.id && !reader && !card}
                      onChange={(reference) =>
                        updateExploration(page.id, reference)
                      }
                      onProcessing={() =>
                        openProcessing(
                          page.reference.query.variables,
                          "transform",
                          page.reference.query.input_materials
                            ? {
                                input_materials:
                                  page.reference.query.input_materials,
                              }
                            : undefined,
                          undefined,
                          page.id,
                        )
                      }
                      onScope={() =>
                        openProcessing(
                          page.reference.query.variables,
                          "scope",
                          page.reference.query.input_materials
                            ? {
                                input_materials:
                                  page.reference.query.input_materials,
                              }
                            : undefined,
                          undefined,
                          page.id,
                        )
                      }
                      openMaterials={() => setMaterialsOpen(true)}
                    />
                    </ReaderPlaceProvider>
                  </section>
                ))}
                {processingPages.filter(page => openedEditors.includes(page.id)).map((page) => (
                  <section
                    key={processing.editorKey(page.id)}
                    className="workspace-page material-processing-page"
                    role="tabpanel"
                    id={`workspace-panel-${page.id}`}
                    aria-labelledby={`workspace-tab-${page.id}`}
                    hidden={activeTab !== page.id}
                  >
                    <header className="processing-page-toolbar">
                      <button
                        className="text-button"
                        onClick={() =>
                          returnFromProcessing(page.source_exploration_id)
                        }
                      >
                        <Icon name="arrow-left" />
                        {explorationPages.some(
                          (item) => item.id === page.source_exploration_id,
                        )
                          ? "返回观察"
                          : "返回工作区"}
                      </button>
                      <div
                        className="view-segment"
                        role="group"
                        aria-label="加工与范围"
                      >
                        <button
                          aria-pressed={page.mode !== "scope"}
                          disabled={processing.removing(page.id)}
                          onClick={() =>
                            changeProcessingMode(page.id, "transform")
                          }
                        >
                          加工
                        </button>
                        <button
                          aria-pressed={page.mode === "scope"}
                          disabled={processing.removing(page.id)}
                          onClick={() => changeProcessingMode(page.id, "scope")}
                        >
                          范围
                        </button>
                      </div>
                      {unfinished(page) && <span className="editor-save-status" role="status">
                        {processing.state(page.id)}
                      </span>}
                    </header>
                    {processing.removing(page.id) ? (
                      <p role="status">放弃草稿的结果尚未确认。确认前暂停编辑，原材料仍可查看。</p>
                    ) : page.material_ids.every((id) =>
                      study.server.materials.some((m) => m.id === id),
                    ) ? (
                      <MaterialProcessingWorkspace
                        study={study}
                        materials={page.material_ids.map(
                          (id) =>
                            study.server.materials.find((m) => m.id === id)!,
                        )}
                        mode={page.mode}
                        draft={page.draft}
                        active={activeTab === page.id}
                        onDraftChange={processing.writer(page.id)}
                        onDiscussionReference={showReference(page.id)}
                        onOpenMaterials={(ids) => {
                          if (
                            latestContext.current.center === "processing" &&
                            latestContext.current.active_processing_id ===
                              page.id &&
                            latestContext.current.open_processing_ids?.includes(page.id)
                          )
                            openMaterialsExploration(ids);
                        }}
                      />
                    ) : (
                      <p role="alert">
                        这次加工的原输入材料已不可取用，请从全部材料重新选择。
                      </p>
                    )}
                  </section>
                ))}
                {candidateVisited && (
                  <section
                    className="workspace-page candidate-page"
                    role="tabpanel"
                    id="workspace-panel-candidates"
                    aria-labelledby="workspace-tab-candidates"
                    hidden={activeTab !== "candidates"}
                  >
                    <Candidates
                      readings={readings.values}
                      openCard={setCard}
                      requestedGroup={requestedCandidateGroup}
                      onDiscussionReference={setCandidateReference}
                      study={study}
                      task={candidateTask}
                      tasks={assistance.tasks}
                      cards={data.manifest.cards}
                      openSource={openSource}
                      closeSource={closeSourceReading}
                      assess={(measurement, concept) => {
                        return assistance.send(
                          `Assess ${measurement.id} as a measurement of ${concept} for the research question: ${study.draft.question}. Read the source definition and relevant literature. Explain correspondence, limitations and unresolved issues with located sources. Do not inspect samples or change research choices.`,
                          {
                            references: [
                              { kind: "variable", measurement, concept },
                            ],
                          },
                        );
                      }}
                      save={async (measurements) => {
                        const added = measurements.filter(
                          value => !sourceMaterialState(study.server, value, readings.values)
                        );
                        if (added.length) {
                          await study.flush();
                          const saved = await workspaceApi.add(
                            study.server.id,
                            added,
                          );
                          await study.refresh();
                          setShelfFocus(
                            bagMaterials(saved)
                              .filter((m) =>
                                added.some(
                                  (ref) =>
                                    ref.id === m.measurement.id &&
                                    ref.sha256 === m.measurement.sha256,
                                ),
                              )
                              .map((m) => m.id),
                          );
                          desk.full("variables");
                        }
                      }}
                      retry={async (description, supplement) => {
                        const task = await assistance.send(
                          supplement
                            ? `请在已有候选发现的基础上补充寻找。补充方向：${description}`
                            : `请找适合当前研究的候选变量。寻找方向：${description}`,
                          supplement
                            ? { parentTaskId: candidateTask?.id }
                            : undefined,
                        );
                        if (task)
                          study.updateContext({
                            candidates: {
                              group_id: "",
                              page: 0,
                              reading_scroll: 0,
                              detail: false,
                              ...context.candidates,
                              task_id: task.id,
                              selected: context.candidates?.selected ?? [],
                              query: "",
                              scroll: 0,
                            },
                          });
                      }}
                    />
                  </section>
                )}
                {independent && (
                  <section
                    className="workspace-page independent-page"
                    role="tabpanel"
                    id="workspace-panel-reading"
                    hidden={activeTab !== "reading"}
                    aria-labelledby="workspace-tab-reading"
                  >
                    <ReaderPlaceProvider value={trail.cursors("reading")}>
                    <StandaloneReading
                      key={trail.version("reading")}
                      study={study}
                      toolbarHome={pageTools}
                      position={independent.position}
                      requested={independent.requested}
                      onOpen={(run_id, artifact_name = null) => {
                        if (activeTab !== "reading" || savedStandalone?.kind !== "code" ||
                            savedStandalone.run_id !== run_id) return;
                        if (savedStandalone.artifact_name) trail.begin();
                        setIndependent({
                          position: { kind: "code", run_id, artifact_name, scroll: 0 },
                          requested: false,
                        });
                      }}
                      onSelectReading={(position) => {
                        if (activeTab !== "reading" || savedStandalone?.kind !== "code" ||
                            savedStandalone.run_id !== position.run_id ||
                            savedStandalone.artifact_name !== position.artifact_name) return;
                        setIndependent({ position: { ...position, scroll: 0 }, requested: false });
                      }}
                      savedPage={startingIndependent}
                      interpretationTargets={interpretationTargets}
                      findingVersion={findingVersion}
                      active={activeTab === "reading"}
                      onReference={showReference("reading")}
                      code={codeRuns}
                      visualizations={visualizations}
                      visualizationError={visualizationError}
                      onDiscussion={openDiscussion}
                    />
                    </ReaderPlaceProvider>
                  </section>
                )}
                {openAnalyses.map((analysis) => {
                  const active = activeTab === analysis.id;
                  const scopedStudy = studyForAnalysis(analysis, active);
                  const reading = scopedStudy.context;
                  return (
                    <ReaderPlaceProvider key={analysis.id} value={trail.cursors(analysis.id)}>
                    <AnalysisWorkspace
                      key={trail.version(analysis.id)}
                      analysis={analysis}
                      readingTitle={titles.get(analysis.id)}
                      tableActions={tableActions}
                      purposes={inquiry && <AnalysisPurposes overview={inquiry} analysisId={analysis.id}
                        onQuestion={id => openResearchGraph(id, analysis.id)}
                        visit={target => openWorkspaceDestination(pathDestination(target), "returnable")} />}
                      study={scopedStudy}
                      active={active}
                      onReference={showReference(analysis.id)}
                      requestedPosition={active ? requestedPosition : undefined}
                      onOpenCode={openCode}
                      onOpenChoices={() => setChoicesOpen(true)}
                      results={{
                        ...codeRuns,
                        toolbarHome: pageTools,
                        interpretationTargets,
                        visualizations,
                        visualizationError,
                        research: study.server.id,
                        version: findingVersion,
                        domainPosition:
                          active && requestedPosition?.kind === "visualization"
                            ? requestedPosition
                            : reading.continuity?.reading?.kind ===
                                "visualization"
                              ? reading.continuity.reading
                              : undefined,
                        onOpenFigures: () => {
                          if (active) setRequestedPosition(undefined);
                          scopedStudy.updateContext({ continuity: null });
                        },
                        onSaved: () => study.refresh(),
                        measurementVersion: study.server.updated_at,
                        reading: reading.code_reading,
                        expectedDigest: savedDigest(savedPage(analysis.id), reading.code_reading),
                        onSelectReading: ({kind: _kind, ...position}) => {
                          const current = reading.code_reading;
                          if (active && current?.run_id === position.run_id &&
                              current.artifact_name === position.artifact_name) {
                            scopedStudy.updateContext({code_reading: position});
                          }
                        },
                        onOpen: (run_id, artifact_name = null) => {
                          if (active) {
                            trail.begin();
                            setRequestedPosition(undefined);
                          }
                          scopedStudy.updateContext({code_reading:{run_id,artifact_name}, analysis_scroll:0, continuity:null});
                        },
                        onDiscussion: openDiscussion,
                      }}
                    />
                    </ReaderPlaceProvider>
                  );
                })}
              </ReadingStage>
            </main>
            <MaterialDesk
              evidence={deskSource && { source: deskSource, inspect: target => setEvidence({target}) }}
              relations={relations} onLocate={locateMaterial} inputs={materialInput} tableActions={tableActions} research={study.server.id} desk={desk} questions={questions} active={activeQuestion}
              registered={registered} available={available} readings={readings} focused={focused}
              onEdit={setEditingInquiry} onOpen={id => openResearchGraph(id)}
              currentExploration={activeExploration?.id === activeTab ? activeExploration.reference : undefined}
              onAdd={material => {
                try {
                  addToExploration([material]);
                } catch (e) {
                  setCommandError((e as Error).message);
                }
              }}
              onRead={material => {
                const card = variableCards.find(c => c.id === material.measurement.id && c.sha256 === material.measurement.sha256);
                if (card) setCard(card, material.id, material.adoption?.digest);
                else setCommandError("这份材料的测量定义暂时无法打开。");
              }}
              onExplore={materials => {
                const ref = materialExploration(materials.map(m => m.id));
                openExploration({...ref, query:{...ref.query,input_materials:materials}},false);
              }}
              onSearch={() => openResource("variables")}>
              <VariableBag
                tableActions={tableActions}
                entry={desk.entry}
                visible={desk.mode === "full"}
                readings={readings.values}
                onLocate={locateMaterial}
                onAddToExploration={tableHere ? addToExploration : undefined}
                onExplore={openMaterialsExploration}
                onProcess={(ids) => {
                  setMaterialsOpen(false);
                  openProcessing(ids);
                }}
                embedded
                study={study}
                focusMaterials={shelfFocus}
                cards={variableCards}
                openCard={(card, id) => setCard(card, id, registered.find(m => m.id === id)?.adoption?.digest)}
                discover={() => {
                  pauseFollowing();
                  setMaterialsOpen(false);
                  openCandidates();
                }}
                openSource={(source) => {
                  setSourceFromShelf(true);
                  setMaterialsOpen(false);
                  openSource(source);
                }}
              />
            </MaterialDesk>
            </div>
            {quick && <SelectionQuestion trigger={questionTrigger.current}
              mount={setQuestionHost} close={closeQuestion} expand={toggleQuestion} />}
            <WorkspacePanel
              id="workspace-assistant"
              title="研究助手"
              icon="chat"
              side="right"
              open={assistantOpen || asking === "full"}
              questionMode={asking === "full" ? "full" : undefined}
              onToggleQuestion={toggleQuestion}
              launcherId="workspace-assistant-toggle"
              onDetach={detachAssistant}
              bottom
              draft={prompt}
              reveal={attachmentRequest ?? requestedTask}
              placement={layout.assistant}
              onPlacementChange={placeAssistant}
              fullPage={layout.narrow && !quick}
              expanded={layout.assistant === "floating" && assistantExpanded}
              floatingHeaderActions={
                <button
                  type="button"
                  aria-label={assistantExpanded ? "缩小阅读" : "放大阅读"}
                  title={assistantExpanded ? "缩小阅读" : "放大阅读"}
                  onClick={() => setAssistantExpanded((value) => !value)}
                >
                  <Icon
                    name={assistantExpanded ? "contract" : "expand"}
                    size={16}
                  />
                </button>
              }
              onDock={() => setAssistantExpanded(false)}
              onOpenChange={setAssistantOpen}
            >
              <AssistantHome reference={comparison.visibleReference === undefined ? currentReference : comparison.visibleReference} />
            </WorkspacePanel>
          </div>
          {evidence?.target.kind === "script_revision" ? (
            <ScriptRevisionReader
              key={JSON.stringify(evidence.target)}
              research={study.server.id}
              id={evidence.target.id}
              fromRevision={evidence.target.from_revision}
              close={() => setEvidence(undefined)}
            />
          ) : evidence?.target.kind === "personal_note" ? (
            <PersonalNoteReader
              key={evidence.target.id}
              research={study.server.id}
              id={evidence.target.id}
              close={() => setEvidence(undefined)}
              select={target => setEvidence({target})}
            />
          ) : evidence && (
            <EvidenceReader
              key={JSON.stringify(evidence.target)}
              research={study.server.id}
              target={evidence.target}
              close={() => setEvidence(undefined)}
              returnToReport={
                evidence.reportId
                  ? () => {
                      setEvidence(undefined);
                      openReport(evidence.reportId);
                    }
                  : undefined
              }
            />
          )}
          {commonSample && (
            <ReaderPlaceProvider value={trail.cursors(activeTab)}>
            <CommonSampleDialog
              key={JSON.stringify([study.server.id, commonSample])}
              research={study.server.id}
              sampleRef={commonSample.id}
              startWithFormation={commonSample.formation}
              startWithPairing={commonSample.formation}
              onReusePairing={ref=>void reuseTable(ref,false)}
              focus={commonSample.sample_reading}
              scenarioRef={commonSample.scenario_ref}
              designRef={commonSample.design_ref}
              close={() => setCommonSample(undefined)}
            />
            </ReaderPlaceProvider>
          )}
          {card && (
            <Modal
              title={context.card_adoption_digest ? card.name : viewedMaterial?.name ?? card.name}
              className="measurement-definition-window"
              discussionReference={
                reader ? passage : comparisonReading?.kind === "transform" &&
                comparisonReading.variable_id === card.id
                  ? comparisonReading
                  : cardReference
              }
              layout="reading"
              close={() => setCard(undefined)}
            >
              <div className="object-reading">
                {product && !viewedMaterial && (
                  <header className="object-reading-header">
                    <ResearchElement
                      researchId={study.server.id}
                      reference={cardReference!}
                      label={card.name}
                      detail={card.id}
                    />
                  </header>
                )}
                {product && product.method.kind !== "code" && (
                  <button className="text-button" type="button" onClick={() => run(adjustProduct)}>
                    调整加工
                  </button>
                )}
                {product && !context.card_material_id && cardAction}
                {product && !context.card_material_id ? (
                  <TransformProvenance
                    product={product}
                    inputNames={product.input_variable_ids.map(
                      (id) => findVariable(id)?.name ?? id,
                    )}
                    research={study.server.id}
                  />
                ) : (
                  <Card
                    key={cardPositionKey}
                    materialAction={cardAction}
                    exploreSaved={saved => {
                      const page = materialExploration([saved.id]);
                      openExploration({ ...page, query: { ...page.query, input_materials: [saved] } });
                    }}
                    reference={card}
                    materialReading={
                      context.card_material_id
                        ? {
                            research: study.server.id,
                            id: context.card_material_id,
                            digest: context.card_adoption_digest,
                            revision: JSON.stringify([
                              viewedMaterial,
                              study.server.measurement_readings?.[
                                context.card_material_id
                              ],
                            ]),
                          }
                        : undefined
                    }
                    comparisonContent={
                      product && product.method.kind !== "code"
                        ? (active) => (
                            <SavedTransformComparison
                              research={study.server.id}
                              variableId={product.measurement.id}
                              onReferenceChange={setComparisonReading}
                              active={active}
                            />
                          )
                        : undefined
                    }
                    sourceContent={
                      product ? (
                        <TransformProvenance
                          showDefinition={false}
                          inputNames={product.input_materials.map(
                            (item) => item.name,
                          )}
                          product={product}
                          research={study.server.id}
                        />
                      ) : undefined
                    }
                    heading={
                      <ResearchElement
                        researchId={study.server.id}
                        reference={cardReference!}
                        label={
                          product
                            ? operationLabel[product.method.kind]
                            : `${databaseName(card.database)} ${card.id.split(":").pop()}`
                        }
                        detail={!context.card_adoption_digest && viewedMaterial && viewedMaterial.name !== card.name ? card.name : undefined}
                      />
                    }
                    position={cardPositions.current[cardPositionKey] ?? 0}
                    savePosition={(position) => {
                      cardPositions.current[cardPositionKey] = position;
                    }}
                    openSource={openSource}
                    sourcePreview={reader}
                    closeSource={closeSourceReading}
                  />
                )}
              </div>
            </Modal>
          )}
          {reader && !card && (
            <Modal
              title="来源阅读"
              layout="reading"
              close={closeSourceReading}
              discussionReference={passage}
            >
              {reader}
            </Modal>
          )}
          <div className="study-notices">
          {context.card &&
            !variableCards.some(
              (value) =>
                value.id === context.card?.id &&
                value.sha256 === context.card.sha256,
            ) && (
              <div className="save-warning">
                保存的来源卡片版本不可用
                <button onClick={() => setCard(undefined)}>关闭来源焦点</button>
              </div>
            )}
          {commandError && (
            <div className="save-warning" role="alert">
              {commandError}
              <button onClick={() => setCommandError("")}>关闭</button>
            </div>
          )}
          {discardPage && (
            <Modal title="放弃这份草稿？" close={() => setDiscardPage(undefined)}>
              <p>将移除「{editLabel(discardPage)}」的未完成编辑。已保存的材料和计算结果仍可查看。</p>
              <button type="button" onClick={() => setDiscardPage(undefined)}>保留草稿</button>
              <button type="button" onClick={() => run(async () => {
                setDiscardPage(undefined);
                await processing.discard(discardPage);
              })}>放弃草稿</button>
            </Modal>
          )}
          {processing.conflicts.map(item => (
            <div className="save-warning" role="status" key={item.current}>
              {item.message}
              {[item.current, item.original].map((id, index) => {
                const page = id && processing.find(id);
                return page && <button key={id} onClick={() => viewEditor(page)}>
                  {index ? "另一版" : "查看"}「{editLabel(page)}」
                </button>;
              })}
              <button onClick={() => processing.dismiss(item)}>知道了</button>
            </div>
          ))}
          {processing.failures.map(({page,error}) => (
            <div className="save-warning" role="alert" key={page.id}>
              「{editLabel(page)}」{processing.removing(page.id) ? "尚未放弃" : "尚未保存"}。{error?.message}
              <button onClick={() => run(() => processing.flush())}>重试</button>
            </div>
          ))}
          {study.error && study.errorKind === "view" && (
            <div className="save-warning" role="status">
              {study.error.status === 409
                ? "浏览位置有冲突。当前图形与选择已保留，确认后将更新保存的位置。"
                : "浏览位置暂未保存，当前图形与选择已保留。"}
              {study.error.status === 409 ? (
                <button onClick={() => run(() => study.resolveView())}>
                  使用当前浏览位置
                </button>
              ) : (
                <button onClick={() => run(() => study.flush())}>重试</button>
              )}
            </div>
          )}
          {study.error && study.errorKind === "continuity" && study.error.status !== 409 && (
            <div className="save-warning" role="alert">
              阅读位置暂未保存。{study.error.message}
              <button disabled={study.commandBusy} onClick={() => run(() => study.flush())}>重试保存阅读位置</button>
            </div>
          )}
          {study.error && study.errorKind === "edit" && (
            <div className="save-warning" role="alert">
              {study.error.status === 409
                ? "服务器已有更新；当前编辑已保留"
                : study.error.message}
              {study.error.status !== 409 && (
                <button onClick={() => run(() => study.flush())}>
                  重试保存
                </button>
              )}
              {study.error.status === 409 && (
                <>
                  <button
                    onClick={() =>
                      run(async () => {
                        const value = await request<Research>(
                          `/researches/${study.server.id}`,
                        );
                        setRemote(value);
                      })
                    }
                  >
                    查看服务器版本
                  </button>
                  <button onClick={() => run(() => study.resolve(true))}>
                    使用当前编辑重新提交
                  </button>
                </>
              )}
            </div>
          )}
          </div>
          {remote && (
            <Modal
              title="服务器版本"
              close={() => setRemote(undefined)}
              layout="reading"
              footer={
                <button
                  onClick={() =>
                    run(async () => {
                      await study.resolve(false);
                      setRemote(undefined);
                    })
                  }
                >
                  放弃本地编辑，载入服务器版本
                </button>
              }
            >
              <div className="research-editor">
                <h3>
                  {remote.title} · v{remote.version}
                </h3>
                <p>{remote.question}</p>
              </div>
            </Modal>
          )}
        </div>
      </ModalAssistantProvider>
      </AttachmentTarget.Provider>
      </ReplyReading.Provider>
      </ArtifactRuns.Provider>
      </ReaderChanges.Provider>
    </VisitOriginal.Provider>
    </ParallelSampleContext.Provider>
    </ChartOverlapProvider>
    </MemberListManager>
    </QuestionLinks.Provider>
  );
}
