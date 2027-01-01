import { locatedSampleTitle } from "../samples/sampleReadings";
import { useEditionChanges } from "../knowledge/editions";
import { useRef, useState } from "react";
import { operationId, request } from "../../shared/api/client";
import { judgmentScope } from "../../shared/judgmentScope";
import type { components } from "../../shared/api/generated";
import { MarkdownReading } from "../../shared/MarkdownReading";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { describe, TraceButton, type Location } from "../evidence/EvidenceReader";
import { codePart } from "../evidence/codeLocator";
import { findingLabel } from "./inquiryLayout";
import "./judgments.css";

type S = components["schemas"];
type Reading = S["JudgmentReading"];
type Answer = S["QuestionAnswer"];
type Change = S["QuestionChange"];
const modes = { current: "当前判断", changes: "前后变化", history: "历史记录" };
const verbs = {
  apply: "用于这个问题",
  adopt: "采用条件",
  correct_fact: "事实纠正",
  pairing: "配对决定",
  knowledge: "用途与版本",
  challenge: "提出异议",
  retain: "保留判断",
  narrow: "限定适用范围",
  revise: "修订解释",
  coexist: "并列解释",
  withdraw: "撤回判断",
};
type Action = "retain" | "challenge" | "withdraw";

function Evidence({ research, targets }: { research: string; targets?: Location[] }) {
  if (!targets?.length) return null;
  return (
    <div className="judgment-links">
      {targets.map((item, index) => {
        const name = item.row_indices?.length === 1 && item.kind === "code"
          ? "原表" + codePart(item)
          : item.row_indices?.length
            ? "原表选区（" + item.row_indices.length + " 行）"
            : item.selection_ids?.length
              ? codePart(item)
              : item.kind === "common_sample"
                ? "查看" + locatedSampleTitle(item.id, item.sample_reading, "样本")
                : item.artifact_name?.endsWith(".view.json")
                  ? "图表依据"
                  : describe(item) || "查看依据";
        return (
          <TraceButton
            key={JSON.stringify(item)}
            research={research}
            target={item}
            label={targets.length > 1 ? index + 1 + "　" + name : name}
          />
        );
      })}
    </div>
  );
}

const roleNames = { support: "支持", limit: "限制", challenge: "质疑" };

function proposer(origin: S["ChoiceOrigin"], instruction?: string | null) {
  return instruction ? "助手按研究者指示记录" : origin.actor === "user" ? "研究者" : "助手";
}

function EvidenceRoles({ research, items, historical = false, expanded = false }: {
  research: string;
  items?: (S["EvidenceRole"] | S["EvidencePosition"])[];
  historical?: boolean;
  expanded?: boolean;
}) {
  if (!items?.length) return null;
  const labels = new Set(items.map(item => roleNames[item.role]));
  return (
    <details className="judgment-roles" open={expanded}>
      <summary>{historical ? "当时的依据" : "本题的依据"}　{[...labels].join("、")}</summary>
      {items.map((item, i) => (
        <div key={i} data-role={item.role}>
          <div className="judgment-when">
            <strong>{roleNames[item.role]}</strong>
            {"origin" in item && <>
              {proposer(item.origin, item.instruction)}
              {item.origin.message_event_id && (
                <TraceButton research={research}
                  target={{ kind: "message", id: String(item.origin.message_event_id) }}
                  label="研究原话" />
              )}
            </>}
            <Evidence research={research} targets={[item.source]} />
          </div>
          <p>{item.reason}</p>
          {item.scope && <p className="judgment-limit">适用范围　{item.scope}</p>}
          {item.impact && <p className="judgment-limit">影响的推断　{item.impact}</p>}
          {item.distinguish_by && <p className="judgment-limit">如何区分　{item.distinguish_by}</p>}
          {"instruction" in item && item.instruction &&
            <p className="judgment-limit">研究者原话　{item.instruction}</p>}
        </div>
      ))}
    </details>
  );
}

