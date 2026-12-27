import type { BoundTable } from "../code/chartMemberTables";
import { csvRows } from "../code/csvRows";
import { codeApi } from "../../shared/api/code";
import type { components } from "../../shared/api/generated";
import { useObjectRead } from "../../shared/useObjectRead";

export type Sample = components["schemas"]["SampleDistribution"];
export type SampleSource = { researchId: string; runId: string; name: string };
export type SampleTable = { columns: string[]; rows: string[][] };
/** Row numbers are always relative to the saved source, never to the filtered view. */
export function originalRowLabel(table: SampleTable | undefined, indices?: readonly number[] | null, tableName?: string) {
  if (indices?.length !== 1) return;
  const row = indices[0];
  const record = table?.rows[row];
  const names = table?.columns.flatMap((field, index) =>
    /^(?:(?:language|society)[ _])?name$|^(?:语言|社会)?名称$/i.test(field.trim()) &&
    record?.[index]?.trim() ? [record[index].trim()] : []);
  const source = tableName ? tableName + " " : "原表";
  return [...new Set(names), source + "第 " + (row + 1) + " 行"].join("，");
}
export type SamplePair = {
  index: number;
  label: string;
  direction: string;
  sides: { role: string; name: string; value: string; row: number }[];
};

export function useSampleTable(source?: SampleSource, provided?: string) {
  return useObjectRead(
    source ? JSON.stringify([source.researchId, source.runId, source.name]) : null,
    async (signal) => {
      let text = provided;
      if (text === undefined) {
        const run = await codeApi.read(source!.researchId, source!.runId, signal);
        const artifact = run.artifacts?.find((a) => a.name === source!.name);
        if (!artifact) throw new Error("无法定位保存的原表。");
        text = await codeApi.text(artifact.url, signal);
      }
      const [columns, ...rows] = csvRows(text);
      if (!columns?.length) throw new Error("原表缺少列名。");
      return { columns, rows };
    },
  );
}

export function rowLanguages(sample: Sample) {
  const index = new Map<number, string>();
  for (const [id, positions] of Object.entries(sample.source_rows_by_language ?? {})) {
    for (const row of positions) index.set(row, id);
  }
  return index;
}

// An explicit two-sided identifier in the companion is required. A shared
// family name, layout proximity or adjacent CSV rows can never establish a pair.
export function verifiedPairs(
  members: SampleTable,
  indices: number[],
  other: SampleTable,
  binding: BoundTable,
): SamplePair[] | undefined {
  const columns = other.columns;
  if (
    new Set(columns).size !== columns.length ||
    new Set(members.columns).size !== members.columns.length ||
    !indices.length ||
    binding.rows.length * 2 !== indices.length
  )
    return;
  const kinds = ["language_id", "wals_id", "glottocode"];
  const key = kinds.find((k) => columns.filter((col) => col.endsWith("_" + k)).length === 2);
  if (!key) return;
  const sides = columns.filter((c) => c.endsWith("_" + key)).map((c) => c.slice(0, -key.length - 1));
  const memberKey = key === "wals_id" && !members.columns.includes(key) ? "language_id" : key;
  const member = (i: number, field: string) => members.rows[i]?.[members.columns.indexOf(field)]?.trim();
  const pair = (i: number, field: string) => other.rows[i]?.[columns.indexOf(field)]?.trim();
  const round = columns.includes("round") && members.columns.includes("round");
  const identity = (id: string, batch?: string) => JSON.stringify([id, round ? batch : null]);
  const index = new Map<string, number>();
  for (const row of indices) {
    const id = member(row, memberKey);
    if (!id || (round && !member(row, "round"))) return;
    const token = identity(id, member(row, "round"));
    if (index.has(token)) return;
    index.set(token, row);
  }
  const result: SamplePair[] = [];
  for (const i of binding.rows) {
    const ends: SamplePair["sides"] = [];
    for (const side of sides) {
      const id = pair(i, side + "_" + key);
      if (!side || !id) return;
      const token = identity(id, pair(i, "round"));
      const row = index.get(token);
      if (row == null) return;
      index.delete(token);
      const name = member(row, "language") || member(row, "name");
      const pairName = pair(i, side + "_language");
      // Some WALS exports call the member key language_id. Require the
      // recorded role and name to agree before accepting this alias.
      if (
        memberKey !== key &&
        (!name || name !== pairName || member(row, "word_order")?.toLowerCase() !== side.toLowerCase())
      )
        return;
      if (name && pairName && name !== pairName) return;
      for (const field of ["family", "pair_direction"]) {
        if (member(row, field) && pair(i, field) && member(row, field) !== pair(i, field)) return;
      }
      ends.push({
        role: side.toUpperCase(),
        name: name || pairName || id,
        value: pair(i, side + "_adposition") || pair(i, side + "_value") || "",
        row,
      });
    }
    result.push({
      index: i,
      label: pair(i, "family") || pair(i, "pair_id") || `第 ${i + 1} 行`,
      direction: pair(i, "pair_direction") || "",
      sides: ends,
    });
  }
  return index.size === 0 ? result : undefined;
}

export function updateSelection<T>(before: T[], items: T[], operation: "replace" | "toggle") {
  const next = new Set<T>(operation === "toggle" ? before : []);
  for (const item of new Set(items)) {
    if (next.has(item)) next.delete(item);
    else next.add(item);
  }
  return [...next];
}
