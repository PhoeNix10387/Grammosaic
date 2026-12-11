import {expect, it} from "vitest";
import {chartMemberTables} from "./chartMemberTables";

it("retains a separate denominator for each mark, unit and identity column on the same table", () => {
  const table = {artifact_name: "sample.csv", row_indices: [3, 9], glottocode_column: "glottocode", sample_members: true};
  const mark = {id: "count", label: "已核对", unit: "汇总", sources: [
    {...table, member_group: "A"},
    {...table, row_indices: [3, 10], member_group: "B"},
    {...table, row_indices: [3], glottocode_column: "other_language"},
    {...table, row_indices: [10], member_unit: "社会"},
  ]};
  const tables = chartMemberTables([
    mark, {...mark, id: "subset", sources: [table]},
    {...mark, id: "figure", sources: [{artifact_name: "counts.csv", row_indices: [3]}]},
  ], "origin");
  expect(tables.map(t => [t.runId, t.name, t.glottocodeColumn, t.memberUnit, t.rows])).toEqual([
    ["origin", "sample.csv", "glottocode", undefined, [3, 9, 10]],
    ["origin", "sample.csv", "other_language", undefined, [3]],
    ["origin", "sample.csv", "glottocode", "社会", [10]],
    ["origin", "sample.csv", "glottocode", undefined, [3, 9]],
  ]);
  expect(tables[0].groups).toEqual([{label: "A", rows: [3, 9]}, {label: "B", rows: [3, 10]}]);
});
