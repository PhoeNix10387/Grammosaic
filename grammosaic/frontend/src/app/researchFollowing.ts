import { useRef } from "react";
import {
  candidateGroupsForTask,
  type Task,
} from "../features/assistant/taskState";
import type { ReadingPosition } from "../features/sources/evidenceNavigation";
import type { CodeRunSummary } from "../shared/api/code";
import type { VisualizationSummary } from "../shared/api/visualizations";
import type { PathTarget, ResearchAnalysis, ResearchObjectReference } from "../shared/api/workspace";

type Presentation = {
  /** Stable across explicit replacements of the same saved presentation. */
  key: string;
  title: string;
  presentedAt: string;
  /** Only an explicit saved association; independent products have no owner. */
  analysisId?: string;
};

export type ResearchFollowingTarget = Presentation &
  (
    | {
        kind: "code";
        position: Extract<ReadingPosition, { kind: "code" }>;
      }
    | {
        kind: "domain";
        position: Extract<ReadingPosition, { kind: "visualization" }>;
      }
    | { kind: "candidates"; taskId: string; groupId: string }
    | { kind: "coverage"; taskId: string }
  );

export type ResearchFollowingInput = {
  researchId: string;
  analyses: readonly ResearchAnalysis[];
  tasks: readonly Task[];
  codeRuns: readonly CodeRunSummary[];
  visualizations: readonly VisualizationSummary[];
  /** First observation of a newly appearing group, recorded once by the caller. */
  candidateFirstSeenAt?: Readonly<Record<string, string>>;
};

/** A product can reach its inventory one poll after its owning turn finishes. */
export function turnOwnsPresentation(
  task: Task,
  target: ResearchFollowingTarget,
): boolean {
  if (target.kind === "coverage" || target.kind === "candidates") return target.taskId === task.id;
  return Boolean(task.products?.some(({ target: product }) => productMatchesPresentation(product, target)));
}

export function productMatchesPresentation(
  product: PathTarget, target: ResearchFollowingTarget,
): boolean {
  switch (target.kind) {
    case "code":
      return product.kind === "code" && product.id === target.position.run_id &&
        (!product.artifact_name || product.artifact_name === target.position.artifact_name);
    case "domain": return product.kind === "visualization" && product.id === target.position.visualization_id;
    default: return false;
  }
}

/** A selection within an artifact still counts as viewing that artifact. */
export function deliveredReading(
  product: PathTarget | undefined, reading?: ResearchObjectReference | null,
) {
  if (!product || !reading) return false;
  switch (reading.kind) {
    case "report":
      return product.kind === "report" && reading.report_id === product.id;
    case "code":
      return product.kind === "code" && reading.run_id === product.id &&
        !!product.artifact_name && reading.artifact_name === product.artifact_name;
    case "visualization":
      return product.kind === "visualization" && reading.visualization_id === product.id;
    default:
      return false;
  }
}

const activeStatuses = new Set<Task["status"]>(["queued", "running", "stopping"]);
const turnKey = (task: Task) => task.id + ":" + task.generation;

export function useTurnDelivery(research: string, tasks: readonly Task[]) {
  const visit = useRef({ research, opened: Date.now(), active: new Set<string>() });
  if (visit.current.research !== research)
    visit.current = { research, opened: Date.now(), active: new Set() };

  const turns = tasks.filter((task) => task.research_id === research && !task.worker);
  const active = turns.filter((task) => activeStatuses.has(task.status));
  for (const task of active) visit.current.active.add(turnKey(task));
  const finished = turns
    .filter(
      (task) =>
        task.status === "succeeded" &&
        task.result?.disposition !== "wait_background" &&
        task.result?.disposition !== "blocked" &&
        !task.result?.report_review_wait &&
        // Closing work that was fulfilled, stopped or superseded is not another delivery.
        (!task.work_resolution || task.work_resolution.generation !== task.generation),
    )
    .sort((a, b) => time(b.updated_at) - time(a.updated_at));

  const turn = finished[0];
  const current =
    turn && (visit.current.active.has(turnKey(turn)) || time(turn.created_at) >= visit.current.opened);
  // Inherited activities and older products do not turn a read-only answer into new progress.
  const progress = turn && !turn.result?.discussion_only;
  const arrival =
    current && progress
      ? {
          taskId: turn.id,
        }
      : undefined;
  const working = active.at(-1);
  return {
    arrival,
    latestTurn: turn,
    working,
    opened: visit.current.opened,
    replyKey: current ? turnKey(turn) : undefined,
    turnKey: working ? turnKey(working) : turn && turnKey(turn),
  };
}

type SavedTarget = {
  target: ResearchFollowingTarget;
  replaces?: string;
  primary?: boolean;
};

