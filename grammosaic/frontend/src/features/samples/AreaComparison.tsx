import { useState } from "react";
import { request } from "../../shared/api/client";
import { formatPoints } from "../../shared/formatNumber";
import { askAboutSelection } from "../../shared/ResearchElement";
import { useObjectRead } from "../../shared/useObjectRead";
import { type FigureReference, type TableExploration } from "../code/chartMemberTables";
import type {Sample, SampleSource} from "./sampleRecords";
import "./area-comparison.css";

type Comparison = NonNullable<TableExploration["compare"]>;
const labels = new Map([
  ["Eurasia","欧亚"],["North America","北美"],["South America","南美"],
  ["Papunesia","巴布亚与大洋洲"],["Africa","非洲"],["Australia","澳大利亚"],
]);

export function areaShares(sample: Sample, comparison: Comparison, local: boolean) {
  const {numerator,denominator} = comparison;
  const codes = sample.macroarea_by_row ?? {};
  const selected = new Set(numerator);
  const areas = new Map<string,number[]>();
  for(const i of denominator) {
    const a = codes[i] ?? "";
    if(!areas.has(a)) areas.set(a,[]);
    areas.get(a)!.push(i);
  }
  return [...areas].map(([key,all])=>{
    const focus=all.filter(i=>selected.has(i));
    const base=local?all:numerator;
    return {key,label:labels.get(key)??(key||"地区不详"),focus,base,
      rate:base.length?focus.length/base.length:null};
  }).sort((a,b)=>Number(!a.key)-Number(!b.key)||b.focus.length-a.focus.length||b.base.length-a.base.length||a.key.localeCompare(b.key));
}

export function AreaComparison({path,source,comparison,chart,unit,show,selected,select}:{
  path:string; source:SampleSource; comparison:Comparison; chart: FigureReference;
  unit?:string; show: (rows:number[])=>void; selected: Set<number>; select:(rows:number[])=>void;
}) {
  const [local,setLocal] = useState(false);
  const read=useObjectRead(JSON.stringify([path,comparison.denominator]), signal=>request<Sample>(path,{
    signal, method:"POST", body: JSON.stringify(comparison.denominator),
  }));
  if (read.error) return <p role="alert">无法核对整组地区。{read.error}<button onClick={read.retry}>再试一次</button></p>;
  if (!read.value) return <p role="status">正在核对整组的地区记录…</p>;
  const areas=areaShares(read.value,comparison,local);
  const n=comparison.numerator.length;
  const isLanguage = !!unit?.includes("语言") && Object.keys(read.value.source_rows_by_language??{}).length === comparison.denominator.length && !read.value.unidentified_records;
  const what=isLanguage?"种语言":"条记录";
  const query=(rows:number[],referenceRows:number[])=>{
    if (!chart.member_focus) return;
    askAboutSelection(source.researchId,{...chart,member_focus:{...chart.member_focus,
      row_indices:rows,reference_rows:referenceRows,role:"records"}});
  };
  return <section className="area-share" aria-label="地区对照">
    <div className="area-share-intro">
      <h3>{local ? "在各地区，这一档占整组的多少？" : "这一档的 " + n + " " + what + "来自哪里？"}</h3>
      <div className="sample-views" role="group" aria-label="比较的分母">
        <button type="button" aria-pressed={!local} onClick={()=>setLocal(false)}>来自哪里</button>
        <button type="button" aria-pressed={local} onClick={()=>setLocal(true)}>在当地占多少</button>
      </div>
    </div>
    <p>{local ? "各地区分别用当地整组的数量作分母。小组的比例可能只由一两条记录决定。"
      : "每行都用所选的 " + n + " " + what + "作分母。换一种问法，可以看当地整组里有多少属于这一档。"}</p>
    <div className="area-share-row area-share-head">
      <span>地区</span><span>0%<span>100%</span></span><span>{local?"这一档 / 当地整组":"该地区 / 这一档"}</span><span>占比</span>
    </div>
    {areas.map(({key,label,focus,base,rate})=><div className="area-share-row" key={key}
      data-selected={focus.length>0 && selected.size===focus.length && focus.every(i=>selected.has(i)) || undefined}>
      <button type="button" disabled={!focus.length} title="在地图与谱系中标示这批成员" onClick={()=>select(focus)}>{label}</button>
      <div className="area-share-track"><i style={{width:100*(rate??0)+"%"}}/></div>
      <b>{focus.length} / {base.length}</b>
      <span>{rate==null?"无可比记录": formatPoints(rate*100)+"%"}</span>
      {focus.length>0 && <div><button type="button" aria-label={"查看"+label+"的"+focus.length+"条原行"} onClick={()=>show(focus)}>名单</button>
        <button type="button" aria-label={"询问助手，"+label+" "+focus.length+"/"+base.length} onClick={()=>query(focus,base)}>追问</button></div>}
    </div>)}
    <details><summary>地区来源与覆盖</summary>
      <p>以{Object.keys(read.value.language_sources??{}).length ? "保存的来源键查对应语言目录中的地区" : "保存的原表地区列为准"}。整组共 {comparison.denominator.length} 条记录。地区不详的记录保留在原组内。</p>
      {Object.entries(read.value.language_sources??{}).map(([name,id])=><p key={name}>{name === "wals"?"WALS":"Grambank"} 版本 {id}</p>)}
    </details>
  </section>;
}
