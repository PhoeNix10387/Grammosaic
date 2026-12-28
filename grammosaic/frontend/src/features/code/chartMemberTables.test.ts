import {expect, it} from "vitest";
import type {NativeView} from "../../shared/api/code";
import {calculationTables, chartMemberTables, jointMemberTable, matchesMemberFocus, distributionGroups, memberScopes, relatedTables, memberFocusLabel, memberReference, memberTableLabel} from "./chartMemberTables";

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

it("keeps the declared groups even when adjacent heights and counts fit a complete partition", () => {
  const view = groupedView();
  const tables = chartMemberTables(view.selections!, "run", view);
  expect(tables.map(t => t.rows)).toEqual([[12], [1, 4, 7]]);
  expect(tables.map(t => t.proportion)).toEqual([undefined, undefined]);
  expect(chartMemberTables([view.selections![2]], "run", view)).toEqual([]);
});

it.each(["overlap", "missing", "unrelated group", "different run", "different unit", "mismatched denominator",
  "different estimate", "ambiguous mark", "mixed scales", "extra member", "no denominator", "omitted stratum"])(
  "keeps original group labels when an older partition has %s", fault => {
    const view = groupedView(), marks = view.selections!;
    const second = marks[1].sources[1];
    if (fault === "overlap") second.row_indices = [4,7,12];
    if (fault === "missing") second.row_indices = [4,7];
    if (fault === "unrelated group") second.member_group = "other";
    if (fault === "different run" && "artifact_name" in second) second.run_id = "other";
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
    {key:"numerator", label:"这一档", rows:[12]}, {key:"remainder",label:"组内其余",rows:[2,7]},
    {key:"denominator", label:"整组", rows:[2,7,12]},
  ]);
  expect(distributionGroups(table, "denominator")?.map(g => g.rows)).toEqual([[12], [2, 7]]);
  expect(distributionGroups(table, "numerator")).toBeUndefined();
  expect(table.figureDenominators).toBeUndefined();
});

it("only computes the figure population across completely covered, comparable denominators", () => {
  const view = groupedView(), marks = view.selections!;
  view.chart.group = null;
  marks.forEach((m, i) => {
    m.sources[1] = { ...marks[0].sources[1], member_role: "denominator", row_indices: [[1,4],[2,4],[1,8]][i] };
  });
  const union = () => chartMemberTables([marks[0]], "r", view)[0].figureDenominators;
  expect(union()).toEqual([1,2,4,8]);
  const actual = marks[1].sources[1];
  for (const other of [{run_id:"other"}, {member_unit:"site"}, {glottocode_column:"different"},
    {artifact_name:"another.csv"}, {member_role:null}]) {
    marks[1].sources[1] = {...actual, ...other};
    expect(union()).toBeUndefined();
  }
  marks[1].sources[1] = actual;
  marks[1].sources.push({...actual, member_unit:"site"});
  expect(union()).toBeUndefined();
  marks.pop();
  marks[1].sources.pop();
  expect(union()).toBeUndefined();
});

it("does not invent a zero numerator from a missing binding or a different denominator", () => {
  const view = groupedView(), mark = view.selections![0];
  mark.sources[1].member_role = "denominator";
  const read = (proof?: Map<number, number>) => chartMemberTables([mark], "r", view, proof)[0].proportion;
  expect(read()?.numerator).toBeUndefined();
  expect(read(new Map([[9, 1]]))?.numerator).toBeUndefined();
  expect(read(new Map([[5, 2]]))?.numerator).toBeUndefined();
  expect(read(new Map([[5, 1]]))).toEqual({ numerator: [], denominator: [12] });
});

it("partitions a bound whole and its subset without losing original indices", () => {
  const mark: NonNullable<NativeView["selections"]>[number] = markFor("all", 7, [2, 5, 6]);
  mark.sources.push({...mark.sources[1], member_group: "special", row_indices: [6]});
  const [table] = chartMemberTables([mark], "r");
  expect(memberScopes(table).map(s => s.key)).toEqual(["all", "group:special"]);
  expect(distributionGroups(table, "all")).toEqual([
    {label: "其余成员", rows: [2, 5]}, {label: "special", rows:[6]},
  ]);
  expect(distributionGroups(table, "group:special")).toBeUndefined();
});

it("keeps supplementary rows separate by run and never infers members from another CSV", () => {
  const plot = {artifact_name: "rates.csv"};
  const mark = {...markFor("summary", 7, []), sources: [
    {...plot, row_indices: [7]},
    {artifact_name:"area.csv", row_indices:[9, 4]},
    {artifact_name:"area.csv", row_indices:[9]},
    {artifact_name:"area.csv", run_id:"other", row_indices:[6]},
  ]};
  expect(chartMemberTables([mark], "r")).toEqual([]);
  expect(relatedTables([mark], "r", plot)).toEqual([
    {name:"area.csv", runId:"r", rows:[4, 9]}, {name:"area.csv", runId:"other", rows:[6]},
  ]);
});

