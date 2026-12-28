// @vitest-environment jsdom
import {cleanup, fireEvent, render, screen, act} from "@testing-library/react";
import {afterEach, it,expect,vi} from "vitest";
import {request} from "../../shared/api/client";
import {PairingReview} from "./PairingReview";
vi.mock("../../shared/api/client", async (original)=>({...await original<object>(),request:vi.fn()}));
afterEach(()=>{cleanup();vi.resetAllMocks()});
const scope={research:"study",sample:"abc",columns:{}};
const list={items:[],offset:0,next_offset:null,total:0,questions:[]};
const dialect = {
  name: "Ewe (Anlo)", object_id: "wals:ewa", glottocode: "angl1262",
  classification: {level: "dialect"},
};
const language = {
  name: "Ewe", object_id: "wals:ewe", glottocode: "ewee1241",
  classification: {level: "language"},
};
const columns = {
  a:{measurement_id:"grambank:GB059",name:"Grambank"},
  b:{measurement_id:"wals:81A",name:"WALS"},
  c:{measurement_id:"dplace:EA066",name:"社会"},
};
const readings = {
  materials:{
    a:{object_keys:[],status:"no_corresponding_object",exclusions:["no_corresponding_object"]},
    b:{object_keys:["wals:ewa"],status:"no_observation",exclusions:["no_observation"]},
    c:{object_keys:["dplace:dplace-dataset-ea:Ag37"],status:"usable",exclusions:[]},
  },
  observations:[
    {column_id:"b",kind:"gap",status:"no_observation"},
    {column_id:"c",kind:"original",observation_id:"ea-84189",value:"EA066-1",
      location:{ordinal:189843},observation_time:{raw:"1910"},source_citations:["rattray1932"]},
  ],
};

async function inspect(chosen: typeof language | null, state="matched", basis?:string) {
  const reuse=vi.fn();
  const pair = {
    society_name:"Awuna",society_key:"dplace:dplace-dataset-ea:Ag37",
    language_key:chosen?.object_id ?? null,language_name: chosen?.name ?? null,
    common_usable:false, fixed_match:{state,basis,qualification: chosen===dialect?"exact_glottocode":"language_to_dialect"},
  };
  const entry = {
    ...list, total:1,rows:[pair], society_count:1, matched_societies:chosen?1:0, usable_societies:0,
    matching:{language_source:"wals",selection:basis?"frozen":"explicit"},
  };
  const evidence = {
    ...list, total:1, society:{...dialect,name:"Awuna",source_id:"Ag37",time:{value:1910},language_level_glottocodes:["ewee1241"]},
    society_record:{_source_row:1536}, sample_member:pair, chosen_language:chosen,selected_language:dialect,
    measurement_evidence:chosen===dialect?readings:{materials:{},observations:[]},
    candidates:[{language:dialect,fixed_adoption:true,geography:{distance_km:646.4},
      recorded_candidate:{relationship:"exact_glottocode", reason:"selected_unique_eligible"}}],
  };
  vi.mocked(request).mockImplementation(async(path,options)=>{
    const body=JSON.parse(String(options?.body));
    if (body.view==="quality") return entry;
    if (body.view==="evidence") return evidence;
    if (body.view==="differences") return {...list,total:1,items:[{
      society:pair.society_name,before:chosen?.name,after:dialect.name,
      before_included:false,after_included:true,before_values:{},after_values:{},
    }]};
    if (path.endsWith("compare")) return {scenario_ref:"edited"};
    return {...list,total:1,items:[{
      scenario_ref:"edited",exact_only:false,changes:1,baseline:310,scenario:311,
      baseline_languages:271,scenario_languages:271,added:1,removed:0,reweighted:0,decisions:[],
    }]};
  });
  render(<PairingReview {...scope} columns={columns} onReusePairing={reuse}/>);
  fireEvent.click(screen.getByText("核对语言和社会"));
  fireEvent.click(await screen.findByRole("button",{name:/Awuna/}));
  await screen.findByText("本表对应");
  return reuse;
}

it("reads original rows and separates absent objects from missing measurements", async()=>{
  const reuse = await inspect(dialect);
  expect(screen.getByText(/参照库为 WALS/)).toBeTruthy();
  expect(screen.getByText(/社会表第 1536 行/)).toBeTruthy();
  expect(screen.getByText(/语言层级 ewee1241/)).toBeTruthy();
  expect(screen.getByText("无原观察")).toBeTruthy();
  expect(screen.getByText("没有对应对象")).toBeTruthy();
  expect(screen.getByText("wals:ewa")).toBeTruthy();
  fireEvent.click(screen.getByText(/原表第 189843 行/));
  expect(screen.getByText("观察编号 ea-84189")).toBeTruthy();
  expect(screen.getByText("观察时期 1910")).toBeTruthy();
  expect(screen.getByText("rattray1932")).toBeTruthy();
  fireEvent.click(screen.getByText(/库内候选与取舍/));
  expect(screen.getByText(/本表使用.*库内初选/)).toBeTruthy();
  expect(screen.queryByText("试用这项对应")).toBeNull();
  fireEvent.click(screen.getByText("沿用这张配对表"));
  expect(reuse).toHaveBeenCalledWith({sample_ref:"abc"});
  expect(vi.mocked(request)).toHaveBeenCalledTimes(2);
});

