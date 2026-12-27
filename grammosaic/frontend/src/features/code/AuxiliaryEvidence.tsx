import { useEffect, useMemo, useRef, useState } from "react";
import { codeApi, type ScientificReading, type ResultSource } from "../../shared/api/code";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import { formatNumber } from "../../shared/formatNumber";
import { CiteSelection } from "../../shared/ResearchElement";
import { CsvSessionNotice } from "./CsvSessionNotice";
import { CsvSourceDownload } from "./CsvSourceDownload";
import { csvRows } from "./csvRows";
import "./auxiliary-evidence.css";

type Props = {
  researchId: string;
  item: ScientificReading["items"][number];
  source: ResultSource;
  onReference?: (r: ResearchObjectReference | null) => void;
  close: () => void;
};
type Data = Record<string, unknown>;
const object = (v: unknown): Data =>
  v && typeof v === "object" && !Array.isArray(v) ? v as Data : {};
const list = (v: unknown): unknown[] => Array.isArray(v) ? v : [];
const text = (v: unknown) =>
  typeof v === "string" || typeof v === "number" || typeof v === "boolean" ? String(v) : "";
const strings = (v: unknown) => list(v).map(text).filter(Boolean);
const probability = (v: unknown) => text(v).trim() && Number.isFinite(Number(v))
  ? formatNumber(Number(v)) : "—";
const foldName = (row: Data) => {
  const fold = Number(row.fold);
  return text(row.fold) && Number.isInteger(fold) ? `第 ${fold + 1} 折，种子 ${text(row.seed) || "未知"}` : "";
};

const reasons: Record<string, string> = {
  target_unobserved: "没有可核对的目标实测值",
  no_training_peer: "训练中没有同层对象",
  missing_predictor: "缺少预测所需的变量",
  target_already_in_training: "目标已在训练资料中",
  missing_donor_group: "无法确定供体分组",
  no_training_donors: "训练资料中没有可用供体",
  insufficient_cell_donors: "匹配条件下供体不足",
  outside_numeric_overlap: "数值超出匹配供体的范围",
  outside_joint_numeric_overlap: "数值组合超出匹配供体的共同范围",
  _works: "书目信息",
  source_works: "来源书目",
  linked_languages: "关联语言",
  family: "语系",
  area: "地区",
};
function reason(code: string): string {
  if (code.startsWith("unresolved_group:"))
    return "无法确认分组或隔离条件（" + code.split(":")[1].split(",").map(reason).join("、") + "）";
  return Object.hasOwn(reasons, code) ? reasons[code] : code;
}

function workLabel(key: string) {
  try {
    const parts = JSON.parse(key);
    if (Array.isArray(parts) && parts.length === 3 && text(parts[2]))
      return text(parts[0]) + " / " + text(parts[2]);
  } catch { /* Some sources use plain work keys. */ }
  return key;
}

function Measurements({frame, uid}: {frame: Data; uid: string}) {
  const record = object(object(frame.records)[uid]);
  const sources = object(object(object(frame.audit).measurement_sources)[uid]);
  const target = text(frame.target_column);
  const columns = new Set([target, ...strings(frame.predictor_columns), ...Object.keys(sources)]);
  return <>{[...columns].filter(Boolean).map(column => {
    const raw = column === target ? record.target : object(record.predictors)[column];
    const value = text(raw);
    const entry = object(sources[column]);
    const measurement = object(object(frame.measurements)[column]);
    const category = raw == null ? undefined :
      list(measurement.source_categories).map(object).find(c => c.code === raw);
    const meaning = raw == null ? "" : text(category?.label) || text(object(measurement.categories)[value]);
    const description = text(category?.description);
    const works = strings(entry.works);
    const origins = list(entry.origins).map(object);
    return <section key={column}>
      <small>{column === target ? "目标" : "预测变量"}　{column}</small>
      <div>{text(measurement.name)}　<strong>{value || "—"} {meaning}</strong></div>
      {description && description !== meaning && <details>
        <summary>查看原码释义</summary><p>{description}</p>
      </details>}
      {origins.length || works.length ? <details>
        <summary>来源定位与书目（{works.length} 条{entry.status !== "documented" && "，书目不全"}）</summary>
        {origins.map((origin,i) => {
          const location = object(origin.location);
          return <p key={i}>{[text(origin.object_key), text(origin.observation_id),
            text(location.ordinal) && "来源序号 " + text(location.ordinal),
            strings(location.path).join(".")].filter(Boolean).join(" / ") || "未记录位置"}</p>;
        })}
        {works.map(key => <span className="aux-work" key={key} title={key}>{workLabel(key)}</span>)}
      </details> : <small>未记录来源定位或书目</small>}
    </section>;
  })}</>;
}

