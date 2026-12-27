import { useState } from "react";
import type { Study } from "../shared/study";
import type { ViewState } from "../shared/api/client";
import type { ResearchAnalysis } from "../shared/api/workspace";
import type { Stop } from "./readingTrail";

const analysisReadingFields = [
  "analysis_section",
  "code_reading",
  "analysis_scroll",
] as const;
function emptyAnalysisReading(): Partial<ViewState> {
  return {
    analysis_section: "results",
    code_reading: null,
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
  saved: Stop[] = [],
) {
  const [analysisReadings] = useState(() => new Map<string, Partial<ViewState>>(
    saved.flatMap(stop => stop.page.kind === "analysis" ? [[stop.id, stop.page.reading]] : []),
  ));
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
  if (currentAnalysis && activeTab === currentAnalysis.id)
    analysisReadings.set(currentAnalysis.id, analysisReading(context));
  const readingForOpen = (analysis: ResearchAnalysis): Partial<ViewState> =>
    analysisReadings.get(analysis.id) ?? {
      ...emptyAnalysisReading(),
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
          ...analysisReadings.get(analysis.id),
          active_analysis_id: analysis.id,
        };
    return {
      ...study,
      context: reading,
      updateContext: (patch) => {
        analysisReadings.set(
          analysis.id,
          analysisReading({ ...reading, ...patch }),
        );
        if (active) study.updateContext(patch);
      },
    };
  };
  return { openAnalyses, readingForOpen, studyForAnalysis };
}