function time(value: string) {
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

/**
 * Read the existing inventory only. A tool receipt or a changing run status is
 * not a new presentation. Candidate groups have no saved publication timestamp;
 * a caller may supply their first observation time without using tool updates.
 */
export function selectResearchFollowingTargets({
  researchId,
  analyses,
  tasks,
  codeRuns,
  visualizations,
  candidateFirstSeenAt,
}: ResearchFollowingInput): ResearchFollowingTarget[] {
  const saved: SavedTarget[] = [];
  const owner = (
    field:
      | "code_run_ids"
      | "visualization_ids",
    id: string,
  ) => analyses.find((analysis) => analysis[field]?.includes(id))?.id;
  const codeKey = (run: string, artifact: string) =>
    `code:${JSON.stringify([run, artifact])}`;
  const tableLinks = new Map<string, string>();
  for (const task of tasks) {
    if (task.research_id !== researchId || task.worker) continue;
    for (const { label, target } of task.products ?? []) {
      if (target.kind === "code" && target.artifact_name)
        tableLinks.set(codeKey(target.id, target.artifact_name), label);
    }
  }

  for (const run of codeRuns) {
    if (run.research_id !== researchId || run.status !== "succeeded") continue;
    const artifacts = run.artifacts ?? [];
    // view metadata is attached by the server only after validating the saved
    // manifest and its real sources. Raw JSON/CSV/HTML is not a native view.
    const views = artifacts.filter((artifact) => artifact.view);
    let readable = views.length
      ? views
      : artifacts.filter((artifact) =>
          artifact.media_type.startsWith("image/") || !!artifact.pairing_counts,
        );
    if (!readable.length) {
      // Multiple saved tables have no declared primary. Leave their choices in the discussion.
      const tables = artifacts.filter(artifact =>
        artifact.media_type === "text/csv" && tableLinks.has(codeKey(run.id, artifact.name)),
      );
      if (tables.length === 1) readable = tables;
    }
    for (const artifact of readable) {
      const replaces = artifact.view?.replaces;
      saved.push({
        target: {
          kind: "code",
          key: codeKey(run.id, artifact.name),
          title: artifact.view?.title || tableLinks.get(codeKey(run.id, artifact.name)) || run.title,
          presentedAt: artifact.created_at ?? run.finished_at ?? run.created_at,
          analysisId: run.analysis_id ?? owner("code_run_ids", run.id),
          position: {
            kind: "code",
            run_id: run.id,
            artifact_name: artifact.name,
            scroll: 0,
          },
        },
        primary: artifact.view?.primary,
        replaces: replaces
          ? codeKey(replaces.run_id, replaces.artifact_name)
          : undefined,
      });
    }
  }
  for (const visualization of visualizations) {
    if (visualization.research_id !== researchId) continue;
    saved.push({
      target: {
        kind: "domain",
        key: `domain:${visualization.id}`,
        title: visualization.title,
        presentedAt: visualization.created_at,
        analysisId: owner("visualization_ids", visualization.id),
        position: {
          kind: "visualization",
          visualization_id: visualization.id,
          reading: visualization.view,
          scroll: 0,
        },
      },
      replaces: visualization.replaces
        ? `domain:${visualization.replaces}`
        : undefined,
    });
  }
  const byKey = new Map(saved.map((item) => [item.target.key, item]));
  const familyKey = (item: SavedTarget) => {
    let current = item;
    const visited = new Set<string>();
    while (current.replaces && !visited.has(current.target.key)) {
      visited.add(current.target.key);
      const previous = byKey.get(current.replaces);
      if (!previous || previous.target.analysisId !== item.target.analysisId)
        break;
      current = previous;
    }
    return current.target.key;
  };
  const ordered = saved.sort(
    (a, b) =>
      time(b.target.presentedAt) - time(a.target.presentedAt) ||
      Number(!!b.primary) - Number(!!a.primary) ||
      a.target.key.localeCompare(b.target.key),
  );
  const presentations = new Map<string, ResearchFollowingTarget>();
  for (const item of ordered) {
    const key = familyKey(item);
    if (!presentations.has(key))
      presentations.set(key, { ...item.target, key });
  }

  const candidates = new Map<string, ResearchFollowingTarget>();
  const searches = tasks
    .filter((task) => task.research_id === researchId)
    .sort((a, b) => time(b.created_at) - time(a.created_at));
  for (const task of searches) {
    if (task.status === "succeeded" && task.result?.sample_coverage?.rows.length) {
      const key = "coverage:" + task.id;
      presentations.set(key, {kind: "coverage", key, taskId: task.id, title: "共同样本", presentedAt: task.created_at});
    }
    for (const group of candidateGroupsForTask(task)) {
      if (!group.candidates.length) continue;
      const key = `candidates:${group.branch.id}`;
      if (!candidates.has(key))
        candidates.set(key, {
          kind: "candidates",
          key,
          title: group.branch.concept,
          presentedAt: candidateFirstSeenAt?.[key] ?? task.created_at,
          taskId: task.id,
          groupId: group.branch.id,
        });
    }
  }
  // Sort stably so the declared primary view remains first on a shared run time.
  return [...presentations.values(), ...candidates.values()].sort(
    (a, b) => time(b.presentedAt) - time(a.presentedAt),
  );
}
