import type { components } from "../shared/api/generated";
import { useObjectRead } from "../shared/useObjectRead";
import { sampleInputLabel, useSampleLinks } from "./TableUses";
import { loadTables, type SavedSample } from "./tableInputs";
import type { MaterialDeskState, MaterialQuestion } from "./useMaterialDesk";

type S = components["schemas"];
type Adoption = S["ContentReference"];
type Links = S["SampleLinks"];

const matches = (a: Adoption, b?: Adoption | null) =>
  !!b && a.id === b.id && a.digest === b.digest;

type Related = {
  id: string;
  title: string;
  labels: Set<string>;
  kind: "analysis" | "run";
  used: boolean;
};

// Work from the actual links. A matching title, a question's current material,
// and an analysis's list of available tables cannot establish a calculation.
export function materialRelations(
  links: Links,
  reference: string | undefined,
  adoption: Adoption | undefined,
  tables: SavedSample[],
  questions: MaterialQuestion[],
) {
  const sources = new Set<string>();
  if (reference) sources.add(reference);
  if (adoption)
    for (const table of tables)
      if (table.columns.some((c) => matches(adoption, c.material?.adoption)))
        sources.add(table.sample_ref);
  const exact = new Set([...sources].map((ref) => ref + "/exact_glottocode"));
  const owners = new Map((links.analyses ?? []).map((a) => [a.analysis_id, a]));
  const found = new Map<string, Related>();
  const highlights = new Map<string, { label: string; used: boolean }>();
  const note = (analysis: S["SampleAnalysis"] | undefined, run: S["SampleRun"] | undefined,
    label: string, used = false) => {
    const id = analysis?.analysis_id ?? run?.run_id;
    if (!id) return;
    const item: Related = found.get(id) ?? {
      id, title: analysis?.title ?? run!.title, labels: new Set<string>(),
      kind: analysis ? "analysis" : "run", used: false,
    };
    item.labels.add(label);
    item.used ||= used;
    found.set(id, item);
  };
  for (const run of links.runs ?? []) {
    const owner = run.analysis_id ? owners.get(run.analysis_id) : undefined;
    const mark = (label: string, input: S["SampleInput"] | S["MaterialRunInput"]) => {
      if ("kind" in input && input.kind === "value") {
        note(owner, run, "引用样本");
        return;
      }
      const used = !!input.outputs?.length;
      let route = label;
      if ("kind" in input) {
        const kind = sampleInputLabel(input);
        if (kind !== "原表") route = kind;
      } else if (input.source) {
        route = "经中间表";
      }
      note(owner, run, used ? route : route + "（仅挂载）", used);
    };
    for (const input of run.inputs) {
      if (sources.has(input.sample_ref)) mark(reference ? "原表" : "经样本表", input);
      else if (exact.has(input.sample_ref)) mark("仅精确匹配", input);
    }
    if (adoption)
      for (const input of run.materials ?? [])
        if (matches(adoption, input.adoption)) mark("直接挂载测量", input);
  }
  for (const analysis of owners.values()) {
    const id = analysis.analysis_id;
    if (!found.has(id) && analysis.attached_refs.some((ref) => sources.has(ref) || exact.has(ref)))
      note(analysis, undefined, "仅关联样本");
    const item = found.get(id);
    if (!item) continue;
    highlights.set(id, { label: [...item.labels].join("、"), used: item.used });
    for (const question of analysis.questions)
      highlights.set(question.question_id, { label: "有关联的分析", used: false });
  }
  if (adoption)
    for (const q of questions)
      if (q.uses.some((use) => matches(adoption, use.adoption)))
        highlights.set(q.id, { label: "关联这版测量", used: q.uses.some(use => use.role === "adopted" && matches(adoption, use.adoption)) });
  return { highlights, items: [...found.values()] };
}

export function useMaterialRelations(
  desk: MaterialDeskState,
  questions: MaterialQuestion[],
  research: string,
  refresh: string,
) {
  const adoption = desk.located?.adoption ?? undefined;
  const reference = desk.locatedTable?.sample_ref;
  const enabled = !!(reference || adoption) && (desk.docked || desk.enlarged);
  const links = useSampleLinks(research, refresh, enabled);
  const directory = useObjectRead(
    JSON.stringify([research, refresh]),
    (signal) => loadTables(research, signal),
    undefined,
    { enabled: enabled && !!adoption, reuseCompleted: true },
  );
  // Both reads are keyed by study and revision. Opening an analysis from this
  // lookup can reuse the same pair, never an older or partially loaded one.
  const inputs = links.value && !links.pending && directory.value && !directory.pending
    ? { links: links.value, tables: directory.value.samples ?? [] }
    : undefined;
  return {
    inputs,
    relations: enabled ? {
      ...materialRelations(
        links.value ?? {}, reference, adoption, directory.value?.samples ?? [], questions,
      ),
      links,
      directory: adoption ? directory : undefined,
    } : undefined,
  };
}

export type MaterialRelations = ReturnType<typeof useMaterialRelations>["relations"];
