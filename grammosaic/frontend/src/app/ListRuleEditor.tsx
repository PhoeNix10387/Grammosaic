import { useLayoutEffect, useState } from "react";
import { ReadFeedback } from "../shared/ReadFeedback";
import {
  memberLists,
  type ListRule,
  type RuleFields,
} from "../shared/api/memberLists";
import { useObjectRead } from "../shared/useObjectRead";
import { sourceNumber, materialLimits } from "../shared/materials";
import { conditionNames } from "../features/samples/sampleReasons";
import { loadTables, type SavedSample } from "./tableInputs";

type Axis = NonNullable<ListRule["audit"]["by"]>[number];
const names: Partial<Record<Axis, string>> = {
  wals_family: "WALS 语系",
  wals_genus: "WALS 语属名",
  wals_parent_id: "WALS 上级节点编号",
  wals_macroarea: "WALS 大区",
  family_root: "Glottolog 语系",
  language_area: "语言所在地区",
  society_area: "社会所在地区",
  dplace_xd_id: "D-PLACE 跨调查对照编号",
  dplace_focal_year: "D-PLACE 社会参照年",
};
export function ruleLabel(rule: ListRule, columns: RuleFields["columns"] = []) {
  const {
    base,
    codes,
    by,
    group,
    complement,
    pattern,
    lineage,
    base_codes,
    contrast,
  } = rule.audit;
  const codesFor = (choice: NonNullable<typeof codes>[number]) => {
    const column = columns.find((c) => c.id === choice.column_id);
    return choice.codes
      .map((code) => {
        const label = column?.levels[code];
        return label && label !== code ? `${label}（${code}）` : code;
      })
      .join(" 或 ");
  };
  return [
    {
      joint: "各项均可用",
      corresponding: "条目已对应",
      candidates: "全体候选",
    }[base],
    ...[...(base_codes ?? []), ...(codes ?? [])].map(codesFor),
    ...(group?.map(
      (s, i) =>
        (names[by?.[i] ?? "language_key"] ?? "分组") + " " + (s ?? "未归类"),
    ) ?? []),
    pattern && "指定缺失组合",
    lineage && "指定谱系",
    contrast && "选定对照组",
    rule.audit.condition_state && conditionNames[rule.audit.condition_state],
    complement && "取其余记录",
  ]
    .filter(Boolean)
    .join("，");
}

export function frameLabel(s: SavedSample) {
  const cols = s.columns.map((c) => sourceNumber(c.measurement_id) || c.name);
  const limits = s.columns
    .flatMap((c) => (c.material ? [materialLimits(c.material)] : []))
    .filter(Boolean);
  return [
    cols.join(" × "),
    ...new Set(limits),
    s.member_list_title,
    s.matching?.society_collection_id,
    "共同可用 " + s.count + " 条",
  ]
    .filter(Boolean)
    .join("，");
}

