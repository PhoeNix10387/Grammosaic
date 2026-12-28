import { useState } from "react";
import { Icon } from "../../shared/Icon";
import { Modal } from "../../shared/Modal";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { requestResearchAttachment } from "../../shared/ResearchElement";
import { OriginalValue, type LoadOriginal } from "../evidence/OriginalValue";
import type { SampleSource } from "../samples/sampleRecords";
import type { CodeTablePage, NativeView } from "../../shared/api/code";

// For presentation only. Never use headings to decide which records qualify, link
// two files, identify a language, or supply the operands of a rate.
export function readingColumns(columns: string[], rows: string[][], subset?: number[], chart?: NativeView["chart"],
  profile?: Pick<CodeTablePage, "varying_columns" | "nonempty_columns">) {
  if (columns.length <= 3) return;
  const indices = columns.map((_, i) => i);
  const named = (pattern: RegExp) => indices.filter(i => pattern.test(columns[i].trim()));
  const label = named(/^(?:name|language(?:_name)?|label|名称|语言(?:名称)?|社会名称)$/i);
  const note = named(/(?:reason|note|comment|说明|原因|备注|意见)$/i);
  const identifier = new Set(named(/(?:^|_)(?:keys?|ids?|codes?|glottocode|index)$|(?:编号|行号|标识|代号|编码)$/i));
  const interval = chart?.kind === "point_interval";
  const preferred = chart ? [chart.x, chart.group, chart.y,
    ...(interval ? [chart.lower, chart.upper, chart.measure?.fit_count_column, chart.measure?.average_count_column] : []),
    ...(chart.numerator_columns ?? []), ...(chart.denominator_columns ?? [])] : [];
  const key = preferred.flatMap(c => c ? [columns.indexOf(c)] : []).filter(i => i >= 0);
  const fields = indices.filter(i => !identifier.has(i) && !note.includes(i) && !label.includes(i));
  // A constant stratum is already identified by the mark. Prefer an observed
  // contrast to repeating that same stratum in every displayed row.
  const variable: number[] = [];
  if (!key.length && subset?.length) for (const i of fields) {
    if (profile ? profile.varying_columns?.includes(i)
      : subset.some(r => rows[r]?.[i] !== rows[subset[0]]?.[i])) variable.push(i);
    if (variable.length === 2) break;
  }
  // Notes can belong to different measurements on the same row. Only spend
  // a preview column on a note that has text in this slice of the table.
  const notes = !key.length && subset?.length
    ? note.filter(i => profile ? profile.nonempty_columns?.includes(i)
      : subset.some(r => rows[r]?.[i]?.trim()))
    : note;
  const order = key.length ? [...key, ...label, ...fields, ...note]
    : [...label.slice(0, 1), ...(variable.length ? variable.slice(0, 1) : fields.slice(0, 1)), ...notes, ...variable, ...fields];
  const declared = new Set(key).size;
  return [...new Set([...order, ...indices])].slice(0, interval ? declared : Math.max(3, declared));
}

// Keep verbatim field names in the full table and the original record.
const summaryHeadings = new Map([
  ["language","语言"], ["family_label","语系"], ["family_root","谱系根节点"],
  ["glottocode","Glottocode"], ["society_area","社会所在区域"], ["macroarea","大区"],
  ["language_name", "语言名称"], ["society_name", "社会名称"], ["societies", "社会"],
  ["distinct_languages", "不同语言数"], ["language_id", "语言标识"],
  ["outcome_label", "结果类别"], ["group_label", "分组名称"],
  ["unit_key", "统计单位"], ["baseline_value", "原值"], ["alternative_value", "对照值"],
  ["baseline_weight", "原权重"], ["alternative_weight", "对照权重"],
  ["baseline_group", "原分组"], ["alternative_group", "对照分组"],
  ["baseline_observation", "原观测"], ["alternative_observation", "对照观测"],
]);

export function summaryHeading(name: string, columns?: string[]) {
  if (name === "family" && columns?.some(key => ["language_key", "glottocode", "family_root"].includes(key)))
    return "语系";
  return summaryHeadings.get(name) ?? name.replaceAll("_", " ");
}

export function OriginalRow({ source, index, row, columns, loaders }: {
  source: SampleSource; index: number; row: string[]; columns: string[];
  loaders?: Map<number, LoadOriginal>;
}) {
  const [open, setOpen] = useState(false);
  const title = `查看第 ${index + 1} 条原行`;
  return <>
    <button type="button" className="record-inspect" aria-label={title} title={title}
      onClick={() => setOpen(true)}><Icon name="chevron-right" size={15}/></button>
    {open && <ModalAssistantContext.Provider value={null}>
      <Modal className="record-original" title={`${source.name}　原行 ${index + 1}`} close={() => setOpen(false)}>
        <div className="record-fields"><dl>{columns.map((column, i) => <div key={i}>
          <dt>{column}</dt>
          <dd>{row[i]
            ? <OriginalValue value={row[i]} load={loaders?.get(i)} column={column || `第 ${i + 1} 列`} row={`数据第 ${index + 1} 行`} />
            : <span className="empty-field">{row[i] == null ? "未提供" : "空白"}</span>}</dd>
        </div>)}</dl>
        <button type="button" className="text-button" onClick={() => {
          requestResearchAttachment(source.researchId, {
            kind: "code", run_id: source.runId, artifact_name: source.name, row_indices: [index],
          });
          setOpen(false);
        }}><Icon name="link" size={15} /> 引用这一行</button>
        </div>
      </Modal>
    </ModalAssistantContext.Provider>}
  </>;
}
