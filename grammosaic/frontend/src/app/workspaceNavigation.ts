import type { Location } from "../features/evidence/EvidenceReader";
import type { FindingOriginal } from "../features/research-history/ResearchHistoryView";
import type { ReadingPosition } from "../features/sources/evidenceNavigation";
import { relationshipApi, type RelationshipJob } from "../shared/api/relationships";
import { workspaceApi, type PathNode, type PathTarget } from "../shared/api/workspace";

export type WorkspaceSource = {
  release: string;
  document_id: string;
  identity?: string | null;
  page?: number;
};

export type WorkspaceDestination =
  | { kind: "reading"; position: ReadingPosition }
  | { kind: "evidence"; target: Location }
  | { kind: "common_sample"; id: string; sample_reading?: Location["sample_reading"] }
  | { kind: "task"; id: string; questionId?: string }
  | { kind: "source"; source: WorkspaceSource }
  | { kind: "job"; id: string; resultId?: string | null }
  | { kind: "result"; original: Extract<FindingOriginal, { kind: "result" }>; preferJob?: boolean }
  | { kind: "analysis" | "plan" | "report" | "material" | "preparation" | "comparison_group"; id: string };

export function pathDestination(target: PathTarget): WorkspaceDestination {
  switch (target.kind) {
    case "evidence":
      if (!target.location) throw new Error("没有找到原件位置。");
      return { kind: "evidence", target: target.location };
    case "common_sample":
      return {kind: target.kind, id: target.id, ...(target.sample_reading && { sample_reading: target.sample_reading })};
    case "code":
      return codeDestination(target.id, target.artifact_name, target.selection_ids, target.row_indices);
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
    case "job":
      return { kind: "job", id: target.id, resultId: target.result_id };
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
  return original.kind === "code"
    ? codeDestination(original.id, original.artifact_name, original.selection_ids, original.row_indices)
    : { kind: "result", original };
}

function codeDestination(
  runId: string,
  artifactName: string | null = null,
  selectionIds?: string[] | null,
  rowIndices?: number[] | null,
): WorkspaceDestination {
  return {
    kind: "reading",
    position: {
      kind: "code",
      run_id: runId,
      artifact_name: artifactName,
      ...(selectionIds !== undefined ? { selection_ids: selectionIds } : {}),
      ...(rowIndices?.length ? { row_indices: rowIndices } : {}),
      scroll: 0,
    },
  };
}

export function jobForOriginalResult(
  jobs: RelationshipJob[],
  original: Extract<FindingOriginal, { kind: "result" }>,
) {
  if (!original.input_id || !original.content_result_id) return undefined;
  return jobs.find(job =>
    job.result_handle === original.id &&
    job.input_id === original.input_id &&
    job.content_result_id === original.content_result_id
  );
}

export async function resolveWorkspaceJob(
  research: string,
  jobs: RelationshipJob[],
  target: Extract<WorkspaceDestination, { kind: "job" }>,
) {
  const job = jobs.find(item => item.id === target.id && (!target.resultId || item.result_handle === target.resultId))
    ?? await relationshipApi.job(research, target.id);
  if (target.resultId && job.result_handle !== target.resultId)
    throw new Error("这次运行当前可读的结果与原引用不同。");
  return job;
}

export async function resolveOriginalResult(
  research: string,
  original: Extract<FindingOriginal, { kind: "result" }>,
): Promise<ReadingPosition> {
  const { id } = original;
  const { input_job_id, input_id, content_result_id } = await workspaceApi.historySource(research, "result", id);
  if (
    typeof input_job_id !== "string" ||
    typeof input_id !== "string" ||
    typeof content_result_id !== "string" ||
    (original.input_id != null && original.input_id !== input_id) ||
    (original.content_result_id != null && original.content_result_id !== content_result_id)
  )
    throw new Error("原分析结果缺少保存的输入或结果身份。");
  const result = await relationshipApi.result(research, id, input_id, content_result_id);
  if (
    result.id !== id ||
    result.input_job_id !== input_job_id ||
    result.value.input.input_id !== input_id ||
    result.value.result_id !== content_result_id
  )
    throw new Error("读取的结果与原判断所引用的结果身份不一致。");

  return {
    kind: "relationship",
    focus: {
      analysis_contract: result.value.input.contract,
      analysis_plan: result.plan.id,
      analysis_revision: result.plan.revision,
      analysis_input_job: input_job_id,
      analysis_input_id: input_id,
      analysis_result: id,
      analysis_content_result_id: content_result_id,
    },
    mode: "result",
    offset: 0,
    limit: 20,
    scroll: 0,
  };
}
