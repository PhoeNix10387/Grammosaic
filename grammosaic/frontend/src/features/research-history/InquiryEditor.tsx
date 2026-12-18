import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, operationId } from "../../shared/api/client";
import { workspaceApi, type InquiryContent, type InquiryItem, type InquiryOverview } from "../../shared/api/workspace";
import { Icon } from "../../shared/Icon";
import { analysisName, measurementKey, sameTable, roles } from "./inquiryLayout";

type Question = Extract<InquiryContent, { kind: "question" }>;
type Concept = Extract<InquiryContent, { kind: "concept" }>;
type Use = NonNullable<Question["uses"]>[number];
type Reading = NonNullable<Concept["readings"]>[number];

function label(content: InquiryContent) {
  return content.kind === "question" ? content.text : content.name;
}

function QuestionFields({ value, change, overview, id, choose, clarification, clarify }: {
  clarification: string; clarify: (value: string) => void;
  value: Question; change: (q: Question) => void; overview: InquiryOverview; id?: string;
  choose: (id: string) => void;
}) {
  const uses = value.uses ?? [];
  function setUse(id: string, use?: Use) {
    const index = uses.findIndex(item => item.analysis_id === id);
    const next = [...uses];
    if (index === -1 && use) next.push(use);
    else if (use) next[index] = use;
    else if (index !== -1) next.splice(index, 1);
    change({ ...value, uses: next });
  }
  return <>
    <label>研究问题<textarea required rows={2} value={value.text}
      onChange={e => change({ ...value, text: e.target.value })} /></label>
    {id && <label>问题含义的变化（可选）
      <textarea rows={2} value={clarification} onChange={e => clarify(e.currentTarget.value)}
        placeholder="只改措辞时留空。若研究范围或关注的现象有变，请说明，以便复核原判断。" />
    </label>}
    {overview.analyses.length > 0 && <fieldset><legend>用哪些分析回答这个问题</legend>
      {overview.analyses.map(analysis => {
        const name = analysisName(analysis, overview);
        const use = uses.find(item => item.analysis_id === analysis.id);
        const index = analysis.tables.findIndex(table => use?.table && sameTable(table, use.table));
        return <div key={analysis.id} className="inquiry-option">
          <label><input type="checkbox" checked={!!use} onChange={e => setUse(analysis.id,
            e.target.checked ? { analysis_id: analysis.id, purpose: "" } : undefined)} />
            <span>{name}{overview.analyses.some(a => a.id !== analysis.id && analysisName(a, overview) === name) &&
              <small>　{analysis.id.slice(-8)}</small>}</span>
          </label>
          {use && <div className="inquiry-use-fields">
            <label>这项分析在这里有何用途<textarea required rows={2} value={use.purpose}
              onChange={e => setUse(analysis.id, { ...use, purpose: e.target.value })} /></label>
            <label>在这个问题中的作用（可选）
              <select value={use.role ?? ""} onChange={e => setUse(analysis.id,
                { ...use, role: (e.target.value || null) as Use["role"] })}>
                <option value="">只说明用途</option>
                {Object.entries(roles).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
              </select>
            </label>
            {(analysis.tables.length > 0 || use.table) && <label>直接打开的原表（可选）
              <select value={index < 0 && use.table ? "missing" : index}
                onChange={e => setUse(analysis.id, { ...use, table: analysis.tables[Number(e.target.value)] ?? null })}>
                <option value={-1}>只关联分析</option>
                {index < 0 && use.table && <option disabled value="missing">{use.table.artifact_name}（暂不可用）</option>}
                {analysis.tables.map((t, i) => <option key={i} value={i}>
                  {t.artifact_name}{analysis.tables.filter(a => a.artifact_name === t.artifact_name).length > 1
                    ? "　运行 " + t.run_id.slice(-8) : ""}
                </option>)}
              </select>
            </label>}
          </div>}
        </div>;
      })}
    </fieldset>}
    {(["concept", "question"] as const).map(kind => {
      const field = kind === "question" ? "related_ids" : "concept_ids";
      const ids = value[field] ?? [];
      const candidates = overview.items.filter(item => item.content.kind === kind && item.id !== id);
      return candidates.length > 0 && <fieldset key={field}>
        <legend>{kind === "question" ? "关联到其他问题" : "涉及的概念"}</legend>
        {candidates.map(item => {
          const incoming = id && item.content.kind === "question" && item.content.related_ids?.includes(id);
          const checked = ids.includes(item.id);
          return <div className="inquiry-option" key={item.id}>
            {(!incoming || checked) && <label><input type="checkbox" checked={checked} onChange={e => change({
              ...value, [field]: e.target.checked ? [...ids, item.id] : ids.filter(i => i !== item.id),
            })} /><span>{label(item.content)}
              {item.content.kind === "concept" && <small>{item.content.definition}</small>}
            </span></label>}
            {incoming && <button className="inquiry-incoming" type="button" onClick={() => choose(item.id)}>
              <Icon name="link" size={16} />
              <span>{label(item.content)}<small>已从这个问题关联，可前往修改</small></span>
              <Icon name="arrow-right" size={16} />
            </button>}
          </div>;
        })}
      </fieldset>;
    })}
  </>;
}

function ConceptFields({ value, change, overview }: {
  value: Concept; change: (c: Concept) => void; overview: InquiryOverview;
}) {
  const readings = value.readings ?? [];
  const options = [...overview.measurements];
  for (const { measurement } of readings) {
    if (!options.some(o => measurementKey(o.measurement) === measurementKey(measurement)))
      options.push({ measurement, name: "已保存的定义" });
  }
  return <>
    <label>概念名称<input required value={value.name} onChange={e => change({ ...value, name: e.target.value })} /></label>
    <label>在这项研究中的含义<textarea required rows={3} value={value.definition}
      onChange={e => change({ ...value, definition: e.target.value })} /></label>
    {options.length > 0 && <fieldset><legend>相关测量（可选）</legend>
      {options.map(({ measurement, name }) => {
        const key = measurementKey(measurement);
        const reading = readings.find(r => measurementKey(r.measurement) === key);
        function setReading(next?: Reading) {
          change({ ...value, readings: !next ? readings.filter(r => r !== reading)
            : reading ? readings.map(r => r === reading ? next : r) : [...readings, next] });
        }
        return <div key={key} className="inquiry-option">
          <label><input type="checkbox" checked={!!reading} onChange={e => setReading(e.target.checked
            ? { measurement, rationale: "", scope: "" } : undefined)} />
            <span>{measurement.id}{options.filter(o => o.measurement.id === measurement.id).length > 1 &&
              "　版本 " + measurement.digest.slice(0, 8)}{name !== measurement.id && <small>{name}</small>}</span>
          </label>
          {reading && <div className="inquiry-use-fields">
            <label>为什么选择它<textarea required rows={2} value={reading.rationale}
              onChange={e => setReading({ ...reading, rationale: e.target.value })} /></label>
            <label>能说明什么<textarea required rows={2} value={reading.scope}
              onChange={e => setReading({ ...reading, scope: e.target.value })} /></label>
            <label>有哪些局限（可选）<textarea rows={2} value={reading.limitation ?? ""}
              onChange={e => setReading({ ...reading, limitation: e.target.value || null })} /></label>
          </div>}
        </div>;
      })}
    </fieldset>}
  </>;
}

function Versions({ research, item }: { research: string; item: InquiryItem }) {
  const [past, setPast] = useState<InquiryItem[]>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    workspaceApi.inquiryVersions(research, item.id, controller.signal).then(
      versions => setPast(versions), e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [research, item.id]);
  return <div className="inquiry-versions">
    {error ? <p role="alert">{error}</p> : !past ? "正在读取" : past.map(v => <article key={v.version}>
      <small>第 {v.version} 版　{v.origin.actor === "user" ? "研究者" : "研究助手"}　{new Date(v.updated_at).toLocaleString()}</small>
      <p>{label(v.content)}</p>
      {v.clarification && <p>{v.clarification}</p>}
      {v.content.kind === "question"
        ? v.content.uses?.map(u => <p key={u.analysis_id}>{u.purpose}　{u.table?.artifact_name}</p>)
        : v.content.kind === "comparison" ? <p>{v.content.reason}</p> : <><p>{v.content.definition}</p>{v.content.readings?.map(r => <p key={measurementKey(r.measurement)}>
          {r.measurement.id}　{r.rationale}　{r.scope}　{r.limitation}</p>)}</>}
    </article>)}
  </div>;
}

type Props = {
  research: string;
  overview: InquiryOverview;
  initial?: string;
  onRefresh: () => void;
  onClose: () => void;
  onSaved: (item: InquiryItem) => void;
};

export function InquiryEditor({ research, overview, initial, onClose, onSaved, onRefresh }: Props) {
  const [key, setKey] = useState(() => {
    const choices = overview.items.filter(item => item.content.kind !== "comparison");
    return initial === "question" || initial === "concept" || choices.some(item => item.id === initial)
      ? initial! : choices[0]?.id ?? "question";
  });
  const [past, setPast] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState(false);
  // Keep the base revision with its edit, even if the catalog is refreshed in another turn.
  const [base, setBase] = useState(() => overview.items.find(item => item.id === key));
  const [draft, setDraft] = useState<InquiryContent>(() => base?.content ?? { kind: "question", text: "" });
  const [changed, setChanged] = useState(false);
  const [clarification, setClarification] = useState("");
  const operation = useRef("");
  function choose(id: string) {
    if (changed && !window.confirm("放弃这项尚未保存的修改吗？")) return;
    const item = overview.items.find(item => item.id === id);
    setKey(id);
    setBase(item);
    setDraft(item?.content ?? (id === "concept" ? { kind: "concept", name: "", definition: "" }
      : { kind: "question", text: "" }));
    operation.current = "";
    setChanged(false);
    setClarification("");
    setError("");
    setPast(false);
    setConflict(false);
  }
  function change(content: InquiryContent) {
    setDraft(content);
    operation.current = "";
    setChanged(true);
  }
  async function save(event: FormEvent) {
    event.preventDefault();
    if (!changed || pending || conflict) return;
    setPending(true);
    setError("");
    operation.current ||= operationId();
    try {
      const result = await workspaceApi.saveInquiry(research, {
        operation_id: operation.current, subject_id: base?.id, expected_version: base?.version ?? 0, content: draft,
        ...(clarification.trim() && draft.kind === "question" ? {clarification: clarification.trim()} : {}),
      });
      onSaved(result);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setConflict(true);
        onRefresh();
      }
      setError(e instanceof Error ? e.message : "未能保存修改。");
    } finally {
      setPending(false);
    }
  }
  return <section className="inquiry-editor" aria-label="整理问题与概念">
    <aside>{(["question", "concept"] as const).map(kind => <section key={kind}>
      <h4>{kind === "question" ? "研究问题" : "研究概念"}</h4>
      {overview.items.filter(item => item.content.kind === kind).map(item =>
        <button type="button" key={item.id} aria-pressed={key === item.id} disabled={pending}
          onClick={() => choose(item.id)}>{label(item.content)}
          {item.content.kind === "concept" && <small>{item.content.definition}</small>}
        </button>)}
      <button type="button" aria-pressed={key === kind} disabled={pending} onClick={() => choose(kind)}>
        <Icon name="plus" size={15} />{kind === "question" ? "添加问题" : "添加概念"}
      </button>
    </section>)}</aside>
    <form onSubmit={save}>
      <fieldset disabled={pending}>
        {draft.kind === "question" ? <QuestionFields value={draft} change={change} overview={overview} id={base?.id} choose={choose}
          clarification={clarification} clarify={value => {
            setClarification(value);
            operation.current = "";
            setChanged(true);
          }} />
          : draft.kind === "concept" && <ConceptFields value={draft} change={change} overview={overview} />}
      </fieldset>
      {base && <button type="button" aria-expanded={past} className="inquiry-origin" onClick={() => setPast(!past)}>
        <Icon name="history" size={15} />{base.origin.actor === "user" ? "研究者" : "研究助手"}保存的第 {base.version} 版
        <Icon name={past ? "chevron-up" : "chevron-down"} size={14} />
      </button>}
      {past && base && <Versions research={research} item={base} />}
      {error && <p role="alert">{error}
        {conflict && <button type="button" disabled={!overview.items.some(i => i.id === key && i.version !== base?.version)}
          onClick={() => choose(key)}>重新载入最新内容</button>}
      </p>}
      <footer>
        <button type="button" onClick={onClose} disabled={pending}>取消</button>
        <button className="primary" type="submit" disabled={!changed || pending || conflict}>{pending ? "保存中…" : "保存"}</button>
      </footer>
    </form>
  </section>;
}
