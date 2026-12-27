import { useState } from "react";
import { operationId, request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { databaseName, sourceNumber } from "../../shared/materials";
import { useObjectRead } from "../../shared/useObjectRead";
import type { FormationRecord } from "./CommonSampleFormation";
import { correspondence } from "./sampleReadings";
import { sampleReason } from "./sampleReasons";
import { fractionText } from "../code/contributionReading";
import "./pairing-review.css";

type Choice = components["schemas"]["PairingChoice"]["disposition"];
export type PairingReuse = { sample_ref: string; scenario_ref?: string };
type Scope = {
  columns: Record<string, { measurement_id: string; name: string }>;
  research: string;
  sample: string;
  scenario?: string;
  startWithPairing?: boolean;
  onReusePairing?: (ref: PairingReuse) => void;
};
type Trial = { pair: Pair; language: Language | null } | "exact";
type Try = { trial: (value: Trial) => void };
type Question = {
  id: string;
  text: string;
  version: number;
  previous_id: string | null;
  adopted_scenario?: string | null;
};
type Decision = {
  id: string;
  question_id: string;
  version: number;
  disposition: Choice;
  active: boolean;
  ended?: "replaced" | "withdrawn" | null;
  reason: string;
};
type Option = {
  scenario_ref: string;
  exact_only: boolean;
  baseline: number;
  scenario: number;
  changes: number;
  added: number;
  removed: number;
  baseline_languages: number;
  scenario_languages: number;
  reweighted: number;
  decisions: Decision[];
};
type Pair = {
  society_key: string;
  society_name: string | null;
  language_name: string | null;
  language_key: string | null;
  common_usable: boolean | null;
  fixed_match?: {
    qualification?: string | null;
    state?: string;
    basis?: string | null;
  } | null;
};
type Page = { offset: number; next_offset: number | null; total: number };
type Quality = Page & {
  matching: components["schemas"]["SampleMatchingBinding"];
  society_count: number;
  matched_societies: number;
  usable_societies: number;
  rows: Pair[];
};
type Difference = {
  before_values: Record<string, string | number>;
  after_values: Record<string, string | number>;
  society_region: string | null;
  language_region: string | null;
  society: string;
  before: string | null;
  after: string | null;
  basis: string;
  distance_km: number | null;
  society_year: number | null;
  before_included: boolean;
  after_included: boolean;
};
type Language = {
  name: string;
  object_id: string;
  glottocode: string | null;
  classification?: { level: string | null };
};
type Observation = FormationRecord & {
  column_id: string;
  measurement_id: string;
  object_key: string;
  status: string;
  source_citations?: string[];
  source_notes?: Record<string, string | null>;
};
type Measurements = {
  materials: Record<
    string,
    { object_keys: string[]; status: string; exclusions: string[] }
  >;
  observations: Observation[];
};
type Evidence = Page & {
  sample_member: Pair;
  chosen_language: Language | null;
  selected_language: Language | null;
  measurement_evidence: Measurements;
  candidates: {
    language: Language;
    fixed_adoption: boolean;
    geography: { distance_km: number | null };
    recorded_candidate?: {
      relationship: string;
      reason: string;
      eligible: boolean;
    } | null;
  }[];
  society: Language & {
    time?: { value?: number | null };
    source_id: string;
    language_level_glottocodes?: string[] | null;
  };
  society_record: {
    _source_row?: number;
    glottocode_comment?: string | null;
  };
};
const decisions: Record<Choice, string> = {
  compare: "仅作比较",
  adopt: "采用此方案",
  defer: "暂不决定",
  reject: "不采用此方案",
  withdraw: "撤回采用",
};
const limit = 8;

function usePage<T>(research: string, params: object | null) {
  const body = JSON.stringify(params);
  return useObjectRead(params ? research + body : null, (signal) =>
    request<T>(`/researches/${research}/samples/pairing/read`, {
      method: "POST",
      body,
      signal,
    }),
  );
}

function Pages({ page, change }: { page: Page; change: (n: number) => void }) {
  if (page.total <= limit) return null;
  return (
    <nav aria-label="翻看配对">
      <button
        disabled={!page.offset}
        onClick={() => change(Math.max(0, page.offset - limit))}
      >
        上一页
      </button>
      <span>
        {page.offset + 1}–{page.next_offset ?? page.total} / {page.total}
      </span>
      <button
        disabled={page.next_offset == null}
        onClick={() => change(page.next_offset ?? page.offset)}
      >
        下一页
      </button>
    </nav>
  );
}

function distance(km: number | null) {
  if (km == null) return "距离未知";
  return (
    (km < 1 && km > 0
      ? "不足 1"
      : km.toLocaleString("zh-CN", { maximumFractionDigits: 1 })) + " 公里"
  );
}

function Original({
  research,
  params,
  data,
}: {
  research: string;
  params?: object;
  data?: Evidence;
}) {
  const [open, setOpen] = useState(false);
  const read = usePage<unknown>(research, open && params ? params : null);
  const value = data ?? read.value;
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>核对原始字段</summary>
      <ReadFeedback label="原始字段" {...read} />
      {open && value != null && <pre>{JSON.stringify(value, null, 2)}</pre>}
    </details>
  );
}

