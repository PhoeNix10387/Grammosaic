import type { HistorySource, HistoryTurn, TurnNote } from "../../shared/api/workspace";
import { type Catalog, savedWork, workKey } from "./activityWork";
import { productNode, sourceKey } from "./researchHistoryProjection";

export const noteNames = {
  question: "研究问题",
  clarify: "问题澄清",
  adopt: "采用条件",
  apply: "采用判断",
  correct_fact: "事实纠正",
  challenge: "提出异议",
  retain: "复核后保留",
  narrow: "限定适用范围",
  revise: "修订判断",
  coexist: "并列解释",
  withdraw: "撤回判断",
  finding: "研究判断",
  reason: "方法与理由",
  expert_guidance: "专家意见",
} satisfies Record<TurnNote["kind"], string>;

export function noteLabel(note: TurnNote) {
  if (note.actor === "user" && ["correct_fact", "clarify", "revise", "narrow"].includes(note.kind))
    return "专家纠正";
  if (note.kind === "expert_guidance" && note.previous_id)
    return note.status === "history" ? "专家意见" : "专家修订";
  return noteNames[note.kind];
}
export const researcher = (s: HistorySource) =>
  s.ref.kind === "message" && s.details?.event_kind === "message";
export const day = (at?: string | null) =>
  at
    ? new Date(at).toLocaleDateString("zh-CN", {
        year: "numeric",
        month: "long",
        day: "numeric",
      })
    : "日期未记录";
export const time = (at?: string | null) =>
  at ? new Date(at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false }) : "";

export function turnParts(turn: HistoryTurn) {
  const sources = turn.sources ?? [];
  const messages = sources.filter((s) => s.ref.kind === "message");
  const products = sources.filter((s) => s.ref.kind !== "message");
  const question = messages.find(researcher);
  const notes = turn.notes ?? [];
  const judgments = notes.filter((n) => n.kind === "apply" || n.kind === "finding");
  const reasons = notes.filter((n) => n.kind === "reason");
  const changes = notes.filter((n) => !["reason", "apply", "finding", "question"].includes(n.kind));
  const issues = notes.filter((n) => n.kind === "question");
  const corrections = changes.filter(
    (n) => n.kind === "clarify" || n.kind === "correct_fact" || n.kind === "expert_guidance",
  );
  const lead = corrections[0] ?? changes[0];
  const report = products.some((s) => s.ref.kind === "report");
  const analyses = products.filter((s) =>
    ["analysis", "code", "result", "visualization"].includes(s.ref.kind),
  );
  const labels = [
    ...(lead ? [noteLabel(lead)] : []),
    ...(report ? ["报告交付"] : []),
    ...(analyses.length ? [analyses.every((s) => s.status === "failed") ? "分析未完成" : "分析成果"] : []),
  ];
  const alternative = issues[0] ?? judgments[0] ?? reasons[0];
  if (!labels.length)
    labels.push(alternative ? noteLabel(alternative) : products.length ? "研究成果" : "讨论");
  const main = lead ?? alternative;
  const title =
    question?.excerpt ||
    main?.question_at_time ||
    main?.text ||
    products[0]?.title ||
    messages[0]?.excerpt ||
    labels[0];
  const subtitle = main?.question_at_time ? main.reason || main.text : main?.reason;
  const quoted = !question && !main && !products.length && !!messages[0];
  const alert =
    turn.later?.length ||
    judgments.some(
      (j) =>
        j.status === "history" ||
        j.status === "pending" ||
        j.scopes?.some(
          (u) => (!j.question_id || j.question_id === u.question_id) && u.status !== "current",
        ),
    );
  return {
    messages,
    products,
    question,
    judgments,
    reasons,
    changes,
    issues,
    labels,
    title,
    subtitle,
    quoted,
    alert,
  };
}

// Only the original run and its saved destinations identify a product.
// A discussion that reuses its evidence does not produce a second analysis.
export function destinations(source: HistorySource, catalog?: Catalog, views?: HistoryTurn["views"]) {
  const exact =
    source.ref.kind === "visualization"
      ? (views ?? []).filter((v) => v.target.id === source.ref.id).map((v) => ({ ...v, title: v.label }))
      : (catalog?.items ?? []).filter(
          (item) => item.target.kind === source.ref.kind && item.target.id === source.ref.id,
        );
  const result = new Map(
    exact.map((item) => [
      workKey(item.target),
      { node: savedWork(item.target, item.title), category: item.artifact_category },
    ]),
  );
  const node = productNode(source);
  if (!result.size && node?.target) result.set(workKey(node.target), { node, category: null });
  return Array.from(result.values());
}

export function matchTitle(turn: HistoryTurn) {
  const matches = turn.matches ?? [];
  const source = turn.sources?.find((s) => matches.includes(sourceKey(s.ref)));
  if (source)
    return {
      text: source.excerpt || source.title,
      markdown: source.ref.kind === "message" && !researcher(source),
    };
  const note = turn.notes?.find((n) => matches.includes(n.id));
  return note && { text: note.excerpt || note.text, markdown: false };
}
