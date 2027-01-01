import type {
  InquiryContent,
  InquiryItem,
  InquiryOverview,
  PathNode,
  PathTarget,
} from "../../shared/api/workspace";
import { codePart, fileReading, readingKey } from "../evidence/codeLocator";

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
export type AnalysisReading = NonNullable<Usage["table"]>;
export type Open = (node: PathNode, questionId?: string) => void;
export type Visit = (target: PathTarget, title: string, questionId?: string) => void;

// Prefer a saved title to repeating the initial message. A particular figure
// can stand for the preview only when it is the one that the reading cites.
export function analysisName(analysis: Analysis, overview: InquiryOverview, fact?: Fact, question?: Branch) {
  const { title, figures } = analysis;
  const owners = branchesOf(overview).filter(q => relations(q, analysis.id).length);
  if (owners.length > 1) {
    if ([overview.interest?.text, overview.title, ...owners.map(q => q.content.text),
        ...(overview.findings ?? []).filter(f => f.analysis_ids.includes(analysis.id)).map(f => f.title)].includes(title)) {
      if (question && fact && position(fact, question.id)) return fact.title;
      return "同一项分析的不同用途";
    }
    return title;
  }
  if (title !== overview.interest?.text && title !== overview.title) return title;
  const cited = citedFigure(analysis, fact);
  if (cited) return cited.title;
  if (fact) return fact.title || "分析依据";
  const only = figures?.length === 1 && !analysis.tables.length && !owners.length;
  return (only ? figures[0].title : analysis.runLabel) || title;
}

export const roles = {
  support: "支持",
  check: "复核",
  limit: "限制解释",
  reference: "比较起点",
  challenge: "提出反例",
  subject: "待解释",
} satisfies Record<NonNullable<Usage["role"]>, string>;

export function sameFile(a: AnalysisReading, b: AnalysisReading) {
  return a.run_id === b.run_id && a.artifact_name === b.artifact_name;
}

export function citedLocations(fact?: Fact) {
  return (fact?.readings ?? []).flatMap((target) => fileReading(target) ?? []);
}

// A whole-chart preview must not stand in for a particular subset, a
// differently weighted reading, or a choice between several cited charts.
export function citedFigure(analysis: Analysis, fact?: Fact) {
  const locations = citedLocations(fact);
  if (locations.some(codePart)) return;
  const matches = analysis.figures?.filter(v => locations.some(t => sameFile(v, t)));
  return matches?.length === 1 ? matches[0] : undefined;
}

export function measurementKey(value: InquiryOverview["measurements"][number]["measurement"]) {
  return JSON.stringify([value.id, value.digest]);
}

export function position(fact: Fact, id?: string) {
  return fact.positions.find((u) => u.question_id === id);
}

/** A use can be current without the researcher having endorsed the interpretation. */
export function findingLabel(
  fact: Pick<Fact, "basis" | "judgment_kind" | "origin">,
  use?: Pick<Fact["positions"][number], "status" | "researcher_confirmed" | "decision">,
) {
  if (use?.status === "pending") return "需复核";
  if (fact.judgment_kind === "hypothesis" && use?.researcher_confirmed)
    return use.decision === "narrow" ? "限定范围的假设，待检验" : "已采用为假设，待检验";
  if (use?.researcher_confirmed)
    return use.decision === "narrow" ? "研究者限定范围" : "研究者已确认";
  if (fact.judgment_kind === "hypothesis") return "待检验的解释";
  if (fact.basis === "program_fact" && fact.judgment_kind !== "interpretation") return "计算结果";
  if (fact.basis === "source" && fact.judgment_kind !== "interpretation") return "原始资料";
  if (fact.origin?.actor === "user") return "研究者提出";
  if (fact.origin?.actor === "assistant")
    return fact.judgment_kind === "interpretation" || fact.basis === "inference" ? "助手提出的解释" : "助手提出";
  return fact.judgment_kind === "observation" ? "观察结果" : "研究判断";
}

export function branchesOf(overview: InquiryOverview) {
  return overview.items.filter((x): x is Branch => x.content.kind === "question");
}

export function relations(branch: Branch, analysis: string) {
  return branch.content.uses?.filter((u) => u.analysis_id === analysis) ?? [];
}

export function relation(branch: Branch, analysis: string) {
  const uses = relations(branch, analysis);
  return uses.length === 1 ? uses[0] : undefined;
}

