import { useEffect, useLayoutEffect, useState } from "react";
import { createPortal } from "react-dom";
import { request } from "../../shared/api/client";
import { useObjectRead } from "../../shared/useObjectRead";
import { CitedMessage, CitedRows, type Excerpt } from "../evidence/SourceReadings";
import { originalAt } from "./reportOriginals";
import { codePart } from "../evidence/codeLocator";

type Slot={call:HTMLAnchorElement; note:HTMLElement; holder:HTMLElement};
type Props={
  content:Document; active:boolean; research:string; addresses:string[];
  remember:(index:number,top:number)=>void;
};

function targets({call,note}:Slot,addresses:string[]){
  // The other anchors in the appendix are companion downloads. Keep the
  // selected cells here, with their own identities, even beside a full file.
  const links = Array.from(note.querySelectorAll<HTMLAnchorElement>(".evidence-links a[data-basis]"));
  const figureLinks=new Map<HTMLAnchorElement,string>();
  const finding=call.closest("article.finding");
  // Figures belong to their finding, never to other uses of the source table.
  if(finding && finding.querySelector(".report-claim")===call.closest(".report-claim")){
    for(const figure of finding.querySelectorAll<HTMLElement>(":scope > .report-figure")){
      const link = figure.querySelector<HTMLAnchorElement>(
        ":scope > .figure-reading > .figure-tools > a[data-basis]",
      );
      if (link) {
        links.push(link);
        figureLinks.set(link, figure.querySelector(".figure-number")?.textContent||"原图");
      }
    }
  }
  const seen=new Set<string>();
  const items=links.flatMap(link=>{
    const index=Number(link.dataset.basis);
    const address=addresses[index];
    if (address && seen.has(address))return [];
    if(address)seen.add(address);
    const label=link.textContent??"打开原件";
    let selected;
    try{selected=originalAt(address)}catch{ /* Preserve the unreadable link and the rest of the paragraph. */ }
    const source=selected?.kind==="evidence" && (["observation","passage","message"].includes(selected.target.kind)
        || (selected.target.kind==="measurement" && selected.target.pointer))
      ? selected.target:undefined;
    const file=selected?.kind==="code" && selected.artifact_name;
    const part=selected?.kind==="evidence" ? selected.target : undefined;
    let name=label;
    if(figureLinks.has(link)) name=figureLinks.get(link)!;
    else if(selected?.kind==="code"){
      if(!file) name="运行记录";
      else if(selected.row_indices?.length) name=file+"（"+
        (selected.row_indices.length===1 ? codePart(selected) : selected.row_indices.length+" 行")+"）";
    }else if(part?.kind==="record"){
      name=part.pointer?.startsWith("/key_comparisons/") ? "比较依据" : "原判断";
    }
    if (selected?.kind === "code" && selected.member_focus && Array.isArray(selected.member_focus.row_indices))
      name += "　" + codePart(selected);
    return [{link,index,source,name,unresolved:!selected,label}];
  });
  return items;
}

function ParagraphSources({slot,addresses,research,close}:{
  slot:Slot;addresses:string[];research:string;close:()=>void;
}){
  const locations=targets(slot,addresses);
  const sources=locations.filter(l=>l.source);
  const body=JSON.stringify(sources.map(l=>l.source));
  const read=useObjectRead(sources.length ? JSON.stringify([research,body]):null,signal=>
    request<(Excerpt|null)[]>("/researches/"+encodeURIComponent(research)+"/evidence/excerpts",
      {method:"POST",body,signal,readOnly:true}));
  const items=locations.map(l=>({...l,value:read.value?.[sources.indexOf(l)]}));
  const rows=items.flatMap(l=>l.value?.row?[{row:l.value.row,index:l.index}]:[]);
  const messages=items.filter(l=>l.value?.message_id);
  const more=items.filter(l=>!l.value?.message_id && !l.value?.row && (!l.source || !read.pending))
    .map(l=>({...l,name:l.value?.label||l.name}));
  const references=Array.from(slot.note.querySelectorAll<HTMLAnchorElement>(".evidence-links a:not([data-basis])"));
  const attachments=Array.from(slot.note.querySelectorAll<HTMLAnchorElement>("a[download]"));
  const inlineTitle = rows.length ? (messages.length?"原表与研究记录":"原表记录") : "本段依据";
  useLayoutEffect(()=>{
    const frame=requestAnimationFrame(()=>{
      const box=slot.holder.getBoundingClientRect(), view=slot.holder.ownerDocument.defaultView;
      if(!view || !view.innerHeight || !box.height)return;
      if(box.bottom>view.innerHeight-48 && box.top>110){
        view.scrollBy({top:Math.min(box.top-110,Math.max(box.top-view.innerHeight*.40,box.bottom-view.innerHeight+48)),behavior:"instant"});
      }
    });
    return ()=>cancelAnimationFrame(frame);
  },[slot,read.value,read.error]);
  return <>
    <div className="note-title"><strong>{inlineTitle}</strong><button type="button" onClick={close}>收起</button></div>
    {read.pending && <p role="status">正在读取引用位置…</p>}
    {read.error && <p role="alert">原件位置暂时无法读取。<button onClick={read.retry}>重新读取</button></p>}
    {rows.length>0 && <CitedRows research={research} items={rows}/>}
    {messages.map(({value,index})=><CitedMessage key={index} research={research} excerpt={value!} index={index} navigate/>)}
    {(more.length>0 || references.length>0 || attachments.length>0) && <div className="note-other">
      {references.map((link,i)=><a href={link.getAttribute("href")!} key={"ref"+i}>{link.textContent}</a>)}
      {more.map(item=>{
        const {link,index,value,name,unresolved,label}=item;
        const similar=more.filter(other=>other.name===name);
        const ordinal=similar.length>1?"（"+(similar.indexOf(item)+1)+"）":"";
        return <a key={index} href={link.href} data-basis={index} className="workbench-evidence-link"
            title={value?.text || (label!==name?label:link.title||undefined)} target="_blank" rel="noopener noreferrer">
          {name}{ordinal}{(unresolved||value?.unavailable) && "（原件待核实）"}
        </a>
      })}
      {attachments.length>0 && <a href={"#"+slot.note.id}>查看附件及说明</a>}
    </div>}
  </>;
}

