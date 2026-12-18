import type { MemoryEntry } from "./api/memory";
import { JudgmentReading, JudgmentReviewContent } from "./JudgmentReading";
import { MarkdownReading } from "./MarkdownReading";

export const judgmentLabels = {
  hypothesis: "待检验解释",
  observation: "资料／计算发现",
  interpretation: "研究解释",
};

const concernStatus = {
  open: "待处理",
  addressed: "已处理",
  unavailable: "暂无法解决",
  not_applicable: "已不适用",
};
const closureOutcome = {
  supported: "当前证据支持",
  evidence_limited: "证据有限",
  incomplete: "尚未完成",
};

export function ResearchConcernContent({
  concern,
  mode = "full",
  reconsiderWhen,
}: {
  concern: MemoryEntry["concern"];
  mode?: "full" | "summary";
  reconsiderWhen?: string | null;
}) {
  if (!concern && !reconsiderWhen) return null;
  if (
    mode === "summary" &&
    concern &&
    ["addressed", "not_applicable"].includes(concern.status)
  ) {
    return null;
  }
  const details = (
    <>
      {concern && (
        <>
          <p>
            <strong>为何影响研究</strong>
          </p>
          <MarkdownReading text={concern.why_it_matters} />
          <p>
            <strong>下一步或处理理由</strong>
          </p>
          <MarkdownReading text={concern.next_step_or_reason} />
          {concern.expected_answer_change &&
            concern.expected_answer_change !== concern.next_step_or_reason && (
              <>
                <p>
                  <strong>不同结果将怎样改变回答</strong>
                </p>
                <MarkdownReading text={concern.expected_answer_change} />
              </>
            )}
        </>
      )}
      {reconsiderWhen && (
        <section aria-label="何时重新评估">
          <h4>何时重新评估</h4>
          <MarkdownReading text={reconsiderWhen} />
        </section>
      )}
    </>
  );
  return (
    <section aria-label="研究疑点">
      {concern && (
        <>
          <h4>研究疑点 · {concernStatus[concern.status]}</h4>
          <MarkdownReading text={concern.question} />
          {mode === "full" && (
            <p>
              <strong>对结论的影响</strong>
            </p>
          )}
          <MarkdownReading text={concern.conclusion_impact} />
        </>
      )}
      {mode === "full" ? details : !concern && reconsiderWhen ? (
        <MarkdownReading text={reconsiderWhen} />
      ) : null}
    </section>
  );
}

export function ResearchRecordContent({ entry }: { entry: MemoryEntry }) {
  const { concern, closure_review: closure } = entry;
  const formatNumbers = entry.origin?.actor === "assistant";
  const historical =
    entry.status === "needs_review" ||
    entry.status === "superseded" ||
    entry.action === "retire";
  const narrative = entry.content || entry.summary || entry.text;
  const scientificTexts = [
    entry.research_question,
    concern?.expected_answer_change,
    concern?.question,
    concern?.why_it_matters,
    concern?.conclusion_impact,
    concern?.next_step_or_reason,
    closure?.answer,
    closure?.stop_reason,
    ...(closure?.remaining_uncertainties ?? []),
  ].filter((value): value is string => !!value);
  const uncertainties = [
    ...new Set(closure?.remaining_uncertainties ?? []),
  ].filter((value) => !entry.limitations?.includes(value));
  return (
    <>
      {entry.judgment_kind && <p>{judgmentLabels[entry.judgment_kind]}</p>}
      {entry.research_question && (
        <section aria-label="所回答的研究问题">
          <h4>研究问题</h4>
          <MarkdownReading text={entry.research_question} />
        </section>
      )}
      {!scientificTexts.some((value) => value.trim() === narrative.trim()) && (
        <MarkdownReading text={narrative} formatNumbers={formatNumbers} />
      )}
      {!!entry.question_uses?.length && <section aria-label="各问题下的适用情况">
        <h4>各问题下的适用情况</h4>
        {entry.question_uses.map(use=><div key={use.question_id}>
          <p><strong>{use.question}</strong>　{use.status==="history"?"仅作历史记录":use.status==="pending"?"需复核":"仍可沿用"}</p>
{use.scope_limit && use.scope_limit!==use.reason && <p>适用范围　{use.scope_limit}</p>}
          {use.causes?.map(c=><p key={c.id}>{c.reason}</p>)}
          {use.status!=="pending" && <p>{use.reason}</p>}
        </div>)}
      </section>}
      {!entry.question_uses?.length && entry.fact_checks?.map(c=><p key={c.id}>依据已纠正，需复核。{c.reason}</p>)}
      <JudgmentReviewContent review={entry.judgment_review} />
      <JudgmentReading
        checks={entry.judgment_checks?.filter(
          (check) => check.record_id !== entry.id,
        )}
        impacts={entry.question_uses?.length ? undefined : entry.pending_impacts}
      />
      <ResearchConcernContent concern={concern} />
      {closure && (
        <section aria-label="本轮研究结论">
          <h4>
            {historical ? "保存时的研究结论" : "本轮研究结论"} ·{" "}
            {historical && closure.outcome === "supported"
              ? "该轮证据支持"
              : closureOutcome[closure.outcome]}
          </h4>
          {entry.status === "needs_review" && (
            <p role="status">该结论待重新评估；以下为保存时的判断。</p>
          )}
          <MarkdownReading text={closure.answer} formatNumbers />
          <p>
            <strong>本轮停止原因</strong>
          </p>
          <MarkdownReading text={closure.stop_reason} formatNumbers />
          {!!uncertainties.length && (
            <>
              <p>
                <strong>仍未确定</strong>
              </p>
              {uncertainties.map((value) => (
                <MarkdownReading key={value} text={value} formatNumbers />
              ))}
            </>
          )}
        </section>
      )}
      {entry.reconsider_when && (
        <section aria-label="何时重新评估">
          <h4>何时重新评估</h4>
          <MarkdownReading
            text={entry.reconsider_when}
            formatNumbers={formatNumbers}
          />
        </section>
      )}
    </>
  );
}