function Calibration({data}: {data: Data}) {
  return <>
    <p>按各自的预测概率分组。可对照每组平均预测概率与实测比例，重复留出按次计。</p>
    {["baseline", "alternative"].map(key => {
      const rows = list(data[key]).map(object);
      return <section key={key}><h4>{key === "baseline" ? "固定基准" : "比较方案"}</h4>
        {rows.length ? <table><thead><tr><th>概率段</th><th>评分次数</th><th>平均预测概率</th><th>实测比例</th></tr></thead>
          <tbody>{rows.map((r,i) => <tr key={i}>
            <td>{probability(r.lower)} – {probability(r.upper)}</td>
            <td>{text(r.units) || "—"}</td><td>{probability(r.mean_probability)}</td>
            <td>{probability(r.observed_frequency)}</td>
          </tr>)}</tbody></table> : <p>没有可用的分组记录。</p>}
      </section>;
    })}
  </>;
}

type Entry = {uid: string; index?: number; row?: Data};
function readCases(csv: string, source: ResultSource): Entry[] {
  const [fields, ...rows] = csvRows(csv);
  if (!fields?.includes("unit_id") || new Set(fields).size !== fields.length ||
      (source.role === "members" && !source.row_indices)) throw Error();
  return (source.row_indices ?? rows.map((_, i) => i)).map(index => {
    const cells = rows[index];
    if (cells?.length !== fields.length) throw Error();
    const row = Object.fromEntries(fields.map((field,i) => [field, cells[i]]));
    if (!row.unit_id) throw Error();
    return {uid: row.unit_id, index, row};
  });
}

const outcomes: Record<string, string> = {
  expanded: "实际用上新增变量", no_selection: "未选中新增变量，沿用基准",
  fallback: "新增变量无法用于本条，退回基准", unsupported: "基准无法预测",
};
function Forecast({row, strict}: {row: Data; strict: boolean}) {
  const code = text(row.source);
  const why = reason(text(strict ? row.strict_reason : row.reason));
  return <>
    <p className="aux-facts">
      <span>实测编码 <strong>{text(row.observed) || "—"}</strong></span>
      <span>基准概率 <strong>{probability(row.base)}</strong></span>
      <span>方案概率 <strong>{probability(strict ? row.strict : row.point)}</strong></span>
    </p>
    <p>{strict ? "按完整覆盖条件筛选" : [Object.hasOwn(outcomes, code) ? outcomes[code] : code, text(row.added)].filter(Boolean).join("，")}
      {why && "（" + why + "）"}</p>
  </>;
}

