import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { passageStart, reviewSummary, type ReadingStop } from "./reportMargins";

type Props = {
  content?: Document;
  active: boolean;
  changes: ReadingStop[];
  unplaced: boolean;
  resume?: string;
  remember: (path?: string)=>void;
  inset: (content:Document)=>number;
};

function stopsIn(content: Document) {
  return Array.from(content.querySelectorAll<HTMLElement>(".reading-change[data-passage]"));
}

function reveal(content: Document, path?: string) {
  let selected: HTMLElement | undefined;
  for (const marker of stopsIn(content)) {
    const open = !!path && marker.dataset.passage === path;
    if (open) selected = marker;
    const body = marker.querySelector<HTMLElement>(".change-body")!;
    if (open === body.hidden) body.hidden = !open;
    marker.querySelector(".change-toggle")?.setAttribute("aria-expanded",String(open));
  }
  return selected;
}

/** Use the existing table of contents as the review index while checking a
 * passage. The speed and order of navigation follow the printed edition. */
export function PassageNavigator({content,active,changes,unplaced,inset,resume,remember}:Props) {
  const [path, setPath] = useState<string | undefined>(resume);
  const index = changes.findIndex(stop=>stop.path===path);
  const current = changes[index];
  const nav = content?.querySelector<HTMLElement>('body > nav[aria-label="报告目录"]');
  const control = useRef<HTMLButtonElement>(null);

  function visit(position: number) {
    const view = content?.defaultView;
    if (!view || !content) return;
    const target = changes[position];
    const marker = reveal(content, target?.path);
    if (!marker) return;
    setPath(target.path);
    const edge = inset(content)+16;
    const start = passageStart(marker).getBoundingClientRect().top;
    // A figure can have several comparisons between its caption and the note.
    // Keep the passage at the top when both fit. For longer passages, reserve
    // space for the first explanation without scrolling past the toggle.
    const box = marker.getBoundingClientRect();
    const bottom = view.innerHeight - 16;
    const first = marker.querySelector(".change-reason, .change-current, .change-title");
    const end = first?.getBoundingClientRect().bottom ?? box.bottom;
    const visibleEnd = Math.min(end, box.top + Math.max(0, bottom - edge) / 2);
    const delta = Math.max(start - edge, visibleEnd - bottom);
    view.scrollBy({top:delta,behavior:"instant"});
    marker.querySelector<HTMLButtonElement>(".change-toggle")?.focus({preventScroll:true});
    remember(target.path);
  }

  function close(keepTrigger=false) {
    if(content) reveal(content);
    setPath(undefined);
    remember();
    if (!keepTrigger) control.current?.focus({preventScroll:true});
  }

  useEffect(()=>{
    if (!content || !active) return;
    if (path && !current) {
      setPath(undefined);
      remember();
    }
    reveal(content,current?.path);
    const click = (event:MouseEvent) => {
      const trigger = (event.target as Element | null)?.closest?.("button.change-toggle");
      const id = trigger?.closest<HTMLElement>("[data-passage]")?.dataset.passage;
      if (!id) return;
      event.preventDefault();
      if (id === current?.path) close(true);
      else visit(changes.findIndex(stop=>stop.path===id));
    };
    const escape = (event:KeyboardEvent) => {
      if (current && event.key==="Escape" && !event.defaultPrevented && !event.isComposing) {
        event.preventDefault();
        close();
      }
    };
    content.addEventListener("click",click);
    content.addEventListener("keydown",escape,true);
    if(nav && current) {
      nav.dataset.reviewing = "";
      const activeItem=nav.querySelector<HTMLElement>("button[aria-current]");
      if(activeItem && nav.scrollHeight > nav.clientHeight) {
        const box=activeItem.getBoundingClientRect(),bounds=nav.getBoundingClientRect();
        if(box.top<bounds.top || box.bottom>bounds.bottom)nav.scrollTop+=box.top-bounds.top-8;
      }
    }
    return ()=>{
      content.removeEventListener("click",click);
      content.removeEventListener("keydown",escape,true);
      if(nav)delete nav.dataset.reviewing;
    };
  },[content,active,changes,index,path,nav]);

  if(!changes.length && !unplaced) return null;
  return <>
    {nav && current && active && createPortal(<div className="review-index">
      <button type="button" onClick={()=>close()}>返回目录</button>
      <span>核对位置</span>
      {changes.map((stop,i)=>
        <button type="button" key={stop.path} aria-current={i===index?"location":undefined}
          title={stop.label} onClick={()=>visit(i)}>
          <span>{String(i+1).padStart(2,"0")}</span><span>{stop.label}</span>
        </button>
      )}
    </div>,nav)}
    <div className="report-change-notice" data-kind={changes.some(s=>s.status==="review")?"review":"reading"}>
      <span role="status">
        {reviewSummary(changes)}
        {unplaced && (changes.length?"，":"") + "部分引用暂时无法定位"}
      </span>
      {changes.length>0 && <div className="report-review-controls">
        {current && changes.length>1 && <>
          <button type="button" onClick={()=>visit((index+changes.length-1)%changes.length)}>上一处</button>
          <span aria-label="核对进度">{index+1} / {changes.length}</span>
        </>}
        <button ref={control} type="button"
          onClick={()=>current && changes.length===1 ? close() : visit((index+1)%changes.length)}
          disabled={!content}>
          {current ? changes.length===1 ? "收起" : index+1===changes.length ? "回到第一处" : "下一处"
            : changes.length===1 ? "定位到该段" : "逐处查看"}
        </button>
        {current && changes.length>1 && <button type="button" onClick={()=>close()}>收起</button>}
      </div>}
    </div>
  </>;
}
