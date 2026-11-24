import { useEffect, useRef, useState } from "react";
import type { Study } from "../shared/study";
import type { ViewState } from "../shared/api/client";
import type { ResearchAnalysis } from "../shared/api/workspace";

const analysisReadingFields = [
  "active_plan_id",
  "analysis_section",
  "results_view",
  "code_reading",
  "analysis_contract",
  "analysis_plan",
  "analysis_revision",
  "analysis_input_job",
  "analysis_input_id",
  "analysis_result",
  "analysis_content_result_id",
  "analysis_scroll",
] as const;
function emptyAnalysisReading(): Partial<ViewState> {
  return {
    active_plan_id: null,
    analysis_section: "results",
    results_view: null,
    code_reading: null,
    analysis_plan: null,
    analysis_revision: null,
    analysis_input_job: null,
    analysis_input_id: null,
    analysis_result: null,
    analysis_content_result_id: null,
    analysis_scroll: 0,
  };
}
function analysisReading(view: ViewState): Partial<ViewState> {
  return Object.fromEntries(
    analysisReadingFields.map((key) => [key, view[key]]),
  );
}

/** Keep each visited analysis and its reading context while another tab is active. */
export function useAnalysisSessions(
  study: Study,
  currentAnalysis: ResearchAnalysis | undefined,
  activeTab: string,
) {
  const analysisReadings = useRef(new Map<string, Partial<ViewState>>());
  const [visitedAnalyses, setVisitedAnalyses] = useState<string[]>([]);
  const analyses = study.server.analyses ?? [];
  const context = study.context;
  const openAnalyses = [
    ...new Set([
      ...(context.open_analysis_ids ?? []),
      ...(currentAnalysis ? [currentAnalysis.id] : []),
    ]),
  ].flatMap((id) => {
    const value = analyses.find((a) => a.id === id);
    return value ? [value] : [];
  });
  const visibleAnalyses = analyses.filter(
    (a) =>
      visitedAnalyses.includes(a.id) ||
      openAnalyses.some((open) => open.id === a.id),
  );
  useEffect(() => {
    setVisitedAnalyses((previous) => [
      ...new Set([...previous, ...openAnalyses.map((a) => a.id)]),
    ]);
  }, [openAnalyses.map((a) => a.id).join("|")]);
  if (currentAnalysis && activeTab === currentAnalysis.id)
    analysisReadings.current.set(currentAnalysis.id, analysisReading(context));
  const readingForOpen = (analysis: ResearchAnalysis): Partial<ViewState> =>
    analysisReadings.current.get(analysis.id) ?? {
      ...emptyAnalysisReading(),
      active_plan_id: analysis.workspace_plan_ids?.[0] ?? null,
      analysis_section: "results",
    };
  const studyForAnalysis = (
    analysis: ResearchAnalysis,
    active: boolean,
  ): Study => {
    const reading = active
      ? context
      : {
          ...context,
          ...emptyAnalysisReading(),
          ...analysisReadings.current.get(analysis.id),
          active_analysis_id: analysis.id,
        };
    return {
      ...study,
      context: reading,
      updateContext: (patch) => {
        analysisReadings.current.set(
          analysis.id,
          analysisReading({ ...reading, ...patch }),
        );
        if (active) study.updateContext(patch);
      },
    };
  };
  return { openAnalyses, visibleAnalyses, readingForOpen, studyForAnalysis };
}
