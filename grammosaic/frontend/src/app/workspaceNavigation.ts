import type { Location } from "../features/evidence/EvidenceReader";
import { codeLocator, type CodeLocator } from "../features/evidence/codeLocator";
import type { FindingOriginal } from "../features/research-history/ResearchHistoryView";
import type { ReadingPosition } from "../features/sources/evidenceNavigation";
import type { PathNode, PathTarget } from "../shared/api/workspace";

export { codeLocator, type CodeLocator };

export type WorkspaceSource = {
  release: string;
  document_id: string;
  identity?: string | null;
  page?: number;
  offset?: number;
};

export type WorkspaceDestination =
  | { kind: "reading"; position: ReadingPosition }
  | { kind: "evidence"; target: Location | {kind: "personal_note"; id: string} | {kind: "script_revision"; id: string; from_revision?: string} }
  | { kind: "common_sample"; id: string; scenario_ref?: string; design_ref?: string; sample_reading?: Location["sample_reading"] }
  | { kind: "task"; id: string; questionId?: string }
  | { kind: "source"; source: WorkspaceSource }
  | { kind: "material"; id: string; version?: string }
  | { kind: "analysis" | "report"; id: string };

export function pathDestination(target: PathTarget): WorkspaceDestination {
  switch (target.kind) {
    case "material":
      return { kind: "material", id: target.id, ...(target.version && {version: target.version}) };
    case "script_revision":
      return {kind: "evidence", target: {
        kind: target.kind, id: target.id,
        ...(target.from_revision && {from_revision: target.from_revision}),
      }};
    case "personal_note":
      return {kind:"evidence", target:{kind:target.kind, id:target.id}};
    case "evidence":
      if (!target.location) throw new Error("没有找到原件位置。");
      return { kind: "evidence", target: target.location };
    case "common_sample":
      return {kind: target.kind, id: target.id, ...(target.scenario_ref && {scenario_ref: target.scenario_ref}), ...(target.design_ref && {design_ref: target.design_ref}), ...(target.sample_reading && { sample_reading: target.sample_reading })};
    case "code":
      if (target.column || target.pointer || target.version)
        return {
          kind: "evidence",
          target: {
            kind: "code", id: target.id, artifact_name: target.artifact_name,
            column: target.column, pointer: target.pointer, version: target.version,
            ...codeLocator(target),
          },
        };
      return codeDestination(target);
    case "visualization":
      return {
        kind: "reading",
        position: {
          ...(target.visualization_reading?.visualization_id === target.id ? target.visualization_reading : {}),
          kind: "visualization",
          visualization_id: target.id,
          scroll: 0,
        },
      };
    default:
      return { kind: target.kind, id: target.id };
  }
}

export function nodeDestination(node: PathNode): WorkspaceDestination | undefined {
  if (!node.target) return undefined;
  if (node.target.kind === "task" && node.id.startsWith("question:"))
    return { kind: "task", id: node.target.id, questionId: node.id.slice("question:".length) };
  return pathDestination(node.target);
}

export function originalDestination(original: FindingOriginal): WorkspaceDestination {
  if (original.kind === "common_sample" || original.kind === "evidence") return original;
  if (original.kind === "visualization") return pathDestination({
    kind: original.kind, id: original.id, visualization_reading: original.reading,
  });
  return codeDestination(original);
}

function codeDestination(target: CodeLocator & { id: string; artifact_name?: string | null }): WorkspaceDestination {
  return {
    kind: "reading",
    position: {
      kind: "code",
      run_id: target.id,
      artifact_name: target.artifact_name ?? null,
      ...codeLocator(target),
      scroll: 0,
    },
  };
}