function Review({
  research,
  answer,
  refresh,
}: {
  research: string;
  answer: Answer;
  refresh: () => void;
}) {
  const [action, choose] = useState<Action>();
  const [reason, setReason] = useState("");
  const [resolved, setResolved] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [posting, setPosting] = useState(false);
  const submission = useRef<{ body: string; id: string } | undefined>(undefined);
  const checks = answer.causes ?? [];
  const needsChoice = action === "retain" && checks.length > 0;
  function select(value?: Action) {
    choose(value);
    setError("");
    setResolved([]);
    setReason("");
  }
  async function confirm() {
    if (posting || !action || !reason.trim() || (needsChoice && !resolved.length)) return;
    const command = {
      decision: {
        kind: action,
        question_id: answer.question_id,
        record_id: answer.record_id,
        previous_id: answer.decision_id,
        addressed: resolved,
      },
      reason: reason.trim(),
    };
    const body = JSON.stringify(command);
    if (submission.current?.body !== body) submission.current = { body, id: operationId() };
    setPosting(true);
    setError("");
    try {
      await request("/researches/" + research + "/judgments", {
        method: "POST",
        body: JSON.stringify({
          operation_id: submission.current.id,
          ...command,
        }),
      });
      refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setPosting(false);
    }
  }
  return (
    <details className="judgment-review">
      <summary>复核这条判断</summary>
      <div role="group" aria-label="只改变这个问题下的判断">
        {(["retain", "challenge", "withdraw"] as const).map((kind) => (
          <button
            key={kind}
            type="button"
            disabled={posting}
            aria-pressed={kind === action}
            onClick={() => select(kind)}
          >
            {verbs[kind]}
          </button>
        ))}
      </div>
      {action && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void confirm();
          }}
        >
          <p>
            {action === "withdraw"
              ? "这条判断将留在本问题的历史记录中。其他问题的引用不变。"
              : action === "challenge"
                ? "这条判断会在本问题下标为待复核。"
                : "保留这条判断在本问题下的解释。"}
          </p>
          {needsChoice && (
            <fieldset>
              <legend>本次已核对的变化</legend>
              {checks.map((cause) => (
                <label key={cause.id}>
                  <input
                    type="checkbox"
                    disabled={posting}
                    checked={resolved.includes(cause.id)}
                    onChange={(e) =>
                      setResolved(
                        e.currentTarget.checked
                          ? [...resolved, cause.id]
                          : resolved.filter((id) => id !== cause.id),
                      )
                    }
                  />
                  {cause.reason}
                </label>
              ))}
            </fieldset>
          )}
          <textarea
            aria-label="复核理由"
            rows={2}
            placeholder="说明理由"
            value={reason}
            disabled={posting}
            onChange={(e) => setReason(e.currentTarget.value)}
          />
          {error && <p role="alert">{error}</p>}
          <button
            type="submit"
            disabled={posting || !reason.trim() || (needsChoice && !resolved.length)}
          >
            {posting ? "正在保存" : "确认" + verbs[action]}
          </button>
          <button type="button" disabled={posting} onClick={() => select()}>
            取消
          </button>
        </form>
      )}
    </details>
  );
}

function Statement({ answer, historical = false }: { answer: Answer; historical?: boolean }) {
  const notes = [
    // Historical comparisons already show the restriction at the event
    // that introduced it. A later limit does not belong to an earlier use.
    !historical && answer.scope_limit,
    answer.evidence_scope,
    answer.qualification,
    ...(answer.limitations ?? []),
  ].filter((n): n is string => !!n && n !== answer.statement);
  return (
    <>
      {answer.judgment_kind === "hypothesis" && (
        <span className="judgment-hypothesis">待检验的解释</span>
      )}
      <div className="judgment-text">
        <MarkdownReading text={answer.statement} />
      </div>
      {[...new Set(notes)].map((n) => (
        <div key={n} className="judgment-limit">
          <MarkdownReading text={n} />
        </div>
      ))}
    </>
  );
}

