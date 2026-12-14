import { useMemo, useState } from "react";
import type { InquiryOverview } from "../../shared/api/workspace";
import { analysisName, analysisQuestions, branchesOf, factsOf, position } from "./inquiryLayout";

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

function ordered(values: unknown[]) {
  return values
    .map((item) => JSON.stringify(item))
    .sort()
    .join("\n");
}

// Ignore volatile timestamps, ordering and editor-only versions. Each use of a
// shared judgment belongs to its question, including its review status.
function snapshot(graph: InquiryOverview) {
  const branches = branchesOf(graph);
  const questions = new Map(
    branches.map((q) => [
      q.id,
      {
        text: q.content.text,
        clarification: q.clarification,
        links: ordered(
          (q.content.uses ?? []).map((use) => [
            use.analysis_id,
            use.role,
            use.purpose,
            use.table?.run_id,
            use.table?.artifact_name,
          ]),
        ),
        concepts: ordered(q.content.concept_ids ?? []),
        related: ordered(q.content.related_ids ?? []),
      },
    ]),
  );
  const owners = analysisQuestions(graph, branches);
  const analyses = new Map(
    graph.analyses.map((a) => [
      a.id,
      {
        name: analysisName(a, graph),
        files: ordered([...a.tables, ...(a.figures ?? [])].map((f) => [f.run_id, f.artifact_name])),
        question: owners.get(a.id)?.[0]?.q.id,
      },
    ]),
  );
  const judgments = new Map(
    (branches.length ? branches : [undefined]).map((q) => {
      const facts = factsOf(graph, q);
      return [
        q?.id,
        new Map(
          facts.map((f) => {
            const use = position(f, q?.id);
            return [
              f.id,
              {
                statement: f.statement,
                signature: JSON.stringify([
                  f.statement,
                  f.qualification,
                  use?.decision,
                  use?.reason,
                  use?.status,
                ]),
                pending: use?.status === "pending",
              },
            ];
          }),
        ),
      ];
    }),
  );
  const reports = new Map(graph.reports?.map((r) => [r.id, r.title]));
  return { questions, analyses, judgments, reports };
}

type Snapshot = ReturnType<typeof snapshot>;

function compare(old: Snapshot, next: Snapshot): GraphChange[] {
  const changes: GraphChange[] = [];
  for (const [question, value] of next.questions) {
    const prev = old.questions.get(question);
    const label = !prev
      ? "新增问题"
      : prev.text !== value.text || prev.clarification !== value.clarification
        ? "问题已修改"
        : prev.links !== value.links || prev.concepts !== value.concepts || prev.related !== value.related
          ? "关联已调整"
          : undefined;
    if (label) changes.push({ kind: "question", question, title: value.text, label });
  }
  for (const [analysis, value] of next.analyses) {
    const prev = old.analyses.get(analysis);
    if (!prev || prev.files !== value.files)
      changes.push({
        kind: "analysis",
        analysis,
        question: value.question,
        title: value.name,
        label: prev ? "分析已更新" : "新增分析",
      });
  }
  for (const [question, uses] of next.judgments) {
    const prev = old.judgments.get(question);
    // When grouping starts, an unassigned finding hasn't been retracted.
    if (!question && old.questions.size) continue;
    const changed = Array.from(uses).filter(([id, use]) => prev?.get(id)?.signature !== use.signature);
    const removed = prev && Array.from(prev.keys()).some((id) => !uses.has(id));
    const title = (question && next.questions.get(question)?.text) || "研究判断";
    // A single question can gain a new observation while a different
    // interpretation is challenged. Neither can lend its status to the other.
    const pending = changed.filter(([, value]) => value.pending).map(([id]) => id);
    if (pending.length)
      changes.push({
        kind: "judgment",
        question,
        title,
        label: "判断待复核",
        records: pending,
        statement: uses.get(pending[0])?.statement,
        review: true,
      });
    const current = changed.filter(([, value]) => !value.pending).map(([id]) => id);
    if (current.length || removed) {
      const label = !current.length
        ? "判断已移出"
        : removed || current.some((id) => prev?.has(id))
          ? "判断已修订"
          : "新增判断";
      changes.push({
        kind: "judgment", question, title, label, records: current, review: false,
        statement: uses.get(current[0])?.statement,
      });
    }
  }
  for (const [report, title] of next.reports) {
    if (!old.reports.has(report)) changes.push({ kind: "report", label: "报告已完成", report, title });
  }
  return changes;
}

export function graphChanges(before: InquiryOverview, after: InquiryOverview) {
  return compare(snapshot(before), snapshot(after));
}

// Only a session-local comparison. Never persist a second history, infer
// progress from task completion, or use the opening inventory as a change.
export function useGraphChanges(
  research: string,
  graph: InquiryOverview | null | undefined,
  turn?: string,
) {
  const next = useMemo(() => graph && snapshot(graph), [graph]);
  const [state, set] = useState<{
    research: string;
    base?: Snapshot;
    seen?: Snapshot;
    turn?: string;
    changes: GraphChange[];
  }>({ research, changes: [] });
  if (state.research !== research) set({ research, changes: [] });
  else if (next && next !== state.seen) {
    const base = state.turn === turn ? state.base : state.seen;
    const changes = base ? compare(base, next) : [];
    set({ research, base: base ?? next, seen: next, turn, changes });
  }
  return { changes: state.changes, clear: () => set({ ...state, base: state.seen, changes: [] }) };
}
