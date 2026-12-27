import type { ShowReference } from "../shared/ResearchElement";
import { useMemo, type ComponentProps } from "react";
import { ResearchResults } from "../features/analysis/ResearchResults";
import type { ReadingPosition } from "../features/sources/evidenceNavigation";
import type { Study } from "../shared/study";
import type { ViewState } from "../shared/api/client";
import { codeLocator } from "../features/evidence/codeLocator";
import { savedDigest, type PageAddress } from "./readingTrail";

/** An explicitly referenced independent product stays independent when viewed. */
export function StandaloneReading({
  study,
  toolbarHome,
  active = true,
  findingVersion,
  interpretationTargets,
  position,
  requested,
  onOpen,
  onSelectReading,
  savedPage,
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
  requested: boolean;
  onOpen: ComponentProps<typeof ResearchResults>["onOpen"];
  onSelectReading: ComponentProps<typeof ResearchResults>["onSelectReading"];
  savedPage?: PageAddress;
  code: Pick<
    ComponentProps<typeof ResearchResults>,
    "runs" | "error" | "busy" | "refresh" | "onArtifactSaved"
  >;
  visualizations?: ComponentProps<typeof ResearchResults>["visualizations"];
  visualizationError?: string;
  onDiscussion: (id: string, questionId?: string) => void;
}) {
  const reading = useMemo<ViewState["code_reading"]>(() =>
    position.kind === "code" ? {
      run_id: position.run_id,
      artifact_name: position.artifact_name ?? null,
      ...codeLocator(position),
    } : null, [position],
  );
  const runs = code.runs.filter(
    (r) => position.kind === "code" && r.id === position.run_id,
  );
  return (
    <ResearchResults
      key={position.kind === "code"
        ? JSON.stringify([position.run_id, position.artifact_name])
        : position.kind === "visualization" ? position.visualization_id : undefined}
      {...code}
      toolbarHome={toolbarHome}
      interpretationTargets={interpretationTargets}
      onReference={active ? onReference : undefined}
      visualizations={visualizations}
      visualizationError={visualizationError}
      requestedReading={requested ? position : undefined}
      runs={runs}
      active={active}
      research={study.server.id}
      visualizationIds={
        position.kind === "visualization" ? [position.visualization_id] : []
      }
      titleInTab={position.kind === "code" && !!reading?.artifact_name &&
        runs.some(run => run.id === reading.run_id &&
          run.artifacts?.some(item => item.name === reading.artifact_name && item.view))}
      question={runs[0]?.title ?? "原研究产物"}
      version={findingVersion ?? study.server.updated_at}
      domainPosition={position.kind === "visualization" ? position : undefined}
      reading={reading}
      expectedDigest={savedDigest(savedPage, reading)}
      onOpen={onOpen}
      onSelectReading={onSelectReading}
      onSaved={() => study.refresh()}
      onDiscussion={onDiscussion}
    />
  );
}
