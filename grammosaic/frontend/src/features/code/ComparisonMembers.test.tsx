// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { codeApi, type NativeView } from "../../shared/api/code";
import { CheckCalculation, FigureCaption } from "./FigureCaption";
import { memberSelection } from "./ComparisonMembers";

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function() {this.open=true;};
  HTMLDialogElement.prototype.close = function() {this.open=false;};
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const cell = {run_id:"compute", artifact_name:"shares.csv",row_index:0,column:"positives"};
const group = (label:string,n:number,d:number) => ({
  label,numerator_count:n,denominator_count:d,numerator:[cell],denominator:[{...cell,column:"all"}],rate:n/d,
});
const item: NonNullable<NativeView["resolved_key_comparisons"]>[number] = {
  kind:"group_contrast",scope:"调查记录",outcome:"有记录",caption:"两组对照",
  focal: group("甲",1,2),reference:group("乙",1,3),difference:1/6,
  member_source: {
    run_id:"source",artifact_name:"people.csv",keys:["id"],target:"survey",unit:"记录",
    event:{column:"answer",value:"Y"},focal:{column:"side",value:"a"},reference:{column:"side",value:"b"}
  }
};
function stub(csv="id,side,answer\nB1,b,N\nA1,a,Y\nB2,b,Y\nB3,b,?\nA2,a,N\n") {
  vi.spyOn(codeApi,"read").mockResolvedValue({
    artifacts:[{name:"people.csv",url:"/api/people.csv"}]
  } as Awaited<ReturnType<typeof codeApi.read>>);
  return vi.spyOn(codeApi,"text").mockResolvedValue(csv);
}
const rowIDs = () => screen.getAllByRole("checkbox").map(n=>n.closest("tr")?.getAttribute("data-row-index"));
const open = (name: RegExp) => fireEvent.click(screen.getByRole("button",{name}));

it("opens both operands of a caption from original positions and only reads the member table on demand",async()=>{
  const csv=stub();
  render(<FigureCaption annotated={false} draft={false} research="study" view={{
    title:"两组",description:"",primary:false,chart:{kind:"bar",x:"x",y:"y",show_legend:false,source:cell},
    columns:[],rows:[],row_indices:[],resolved_key_comparisons:[item],
  }} />);
  open(/甲.*比.*乙/);
  expect(csv).not.toHaveBeenCalled();
  open(/甲，分子 1/);
  await waitFor(()=>expect(rowIDs()).toEqual(["1"]));
  open(/甲，完整分母 2/);
  expect(rowIDs()).toEqual(["1","4"]);
  open(/乙，分子 1/);
  expect(rowIDs()).toEqual(["2"]);
  open(/乙，完整分母 3/);
  expect(rowIDs()).toEqual(["0","2","3"]);
  expect(csv).toHaveBeenCalledTimes(1);
});

it("keeps the entire baseline and displays an empty numerator without falling back to the full table",async()=>{
  stub("id,side,answer\nA1,a,N\nB1,b,Y\nA2,a,N\n");
  const shift={...item,kind:"baseline_shift" as const,focal:group("甲",0,2),reference:group("全部",1,3),
    member_source:{...item.member_source!,reference:null}};
  render(<CheckCalculation research="study" items={[shift]}/>);
  open(/核对计算/);
  open(/甲，分子 0/);
  expect(await screen.findByText(/0 条记录/)).toBeTruthy();
  expect(screen.queryAllByRole("checkbox")).toHaveLength(0);
  open(/全部，完整分母 3/);
  expect(rowIDs()).toEqual(["0","1","2"]);
});

it("keeps raw counts separate from summary-only cells and fails closed on inconsistent source rows", async()=>{
  const rate={...item, member_source:null};
  const position={side:"focal",role:"numerator"} as const;
  expect(memberSelection(rate,position)).toBeUndefined();
  const query={run_id:"list",artifact_name:"rows.csv",where:[{column:"answer",value:"y"}]};
  expect(memberSelection({...rate,focal:{...group("甲",1,2),numerator:query}},position))
    .toMatchObject({run:"list",where:query.where,name:query.artifact_name});
  stub("id,side,answer\nA,a,N\nB,b,Y");
  render(<CheckCalculation research="study" items={[item]}/>);
  open(/核对计算/);
  open(/甲，分子 1/);
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.queryAllByRole("checkbox")).toHaveLength(0);
});

it("keeps original row numbers when two groups and an eligibility filter share a larger table",async()=>{
  stub("id,side,answer,source\nB1,b,N,local\nA1,a,Y,other\nC1,c,Y,local\nA1,a,Y,local\nB2,b,Y,local\nB3,b,?,local\nA2,a,N,local\n");
  const scoped = {...item, member_source:{...item.member_source!,where:[{column:"source",value:"local"}]}};
  render(<FigureCaption annotated={false} draft={false} research="study" view={{
    title:"两组",description:"",primary:false,chart:{kind:"bar",x:"x",y:"y",show_legend:false,source:cell},
    columns:[],rows:[],row_indices:[],resolved_key_comparisons:[scoped],
  }} />);
  open(/甲.*比.*乙/);
  open(/甲，分子 1/);
  await waitFor(()=>expect(rowIDs()).toEqual(["3"]));
  open(/甲，完整分母 2/);
  expect(rowIDs()).toEqual(["3","6"]);
  open(/乙，完整分母 3/);
  expect(rowIDs()).toEqual(["0","4","5"]);
});
