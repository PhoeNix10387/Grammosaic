import { useState } from "react";
import { operationId, request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { correspondence } from "./sampleReadings";
import { fractionText } from "../code/contributionReading";
import "./pairing-review.css";

type Choice = components["schemas"]["PairingChoice"]["disposition"];
type Scope = {
  columns: Record<string, { measurement_id: string; name: string }>;
  research: string;
  sample: string;
  scenario?: string;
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
  fixed_match?: { qualification?: string };
};
type Page = { offset: number; next_offset: number | null; total: number };
type Quality = Page & {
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
type Language = { name: string; object_id: string; glottocode: string | null };
type Evidence = Page & {
  candidates: {
    language: Language;
    fixed_adoption: boolean;
    geography: { distance_km: number | null };
    recorded_candidate?: { relationship: string };
  }[];
  society: { time?: { value?: number } };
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

function Original({ research, params }: { research: string; params: object }) {
  const [open, setOpen] = useState(false);
  const read = usePage<unknown>(research, open ? params : null);
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>核对原始字段</summary>
      <ReadFeedback label="原始字段" {...read} />
      {read.value != null && <pre>{JSON.stringify(read.value, null, 2)}</pre>}
    </details>
  );
}

function Candidates({
  research,
  sample,
  pair,
  trial,
}: { pair: Pair } & Scope & Try) {
  const [offset, setOffset] = useState(0);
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
          <p>
            社会资料的参照年份为 {data.society.time?.value ?? "未知"}
            。距离按两个来源记录的位置计算。
          </p>
          {!data.total && <p>底本未列出其他候选。</p>}
          {data.candidates.map((c) => (
            <p key={c.language.object_id}>
              <strong>{c.language.name}</strong>　
              {c.fixed_adoption ? "底本所用" : "候选"}　
              {c.recorded_candidate?.relationship &&
                correspondence(c.recorded_candidate.relationship)}
              　{distance(c.geography.distance_km)}
              {!c.fixed_adoption && (
                <button
                  type="button"
                  onClick={() => trial({ pair, language: c.language })}
                >
                  试用这项对应
                </button>
              )}
            </p>
          ))}
          <Pages page={data} change={setOffset} />
          {pair.language_key && (
            <button
              type="button"
              onClick={() => trial({ pair, language: null })}
            >
              试算暂不配对
            </button>
          )}
          <Original research={research} params={params} />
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
                <span>{p.language_name ?? p.language_key ?? "无对应语言"}</span>
                <span>
                  {p.fixed_match?.qualification &&
                    correspondence(p.fixed_match.qualification)}
                </span>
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
    scope.scenario ? "alternative" : null,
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
          核对语言和社会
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
