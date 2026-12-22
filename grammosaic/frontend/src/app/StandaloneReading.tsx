import type { ShowReference } from "../shared/ResearchElement";
import { useState, type ComponentProps } from "react";
import { ResearchResults } from "../features/analysis/ResearchResults";
import type { ReadingPosition } from "../features/sources/evidenceNavigation";
import type { Study } from "../shared/study";
import type { ViewState } from "../shared/api/client";

/** An explicitly referenced independent product stays independent when viewed. */
export function StandaloneReading({
  study,
  toolbarHome,
  active = true,
  findingVersion,
  interpretationTargets,
  position,
  code,
  visualizations,
  visualizationError,
  onDiscussion,
  onReference,
}: {
  study: Study;
  toolbarHome?: HTMLElement | null;
  active?: boolean;
  findingVersion?: string;
  interpretationTargets?: ComponentProps<typeof ResearchResults>["interpretationTargets"];
  onReference?: ShowReference;
  position: ReadingPosition;
  code: Pick<
    ComponentProps<typeof ResearchResults>,
    "runs" | "error" | "busy" | "refresh" | "onArtifactSaved"
  >;
  visualizations?: ComponentProps<typeof ResearchResults>["visualizations"];
  visualizationError?: string;
  onDiscussion: (id: string, questionId?: string) => void;
}) {
  const [reading, setReading] = useState<ViewState["code_reading"]>(() =>
    position.kind === "code" ? {
      run_id: position.run_id,
      artifact_name: position.artifact_name ?? null,
      row_indices: position.row_indices ?? null,
      selection_ids: position.selection_ids ?? null,
    } : null
  );
  const runs = code.runs.filter(
    (r) => position.kind === "code" && r.id === position.run_id,
  );
  return (
    <ResearchResults
      {...code}
      toolbarHome={toolbarHome}
      interpretationTargets={interpretationTargets}
      onReference={active ? onReference : undefined}
      visualizations={visualizations}
      visualizationError={visualizationError}
      requestedReading={position}
      runs={runs}
      active={active}
      research={study.server.id}
      visualizationIds={
        position.kind === "visualization" ? [position.visualization_id] : []
      }
      titleInTab={position.kind === "code" && Boolean(runs[0]?.artifacts?.some(item => item.view))}
      question={runs[0]?.title ?? "原研究产物"}
      version={findingVersion ?? study.server.updated_at}
      domainPosition={position.kind === "visualization" ? position : undefined}
      reading={reading}
      onOpen={(run_id, artifact_name) => setReading({run_id, artifact_name})}
      onSaved={() => study.refresh()}
      onDiscussion={onDiscussion}
    />
  );
}
