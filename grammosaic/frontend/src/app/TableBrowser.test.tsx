// @vitest-environment jsdom
import { cleanup,fireEvent,render,screen,waitFor } from '@testing-library/react';
import {afterEach,expect,it,vi} from 'vitest';
import {material} from '../test/materials';
import {TableBrowser,type TableActions} from './TableBrowser';
import { PairingTools } from "./PairingTools";
import {applyPairing,pairingMime,type SavedSample} from './tableInputs';
import {changeExplorationMaterials,explorationIdentity,materialExploration} from './explorationPages';
import * as client from '../shared/api/client';
import * as evidence from "../features/evidence/EvidenceReader";
afterEach(()=>{cleanup();vi.restoreAllMocks()});
const old=material({id:"grambank:GB059",sha256:"old"},"领属");
const newMeasure=material({id:"grambank:GB043",sha256:"new"},"名词双数");
const society=material({id:"dplace:EA066",sha256:"s"},"社会分层");
const wals=material({id:"wals:81A",sha256:"w"},"语序");
const all=[old,newMeasure,society,wals];
const saved:SavedSample={
 sample_ref:"original",counterfactual:false,unit:"language_society_pair",count:310,language_count:271,society_count:310,
 columns:[old,wals,society].map(m=>({id:m.id,measurement_id:m.measurement.id,name:m.name,material:m,unit:m.scope.kind})),
 matching:{selection:"explicit",population_id:"p",matching_id:"p",society_collection_id:"ea",language_source:"wals",table_ref:"same"}
};
const pairTitle = "Grambank GB059 × WALS 81A × D-PLACE EA066";
const origin={sample_ref:saved.sample_ref};
const other:SavedSample={...saved,sample_ref:"other",count:349,matching:{...saved.matching!,selection:"frozen",reused_from:origin}};
it("keeps the correspondence, clears old highlights and prevents a silent change of reference",()=>{
 const first=applyPairing(saved,origin,all);
 const changed=changeExplorationMaterials({...first,common_sample_ref:"old",selection_label:"other",object_keys:["A"]},[newMeasure.id,wals.id,society.id],all,[newMeasure]);
 expect(changed.query).toMatchObject({pairing_from:origin,matching_language_source:"wals",society_collection_id:"ea",input_materials:[newMeasure,wals,society]});
 expect(changed.common_sample_ref).toBeNull();expect(changed.selection_label).toBeNull();
 const alt=applyPairing(saved,{...origin,scenario_ref:"alternative"},all,changed);
 expect(explorationIdentity(changed)).not.toEqual(explorationIdentity(alt));
 expect(()=>changeExplorationMaterials(first,[newMeasure.id,society.id],all,[newMeasure])).toThrow(/原参照库/);
 expect(()=>applyPairing(saved,origin,[society,wals])).toThrow(/排除/);
 expect(()=>applyPairing(saved,{sample_ref:"elsewhere"},all)).toThrow(/原样本/);
 const current=applyPairing(saved,origin,all,materialExploration([newMeasure.id,wals.id,society.id]));
 expect(current.query.input_materials).toEqual([newMeasure,wals,society]);
 expect(current.query.variables).toEqual(changed.query.variables);
});
it("keeps the page's sample-only measurements and never discards a selection when the pairing is already applied", () => {
 const original=applyPairing(saved,origin,all);
 const query={...original.query, variables:[wals.id,society.id], sample_variables:original.query.variables};
 const page={...original,query,object_keys:["pair:a"],reading:{view:"missing" as const}};
 expect(applyPairing(saved,origin,all,page)).toBe(page);
 const changed=applyPairing(saved,{...origin,scenario_ref:"alternative"},all,page);
 expect(changed.query).toMatchObject({variables:query.variables,sample_variables:query.sample_variables});
 expect(changed.query.input_materials).toEqual([wals,society,old]);
 expect(changed.object_keys).toBeFalsy();
 expect(()=>applyPairing(saved,origin,all,{...page,query:{...query,input_materials:[wals,society]}})).toThrow(/尚未登记/);
});
it("opens only the current study on demand, groups shared pairings and retains every sample",async()=>{
 const get=vi.spyOn(client,"request").mockResolvedValue({samples:[saved,other]});
 const actions:TableActions={research:"r",refresh:"a",canApply:true,open:vi.fn(),apply:vi.fn(),browse:vi.fn()};
 const {rerender}=render(<TableBrowser actions={actions} active={false}/>);
 expect(get).not.toHaveBeenCalled();
 rerender(<TableBrowser actions={actions} active/>);
 await screen.findByText(/310 对，271/);
 expect(get).toHaveBeenCalledTimes(1);expect(get).toHaveBeenCalledWith('/researches/r/materials/tables',expect.anything());
 expect(screen.queryByText("核对配对")).toBeNull();
 fireEvent.click(screen.getByRole("button", {name:"探索原表"}));
 expect(actions.apply).toHaveBeenCalledWith(saved,false);
 fireEvent.click(screen.getByRole("button", {name: pairTitle, description: /^核对配对/}));expect(actions.open).toHaveBeenCalledWith(saved,true);
 fireEvent.change(screen.getByRole('combobox'),{target:{value:"other"}});
 rerender(<TableBrowser actions={actions} active compact/>);
 expect(screen.getByRole("combobox")).toHaveProperty("value", "other");
 rerender(<TableBrowser actions={actions} active/>);
 expect(screen.getByRole("combobox")).toHaveProperty("value", "other");
 expect(get).toHaveBeenCalledTimes(1);
 fireEvent.click(screen.getByRole("button", {name: pairTitle}));
 expect(actions.open).toHaveBeenLastCalledWith(other, true);
 const button=screen.getByText('本页沿用');
 fireEvent.click(button); expect(actions.apply).toHaveBeenCalledWith(other,true);
 const dataTransfer={setData:vi.fn()};
 fireEvent.dragStart(button.closest("article")!,{dataTransfer});
 expect(dataTransfer.setData).toHaveBeenCalledWith(pairingMime,"other");
 fireEvent.click(screen.getByRole('button',{name:"共同样本"}));
 await waitFor(()=>expect(screen.getAllByRole("button", {name: pairTitle, description: /^查看原表/})).toHaveLength(2));
 expect(screen.queryByText("查看原表")).toBeNull();
 fireEvent.click(screen.getAllByRole("button", {name: pairTitle, description: /^查看原表/})[1]);
 expect(actions.open).toHaveBeenLastCalledWith(other, false);
});