function Current({
  selected,
  research,
  answer,
  refresh,
}: {
  selected: boolean;
  research: string;
  answer: Answer;
  refresh: () => void;
}) {
  const pending = answer.status === "pending";
  const scope = judgmentScope(answer);
  // Compare the complete saved locator, including the exact rows, marks and version.
  const explained = new Set(answer.evidence_roles?.map(item => JSON.stringify(item.source)));
  const otherEvidence = answer.evidence?.filter(item => !explained.has(JSON.stringify(item)));
  return (
    <article className="judgment-statement" data-status={answer.status} data-finding={answer.record_id}>
      <div className="judgment-heading">
        <strong>{answer.title === answer.statement ? "这项判断" : answer.title}</strong>
        <span>
          {findingLabel({...answer, origin: answer.finding_origin}, {
            status: pending ? "pending" : "current",
            decision: answer.decision, researcher_confirmed: answer.researcher_confirmed,
          })}
          {scope && <>　<span>{scope}</span></>}
        </span>
      </div>
      {answer.causes?.map((cause) => (
        <div key={cause.id} className="judgment-cause">
          {cause.reason}
          {cause.source && cause.kind !== "condition" && !explained.has(JSON.stringify(cause.source)) && (
            <TraceButton research={research} target={cause.source} label="查看变动依据" />
          )}
        </div>
      ))}
      <Statement answer={answer} />
      {!pending &&
        answer.decision === "apply" &&
        answer.reason &&
        answer.reason !== answer.statement && (
          <p className="judgment-limit">用于本题的理由　{answer.reason}</p>
        )}
      {answer.decision === "retain" && answer.reason !== answer.scope_limit && (
        <p className="judgment-limit">保留理由　{answer.reason}</p>
      )}
      <EvidenceRoles research={research} items={answer.evidence_roles} expanded={selected} />
      {!!answer.record_objections?.length && (
        <details className="judgment-roles">
          <summary>原判断中的未决异议（{answer.record_objections.length}）</summary>
          {answer.record_objections.map(item => (
            <div key={item.record_id} data-role="challenge">
              <div className="judgment-when">
                {item.origin && proposer(item.origin)}
                {!item.challenges_record_ids.includes(answer.record_id) && "针对早期版本"}
                <TraceButton research={research}
                  target={{ kind: "record", id: item.record_id }} label="查看异议原文" />
              </div>
              <p>{item.summary}</p>
            </div>
          ))}
        </details>
      )}
      <footer>
        <Evidence targets={otherEvidence} research={research} />
        <Review key={answer.decision_id} research={research} answer={answer} refresh={refresh} />
      </footer>
    </article>
  );
}

function Side({
  research,
  target,
  reading,
  title,
}: {
  research: string;
  target: Location;
  reading: Reading;
  title: string;
}) {
  const claim = target.kind === "record" && reading.answers.find((a) => a.record_id === target.id);
  return (
    <section>
      <span>{title}</span>
      {claim ? (
        <>
          <Statement answer={claim} historical />
          <Evidence targets={claim.evidence} research={research} />
        </>
      ) : (
        <Evidence targets={[target]} research={research} />
      )}
    </section>
  );
}