it("opens an empty outcome only for an exact single-side contribution with the same member rows", () => {
  const view = groupedView(), mark = view.selections![0];
  mark.sources[1].member_role = "denominator";
  view.chart.contributions = {artifact_name: "people.csv", scenario: "stratum", key: "id",
    label: "name", group: "group", groups: {a:"A"}, category: "outcome", target:"yes", scale:"percent"};
  const share = {group:"a", row_indices:[12], positive:0, positive_weight:0, weight_sum:2, rate:0};
  const read = (groups: typeof share[]) => {
    view.contribution_readings = [{plot_row: 5, distinct:1, groups}];
    return chartMemberTables([mark], "r", view)[0].proportion;
  };
  expect(read([{...share, row_indices:[65]}])?.numerator).toBeUndefined();
  expect(read([{...share, positive:1}])?.numerator).toBeUndefined();
  expect(read([share, {...share, group:"b"}])?.numerator).toBeUndefined();
  expect(read([share])).toEqual({numerator:[],denominator:[12]});
  view.chart.contributions.run_id = "different";
  expect(read([share])?.numerator).toBeUndefined();
});

it("separates exclusion reasons from outcomes, even when the reason shares an outcome label", () => {
  const mark = markFor("a", 0, [7]);
  const source = mark.sources[1];
  const [table] = chartMemberTables([{...mark, sources:[
    {...source, member_role:"numerator"}, {...source, member_role:"denominator", row_indices:[3,7]},
    {...source, member_role:"excluded", row_indices:[4]},
    {...source, member_role:"excluded", member_group:"B", row_indices:[11]},
  ]}], "r");
  expect(table.rows).toEqual([3,7]);
  expect(memberScopes(table).map(s=>[s.key,s.rows])).toEqual([
    ["numerator",[7]],["remainder",[3]],["denominator",[3,7]],
    ["excluded",[4,11]],["excluded:A",[4]],["excluded:B",[11]],
  ]);
});

it("keeps distinct language–society keys on a shared table separate", () => {
  const mark = markFor("a", 0, [7]);
  const table = {...mark.sources[1], language_key_column:"language"};
  const bound = chartMemberTables([{...mark, sources:[
    {...table, society_key_column:"first"}, {...table, society_key_column:"other"},
  ]}], "r");
  expect(bound).toHaveLength(2);
  expect(bound[0].identity).not.toBe(bound[1].identity);
});

it("keeps calculation columns and first-use row order without changing explicit members or companions", () => {
  const view = groupedView();
  const [a, b, c] = view.selections!;
  a.sources.push({artifact_name:"evidence.csv",row_indices:[6]});
  const input = {run_id:"run",artifact_name:"evidence.csv",source_rows_column:"positions"};
  view.linked_rows = {
    a: [{...input,row_indices:[9,3]}, {...input,source_rows_column:"more",row_indices:[3,4]}],
    b: [{...input,row_indices:[9,1]}, {...input,run_id:"other",row_indices:[8]}],
    c: [],
  };
  expect(calculationTables([a,b], view.linked_rows)).toEqual([
    {calculation:true,runId:"run",name:"evidence.csv",sourceRowsColumn:"positions",rows:[9,3,1]},
    {calculation:true,runId:"run",name:"evidence.csv",sourceRowsColumn:"more",rows:[3,4]},
    {calculation:true,runId:"other",name:"evidence.csv",sourceRowsColumn:"positions",rows:[8]},
  ]);
  expect(calculationTables([c], view.linked_rows)).toEqual([]);
  expect(calculationTables([a,b], undefined)).toEqual([]);
  expect(chartMemberTables([a], "run", view)[0]).toMatchObject({
    rows:[12], companion:{runId:"run",name:"evidence.csv",rows:[6]},
  });
  expect(chartMemberTables([b], "run", view)[0].companion).toBeUndefined();
});

