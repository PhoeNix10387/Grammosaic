import { useState } from "react";
import { request } from "../../shared/api/client";
import { databaseName } from "../../shared/materials";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { valueText } from "../knowledge/PublicEvidence";
import { record } from "./BasisReading";

function locator(value: unknown) {
  if (!record(value) || value.kind !== "observation") return;
  const { source, version, ordinal, observation_id } = value;
  if (typeof source === "string" && ["grambank", "wals", "dplace"].includes(source) &&
      typeof version === "string" && version && typeof ordinal === "number" && Number.isSafeInteger(ordinal) && ordinal > 0 &&
      typeof observation_id === "string" && observation_id)
    return { kind: value.kind, source, version, ordinal, observation_id };
}

export function savedObservation(data: unknown) {
  if (!record(data) || !record(data.observation) || !record(data.source_location)) return;
  const { source, table, ordinal } = data.source_location;
  if (table !== "observations" || !record(source)) return;
  const location = locator({ kind: data.kind, source: source.source, version: source.version,
    ordinal, observation_id: data.observation.observation_id });
  if (location && (data.observation._source_row == null || data.observation._source_row === ordinal))
    return { data, location, observation: data.observation };
}

type Detail = NonNullable<ReturnType<typeof savedObservation>>;

function fields(value: unknown) {
  return record(value) ? value : {};
}

function facts(rows: Record<string, unknown>) {
  const items = Object.entries(rows).filter(([, v]) => v != null && v !== "");
  if (!items.length) return null;
  return <dl className="variable-definition-facts">
    {items.map(([label, value]) => <div key={label}><dt>{label}</dt><dd dir="auto">{valueText(value)}</dd></div>)}
  </dl>;
}

export function ObservationDetail({ detail }: { detail: Detail }) {
  const { data, location, observation: row } = detail;
  const language = fields(data.language);
  const society = fields(data.society);
  const variable = fields(data.variable);
  const code = fields(data.code);
  const chapter = fields(data.chapter);
  const dataset = fields(data.dataset);
  const citations = Array.isArray(data.source_citations) ? data.source_citations : [];
  return <section className="database-observation" aria-label="观察与出处">
    <header>
      <strong>观察对象与原码</strong>
      <small title={location.version}>{databaseName(location.source)}　原表第 {location.ordinal} 条　{location.observation_id}</small>
    </header>
    {facts({
      语言或变体: language.name, 语言编号: row.language_id, 原表层级: language.level,
      所属语言编号: language.language_level_id !== row.language_id ? language.language_level_id : undefined,
      社会: society.name, 社会编号: row.society_id,
      社会资料集: society.society_collection_id, 原资料名称: society.name_and_id_in_source,
      涉及对象: row.sub_case, 观察所附年份: row.year, 社会参考年份: society.main_focal_year,
    })}
    {facts({
      变量: row.variable_id, 名称: variable.name, 原值: "value_raw" in row ? valueText(row.value_raw) : undefined,
      单位: variable.unit, 原码: row.code_id, 类别: code.name !== row.value_raw ? code.name : undefined,
      编码说明: code.description,
      原注: row.comment, 来源注释: row.source_comment, 编码出处: row.source_coded_data, 编目注释: row.admin_comment,
    })}
    {variable.description != null && variable.description !== "" && <details>
      <summary>变量定义原文</summary><p className="evidence-text" dir="auto">{valueText(variable.description)}</p>
    </details>}
    <header><strong>编者与取值依据</strong></header>
    {facts({
      编码者编号: row.coders,
      编码者: Array.isArray(data.coders) && data.coders.length ? data.coders.map(coder =>
        fields(coder).name ?? "姓名未查到") : undefined,
      章节编者: chapter.contributor, 章节书目: chapter.citation,
      数据集编者: dataset.contributor, 数据集书目: dataset.citation,
    })}
    {citations.length ? <>
      {facts({ 观察引文: citations })}
      <small>引文和页码来自数据库记录，仅凭转引无法确认原书内容。</small>
    </> : <small>未见这条观察的直接引文。</small>}
    {Array.isArray(data.works) && data.works.filter(record).map((work, i) =>
      <div key={i}>{facts({ 书目键: work.key, 题名: work.title, 作者: work.author, 编者: work.editor,
        出版年: work.publication_year, 版次: work.edition, DOI: work.doi })}
        {work.status === "bibliography_unavailable" && <small>该版书目暂不可用。</small>}
        {work.status === "key_not_found" && <small>该版书目中未查到此键。</small>}
      </div>)}
    {Array.isArray(data.examples) && data.examples.length > 0 && <header><strong>关联例句</strong></header>}
    {Array.isArray(data.examples) && data.examples.map((example, i) => record(example) ?
      <section key={i} aria-label={`原例 ${i + 1}`}>
        {facts({ 原例: example.example_id, 例表行号: example._source_row, 例句语言: example.language_id,
          原文: example.primary_text, 切分: example.analyzed_word, 逐词释义: example.gloss,
          翻译: example.translated_text, 例句注释: example.comment, 例句出处: example.source })}
      </section> : <small key={i}>第 {i + 1} 个原例未查到。</small>)}
    <details><summary>数据库版本</summary><code>{location.version}</code></details>
  </section>;
}

export function ObservationLookup({ research, read }: { research: string; read: unknown }) {
  const query = record(read) && read.tool === "data.connections" && locator(read.arguments);
  return query ? <Lookup key={JSON.stringify([research, query])} research={research} query={query} /> : null;
}

function Lookup({ research, query }: { research: string; query: Detail["location"] }) {
  const [open, setOpen] = useState(false);
  const path = "/researches/" + encodeURIComponent(research) + "/data-connections/read";
  const body = JSON.stringify(query);
  const result = useObjectRead(path + body, async signal => {
    const detail = savedObservation(await request(path, { method: "POST", readOnly: true, body, signal }));
    if (!detail || detail.location.version !== query.version || detail.location.source !== query.source ||
        detail.location.ordinal !== query.ordinal || detail.location.observation_id !== query.observation_id)
      throw new Error("无法确认这条观察在所选版本中的位置。");
    return detail;
  }, undefined, { enabled: open, reuseCompleted: true });
  return <details onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>核对原码、编者与出处</summary>
    <ReadFeedback label="原始观察" {...result} />
    {result.value && <ObservationDetail detail={result.value} />}
  </details>;
}
