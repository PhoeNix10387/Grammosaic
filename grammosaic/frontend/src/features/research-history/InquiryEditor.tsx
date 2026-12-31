import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, operationId } from "../../shared/api/client";
import { workspaceApi, type InquiryContent, type InquiryItem, type InquiryOverview, type Material } from "../../shared/api/workspace";
import { DisclosureIcon, Icon } from "../../shared/Icon";
import { materialScopeText, readingLabel, sourceNumber, type MaterialReadingSummary } from "../../shared/materials";
import { codePart, readingKey } from "../evidence/codeLocator";
import { analysisName, branchesOf, citedLocations, measurementKey, roles, sameFile,
  type Analysis, type AnalysisReading } from "./inquiryLayout";
import "./inquiry-materials.css";

type Question = Extract<InquiryContent, { kind: "question" }>;
type Concept = Extract<InquiryContent, { kind: "concept" }>;
type Use = NonNullable<Question["uses"]>[number];
type Reading = NonNullable<Concept["readings"]>[number];
type MaterialUse = NonNullable<Question["material_uses"]>[number];
type Catalogue = {
  materials: ReadonlyMap<string, Material>;
  readings?: ReadonlyMap<string, MaterialReadingSummary>;
};
const materialRoles = { adopted: "采用", alternative: "备选", candidate: "候选" };

function label(content: InquiryContent) {
  return content.kind === "question" ? content.text : content.name;
}

function newContent(kind: string): Question | Concept {
  return kind === "concept" ? { kind: "concept", name: "", definition: "" } : { kind: "question", text: "" };
}

function materialVersion(adoption: MaterialUse["adoption"], { materials, readings }: Catalogue) {
  const current = materials.get(adoption.id);
  const saved = readings?.get(adoption.digest);
  const reading = saved?.material.id === adoption.id && saved.material.adoption?.digest === adoption.digest
    ? saved : undefined;
  // The display name can change. Never describe an older adoption with today's scope or interpretation.
  const historical = current?.adoption && current.adoption.digest !== adoption.digest;
  const exact = reading?.material ?? (current?.adoption?.digest === adoption.digest ? current : undefined);
  const source = exact && sourceNumber(exact.measurement.id);
  const name = current?.name ?? exact?.name ?? adoption.id;
  return {
    adoption, name, basis: reading?.basis,
    version: (historical ? "历史版 " : "版本 ") + adoption.digest.slice(0, 8),
    detail: exact ? [source !== name && source, materialScopeText(exact,reading), readingLabel(reading)]
      .filter(Boolean).join(" · ") : "暂时无法读取这一版的范围和判读",
  };
}

function VersionLabel({ entry }: { entry: ReturnType<typeof materialVersion> }) {
  return <span className="question-material-label">
    {entry.name}<span title={entry.adoption.digest}>{entry.version}</span>
    <small>{entry.detail}</small>
  </span>;
}

