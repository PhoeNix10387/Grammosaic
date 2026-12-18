import type {
  InquiryContent,
  InquiryItem,
  InquiryOverview,
  PathNode,
  PathTarget,
} from "../../shared/api/workspace";

export type Analysis = InquiryOverview["analyses"][number] & { runLabel?: string };
export type Fact = NonNullable<InquiryOverview["findings"]>[number];
export type Contrast = NonNullable<Fact["comparisons"]>[number];
export type Branch = InquiryItem & {
  content: Extract<InquiryContent, { kind: "question" }>;
};
export type Concept = InquiryItem & {
  content: Extract<InquiryContent, { kind: "concept" }>;
};
export type Usage = NonNullable<Branch["content"]["uses"]>[number];
export type Open = (node: PathNode) => void;
export type Visit = (target: PathTarget, title: string) => void;

// Prefer a saved title to repeating the initial message. A particular figure
// can stand for the preview only when it is the one that the reading cites.
export function analysisName(analysis: Analysis, overview: InquiryOverview, fact?: Fact) {
  const { title, figures } = analysis;
  if (title !== overview.interest?.text && title !== overview.title) return title;
  const cited = figures?.find(v => fact?.cited_files.some(([run, file]) =>
    v.run_id === run && v.artifact_name === file));
  if (cited) return cited.title;
  if (fact) return fact.title || "分析依据";
  return figures?.length === 1 ? figures[0].title : analysis.runLabel || title;
}

export const roles = {
  support: "支持",
  check: "复核",
  limit: "限制解释",
  reference: "比较起点",
  challenge: "提出反例",
  subject: "待解释",
} satisfies Record<NonNullable<Usage["role"]>, string>;

export function sameTable(a: Analysis["tables"][number], b: Analysis["tables"][number]) {
  return a.run_id === b.run_id && a.artifact_name === b.artifact_name;
}

export function measurementKey(value: InquiryOverview["measurements"][number]["measurement"]) {
  return JSON.stringify([value.id, value.digest]);
}

export function position(fact: Fact, id?: string) {
  return fact.positions.find((u) => u.question_id === id);
}

export function branchesOf(overview: InquiryOverview) {
  return overview.items.filter((x): x is Branch => x.content.kind === "question");
}

export function relation(branch: Branch, analysis: string) {
  return branch.content.uses?.find((u) => u.analysis_id === analysis);
}

export function factsOf(overview: InquiryOverview, branch?: Branch) {
  return (overview.findings ?? []).filter((f) =>
    branch ? position(f, branch.id) : !f.positions.length,
  );
}

// Keep the original record as the unit of navigation. Never draw a described object as
// support. Citations through an intermediate finding only count in the same scope.
export function basis(fact: Fact, applicable: Fact[]) {
  const seen = new Set([fact.id]);
  const ids = new Set(fact.cited_analysis_ids);
  const byId = new Map(applicable.map((f) => [f.id, f]));
  const pending = [...fact.cited_records];
  while (pending.length) {
    const key = pending.pop()!;
    const next = byId.get(key);
    if (!next || seen.has(key)) continue;
    seen.add(key);
    next.cited_analysis_ids.forEach((id) => ids.add(id));
    pending.push(...next.cited_records);
  }
  return ids;
}

export function analysisQuestions(overview: InquiryOverview, questions = branchesOf(overview)) {
  const readings = questions.map((q) => ({ q, facts: factsOf(overview, q) }));
  // A synthesis can cite additional work without moving that work into each
  // participating branch. An explicit question use takes precedence over placement.
  const declared = new Set(questions.flatMap((q) => q.content.uses?.map((u) => u.analysis_id) ?? []));
  const owns = (q: Branch, facts: Fact[], id: string) =>
    !!relation(q, id) ||
    (!declared.has(id) && facts.some((f) => f.analysis_ids.length === 1 && f.analysis_ids[0] === id));
  return new Map(overview.analyses.map(({ id }) => [id, readings.filter(({ q, facts }) => owns(q, facts, id))]));
}

