import { headingAt } from "./reportNotes";
import type { ProgressReport } from "../../shared/api/report";

type Passage = NonNullable<ProgressReport["affected_passages"]>[string];
type Citation = Passage["citations"][string];
type Link = { key: string; citation: Citation };
type Correction = NonNullable<Passage["evidence_changes"]>[number];
export type ReadingStop = { path: string; status: Passage["status"]; label: string; judgments?: string[] };

export function reviewSummary(stops: ReadingStop[]) {
  const identities = new Set(stops.flatMap(s => s.judgments ?? []));
  if (stops.length > 1 && identities.size && identities.size < stops.length &&
      stops.every(s => s.judgments?.length)) {
    return `${identities.size} 项判断有变化，涉及 ${stops.length} 处`;
  }
  const review = stops.filter(s => s.status === "review").length;
  const missing = stops.filter(s => s.status === "unresolved").length;
  const changed = stops.length - review - missing;
  if (stops.length === 1 && changed) {
    return stops[0].status === "retired" ? "报告引用的判断已撤回" : "报告引用的判断已有修订";
  }
  return [
    review && review + " 处待核对",
    missing && missing + " 处关联待查",
    changed && changed + " 处有后续判断",
  ].filter(Boolean).join("，");
}

const action = {
  review: "核对本段判断",
  unresolved: "查看未能核实的关联",
  retired: "查看撤回说明",
  revised: "查看后续判断",
};

function write(parent: HTMLElement, cls: string, text: string) {
  const node = parent.ownerDocument.createElement("span");
  node.className = cls;
  node.textContent = text;
  parent.append(node);
  return node;
}

// Support dependencies carry the same originating cause ID. Prefer its direct
// wording, and retain distinct objections even when they have the same wording.
function causesOf(links: Link[]) {
  const causes = new Map<string, { text: string; indirect: boolean; links: Link[] }>();
  for (const link of links) {
    for (const cause of link.citation.causes ?? []) {
      const prior = causes.get(cause.id);
      const indirect = cause.kind === "support";
      if (!prior) causes.set(cause.id, { text: cause.reason, indirect, links: [link] });
      else {
        prior.links.push(link);
        if (prior.indirect && !indirect) Object.assign(prior, {text: cause.reason, indirect});
      }
    }
  }
  return Array.from(causes.values());
}

function explain(parent: HTMLElement, links: Link[], canOpen: boolean) {
  const groups = new Map<string, Link[]>();
  for (const link of links) {
    const q = link.citation.question_id ?? "";
    const group = groups.get(q) ?? [];
    group.push(link);
    groups.set(q, group);
  }
  for (const group of groups.values()) {
    const question = group[0].citation.question;
    const section = write(parent, "change-scope", "");
    if (question) write(section, "change-question", question);
    const causes = causesOf(group);
    const notes = new Set<string>();
    for (const cause of causes) {
      const indexes = cause.links.map(link => group.indexOf(link) + 1);
      const label = group.length > 1 && indexes.length < group.length
        ? "涉及第 " + indexes.join("、") + " 项判断　" : "";
      write(section, "change-reason", label + cause.text);
    }
    for (const { citation: c } of group) {
      if (c.unresolved && c.reason) notes.add(c.reason);
    }
    for (const note of notes) write(section, "change-reason", note);
    for (const [index, { key, citation: c }] of group.entries()) {
      const row = write(section, "change-entry", "");
      if (group.length > 1) write(row, "change-number", (index + 1).toString().padStart(2,"0"));
      const text = write(row, "change-reading", "");
      if (c.title) write(text, "change-title", c.title);
      if (!c.retired && !c.unresolved && !c.needs_review && c.summary) {
        write(text, "change-current", "目前的判断　" + c.summary);
      }
      if (c.reason && !c.unresolved && !c.causes?.length && c.reason !== c.summary) {
        write(text, "change-reason", c.reason);
      }
      const label = c.unresolved ? "查看原判断" : c.retired ? "查看撤回记录" :
        c.needs_review ? "查看复核依据" : "查看修订依据";
      if (canOpen) {
        const button = row.ownerDocument.createElement("button");
        button.type = "button";
        button.dataset.judgmentKey = key;
        button.textContent = label;
        if (c.title) button.setAttribute("aria-label",label+"　"+c.title);
        row.append(button);
      } else if (c.retired) write(text, "change-title", "此项判断已撤回");
    }
  }
}

