import { useMemo, useState } from "react";
import { fileReading, readingKey } from "../evidence/codeLocator";
import type { InquiryOverview } from "../../shared/api/workspace";
import type { ReadingUpdate } from "../../shared/api/report";
import { editionCaption } from "../report/reportEdition";
import { readerPlaceKey } from "../../shared/readerPlace";
import {
  analysisName,
  analysisQuestions,
  branchesOf,
  factsOf,
  position,
} from "./inquiryLayout";

export type GraphChange = {
  kind: "question" | "analysis" | "judgment" | "report";
  label: string;
  title: string;
  question?: string;
  analysis?: string;
  report?: string;
  statement?: string;
  review?: boolean;
  /** The visible card must actually represent the changed statement. */
  records?: string[];
};

// The reader retains one set of object IDs and short comparison keys. Titles,
// statements, measurements and evidence come from the next live catalog.
export type GraphStamp = {
  research: string;
  questions: Record<string, { wording: string; links: string }>;
  analyses: Record<string, string>;
  judgments: Record<string, Record<string, string>>;
  reports: string[];
};

function ordered(values: unknown[]) {
  return values
    .map((item) => JSON.stringify(item))
    .sort()
    .join("\n");
}

// Ignore volatile timestamps, ordering and editor-only versions. Each use of a
// shared judgment belongs to its question, including its review status.
function snapshot(research: string, graph: InquiryOverview) {
  const branches = branchesOf(graph);
  const questions = Object.fromEntries(
    branches.map((q) => [
      q.id,
      {
        wording: readerPlaceKey(q.content.text, q.clarification),
        links: readerPlaceKey(
          ordered(
            (q.content.uses ?? []).map((use) => [
              use.analysis_id,
              use.role,
              use.purpose,
              use.table && readingKey(use.table),
            ]),
          ),
          ordered(q.content.concept_ids ?? []),
          ordered(q.content.related_ids ?? []),
        ),
      },
    ]),
  );
  const analyses = Object.fromEntries(
    graph.analyses.map((a) => [
      a.id,
      readerPlaceKey(
        ordered(
          [...a.tables, ...(a.figures ?? [])].map((f) => [
            f.run_id,
            f.artifact_name,
          ]),
        ),
      ),
    ]),
  );
  // A mounted sample is not evidence of its use. Compare only cited readings
  // and the observed comparisons, including scope, denominator and weights.
  const evidence = new Map(
    (graph.findings ?? []).map((f) => [
      f.id,
      readerPlaceKey(
        f.statement,
        f.qualification,
        f.judgment_kind,
        f.basis,
        ordered(
          (f.readings ?? []).map((target) => {
            const file = fileReading(target);
            return file ? readingKey(file) : target;
          }),
        ),
        ordered(f.comparisons ?? []),
      ),
    ]),
  );
  const groups = (branches.length ? branches : [undefined]).map((q) => ({
    q,
    facts: factsOf(graph, q),
  }));
  const judgments = Object.fromEntries(
    groups.map(({ q, facts }) => [
      q?.id ?? "",
      Object.fromEntries(
        facts.map((f) => {
          const use = position(f, q?.id);
          return [
            f.id,
            readerPlaceKey(
              evidence.get(f.id),
              use?.decision,
              use?.reason,
              use?.status,
              ...(use?.argument_roles ?? []).slice().sort(),
            ),
          ];
        }),
      ),
    ]),
  );
  const reports = (graph.reports ?? []).map((r) => r.id);
  const stamp: GraphStamp = {
    research,
    questions,
    analyses,
    judgments,
    reports,
  };
  return { graph, branches, groups, stamp };
}

type Snapshot = ReturnType<typeof snapshot>;

