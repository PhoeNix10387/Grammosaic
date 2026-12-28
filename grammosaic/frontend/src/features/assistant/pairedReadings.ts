import type { InquiryOverview, PathTarget } from "../../shared/api/workspace";
import { reportProductLabel } from "../report/reportEdition";
import type { Task } from "./taskState";
import { readingForReference } from "./discussionPosition";

export function linkedWork(question: Task | undefined, tasks: readonly Task[]) {
  const origin = question?.interrupted_work;
  if (!origin) return;
  return tasks.find(
    (other) => other.id === origin.task_id && other.research_id === question.research_id,
  );
}

export function interruptedOriginal(question: Task | undefined, tasks: readonly Task[]) {
  const work = linkedWork(question, tasks);
  return work?.generation === question?.interrupted_work?.generation ? work : undefined;
}

/** Follow only the saved continuation of this exact attempt, never a newer discussion. */
export function interruptedAnswer(question: Task | undefined, tasks: readonly Task[]) {
  let turn = interruptedOriginal(question, tasks);
  if (!turn) return;
  for (const next of tasks.slice(tasks.indexOf(turn) + 1)) {
    if (turn.work_resolution?.generation === turn.generation) return;
    if (turn.result?.disposition !== "wait_background") break;
    if (next.research_id === turn.research_id && !next.worker && next.origin === "host_continuation"
        && next.parent_id === turn.id && next.background_from?.task_id === turn.id
        && next.background_from.generation === turn.generation) {
      turn = next;
    }
  }
  return turn;
}

function targetIdentity(target: PathTarget) {
  return JSON.stringify([target.kind, target.id, target.artifact_name]);
}

/** Only the delivery and its citations determine what belongs beside the answer. */
export function pairedReadings(turn: Task, known?: InquiryOverview["reports"]) {
  if (
    turn.status !== "succeeded" ||
    (turn.work_resolution && turn.work_resolution.generation === turn.generation)
  )
    return [];
  const products = (turn.products ?? []).filter(
    (p) =>
      p.target.kind === "report" ||
      p.target.kind === "visualization" ||
      (p.target.kind === "code" &&
        !!p.target.artifact_name &&
        (p.artifact_category === "figure" || p.artifact_category === "table")),
  );
  const seen = new Map(products.map((p) => [targetIdentity(p.target), p]));
  const links = new Set(Object.values(turn.reply_links ?? {}).map(targetIdentity));
  const unique = [...seen.values()];
  // A report carries its own figures. Supplementary tables remain in the inventory.
  const reports = unique.filter((p) => p.target.kind === "report");
  const figures = unique.filter(
    (p) => p.target.kind === "visualization" || p.artifact_category === "figure",
  );
  const main = reports.length ? reports : figures.length ? figures : unique;
  const cited = main.filter((p) => links.has(targetIdentity(p.target)));
  return (cited.length === 1 ? cited : main).map((p, i) => ({
    ...p,
    noun: p.target.kind === "report" ? "报告" : p.artifact_category === "table" ? "表" : "图",
    title: p.target.kind === "report"
      ? [p.label, reportProductLabel(reports, p.target.id, known)].filter(Boolean).join("　")
      : main.some((other) => other !== p && other.label === p.label)
      ? p.label + "（" + (i + 1) + "）"
      : p.label,
  }));
}

export function questionPosition(question: Task) {
  const readings = question.references.flatMap(({ request }) => readingForReference(request) ?? []);
  const selections = readings.filter(
    (r) => r.kind === "code" && (r.selection_ids?.length || r.row_indices?.length),
  );
  if (selections.length === 1) return selections[0];
  return readings.length === 1 ? readings[0] : readingForReference(question.viewing);
}
