import type { NativeView } from "../../shared/api/code";

type Mark = NonNullable<NativeView["selections"]>[number];

function originalRows(indices: Iterable<number>) {
  return [...new Set(indices)].sort((a, b) => a - b);
}

/** Keep each mark's denominator tied to its own table, observation unit and identity column. */
export function chartMemberTables(marks: Mark[], figureRun: string) {
  return marks.flatMap(mark => {
    const tables = new Map<string, typeof mark.sources>();
    for (const source of mark.sources) {
      if (!source.sample_members) continue;
      const key = JSON.stringify([mark.id, source.run_id ?? figureRun, source.artifact_name,
        source.glottocode_column ?? null, source.member_unit ?? null]);
      const sources = tables.get(key);
      if (sources) sources.push(source);
      else tables.set(key, [source]);
    }
    return [...tables].map(([key, sources]) => {
      const first = sources[0];
      const groups = new Map<string, Set<number>>();
      for (const {member_group, row_indices} of sources) {
        if (!member_group) continue;
        if (!groups.has(member_group)) groups.set(member_group, new Set());
        const rows = groups.get(member_group)!;
        for (const index of row_indices) rows.add(index);
      }
      return {
        key, label: mark.label, runId: first.run_id ?? figureRun, name: first.artifact_name,
        memberUnit: first.member_unit, glottocodeColumn: first.glottocode_column ?? null,
        rows: originalRows(sources.flatMap(source => source.row_indices)),
        groups: [...groups].map(([label, rows]) => ({label, rows: originalRows(rows)})),
      };
    });
  });
}
