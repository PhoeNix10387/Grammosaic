import type { components } from "../../shared/api/generated";
import { databaseName, materialScopeText, sourceNumber } from "../../shared/materials";
import { AdoptionDetails, QuestionAdoptions } from "../measurements/AdoptionDetails";
import {
  auditBasis, auditCodes, auditObjects, connectionLabel, languageEntries, pairingChangeLabel, pairingReason,
  sampleReason, stageNames, unitNames, type AuditCounts, type PairingComparison,
} from "../samples/sampleReasons";

type S = components["schemas"];
type Use = S["QuestionMaterial"];
type Stage = S["SampleFormationStage"];
type Member = {
  label: string;
  connection: keyof typeof connectionLabel;
  usable: boolean;
  causes: { reason: string; column_id?: string | null }[];
};
const limit = 8;

export function record(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}
function count(value: unknown): value is number {
  return Number.isSafeInteger(value) && Number(value) >= 0;
}
function strings(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(item => typeof item === "string");
}
function levels(value: unknown): value is Record<string, number> | undefined | null {
  return value == null || (record(value) && Object.values(value).every(count));
}
function isCounts(value: unknown): value is AuditCounts {
  return record(value) && count(value.units) && count(value.languages) &&
    count(value.societies) && count(value.joint) && levels(value.language_object_levels);
}

// Only the saved material supplies its scope. Its current namesake can have different codes.
export function savedMaterial(value: unknown): value is S["Material"] {
  if (!record(value) || typeof value.id !== "string" || typeof value.name !== "string" ||
      !record(value.measurement) || typeof value.measurement.id !== "string" ||
      !record(value.scope) || !(value.included_codes === null || Array.isArray(value.included_codes))) return false;
  if (value.adoption != null && (!record(value.adoption) || value.adoption.id !== value.id)) return false;
  const scope = value.scope;
  if (scope.kind !== "language" && scope.kind !== "society") return false;
  const fields = scope.kind === "language"
    ? [scope.family_roots, scope.excluded_family_roots]
    : [scope.society_areas, scope.excluded_society_areas];
  return fields.every(field => field == null || strings(field));
}

function overview(value: Record<string, unknown>) {
  const { bag, materials } = value;
  if (!strings(bag) || !Array.isArray(materials) || !materials.every(savedMaterial)) return;
  const items = new Map(materials.map(material => [material.id, material]));
  if (items.size !== materials.length || new Set(bag).size !== bag.length || bag.some(id => !items.has(id))) return;
  return {
    title: "材料栏", subtitle: "读取时的材料范围",
    body: <div className="database-records">
      {bag.length === 0 && <p>读取时材料栏为空。</p>}
      {bag.length > limit && <p>共 {bag.length} 项，预览前 {limit} 项。</p>}
      {bag.slice(0, limit).map(id => {
        const item = items.get(id)!;
        return <section key={id}>
          <h3><bdi>{sourceNumber(item.measurement.id)}</bdi>{item.name}</h3>
          <p>{materialScopeText(item)}</p>
        </section>;
      })}
    </div>,
  };
}

