import type {
  NavigationOut,
  NavigationRequest,
} from "../../shared/api/navigation";
import type { Study } from "../../shared/study";
import type { ResearchAnalysis } from "../../shared/api/workspace";

export type ReadingPosition = NonNullable<NavigationOut["target"]>;
export type EvidenceNavigation = (value: NavigationOut) => void;
export function analysisForReading(
  analyses: ResearchAnalysis[],
  target: ReadingPosition,
) {
  if (target.kind === "code")
    return analyses.find((a) => a.code_run_ids?.includes(target.run_id));
  if (target.kind === "visualization")
    return analyses.find((a) =>
      a.visualization_ids?.includes(target.visualization_id),
    );
  return undefined;
}
function comparable(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(comparable);
  if (!value || typeof value !== "object") return value;
  return Object.fromEntries(
    Object.entries(value)
      .filter(([, item]) => item !== null && item !== undefined)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([key, item]) => [key, comparable(item)]),
  );
}
export function validateNavigation(
  value: NavigationOut,
  research: string,
  body: NavigationRequest,
) {
  if (
    value.version !== "owned-reference-navigation-v1" ||
    value.research_id !== research ||
    value.task_id !== body.task_id ||
    value.reference !== body.reference
  )
    throw new Error("原引用导航身份或版本不一致；请重新读取原任务引用。");
  if (value.status === "unknown")
    throw new Error(`原引用目标不可解析：${value.reason ?? "unknown"}`);
  if (value.status !== "resolved" || !value.target)
    throw new Error("原引用缺少可用目标，无法打开。");
  if (
    (value.target.kind === "source" ||
      value.target.kind === "reference") &&
    value.target.task_id !== body.task_id
  )
    throw new Error("导航目标不属于原任务。");
  if (
    body.return_to &&
    JSON.stringify(comparable(value.return_to)) !==
      JSON.stringify(comparable(body.return_to))
  )
    throw new Error("原返回位置不一致；请重新读取。");
}
export function applyNavigation(study: Study, value: NavigationOut) {
  if (value.target) applyReadingPosition(study, value.target);
}
export function applyReadingPosition(study: Study, target: ReadingPosition) {
  const owner = analysisForReading(study.server.analyses ?? [], target);
  const analysis = owner
    ? {
        active_analysis_id: owner.id,
        analysis_section: "results" as const,
        open_analysis_ids: [
          ...new Set([...(study.context.open_analysis_ids ?? []), owner.id]),
        ],
      }
    : {};
  if (target.kind === "visualization") {
    study.updateContext({ center: "analysis", ...analysis, code_reading: null });
    return;
  }
  if (target.kind === "code") {
    study.updateContext({
      center: "analysis",
      ...analysis,
      code_reading: {
        run_id: target.run_id,
        artifact_name: target.artifact_name ?? null,
        row_indices: target.row_indices ?? null,
        selection_ids: target.selection_ids ?? null,
        ...(target.member_focus && {member_focus:target.member_focus}),
      },
    });
    return;
  }
  if (target.kind === "reference") {
    study.updateContext({
      center:
        study.context.center === "source"
          ? (study.context.reader_return ?? "overview")
          : study.context.center,
      inspector: "assistant",
      inspector_collapsed: false,
    });
  }
  if (target.kind === "source") {
    // The strict persisted SourcePosition retains the original task and reference.
    const { document_id, release, identity, mode, page, zoom, scroll, offset } =
      target;
    study.updateContext({
      center: "source",
      reader_return:
        study.context.center === "source"
          ? study.context.reader_return
          : study.context.center,
      reader: {
        document_id,
        release,
        identity,
        mode,
        page,
        zoom,
        scroll,
        offset,
      },
    });
  }
}