export function factsOf(overview: InquiryOverview, branch?: Branch) {
  return (overview.findings ?? []).filter((f) =>
    branch ? position(f, branch.id) : !f.positions.length,
  );
}

// Follow only explicitly cited records still applicable in the same question.
function citationChain(fact: Fact, applicable: Fact[]) {
  const chain = new Map([[fact.id, fact]]);
  const byId = new Map(applicable.map((f) => [f.id, f]));
  const pending = [...fact.cited_records];
  while (pending.length) {
    const key = pending.pop()!;
    const next = byId.get(key);
    if (!next || chain.has(key)) continue;
    chain.set(key, next);
    pending.push(...next.cited_records);
  }
  return [...chain.values()];
}

// A described object is not necessarily evidence.
export function basis(fact: Fact, applicable: Fact[]) {
  return new Set(citationChain(fact, applicable).flatMap(f => f.cited_analysis_ids));
}

function includesSelection<T>(cited?: T[] | null, selected?: T[] | null) {
  if (!selected?.length) return !cited?.length;
  if (!cited?.length) return false;
  const ids = new Set(cited);
  return selected.every(id => ids.has(id));
}

// An explicit row may be one of several cited rows. A citation to the whole
// file does not confirm a particular row, mark, or reference population.
function citesUse(cited: AnalysisReading, use: AnalysisReading) {
  if (!sameFile(cited, use)) return false;
  if (cited.member_focus || use.member_focus) return readingKey(cited) === readingKey(use);
  return includesSelection(cited.row_indices, use.row_indices) &&
    includesSelection(cited.selection_ids, use.selection_ids);
}

// Question revisions retain earlier purposes. After a change of scope the
// graph can associate them with its displayed finding only via that finding's
// own citations. The full list remains available in the analysis dossier.
function scopedEvidence(q: Branch, facts: Fact[], live: Fact[]) {
  const limited = (f: Fact) => position(f, q.id)?.scope_limit;
  const argumentsHere = facts.length && position(facts[0], q.id)?.argument_roles?.length;
  if (!argumentsHere && !q.clarification && !live.some(limited) && live.length === facts.length) return;
  const active = live.filter(f => !limited(f) && f.judgment_kind !== "hypothesis");
  const lead = facts[0];
  const cited = active.includes(lead) ? citationChain(lead, active) : [];
  const sources = cited.flatMap(citedLocations);
  const other = new Set<Usage>();
  const matches = new Map<string, Usage>();
  for (const use of q.content.uses ?? []) {
    const { role, table } = use;
    // A question-level purpose cannot identify the role of an individual
    // selection in this judgment. Keep that purpose in the analysis dossier.
    if (argumentsHere && (role === "support" || role === "challenge" || role === "limit")) {
      other.add(use);
    } else if (!sources.length) {
      if (role === "support" || role === "challenge") other.add(use);
    } else if (!table || !sources.some(source => citesUse(source, table))) {
      other.add(use);
    } else {
      // A location alone cannot select between different roles for the
      // same rows. Keep both in the dossier and link the citation directly.
      const key = readingKey(table);
      const peer = matches.get(key);
      if (peer && peer.role !== role) other.add(peer).add(use);
      else matches.set(key, use);
    }
  }
  return { cited, other };
}