function questionReading(value: unknown, research: string) {
  if (!record(value) || typeof value.question_id !== "string" || typeof value.question !== "string" ||
      !count(value.version) || !Array.isArray(value.material_uses) || !value.material_uses.length) return;
  const uses: Use[] = [];
  for (const item of value.material_uses) {
    if (!record(item) || !record(item.read) || item.read.tool !== "measurement.read" ||
        !record(item.read.arguments) || typeof item.purpose !== "string" ||
        (item.reason != null && typeof item.reason !== "string") ||
        (item.role !== "adopted" && item.role !== "alternative" && item.role !== "candidate")) return;
    const { material_id: id, adoption_digest: digest } = item.read.arguments;
    if (typeof id !== "string" || !id || typeof digest !== "string" || !digest) return;
    uses.push({ adoption: { id, digest }, role: item.role, purpose: item.purpose, reason: item.reason });
  }
  const pairings = Array.isArray(value.pairings) ? value.pairings : [];
  const working = (Array.isArray(value.working_materials) ? value.working_materials : []).flatMap(row => {
    if (!record(row) || !record(row.current_read) || row.current_read.tool !== "measurement.read" ||
        !record(row.current_read.arguments)) return [];
    const { material_id: id, adoption_digest: digest } = row.current_read.arguments;
    if (typeof digest !== "string" || !digest || typeof id !== "string" ||
        !uses.some(item => item.adoption.id === id)) return [];
    return [{ adoption: { id, digest } }];
  });
  return {
    title: value.question, subtitle: "问题第 " + value.version + " 版　当时的依据",
    body: <section className="database-records" aria-label="问题采用依据">
      <dl className="variable-definition-facts">
        {(["adopted", "alternative", "candidate"] as const).map(role => {
          const group = uses.filter(use => use.role === role);
          return group.length > 0 && <div key={role}>
            <dt>{{ adopted: "已采用", alternative: "备选", candidate: "候选" }[role]}</dt>
            <dd>{group.slice(0, 3).map(use => use.purpose).join("、")}
              {group.length > 3 && "等 " + group.length + " 项"}</dd>
          </div>;
        })}
      </dl>
      <QuestionAdoptions research={research} uses={uses} />
      {working.length > 0 &&
        <AdoptionDetails research={research} items={working} label="对照读取时的工作版本" />}
      {pairings.length > 3 && <p>共 {pairings.length} 项对应决定，预览前 3 项。</p>}
      {pairings.slice(0, 3).map((pair, index) => {
        if (!record(pair) || (pair.basis !== "adopted_scenario" && pair.basis !== "original_sample")) return null;
        return <p key={index}>
          <strong>{pair.basis === "adopted_scenario" ? "采用替代对应" : "沿用原样本对应"}</strong>
          {typeof pair.reason === "string" && "　" + pair.reason}
        </p>;
      })}
    </section>,
  };
}

function isStage(item: unknown): item is Stage {
  return record(item) && typeof item.stage === "string" && Object.hasOwn(stageNames, item.stage) &&
    typeof item.unit === "string" && Object.hasOwn(unitNames, item.unit) &&
    (item.column_id == null || typeof item.column_id === "string") &&
    count(item.count) && count(item.language_count) && count(item.society_count) && levels(item.language_object_levels);
}
function formation(value: Record<string, unknown>) {
  const { stages } = value;
  if (!Array.isArray(stages) || !stages.length || !stages.every(isStage)) return;
  // Preserve the overall stages even when there are many source columns.
  const visible = stages.length > limit ? stages.filter(item => !item.column_id) : stages;
  if (!visible.length || visible.length > limit) return;
  return {
    title: "样本形成过程", subtitle: "按原件中的记录单位计数",
    body: <section className="database-records">
      {visible.length < stages.length && <p>各列的来源记录和范围见完整原件。</p>}
      <table className="variable-codes" aria-label="样本形成过程">
        <thead><tr><th>阶段</th><th>记录数</th><th>涉及对象（去重）</th></tr></thead>
        <tbody>{visible.map((item, i) => <tr key={i}>
          <td>{item.column_id && <>{sourceNumber(item.column_id) ?? item.column_id}<br /></>}{stageNames[item.stage]}</td>
          <td>{item.count} {unitNames[item.unit]}</td>
          <td>{auditObjects({
            languages: item.language_count, societies: item.society_count,
            language_object_levels: item.language_object_levels,
          }) || "—"}</td>
        </tr>)}</tbody>
      </table>
    </section>,
  };
}