/** Render the live reading next to this paragraph. The exported report and
 * the normal URL of each citation remain usable without the application. */
export function InlineNotes({content,active,research,addresses,remember}:Props){
  const [slot,setSlot]=useState<Slot>();
  const current=slot?.holder.ownerDocument===content ? slot:undefined;
  function close(){
    if(!current)return;
    current.call.focus({preventScroll:true});
    const rect=current.call.getBoundingClientRect();
    if(rect.top<64 || rect.bottom>(content.defaultView?.innerHeight||0))current.call.scrollIntoView?.({block:"center"});
    setSlot(undefined);
  }

  useLayoutEffect(()=>{
    if(!current)return;
    const {call,holder}=current;
    call.setAttribute("aria-expanded","true");
    holder.hidden=false;
    return ()=>{
      holder.hidden=true;
      call.setAttribute("aria-expanded","false");
    };
  },[current]);

  useLayoutEffect(()=>{
    if(!active)return;
    const map=new Map<HTMLAnchorElement,Slot>();
    for(const call of content.querySelectorAll<HTMLAnchorElement>(".report-note-call")){
      const note=content.getElementById(call.hash.slice(1));
      const claim=call.closest(".report-claim");
      if(!claim || !note?.querySelector("a[data-basis]"))continue;
      const id="inline-"+note.id;
      let holder=content.getElementById(id);
      if(!holder){
        holder=content.createElement("aside");
        holder.className="inline-note";
        holder.id=id;
        holder.setAttribute("aria-label","本段依据");
        holder.hidden=true;
        claim.after(holder);
      }
      call.setAttribute("aria-controls",id);
      call.setAttribute("aria-expanded",String(!holder.hidden));
      map.set(call,{call,holder,note});
    }
    const open=(event:MouseEvent)=>{
      if(event.defaultPrevented||event.button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;
      const node=(event.target as Element|null)?.closest?.<HTMLAnchorElement>("a.report-note-call");
      const next=node && map.get(node);
      if(!next)return;
      event.preventDefault();
      setSlot(prev=>prev?.call===next.call?undefined:next);
    };
    content.addEventListener("click",open);
    return ()=>content.removeEventListener("click",open);
  },[content,active]);
  useEffect(()=>{
    if(!current||!active)return;
    function rememberPosition(e:MouseEvent){
      const button=(e.target as Element|null)?.closest?.<HTMLElement>("[data-return-index]");
      if(button)remember(Number(button.dataset.returnIndex),button.getBoundingClientRect().top);
    }
    function escape(e:KeyboardEvent){
      if(e.key==="Escape" && !e.isComposing && !e.defaultPrevented){
        e.preventDefault();
        close();
      }
    }
    content.addEventListener("click",rememberPosition,true);
    content.addEventListener("keydown",escape,true);
    return ()=>{
      content.removeEventListener("click",rememberPosition,true);
      content.removeEventListener("keydown",escape,true);
    };
  });
  return current ? createPortal(<ParagraphSources research={research} slot={current}
    addresses={addresses} close={close}/>, current.holder):null;
}
