import { expect, it } from "vitest";
import type { NativeView } from "../../shared/api/code";
import { compositionComparison } from "./CompositionChart";
import { focusRows, jointMemberTable, memberReference, memberScopes, type FigureReference } from "./chartMemberTables";

const view = {
  chart: { x: "b", group: "a" },
  row_indices: [71, 8],
  columns: ["a", "b"],
  rows: [["small", "First"], ["small", "Second"]],
  group_rates: { partition:true, cells: [{count:2, total:3}, {count:1, total:6}] }
} as unknown as NativeView;

it("keeps operand order and subtracts unrounded segment shares with both bases visible", () => {
  const selections = new Map([[8,new Set(["r"])],[71,new Set(["l"])]]);
  expect(compositionComparison(view, selections, ["r","l"])).toContain("Second 1/6 比 First 2/3 低 50.0 个百分点");
  expect(compositionComparison(view, selections, ["l","r"])).toContain("First 2/3 比 Second 1/6 高 50.0 个百分点");
  expect(compositionComparison(view, selections, ["r","unknown"])).toBeUndefined();
  expect(compositionComparison(view, selections, ["l","l"])).toBeUndefined();
});

it("deduplicates a shared base and preserves all operands even when the whole group is selected", () => {
  const table = {key:"a", identity:"origin", label:"x", runId:"r", name:"members.csv",
    glottocodeColumn: null, rows:[2,4,9],groups:[],proportion:{numerator:[2,4],denominator:[2,4,9]}};
  const other = {...table, key:"b", proportion:{...table.proportion,numerator:[9]}};
  const joint = jointMemberTable([table,other],2)!;
  expect(memberScopes(joint)).toEqual([{key:"denominator",label:"整组",rows:[2,4,9]}]);
  expect(jointMemberTable([table,{...other,identity:"other"}],2)).toBeUndefined();
  expect(jointMemberTable([table,other],3)).toBeUndefined();
  const figure: FigureReference = {kind:"code", run_id:"run",artifact_name:"x.view.json",selection_ids:["b","a"]};
  const original = memberReference(figure,table,[2,4,9],"denominator");
  const subset = focusRows(original,[4]);
  expect(subset?.member_focus).toMatchObject({role:"records",row_indices:[4],reference_rows:[2,4,9]});
  expect(original.member_focus?.reference_rows).toBeUndefined();
  const numerator = memberReference(figure,table,[2,4],"numerator");
  expect(numerator.member_focus).toMatchObject({row_indices:[2,4],reference_rows:[2,4,9]});
  expect(focusRows(numerator,[2])?.member_focus).toMatchObject({
    role:"records",row_indices:[2],reference_rows:[2,4,9],
  });
  expect(memberReference(figure,table,[9],"remainder").member_focus?.reference_rows).toEqual([2,4,9]);
  expect(subset?.selection_ids).toEqual(["b","a"]);
  expect(original.member_focus?.row_indices).toEqual([2,4,9]);
  expect(focusRows(subset,[9])).toBeUndefined();
});