function isCauses(value: unknown): value is Member["causes"] {
  return Array.isArray(value) && value.every(cause => record(cause) &&
    typeof cause.reason === "string" && (cause.column_id == null || typeof cause.column_id === "string"));
}
function isMember(row: unknown): row is Member {
  return record(row) && typeof row.label === "string" && typeof row.usable === "boolean" &&
    typeof row.connection === "string" && Object.hasOwn(connectionLabel, row.connection) &&
    isCauses(row.causes);
}
function isFilter(item: unknown): item is S["ColumnCodes"] {
  return record(item) && typeof item.column_id === "string" && strings(item.codes) && item.codes.length > 0;
}
function isBasis(value: unknown): value is Pick<S["AuditPosition"], "base_codes" | "contrast"> {
  return record(value) &&
    (value.base_codes == null || (Array.isArray(value.base_codes) && value.base_codes.every(isFilter))) &&
    (value.contrast == null || (isFilter(value.contrast) && value.contrast.codes.length === 2));
}
function diagnosis(value: unknown) {
  if (!record(value) || (value.view !== "members" && value.view !== "records")) return;
  const { rows, base, selected, offset, total } = value;
  const audit = value.audit ?? {};
  if (!Array.isArray(rows) || !rows.every(isMember) || !record(base) || !count(base.units) ||
      !isCounts(selected) || !isBasis(audit) || !count(offset) || !count(total)) return;
  const basis = auditBasis(audit, key => {
    const column = record(value.columns) && value.columns[key];
    return record(column) && typeof column.measurement_id === "string"
      ? sourceNumber(column.measurement_id) ?? key : sourceNumber(key) ?? key;
  }, value.matching as S["SampleMatchingBinding"] | undefined);
  const objects = auditObjects(selected);
  const visible = rows.slice(0, limit);
  return {
    title: "样本核查记录", subtitle: "读取时的选区",
    body: <section className="database-records">
      <p>{basis}在 {base.units} 条记录中选中 {selected.units} 条{objects && "，涉及 " + objects}。
        {selected.units > 0 && <>其中 {selected.joint} 条共同可用。</>}</p>
      {visible.length === 0 && total > 0 && <p>保存的这一页没有成员记录。</p>}
      {visible.length > 0 && (offset > 0 || visible.length < total) &&
        <p>此处预览第 {offset + 1}{visible.length > 1 && "–" + (offset + visible.length)} 条。</p>}
      {visible.map((row, i) => <section key={i}>
        <h3>{row.label}</h3>
        <p>{connectionLabel[row.connection]}，{row.usable ? "共同可用" : "未进入共同样本"}。</p>
        {!!row.causes.length && <p>{reasons(row.causes)}</p>}
      </section>)}
    </section>,
  };
}

function isComparison(item: unknown): item is PairingComparison {
  return record(item) && typeof item.scenario_ref === "string" && !!item.scenario_ref &&
    typeof item.exact_only === "boolean" && count(item.changes) &&
    count(item.baseline) && count(item.baseline_languages) && levels(item.baseline_language_object_levels) &&
    count(item.scenario) && count(item.scenario_languages) && levels(item.scenario_language_object_levels);
}

// Read the assignment at the time of the comparison, including its pagination.
// A later decision for the same question must not relabel a quoted result.
function pairingComparison(page: unknown) {
  if (!record(page) || typeof page.sample_ref !== "string" || !Array.isArray(page.questions)) return;
  const { items, offset, total } = page;
  if (!Array.isArray(items) || !items.length || !items.every(isComparison) ||
      !count(offset) || !count(total) || offset + items.length > total) return;
  const first = items[0];
  const baseline = languageEntries(first.baseline_languages, first.baseline_language_object_levels);
  if (items.some(item => item.baseline !== first.baseline ||
      languageEntries(item.baseline_languages, item.baseline_language_object_levels) !== baseline)) return;
  const adopted = new Map<string, string[]>();
  for (const question of page.questions) {
    if (!record(question) || typeof question.text !== "string") return;
    const key = question.adopted_scenario;
    if (key == null) continue;
    if (typeof key !== "string" || !question.text) return;
    adopted.set(key, [...(adopted.get(key) ?? []), question.text]);
  }
  return {
    title: "配对方案对照", subtitle: "读取时各研究问题采用的方案",
    body: <section className="database-records">
      {total > items.length && <p>共 {total} 项方案，此次读取第 {offset + 1}–{offset + items.length} 项。</p>}
      <table className="variable-codes" aria-label="保存的配对方案">
        <thead><tr><th>方案及采用它的研究问题</th><th>共同可用</th><th>语言侧对象（去重）</th></tr></thead>
        <tbody>
          <tr><td>原样本</td><td>{first.baseline} 对</td><td>{baseline}</td></tr>
          {items.map((item, i) => <tr key={item.scenario_ref}>
            <td>{offset + i + 1}. {pairingChangeLabel(item)}<br />
              {adopted.get(item.scenario_ref)?.join("、") ?? "读取时未采用"}</td>
            <td>{item.scenario} 对</td>
            <td>{languageEntries(item.scenario_languages, item.scenario_language_object_levels)}</td>
          </tr>)}
        </tbody>
      </table>
    </section>,
  };
}

