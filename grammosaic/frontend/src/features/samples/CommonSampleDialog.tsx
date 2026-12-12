import { useState } from "react";
import { request } from "../../shared/api/client";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { requestResearchAttachment } from "../../shared/ResearchElement";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { useRelationshipRead } from "../analysis/useRelationships";
import { CommonSampleFormation, type Sample } from "./CommonSampleFormation";
import "./common-sample.css";

export function CommonSampleDialog({ research, sampleRef, axes, paired: knownPaired, startWithFormation = false, close }: {
  research: string;
  sampleRef: string;
  axes?: string[];
  paired?: boolean;
  startWithFormation?: boolean;
  close: () => void;
}) {
  const [exact, setExact] = useState(false);
  const [showRows, setShowRows] = useState(false);
  const [showFormation, setShowFormation] = useState(startWithFormation);
  const [offset, setOffset] = useState(0);
  const table = axes?.length === 2 && !showRows;
  const body = JSON.stringify({ sample_ref: sampleRef, exact_only: exact,
    view: table ? "table" : "members", column_ids: table ? axes : undefined, offset, limit: 20 });
  const read = useRelationshipRead(research + body, signal => request<Sample>(
    `/researches/${research}/samples/read`, { method: "POST", body, signal },
  ));
  const value = read.value;
  const single = value ? Object.keys(value.columns).length === 1 : startWithFormation && !axes;
  const title = single ? "单项样本" : "共同样本";
  const paired = knownPaired ?? value?.unit === "language_society_pair";
  const reference = value && { kind: "common_sample" as const, sample_ref: value.sample_ref };
  const cells = value?.table;
  const counts = new Map(cells?.cells.map((cell) => [JSON.stringify([cell.row, cell.column]), cell.members]));
  const unit = paired ? "对语言–社会配对" : value?.unit === "original_language" ? "条语言记录" : "条社会记录";
  return (
    <ModalAssistantContext.Provider value={null}>
    <Modal title={title} close={close} layout="reading" className="research-detail-window common-sample-dialog">
      <section className="common-sample-reading">
        <div className="common-sample-controls">
          {!showFormation && paired && !sampleRef.endsWith("/exact_glottocode") && <label>配对范围
            <select value={exact ? "exact" : "all"} onChange={e => { setExact(e.target.value === "exact"); setOffset(0); }}>
              <option value="all">全部已配对</option><option value="exact">仅精确匹配</option>
            </select></label>}
          {!showFormation && axes?.length === 2 && <button className="text-button" onClick={() => { setShowRows(!showRows); setOffset(0); }}>
            {showRows ? "看交叉分布" : "查看成员"}</button>}
          {value && <button className="text-button" onClick={() => setShowFormation(!showFormation)}>
            {showFormation ? (table ? "返回交叉分布" : "返回成员") : "查看样本形成"}
          </button>}
        </div>
        <ReadFeedback label={title} {...read} />
        {value && showFormation && <CommonSampleFormation
          research={research}
          sample={value}
          single={single}
        />}
        {value && !showFormation && <>
          <p className="common-sample-count"><strong>{value.count}</strong> {unit}
            {paired && <small>{value.language_count} 种语言 · {value.society_count} 个社会{value.match_filter ? " · 精确匹配" : ""}</small>}
          </p>
          {cells && <div className="sample-scroll sample-cross"><table>
            <caption>{value.columns[cells.axes[0]].name} × {value.columns[cells.axes[1]].name}</caption>
            <thead><tr><th scope="col">类别</th>{Object.entries(cells.column_labels).map(([col, label]) => <th key={col} scope="col">{label}</th>)}</tr></thead>
            <tbody>{Object.entries(cells.row_labels).map(([row, label]) => <tr key={row}>
              <th scope="row">{label}</th>{Object.keys(cells.column_labels).map(col => <td key={col}>
                {counts.get(JSON.stringify([row, col])) ?? "—"}
              </td>)}</tr>)}</tbody>
          </table></div>}
          {value.members && <>
            <div className="sample-scroll" key={offset}><table><caption>{single ? "有效成员" : "原始成员"}</caption>
              <thead><tr>{value.unit !== "original_society" && <th>语言记录</th>}{value.unit !== "original_language" && <th>社会记录</th>}</tr></thead>
              <tbody>{value.members.map(row => <tr key={JSON.stringify([row.language_key, row.society_key])}>
                {value.unit !== "original_society" && <td title={String(row.language_key)}>{String(row.language_name || row.language_key)}</td>}{value.unit !== "original_language" && <td title={String(row.society_key)}>{String(row.society_name || row.society_key)}</td>}
              </tr>)}</tbody>
            </table></div>
            {value.count > 20 && <nav aria-label="样本成员翻页"><button disabled={!offset} onClick={() => setOffset(offset - 20)}>上一页</button>
              <span>{offset + 1}–{Math.min(offset + 20, value.count)} / {value.count}</span>
              <button disabled={offset + 20 >= value.count} onClick={() => setOffset(offset + 20)}>下一页</button></nav>}
          </>}
          {value.count === 0 && <p>{single ? "这个范围没有有效成员。" : "这个范围没有共同有效成员。"}</p>}
          <button className="text-button" onClick={() => { if (reference) { close(); requestResearchAttachment(research, reference); } }}>用这批样本继续讨论 →</button>
        </>}
      </section>
    </Modal>
    </ModalAssistantContext.Provider>
  );
}
