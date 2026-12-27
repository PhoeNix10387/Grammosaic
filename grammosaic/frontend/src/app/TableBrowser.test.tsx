// @vitest-environment jsdom
import { cleanup,fireEvent,render,screen,waitFor } from '@testing-library/react';
import {afterEach,expect,it,vi} from 'vitest';
import {material} from '../test/materials';
import {TableBrowser,type TableActions} from './TableBrowser';
import {applyPairing,pairingMime,type SavedSample} from './tableInputs';
import {changeExplorationMaterials,explorationIdentity,materialExploration} from './explorationPages';
import * as client from '../shared/api/client';
vi.mock('../shared/ResearchElement',()=>({CiteSelection:()=>null,writeResearchElementDrag:vi.fn()}));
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
it("opens only the current study on demand, groups shared pairings and retains every sample",async()=>{
 const get=vi.spyOn(client,"request").mockResolvedValue({samples:[saved,other]});
 const actions:TableActions={research:"r",refresh:"a",canApply:true,open:vi.fn(),apply:vi.fn(),browse:vi.fn()};
 const {rerender}=render(<TableBrowser actions={actions} active={false}/>);
 expect(get).not.toHaveBeenCalled();
 rerender(<TableBrowser actions={actions} active/>);
 await screen.findByText(/310 对，271/);
 expect(get).toHaveBeenCalledTimes(1);expect(get).toHaveBeenCalledWith('/researches/r/materials/tables',expect.anything());
 fireEvent.click(screen.getByText('核对配对'));expect(actions.open).toHaveBeenCalledWith(saved,true);
 fireEvent.change(screen.getByRole('combobox'),{target:{value:"other"}});
 const button=screen.getByText('本页沿用');
 fireEvent.click(button); expect(actions.apply).toHaveBeenCalledWith(other,true);
 const dataTransfer={setData:vi.fn()};
 fireEvent.dragStart(button.closest("article")!,{dataTransfer});
 expect(dataTransfer.setData).toHaveBeenCalledWith(pairingMime,"other");
 fireEvent.click(screen.getByRole('button',{name:"共同样本"}));
 await waitFor(()=>expect(screen.getAllByText('查看原表')).toHaveLength(2));
});