function pairingRows(rows: unknown) {
  if (!Array.isArray(rows) || !rows.length) return;
  const entries = rows.map(row => {
    if (!record(row) || typeof row.society_name !== "string" ||
        typeof row.common_usable !== "boolean" || typeof row.actual_correspondence !== "boolean" ||
        !record(row.fixed_match)) return;
    const reason = row.fixed_match.qualification || row.fixed_match.state;
    const language = row.actual_correspondence ? row.language_name : "无对应";
    if (typeof language !== "string" || typeof reason !== "string") return;
    return { society: row.society_name, language, reason, usable: row.common_usable };
  });
  if (entries.some(row => !row)) return;
  return <table className="variable-codes" aria-label="本次读取的对应">
    <thead><tr><th>社会</th><th>语言侧条目</th><th>对应依据</th><th>共同可用</th></tr></thead>
    <tbody>{entries.map((row, i) => row && <tr key={i}>
      <td>{row.society}</td><td>{row.language}</td>
      <td>{pairingReason(row.reason)}</td><td>{row.usable ? "是" : "否"}</td>
    </tr>)}</tbody>
  </table>;
}

function pairingQuality(page: Record<string, unknown>) {
  const { society_count: total, matched_societies: matched, usable_societies: usable, groups, rows } = page;
  if (!count(total) || !count(matched) || !count(usable) || usable > matched || matched > total ||
      !Array.isArray(groups) || !Array.isArray(rows) || !count(page.offset) || !count(page.total)) return;
  const valid = groups.every(item => record(item) && typeof item.group === "string" &&
    count(item.society_count) && count(item.jointly_usable_societies));
  if (!valid) return;
  const table = pairingRows(rows);
  if (rows.length && !table) return;
  return {
    title: "原样本的配对情况", subtitle: "按社会计数",
    body: <section className="database-records">
      <p>共 {total} 个社会，{matched} 个配到语言侧条目，{usable} 个在各项测量中共同可用。</p>
      <table className="variable-codes" aria-label="原样本配对情况">
        <thead><tr><th>对应情况</th><th>社会数</th><th>共同可用</th></tr></thead>
        <tbody>{groups.map((group, i) => <tr key={i}>
          <td>{pairingReason(group.group)}</td><td>{group.society_count}</td>
          <td>{group.jointly_usable_societies}</td>
        </tr>)}</tbody>
      </table>
      {table ? <>
        <p>本次查询匹配 {page.total} 条。{(page.offset > 0 || page.total !== rows.length) &&
          <>本次读取了第 {page.offset + 1}{rows.length > 1 && `–${page.offset + rows.length}`} 条。</>}</p>
        {table}
      </> : <p>本次查询共匹配 {page.total} 条，本页没有记录。</p>}
    </section>,
  };
}

const languageGroups: Record<string, string> = {
  unpaired: "没有对应社会", paired: "有对应社会", joint: "至少一对共同可用",
  paired_without_joint: "有对应社会，但没有共同可用的配对",
  changed: "对应社会有变动", lost_last: "失去全部对应",
  lost_some: "有原对应退出，仍有对应社会", lost_joint: "不再有共同可用的配对",
};
const objectLevels: Record<string, string> = {
  language: "语言", dialect: "方言", family: "语族", unknown: "层级未明",
};
type Links = {
  society_keys: string[];
  joint_society_keys: string[];
  unavailable: Record<string, Member["causes"]>;
};
function sameKeys(keys: string[], expected: string[]) {
  const unique = new Set(expected);
  return unique.size === expected.length && keys.length === unique.size && keys.every(key => unique.delete(key));
}
function isLinks(value: unknown): value is Links {
  return record(value) && strings(value.society_keys) && strings(value.joint_society_keys) &&
    record(value.unavailable) && Object.values(value.unavailable).every(isCauses) &&
    sameKeys(value.society_keys, [...value.joint_society_keys, ...Object.keys(value.unavailable)]);
}
function reasons(causes: Member["causes"]) {
  return causes.map(({ reason, column_id: id }) =>
    [id && (sourceNumber(id) ?? id), sampleReason(reason)].filter(Boolean).join(" ")).join("，");
}