function History({
  research,
  reading,
  comparison,
}: {
  research: string;
  reading: Reading;
  comparison: boolean;
}) {
  const changes = reading.changes ?? [];
  const byId = new Map(changes.map((e) => [e.id, e]));
  const details = (change: Change) => {
    const d = change.decision;
    const origin = change.origin;
    const record = "record_id" in d && reading.answers.find((a) => a.record_id === d.record_id);
    const trigger =
      "addressed" in d ? d.addressed?.map((id) => byId.get(id)).filter(Boolean) : undefined;
    const prior = change.adoption_id && byId.get(change.adoption_id)?.decision;
    const replacement =
      "resulting_record_id" in d &&
      reading.answers.find((a) => a.record_id === d.resulting_record_id);
    return (
      <>
        <div className="judgment-when">
          <strong>{d.kind === "pairing" ? ({adopt:"采用配对方案",reject:"不采用配对方案",defer:"暂不决定配对",compare:"仅作配对比较",withdraw:"撤回采用的配对方案"})[d.disposition] : verbs[d.kind]}</strong>
          {proposer(origin, change.instruction)}
          <time dateTime={change.created_at}>
            {new Date(change.created_at).toLocaleString("zh-CN", {
              month: "numeric",
              day: "numeric",
              hour: "2-digit",
              minute: "2-digit",
              hour12: false,
            })}
          </time>
          {origin.message_event_id && (
            <TraceButton
              research={research}
              target={{ kind: "message", id: String(origin.message_event_id) }}
              label="研究原话"
            />
          )}
        </div>
        {d.kind === "adopt" && (
          <p>
            {prior && prior.kind === "adopt" ? prior.condition + " → " : ""}
            {d.condition}
          </p>
        )}
        {d.kind === "knowledge" && <p>{d.purpose}　{d.edition_id
          ? <TraceButton research={research} target={{kind:"knowledge",id:d.edition_id}} label="查看采用的版本" /> : "已撤回该用途"}</p>}
        {!comparison && record && (
          <p>
            {record.title}
            {replacement && " → " + replacement.title}
          </p>
        )}
        <p className="judgment-reason">{change.reason}</p>
        {change.instruction && <p className="judgment-limit">研究者原话　{change.instruction}</p>}
        {"evidence_roles" in d &&
          <EvidenceRoles research={research} items={d.evidence_roles} historical />}
        {comparison &&
          trigger?.map(
            (e) =>
              e && (
                <p key={e.id} className="judgment-limit">
                  {e.reason}
                </p>
              ),
          )}
        {change.reviewed?.map((cause) => (
          <p key={cause.id} className="judgment-limit">
            {cause.reason}
            {cause.source && (
              <TraceButton research={research} target={cause.source} label="复核依据" />
            )}
          </p>
        ))}
      </>
    );
  };
  if (!comparison)
    return (
      <ol className="judgment-timeline">
        {[...changes].reverse().map((change) => (
          <li key={change.id}>
            {details(change)}
            {"record_id" in change.decision && (
              <TraceButton
                research={research}
                target={{ kind: "record", id: change.decision.record_id }}
                label="查看当时的判断"
              />
            )}
            {change.decision.kind === "adopt" && (
              <Evidence research={research} targets={[change.decision.basis]} />
            )}
            {change.decision.kind === "correct_fact" && (
              <Evidence research={research} targets={[change.decision.source]} />
            )}
          </li>
        ))}
      </ol>
    );
  // A condition already explained by its reassessment is context for
  // that change. Chronological history retains the individual decisions.
  const addressed = new Set(
    changes.flatMap((c) => ("addressed" in c.decision ? (c.decision.addressed ?? []) : [])),
  );
  const indirect = reading.answers.filter(
    (a) => a.status === "pending" && a.causes?.some((c) => !byId.has(c.id)),
  );
  return (
    <div className="judgment-revisions">
      {indirect.map((a) => (
        <article key={a.record_id}>
          <div className="judgment-when">
            <strong>需复核</strong>
            {a.title}
          </div>
          {a.causes
            ?.filter((c) => !byId.has(c.id))
            .map((c) => (
              <div className="judgment-cause" key={c.id}>
                {c.reason}
                {c.source && (
                  <TraceButton research={research} target={c.source} label="查看变动依据" />
                )}
              </div>
            ))}
          <Statement answer={a} />
          <EvidenceRoles research={research} items={a.evidence_roles} />
          <Evidence research={research} targets={a.evidence} />
        </article>
      ))}
      {[...(reading.transitions ?? [])].reverse().map(({ before, after, change_id }) => {
        const event = byId.get(change_id);
        if (
          !event ||
          event.decision.kind === "apply" ||
          (event.decision.kind === "adopt" && addressed.has(change_id))
        )
          return null;
        const same = before && after && JSON.stringify(before) === JSON.stringify(after);
        const kind = event.decision.kind;
        return (
          <article key={change_id}>
            {details(event)}
            <div className="judgment-pair">
              {before && (
                <Side
                  title={
                    same
                      ? "涉及的判断"
                      : kind === "coexist"
                        ? "原解释仍保留"
                        : kind === "withdraw"
                          ? "已撤回"
                          : "此前"
                  }
                  target={before}
                  reading={reading}
                  research={research}
                />
              )}
              {after && !same && (
                <Side
                  title={
                    kind === "coexist" ? "另一个解释" : kind === "adopt" ? "采用的依据" : "修订后"
                  }
                  target={after}
                  reading={reading}
                  research={research}
                />
              )}
            </div>
          </article>
        );
      })}
    </div>
  );
}

