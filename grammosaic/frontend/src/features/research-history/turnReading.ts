import type { HistorySource, HistoryTurn, TurnNote } from "../../shared/api/workspace";
import { type Catalog, savedWork, workKey } from "./activityWork";
import { productNode, sourceKey } from "./researchHistoryProjection";

export const noteNames = {
  question: "研究问题",
  organization: "整理问题依据",
  concept: "研究概念",
  comparison: "保存比较",
  sample_design: "冻结样本方案",
  clarify: "问题澄清",
  adopt: "采用条件",
  apply: "采用判断",
  correct_fact: "事实纠正",
  pairing: "配对决定",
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
  if (note.kind === "organization" && note.links?.length) {
    const removed = note.links.every(link => link.removed);
    if (!removed && note.links.some(link => link.removed)) return "调整问题依据";
    const challenge = note.links.every(link => link.role === "challenge");
    if (removed) return challenge ? "解除反例关联" : "解除关联";
    return challenge ? "关联反例" : "关联依据";
  }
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

// A use can be superseded for one question and remain current for another.
export function useChanged(note: TurnNote, status: "pending" | "history") {
  return note.status === status || !!note.scopes?.some(
    scope => (!note.question_id || note.question_id === scope.question_id) && scope.status === status,
  );
}

export function turnParts(turn: HistoryTurn) {
  const sources = turn.sources ?? [];
  const messages = sources.filter((s) => s.ref.kind === "message");
  const products = sources.filter((s) => s.ref.kind !== "message");
  const question = messages.find(researcher);
  const steps = messages.filter(s => s.details?.event_kind === "model_completed");
  const answers = messages.filter(s => !researcher(s) && s.details?.event_kind !== "model_completed");
  const reply = answers.find(s=>s.ref.id === turn.outcome?.reply_id) ?? answers.at(-1);
  const earlier = messages.filter(s=>s!==question && s!==reply && !steps.includes(s));
  const outcome = turn.outcome?.status;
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
  const saved = products.find(s => s.work_label);
  const analyses = products.filter((s) =>
    ["analysis", "code", "result", "visualization"].includes(s.ref.kind),
  );
  const labels = [
    ...(lead ? [noteLabel(lead)] : []),
    ...(report ? ["报告交付"] : []),
    ...(saved?.work_label && !lead && !report && !analyses.length ? [saved.work_label] : []),
    ...(analyses.length && !lead && !report ? [
      analyses.every((s) => ["failed","stopped","timed_out"].includes(s.status??"")) ? "分析未完成" :
      judgments.some(n=>n.kind==="apply") ? "采用判断" : "分析成果",
    ] : []),
  ];
  const state = outcome && turnState[outcome];
  if (state) labels.unshift(state);
  const alternative = issues[0] ?? judgments[0] ?? reasons[0];
  if (!labels.length)
    labels.push(alternative ? noteLabel(alternative) : products.length ? "研究成果" : "讨论");
  const main = lead ?? (saved ? undefined : alternative);
  // The question filter selects whole turns. A shared save can include
  // materials for other questions, so its first item cannot name the batch.
  const batch = products.length > 1 && products.every(s => s.ref.kind === "material");
  const title =
    question?.excerpt ||
    main?.question_at_time ||
    main?.text ||
    (batch ? "一同保存的 " + products.length + " 项材料" : products[0]?.title) ||
    messages[0]?.excerpt ||
    labels[0];
  const subtitle = main?.question_at_time ? main.reason || main.text : main?.reason || main?.links?.[0]?.purpose;
  const quoted = !question && !main && !products.length && !!messages[0];
  // A decision such as retain can still have a pending use if the source is unreadable.
  const uses = [...judgments, ...changes.filter(n => n.scopes?.length)];
  const pending = uses.some(j => useChanged(j, "pending"));
  const historical = uses.some(j => useChanged(j, "history"));
  const alert = !!turn.later?.length || pending || historical;
  return {
    messages,
    steps,
    reply,
    earlier,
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
    pending,
    historical,
    alert,
  };
}

export const turnState = {
  partial: "部分交付", blocked:"未能交付", interrupted:"已中断", stopped:"已停止",
  input:"等待回应", working:"进行中", waiting:"等待结果",
  superseded:"已被替代", fulfilled:"已由追问完成", delivered:"",discussion:"",
} satisfies Record<NonNullable<HistoryTurn["outcome"]>["status"],string>;

export function turnEvidence(turn:HistoryTurn,catalog?:Catalog){
  const {products} = turnParts(turn);
  const runs = products.filter(s=>s.ref.kind==="code");
  const usable = runs.filter(s=>s.status==="succeeded");
  const figures = usable.flatMap(run=>destinations(run,catalog).flatMap(({node,category})=>{
    const target = node.target;
    if (category!=="figure" || target?.kind!=="code" || !target.artifact_name?.endsWith(".view.json")) return [];
    const cited = run.details?.cited_artifacts;
    return [{run, cited:Array.isArray(cited)&&cited.includes(target.artifact_name),
      figure:{title:node.title,run_id:target.id,artifact_name:target.artifact_name}}];
  }));
  // Pick only a recorded citation or the sole saved figure in this turn.
  // Success, chronology and a similar filename do not establish a citation.
  const cited = figures.filter(f=>f.cited);
  const primary = cited.length===1 ? cited[0] : figures.length===1 ? figures[0] : undefined;
  const result = products.filter(s=>s.ref.kind!=="code" || (runs.length===1 && !primary));
  const alternatives = !primary && runs.length>1 ? (cited.length ? cited : figures) : [];
  return {primary,runs, result, alternatives};
}

// A neighbouring turn about the same analysis is a reading shortcut. Its
// presence alone says nothing about supersession, adoption or comparability.
export function adjacentAnalysis(turn: HistoryTurn, ordered: HistoryTurn[]) {
  const ids = (t:HistoryTurn) => (t.sources??[]).flatMap(s=>{
    const id=s.details?.analysis_id;
    return s.ref.kind==="code" && s.status==="succeeded" && typeof id==="string" ? [id] : [];
  });
  const here = new Set(ids(turn));
  const index=ordered.findIndex(t=>t.id===turn.id);
  if (!here.size || index<0) return {};
  const related=(t:HistoryTurn)=>ids(t).some(id=>here.has(id));
  return { previous: ordered.slice(index+1).find(related), next:ordered.slice(0,index).reverse().find(related) };
}

// Only the original run and its saved destinations identify a product.
// A discussion that reuses its evidence does not produce a second analysis.
export function destinations(source: HistorySource, catalog?: Catalog, views?: HistoryTurn["views"]) {
  if (source.target || source.ref.kind === "report") {
    // Older adoptions and upload selections must not be redirected through
    // a current catalogue entry that shares the same object identity.
    return [{ node: productNode(source)!, category: null }];
  }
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

export function matchTitle(turn: HistoryTurn, query: string) {
  const matches = turn.matches ?? [];
  const source = turn.sources?.find((s) => matches.includes(sourceKey(s.ref)));
  if (source)
    return {
      text: source.excerpt || source.title,
      markdown: source.ref.kind === "message" && !researcher(source),
    };
  const note = turn.notes?.find((n) => matches.includes(n.id));
  if (!note) return;
  const needle = query.toLowerCase();
  const text = [note.excerpt, note.text, note.previous, note.reason, note.qualification, note.question_at_time,
      ...note.links?.flatMap(link => [link.title, link.purpose]) ?? []]
    .find(value => value?.toLowerCase().includes(needle)) || note.text;
  const start = text.toLowerCase().indexOf(needle);
  // The index is two lines wide. Leave room for the match even in a long rationale.
  return { text: start > 16 ? "…" + text.slice(start - 10) : text, markdown: false };
}