it("matches confirmed empty roles only to the same run, file, unit and key columns", () => {
  const view = groupedView();
  const a = view.selections![0];
  a.sources[1].member_role = "denominator";
  const zero = {records:0 as const,run_id:"run",artifact_name:"people.csv",source_rows_column:"positive",
    member_unit:"person",member_role:"numerator" as const};
  for (const patch of [{run_id:"other"}, {artifact_name:"other.csv"}, {member_unit:"group"}, {language_key_column:"id"}]) {
    view.empty_members = {a:[{...zero, ...patch}]};
    const tables = chartMemberTables([a], "run", view);
    expect(tables).toHaveLength(2);
    expect(tables[0].proportion).toEqual({denominator:[12]});
    expect(tables[1].proportion).toEqual({numerator:[]});
  }
  view.empty_members = {a:[zero]};
  const [matched] = chartMemberTables([a], "run", view);
  expect(matched.proportion).toEqual({numerator:[],denominator:[12]});
  expect(a.sources).toHaveLength(2);
});

it("requires proof of zero for each operand, including on a partitioned chart", () => {
  const view = groupedView();
  const [a,b] = view.selections!;
  for (const mark of [a,b]) {
    mark.sources[1].member_role = "denominator";
    mark.sources[1].row_indices = [1,3];
  }
  view.group_rates = {partition:true,scale:100,unit:"person",cells:[{count:0,total:2},{count:1,total:2},{count:0,total:3}]};
  const [zero,unknown] = chartMemberTables([a,b], "run", view);
  const focus = {run_id:"run",artifact_name:"people.csv",reference_rows:[1,3]};
  const numerator = {...focus,role:"numerator" as const,row_indices:[]};
  const remainder = {...focus,role:"remainder" as const,row_indices:[1,3]};
  expect(matchesMemberFocus(zero,numerator)).toBe(true);
  expect(matchesMemberFocus(zero,remainder)).toBe(true);
  for (const table of [unknown, jointMemberTable([zero,unknown],2)!]) {
    expect(memberScopes(table).map(s=>s.key)).toEqual(["denominator"]);
    expect(matchesMemberFocus(table,numerator)).toBe(false);
    expect(matchesMemberFocus(table,remainder)).toBe(false);
    expect(matchesMemberFocus(table,{...remainder,role:"denominator"})).toBe(true);
  }
  view.group_rates.cells[1] = {count:0,total:3};
  expect(chartMemberTables([b],"run",view)[0].proportion?.numerator).toBeUndefined();
});

it("keeps the original file and version separate from same-name artifacts and other uploads", () => {
  const view = groupedView();
  const [mark] = view.selections!;
  const upload = {file_id:"table",sha256:"a".repeat(64),filename:"people.csv"};
  const source = {sample_members:true,member_unit:"person",member_role:"denominator" as const,
    upload,derived_from:"subjects",row_indices:[3,0]};
  const alternative = {...upload,sha256:"b".repeat(64)};
  mark.sources.push(source,{...source,upload:alternative},{...source,upload:{...upload,file_id:"copy"}});
  view.empty_members = {a:[{records:0, upload, source_rows_column:"positive", member_unit:"person",member_role:"numerator"}]};
  const [artifact, original, version, copy] = chartMemberTables([mark],"run",view);
  expect(new Set([artifact, original, version, copy].map(table => table.identity)).size).toBe(4);
  expect(memberTableLabel(original,true,[original,copy])).not.toEqual(memberTableLabel(copy,true,[original,copy]));
  expect(jointMemberTable([original,version],2)).toBeUndefined();
  expect(memberScopes(original).map(s => [s.label,s.rows])).toEqual([["分子",[]],["完整分母",[0,3]]]);
  expect(memberScopes(version).map(s => s.key)).toEqual(["denominator"]);
  const figure = {kind:"code" as const,run_id:"run",artifact_name:"plot.view.json",selection_ids:["a"]};
  const focus = memberReference(figure, original, [], "numerator").member_focus!;
  expect(focus).toEqual({upload,role:"numerator",row_indices:[],reference_rows:[0,3]});
  expect(matchesMemberFocus(original,focus)).toBe(true);
  expect(matchesMemberFocus(original,{...focus,role:"records",row_indices:[3],reference_rows:[0]})).toBe(false);
  for (const other of [artifact,version,copy]) expect(matchesMemberFocus(other,focus)).toBe(false);
  expect(memberFocusLabel({upload,role:"records",row_indices:[0]})).toBe("原表第 2 行");
  view.linked_rows={a:[
    {upload,source_rows_column:"inputs",row_indices:[3,0]},
    {upload:alternative,source_rows_column:"inputs",row_indices:[0]},
    {run_id:"run",artifact_name:"people.csv",source_rows_column:"inputs",row_indices:[3]},
  ]};
  expect(calculationTables([mark],view.linked_rows).map(t => [t.runId,t.upload,t.rows])).toEqual([
    [undefined,upload,[3,0]],[undefined,alternative,[0]],["run",undefined,[3]],
  ]);
});