export function analysisQuestions(overview: InquiryOverview, questions = branchesOf(overview)) {
  const readings = questions.map((q) => ({ q, facts: factsOf(overview, q) }));
  // A synthesis can cite additional work without moving that work into each
  // participating branch. An explicit question use takes precedence over placement.
  const declared = new Set(questions.flatMap((q) => q.content.uses?.map((u) => u.analysis_id) ?? []));
  const owns = (q: Branch, facts: Fact[], id: string) =>
    !!relations(q, id).length ||
    facts.some(f => position(f, q.id)?.argument_analysis_ids?.includes(id)) ||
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
  const ordered = (branches.length ? branches : [current])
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
          Number(!!position(a, q?.id)?.scope_limit) - Number(!!position(b, q?.id)?.scope_limit) ||
          Number(b.basis === "inference") - Number(a.basis === "inference") ||
          Number(a.basis === "source") - Number(b.basis === "source") ||
          (focused ? Number(a.positions.length > 1) - Number(b.positions.length > 1) : 0) ||
          Number(basis(b, live).size > 1) - Number(basis(a, live).size > 1) ||
          Number(b.judgment_kind === "interpretation") - Number(a.judgment_kind === "interpretation"),
      );
      return { q, facts: ranked, live, scopeLinks: q && scopedEvidence(q, ranked, live) };
    });
  const groups = ordered.filter(g => g.facts.length && (!focused || g.q === current));
  const placements = analysisQuestions(overview, questions);
  const allCards = overview.analyses
    .map((analysis) => {
      const all = placements.get(analysis.id)!;
      const here = all.filter(({ q }) => branches.includes(q));
      const center =
        here.reduce((sum, item) => sum + branches.indexOf(item.q), 0) / Math.max(1, here.length);
      const owner = here.find((item) => item.q === current);
      const scoped = owner ?? here[0];
      const reading = (group?: typeof scoped) => {
        const scope = ordered.find(g => g.q === group?.q)?.scopeLinks;
        const declared = group ? relations(group.q, analysis.id) : [];
        const purposes = declared.filter(u => !scope?.other.has(u));
        const other = declared.filter(u => scope?.other.has(u));
        const usage = purposes.length === 1 ? purposes[0] : undefined;
        const locations = purposes.flatMap(u => u.table ? [u.table] : []);
        const eligible = (scope?.cited ?? group?.facts ?? factsOf(overview)).filter(
          (f) =>
            f.analysis_ids.length === 1 &&
            f.analysis_ids[0] === analysis.id &&
            position(f, group?.q.id)?.status !== "pending" &&
            f.judgment_kind !== "hypothesis",
        );
        // Keep the purpose's actual selection. An unrelated whole figure
        // or a different row of the same table cannot label this reading.
        const scoped = locations.length ? eligible.filter(f => citedLocations(f).some(c =>
          locations.some(t => readingKey(t) === readingKey(c)))) : eligible;
        // A finding on the shared analysis can still have no file citation of
        // its own. It can supply a statement, never a substitute file.
        const unlocated = !scoped.length && eligible.length === 1 && !eligible[0].readings?.length;
        const fact = scoped.find(f => f.id === revealFact) ??
          eligible.find(f => f === scope?.cited[0]) ??
          (scoped.length === 1 ? scoped[0] : unlocated ? eligible[0] : undefined);
        return { question: group?.q, usage, purposes, other, locations, fact };
      };
      const uses = here.map(reading);
      const first = uses[0];
      // Do not present one question's evidence as the reading for all questions.
      const distinct = uses.some((u) =>
        u.fact?.id !== first.fact?.id ||
        (u !== first && (u.other.length > 0 || first.other.length > 0)) ||
        u.locations.length !== first.locations.length ||
        u.locations.some((t, i) => readingKey(t) !== readingKey(first.locations[i])),
      );
      const currentReading = uses.find(u => u.question === scoped?.q) ?? reading(scoped);
      return {
        analysis,
        all,
        here,
        center,
        usage: currentReading.usage,
        reading: currentReading,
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
  const shared =
    groups.length === branches.length &&
    groups.length > 1 &&
    groups.every((g) => g.facts[0].id === groups[0].facts[0].id && g.live.includes(g.facts[0]));
  // One local observation can be a reference for one question and a check for another.
  // Keep the source singular. Its application belongs to the question.
  const applications = groups.map(({ q, facts, live, scopeLinks }) => {
    const fact = facts[0];
    if (
      !q ||
      !live.includes(fact) ||
      position(fact, q.id)?.argument_roles?.length ||
      fact.judgment_kind === "hypothesis" ||
      fact.judgment_kind === "interpretation"
    )
      return;
    const sources = [...basis(fact, scopeLinks?.cited ?? live)];
    if (sources.length !== 1) return;
    const declared = relation(q, sources[0]);
    const use = declared && !scopeLinks?.other.has(declared) ? declared : undefined;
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
  const scopes = groups.map(g => position(g.facts[0], g.q?.id));
  const common = shared && samePurpose && applications.every((s) => s?.reason === applications[0]?.reason) &&
    // Even identical role labels may refer to different observations.
    scopes.every(use => !use?.argument_roles?.length && use?.researcher_confirmed === scopes[0]?.researcher_confirmed &&
      use?.scope_limit === scopes[0]?.scope_limit && use?.scope_basis === scopes[0]?.scope_basis);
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
