import { ObservationDetail, ObservationLookup, savedObservation } from "./ObservationDetail";
import type { components } from "../../shared/api/generated";
import { MarkdownReading } from "../../shared/MarkdownReading";
import { materialScopeText, sourceNumber } from "../../shared/materials";
import { interpretationMeaningLabels } from "../samples/MeasurementInterpretation";
import { basisReading, record, savedMaterial } from "./BasisReading";
import "./database-reading.css";

type S = components["schemas"];
type Definition = Pick<S["MeasurementDefinition"], "id" | "name" | "definition" | "value_domain">;
type Observation = {
  provenance_read?: unknown;
  raw_value: unknown;
  raw_code: unknown;
  raw_record?: Record<string, unknown>;
  source_location?: { ordinal?: number };
  physical_state?: string;
  semantic?: keyof typeof interpretationMeaningLabels;
};
type Feature = {
  object_id: string;
  measurement_id: string;
  name: string;
  observations: Observation[];
};

function isDomain(domain: unknown): domain is S["ValueDomain"] {
  return record(domain) && (domain.unit == null || typeof domain.unit === "string") &&
    (domain.missing_markers == null || Array.isArray(domain.missing_markers)) &&
    (domain.categories == null || (Array.isArray(domain.categories) &&
      domain.categories.every(c => record(c) && "code" in c &&
        (c.label == null || typeof c.label === "string") &&
        (c.description == null || typeof c.description === "string"))));
}

function isDefinition(value: unknown): value is Definition {
  return record(value) && typeof value.id === "string" && !!sourceNumber(value.id) &&
    typeof value.name === "string" && value.derivation == null && value.research_id == null &&
    (value.definition == null || typeof value.definition === "string") && isDomain(value.value_domain);
}

function isFeature(value: unknown): value is Feature {
  return record(value) && typeof value.object_id === "string" &&
    typeof value.measurement_id === "string" && !!sourceNumber(value.measurement_id) &&
    typeof value.name === "string" && Array.isArray(value.observations) &&
    value.observations.every(row => record(row) && "raw_value" in row && "raw_code" in row &&
      (row.raw_record == null || record(row.raw_record)) &&
      (row.source_location == null || (record(row.source_location) && Number.isInteger(row.source_location.ordinal))) &&
      (row.semantic == null || (typeof row.semantic === "string" && Object.hasOwn(interpretationMeaningLabels, row.semantic))));
}

function literal(value: unknown) {
  if (value === null) return "空值";
  if (value === "") return "空白";
  return typeof value === "string" && value.trim() ? value : JSON.stringify(value);
}