const matchReasons: Record<string, string> = {
  outside_reused_pairing: "不在沿用的配对表中",
  excluded_non_exact: "仅保留同码配对，本项排除",
  withheld_assignment: "暂不配对",
  missing_glottocode: "缺少语言标识",
  unresolved_glottocode: "参照库未识别该标识",
  research_assignment: "研究另选",
  shared_language: "同一语言下不同方言",
  nested_dialect: "方言层级相连",
  coarse_group: "涉及上级分支",
  classification_unavailable: "分类关系未确定",
  selected_unique_eligible: "首选层级仅此一项",
  selected_nearest: "同层级中距离最近",
  selected_random_tie: "等距候选中抽取",
  not_selected_random_tie: "同距抽取未入选",
  lower_qualification: "有更优先的对应层级",
  farther: "同层级中距离较远",
  not_adopted: "未满足库内采用条件",
};

function explain(reason: string) {
  return matchReasons[reason] ?? sampleReason(reason, correspondence(reason));
}

function choiceLabel(pair: Pair) {
  const decision = pair.fixed_match;
  if (decision?.state && decision.state !== "matched")
    return explain(decision.state);
  return decision?.qualification ? explain(decision.qualification) : "";
}

function levelLabel(item: Language, includeCode = true) {
  const levels: Record<string, string> = {
    language: "语言",
    dialect: "方言",
    family: "语系或分支",
  };
  return [
    includeCode && item.glottocode,
    levels[item.classification?.level ?? ""],
  ]
    .filter(Boolean)
    .join(" · ");
}

function languageLabel(item: Language) {
  const level = levelLabel(
    item,
    !item.object_id.endsWith(":" + item.glottocode),
  );
  return [item.name, item.object_id, level].filter(Boolean).join(" · ");
}

function Selection({ data }: { data: Evidence }) {
  const {
    society,
    society_record: record,
    sample_member: pair,
    selected_language: initial,
  } = data;
  const key = pair.language_key;
  const chosen =
    data.chosen_language?.object_id === key
      ? data.chosen_language
      : data.candidates.find((c) => c.language.object_id === key)?.language;
  const higher = society.language_level_glottocodes?.filter(
    (k) => k !== society.glottocode,
  );
  return (
    <div className="pairing-selection">
      <p>
        <strong>
          {society.name}（{society.source_id}）
        </strong>
        {levelLabel(society)}
        {!!higher?.length && "，语言层级 " + higher.join("、")}
      </p>
      <small>
        D-PLACE 社会表
        {record._source_row != null && "第 " + record._source_row + " 行"}，
        参照年份 {society.time?.value ?? "未知"}。{record.glottocode_comment}
      </small>
      <p>
        <strong>本表对应</strong>
        {key
          ? chosen
            ? languageLabel(chosen)
            : key
          : choiceLabel(pair) || "未确定"}
        {key && choiceLabel(pair) && "（" + choiceLabel(pair) + "）"}
      </p>
      {pair.fixed_match?.basis &&
        pair.fixed_match.state !== "excluded_non_exact" && (
          <p>
            <strong>对应依据</strong>
            {pair.fixed_match.basis}
          </p>
        )}
      {initial && initial.object_id !== key && (
        <small>库内初选为 {languageLabel(initial)}，本表未采用该项。</small>
      )}
    </div>
  );
}