export function passageStart(marker: HTMLElement) {
  const caption = marker.closest("figcaption") ?? marker.closest(".figure-reading")
    ?.closest(".report-figure")?.querySelector("figcaption");
  if (caption) return caption;
  const part = marker.closest(".report-claim, .attachment-block");
  if (part) return part;
  for (let el=marker.previousElementSibling; el; el=el.previousElementSibling) {
    if (el.matches(".report-claim,p,figcaption,h2,h3,figure")) {
      const heading = el.previousElementSibling;
      return heading?.matches("h2,h3") ? heading : el;
    }
    if (el.matches(".reading-change[data-passage]")) break;
  }
  return marker;
}

function labelAt(marker: HTMLElement) {
  const figure = marker.closest("figure, .report-figure");
  const title = figure?.querySelector("figcaption")?.textContent ||
    headingAt(marker);
  return title?.trim() || "正文";
}

/** Address a passage by its saved path, a link by its full key and record.
 * Only a matched marker can be used as a destination. No matching by text. */
export function reportMargins(markers: HTMLElement[], report: ProgressReport, canOpen: boolean) {
  const incoming = new Map<string, Citation>();
  for (const [path, passage] of Object.entries(report.affected_passages ?? {})) {
    for (const [key, citation] of Object.entries(passage.citations)) {
      if (citation.claim_path === path) incoming.set(key, citation);
    }
  }
  const groups = new Map<string, { marker: HTMLElement; entries: Link[] }>();
  const changesByKey = new Map<string, Correction>();
  const links = new Map<string, Citation>();
  for (const marker of markers) {
    const path = marker.dataset.evidencePassage;
    if (path && report.affected_passages?.[path]?.evidence_changes?.length && !groups.has(path)) {
      groups.set(path, { marker, entries: [] });
    }
    const key = marker.dataset.citationKey;
    if (!key || links.has(key)) continue;
    const citation = incoming.get(key);
    if (!citation || citation.record_id !== marker.dataset.citedJudgment) continue;
    links.set(key, citation);
    const group = groups.get(citation.claim_path) ?? { marker, entries: [] };
    group.entries.push({ key, citation });
    groups.set(citation.claim_path, group);
  }
  const changes: ReadingStop[] = [];
  for (const [path, { marker, entries }] of groups) {
    const { status, evidence_changes = [] } = report.affected_passages![path];
    marker.hidden = false;
    marker.className = "reading-change";
    marker.dataset.passage = path;
    marker.dataset.state = status;
    const id = "reading-review-" + changes.length;
    const header = marker.ownerDocument.createElement(canOpen ? "button" : "strong");
    header.textContent = status === "review" && evidence_changes.length ? "核对本段依据" : action[status];
    header.className = "change-toggle";
    if (canOpen) {
      header.setAttribute("type", "button");
      header.setAttribute("aria-expanded", "false");
      header.setAttribute("aria-controls", id);
    }
    marker.append(header);
    const details = write(marker, "change-body", "");
    details.id = id;
    details.hidden = canOpen;
    for (const cause of evidence_changes) {
      const row = write(details, "change-entry", "");
      write(row, "change-reason", cause.reason);
      if (canOpen && cause.source) {
        const button = row.ownerDocument.createElement("button");
        const key = path + ":" + cause.id;
        changesByKey.set(key, cause);
        button.type = "button";
        button.dataset.changeKey = key;
        button.textContent = cause.source.kind === "common_sample" && cause.kind !== "fact"
          ? "查看所引样本" : "查看更正位置";
        row.append(button);
      }
    }
    explain(details, entries, canOpen);
    changes.push({path, status, label:labelAt(marker), judgments: entries.map(({citation}) =>
      JSON.stringify([citation.question_id, citation.record_id]))});
  }
  const unplaced = incoming.size > links.size || Object.entries(report.affected_passages ?? {})
    .some(([path, p]) => p.evidence_changes?.length && !groups.has(path));
  return { changes, links, changesByKey, unplaced };
}
