import { useState } from "react";
import type { components } from "../../shared/api/generated";
import { formatNumber } from "../../shared/formatNumber";
import { TraceButton } from "../evidence/EvidenceReader";
import { request } from "../../shared/api/client";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { requestResearchAttachment } from "../../shared/ResearchElement";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { useRelationshipRead } from "../analysis/useRelationships";
import { CommonSampleFormation, type Sample } from "./CommonSampleFormation";
import "./common-sample.css";

type Reading = components["schemas"]["SampleReading"];

export function CommonSampleDialog({ research, sampleRef, axes: supplied, focus, paired: knownPaired, startWithFormation = false, close }: {
  research: string;
  sampleRef: string;
  axes?: string[];
  focus?: Reading | null;
  paired?: boolean;
  startWithFormation?: boolean;
  close: () => void;
}) {
  const [exact, setExact] = useState(false);
  const [showRows, setShowRows] = useState(focus?.member_index != null);
  const [weighting, setWeighting] = useState<Reading["weighting"]>(focus?.weighting ?? "members");
  const [cell, setCell] = useState<Reading["cell"]>(focus?.cell);
  const [member, setMember] = useState(focus?.member_index);
  const axes = focus?.axes ?? supplied;
  const clearPosition = () => { setCell(null); setMember(null); setOffset(0); };
  const [showFormation, setShowFormation] = useState(startWithFormation);
  const [offset, setOffset] = useState(Math.floor((focus?.member_index ?? 0) / 20) * 20);
  const table = axes?.length === 2 && !showRows;
  const body = JSON.stringify({ sample_ref: sampleRef, exact_only: exact,
    view: table ? "table" : "members", column_ids: table || cell ? axes : undefined,
    ...(cell && { cell }), weighting, offset, limit: 20 });
  const read = useRelationshipRead(research + body, signal => request<Sample>(
    `/researches/${research}/samples/read`, { method: "POST", body, signal },
  ));
  const value = read.value;
  const single = value ? Object.keys(value.columns).length === 1 : startWithFormation && !axes;
  const title = single ? "单项样本" : "共同样本";
  const paired = knownPaired ?? value?.unit === "language_society_pair";
  const part: Reading = {
    weighting, ...(axes?.length === 2 && (table || cell) && {axes: [axes[0], axes[1]]}),
    ...(cell && {cell}), ...(member != null && {member_index: member}),
    ...(focus?.metric && ((!cell && !focus.cell && member === focus.member_index) ||
      (cell && cell[0] === focus.cell?.[0] && cell[1] === focus.cell[1])) && { metric: focus.metric }),
  };
  const reference = value && { kind: "common_sample" as const, sample_ref: value.sample_ref, sample_reading: part };
  const total = value?.selected_cell?.members ?? value?.count ?? 0;
  const weighted = weighting === "equal_language";
  const cells = value?.table;
  const counts = new Map(cells?.cells.map((cell) => [JSON.stringify([cell.row, cell.column]), cell]));
  const unit = paired ? "对语言–社会配对" : value?.unit === "original_language" ? "条语言记录" : "条社会记录";
  return (
    <ModalAssistantContext.Provider value={null}>
    <Modal title={title} close={close} layout="reading" className="research-detail-window common-sample-dialog">
      <section className="common-sample-reading">
        <div className="common-sample-controls">
          {!showFormation && paired && !sampleRef.endsWith("/exact_glottocode") && <label>配对范围
            <select value={exact ? "exact" : "all"} onChange={e => { setExact(e.target.value === "exact"); clearPosition(); }}>
              <option value="all">全部已配对</option><option value="exact">仅精确匹配</option>
            </select></label>}
          {!showFormation && paired && <label>计数方式<select value={weighting}
            onChange={event => setWeighting(event.target.value === "equal_language" ? "equal_language" : "members")}>
            <option value="members">每对等权</option><option value="equal_language">每种语言等权</option>
          </select></label>}
          {!showFormation && axes?.length === 2 && <button className="text-button" onClick={() => { setShowRows(!showRows); setMember(null); setOffset(0); }}>
            {showRows ? "看交叉分布" : cell ? "查看格内成员" : "查看成员"}</button>}
          {cell && !showFormation && <button className="text-button" onClick={clearPosition}>清除选格</button>}
          {value && !showFormation && <TraceButton research={research} target={{kind:"common_sample", id:value.sample_ref, sample_reading:part}} />}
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
            {paired && <small>{value.language_count} 种语言，{value.society_count} 个社会{value.match_filter ? "，仅精确匹配" : ""}</small>}
          </p>
          {paired && <p className="sample-weighted">{weighted
            ? "同一种语言的所有配对平分一份权重。" : "每对记录各占一份。"}总权重为 <strong>{formatNumber(value.total_weight)}</strong>。</p>}
          {value.selected_cell && <section aria-label="所选单元格" className="sample-cell-basis">
            <strong>{cells?.row_labels[value.selected_cell.row] ?? value.selected_cell.row} × {cells?.column_labels[value.selected_cell.column] ?? value.selected_cell.column}</strong>
            <span>{value.selected_cell.members} 条记录，权重合计 {formatNumber(value.selected_cell.weight)}</span>
            <span>所在行合计 {formatNumber(value.selected_cell.row_total)}，所在列合计 {formatNumber(value.selected_cell.column_total)}，全表合计 {formatNumber(value.selected_cell.total)}</span>
            <span>占所在行 {value.selected_cell.row_proportion == null ? "—" : formatNumber(value.selected_cell.row_proportion * 100) + "%"}，占所在列 {value.selected_cell.column_proportion == null ? "—" : formatNumber(value.selected_cell.column_proportion * 100) + "%"}</span>
          </section>}
          {cells && <div className="sample-scroll sample-cross"><table>
            <caption>{value.columns[cells.axes[0]].name} × {value.columns[cells.axes[1]].name}</caption>
            <thead><tr><th scope="col">类别</th>{Object.entries(cells.column_labels).map(([col, label]) => <th key={col} scope="col">{label}</th>)}</tr></thead>
            <tbody>{Object.entries(cells.row_labels).map(([row, label]) => <tr key={row}>
              <th scope="row">{label}</th>{Object.keys(cells.column_labels).map(col => {
                const point = counts.get(JSON.stringify([row,col]));
                return <td key={col}>{point ? <button type="button"
                  aria-label={label + "，" + cells.column_labels[col]}
                  aria-pressed={cell?.[0] === row && cell?.[1] === col}
                  onClick={() => { setCell([row,col]); setOffset(0); }}>
                  {weighted ? formatNumber(point.weight) : point.members}
                </button> : "—"}</td>;
              })}</tr>)}</tbody>
          </table></div>}
          {value.members && <>
            <div className="sample-scroll" key={offset}><table><caption>{single ? "有效成员" : "原始成员"}</caption>
              <thead><tr>{value.unit !== "original_society" && <th>语言记录</th>}{value.unit !== "original_language" && <th>社会记录</th>}{paired && <th>权重</th>}</tr></thead>
              <tbody>{value.members.map((row,i) => <tr data-focus={member === offset+i} key={JSON.stringify([row.language_key, row.society_key])}>
                {value.unit !== "original_society" && <td title={String(row.language_key)}>{String(row.language_name || row.language_key)}</td>}{value.unit !== "original_language" && <td title={String(row.society_key)}>{String(row.society_name || row.society_key)}</td>}{paired && <td>{formatNumber(Number(row.weight))}</td>}
              </tr>)}</tbody>
            </table></div>
            {total > 20 && <nav aria-label="样本成员翻页"><button disabled={!offset} onClick={() => {setMember(null);setOffset(offset - 20);}}>上一页</button>
              <span>{offset + 1}–{Math.min(offset + 20, total)} / {total}</span>
              <button disabled={offset + 20 >= total} onClick={() => {setMember(null);setOffset(offset + 20);}}>下一页</button></nav>}
          </>}
          {value.count === 0 && <p>{single ? "这个范围没有有效成员。" : "这个范围没有共同有效成员。"}</p>}
          <button className="text-button" onClick={() => { if (reference) { close(); requestResearchAttachment(research, reference); } }}>用这批样本继续讨论 →</button>
        </>}
      </section>
    </Modal>
    </ModalAssistantContext.Provider>
  );
}
