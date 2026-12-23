import { followingKey, useBrowserDrafts } from "../shared/browserDrafts";
import { readComposer } from "../features/assistant/composerDraft";
import { interruptedAnswer, pairedReadings } from "../features/assistant/pairedReadings";
import type { ReadingCaption, ShowReference } from "../shared/ResearchElement";
import { useAssistantExpansion } from "../features/assistant/useAssistantExpansion";
import { SelectionQuestion } from "../features/assistant/SelectionQuestion";
import fieldJournal from "../assets/field-journal.svg";
import { WorkPageTabs, type WorkPage } from "./WorkPageTabs";
import { WorkspaceNavigation } from "./WorkspaceNavigation";
import { LayoutMenu } from "./LayoutMenu";
import { AssistantWindowBar, useAssistantWindow } from "./AssistantWindow";
import { useWorkbenchLayout } from "./useWorkbenchLayout";
import { ReadingStage, readingPin, useParallelReading, type ReadingPin } from "./ParallelReading";
import { analysisPageTitles } from "./workPageTitles";
import { useHistoryCatalog } from "../features/research-history/useHistoryCatalog";
import { bagMaterials, databaseName, measurementExcluded } from "../shared/materials";
import { Icon } from "../shared/Icon";
import { useAnalysisSessions } from "./useAnalysisSessions";
import { AnalysisWorkspace } from "./AnalysisWorkspace";
import { graphOverview, ResearchOverview } from "./ResearchOverview";
import { ResearchHistoryWindow } from "../features/research-history/ResearchHistoryWindow";
import { GraphProgress } from "../features/research-history/GraphProgress";
import {
  useGraphChanges,
  type GraphChange,
} from "../features/research-history/graphChanges";
import { useResearchGraph } from "../features/research-history/useResearchGraph";
import { InquiryEditor } from "../features/research-history/InquiryEditor";
import { useHistoryWindow } from "../features/research-history/useHistoryWindow";
import {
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
  explorationIdentity,
  explorationNumber,
  materialExploration,
  numberedExplorations,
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
import { processingReference, resumeMaterialIds } from "./processingPages";
import { useCodeRuns } from "../features/code/useCodeRuns";
import type { ProgressReport } from "../shared/api/report";
import { ReadingChanges } from "../features/report/ReadingChanges";
import { reportCaption } from "../features/report/reportEdition";
import {
  researchReferenceKey,
  ResearchElement,
  RESEARCH_ATTACHMENT_EVENT,
  askAboutSelection,
  requestResearchAttachment,
  allowResearchAttachmentDrop,
  dropResearchAttachment,
  type ResearchAttachment,
  AttachmentTarget, type ComposerTarget,
} from "../shared/ResearchElement";
import {
  workspaceApi,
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
import { JointCoverageFigure } from "../features/samples/JointCoverageFigure";

export function Workspace({
  data,
  study,
  choose,
  logout,
  username,
  webSearchAvailable,
  initialOriginal,
  initialUpload,
}: {
  data: WorkspaceData;
  study: Study;
  choose: (unsentMessage: boolean) => void;
  logout: () => void;
  username: string;
  webSearchAvailable?: boolean;
  initialOriginal?: FindingOriginal;
  initialUpload?: string;
}) {
  const {book} = useBrowserDrafts();
  const restored = React.useMemo(() => readComposer(book,study.server.id),[book,study.server.id]);
  const [coverageId, setCoverageId] = useState<string>();
  const [openCoverageIds, setOpenCoverageIds] = useState<string[]>([]);
  const draftPausedFollow = useRef(false);
  const [standalone, setStandalone] = useState<ReadingPosition>();
  const [savedStandalone, setSavedStandalone] = useState<ReadingPosition>();
  useEffect(() => {
    if (standalone) setSavedStandalone(standalone);
  }, [standalone]);
  const [candidatePageOpen, setCandidatePageOpen] = useState(
    study.context.center === "candidates",
  );
  const [candidateVisited, setCandidateVisited] = useState(
    study.context.center === "candidates",
  );
  const [requestedCandidateGroup, setRequestedCandidateGroup] = useState<{
    id: string;
  }>();
  const followPreference = followingKey(book?.owner, study.server.id);
  const [reviewingOverview, setReviewingOverview] = useState(false);
  const [following, setFollowing] = useState(
    () => {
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
        ".workspace-follow, .research-work-status, .research-page-tabs, [data-preserve-following]",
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
  const [commonSample, setCommonSample] =
    useState<Extract<WorkspaceDestination, { kind: "common_sample" }>>();
  const [evidence, setEvidence] = useState<{
    target: Extract<WorkspaceDestination, { kind: "evidence" }>["target"];
    reportId?: string;
  }>();
  // Reading a report is local to this desk. Keep the underlying work page
  // intact, including a partially edited transformation or selected rows.
  const [reopen] = useState(() => initialOriginal || initialUpload ? null : study.context.reading_place);
  const [reportTab, setReportTab] = useState<"active" | "background" | "closed" | undefined>(
    reopen?.report ? "active" : undefined,
  );
  const reportOpen = reportTab === "active";
  const closeReportWindow = useRef<() => void>(null);
  const [inspection, setInspection] = useState<{
    reportId: string;
    pin: ReadingPin;
    target: FindingOriginal;
  }>();
  const leaveReport = () => {
    if (reportOpen && study.context.reading_place?.report)
      study.updateContext({ reading_place: { report: null } });
    setReportTab(tab => tab === "active" ? "background" : tab);
    setInspection(undefined);
  };
  const [requestedEdition, setRequestedEdition] = useState<{manual: boolean; id?: string}>(
    { manual: false, id: reopen?.report?.report_id },
  );
  const [reportReturn, setReportReturn] = useState<{
    id: string;
    title: string;
  }>();
  const openReport = (id?: string, manual = true) => {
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
    setInspection(previous => previous?.reportId === displayedReport?.id ? previous : undefined);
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
  const [commandError, setCommandError] = useState("");
  const context = study.context;
  const latestContext = useRef(context);
  latestContext.current = context;
  const explorationPages = context.explorations ?? [];
  const activeExploration = explorationPages.find(
    (page) => page.id === context.active_exploration_id,
  );
  const processingPages = context.processing_pages ?? [];
  const activeProcessing = processingPages.find(
    (page) => page.open && page.id === context.active_processing_id,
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
        : standalone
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
  const {
    focused,
    setFocused,
    materialsOpen,
    setMaterialsOpen,
    assistantOpen,
  } = layout;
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
    layout.show("assistant", open);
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
    layout.place("assistant", position);
    if (position !== "floating") setAssistantExpanded(false);
    showLocalAssistant(true);
  };
  const priorShelf = useRef({
    research: study.server.id,
    ids: study.server.bag,
  });
  useEffect(() => {
    const prior = priorShelf.current;
    priorShelf.current = { research: study.server.id, ids: study.server.bag };
    if (prior.research !== study.server.id) {
      setShelfFocus(undefined);
      return;
    }
    const added = study.server.bag.filter((id) => !prior.ids.includes(id));
    if (following && added.length) {
      setShelfFocus(added);
      setMaterialsOpen(true);
    }
  }, [study.server.id, study.server.bag, following]);
  const { openAnalyses, visibleAnalyses, readingForOpen, studyForAnalysis } =
    useAnalysisSessions(study, currentAnalysis, activeTab);
  // Keep visited readers mounted so opening another page preserves its reading position.
  const run = (fn: () => Promise<unknown>) => {
    setCommandError("");
    void fn().catch((e) => setCommandError(e.message));
  };
  const navigateDisplay = (patch: Partial<ViewState>) => {
    leaveReport();
    if (layout.narrow) {
      layout.show("assistant", false);
      setAsking(undefined);
    }
    setCoverageId(undefined);
    setStandalone(undefined);
    if (centralStage.current) centralStage.current.scrollTop = 0;
    study.updateContext({ card: null, card_material_id: null, ...patch });
  };
  const openAnalysis = (
    analysis: ResearchAnalysis,
    patch: Partial<ViewState> = {},
  ) => {
    const saved = readingForOpen(analysis);
    navigateDisplay({
      ...saved,
      center: "analysis",
      active_analysis_id: analysis.id,
      open_analysis_ids: [
        ...new Set([...(study.context.open_analysis_ids ?? []), analysis.id]),
      ],
      ...patch,
    });
    setStandalone(undefined);
    setRequestedPosition(undefined);
  };
  const openExploration = (
    reference: ExplorationReference,
    restoreSelection = true,
  ) => {
    if (!reference.query.variables.length) return;
    pauseFollowing();
    const pages = numberedExplorations(
      latestContext.current.explorations ?? [],
    );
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
          title: `变量探索 ${Math.max(0, ...pages.map((item) => explorationNumber(item.title))) + 1}`,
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
    const pages = numberedExplorations(
      latestContext.current.explorations ?? [],
    );
    const current = pages.find((page) => page.id === id);
    if (
      !current ||
      JSON.stringify(current.reference) === JSON.stringify(reference)
    )
      return;
    study.updateContext({
      explorations: pages.map((page) =>
        page.id === id ? { ...page, reference } : page,
      ),
    });
  };
  const closeExploration = (id: string) => {
    const pages = numberedExplorations(
      latestContext.current.explorations ?? [],
    );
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
    const pages = latestContext.current.processing_pages ?? [];
    const savedMaterials = study.snapshot().materials;
    const inputs =
      seed?.input_materials ??
      ids.flatMap((id) => {
        const material = savedMaterials.find((item) => item.id === id);
        return material ? [material] : [];
      });
    const existing = pages.find(
      (page) =>
        JSON.stringify(page.material_ids) === JSON.stringify(ids) &&
        (page.draft?.input_materials == null ||
          JSON.stringify(page.draft?.input_materials) ===
            JSON.stringify(inputs)) &&
        (page.source_trial_id ?? null) === (sourceTrial ?? null),
    );
    const names = ids.map(
      (id) => inputs.find((item) => item.id === id)?.name ?? id,
    );
    const page = existing
      ? {
          ...existing,
          mode,
          open: true,
          source_exploration_id:
            sourceExploration ?? existing.source_exploration_id,
        }
      : {
          id: `processing:${operationId()}`,
          title: `加工 · ${names.join("、")}`,
          material_ids: ids,
          mode,
          draft: { ...seed, input_materials: inputs },
          open: true,
          source_trial_id: sourceTrial ?? null,
          source_exploration_id: sourceExploration ?? null,
        };
    navigateDisplay({
      center: "processing",
      active_processing_id: page.id,
      processing_pages: existing
        ? pages.map((item) => (item.id === page.id ? page : item))
        : [...pages, page],
    });
  };
  const updateProcessing = (id: string, draft: MaterialProcessingDraft) => {
    const pages = latestContext.current.processing_pages ?? [];
    const current = pages.find((page) => page.id === id);
    if (!current || JSON.stringify(current.draft) === JSON.stringify(draft))
      return;
    study.updateContext({
      processing_pages: pages.map((page) =>
        page.id === id ? { ...page, draft } : page,
      ),
    });
  };
  const changeProcessingMode = (id: string, mode: "transform" | "scope") =>
    study.updateContext({
      processing_pages: (latestContext.current.processing_pages ?? []).map(
        (page) => (page.id === id ? { ...page, mode } : page),
      ),
    });
  const closeProcessing = (id: string, fallback: string) => {
    const page = processingPages.find((item) => item.id === id);
    study.updateContext({
      processing_pages: (latestContext.current.processing_pages ?? []).map(
        (page) => (page.id === id ? { ...page, open: false } : page),
      ),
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
  const viewedMaterial = context.card_material_id
    ? study.server.materials.find(
        (item) => item.id === context.card_material_id,
      )
    : undefined;
  const cardAction = card && !bagMaterials(study.server).some(
    item => item.measurement.id === card.id && item.measurement.sha256 === card.sha256,
  ) && (measurementExcluded(study.server, card.id) ? (
    <small>已排除。可在材料架的「架外材料」中解除排除。</small>
  ) : (
    <button onClick={() => run(async () => {
      await study.flush();
      await workspaceApi.add(study.server.id, [{ id: card.id, sha256: card.sha256 }]);
      await study.refresh();
    })}>加入材料架</button>
  ));
  const [comparisonReading, setComparisonReading] =
    useState<ResearchObjectReference | null>(null);
  const cardReference: ResearchObjectReference | undefined = card
    ? context.card_material_id
      ? {
          kind: "material",
          material_id: context.card_material_id,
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
  const setCard = (value?: CardRef, materialId?: string) => {
    pauseFollowing();
    if (centralStage.current) centralStage.current.scrollTop = 0;
    study.updateContext({
      card: value ? { id: value.id, sha256: value.sha256 } : null,
      card_material_id: value ? (materialId ?? null) : null,
      ...(!value && context.center === "source" && context.card
        ? {
            center: context.reader_return ?? "overview",
            reader: null,
          }
        : {}),
    });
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
  );
  const [inDirectory, setInDirectory] = useState(false);
  const [editingInquiry, setEditingInquiry] = useState<string>();
  const [returnReader, setReturnReader] = useState<
    "graph" | "records" | "detail"
  >();
  const history = useHistoryWindow(study.server.id);
  const [graphOrigin, setGraphOrigin] = useState<
    "records" | { page: string; fromReader?: "records" | "detail" }
  >();
  const openRecords = () => {
    setGraphOrigin(undefined);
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
  const progress = useGraphChanges(study.server.id, inquiry, turnKey);
  const savedTrial = study.server.trial?.variables.length
    ? study.server.trial
    : undefined;
  const draftCount =
    processingPages.length +
    Number(
      !!savedTrial &&
        !processingPages.some((p) => p.source_trial_id === savedTrial.id),
    );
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
  const leaveReader = (exit: "returnable" | "close" | "keep") => {
    if (exit === "keep") return;
    setUpload(undefined);
    if (exit === "returnable") {
      if (history.isOpen)
        setReturnReader(history.activityMode ? "detail" : "records");
      else if (activeTab === "overview") {
        graph.leaveForEvidence();
        setReturnReader("graph");
      }
    }
    if (history.isOpen) history.close();
  };
  const openWorkspaceDestination = (
    destination: WorkspaceDestination,
    readerExit: "returnable" | "close" | "keep" = "close",
    fromReport?: string,
  ) => {
    if (destination.kind === "evidence") {
      setEvidence({ target: destination.target, reportId: fromReport });
      return;
    }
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
        if (analysis) openAnalysis(analysis, { analysis_section: "results" });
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
      case "material":
        openMaterialsExploration([id]);
        break;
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
  const openPathNode = (node: PathNode) => {
    const destination = nodeDestination(node);
    if (destination) openWorkspaceDestination(destination, "returnable");
  };
  const openFindingOriginal = (target: FindingOriginal) =>
    openWorkspaceDestination(originalDestination(target), "returnable");
  const openCode = (runId: string, artifactName: string | null = null) =>
    openWorkspaceDestination(
      pathDestination({ kind: "code", id: runId, artifact_name: artifactName }),
      "keep",
    );

  const [requestedPosition, setRequestedPosition] = useState<ReadingPosition>();
  const resumePosition = (position: ReadingPosition) =>
    run(async () => {
      pauseFollowing();
      let owner = analysisForReading(study.snapshot().analyses ?? [], position);
      const product =
        position.kind === "code" || position.kind === "visualization";
      if (!owner && product) {
        await study.refresh();
        owner = analysisForReading(study.snapshot().analyses ?? [], position);
      }
      if (owner)
        openAnalysis(owner, {
          analysis_section: "results",
        });
      else if (product) {
        navigateDisplay({ center: "analysis", active_analysis_id: null });
        setStandalone(position);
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
    leaveReport();
    setCoverageId(undefined);
    setRequestedCandidateGroup(undefined);
    setCandidatePageOpen(true);
    setCandidateVisited(true);
    setStandalone(undefined);
    const savedDraft = context.candidates;
    const taskId = task?.id ?? "";
    const sameTask = savedDraft?.task_id === taskId;
    study.updateContext({
      center: "candidates",
      card: null,
      card_material_id: null,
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
      navigateDisplay({ center: "analysis", active_analysis_id: null });
      setStandalone(target.position);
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
      setReturnReader("graph");
    }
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
    setNewDiscussion(false);
    setAttachmentRequest(undefined);
    setRequestedTask({ id, questionId });
    setAssistantOpen(true);
  };
  useEffect(() => {
    setReferences(restored?.references ?? []);
    setAsking(undefined);
    setReadReply(undefined);
    setGraphOrigin(undefined);
    setReportReturn(undefined);
    setInspection(undefined);
    setReviewingOverview(false);
    setEditingInquiry(undefined);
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
        offset: 0,
      },
    });
  };
  const closeSourceReading = (returnToShelf = true) => {
    if (!context.reader || context.center !== "source") return;
    study.updateContext({
      center: context.reader_return ?? "overview",
      reader: null,
    });
    if (returnToShelf && sourceFromShelf) setMaterialsOpen(true);
    setSourceFromShelf(false);
  };
  const openResearchGraph = (questionId?: string, analysisId?: string, judgment = false) => {
    setUpload(undefined);
    pauseFollowing();
    setReviewingOverview(true);
    if (history.isOpen) {
      setGraphOrigin(history.activityMode ? undefined : "records");
      history.close();
    } else if (questionId) setGraphOrigin(undefined);
    setReturnReader(undefined);
    if (questionId) graph.locate(questionId, analysisId, judgment);
    if (activeTab !== "overview" || context.center !== "overview")
      navigateDisplay({ center: "overview" });
  };
  const visitGraphFromPage = () => {
    openResearchGraph();
    if (activeTab !== "overview" && !history.isOpen)
      setGraphOrigin({
        page: activeTab,
        fromReader: returnReader === "graph" ? undefined : returnReader,
      });
  };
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
            card_material_id: null,
            center: context.reader_return ?? "overview",
            reader: null,
          });
        }}
        embedded={!!card}
        returnLabel={sourceFromShelf ? "文献材料架" : reportOpen ? "报告" : undefined}
        onReturn={sourceFromShelf ? closeSourceReading : undefined}
      />
    ) : undefined;
  const sourceLiterature =
    context.reader &&
    study.server.literature?.find(
      (item) =>
        item.document_id === context.reader?.document_id &&
        item.release === context.reader?.release,
    );
  function readingTitle(analysis: ResearchAnalysis) {
    const reading = readingForOpen(analysis);
    const chart = reading.code_reading;
    if (
      !chart?.artifact_name ||
      reading.analysis_section !== "results" ||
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
  const navigationItems: WorkPage[] = [
    ...openCoverageIds.map((id) => ({
      id: "coverage:" + id,
      title: "共同样本",
      tooltip: assistance.tasks.find((t) => t.id === id)?.question,
      group: "materials" as const,
    })),
    ...numberedExplorations(explorationPages).map((page) => ({
      id: page.id,
      title: page.title,
      tooltip: page.reference.query.variables
        .map(
          (id) =>
            page.reference.query.input_materials?.find((item) => item.id === id)
              ?.name ??
            study.server.materials.find((item) => item.id === id)?.name ??
            id,
        )
        .join("、"),
      group: "materials" as const,
    })),
    ...processingPages
      .filter((page) => page.open)
      .map((page) => ({
        id: page.id,
        title: page.title,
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
            title: "研究产物",
            group: "analyses" as const,
          },
        ]
      : []),
    ...(reportTab && reportTab !== "closed"
      ? [{ id: "report", title: "研究报告", tooltip: displayedReport?.title, group: "reports" as const }]
      : []),
  ];
  const selectWorkPage = (id: string) => {
    if (id === "overview") return openResearchGraph();
    setReturnReader(undefined);
    pauseFollowing();
    if (id === "report") openReport();
    else if (reportOpen && id === workTab) leaveReport();
    else if (id.startsWith("coverage:")) openCoverage(id.slice(9));
    else if (processingPages.some((page) => page.id === id))
      navigateDisplay({ center: "processing", active_processing_id: id });
    else if (explorationPages.some((page) => page.id === id))
      navigateDisplay({ center: "exploration", active_exploration_id: id });
    else if (id === "candidates") openCandidates();
    else if (id === "reading") {
      navigateDisplay({ center: "analysis" });
      setStandalone(savedStandalone);
    } else openAnalysis(openAnalyses.find((page) => page.id === id)!);
  };
  const originPage =
    activeTab === "overview" &&
    graphOrigin &&
    graphOrigin !== "records" &&
    navigationItems.find((item) => item.id === graphOrigin.page);
  const back =
    !history.isOpen &&
    (returnReader === "detail"
      ? {
          label: "返回" + history.detailLabel,
          open: () => {
            setReturnReader("graph");
            history.openAt();
          },
        }
      : returnReader === "records" ||
          (activeTab === "overview" && graphOrigin === "records")
        ? { label: "返回研究记录", open: openRecords }
        : originPage
          ? {
              label:
                "返回" + (originPage.group === "analyses" ? "分析" : "原页面"),
              open: () => {
                setGraphOrigin(undefined);
                selectWorkPage(originPage.id);
                if (graphOrigin.fromReader)
                  setReturnReader(graphOrigin.fromReader);
              },
            }
          : returnReader === "graph" && activeTab !== "overview"
            ? {
                label: graph.reader.directory ? "返回成果目录" : "返回研究图",
                open: () => openResearchGraph(),
              }
            : undefined);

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
            selection_ids: target.selection_ids, row_indices: target.row_indices }
        : target.kind === "visualization" && destination.kind === "reading" && destination.position.kind === "visualization"
          ? destination.position : null;
    const pin = !enter && readingPin(study.server.id, reference, codeRuns.runs);
    if (pin) {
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
                selection_ids: reading.selection_ids, row_indices: reading.row_indices }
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
  }, layout.sideBySide, citation, activeTab);
  const recentPages = useRef<string[]>([]);
  const graphNavigation =
    activeTab === "overview" && !!graphOverview(catalog.value);
  // Closed readers stay mounted. In focus mode even the active tab is hidden.
  const hiddenLabels = new Map(
    [...processingPages, ...visibleAnalyses, { id: "candidates", title: "查找变量" }]
      .map((page) => [page.id, page.title] as const),
  );
  if (reportTab) hiddenLabels.set("report", "研究报告");
  for (const page of navigationItems) {
    if (focused) hiddenLabels.set(page.id, page.title);
    else hiddenLabels.delete(page.id);
  }
  const tabNavigation = (
    <div
      className="research-page-navigation"
      hidden={(focused || !navigationItems.length) && !back}
    >
      {Array.from(hiddenLabels, ([id, title]) => (
        <span hidden key={id} id={`workspace-tab-${id}`}>{title}</span>
      ))}
      {back && (
        <button className="history-return" onClick={back.open}>
          <Icon name="arrow-left" size={15} />
          {back.label}
        </button>
      )}
      {!focused && (
        <WorkPageTabs
          pages={navigationItems}
          recentPages={recentPages}
          active={activeTab}
          onSelect={selectWorkPage}
          onClose={(id, fallback) => {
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
              setSavedStandalone(undefined);
              setStandalone(undefined);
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
          }}
        />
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
      <ReplyReading.Provider value={{
        research: study.server.id, files: study.server.files, tasks: assistance.tasks, inquiry,
        openTarget: openReplyTarget,
        openMessage: (id) => {
          pauseFollowing();
          setGraphOrigin(undefined);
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
        <div
          className="app-shell research-shell"
          data-focused={focused || undefined}
          data-view-saving={study.viewPending || undefined}
          onPointerDownCapture={(event) => {
            if (
              (event.target as HTMLElement).closest(
                "#workspace-materials .bag-item",
              )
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
              setMaterialsOpen(true);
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
              onDiscuss={(reference, label) => {
                setNewDiscussion(false);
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
            username={username}
            statusRef={workStatusHome}
            graphToolbarRef={
              focused && graphNavigation && !layout.narrow
                ? setGraphToolbar
                : undefined
            }
            focused={focused}
            onFocus={() => {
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
              layout.show("materials", false);
              if (id === "overview") visitGraphFromPage();
              else selectWorkPage(id);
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
              pauseFollowing();
              openReport();
            }}
            materialsOpen={materialsOpen}
            onMaterials={setMaterialsOpen}
            assistantOpen={assistantOpen || !!asking}
            progress={
              progress.changes.length > 0 && (
                <GraphProgress
                  changes={progress.changes}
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
            <WorkspacePanel
              id="workspace-materials"
              title="材料架"
              icon="panel-left"
              side="left"
              open={materialsOpen}
              placement={layout.shelf}
              onPlacementChange={(position) =>
                layout.place("materials", position)
              }
              fullPage={layout.narrow}
              launcherId="workspace-materials-toggle"
              onOpenChange={setMaterialsOpen}
            >
              <VariableBag
                onExplore={openMaterialsExploration}
                onProcess={(ids) => {
                  setMaterialsOpen(false);
                  openProcessing(ids);
                }}
                embedded
                study={study}
                focusMaterials={shelfFocus}
                cards={variableCards}
                openCard={setCard}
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
            </WorkspacePanel>
            <main
              ref={centralStage}
              className="central-stage"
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
                <ReadingChanges study={study} revision={findingVersion} target={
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
                      study={study}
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
                      drafts={
                        draftCount
                          ? {
                              count: draftCount,
                              content: (
                                <section
                                  aria-label="材料加工草稿"
                                  className="directory-list"
                                >
                                  {processingPages.map((page) => (
                                    <button
                                      type="button"
                                      key={page.id}
                                      className="directory-row"
                                      data-evidence={page.id}
                                      onClick={() => {
                                        pauseFollowing();
                                        leaveReader("returnable");
                                        navigateDisplay({
                                          center: "processing",
                                          active_processing_id: page.id,
                                          processing_pages: processingPages.map(
                                            (p) =>
                                              p.id === page.id
                                                ? { ...p, open: true }
                                                : p,
                                          ),
                                        });
                                      }}
                                    >
                                      <span>
                                        <strong>{page.title}</strong>
                                      </span>
                                      <Icon name="arrow-right" size={17} />
                                    </button>
                                  ))}
                                  {savedTrial &&
                                    !processingPages.some(
                                      (p) =>
                                        p.source_trial_id === savedTrial.id,
                                    ) && (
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
                                      将原草稿中的全部材料保存到材料架{" "}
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
                    <ExplorationWorkspace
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
                  </section>
                ))}
                {processingPages.map((page) => (
                  <section
                    key={page.id}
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
                          onClick={() =>
                            changeProcessingMode(page.id, "transform")
                          }
                        >
                          加工
                        </button>
                        <button
                          aria-pressed={page.mode === "scope"}
                          onClick={() => changeProcessingMode(page.id, "scope")}
                        >
                          范围
                        </button>
                      </div>
                    </header>
                    {page.material_ids.every((id) =>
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
                        onDraftChange={(draft) =>
                          updateProcessing(page.id, draft)
                        }
                        onDiscussionReference={showReference(page.id)}
                        onOpenMaterials={(ids) => {
                          if (
                            latestContext.current.center === "processing" &&
                            latestContext.current.active_processing_id ===
                              page.id &&
                            latestContext.current.processing_pages?.find(
                              (p) => p.id === page.id,
                            )?.open
                          )
                            openMaterialsExploration(ids);
                        }}
                      />
                    ) : (
                      <p role="alert">
                        这次加工的原输入材料已不可取用，请从材料架重新选择。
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
                          (value) =>
                            !bagMaterials(study.server).some(
                              (item) =>
                                item.measurement.id === value.id &&
                                item.measurement.sha256 === value.sha256,
                            ) && !measurementExcluded(study.server, value.id),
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
                          setMaterialsOpen(true);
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
                {savedStandalone && (
                  <section
                    className="workspace-page independent-page"
                    role="tabpanel"
                    id="workspace-panel-reading"
                    hidden={activeTab !== "reading"}
                    aria-labelledby="workspace-tab-reading"
                  >
                    <StandaloneReading
                      key={JSON.stringify(savedStandalone)}
                      study={study}
                      toolbarHome={pageTools}
                      position={savedStandalone}
                      interpretationTargets={interpretationTargets}
                      findingVersion={findingVersion}
                      active={activeTab === "reading"}
                      onReference={showReference("reading")}
                      code={codeRuns}
                      visualizations={visualizations}
                      visualizationError={visualizationError}
                      onDiscussion={openDiscussion}
                    />
                  </section>
                )}
                {visibleAnalyses.map((analysis) => {
                  const active = activeTab === analysis.id;
                  const scopedStudy = studyForAnalysis(analysis, active);
                  const reading = scopedStudy.context;
                  return (
                    <AnalysisWorkspace
                      key={analysis.id}
                      analysis={analysis}
                      readingTitle={titles.get(analysis.id)}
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
                        onSelectReading: ({kind: _kind, ...position}) => {
                          const current = reading.code_reading;
                          if (active && current?.run_id === position.run_id &&
                              current.artifact_name === position.artifact_name) {
                            scopedStudy.updateContext({code_reading: position});
                          }
                        },
                        onOpen: (run_id, artifact_name = null) =>
                          scopedStudy.updateContext({
                            code_reading: { run_id, artifact_name },
                          }),
                        onDiscussion: openDiscussion,
                      }}
                    />
                  );
                })}
              </ReadingStage>
            </main>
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
            <CommonSampleDialog
              key={JSON.stringify([study.server.id, commonSample])}
              research={study.server.id}
              sampleRef={commonSample.id}
              focus={commonSample.sample_reading}
              scenarioRef={commonSample.scenario_ref}
              designRef={commonSample.design_ref}
              close={() => setCommonSample(undefined)}
            />
          )}
          {card && (
            <Modal
              title={viewedMaterial?.name ?? card.name}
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
                    key={card.id}
                    materialAction={cardAction}
                    reference={card}
                    materialReading={
                      context.card_material_id
                        ? {
                            research: study.server.id,
                            id: context.card_material_id,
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
                        detail={viewedMaterial && viewedMaterial.name !== card.name ? card.name : undefined}
                      />
                    }
                    position={cardPositions.current[card.id] ?? 0}
                    savePosition={(position) => {
                      cardPositions.current[card.id] = position;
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
              discussionReference={
                passage ?? (sourceLiterature
                  ? {
                      kind: "literature",
                      work_id: sourceLiterature.work_id,
                      release: sourceLiterature.release,
                    }
                  : null)
              }
            >
              {reader}
            </Modal>
          )}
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
          {study.error && study.errorKind === "view" && (
            <div className="save-warning view-save-warning" role="status">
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
          {study.error && study.errorKind !== "view" && (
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
    </VisitOriginal.Provider>
  );
}
