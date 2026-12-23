// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, act} from "@testing-library/react";
import {afterEach, it,expect,vi} from "vitest";
import {request} from "../../shared/api/client";
import {PairingReview} from "./PairingReview";
vi.mock("../../shared/api/client", async (original)=>({...await original<object>(),request:vi.fn()}));
afterEach(()=>{cleanup();vi.resetAllMocks()});
const scope={research:"study",sample:"abc",columns:{}};
const list={items:[],offset:0,next_offset:null,total:0,questions:[]};
it("abandoning a trial ignores late completion and never adopts",async()=>{
 let complete!:(value:unknown)=>void;
 vi.mocked(request).mockImplementation(async path=>path.endsWith("compare")?
   new Promise(r=>{complete=r}):list);
 render(<PairingReview {...scope}/>);
 fireEvent.click(screen.getByText("查看改配与决定"));
 fireEvent.click(await screen.findByText(/试算只保留/));
 fireEvent.click(await screen.findByText("放弃试算"));
 await act(async()=>{complete({scenario_ref:"old"})});
 expect(screen.queryByText("试算结果")).toBeNull();
 expect(screen.getByText(/试算只保留/)).toBeTruthy();
 expect(vi.mocked(request).mock.calls.every(([url])=>!url.includes("decision"))).toBe(true);
});

it("shows only the currently chosen question's consequences before explicit adoption",async()=>{
 const posted:unknown[]=[];
 let done!:(v:unknown)=>void;
 vi.mocked(request).mockImplementation(async(path,init)=>{
   const body=JSON.parse(String(init?.body));
   if(path.endsWith("preview")) return body.question_id==="p"?new Promise(r=>{done=r}):{affected:[{id:"z",text:"判断乙"}]};
   if(path.endsWith("decision")){posted.push(body);return {}}
   return {...list,total:1,questions:["p","q"].map(id=>({id,text:"问题"+id,version:2,previous_id:null})),items:[
     {scenario_ref:"new",exact_only:true,baseline:8,scenario:3,baseline_languages:7,scenario_languages:3,
       added:0,removed:5,reweighted:1,changes:5,decisions:[]}]};
 });
 render(<PairingReview {...scope} scenario="new"/>);
 fireEvent.click(await screen.findByText("记录我对这份方案的判断"));
 fireEvent.change(screen.getByLabelText("适用问题"),{target:{value:"p"}});
 fireEvent.click(screen.getByText("采用此方案"));
 fireEvent.change(screen.getByLabelText("适用问题"),{target:{value:"q"}});
 fireEvent.click(screen.getByText("采用此方案"));
 await screen.findByText("判断乙");
 await act(async()=>{done({affected:[{id:"y",text:"判断甲"}]})});
 expect(screen.queryByText("判断甲")).toBeNull();
 expect(posted).toHaveLength(0);
 fireEvent.change(screen.getByLabelText("判断理由"),{target:{value:"观察对应"}});
 await act(async()=>fireEvent.click(screen.getByText("保存配对判断")));
 expect(posted).toMatchObject([{decision:{question_id:"q",disposition:"adopt",scenario_ref:"new"}}]);
});

it("previews withdrawal in the selected question and keeps other questions independent", async () => {
  const posted: unknown[] = [];
  vi.mocked(request).mockImplementation(async (path, init) => {
    const body = JSON.parse(String(init?.body));
    if (path.endsWith("preview")) return {
      affected: [{id: "now", text: "改配后的估计"}],
      restored: [{id: "then", text: "按原配对的估计"}],
    };
    if (path.endsWith("decision")) { posted.push(body); return {}; }
    return {
      ...list, total: 1,
      questions: [
        {id: "q", text: "甲", version: 2, previous_id: "adopted", adopted_scenario:"new"},
        {id: "b", text: "乙", version: 1, previous_id: null},
      ],
      items: [{
        scenario_ref: "new", exact_only: true, baseline: 8, scenario: 3,
        baseline_languages: 7, scenario_languages: 3, added: 0,
        removed: 5, reweighted: 0, changes: 5,
        decisions: [{ id:"adopted", active:true, question_id:"q",
          version:2, disposition:"adopt", reason:"仅核对直接匹配的语言" }],
      }],
    };
  });
  render(<PairingReview {...scope} scenario="new"/>);
  fireEvent.click(await screen.findByText("记录我对这份方案的判断"));
  const select = screen.getByLabelText("适用问题");
  fireEvent.change(select,{target:{value:"q"}});
  expect(screen.queryByText("采用此方案")).toBeNull();
  fireEvent.click(screen.getByText("撤回采用"));
  await screen.findByText("按原配对的估计");
  expect(screen.getByText("改配后的估计")).toBeTruthy();
  fireEvent.change(select,{target:{value:"b"}});
  expect(screen.queryByText("撤回采用")).toBeNull();
  expect(screen.queryByText("改配后的估计")).toBeNull();
  expect(posted).toHaveLength(0);
  fireEvent.change(select,{target:{value:"q"}});
  fireEvent.click(screen.getByText("撤回采用"));
  await screen.findByText("改配后的估计");
  fireEvent.change(screen.getByLabelText("判断理由"),{target:{value:"回到最初比较"}});
  await act(async()=>fireEvent.click(screen.getByText("保存配对判断")));
  expect(posted).toMatchObject([{ decision: {
    question_id:"q",disposition:"withdraw",scenario_ref:"new",previous_id:"adopted",
  }}]);
});
