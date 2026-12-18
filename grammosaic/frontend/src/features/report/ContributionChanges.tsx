import { useState } from "react";
import type { ReadingUpdate } from "../../shared/api/report";
import { formatPoints } from "../../shared/formatNumber";
import { TraceButton } from "../evidence/EvidenceReader";

type Pair = NonNullable<ReadingUpdate["matched"]>[number];
type Change = NonNullable<Pair["contributions"]>;
type Row = Change["changes"][number];
type Side = "before" | "after";

const labels = {
  joined: "加入", left: "退出", value: "观测值", weight: "权重", group: "所属组", assignment: "配对",
};
const changeSize = (v: number) => (v > 0 ? "+" : "") + formatPoints(100 * v).replace(/^-/, "−");

function Reading({ pair, row, side, research }: {
  pair: Pair; row: Row; side: Side; research: string;
}) {
  const entry = row[side];
  if (!entry || !pair.contributions) return <td>未计入</td>;
  const [id, artifact_name] = pair.contributions[side === "before" ? "before_table" : "after_table"];
  const edition = pair[side];
  const group = entry.group === "focal" ? edition.focal.label :
    entry.group === "reference" ? edition.reference?.label : "本组以外";
  const fields = [
    edition.reference && group, entry.assignment && "配对 " + entry.assignment,
    "观测值 " + entry.value, (pair.before.weighting || pair.after.weighting) && "权重 " + entry.weight,
  ];
  return <td>
    <span>{fields.filter(Boolean).join("，")}</span>
    <TraceButton research={research}
      target={{ kind: "code", id, artifact_name, row_indices: [entry.index] }}
      label={(side === "before" ? "原表" : "新表") + "第 " + (entry.index + 1) + " 条"} />
  </td>;
}

function Calculation({ data }: { data: Change }) {
  const parts = data.parts;
  if (!parts) return null;
  const joint = Math.abs(parts.interaction) > 1e-14;
  return <>
    <p>从原结果出发，先移出只在原表里的成员，变化为 {changeSize(parts.removed)} 个百分点。
      用两版共有的成员逐项替换后，再加入新成员，变化为 {changeSize(parts.added)} 个百分点。</p>
    <table aria-label="共同成员的两种替换顺序">
      <thead><tr><th>共同成员</th><th>观测值和分组</th><th>权重</th></tr></thead>
      <tbody>
        <tr><th>先换观测和分组</th><td>{changeSize(parts.observations_first)}</td><td>{changeSize(parts.weights_second)}</td></tr>
        <tr><th>先换权重</th><td>{changeSize(parts.observations_second)}</td><td>{changeSize(parts.weights_first)}</td></tr>
      </tbody>
    </table>
    <p className="reading-scope">表中单位为百分点。{joint ?
      "替换顺序会影响各项贡献，两项共同作用，不能给出唯一分摊。" :
      "两种顺序给出相同的贡献。"}这些数值说明结果怎样变动，不能证明原因。</p>
  </>;
}

function Rows({ pair, data, research }: { pair: Pair; data: Change; research: string }) {
  const [page, setPage] = useState(0);
  const rows = data.changes;
  if (!rows.length) return null;
  const size = 20;
  return <>
    {rows.length > size && <div className="reading-unit-pages">
      <button type="button" className="text-button" disabled={!page}
        onClick={() => setPage(page - 1)}>上一页</button>
      <span aria-live="polite">{page * size + 1} 至 {Math.min(rows.length, (page + 1) * size)}，共 {rows.length} 条</span>
      <button type="button" className="text-button" disabled={(page + 1) * size >= rows.length}
        onClick={() => setPage(page + 1)}>下一页</button>
    </div>}
    <div key={page} className="reading-member-scroll" tabIndex={0} role="region" aria-label="逐条核对成员和贡献">
      <table>
        <thead><tr><th>{data.keys.join(" / ")}</th><th>变动</th><th>原来</th><th>后来</th></tr></thead>
        <tbody>{rows.slice(page * size, (page + 1) * size).map((row) =>
          <tr key={JSON.stringify(row.keys)}>
            <th scope="row">{row.keys.join(" / ")}</th>
            <td>{row.changes.map(c => labels[c]).join("、")}</td>
            <Reading pair={pair} row={row} side="before" research={research} />
            <Reading pair={pair} row={row} side="after" research={research} />
          </tr>)}
        </tbody>
      </table>
    </div>
  </>;
}

export function ContributionChanges({ pair, research }: { pair: Pair; research: string }) {
  const data = pair.contributions;
  if (!data) return null;
  const added = data.changes.filter(row => !row.before).length;
  const removed = data.changes.filter(row => !row.after).length;
  const revised = data.changes.length - added - removed;
  return <div className="reading-unit-changes">
    <p>{pair.before.reference ? "两组差值" : "比例"}变化了 <b>{changeSize(data.delta)} 个百分点</b>。
      两版共有 {data.shared} 条记录，退出 {removed} 条，加入 {added} 条。
      {revised > 0 && <>共同记录中有 {revised} 条发生变化。</>}</p>
    {data.limitation && <p className="reading-scope">{data.limitation}</p>}
    <details>
      <summary>核对成员和计算</summary>
      <p>{data.target}。以{data.unit}为单位。</p>
      <Calculation data={data} />
      <Rows pair={pair} data={data} research={research} />
    </details>
  </div>;
}
