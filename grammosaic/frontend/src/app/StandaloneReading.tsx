import { useState, type ComponentProps } from "react";
import { ResearchResults } from "../features/analysis/ResearchResults";
import { Relationships } from "../features/analysis/Relationships";
import {
  applyReadingPosition,
  type ReadingPosition,
} from "../features/sources/evidenceNavigation";
import type { RelationshipController } from "../features/analysis/useRelationships";
import type { RelationshipJob } from "../shared/api/relationships";
import type { ResearchObjectReference } from "../shared/api/workspace";
import type { Study } from "../shared/study";
import type { ViewState } from "../shared/api/client";

/** An explicitly referenced independent product stays independent when viewed. */
export function StandaloneReading({
  study,
  active = true,
  findingVersion,
  interpretationTargets,
  position,
  controller,
  code,
  requestedJob,
  visualizations,
  visualizationError,
  onDiscussion,
  onReference,
}: {
  study: Study;
  active?: boolean;
  findingVersion?: string;
  interpretationTargets?: ComponentProps<typeof ResearchResults>["interpretationTargets"];
  onReference?: (reference: ResearchObjectReference | null) => void;
  position: ReadingPosition;
  controller: RelationshipController;
  code: Pick<
    ComponentProps<typeof ResearchResults>,
    "runs" | "error" | "busy" | "refresh"
  >;
  requestedJob?: RelationshipJob;
  visualizations?: ComponentProps<typeof ResearchResults>["visualizations"];
  visualizationError?: string;
  onDiscussion: (id: string, questionId?: string) => void;
}) {
  const [context, setContext] = useState<ViewState>(() => {
    let current: ViewState = {
      center: "analysis",
      inspector: "assistant",
      analysis_section: "results",
    };
    applyReadingPosition(
      {
        ...study,
        context: current,
        updateContext: (patch) => {
          current = { ...current, ...patch };
        },
      },
      position,
    );
    return current;
  });
  const reader: Study = {
    ...study,
    context,
    updateContext: (patch) => setContext((old) => ({ ...old, ...patch })),
  };
  const plan =
    position.kind === "relationship" || position.kind === "diagnostic"
      ? position.focus?.analysis_plan
      : undefined;
  const related = {
    ...controller,
    plans: controller.plans.filter((p) => p.id === plan),
    jobs: controller.jobs.filter((j) => j.plan_id === plan),
  };
  const runs = code.runs.filter(
    (r) => position.kind === "code" && r.id === position.run_id,
  );
  return (
    <ResearchResults
      {...code}
      interpretationTargets={interpretationTargets}
      onReference={active ? onReference : undefined}
      modelReference={
        context.analysis_result &&
        context.analysis_input_id &&
        context.analysis_content_result_id
          ? {
              kind: "result",
              result_handle: context.analysis_result,
              input_id: context.analysis_input_id,
              content_result_id: context.analysis_content_result_id,
              ...(context.continuity?.reading?.kind === "relationship" &&
              context.continuity.reading.focus.analysis_result ===
                context.analysis_result
                ? {
                    contrast_index: context.continuity.reading.contrast_index,
                    family_comparison:
                      context.continuity.reading.family_comparison,
                    category_difference_selection:
                      context.continuity.reading.category_difference_selection,
                  }
                : {}),
            }
          : null
      }
      visualizations={visualizations}
      visualizationError={visualizationError}
      requestedReading={position}
      runs={runs}
      active={active}
      research={study.server.id}
      analysisId="independent"
      visualizationIds={
        position.kind === "visualization" ? [position.visualization_id] : []
      }
      titleInTab={position.kind === "code" && Boolean(runs[0]?.artifacts?.some(item => item.view))}
      question={runs[0]?.title ?? "原研究产物"}
      version={findingVersion ?? study.server.updated_at}
      view={context.results_view}
      onView={(results_view) => reader.updateContext({ results_view })}
      domainPosition={position.kind === "visualization" ? position : undefined}
      hasModelResults={!!plan}
      model={(visible, toolbarTarget) => (
        <Relationships
          active={active && visible}
          toolbarTarget={toolbarTarget}
          study={reader}
          controller={related}
          requestedJob={
            active && requestedJob?.plan_id === plan ? requestedJob : undefined
          }
          requestedPosition={
            position.kind === "relationship" ? position : undefined
          }
          diagnosticPosition={
            position.kind === "diagnostic" ? position : undefined
          }
        />
      )}
      reading={context.code_reading}
      onOpen={(run_id, artifact_name) =>
        reader.updateContext({ code_reading: { run_id, artifact_name } })
      }
      onSaved={() => study.refresh()}
      onDiscussion={onDiscussion}
    />
  );
}
