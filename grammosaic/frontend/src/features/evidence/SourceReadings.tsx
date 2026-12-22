import { useContext, useState } from "react";
import { MarkdownReading } from "../../shared/MarkdownReading";
import { ReplyReading } from "../assistant/ReplyReading";
import type { components } from "../../shared/api/generated";
import "./source-readings.css";

export type Excerpt = components["schemas"]["SourceExcerpt"];
export type CitedRow = components["schemas"]["CitedRow"];

export function CitedRows({ research, items }: {
  research:string;
  items:{row:CitedRow; index:number}[];
}) {
  const reader = useContext(ReplyReading);
  const files = reader?.research===research ? reader.files : undefined;
  // A filename, an object key or an equal cell value cannot identify a row.
  const ambiguous = (row:CitedRow)=>items.some(x=>x.row.filename===row.filename && x.row.file_id!==row.file_id);
  const versions=[...new Set(items.map(({row})=>row.file_id))];
  return <div className="cited-rows">
    <table>
      <thead><tr><th>原表</th><th>行号</th><th>原始记录</th></tr></thead>
      <tbody>{items.map(({row,index})=>{
        const found=files?.find(f=>f.id===row.file_id && f.sha256===row.sha256);
        const name=ambiguous(row) ? (row.path||row.filename)+"（"+(versions.indexOf(row.file_id)+1)+"）" : row.filename;
        return <tr key={index}>
          <td>{found && reader ? <button type="button" className="source-action" data-return-index={index}
              title={row.path??row.filename} aria-label={"打开"+name+"第"+row.number+"行"}
              onClick={()=>reader.openTable({reading:found,row:row.number,expected:row})}>{name}</button> : name}
             {!found && files && <small>仅有当时的读数</small>}
          </td>
          <td>{row.number}</td>
          <td>{row.cells.map((value,i)=><span key={i} className="cited-cell">
            <small>{row.columns[i]||"第 "+(i+1)+" 列"}</small>
            {value===""?<em>空值</em>:value}
          </span>)}</td>
        </tr>
      })}</tbody>
    </table>
    <small>行号以表头为第 1 行</small>
  </div>;
}

export function CitedMessage({ research, excerpt, index, navigate }: {
  research:string;
  excerpt:Excerpt;
  index:number;
  navigate?:boolean;
}) {
  const reader=useContext(ReplyReading);
  const [expanded, setExpanded] = useState(false);
  const jump=navigate && reader?.research===research && reader.openMessage;
  const at=excerpt.at && new Date(excerpt.at);
  const assistant = excerpt.message_role === "assistant";
  const folded = assistant && navigate;
  const caption = <>
    {excerpt.label}
    {at && Number.isFinite(at.valueOf()) && <time dateTime={at.toISOString()}>{at.toLocaleString("zh-CN",
      {year:"numeric",month:"long",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false})}</time>}
  </>;
  const quote = <blockquote>{assistant
    ? <MarkdownReading text={excerpt.text ?? ""}/>
    : excerpt.text}</blockquote>;
  return <figure className="cited-message">
    {folded ? <details onToggle={event => setExpanded(event.currentTarget.open)}>
      <summary>{caption}</summary>
      {expanded && quote}
    </details> : quote}
    {(!folded || (jump && excerpt.message_id)) && <figcaption>
      {!folded && caption}
      {jump && excerpt.message_id && <button type="button" className="source-action"
        data-return-index={index} onClick={()=>jump(excerpt.message_id!)}>查看当时的讨论</button>}
    </figcaption>}
  </figure>
}