function MaterialLink({ use, catalogue, available, otherAdopted, update, expanded }: {
  expanded: boolean;
  use: MaterialUse; catalogue: Catalogue; available: boolean;
  otherAdopted: boolean; update: (next?: MaterialUse) => void;
}) {
  const [editing, edit] = useState(expanded || !use.purpose);
  const purpose = useRef<HTMLTextAreaElement>(null);
  const entry = materialVersion(use.adoption, catalogue);
  return <div className="question-material-link">
    <button type="button" aria-expanded={editing}
      onClick={() => { if (!editing || !available || purpose.current?.reportValidity()) edit(!editing); }}>
      <span className="question-material-role">{materialRoles[use.role]}</span>
      <span className="question-material-description">
        <VersionLabel entry={entry} />
        {(!editing || !available) && <span className="question-material-purpose">{use.purpose}</span>}
      </span>
      <DisclosureIcon expanded={editing} size={16} />
    </button>
    {editing && <div className="inquiry-use-fields">
      {entry.basis && <small>判读依据　{entry.basis}</small>}
      {!available ? <>
        {use.reason && <small>选择理由　{use.reason}</small>}
        <small>这份材料目前不可用。可以保留已保存的关联，也可以解除关联。</small>
      </> : <><div className="question-material-fields">
        <label>在本题中
          <select value={use.role} onChange={e => update({ ...use, role: e.target.value as MaterialUse["role"] })}>
            {Object.entries(materialRoles).map(([role, name]) =>
              <option key={role} value={role} disabled={role === "adopted" && otherAdopted}>{name}</option>)}
          </select>
        </label>
        <label>用途<textarea ref={purpose} rows={1} required autoFocus={!use.purpose} value={use.purpose}
          placeholder="用这份材料回答什么？"
          onChange={e => update({ ...use, purpose: e.target.value.trim() ? e.target.value : "" })} /></label>
      </div>
      {otherAdopted && <small>本题已采用这份材料的另一版。换用这一版前，请先将原版改为备选或候选。</small>}
      <label>选择理由（可选）<textarea rows={1} value={use.reason ?? ""}
        onChange={e => update({ ...use, reason: e.target.value.trim() ? e.target.value : null })} /></label>
      </>}
      <button type="button" onClick={() => update()}>解除关联</button>
    </div>}
  </div>;
}

function QuestionMaterials({ catalogue, uses, change, focused = false }: {
  focused?: boolean;
  catalogue: Catalogue; uses: MaterialUse[]; change: (next: MaterialUse[]) => void;
}) {
  const [choosing, choose] = useState(focused && !uses.length);
  const [query, search] = useState("");
  const available = new Map<string, MaterialUse["adoption"]>();
  const registered = new Set<string>();
  for (const material of catalogue.materials.values()) {
    if (material.adoption?.id === material.id) {
      registered.add(material.id);
      available.set(material.adoption.digest, material.adoption);
    }
  }
  for (const { material } of catalogue.readings?.values() ?? []) {
    if (registered.has(material.id) && material.adoption?.id === material.id)
      available.set(material.adoption.digest, material.adoption);
  }
  for (const use of uses) available.delete(use.adoption.digest);
  if (!uses.length && !available.size)
    return focused ? <p>暂无可关联的材料。请先在材料区添加材料。</p> : null;
  const matches = choosing ? Array.from(available.values(), ref => materialVersion(ref, catalogue))
    .filter(({ name, version, detail }) => [name, version, detail].join(" ").toLowerCase().includes(query.trim().toLowerCase())) : [];
  const hasAdoption = (id: string, except?: MaterialUse) =>
    uses.some(u => u !== except && u.adoption.id === id && u.role === "adopted");
  function add(adoption: MaterialUse["adoption"]) {
    change([...uses, { adoption, role: hasAdoption(adoption.id) ? "alternative" : "adopted", purpose: "" }]);
    choose(false);
  }
  return <fieldset className="question-materials">
    {uses.length > 0 && <legend>本题的材料</legend>}
    {focused && !uses.length && <legend>选择要关联的材料</legend>}
    {uses.map(use => <MaterialLink expanded={focused} key={use.adoption.digest} use={use} catalogue={catalogue}
      available={registered.has(use.adoption.id)} otherAdopted={hasAdoption(use.adoption.id, use)}
      update={next => change(next ? uses.map(u => u === use ? next : u) : uses.filter(u => u !== use))} />)}
    {available.size > 0 && <button type="button" aria-expanded={choosing}
      onClick={() => { choose(!choosing); search(""); }}>
      <Icon name={choosing ? "chevron-up" : "plus"} size={16} />{choosing ? "收起材料列表" : "关联材料"}
    </button>}
    {choosing && available.size > 0 && <div className="question-material-picker">
      {(available.size > 6 || query) && <input type="search" aria-label="查找材料" placeholder="查找名称、编号、范围或判读"
        value={query} onChange={e => search(e.target.value)} onKeyDown={e => { if (e.key === "Enter") e.preventDefault(); }} />}
      <div>
        {matches.map(entry => <button type="button" key={entry.adoption.digest} onClick={() => add(entry.adoption)}>
          <VersionLabel entry={entry} /><Icon name="plus" size={16} />
        </button>)}
        {!matches.length && <small>未找到匹配的材料。</small>}
      </div>
    </div>}
  </fieldset>;
}