function TrainingSelection({selection}: {selection: Data}) {
  const scores = list(selection.candidate_scores).map(object);
  return <>
    <p className="aux-facts">
      <span>固定基准　{strings(selection.required_predictors).join("、") || "无指定变量"}</span>
      <span>严格筛选后　{strings(selection.selected_predictors).join("、") || "无指定变量"}</span>
      <span>逐条方案新增　{text(selection.added) || "无"}</span>
    </p>
    {scores.length > 0 && <details className="aux-selection">
      <summary>查看这次训练为什么选用或放弃候选变量</summary>
      <p>只用本次训练资料作内部检验。完整覆盖要求每条能用基准预测的记录也能用候选变量预测。
        逐条方案允许退回基准，在至少有两条可比记录的候选中选使平均误差降幅最大的变量，若均未降低则不选。</p>
      <table aria-label="训练内部的候选表现">
        <thead><tr><th>候选变量</th><th>可比较 / 基准可预测</th><th>完整覆盖筛选</th><th>逐条方案误差降幅</th></tr></thead>
        <tbody>{scores.map(score => <tr key={text(score.predictor)}>
          <td>{text(score.predictor)}</td>
          <td>{text(score.supported_count)} / {text(selection.baseline_supported_count)}</td>
          <td>{score.strict_eligible ? "具备资格" : score.strict_exclusion === "incomplete_support"
            ? "覆盖不足" : score.strict_exclusion === "insufficient_pairs" ? "可比记录不足" : "未核实"}</td>
          <td title={text(score.strategy_gain)}>{probability(score.strategy_gain)}</td>
        </tr>)}</tbody>
      </table>
      <small>降幅为正表示平均概率平方误差减小，负值表示误差增加。最终表现另用外层留出记录检验。</small>
    </details>}
  </>;
}

type Loaded = {frame: Data; folds: Data[]; entries: Entry[]; calibration?: Data};
const groups = {test: "留出", train: "训练", purged: "隔离剔除", no_training_peer: "无同层训练对象"};
function EvidenceRows({loaded, source, item, researchId, onReference}: Props & {loaded: Loaded}) {
  const {frame, folds, entries} = loaded;
  const [foldIndex, setFoldIndex] = useState(0);
  const [group, setGroup] = useState("test");
  const [query, setQuery] = useState("");
  const [outcome, setOutcome] = useState("");
  const [selected, setSelected] = useState(0);
  const fold = folds[foldIndex];
  const selection = object(fold?.selection);
  const records = object(frame.records);
  const options = useMemo(() => {
    const members: Entry[] = fold ? strings(fold[group]).map(uid => ({uid})) : entries;
    return members.map(entry => {
      const {uid, row, index} = entry;
      const info = object(records[uid]);
      const label = text(row?.label) || text(info.label) || text(row?.object_key) || text(info.object_key) || "未命名对象";
      const prefix = index != null ? `第 ${index + 1} 条　` : "";
      const note = row && (foldName(row) || (text(row.seed) && "种子 " + text(row.seed)));
      return {...entry, label, title: prefix + label + (note ? "，" + note : "")};
    });
  }, [entries, records, fold, group]);
  const paths = Object.entries(outcomes).filter(([key]) => options.some(r => r.row?.source === key));
  const search = query.trim().toLowerCase();
  const visible = options.filter(r => (!outcome || r.row?.source === outcome) && r.title.toLowerCase().includes(search));
  const current = visible[selected];
  const row = current?.row;
  const index = current?.index;
  const reference = {kind: "code" as const, run_id: source.run_id, artifact_name: source.artifact_name,
    row_indices: index != null ? [index] : source.row_indices};
  const notify = useRef(onReference);
  notify.current = onReference;
  useEffect(() => {
    notify.current?.(reference);
  }, [source, index]);
  return <>
    {fold && <>
      <label>外层留出　<select value={foldIndex} onChange={e => {
        setFoldIndex(Number(e.target.value)); setSelected(0); setQuery("");
      }}>{folds.map((f,i) => <option key={i} value={i}>{foldName(f)}</option>)}</select></label>
      <TrainingSelection selection={selection}/>
      <div className="aux-groups">{Object.entries(groups).map(([key, label]) =>
        <button type="button" key={key} aria-pressed={group === key} onClick={() => {
          setGroup(key); setQuery(""); setSelected(0);
        }}>{label} {list(fold[key]).length}</button>)}</div>
    </>}
    {item.key !== "strict" && paths.length > 1 &&
      <label>预测情况　<select value={outcome} onChange={e => {
        setOutcome(e.target.value); setSelected(0);
      }}>
        <option value="">全部记录</option>
        {paths.map(([code,label]) => <option key={code} value={code}>{label}</option>)}
      </select></label>}
    <div className="aux-browser">
      <div>
        <input type="search" aria-label="查找对象" placeholder="查找名称或记录序号" value={query}
          onChange={e => {setQuery(e.target.value); setSelected(0);}}/>
        <small>{visible.length} 条记录</small>
        {visible.length ? <select size={9} aria-label="选择记录" value={selected}
          onChange={e => setSelected(Number(e.target.value))}>
          {visible.map((entry,i) => <option key={i} value={i}>{entry.title}</option>)}
        </select> : <p>{query ? "未找到匹配对象。" : "没有相应记录。"}</p>}
      </div>
      {current && <div key={current.uid}>
        <h4>{current.title}</h4>
        <small>{text(row?.object_key) || text(object(records[current.uid]).object_key)}　{text(row?.area)}</small>
        {row && index != null && <Forecast row={row} strict={item.key === "strict"}/>}
        {row && source.role === "excluded" && <p>{reason(text(row.reason)) || "未记录排除原因"}</p>}
        {index != null && <CiteSelection researchId={researchId} reference={reference} label="引用这条记录"/>}
        <Measurements frame={frame} uid={current.uid}/>
      </div>}
    </div>
  </>;
}