function MeasurementRows({
  measurements,
  columns,
}: {
  measurements: Measurements;
  columns: Scope["columns"];
}) {
  return (
    <dl className="pairing-measurements">
      {Object.entries(measurements.materials).map(([id, material]) => {
        const records = measurements.observations.filter(
          (r) => r.column_id === id && r.kind !== "gap",
        );
        const label = columns[id]?.measurement_id ?? records[0]?.measurement_id;
        const reasons = material.exclusions.length
          ? material.exclusions
          : [material.status];
        return (
          <div key={id}>
            <dt title={columns[id]?.name}>
              {label ? (sourceNumber(label) ?? label) : id}
            </dt>
            <dd>
              {material.object_keys.length > 0 && (
                <span>{material.object_keys.join("、")}</span>
              )}
              <strong>{reasons.map(explain).join("、")}</strong>
              {records.map((record, index) => (
                <details key={index}>
                  <summary>
                    {record.value ?? sampleReason(record.status)}
                    {record.location
                      ? " · 原表第 " + record.location.ordinal + " 行"
                      : " · 记录详情"}
                  </summary>
                  {records.length > 1 && <p>{record.object_key}</p>}
                  {record.observation_id && (
                    <p>观察编号 {record.observation_id}</p>
                  )}
                  {record.observation_time?.raw != null && (
                    <p>观察时期 {record.observation_time.raw}</p>
                  )}
                  {record.uploaded_file && (
                    <p>
                      {record.uploaded_file.file} {record.uploaded_file.sheet}{" "}
                      {record.uploaded_file.worksheet_row}
                    </p>
                  )}
                  {record.source && (
                    <p>
                      {databaseName(record.source.source)}{" "}
                      {record.source.version} {record.location?.table}{" "}
                      {record.location?.path?.join(" / ")}
                    </p>
                  )}
                  {!!record.source_citations?.length && (
                    <p>{record.source_citations.join("、")}</p>
                  )}
                  {Object.entries(record.source_notes ?? {}).map(
                    ([field, text]) => text && <p key={field}>{text}</p>,
                  )}
                </details>
              ))}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

function Candidates({
  research,
  sample,
  columns,
  pair,
  trial,
}: { pair: Pair } & Scope & Try) {
  const [offset, setOffset] = useState(0);
  const [expanded, setExpanded] = useState(false);
  const params = {
    view: "evidence",
    sample_ref: sample,
    society_key: pair.society_key,
    offset,
    limit,
  };
  const read = usePage<Evidence>(research, params);
  const data = read.value;
  return (
    <div className="correspondence-evidence">
      <ReadFeedback label="核对语言与社会" {...read} />
      {data && (
        <>
          <Selection data={data} />
          <MeasurementRows
            measurements={data.measurement_evidence}
            columns={columns}
          />
          {!data.total ? (
            <p>库内未列出候选。</p>
          ) : (
            <details
              className="pairing-candidates"
              open={expanded}
              onToggle={(e) => setExpanded(e.currentTarget.open)}
            >
              <summary>库内候选与取舍依据（{data.total} 项）</summary>
              <small>
                距离按两边来源记录的位置计算。缺少测量时保留原对应。
              </small>
              {data.candidates.map((c) => {
                const selected =
                  c.language.object_id === data.sample_member.language_key;
                const candidate = c.recorded_candidate;
                return (
                  <div key={c.language.object_id}>
                    <span>{languageLabel(c.language)}</span>
                    <small>
                      {[
                        selected && "本表使用",
                        c.fixed_adoption && "库内初选",
                        candidate && explain(candidate.relationship),
                        candidate && explain(candidate.reason),
                        distance(c.geography.distance_km),
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </small>
                    {!selected && (
                      <button
                        type="button"
                        onClick={() =>
                          trial({
                            pair: data.sample_member,
                            language: c.language,
                          })
                        }
                      >
                        试用这项对应
                      </button>
                    )}
                  </div>
                );
              })}
              <Pages page={data} change={setOffset} />
            </details>
          )}
          {data.sample_member.language_key && (
            <button
              type="button"
              onClick={() =>
                trial({ pair: data.sample_member, language: null })
              }
            >
              试算暂不配对
            </button>
          )}
          <Original research={research} data={data} />
        </>
      )}
    </div>
  );
}

function Fixed(scope: Scope & Try) {
  const [offset, setOffset] = useState(0);
  const [input, setInput] = useState("");
  const [filter, setFilter] = useState("");
  const [selected, setSelected] = useState("");
  const read = usePage<Quality>(scope.research, {
    view: "quality",
    sample_ref: scope.sample,
    limit,
    offset,
    search: filter || undefined,
  });
  const data = read.value;
  return (
    <>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setFilter(input.trim());
          setOffset(0);
        }}
      >
        <input
          aria-label="查找语言或社会"
          placeholder="语言或社会名称"
          value={input}
          onChange={(e) => setInput(e.target.value)}
        />
        <button>查找</button>
        {filter && (
          <button
            type="button"
            onClick={() => {
              setInput("");
              setFilter("");
              setOffset(0);
            }}
          >
            全部配对
          </button>
        )}
      </form>
      <ReadFeedback label="固定配对" {...read} />
      {data && (
        <>
          <div className="pairing-reference">
            <strong>
              参照库为 {databaseName(data.matching.language_source)}
            </strong>
            {data.matching.selection === "frozen" && (
              <span>沿用已保存的配对</span>
            )}
            {scope.onReusePairing && (
              <button
                type="button"
                onClick={() =>
                  scope.onReusePairing?.({ sample_ref: scope.sample })
                }
              >
                沿用这张配对表
              </button>
            )}
          </div>
          <p>
            共 {data.society_count} 个社会，其中 {data.matched_societies}{" "}
            个有对应语言，{data.usable_societies} 个具备所选材料。
          </p>
          {data.total === 0 && <p>这份底本中未找到匹配的名称。</p>}
          {data.rows.map((p) => (
            <div key={p.society_key}>
              <button
                className="correspondence-row"
                aria-expanded={selected === p.society_key}
                onClick={() =>
                  setSelected(selected === p.society_key ? "" : p.society_key)
                }
              >
                <strong>{p.society_name || p.society_key}</strong>
                <span>
                  {p.language_key
                    ? (p.language_name ?? p.language_key)
                    : "无对应语言"}
                </span>
                <span>{choiceLabel(p)}</span>
                <span>
                  {p.common_usable == null
                    ? "待核对"
                    : p.common_usable
                      ? "可用"
                      : "未纳入"}
                </span>
              </button>
              {selected === p.society_key && <Candidates {...scope} pair={p} />}
            </div>
          ))}
          <Pages page={data} change={setOffset} />
        </>
      )}
    </>
  );
}

type WeightRow = {
  language_name: string | null;
  society_name: string | null;
  language_key: string;
  society_key: string;
  before: number;
  after: number;
};
const fraction = (n: number) => fractionText(n) || String(n);

function Reweighted({
  research,
  option,
}: {
  research: string;
  option: Option;
}) {
  const [offset, setOffset] = useState(0);
  const [open, setOpen] = useState(false);
  const read = usePage<Page & { items: WeightRow[] }>(
    research,
    open
      ? {
          view: "reweighted",
          scenario_ref: option.scenario_ref,
          offset,
          limit,
        }
      : null,
  );
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>保留的配对中，有 {option.reweighted} 对分到的权重变了</summary>
      <p>每种语言共计 1 份，由仍与它配对的社会平分。</p>
      <ReadFeedback label="权重变化" {...read} />
      {read.value && (
        <>
          <table className="pairing-shares">
            <thead>
              <tr>
                <th>保留的语言</th>
                <th>社会</th>
                <th>原来</th>
                <th>试算</th>
              </tr>
            </thead>
            <tbody>
              {read.value.items.map((row) => (
                <tr key={row.society_key}>
                  <td>{row.language_name || row.language_key}</td>
                  <td>{row.society_name || row.society_key}</td>
                  <td>{fraction(row.before)}</td>
                  <td>{fraction(row.after)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <Pages page={read.value} change={setOffset} />
        </>
      )}
    </details>
  );
}

function Scenario({
  columns,
  research,
  sample,
  onReusePairing,
  option,
  questions,
  refresh,
}: Scope & {
  option: Option;
  questions: Question[];
  refresh: () => void;
}) {
  const [offset, setOffset] = useState(0);
  const [question, setQuestion] = useState(
    questions.length === 1 ? questions[0].id : "",
  );
  const [choice, setChoice] = useState<Choice | "">("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [choosing,setChoosing]=useState(false);
  const [open, setOpen] = useState(false);
  const read = usePage<Page & { items: Difference[] }>(
    research,
    open
      ? {
          view: "differences",
          scenario_ref: option.scenario_ref,
          limit,
          offset,
        }
      : null,
  );
  const data = read.value;
  const selected = questions.find((q) => q.id === question);
  const applied = option.decisions.find((event) =>
    event.active && event.question_id === selected?.id,
  );
  const actions: Choice[] = applied
    ? applied.version === selected?.version
      ? ["withdraw"]
      : ["adopt", "withdraw"]
    : ["compare", "adopt", "defer", "reject"];
  const decision =
    selected && choice && actions.includes(choice)
      ? {
          kind: "pairing",
          question_id: selected.id,
          expected_question_version: selected.version,
          previous_id: selected.previous_id,
          sample_ref: sample,
          scenario_ref: option.scenario_ref,
          disposition: choice,
        }
      : null;
  const reviewing = decision?.disposition === "adopt" || decision?.disposition === "withdraw";
  const preview = useObjectRead(
    reviewing
      ? JSON.stringify([research, decision])
      : null,
    (signal) =>
      request<{
        affected: { id: string; text: string }[];
        restored?: { id: string; text: string }[];
      }>(
        `/researches/${research}/samples/pairing/preview`,
        {
          method: "POST",
          signal,
          body: JSON.stringify(decision),
        },
      ),
  );
  const save = async () => {
    if (!decision || pending || !reason.trim() || (reviewing && !preview.value)) return;
    setPending(true);
    setError("");
    try {
      await request(`/researches/${research}/samples/pairing/decision`, {
        method: "POST",
        body: JSON.stringify({ operation_id: operationId(), decision, reason }),
      });
      setChoice("");
      setReason("");
      setChoosing(false);
      refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "保存失败，请重新核对。");
    } finally {
      setPending(false);
    }
  };
  return (
    <section className="correspondence-scenario">
      <h4>
        {option.exact_only
          ? "只保留语言标识相同的配对"
          : `改动 ${option.changes} 个社会的对应`}
      </h4>
      <p>
        {option.baseline === option.scenario
          ? `两份样本各有 ${option.baseline} 对可用配对。`
          : `可用配对从 ${option.baseline} 对变为 ${option.scenario} 对。`}
        {option.baseline_languages === option.scenario_languages
          ? `两边各有 ${option.baseline_languages} 种语言。`
          : `涉及的语言从 ${option.baseline_languages} 种变为 ${option.scenario_languages} 种。`}
        {option.removed > 0 && `原有配对退出 ${option.removed} 对。`}
        {option.added > 0 && `新增 ${option.added} 对。`}
      </p>
      {onReusePairing && (
        <button
          type="button"
          onClick={() => onReusePairing({sample_ref: sample, scenario_ref: option.scenario_ref})}
        >
          沿用这个配对方案
        </button>
      )}
      {option.reweighted > 0 && (
        <Reweighted research={research} option={option} />
      )}
      <details onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary>核查全部 {option.changes} 个社会的对应变化（含原本缺值的记录）</summary>
        <ReadFeedback label="配对差异" {...read} />
        {data && (
          <>
            {data.items.map((row, i) => (
              <div key={offset + i} className="correspondence-diff">
                <strong>社会　{row.society}</strong>
                <span>
                  语言　{row.before ?? "无对应"} → {row.after ?? "无对应"}
                </span>
                <span>
                  {row.before_included === row.after_included
                    ? row.after_included
                      ? "仍在样本中"
                      : "仍未纳入"
                    : row.before_included
                      ? "退出样本"
                      : "新增配对"}
                </span>
                <dl className="pairing-values">
                  {Object.entries(columns).map(([id, column]) => {
                    const prior = row.before_values[id],
                      next = row.after_values[id];
                    if (prior == null && next == null) return null;
                    return (
                      <div key={id}>
                        <dt title={column.name}>{column.measurement_id}</dt>
                        <dd>
                          {prior === next ? (
                            `${next}（不变）`
                          ) : (
                            <strong>
                              {prior ?? "未纳入"} → {next ?? "未纳入"}
                            </strong>
                          )}
                        </dd>
                      </div>
                    );
                  })}
                </dl>
                {!option.exact_only && <p>{row.basis}</p>}
                {row.society_region &&
                  row.language_region &&
                  row.society_region !== row.language_region && (
                    <p>
                      按社会地点属于 {row.society_region}，按语言地点属于{" "}
                      {row.language_region}。
                    </p>
                  )}
                {row.after && (
                  <small>
                    新对应相距 {distance(row.distance_km)}，社会参照年份{" "}
                    {row.society_year ?? "未知"}。
                  </small>
                )}
                <Original
                  research={research}
                  params={{
                    view: "changes",
                    scenario_ref: option.scenario_ref,
                    offset: offset + i,
                    limit: 1,
                  }}
                />
              </div>
            ))}
            <Pages page={data} change={setOffset} />
          </>
        )}
      </details>
      {option.decisions.map((d) => (
        <p key={d.id} className="correspondence-note">
          <strong>
            {d.active
              ? "当前采用"
              : d.ended === "replaced"
                ? "已被另一项决定替代"
                : d.ended === "withdrawn"
                  ? "已撤回"
                  : decisions[d.disposition]}
          </strong>
          　{questions.find((q) => q.id === d.question_id)?.text ?? "原问题"}
          （第 {d.version} 版）　{d.reason}
        </p>
      ))}
      {!questions.length ? (
        <p>可以直接试算。研究问题确定后，可在这里为它选定一份配对方案。</p>
      ) : (
        <details open={choosing} onToggle={e=>setChoosing(e.currentTarget.open)}>
          <summary>记录我对这份方案的判断</summary>
          <label>
            适用问题
            <select
              value={question}
              onChange={(e) => {
                setQuestion(e.target.value);
                setError("");
                setReason("");
                setChoice("");
              }}
            >
              <option value="">选择问题</option>
              {questions.map((q) => (
                <option key={q.id} value={q.id}>
                  {q.text}
                </option>
              ))}
            </select>
          </label>
          <div role="group" aria-label="如何使用这份方案">
            {actions.map((action) => (
              <button
                key={action}
                aria-pressed={choice === action}
                onClick={() => setChoice(action)}
              >
                {action === "adopt" && applied ? "在新问题版本中继续采用" : decisions[action]}
              </button>
            ))}
          </div>
          {reviewing && selected && (
            <div className="pairing-decision-preview">
              <p>
                {choice === "withdraw"
                  ? "撤回后，恢复这个问题原来的基础配对。"
                  : selected.adopted_scenario && !applied
                    ? "此方案将取代这个问题当前采用的配对。"
                    : "只在所选问题中采用这份配对。"}
                以往的计算和报告仍按原样本保留。
              </p>
              <ReadFeedback label="采用范围" {...preview} />
              {preview.value &&
                (preview.value.affected.length ? (
                  <details>
                    <summary>
                      {choice === "withdraw" ? "撤回" : "采用"}后有 {preview.value.affected.length} 项判断需要复核
                    </summary>
                    <ul>
                      {preview.value.affected.map((f) => (
                        <li key={f.id}>{f.text}</li>
                      ))}
                    </ul>
                  </details>
                ) : (
                  <p>这次更改没有引起新的复核。</p>
                ))}
              {preview.value?.restored?.length ? (
                <details>
                  <summary>{preview.value.restored.length} 项判断可以恢复使用</summary>
                  <ul>
                    {preview.value.restored.map((f) => (
                      <li key={f.id}>{f.text}</li>
                    ))}
                  </ul>
                </details>
              ) : null}
            </div>
          )}
          <label>
            判断理由
            <textarea
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          {error && <p role="alert">{error}</p>}
          <button
            disabled={
              !decision ||
              pending ||
              !reason.trim() ||
              (reviewing && !preview.value)
            }
            onClick={save}
          >
            保存配对判断
          </button>
        </details>
      )}
    </section>
  );
}

function Alternatives(scope: Scope & Try) {
  const [offset, setOffset] = useState(0);
  const read = usePage<Page & { questions: Question[]; items: Option[] }>(
    scope.research,
    {
      sample_ref: scope.sample,
      view: "alternatives",
      selected_scenario: scope.scenario,
      offset,
      limit,
    },
  );
  return (
    <>
      <ReadFeedback label="替代配对" {...read} />
      {read.value && (
        <>
          {scope.scenario && read.value.total === 0 && (
            <p>这份研究中找不到所引的配对方案。</p>
          )}
          {!scope.scenario && !read.value.items.some((o) => o.exact_only) && (
            <p>
              可对照更严格的配对条件。　
              <button onClick={() => scope.trial("exact")}>
                试算只保留语言标识相同的配对
              </button>
            </p>
          )}
          {read.value.items.map((o) => (
            <Scenario
              key={o.scenario_ref}
              option={o}
              questions={read.value!.questions}
              refresh={read.retry}
              {...scope}
            />
          ))}
          <Pages page={read.value} change={setOffset} />
        </>
      )}
    </>
  );
}

function TrialResult({
  scope,
  trial,
  back,
}: {
  scope: Scope;
  trial: Trial;
  back: () => void;
}) {
  const { research, sample } = scope;
  const body = JSON.stringify({
    sample_ref: sample,
    ...(trial === "exact"
      ? { exact_only: true }
      : {
          changes: [
            {
              society_key: trial.pair.society_key,
              language_key: trial.language?.object_id ?? null,
              basis: trial.language
                ? "核查候选对应对样本的影响。"
                : "核查暂不配对对样本的影响。",
            },
          ],
        }),
  });
  const read = useObjectRead(research + body, (signal) =>
    request<{ scenario_ref: string }>(
      `/researches/${research}/samples/pairing/compare`,
      { method: "POST", body, signal },
    ),
  );
  return (
    <div className="pairing-trial">
      <header>
        <strong>{read.value ? "试算结果" : "配对试算"}</strong>
        <button onClick={back}>{read.value ? "返回原样本" : "放弃试算"}</button>
      </header>
      <ReadFeedback label="样本与权重" {...read} />
      <p>这里只比较样本和权重。采用前不改变原判断，原图仍可回查。</p>
      {read.value && (
        <Alternatives
          {...scope}
          scenario={read.value.scenario_ref}
          trial={() => {}}
        />
      )}
    </div>
  );
}

export function PairingReview(scope: Scope) {
  return (
    <PairingSession
      key={JSON.stringify([scope.research, scope.sample, scope.scenario])}
      {...scope}
    />
  );
}

function PairingSession(scope: Scope) {
  const [trial, setTrial] = useState<Trial>();
  const [tab, setTab] = useState<"fixed" | "alternative" | null>(
    scope.scenario ? "alternative" : scope.startWithPairing ? "fixed" : null,
  );
  return (
    <div className="pairing-review">
      <div role="group" aria-label="核查语言和社会">
        <button
          aria-expanded={tab === "fixed"}
          onClick={() => {
            setTrial(undefined);
            setTab(tab === "fixed" ? null : "fixed");
          }}
        >
          {scope.scenario ? "核对原样本的语言和社会" : "核对语言和社会"}
        </button>
        <button
          aria-expanded={tab === "alternative"}
          onClick={() => {
            setTrial(undefined);
            setTab(tab === "alternative" ? null : "alternative");
          }}
        >
          查看改配与决定
        </button>
      </div>
      {trial && (
        <TrialResult
          scope={scope}
          trial={trial}
          back={() => setTrial(undefined)}
        />
      )}
      {tab === "fixed" && (
        <div hidden={!!trial}>
          <Fixed {...scope} trial={setTrial} />
        </div>
      )}
      {tab === "alternative" && !trial && (
        <Alternatives {...scope} trial={setTrial} />
      )}
    </div>
  );
}