/** Reusing an existing selection must keep its members and denominator. A
 * plain file from the directory is a separate, explicitly selectable option. */
function ReadingField({ analysis, overview, use, change }: {
  analysis: Analysis; overview: InquiryOverview; use: Use; change: (value: Use) => void;
}) {
  const sources = [...analysis.tables, ...(analysis.figures ?? [])];
  if (!sources.length && !use.table) return null;
  const choices = new Map<string, AnalysisReading>();
  for (const { run_id, artifact_name } of sources) {
    const file = { run_id, artifact_name };
    choices.set(readingKey(file), file);
  }
  const cited = [
    ...branchesOf(overview).flatMap(q => q.content.uses?.flatMap(u =>
      u.analysis_id === analysis.id && u.table ? [u.table] : []) ?? []),
    ...(overview.findings ?? []).flatMap(citedLocations),
  ];
  for (const item of cited)
    if (codePart(item) && sources.some(f => sameFile(f, item))) choices.set(readingKey(item), item);
  const location = use.table;
  const available = location && sources.some(f => sameFile(f, location));
  const options = [...choices.values()];
  const index = location ? options.findIndex(t => readingKey(t) === readingKey(location)) : -1;
  // A manually entered row is not offered as a saved selection until saved.
  const file = options.findIndex(t => location && sameFile(t, location));
  return <>
    <label>直接打开的图表或选区（可选）
      <select value={location && !available ? "missing" : index >= 0 ? index : file}
        onChange={e => change({ ...use, table: options[Number(e.target.value)] ?? null })}>
        <option value={-1}>只关联分析</option>
        {location && !available && <option disabled value="missing">{location.artifact_name}（暂不可用）</option>}
        {options.map((t, i) => {
          const display = analysis.figures?.find(f => sameFile(f, t))?.title || t.artifact_name;
          const repeated = sources.some(f => f.run_id !== t.run_id &&
            (f.artifact_name === t.artifact_name || ("title" in f && f.title === display)));
          return <option key={i} value={i}>
            {[display, repeated && "运行 " + t.run_id.slice(-8), codePart(t)].filter(Boolean).join("　")}
          </option>;
        })}
      </select>
    </label>
    {available && location.artifact_name.toLowerCase().endsWith(".csv") && (location.row_indices?.length ?? 0) <= 1 &&
      <label>原表记录行号（可选）
        <input type="number" min={1} step={1} placeholder="从 1 开始，不含表头。留空打开整张表"
          value={location.row_indices?.length ? location.row_indices[0] + 1 : ""}
          onChange={e => change({ ...use, table: {
            ...location, row_indices: e.target.value ? [e.target.valueAsNumber - 1] : null,
          } })} />
      </label>}
  </>;
}