export function ListRuleEditor({
  research,
  initial,
  onChange,
  rule,
}: {
  research: string;
  initial?: string | null;
  onChange: (rule?: ListRule) => void;
  rule?: ListRule;
}) {
  const tables = useObjectRead(research, (signal) =>
    loadTables(research, signal),
  );
  const [chosen, setChosen] = useState(initial ?? "");
  const options = (tables.value?.samples ?? []).filter(
    (s) => !s.counterfactual && !s.member_list_ref,
  );
  const frame = options.find((s) => s.sample_ref === chosen);
  const fields = useObjectRead(frame?.sample_ref ?? null, (signal) =>
    memberLists(research).fields(chosen, signal),
  );
  const [axis, setAxis] = useState<Axis | "">("");
  const [group, setGroup] = useState("");
  const [values, setValues] = useState<Record<string, string[]>>({});
  const [base, setBase] = useState<ListRule["audit"]["base"]>("joint");
  const columns =
    fields.value?.columns.filter((c) => Object.keys(c.levels).length) ?? [];
  const axes = Object.keys(fields.value?.groups ?? {});
  // Saving still requires explicit confirmation. Only a successfully read
  // table can supply the displayed starting range, even without filters.
  useLayoutEffect(() => {
    const codes = Object.entries(values)
      .filter(([, v]) => v.length > 0)
      .map(([column_id, codes]) => ({ column_id, codes }));
    if (
      !fields.value ||
      (axis && !group) ||
      (!axis && !codes.length && base === "candidates")
    ) {
      onChange(undefined);
    } else {
      onChange({
        sample_ref: chosen,
        audit: {
          base,
          complement: false,
          codes,
          ...(axis ? { by: [axis], group: [group] } : {}),
        },
      });
    }
  }, [chosen, fields.value, axis, group, values, base, onChange]);
  return (
    <section className="member-rule" aria-label="可重筛的条件">
      <ReadFeedback label="样本表" {...tables} />
      {tables.value && !options.length && (
        <p>尚无独立样本表。可先保存固定名单，或打开相关测量一起探索。</p>
      )}
      {options.length > 0 && (
        <label>
          用哪张表核对
          <select
            value={frame ? chosen : ""}
            onChange={(e) => {
              setChosen(e.target.value);
              setValues({});
              setAxis("");
              setGroup("");
              setBase("joint");
            }}
          >
            <option value="">请选择包含筛选变量的样本表</option>
            {options.map((sample, i) => (
              <option key={sample.sample_ref} value={sample.sample_ref}>
                {i + 1}　{frameLabel(sample)}
              </option>
            ))}
          </select>
        </label>
      )}
      <ReadFeedback label="可用条件" {...fields} />
      {fields.value && (
        <>
          <label>
            起始范围
            <select
              value={base}
              onChange={(e) => setBase(e.target.value as typeof base)}
            >
              <option value="joint">各项都可用的记录</option>
              <option value="corresponding">已有对应的记录</option>
              {(columns.length > 0 || axes.length > 0) && (
                <option value="candidates">全体候选，保留缺测</option>
              )}
            </select>
          </label>
          {columns.map((col) => (
            <fieldset key={col.id}>
              <legend>{col.title}</legend>
              {Object.entries(col.levels).map(([code, label]) => (
                <label key={code}>
                  <input
                    type="checkbox"
                    checked={values[col.id]?.includes(code) ?? false}
                    onChange={(e) => {
                      const codes = new Set(values[col.id]);
                      if (e.target.checked) codes.add(code);
                      else codes.delete(code);
                      setValues({ ...values, [col.id]: [...codes] });
                    }}
                  />
                  {label}
                  {label !== code && <small>{code}</small>}
                </label>
              ))}
            </fieldset>
          ))}
          {columns.length > 0 && (
            <p>同一列内任一项符合即可，跨列须同时符合。留空的列不限类别。</p>
          )}
          {axes.length > 0 && (
            <div className="member-rule-group">
              <label>
                限定语系或地区
                <select
                  value={axis}
                  onChange={(e) => {
                    setAxis(e.target.value as Axis | "");
                    setGroup("");
                  }}
                >
                  <option value="">不限</option>
                  {axes.map((k) => (
                    <option key={k} value={k}>
                      {names[k as Axis] ?? k}
                    </option>
                  ))}
                </select>
              </label>
              {axis && (
                <label>
                  组别
                  <select
                    value={group}
                    onChange={(e) => setGroup(e.target.value)}
                  >
                    <option value="">选择组别</option>
                    {fields.value.groups[axis]?.map((k) => (
                      <option key={k} value={k}>
                        {k}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>
          )}
          {base === "candidates" && !axis && !rule && (
            <p>请至少选择一个类别或组别来筛选候选记录。</p>
          )}
          {rule && <p>{ruleLabel(rule, fields.value.columns)}</p>}
        </>
      )}
    </section>
  );
}
