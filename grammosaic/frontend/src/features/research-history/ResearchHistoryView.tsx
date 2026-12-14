import type { PathNode, ResearchObjectReference } from "../../shared/api/workspace";
import type { Catalog } from "./activityWork";
import type { HistoryReader } from "./useHistoryWindow";
import type { HistorySelection } from "./researchHistoryProjection";
import type { Location as EvidenceLocation } from "../evidence/EvidenceReader";
import { ResearchTimeline } from "./ResearchTimeline";
import { ActivityReader } from "./ActivityReader";
import "./research-history.css";

export type FindingOriginal =
  | { kind: "evidence"; target: EvidenceLocation }
  | {
      kind: "code";
      id: string;
      artifact_name?: string | null;
      selection_ids?: string[] | null;
      row_indices?: number[] | null;
    }
  | { kind: "common_sample"; id: string; sample_reading?: EvidenceLocation["sample_reading"] }
  | {
      kind: "visualization";
      id: string;
      reading?: Extract<ResearchObjectReference, { kind: "visualization" }>;
    }
  | { kind: "result"; id: string; input_id?: string; content_result_id?: string };
export type HistoryViewProps = {
  replyKey?: string;
  activityMode?: boolean;
  onLocate?: (question: string, analysis?: string) => void;
  reader?: HistoryReader;
  question?: string;
  research: string;
  version: string;
  catalog: Catalog | undefined;
  selection?: HistorySelection;
  onSelect: (selection: HistorySelection) => void;
  onOpen: (node: PathNode) => void;
  onOpenFinding?: (target: FindingOriginal) => void;
  onOpenSource?: (source: { document_id: string; release: string }) => void;
  onDiscuss?: (reference: ResearchObjectReference, label?: string) => void;
};

export function ResearchHistoryView(props: HistoryViewProps) {
  return props.activityMode ? (
    <ActivityReader key={JSON.stringify([props.research, props.selection?.activity_id])} {...props} />
  ) : (
    <ResearchTimeline key={props.research} {...props} />
  );
}
