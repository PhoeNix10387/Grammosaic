import {expect, it} from "vitest";
import type {NativeView} from "../../shared/api/code";
import {chartMemberTables, memberScopes} from "./chartMemberTables";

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

const markFor = (id: string, row: number, members: number[]) => ({
  id, label: id, unit: "outcome proportion",
  sources: [{artifact_name: "rates.csv", row_indices: [row]}, ...(members.length ? [{
    artifact_name: "people.csv", sample_members: true, member_unit: "person",
    member_group: id.toUpperCase(), row_indices: members,
  }] : [])],
});

function groupedView(): NativeView {
  return {
    title: "Rates", description: "", primary: false, columns: ["stratum", "outcome", "rate", "eligible"],
    rows: [["old", "a", "25", "4"], ["old", "b", "75", "4"], ["old", "c", "0", "4"]],
    row_indices: [5, 9, 11], generated_selection_ids: [],
    chart: {kind: "bar", show_legend: true, source: {artifact_name: "rates.csv"}, x:"stratum", y:"rate", group:"outcome",
      denominator_columns: ["eligible"], group_labels: {a:"A", b:"B", c:"C"}},
    selections: [markFor("a", 5, [12]), markFor("b", 9, [4,7,1]), markFor("c", 11, [])],
  };
}

it("recovers a complete older outcome partition and a verified empty numerator by original row identity", () => {
  const view = groupedView();
  const tables = chartMemberTables(view.selections!, "run", view);
  expect(tables.map(t => t.proportion)).toEqual([[12], [1,4,7], []].map(numerator => ({
    numerator, denominator: [1,4,7,12],
  })));
  expect(tables[2].name).toBe("people.csv");
  expect(memberScopes(tables[2]).map(s => [s.key, s.rows])).toEqual([["numerator", []], ["denominator", [1,4,7,12]]]);
});

it.each(["overlap", "missing", "unrelated group", "different run", "different unit", "mismatched denominator",
  "different estimate", "ambiguous mark", "mixed scales", "extra member", "no denominator", "omitted stratum"])(
  "keeps original group labels when an older partition has %s", fault => {
    const view = groupedView(), marks = view.selections!;
    const second = marks[1].sources[1];
    if (fault === "overlap") second.row_indices = [4,7,12];
    if (fault === "missing") second.row_indices = [4,7];
    if (fault === "unrelated group") second.member_group = "other";
    if (fault === "different run") second.run_id = "other";
    if (fault === "different unit") second.member_unit = "site";
    if (fault === "mismatched denominator") view.rows[1][3] = "5";
    if (fault === "different estimate") view.rows[1][2] = "40";
    if (fault === "ambiguous mark") marks.push({...marks[0], id:"detail"});
    if (fault === "mixed scales") view.rows[0][2] = "0.25";
    if (fault === "extra member") marks[0].sources.push({...second, member_group:"background", row_indices:[99]});
    if (fault === "no denominator") view.chart.denominator_columns = [];
    if (fault === "omitted stratum") view.rows[1][0] = "other";
    const [table] = chartMemberTables([marks[0]], "run", view);
    expect(table.proportion).toBeUndefined();
    expect(memberScopes(table).map(s => s.key)).toContain("group:A");
  },
);

it("uses declared numerator and denominator rows for rates with weights or no outcome group", () => {
  const view = groupedView();
  view.chart.group = null;
  const mark = view.selections![0];
  const member = mark.sources[1];
  member.member_role = "numerator";
  mark.sources.push({...member, member_role:"denominator", member_group:null, row_indices:[7,12,2]});
  const [table] = chartMemberTables([mark], "run", view);
  expect(memberScopes(table)).toEqual([
    {key:"numerator", label:"分子", rows:[12]}, {key:"denominator", label:"完整分母", rows:[2,7,12]},
  ]);
});
