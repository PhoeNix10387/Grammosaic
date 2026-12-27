import type { InquiryOverview } from "../../shared/api/workspace";
import { researchReferenceKey } from "../../shared/ResearchElement";
import { codePart, codeTarget, fileReading } from "../evidence/codeLocator";
import { savedWork } from "./activityWork";
import type { Link } from "./InquiryRoutes";
import {
  position,
  factsOf,
  relation,
  roles,
  type Branch,
  type Fact,
  type Card,
  type graphPage,
} from "./inquiryLayout";

export type Reading = NonNullable<Fact["readings"]>[number];
type OriginalUse = NonNullable<Branch["content"]["evidence_uses"]>[number];

export function supportsQuestionLink(target: Reading): target is OriginalUse["target"] {
  return ["common_sample", "upload", "passage", "observation", "measurement", "input", "knowledge", "code"].includes(target.kind);
}

const originalName = {
  common_sample: "共同样本", upload: "上传原件", observation: "原始观察", measurement: "测量定义",
  input: "冻结输入", passage: "文献段落", knowledge: "资料原文", code: "计算结果",
} as const;

// This is a projection of the actual links, never an inferred analysis or an adoption.
function citedOriginals(entries: Source[]) {
  const seen = new Set<string>();
  return entries.flatMap(({fact, target}): OriginalUse[] => {
    if (!supportsQuestionLink(target)) return [];
    const key = researchReferenceKey(target);
    if (seen.has(key)) return [];
    seen.add(key);
    return [{target, title: target.artifact_name ?? originalName[target.kind], purpose: fact.title || fact.statement}];
  });
}

export function readingsByPurpose(overview: InquiryOverview, question?: Branch) {
  const named = new Set<string>();
  const links = [];
  for (const use of question?.content.uses ?? []) {
    const analysis = overview.analyses.find(a => a.id === use.analysis_id);
    if (!analysis) continue;
    const table = use.table;
    const target = table ? codeTarget(table) : {kind: "analysis" as const, id: analysis.id};
    if (table) named.add(researchReferenceKey(codeTarget(table)));
    const figure = table && analysis.figures?.find(f => f.run_id === table.run_id && f.artifact_name === table.artifact_name);
    const label = table ? [figure?.title || table.artifact_name, codePart(table)].filter(Boolean).join("　") : "完整分析";
    links.push({node: savedWork(target, use.purpose), label, role: use.role});
  }
  const direct = question?.content.evidence_uses ?? [];
  for (const u of direct) named.add(researchReferenceKey(u.target));
  const other = citedOriginals(factsOf(overview, question)
    .filter(f => !f.analysis_ids.length && f.judgment_kind !== "hypothesis"
      && position(f, question?.id)?.status !== "pending")
    .flatMap(fact => (fact.readings ?? []).map(target => ({fact, target}))));
  for (const use of [...direct, ...other.filter(u => !named.has(researchReferenceKey(u.target)))]) {
    const {target} = use;
    const reading = fileReading(target);
    const node = savedWork(reading ? codeTarget(reading) :
      {kind: "evidence", id: target.id, location: target}, use.purpose);
    const label = [use.title || originalName[target.kind], codePart(target), target.column].filter(Boolean).join("　");
    links.push({node, label, role: use.role});
  }
  return links.map(({node, label, role}, i) => ({
    node, question, key: JSON.stringify([question?.id, node.id, role, i]),
    caption: [role && roles[role], label].filter(Boolean).join("　"),
  }));
}
export type Source = { fact: Fact; target: Reading };
export type BasisCard = {
  id: string;
  branch: Branch;
} & (
  | { kind: "sample" | "texts"; entries: Source[] }
  | { kind: "originals"; entries: OriginalUse[]; cited?: boolean }
);