it("opens an observation by title with its saved target and disables unavailable originals", async () => {
  const target = { kind: "knowledge", id: "entry", revision: 3 };
  const reader = vi.spyOn(evidence, "EvidenceReader").mockReturnValue(<div>原件</div>);
  vi.spyOn(client, "request").mockImplementation(async path => path.endsWith("/tables")
    ? { samples: [] }
    : { total: 2, items: [
        { id: "one", title: "领属编码", row_count: 24, revision: 3, target },
        { id: "two", title: "未定位编码", row_count: 5, revision: 1, target: null },
      ] });
  const actions: TableActions = {
    research: "r", refresh: "v", canApply: false, open: vi.fn(), apply: vi.fn(), browse: vi.fn(),
  };
  render(<TableBrowser actions={actions} active />);
  fireEvent.click(screen.getByRole("button", { name: "多行观察" }));
  const title = await screen.findByRole("button", { name: "领属编码" });
  expect(screen.queryByRole("button", { name: "查看编码与原件" })).toBeNull();
  const unavailable = screen.getByRole("button", { name: "未定位编码" });
  expect(unavailable).toHaveProperty("disabled", true);
  fireEvent.click(unavailable);
  expect(reader).not.toHaveBeenCalled();
  fireEvent.click(title);
  expect(reader.mock.calls[0][0]).toMatchObject({ research: "r", target });
  expect(actions.open).not.toHaveBeenCalled();
});