export function QuestionJudgments({
  initialMode,
  onMode,
  question,
  record,
  research,
  version,
  onSaved,
}: {
  initialMode?: keyof typeof modes;
  onMode?: (mode: keyof typeof modes) => void;
  question: string;
  record?: string;
  research: string;
  version?: string;
  onSaved?: () => void;
}) {
  const [mode, setMode] = useState<keyof typeof modes>(initialMode ?? "current");
  const url =
    "/researches/" +
    research +
    "/inquiry/" +
    encodeURIComponent(question) +
    "/judgments?mode=" +
    mode;
  const revision=useEditionChanges();
  const read = useObjectRead(url, (signal) => request<Reading>(url, { signal }), version+"-"+revision);
  const view = read.value;
  const condition = view?.adoption?.decision;
  const selected = record && view?.answers.find(a => a.record_id === record && a.question_id === question);
  const others = view?.answers.filter(a => a !== selected) ?? [];
  const pending = others.filter(a => a.status === "pending").length;
  const statement = (answer: Answer) => (
    <Current
      key={answer.record_id}
      selected={answer === selected}
      research={research}
      answer={answer}
      refresh={onSaved ?? read.retry}
    />
  );
  return (
    <section className="judgment-panel" aria-label="本问题的判断">
      <div className="judgment-tools">
        <nav aria-label="查看判断与变化">
          {(Object.keys(modes) as (keyof typeof modes)[])
            .filter((key) => key !== "changes" || view?.has_judgment_changes !== false)
            .map((key) => (
              <button
                type="button"
                key={key}
                aria-pressed={key === mode}
                onClick={() => {
                  setMode(key);
                  onMode?.(key);
                }}
              >
                {modes[key]}
              </button>
            ))}
        </nav>
        {condition?.kind === "adopt" && (
          <span title={view?.adoption?.reason}>当前范围　{condition.condition}</span>
        )}
      </div>
      {!view && <ReadFeedback label="判断" {...read} />}
      {view && mode==="current" && view.knowledge?.map(({id,decision:d})=>d.kind==="knowledge"&&d.edition_id?
        <TraceButton key={id} research={research} target={{kind:"knowledge",id:d.edition_id}} label={"采用版本　"+d.purpose}/>:null)}
      {view && mode === "current" && (record ? (
        <>
          {selected ? statement(selected) : (
            <p role="status">当前判断中找不到所选记录。可在历史记录中核对它的变化。</p>
          )}
          {others.length > 0 && (
            <details className="judgment-other" data-finding="other-judgments">
              <summary>
                {selected ? "同一问题的其他判断" : "查看当前判断"}（{others.length} 条）
                {pending > 0 && <span>{pending} 条需复核</span>}
              </summary>
              {others.map(statement)}
            </details>
          )}
        </>
      ) : view.answers.length ? view.answers.map(statement) : (
        <p>这个问题目前没有采用的判断。可在历史记录中查看之前的取舍。</p>
      ))}
      {view && mode !== "current" && (
        <History research={research} reading={view} comparison={mode === "changes"} />
      )}
    </section>
  );
}