function linkDetails(links: Links, prefix = "") {
  return <>
    {!!links.joint_society_keys.length && <p>{prefix}共同可用　{links.joint_society_keys.join("、")}</p>}
    {Object.entries(links.unavailable).map(([key, causes]) =>
      <p key={key}>{prefix}已配对但不可共同使用　{key}　{reasons(causes)}</p>)}
  </>;
}

function rosterEntry(row: unknown) {
  if (!record(row) || typeof row.language_key !== "string" || !row.language_key ||
      typeof row.language_name !== "string" || !isCauses(row.exclusions) ||
      !record(row.values) || Object.values(row.values).some(v => v !== null && typeof v !== "string")) return;
  const { baseline, selected, lost_society_keys: lost, gained_society_keys: gained } = row;
  const level = row.language_object_level ?? "unknown";
  if (typeof level !== "string" || !Object.hasOwn(objectLevels, level) ||
      !isLinks(baseline) || !isLinks(selected) || !strings(lost) || !strings(gained) ||
      !sameKeys(lost, baseline.society_keys.filter(k => !selected.society_keys.includes(k))) ||
      !sameKeys(gained, selected.society_keys.filter(k => !baseline.society_keys.includes(k)))) return;
  const paired = selected.society_keys.length;
  const joint = selected.joint_society_keys.length;
  const changed = !!(lost.length || gained.length);
  const status = [
    lost.length && (paired ? `移出 ${lost.length} 项原对应` : "失去全部对应"),
    gained.length && `新增 ${gained.length} 项对应`,
    paired ? (lost.length ? "仍对应 " : "对应 ") + paired + " 个社会" : "没有对应社会",
    joint ? `${joint} 对共同可用` : baseline.joint_society_keys.length
      ? "不再有共同可用的配对" : paired && "没有共同可用的配对",
  ].filter(Boolean).join("，");
  const values = Object.entries(row.values).map(([id, value]) =>
    (sourceNumber(id) ?? id) + " " + (value ?? "无可用编码"));
  return <section key={row.language_key}>
    <h3><bdi lang="und">{row.language_name}</bdi>{objectLevels[level]}</h3>
    <p>{status}。</p>
    <details>
      <summary>查看编号、取值和对应社会</summary>
      <p>{row.language_key}</p>
      {!!values.length && <p>语言侧取值　{values.join("，")}</p>}
      {!!row.exclusions.length && <p>语言侧限制　{reasons(row.exclusions)}</p>}
      {!!lost.length && <p>失去的对应　{lost.join("、")}</p>}
      {!!gained.length && <p>新增的对应　{gained.join("、")}</p>}
      {changed && linkDetails(baseline, "原样本中")}
      {linkDetails(selected, changed ? "变动后" : "")}
    </details>
  </section>;
}

// A rows-only citation carries neither a plan identity nor a selection denominator.
function pairingRoster(rows: unknown, page?: Record<string, unknown>) {
  if (!Array.isArray(rows) || (!page && !rows.length)) return;
  const entries = rows.map(rosterEntry);
  if (entries.some(entry => !entry) || new Set(rows.map(row => row.language_key)).size !== entries.length) return;
  let subtitle = "本次引用的语言侧条目";
  let scope;
  if (page) {
    const { selected_scenario: scenario, language_group: group, language_object_levels: counts,
      offset, total, search, language_keys: keys, codes, matching } = page;
    if (typeof page.sample_ref !== "string" || !record(matching) || typeof matching.language_source !== "string" ||
        (scenario !== null && (typeof scenario !== "string" || !scenario)) ||
        (scenario === null && rows.some(row => row.lost_society_keys.length || row.gained_society_keys.length)) ||
        (group != null && (typeof group !== "string" || !Object.hasOwn(languageGroups, group))) ||
        (search != null && typeof search !== "string") || (keys != null && !strings(keys)) ||
        (codes != null && (!Array.isArray(codes) || !codes.every(isFilter))) ||
        !count(offset) || !count(total) || total !== page.language_count || (rows.length && offset + rows.length > total) ||
        !levels(counts) || !counts || (Object.keys(counts).length && Object.values(counts).reduce((a, b) => a + b, 0) !== total)) return;
    const original = record(matching.reused_from) && matching.reused_from.scenario_ref
      ? "这份样本沿用的改配方案" : "这份样本保存的对应";
    subtitle = databaseName(matching.language_source) + "　" + (scenario ? "读取时所选的配对方案" : original);
    const filters = [
      group && languageGroups[group], search && `查找“${search}”`, keys && "仅查指定对象",
      auditCodes(codes ?? undefined, id => sourceNumber(id) ?? id),
    ].filter(Boolean).join("，");
    scope = <>
      <p>{filters && filters + "。"}本次查询共匹配 {languageEntries(total, counts)}。
        {rows.length ? <>本页为第 {offset + 1}{rows.length > 1 && "–" + (offset + rows.length)} 条。</>
          : total > 0 && "本页没有记录。"}</p>
      {scenario && <details><summary>查看所选方案编号</summary><p>{scenario}</p></details>}
    </>;
  }
  return {
    title: "语言侧配对名单", subtitle,
    body: <section className="database-records" aria-label="语言侧配对名单">
      {scope}
      {entries.slice(0, limit)}
      {entries.length > limit && <details>
        <summary>查看本页其余 {entries.length - limit} 条</summary>
        <div className="database-records">{entries.slice(limit)}</div>
      </details>}
    </section>,
  };
}