async function load({source, researchId, item}: Props, signal: AbortSignal): Promise<Loaded> {
  const part = async (s: ResultSource) =>
    (await codeApi.part(researchId, s.run_id, s.artifact_name, s.pointer ?? "", signal)).value;
  if (source.role === "calibration")
    return {calibration: object(await part(source)), frame: {}, folds: [], entries: []};
  const scenario = source.role === "scenario" ? source : item.relations.find(r => r.role === "scenario");
  const csv = source.role === "members" || source.role === "predictions";
  const [frame, raw] = await Promise.all([
    scenario ? part(scenario).then(object) : object(null),
    csv ? codeApi.text(codeApi.fileUrl(researchId, source.run_id, source.artifact_name), signal)
      : source.role === "scenario" ? null : part(source),
  ]);
  if (csv && typeof raw === "string") return {frame, folds: [], entries: readCases(raw, source)};
  if (source.role === "training" && Array.isArray(raw)) return {frame, folds: raw.map(object), entries: []};
  if (source.role === "excluded" && Array.isArray(raw))
    return {frame, folds: [], entries: raw.map(object).map(row => ({uid: text(row.unit_id), row}))};
  if (source.role === "scenario") return {frame, folds: [], entries:
    Object.keys(object(frame.records ?? object(frame.audit).measurement_sources)).map(uid => ({uid}))};
  throw Error();
}

export function AuxiliaryEvidence(props: Props) {
  const {researchId, source, close, item, onReference} = props;
  const {artifact_name: name, run_id: id} = source;
  const url = codeApi.fileUrl(researchId, id, name);
  const [loaded, setLoaded] = useState<Loaded | null>();
  const reference = {kind: "code" as const, run_id: id, artifact_name: name, row_indices: source.row_indices};
  useEffect(() => {
    const controller = new AbortController();
    setLoaded(undefined);
    onReference?.(reference);
    load(props, controller.signal).then(result => {
      if (!controller.signal.aborted) setLoaded(result);
    }, () => { if (!controller.signal.aborted) setLoaded(null); });
    return () => controller.abort();
  }, [researchId, source, item]);
  return <div className="aux-evidence">
    <div className="scientific-toolbar">
      <button type="button" className="text-button" autoFocus onClick={close}>返回逐项结果</button>
      <a href={url} download={name}>下载 {name}</a>
      <CsvSourceDownload file={{url, name}}/>
      <CiteSelection researchId={researchId} reference={reference}
        label={source.row_indices ? "引用成对记录" : "引用原件"}/>
    </div>
    <CsvSessionNotice research={researchId} run={id} name={name} />
    <h3>{source.label || item.label}</h3>
    <p>{item.target}</p>
    {loaded === undefined ? <p role="status">正在读取原件…</p> :
      loaded === null ? <p role="alert">无法读取对应记录，请核查原件及记录范围。</p> :
      loaded.calibration ? <Calibration data={loaded.calibration}/> : <EvidenceRows {...props} loaded={loaded}/>}
  </div>;
}