function QuestionFields({ value, change, overview, id, choose, clarification, clarify, catalogue }: {
  catalogue: Catalogue;
  clarification: string; clarify: (value: string) => void;
  value: Question; change: (q: Question) => void; overview: InquiryOverview; id?: string;
  choose: (id: string) => void;
}) {
  const uses = value.uses ?? [];
  const originals = value.evidence_uses ?? [];
  function setUse(index: number, use?: Use) {
    const next = [...uses];
    if (use) next[index] = use;
    else next.splice(index, 1);
    change({ ...value, uses: next });
  }
  return <>
    <label>研究问题<textarea required rows={2} value={value.text}
      onChange={e => change({ ...value, text: e.target.value })} /></label>
    {id && <label>问题含义的变化（可选）
      <textarea rows={2} value={clarification} onChange={e => clarify(e.currentTarget.value)}
        placeholder="只改措辞时留空。若研究范围或关注的现象有变，请说明，以便复核原判断。" />
    </label>}
    <QuestionMaterials key={id} catalogue={catalogue} uses={value.material_uses ?? []}
      change={material_uses => change({ ...value, material_uses })} />
    {originals.length > 0 && <fieldset><legend>直接引用的资料</legend>
      {originals.map((item, index) => {
        const update = (next?: typeof item) => change({...value, evidence_uses:
          originals.flatMap((u, i) => i === index ? (next ? [next] : []) : [u])});
        return <div className="inquiry-use-fields" key={JSON.stringify(item.target) + index}>
          <strong>{item.title ?? "原始资料"}</strong>
          <label>用途<input value={item.purpose} required
            onChange={e => update({...item, purpose: e.target.value})} /></label>
          <label>在本题中的作用
            <select value={item.role ?? ""}
              onChange={e => update({...item, role: e.target.value as Use["role"] || null})}>
              <option value="">只说明用途</option>
              {Object.entries(roles).map(([k, name]) => <option key={k} value={k}>{name}</option>)}
            </select>
          </label>
          <button className="text-button" type="button" onClick={() => update()}>解除关联</button>
        </div>;
      })}
    </fieldset>}
    {overview.analyses.length > 0 && <fieldset><legend>用哪些分析回答这个问题</legend>
      {overview.analyses.map(analysis => {
        const name = analysisName(analysis, overview);
        const entries = uses.flatMap((use, i) => use.analysis_id === analysis.id ? [{ use, i }] : []);
        const add = () => setUse(uses.length, { analysis_id: analysis.id, purpose: "" });
        return <div key={analysis.id} className="inquiry-option">
          <label>{entries.length < 2 && <input type="checkbox" checked={!!entries.length}
            onChange={e => e.target.checked ? add() : setUse(entries[0].i)} />}
            <span>{name}{overview.analyses.some(a => a.id !== analysis.id && analysisName(a, overview) === name) &&
              <small>　{analysis.id.slice(-8)}</small>}</span>
          </label>
          {entries.map(({ use, i }) => <div className="inquiry-use-fields" key={i}>
            <label>这项分析在这里有何用途<textarea required rows={2} value={use.purpose}
              onChange={e => setUse(i, { ...use, purpose: e.target.value })} /></label>
            <label>在这个问题中的作用（可选）
              <select value={use.role ?? ""} onChange={e => setUse(i,
                { ...use, role: (e.target.value || null) as Use["role"] })}>
                <option value="">只说明用途</option>
                {Object.entries(roles).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
              </select>
            </label>
            <ReadingField overview={overview} analysis={analysis} use={use} change={next => setUse(i, next)} />
            {entries.length > 1 && <button className="text-button" type="button" onClick={() => setUse(i)}>
              移除这项用途
            </button>}
          </div>)}
          {!!entries.length && <button type="button" className="text-button" onClick={add}>
            <Icon name="plus" size={14} />添加另一项用途
          </button>}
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

function Versions({ research, item, catalogue }: { research: string; item: InquiryItem; catalogue: Catalogue }) {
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
        ? <>
          {v.content.material_uses?.map(u => <p key={u.adoption.digest}>
            <VersionLabel entry={materialVersion(u.adoption, catalogue)} />
            {materialRoles[u.role]}　{u.purpose}{u.reason && <small>选择理由　{u.reason}</small>}
          </p>)}
          {v.content.evidence_uses?.map((u, i) => <p key={i}>
            {[u.title, u.role && roles[u.role], u.purpose].filter(Boolean).join("　")}
          </p>)}
          {v.content.uses?.map((u, i) => <p key={i}>
            {[u.purpose, u.table?.artifact_name, u.table && codePart(u.table)].filter(Boolean).join("　")}
          </p>)}
        </>
        : v.content.kind === "comparison" ? <p>{v.content.reason}</p> : <><p>{v.content.definition}</p>{v.content.readings?.map(r => <p key={measurementKey(r.measurement)}>
          {r.measurement.id}　{r.rationale}　{r.scope}　{r.limitation}</p>)}</>}
    </article>)}
  </div>;
}

type Props = {
  materials?: Material[];
  readings?: ReadonlyMap<string, MaterialReadingSummary>;
  research: string;
  overview: InquiryOverview;
  initial?: string;
  materialsOnly?: boolean;
  onRefresh: () => void;
  onClose: () => void;
  onSaved: (item: InquiryItem) => void;
};

export function InquiryEditor(props: Props) {
  const { materialsOnly, initial, research, overview, onClose } = props;
  if (materialsOnly && !overview.items.some(item => item.id === initial && item.content.kind === "question")) {
    return <section className="inquiry-editor inquiry-material-editor" aria-label="整理用途">
      <div>
        <p role="alert">当前问题不可用，请重新选择问题。</p>
        <button type="button" onClick={onClose}>关闭</button>
      </div>
    </section>;
  }
  return <InquiryForm key={JSON.stringify([research, materialsOnly ? initial : null])} {...props} />;
}

function InquiryForm({ research, overview, initial, onClose, onSaved, onRefresh, materials, readings, materialsOnly }: Props) {
  const catalogue = { materials: new Map(materials?.map(m => [m.id, m])), readings };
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
  const [draft, setDraft] = useState<InquiryContent>(() => base?.content ?? newContent(key));
  const [changed, setChanged] = useState(false);
  const [clarification, setClarification] = useState("");
  const operation = useRef("");
  function choose(id: string) {
    if (changed && !window.confirm("放弃这项尚未保存的修改吗？")) return;
    const item = overview.items.find(item => item.id === id);
    setKey(id);
    setBase(item);
    setDraft(item?.content ?? newContent(id));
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
  return <section className={materialsOnly ? "inquiry-editor inquiry-material-editor" : "inquiry-editor"}
    aria-label={materialsOnly ? "整理用途" : "整理问题与概念"}>
    {!materialsOnly && <aside>{(["question", "concept"] as const).map(kind => <section key={kind}>
      <h4>{kind === "question" ? "研究问题" : "研究概念"}</h4>
      {overview.items.filter(item => item.content.kind === kind).map(item =>
        <button type="button" key={item.id} aria-pressed={key === item.id} disabled={pending}
          onClick={() => choose(item.id)}>{label(item.content)}
          {item.content.kind === "concept" && <small>{item.content.definition}</small>}
        </button>)}
      <button type="button" aria-pressed={key === kind} disabled={pending} onClick={() => choose(kind)}>
        <Icon name="plus" size={15} />{kind === "question" ? "添加问题" : "添加概念"}
      </button>
    </section>)}</aside>}
    <form onSubmit={save}>
      <fieldset disabled={pending}>
        {materialsOnly && draft.kind === "question" ? <>
          <strong>{draft.text}</strong>
          <QuestionMaterials focused catalogue={catalogue} uses={draft.material_uses ?? []}
            change={material_uses => change({ ...draft, material_uses })} />
        </> : draft.kind === "question" ? <QuestionFields value={draft} change={change} overview={overview} id={base?.id} choose={choose} catalogue={catalogue}
          clarification={clarification} clarify={value => {
            setClarification(value);
            operation.current = "";
            setChanged(true);
          }} />
          : draft.kind === "concept" && <ConceptFields value={draft} change={change} overview={overview} />}
      </fieldset>
      {!materialsOnly && base && <button type="button" aria-expanded={past} className="inquiry-origin" onClick={() => setPast(!past)}>
        <Icon name="history" size={15} />{base.origin.actor === "user" ? "研究者" : "研究助手"}保存的第 {base.version} 版
        <DisclosureIcon expanded={past} size={14} />
      </button>}
      {past && base && <Versions research={research} item={base} catalogue={catalogue} />}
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