export function readingsFor(branch: Branch, facts: Fact[]): BasisCard | undefined {
  if (branch.content.evidence_uses?.length) return {
    id: "originals/" + branch.id,
    branch, kind: "originals", entries: branch.content.evidence_uses,
  };
  const own = facts.filter((f) => {
    const use = position(f, branch.id);
    return use && use.status !== "pending" && f.judgment_kind !== "hypothesis";
  });
  const entries = own.flatMap((fact) => (fact.readings ?? []).map((target) => ({ fact, target })));
  const table = entries.find((s) => s.target.kind === "common_sample" && s.fact.basis === "program_fact");
  const texts = entries.filter((s) => s.target.kind === "passage" && s.fact.basis === "source");
  // Several cited fragments of the same source can support one judgment.
  const passages = texts.length ? texts : entries.filter((s) => s.target.kind === "passage");
  const seen = new Set<string>();
  const primary = entries[0];
  const sample = table ?? entries.find((s) => s.target.kind === "common_sample");
  if (sample && (sample === table || !passages.length || primary === sample)) {
    return {
      id: "sample/" + JSON.stringify([sample.target.id, sample.target.sample_reading]),
      branch,
      entries: [sample],
      kind: "sample",
    };
  }
  if (passages.length)
    return {
      id: "texts/" + branch.id,
      branch,
      kind: "texts",
      entries: passages.filter((s) => {
        const location = JSON.stringify([s.fact.id, s.target.id, s.target.version, s.target.pointer]);
        if (seen.has(location)) return false;
        seen.add(location);
        return true;
      }),
    };
  const originals = citedOriginals(entries);
  if (originals.length) return {
    id: "cited/" + branch.id, branch, kind: "originals", entries: originals, cited: true,
  };
}

export function mapEvidence(overview: InquiryOverview, page: ReturnType<typeof graphPage>, lit: boolean) {
  const { current, cards, visible, branches } = page;
  const routes: Link[] = [];
  const readingCards = new Map<string, BasisCard>();
  const cells: { center: number; card?: Card; source?: BasisCard }[] = visible.map((card) => ({
    center: card.center,
    card,
  }));
  // The same sample can be the primary evidence for one branch and a
  // comparison in another. Use the actual cited reading, including its axes.
  branches.forEach((q) => {
    if (cards.some((card) => card.here.some((g) => g.q === q))) return;
    const source = readingsFor(q, overview.findings ?? []);
    if (source && !readingCards.has(source.id)) readingCards.set(source.id, source);
  });
  for (const source of readingCards.values()) {
    if (cells.length >= page.perPage) break;
    cells.push({ center: branches.indexOf(source.branch), source });
    const targets = new Set(source.entries.map(({ target }) => researchReferenceKey(target)));
    for (const q of branches) {
      const cited = overview.findings?.find((f) => {
        const use = position(f, q.id);
        return (
          use &&
          use.status !== "pending" &&
          f.judgment_kind !== "hypothesis" &&
          f.readings?.some((target) => targets.has(researchReferenceKey(target)))
        );
      });
      if (q !== source.branch && !cited) continue;
      routes.push({
        from: q.id,
        to: source.id,
        highlight: lit && current === q,
        shared: q !== source.branch,
        label: q !== source.branch ? "共用" : undefined,
        description: cited && position(cited, q.id)?.reason,
      });
    }
  }
  for (const card of visible) {
    for (const q of branches) {
      const placed = card.here.some((h) => h.q === q);
      const cited = overview.findings?.find((f) => {
        const use = position(f, q.id);
        return (
          use &&
          use.status !== "pending" &&
          f.judgment_kind !== "hypothesis" &&
          f.cited_analysis_ids.includes(card.analysis.id)
        );
      });
      if (!placed && !cited) continue;
      const role = relation(q, card.analysis.id)?.role;
      // When the card already names its use, keep the short link clear.
      const onCard = placed && !card.distinct && !card.reading.fact &&
        (card.here.length === 1 || (!lit && card.here.every(({ q }) => relation(q, card.analysis.id)?.role)));
      routes.push({
        from: q.id,
        to: card.analysis.id,
        highlight: lit && current === q,
        shared: !placed,
        description: cited && position(cited, q.id)?.reason,
        label:
          role && !onCard && (role === "subject" || role === "reference" || role === "challenge" || role === "limit")
            ? roles[role]
            : !placed
              ? "引用"
              : undefined,
      });
    }
  }
  cells.sort((a, b) => a.center - b.center);
  return { routes, cells };
}
