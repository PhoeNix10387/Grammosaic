import { WebReadings } from "../features/evidence/WebReadings";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import type {
  LiteratureMaterial,
  PathTarget,
  ReportDelivery,
  ResearchAnalysis,
  workspaceApi,
} from "../shared/api/workspace";
import type { Open } from "../features/research-history/inquiryLayout";
import type { CodeRunSummary } from "../shared/api/code";
import { Icon } from "../shared/Icon";
import {
  GraphDirectory,
  graphDirectory,
  type DirectoryPlace,
  type Section,
} from "../features/research-history/GraphDirectory";
import { InquiryMap, type InquiryFocus } from "../features/research-history/InquiryMap";
import type { GraphChange } from "../features/research-history/graphChanges";
import type { GraphReader } from "../features/research-history/useResearchGraph";
import { capturePosition, restorePosition } from "../features/research-history/readingPosition";
import type { HistorySelection } from "../features/research-history/researchHistoryProjection";
import "./research-overview.css";

type Catalog = Awaited<ReturnType<typeof workspaceApi.activityWork>>;

export function graphOverview(catalog?: Catalog) {
  const inquiry = catalog?.inquiry;
  return inquiry &&
    (inquiry.items.length ||
      inquiry.analyses.length ||
      inquiry.reports?.length ||
      inquiry.interest ||
      inquiry.findings?.length ||
      catalog.activities.length)
    ? inquiry
    : undefined;
}

type Props = {
  question: string;
  literature?: LiteratureMaterial[];
  workPages?: React.ReactNode;
  toolbarHome?: HTMLDivElement | null;
  research?: string;
  runs?: CodeRunSummary[];
  version?: string;
  onJudgmentSaved?: () => void;
  catalog?: Catalog;
  inquiryFocus: InquiryFocus;
  reader: GraphReader;
  changes?: GraphChange[];
  onEdit: (id: string) => void;
  delivery?: ReportDelivery | null;
  error: string;
  retry: () => void;
  analyses?: ResearchAnalysis[];
  drafts?: { count: number; content: React.ReactNode };
  onDirectoryChange?: (open: boolean) => void;
  locateMaterial?: object;
  onNavigate?: () => void;
  materialHighlights?: ReadonlyMap<string, { label: string; used: boolean }>;
  onInspect?: (current?: import("../features/research-history/InquiryDossier").Dossier) => void;
  onHistory: (place: HistorySelection) => void;
  onEvidence: Open;
  onOpen: (target: PathTarget) => void;
  onResume?: () => void;
  onDiscussion?: () => void;
  onDelivery?: () => void;
};