function DefinitionText({ domain, name, text, preview = false }: {
  domain: S["ValueDomain"]; name?: string; text?: string | null; preview?: boolean;
}) {
  const { categories, missing_markers, unit } = domain;
  // A catalogue name and the title inside the source can differ in wording.
  const heading = text?.match(/^#{1,6}[ \t]+([^\r\n]+)\r?\n/);
  const body = heading && heading[1].trim() === name
    ? text?.slice(heading[0].length).trimStart() || text : text;
  const prose = body && <div className="source-chapter" lang="und"><MarkdownReading text={body} /></div>;
  return <section className="database-definition" aria-label="变量原始定义">
    {(unit || !!missing_markers?.length) && <dl className="variable-definition-facts">
      {unit && <div><dt>单位</dt><dd>{unit}</dd></div>}
      {!!missing_markers?.length && <div>
        <dt>缺失标记</dt><dd><code>{missing_markers.map(literal).join("、")}</code></dd>
      </div>}
    </dl>}
    {preview && categories && categories.length > 8 && <p>共 {categories.length} 项编码，预览前 8 项。</p>}
    {!!categories?.length && <table className="variable-codes" aria-label="来源编码">
      <thead><tr><th scope="col">原始编码</th><th scope="col">标签与说明</th></tr></thead>
      <tbody>{(preview ? categories.slice(0, 8) : categories).map(({ code, label, description }, i) => (
        <tr key={i}>
          <td><code>{literal(code)}</code></td>
          <td lang="und"><div>
            {label && <span>{label}</span>}
            {description && description !== label && <span>{description}</span>}
          </div></td>
        </tr>
      ))}</tbody>
    </table>}
    {preview && prose ? <details><summary>来源定义原文</summary>{prose}</details> : prose}
  </section>;
}

const notes = [
  ["sub_case", "涉及对象"], ["comment", "原表注释"], ["source_comment", "来源注释"],
  ["source", "出处"], ["source_coded_data", "编码出处"], ["admin_comment", "编目注释"],
  ["example_ids", "例句编号"],
];

export function SourceObservation({ row, research }: { row: Observation; research?: string }) {
  const raw = row.raw_record;
  const ordinal = row.source_location?.ordinal;
  const fields = notes.filter(([key]) => raw && key in raw &&
    (key === "comment" || (raw[key] != null && raw[key] !== "")));
  return <div className="database-observation">
    <dl className="variable-definition-facts">
      <div><dt>原值</dt><dd><strong>{row.physical_state === "absent_field" && row.raw_value == null
        ? "原表无此字段" : row.raw_value === undefined ? "未记录" : literal(row.raw_value)}</strong></dd></div>
      {row.raw_code !== undefined && <div><dt>原码</dt><dd>{literal(row.raw_code)}</dd></div>}
      {row.semantic && row.semantic !== "substantive" &&
        <div><dt>当时判读</dt><dd>{interpretationMeaningLabels[row.semantic]}</dd></div>}
      {raw?.year != null && raw.year !== "" && <div><dt>记录时期</dt><dd>{literal(raw.year)}</dd></div>}
      {raw?.coders != null && raw.coders !== "" && <div><dt>编码者</dt><dd>{literal(raw.coders)}</dd></div>}
      {ordinal != null && <div><dt>原表</dt><dd>第 {ordinal} 条</dd></div>}
    </dl>
    {!!fields.length && <dl className="variable-definition-facts">
      {fields.map(([key, label]) => <div key={key}>
        <dt>{label}</dt><dd lang="und">{literal(raw?.[key])}</dd>
      </div>)}
    </dl>}
    {research && <ObservationLookup research={research} read={row.provenance_read} />}
  </div>;
}

function ObjectRecords({ items, research }: { items: Feature[]; research: string }) {
  return <div className="database-records">
    {items.map(({ measurement_id, name, observations }, index) => (
      <section key={index}>
        <h3><bdi>{sourceNumber(measurement_id)}</bdi> <bdi lang="und">{name}</bdi></h3>
        {!observations.length && <p>这个对象在该变量下没有原始记录。</p>}
        {observations.length > 1 && <small>共 {observations.length} 条原始记录</small>}
        {observations.map((row, i) => <SourceObservation key={i} row={row} research={research} />)}
      </section>
    ))}
  </div>;
}

// A citation of one observation supplies its parent names separately. Keep the
// original value intact, including when another period has the same raw value.
function selectedObservation(source: unknown, value: unknown) {
  if (!record(source) || !record(value)) return;
  const { object_id, measurement_id, measurement_name: name } = source;
  if (typeof object_id !== "string" || typeof measurement_id !== "string") return;
  const [database, variable] = measurement_id.split(":");
  if (!object_id.startsWith(database + ":")) return;
  const raw = value.raw_record;
  if (record(raw)) {
    const id = database === "dplace" ? raw.society_id : raw.language_id;
    if ((id != null && id !== object_id.split(":").at(-1)) ||
        (raw.variable_id != null && raw.variable_id !== variable)) return;
  }
  return { object_id, measurement_id, name, observations: [value] };
}

// Read only the selected, saved source data. The same paths can also hold
// search hits, chapters, derived measurements and unrelated connection tables.
export function databaseReading({ target, original }: S["EvidenceTrace"], research: string) {
  const value = original?.value;
  const pointer = target.pointer ?? "";
  if (target.kind === "measurement" && record(value)) {
    if (original?.reading_tool === "measurement.read" && pointer === "/data") {
      if (!record(value.value)) return;
      const { measurement, measurement_ref, material, material_id } = value.value;
      if (!isDefinition(measurement) || !record(measurement_ref) || measurement_ref.id !== measurement.id ||
          (target.version && (target.id !== measurement.id || target.version !== measurement_ref.digest))) return;
      if (material != null && (!savedMaterial(material) || material.id !== material_id ||
          material.measurement.id !== measurement.id)) return;
      return {
        title: measurement.name,
        subtitle: sourceNumber(measurement.id) + "　变量定义",
        body: <>
          {material && <p>这版材料的范围为{materialScopeText(material)}
            {material.included_codes == null && "，未限定编码"}。</p>}
          <DefinitionText domain={measurement.value_domain} name={measurement.name}
            text={measurement.definition} preview />
        </>,
      };
    }
    // variables.read also returns a separate citation for the codebook alone.
    if (/^\/data\/items\/\d+\/definition\/value_domain$/.test(pointer)) {
      if (!isDomain(value) || !(value.unit || value.categories?.length || value.missing_markers?.length)) return;
      return { title: "编码与取值", subtitle: "变量定义", body: <DefinitionText domain={value} /> };
    }
    const definition = record(value.definition) ? value.definition
      : record(value.measurement) ? value.measurement : value;
    if (!isDefinition(definition) || (target.version && definition.id !== target.id) ||
      (record(value.measurement) && value.measurement.id !== definition.id) ||
      (record(value.measurement_ref) && value.measurement_ref.id !== definition.id)) return;
    return {
      title: definition.name,
      subtitle: sourceNumber(definition.id) + "　变量定义",
      body: <DefinitionText domain={definition.value_domain} name={definition.name} text={definition.definition} />,
    };
  }
  if (target.kind !== "observation") return;
  const observation = savedObservation(original?.observation_detail);
  if (observation) return {
    title: observation.location.observation_id,
    subtitle: "原始观察",
    body: <ObservationDetail detail={observation} />,
  };
  const basis = basisReading(research, original?.reading_tool, pointer, value);
  if (basis) return basis;
  const page = pointer === "/data" && record(value) ? value.value : value;
  const wholePage = (pointer === "/data" || pointer === "/data/value") &&
    record(page) && page.kind === "object_features";
  const source = wholePage && record(page.summary) ? page.summary.object : original?.source_object;
  const items = wholePage ? page.items : pointer === "/data/value/items" ? value
    : /^\/data\/value\/items\/\d+$/.test(pointer) ? [value]
    : /^\/data\/value\/items\/(?:0|[1-9]\d*)\/observations\/(?:0|[1-9]\d*)$/.test(pointer)
      ? [selectedObservation(source, value)] : undefined;
  if (!Array.isArray(items) || !items.length || !items.every(isFeature)) return;
  const id = items[0].object_id;
  if (!items.every(item => item.object_id === id)) return;
  const name = record(source) && source.object_id === id && typeof source.name === "string" && source.name.trim();
  return {
    title: name || id,
    subtitle: [name && id, "原始记录", items.length + " 个变量"].filter(Boolean).join("　"),
    body: <ObjectRecords items={items} research={research} />,
  };
}