it("only offers search for a populated directory and leaves a zero-match filter editable", async () => {
  const single = { ...saved, matching: null };
  vi.spyOn(client, "request").mockImplementation(async (path) =>
    path.endsWith("/tables") ? { samples: [single] } : { total: 0, items: [] });
  const actions: TableActions = {
    research: "r", refresh: "v", canApply: false, open: vi.fn(), apply: vi.fn(), browse: vi.fn(),
  };
  render(<TableBrowser actions={actions} active />);
  await screen.findByText(/一起探索语言和社会测量后/);
  expect(screen.queryByRole("searchbox")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "共同样本" }));
  const search = screen.getByRole("searchbox", { name: "查找表中测量" });
  fireEvent.change(search, { target: { value: "并无此项" } });
  expect(screen.getByText("没有符合条件的表。")).toBeTruthy();
  expect(screen.getByRole("searchbox")).toBe(search);
  fireEvent.change(search, { target: { value: "" } });
  expect(screen.getByRole("button", { name: pairTitle })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "多行观察" }));
  await screen.findByText(/还没有保存逐条观察的编码表/);
  expect(screen.queryByRole("search")).toBeNull();
});

it("keeps the original pair accessible without opening a replacement form that cannot be completed", () => {
  const current = [wals, society];
  const release = vi.fn(), replace = vi.fn();
  const reference = applyPairing(saved, { ...origin, scenario_ref: "alternate" }, all,
    materialExploration(current.map(m => m.id)));
  const props = { research: "r", reference, current, release, replace };
  const view = render(<PairingTools {...props} available={all} />);
  const drag = screen.getByText("原配对表").closest('[draggable="true"]')!;
  expect(drag.textContent).not.toContain("备选配对");
  expect(drag.parentElement?.textContent).toContain("的备选配对");
  const dataTransfer = { setData: vi.fn() };
  fireEvent.dragStart(drag, { dataTransfer });
  expect(JSON.parse(dataTransfer.setData.mock.calls[0][1]).references).toEqual([
    { kind: "common_sample", sample_ref: saved.sample_ref },
  ]);
  expect(screen.queryByRole("button", { name: "替换测量" })).toBeNull();
  expect(screen.getByRole("button", { name: "取消沿用" })).toBeTruthy();
  const replacement = material({ id: "wals:82A", sha256: "new" }, "主谓语序");
  view.rerender(<PairingTools {...props} available={[...all, replacement]} />);
  fireEvent.click(screen.getByRole("button", { name: "替换测量" }));
  const choices = screen.getByRole("combobox", { name: "新测量" }) as HTMLSelectElement;
  expect(Array.from(choices.options, o => o.value)).toEqual(["", replacement.id]);
  fireEvent.change(choices, { target: { value: replacement.id } });
  fireEvent.click(screen.getByRole("button", { name: "替换" }));
  expect(replace).toHaveBeenCalledWith(wals.id, replacement);
  expect(release).not.toHaveBeenCalled();
});

it("keeps the first visible table and valid pagination across compact and expanded sizes", async () => {
  const samples = Array.from({ length: 25 }, (_, i) => ({
    ...saved, sample_ref: "sample-" + i, matching: { ...saved.matching, table_ref: "pair-" + i },
  }));
  const get = vi.spyOn(client, "request").mockResolvedValue({ samples });
  const actions: TableActions = {
    research: "r", refresh: "v", canApply: false, open: vi.fn(), apply: vi.fn(), browse: vi.fn(),
  };
  const { rerender } = render(<TableBrowser actions={actions} active compact />);
  fireEvent.click(await screen.findByRole("button", { name: "下一页" }));
  const first = screen.getAllByRole("button", { name: pairTitle })[0];
  fireEvent.click(screen.getByRole("button", { name: "配对表", pressed: true }));
  expect(screen.getAllByRole("button", { name: pairTitle })[0]).toBe(first);
  rerender(<TableBrowser actions={actions} active />);
  expect(screen.getAllByRole("button", { name: pairTitle })[0]).toBe(first);
  fireEvent.click(first);
  expect(actions.open).toHaveBeenCalledWith(samples[12], true);
  fireEvent.click(screen.getByRole("button", { name: "上一页" }));
  rerender(<TableBrowser actions={actions} active compact />);
  expect(screen.getByRole("button", { name: "上一页" })).toHaveProperty("disabled", true);
  fireEvent.click(screen.getAllByRole("button", { name: pairTitle })[0]);
  expect(actions.open).toHaveBeenLastCalledWith(samples[0], true);
  expect(get).toHaveBeenCalledTimes(1);
});