export function ResearchOverview({
  question,
  literature,
  workPages,
  toolbarHome,
  research,
  runs,
  version,
  onJudgmentSaved,
  catalog,
  inquiryFocus,
  reader,
  changes,
  onEdit,
  delivery,
  error,
  retry,
  onHistory,
  analyses,
  drafts,
  onDirectoryChange,
  locateMaterial,
  onNavigate,
  materialHighlights,
  onInspect,
  onEvidence,
  onOpen,
  onResume,
  onDiscussion,
  onDelivery,
}: Props) {
  const directory = useMemo(
    () => graphDirectory(catalog, delivery, analyses, drafts?.count),
    [catalog, delivery, analyses, drafts?.count],
  );
  const [place, setPlace] = useState(reader.directory);
  useLayoutEffect(() => {
    if (locateMaterial) setPlace(undefined);
  }, [locateMaterial]);
  const inquiry = graphOverview(catalog);
  const initialSection = directory.available[0];
  const section = place && directory.available.includes(place.section) ? place.section : initialSection;
  // Saved pages can arrive before the graph. A partial catalogue must not
  // select the directory on behalf of someone opening a question.
  const showingDirectory = !!section && (!!place || (!inquiry && !!(catalog || error)));
  useLayoutEffect(() => {
    onDirectoryChange?.(showingDirectory);
    return () => onDirectoryChange?.(false);
  }, [showingDirectory, onDirectoryChange]);
  const current = showingDirectory ? (place?.section === section ? place : { section }) : undefined;
  const read = (section: Section) => {
    onNavigate?.();
    setPlace({ section });
  };
  const totals = directory.counts;
  const shortcut = (key: Section, label: string) =>
    totals[key] ? (
      <button type="button" data-evidence={key} onClick={() => read(key)}>
        <Icon
          name={key === "activities" ? "history" : key === "unassigned" ? "chart" : "overview"}
          size={15}
        />
        {label}
        <span className="graph-count">{totals[key]}</span>
      </button>
    ) : null;
  const answer = onDelivery && (
    <button type="button" onClick={onDelivery}>
      <Icon name="chat" size={15} />
      阅读委托答复
    </button>
  );
  const resume =
    onResume && !initialSection ? (
      <button type="button" onClick={onResume}>
        <Icon name="undock" size={15} />
        打开最近成果
      </button>
    ) : null;
  return (
    <ReadingSurface key={current?.section ?? "map"} reader={reader} directory={current}>
      {error && (
        <p role="alert">
          未能更新研究图。{error}{" "}
          <button className="text-button" onClick={retry}>
            重试
          </button>
        </p>
      )}
      {current && workPages}
      {current ? (
        <GraphDirectory
          directory={directory}
          drafts={drafts?.content}
          place={current}
          runs={runs}
          research={research}
          catalog={catalog}
          delivery={delivery}
          onEvidence={onEvidence}
          onOpen={onOpen}
          onHistory={onHistory}
          onResume={onResume}
          onDiscussion={onDiscussion}
          onDelivery={onDelivery}
          back={inquiry ? () => setPlace(undefined) : undefined}
          navigate={setPlace}
        />
      ) : inquiry ? (
        <InquiryMap
          toolbarHome={toolbarHome}
          changes={changes}
          workPages={workPages}
          reader={reader}
          onEdit={onEdit}
          overview={inquiry}
          research={research}
          version={version}
          onJudgmentSaved={onJudgmentSaved}
          selected={inquiryFocus.questionId}
          explicit={inquiryFocus.explicit}
          reset={inquiryFocus.reset}
          locateMaterial={locateMaterial}
          onNavigate={onNavigate}
          materialHighlights={materialHighlights}
          onInspect={onInspect}
          onSelect={inquiryFocus.select}
          onOpen={onEvidence}
          directory={
            initialSection && (
              <button
                type="button"
                className="graph-contents"
                data-evidence="directory"
                onClick={() => read(initialSection)}
              >
                <Icon name="folder" size={16} />
                成果目录
              </button>
            )
          }
          shortcuts={
            <>
              {answer}
              {shortcut("unassigned", "未关联问题的分析")}
              {shortcut("findings", "其他判断")}
              {shortcut("activities", "研究活动")}
              {research && <WebReadings research={research} literature={literature} version={version} />}
              {resume}
            </>
          }
        />
      ) : (
        <section className="graph-waiting">
          <h1>{catalog?.research_path?.question || question}</h1>
          {answer}
          {resume}
        </section>
      )}
    </ReadingSurface>
  );
}

// Capture the outgoing surface before its DOM, focus and expanded entries disappear.
// Filtering the current section does not remount the reader.
function ReadingSurface({
  reader,
  directory,
  children,
}: {
  reader: GraphReader;
  directory?: DirectoryPlace;
  children: React.ReactNode;
}) {
  const page = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    reader.directory = directory;
  }, [reader, directory]);
  useLayoutEffect(() => {
    const view = page.current!;
    const saved = reader.directory ? reader.directory.position : reader.position;
    const cancel = saved && restorePosition(view, saved);
    return () => {
      cancel?.();
      const position = capturePosition(view);
      if (reader.directory) reader.directory.position = position;
      else reader.position = position;
    };
  }, [reader]);
  return (
    <section ref={page} className="research-overview" aria-label="研究概况">
      {children}
    </section>
  );
}