export function graphPage(
  overview: InquiryOverview,
  selected: string | undefined,
  focused: boolean,
  page: number | undefined,
  width: number,
  revealAnalysis?: string,
  revealFact?: string,
) {
  const questions = branchesOf(overview);
  const current = questions.find((q) => q.id === selected) ?? questions[0];
  const perPage = width < 605 ? 1 : width < 930 ? 2 : 3;
  const count = width < 605 ? 1 : width < 830 ? 2 : 3;
  const start = Math.max(0, Math.floor(questions.indexOf(current) / count) * count);
  const branches = questions.slice(start, start + count);
  const placements = analysisQuestions(overview, questions);
  const allCards = overview.analyses
    .map((analysis) => {
      const all = placements.get(analysis.id)!;
      const here = all.filter(({ q }) => branches.includes(q));
      const center =
        here.reduce((sum, item) => sum + branches.indexOf(item.q), 0) / Math.max(1, here.length);
      const owner = here.find((item) => item.q === current);
      const scoped = owner ?? here[0];
      const usage = scoped && relation(scoped.q, analysis.id);
      const reading = (group?: typeof scoped) => {
        const use = group && relation(group.q, analysis.id);
        const eligible = (group?.facts ?? factsOf(overview)).filter(
          (f) =>
            f.analysis_ids.length === 1 &&
            f.analysis_ids[0] === analysis.id &&
            position(f, group?.q.id)?.status !== "pending" &&
            f.judgment_kind !== "hypothesis",
        );
        // One analysis can answer another question in a different figure or table.
        // Prefer the record that actually cites a figure before naming a figure preview.
        const fact = eligible.find(f => f.id === revealFact)
          ?? eligible.find(f => analysis.figures?.some(v =>
            f.cited_files.some(([r, n]) => v.run_id === r && v.artifact_name === n)))
          ?? eligible.find(f => f.comparisons?.length) ?? eligible[0];
        return { question: group?.q, usage: use, fact };
      };
      const uses = here.map(reading);
      const first = uses[0];
      // Do not present one question's evidence as the reading for all questions.
      const distinct = uses.some(
        (u) =>
          u.fact?.id !== first.fact?.id ||
          u.usage?.table?.run_id !== first.usage?.table?.run_id ||
          u.usage?.table?.artifact_name !== first.usage?.table?.artifact_name,
      );
      return {
        analysis,
        all,
        here,
        center,
        usage,
        reading: reading(scoped),
        uses,
        distinct,
        owner,
        scoped,
      };
    });
  const cards = allCards
    .filter((card) => !questions.length || card.here.length)
    .sort((a, b) => a.center - b.center);

  // Keep shared cards in their slots while the two ends of a comparison are inspected.
  // On denser pages, pin shared work next to a sliding window of the other analyses.
  const pin = cards.length > perPage && perPage > 1 ? cards.find((c) => c.here.length > 1) : undefined;
  const rest = cards.filter((c) => c !== pin);
  const size = perPage - Number(!!pin);
  const pages = Math.max(1, Math.ceil(rest.length / size));
  const firstRelevant = focused ? rest.findIndex((c) => c.owner) : 0;
  const reveal = revealAnalysis ? rest.findIndex(card => card.analysis.id === revealAnalysis) : -1;
  const index = Math.min(pages - 1, Math.max(0, page ?? Math.floor((reveal >= 0 ? reveal : firstRelevant) / size)));
  const visible = rest.slice(index * size, (index + 1) * size);
  if (pin) visible.splice(Math.min(visible.length, Math.floor(perPage / 2)), 0, pin);
  const subjects = focused || branches.length < 2 ? [current] : branches;
  const groups = subjects
    .map((q) => {
      const facts = factsOf(overview, q);
      const live = facts.filter((f) => position(f, q?.id)?.status !== "pending");
      // Put combined interpretations before local observations. Preserve peers and
      // their own scopes; chronological order alone never retires a judgment.
      const ranked = [...facts].sort(
        (a, b) =>
          // Only an explicit visit can elevate a changed judgment. Its true
          // status and the live evidence available for inference stay intact.
          Number(b.id === revealFact) - Number(a.id === revealFact) ||
          Number(live.includes(b)) - Number(live.includes(a)) ||
          Number(a.judgment_kind === "hypothesis") - Number(b.judgment_kind === "hypothesis") ||
          Number(b.basis === "inference") - Number(a.basis === "inference") ||
          Number(a.basis === "source") - Number(b.basis === "source") ||
          (focused ? Number(a.positions.length > 1) - Number(b.positions.length > 1) : 0) ||
          Number(basis(b, live).size > 1) - Number(basis(a, live).size > 1) ||
          Number(b.judgment_kind === "interpretation") - Number(a.judgment_kind === "interpretation"),
      );
      return { q, facts: ranked, live };
    })
    .filter((g) => g.facts.length);
  const shared =
    groups.length === branches.length &&
    groups.length > 1 &&
    groups.every((g) => g.facts[0].id === groups[0].facts[0].id && g.live.includes(g.facts[0]));
  // One local observation can be a reference for one question and a check for another.
  // Keep the source singular. Its application belongs to the question.
  const applications = groups.map(({ q, facts, live }) => {
    const fact = facts[0];
    if (
      !q ||
      !live.includes(fact) ||
      fact.judgment_kind === "hypothesis" ||
      fact.judgment_kind === "interpretation"
    )
      return;
    const sources = [...basis(fact, live)];
    if (sources.length !== 1) return;
    const use = relation(q, sources[0]);
    if (q.clarification && (use?.role === "reference" || use?.role === "limit"))
      return { label: "澄清后的范围", text: q.clarification, clarified: true };
    if (shared) {
      const reason = position(fact, q.id)?.reason;
      const text = use?.purpose || reason;
      if (text)
        return {
          label: use?.role ? roles[use.role] : "本题的用途",
          text,
          reason,
        };
    }
  });
  const samePurpose = applications.every(
    (s) => !s?.clarified && s?.text === applications[0]?.text && s?.label === applications[0]?.label,
  );
  const common =
    shared && samePurpose && applications.every((s) => s?.reason === applications[0]?.reason);
  const displayed = (common ? groups.slice(0, 1) : groups).map((group, i) => {
    const use = applications[i];
    const scope =
      common || !use
        ? undefined
        : samePurpose && use.reason
          ? { label: "用于本题的理由", text: use.reason }
          : use;
    return { ...group, scope };
  });
  return {
    questions,
    current,
    branches,
    allCards,
    cards,
    visible,
    groups,
    displayed,
    common,
    pages,
    perPage,
    index,
    size,
    rest,
  };
}

export type Card = ReturnType<typeof graphPage>["visible"][number];
export type ReadingGroup = ReturnType<typeof graphPage>["groups"][number];