function compare(
  old: GraphStamp,
  { graph, branches, groups, stamp }: Snapshot,
): GraphChange[] {
  const changes: GraphChange[] = [];
  for (const { id: question, content } of branches) {
    const value = stamp.questions[question];
    const prev = old.questions[question];
    const label = !prev
      ? "新增问题"
      : prev.wording !== value.wording
        ? "问题已修改"
        : prev.links !== value.links
          ? "关联已调整"
          : undefined;
    if (label)
      changes.push({ kind: "question", question, title: content.text, label });
  }
  const owners = analysisQuestions(graph, branches);
  for (const item of graph.analyses) {
    const analysis = item.id;
    const prev = old.analyses[analysis];
    if (prev !== stamp.analyses[analysis])
      changes.push({
        kind: "analysis",
        analysis,
        question: owners.get(analysis)?.[0]?.q.id,
        title: analysisName(item, graph),
        label: prev ? "分析已更新" : "新增分析",
      });
  }
  for (const { q, facts } of groups) {
    const question = q?.id;
    const prev = old.judgments[question ?? ""];
    const uses = stamp.judgments[question ?? ""];
    // When grouping starts, an unassigned finding hasn't been retracted.
    if (!question && Object.keys(old.questions).length) continue;
    const changed = facts.filter(({ id }) => prev?.[id] !== uses[id]);
    const removed =
      prev && Object.keys(prev).some((id) => !Object.hasOwn(uses, id));
    const title = q?.content.text || "研究判断";
    // A single question can gain a new observation while a different
    // interpretation is challenged. Neither can lend its status to the other.
    const pending = changed.filter(
      (f) => position(f, question)?.status === "pending",
    );
    if (pending.length)
      changes.push({
        kind: "judgment",
        question,
        title,
        label: "判断待复核",
        records: pending.map((f) => f.id),
        statement: pending[0].statement,
        review: true,
      });
    const current = changed.filter(
      (f) => position(f, question)?.status !== "pending",
    );
    if (current.length || removed) {
      const label = !current.length
        ? "判断已移出"
        : removed || current.some(({ id }) => prev && Object.hasOwn(prev, id))
          ? "判断已修订"
          : "新增判断";
      changes.push({
        kind: "judgment",
        question,
        title,
        label,
        records: current.map((f) => f.id),
        review: false,
        statement: current[0]?.statement,
      });
    }
  }
  const ready = new Set(old.reports);
  for (const item of graph.reports ?? []) {
    if (ready.has(item.id)) continue;
    const caption = editionCaption(graph.reports ?? [], item);
    changes.push({
      kind: "report", label: "报告已完成", report: item.id,
      title: [item.title, caption].filter(Boolean).join("　"),
    });
  }
  return changes;
}

export function graphChanges(before: InquiryOverview, after: InquiryOverview) {
  return compare(snapshot("", before).stamp, snapshot("", after));
}

/** A comparison beside the open table/report has a direct link to the
 * new result. Keep unrelated uses of the same evidence in the header. */
export function otherChanges(changes: GraphChange[], shown?: ReadingUpdate[]) {
  if (!shown?.length) return changes;
  return changes.filter((change) => {
    if (change.kind === "report" && change.report)
      return !shown.some((item) => item.after.report_id === change.report);
    if (change.kind !== "judgment" || change.review || !change.records?.length)
      return true;
    return !change.records.every((id) =>
      shown.some(
        (item) =>
          item.question_id === change.question && item.after.record_id === id,
      ),
    );
  });
}

// The latest observed catalog travels with this window's reading position.
// During loading, preserve the previous stamp. A first visit has no baseline.
export function useGraphChanges(
  research: string,
  graph: InquiryOverview | null | undefined,
  turn?: string,
  saved?: GraphStamp,
) {
  const next = useMemo(
    () => graph && snapshot(research, graph),
    [research, graph],
  );
  const previous =
    saved?.research === research &&
    saved.questions &&
    saved.analyses &&
    saved.judgments &&
    Array.isArray(saved.reports)
      ? saved
      : undefined;
  const [state, set] = useState<{
    research: string;
    base?: GraphStamp;
    seen?: GraphStamp;
    turn?: string;
    changes: GraphChange[];
  }>({ research, seen: previous, changes: [] });
  if (state.research !== research)
    set({ research, seen: previous, changes: [] });
  else if (next && next.stamp !== state.seen) {
    // The graph can arrive before the task list. Learning the opening task's
    // ID must not discard the changes just observed against the prior visit.
    const base =
      state.turn && state.turn !== turn
        ? state.seen
        : (state.base ?? state.seen);
    const changes = base ? compare(base, next) : [];
    set({
      research,
      base: base ?? next.stamp,
      seen: next.stamp,
      turn,
      changes,
    });
  }
  return {
    stamp: state.seen,
    changes: state.changes,
    clear: () => set({ ...state, base: state.seen, changes: [] }),
  };
}
