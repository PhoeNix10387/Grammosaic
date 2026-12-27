import { useMemo } from "react";
import type { NativeView } from "../../shared/api/code";
import { useObjectRead } from "../../shared/useObjectRead";
import { CodeArtifactPreview } from "./CodeArtifactPreview";
import { readCodeTable } from "./readCodeTable";

type Comparison = NonNullable<NativeView["resolved_key_comparisons"]>[number];
type Side = "focal" | "reference";
type Role = "numerator" | "denominator";
export type Operand = { side: Side; role: Role };
type Term = { column: string; value: string };

// These exact filters have already been checked against the saved operands.
// A table of aggregate cells alone tells us nothing about individual members.
export function memberSelection(item: Comparison, { side, role }: Operand) {
  const group = item[side];
  if (!group) return;
  const source = item.member_source;
  const value = group[role];
  const expected = "numerator_count" in group
    ? (role === "numerator" ? group.numerator_count : group.denominator_count) : undefined;
  const label = group.label + (role === "numerator" ? "，分子" : "，完整分母");
  if (!source) {
    if (Array.isArray(value)) return;
    return { run: value.run_id, name: value.artifact_name, where: value.where ?? [], label, expected };
  }
  const where: Term[] = [...(source.where ?? [])];
  // For a baseline shift the reference is the entire table, including the focal set.
  const condition = source[side];
  if (condition) where.push(condition);
  const basis = [...where];
  if (role === "numerator") where.push(source.event);
  return { run: source.run_id, name: source.artifact_name, where, label, expected, basis,
    unit: source.unit, weight: source.weight_column };
}

type Selection = NonNullable<ReturnType<typeof memberSelection>>;
type Table = Awaited<ReturnType<typeof readCodeTable>>["table"];

function positions(table: Table, where: Term[]) {
  const terms = where.map(term => [table.columns.indexOf(term.column), term.value] as const);
  if (terms.some(([index]) => index < 0)) return;
  const rows: number[] = [];
  table.rows.forEach((row, i) => {
    if (terms.every(([index, value]) => row[index] === value)) rows.push(i);
  });
  return rows;
}

export function ComparisonMembers({ research, selection }: { research: string; selection: Selection }) {
  const {run, name, where, expected, basis, label, unit, weight} = selection;
  const read = useObjectRead(JSON.stringify([research,run,name]),
    signal => readCodeTable(research,run,name,signal));
  const source = read.value;
  const selected = useMemo(() => source && positions(source.table, where), [source, where]);
  const complete = useMemo(() => source && basis && positions(source.table, basis), [source, basis]);
  if (read.error) return <p role="alert">{read.error} <button type="button" onClick={read.retry}>重新读取</button></p>;
  if (!source) return <p role="status">正在读取原始数表…</p>;
  if (!selected || (expected !== undefined && selected.length !== expected))
    return <p role="alert">原表与保存的比较依据不符，无法确认成员。</p>;
  return <section className="comparison-members" aria-label={label}>
    <p aria-live="polite"><strong>{label}</strong>　{selected.length} 条记录
      {weight && <>，上表数值按「{weight}」列加权</>}</p>
    {selected.length > 0 && <CodeArtifactPreview
      key={JSON.stringify([run,name,where])}
      name={name} mediaType="text/csv" url={source.artifact.url} text={source.text}
      review={{artifact: source.artifact, table: source.table, columnBasis: complete}}
      researchId={research} runId={run} memberUnit={unit}
      visibleRowIndices={selected} languageKeyColumn={source.table.columns.includes("language_key") ? "language_key" : undefined}
    />}
  </section>;
}
