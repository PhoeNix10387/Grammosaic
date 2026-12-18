import type { InquiryOverview } from "../../shared/api/workspace";
import type { Link } from "./InquiryRoutes";
import {
  position,
  relation,
  roles,
  type Branch,
  type Fact,
  type Card,
  type graphPage,
} from "./inquiryLayout";

export type Reading = NonNullable<Fact["readings"]>[number];
export type Source = { fact: Fact; target: Reading };
export type BasisCard = {
  id: string;
  branch: Branch;
  entries: Source[];
  kind: "sample" | "texts";
};

export function readingsFor(branch: Branch, facts: Fact[]): BasisCard | undefined {
  const own = facts.filter((f) => {
    const use = position(f, branch.id);
    return use && use.status !== "pending" && f.judgment_kind !== "hypothesis";
  });
  const entries = own.flatMap((fact) => (fact.readings ?? []).map((target) => ({ fact, target })));
  const table = entries.find((s) => s.target.kind === "common_sample" && s.fact.basis === "program_fact");
  const texts = entries.filter((s) => s.target.kind === "passage" && s.fact.basis === "source");
  // A citation can have several fragments. A single title in the map goes
  // to its first cited fragment; all fragments remain in the finding.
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
        if (seen.has(s.fact.id)) return false;
        seen.add(s.fact.id);
        return true;
      }),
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
    const targets = new Set(source.entries.map(({ target }) => JSON.stringify(target)));
    for (const q of branches) {
      const cited = overview.findings?.find((f) => {
        const use = position(f, q.id);
        return (
          use &&
          use.status !== "pending" &&
          f.judgment_kind !== "hypothesis" &&
          f.readings?.some((target) => targets.has(JSON.stringify(target)))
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
      routes.push({
        from: q.id,
        to: card.analysis.id,
        highlight: lit && current === q,
        shared: !placed,
        description: cited && position(cited, q.id)?.reason,
        label:
          role && (role === "subject" || role === "reference" || role === "challenge" || role === "limit")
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