it("keeps the chosen language visible off-page and can trial the library choice again", async()=>{
  const reuse=await inspect(language,"matched","允许以整门语言代表这个社群。");
  expect(screen.getByText("本表对应").parentElement?.textContent).toContain("wals:ewe");
  expect(screen.getByText(/以整门语言代表/)).toBeTruthy();
  expect(screen.getByText(/库内初选为 .*wals:ewa/)).toBeTruthy();
  fireEvent.click(screen.getByText(/库内候选与取舍/));
  fireEvent.click(screen.getByText("试用这项对应"));
  fireEvent.click(await screen.findByText("沿用这个配对方案"));
  expect(reuse).toHaveBeenCalledWith({sample_ref:"abc",scenario_ref:"edited"});
  const comparison=vi.mocked(request).mock.calls.find(([path])=>path.endsWith("compare"));
  expect(JSON.parse(String(comparison?.[1]?.body)).changes[0].language_key).toBe("wals:ewa");
  expect(vi.mocked(request).mock.calls.some(([url])=>url.includes("decision"))).toBe(false);
});

it.each([
  ["withheld_assignment","暂不配对"],
  ["outside_reused_pairing","不在沿用的配对表中"],
  ["excluded_non_exact","仅保留同码配对"],
])("never labels the library default as used for %s", async(state, expected)=>{
  await inspect(null,state,"核对社群范围。");
  const line=screen.getByText("本表对应").parentElement?.textContent;
  expect(line).toContain(expected);
  expect(line).not.toContain("Ewe");
  expect(screen.getByText(/库内初选为 .*本表未采用/)).toBeTruthy();
  expect(screen.queryByText("试算暂不配对")).toBeNull();
  expect(screen.queryByText(/本表使用|底本所用/)).toBeNull();
  expect(screen.getByText("试用这项对应")).toBeTruthy();
});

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

it("reads small changes on a cited scenario and switches to the new scenario on the same sample", async () => {
  vi.mocked(request).mockImplementation(async (_path, init) => {
    const body = JSON.parse(String(init?.body));
    if (body.view === "alternatives") return {
      ...list, total: 1, items: [{
        scenario_ref: body.selected_scenario, changes: 1, baseline: 9,
        scenario: body.selected_scenario === "changed" ? 9 : 8, decisions: [],
        baseline_languages: 9, baseline_language_object_levels: {language: 9},
        scenario_languages: body.selected_scenario === "changed" ? 9 : 8,
        scenario_language_object_levels: body.selected_scenario === "changed"
          ? {language: 8, dialect: 1} : {language: 8},
      }],
    };
    expect(body.view).toBe("differences");
    const changed = body.scenario_ref === "changed";
    return {...list, total: 1, items: [{
      society: "甲", before: "甲语", after: changed ? "乙语" : null,
      before_included: true, after_included: changed, before_values: {}, after_values: {},
    }]};
  });
  const {rerender} = render(<PairingReview {...scope} scenario="changed" />);
  const first = await screen.findByText(/甲语 → 乙语/);
  expect(first.closest("details")?.open).toBe(true);
  expect(screen.getByText(/原样本涉及 9 种语言，本方案涉及 9 个语言侧对象（语言 8、方言 1）/)).toBeTruthy();
  rerender(<PairingReview {...scope} scenario="withheld" />);
  expect((await screen.findByText(/甲语 → 无对应/)).closest("details")?.open).toBe(true);
  expect(screen.getByText(/原样本涉及 9 种语言，本方案涉及 8 种语言/)).toBeTruthy();
  expect(screen.queryByText(/方言 1/)).toBeNull();
  expect(screen.getByText("退出样本")).toBeTruthy();
  expect(screen.queryByText(/甲语 → 乙语/)).toBeNull();
  expect(vi.mocked(request).mock.calls.map(([,init]) => JSON.parse(String(init?.body)).view))
    .toEqual(["alternatives", "differences", "alternatives", "differences"]);
});

it("shows only the currently chosen question's consequences before explicit adoption",async()=>{
 const posted:unknown[]=[];
 let done!:(v:unknown)=>void;
 vi.mocked(request).mockImplementation(async(path,init)=>{
   const body=JSON.parse(String(init?.body));
   if(path.endsWith("preview")) return body.question_id==="p"?new Promise(r=>{done=r}):{affected:[{id:"z",text:"判断乙"}]};
   if(path.endsWith("decision")){posted.push(body);return {}}
   if(body.view==="differences") return list;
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
    if (body.view === "differences") return list;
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