// A full change stores the assignment state in before/after. A differences
// page uses those same fields for the names. Only an explicit null means unpaired.
function assignedLanguage(item: Record<string, unknown>, side: "before" | "after") {
  const key = `${side}_language_key`;
  return item[`${side}_language_name`] ?? (key in item ? item[key] : item[side]);
}

function pairingChanges(items: unknown) {
  if (!Array.isArray(items) || !items.length) return;
  const entries = items.map(item => {
    if (!record(item) || typeof item.before_included !== "boolean" ||
        typeof item.after_included !== "boolean" || typeof item.basis !== "string") return;
    const society = item.society_name ?? item.society ?? item.society_key;
    const before = assignedLanguage(item, "before");
    const after = assignedLanguage(item, "after");
    if (typeof society !== "string" || (before === null && after === null) ||
        (typeof before !== "string" && (before !== null || item.before_included)) ||
        (typeof after !== "string" && (after !== null || item.after_included))) return;
    const status = item.before_included
      ? (item.after_included ? "仍可用" : "退出样本")
      : (item.after_included ? "进入样本" : "仍不可用");
    return { society, before: before ?? "无对应", after: after ?? "无对应", status, basis: item.basis };
  });
  if (entries.some(row => !row)) return;
  return {
    title: "配对变化", subtitle: "本次引用的记录",
    body: <section className="database-records">
      <table className="variable-codes" aria-label="引用的配对变化">
        <thead><tr><th>社会</th><th>原样本</th><th>所引方案</th><th>共同样本</th></tr></thead>
        {entries.map((row, i) => row && <tbody key={i}>
          <tr><td>{row.society}</td><td>{row.before}</td><td>{row.after}</td><td>{row.status}</td></tr>
          <tr><td colSpan={4}>变动依据　{row.basis}</td></tr>
        </tbody>)}
      </table>
    </section>,
  };
}

export function basisReading(research: string, tool: unknown, pointer: string, value: unknown) {
  if (tool === "exploration.pairing") {
    if (pointer === "/data/value/rows") {
      const table = pairingRows(value);
      if (table) return { title: "原样本中的配对", subtitle: "本次引用的记录", body: table };
      return pairingRoster(value);
    }
    if (/^\/data\/value\/rows\/\d+$/.test(pointer)) return pairingRoster([value]);
    if (pointer === "/data/value/items") return pairingChanges(value);
    if (pointer === "/data" || pointer === "/data/value") {
      const page = pointer === "/data" && record(value) ? value.value : value;
      if (!record(page)) return;
      if (page.view === "languages") return pairingRoster(page.rows, page);
      if (page.view === "quality") return pairingQuality(page);
      if (page.view === "changes" || page.view === "differences") return pairingChanges(page.items);
      return pairingComparison(page);
    }
    return;
  }
  if (!record(value)) return;
  if (tool === "workspace.read" && pointer === "/data") return questionReading(value.judgments, research);
  if (tool === "workspace.read" && pointer === "/data/value") return overview(value);
  if (tool === "exploration.sample" && pointer === "/data/value/formation") return formation(value);
  if (tool === "exploration.diagnose" && pointer === "/data") return diagnosis(value.value);
}
