import type { MemoryEntry } from "./api/memory";
import { judgmentUseLabel } from "./judgmentScope";
import { MarkdownReading } from "./MarkdownReading";

const outcomes = {
  retain: "核对后保留原判断",
  revise: "核对后修订判断",
  withdraw: "核对后撤回判断",
  coexist: "不同条件下的判断并存",
  pending: "仍待进一步核对",
};

export function JudgmentReviewContent({
  review,
}: {
  review: MemoryEntry["judgment_review"];
}) {
  if (!review) return null;
  return (
    <section aria-label="判断检查处置">
      <h4>{outcomes[review.outcome]}</h4>
      <MarkdownReading text={review.reason} />
    </section>
  );
}

type Review = Pick<
  MemoryEntry,
  | "id"
  | "question_uses"
  | "fact_checks"
  | "pending_impacts"
  | "judgment_checks"
  | "judgment_review"
  | "review_reasons"
>;
type OpenRecord = (id: string) => void;

function Reasons({
  items,
  onRecord,
}: {
  items: { reason: string; record?: string }[];
  onRecord?: OpenRecord;
}) {
  const grouped = new Map<string, Set<string>>();
  for (const { reason, record } of items) {
    const text = reason.trim();
    if (!text) continue;
    const records = grouped.get(text) ?? new Set<string>();
    if (record) records.add(record);
    grouped.set(text, records);
  }
  return [...grouped].map(([reason, records]) => (
    <div key={reason}>
      <MarkdownReading text={reason} />
      {onRecord &&
        [...records].map((id, index) => (
          <button
            key={id}
            type="button"
            className="text-button"
            onClick={() => onRecord(id)}
          >
            阅读检查依据{records.size > 1 ? ` ${index + 1}` : ""}
          </button>
        ))}
    </div>
  ));
}

function causeReason(cause: NonNullable<MemoryEntry["fact_checks"]>[number]) {
  return {
    reason: cause.reason,
    record: cause.source?.kind === "record" ? cause.source.id : undefined,
  };
}

export function JudgmentReading({
  entry,
  onRecord,
  showHistory = true,
}: {
  entry: Review;
  onRecord?: OpenRecord;
  showHistory?: boolean;
}) {
  const uses = entry.question_uses ?? [];
  const checks = (entry.judgment_checks ?? []).filter(
    (check) => !entry.judgment_review || check.record_id !== entry.id,
  );
  const completed = checks.filter(
    (check) => check.judgment_review.outcome !== "pending",
  );
  const pending = uses.length
    ? []
    : [
        ...(entry.review_reasons ?? []).map((reason) => ({ reason })),
        ...(entry.fact_checks ?? []).map(causeReason),
        ...(entry.pending_impacts ?? []).map((impact) => ({
          reason: impact.reason,
          record: impact.trigger_record_id,
        })),
        ...checks
          .filter((check) => check.judgment_review.outcome === "pending")
          .map((check) => ({
            reason: check.judgment_review.reason,
            record: check.record_id,
          })),
      ];
  return (
    <>
      {!!uses.length && (
        <section className="judgment-uses" aria-label="各问题下的适用情况">
          <h4>对应问题</h4>
          {uses.map((use) => (
            <div key={use.question_id} data-status={use.status}>
              <p className="judgment-use-heading">
                <strong>{use.question}</strong>　
                <span>{judgmentUseLabel(use)}</span>
              </p>
              {use.scope_limit &&
                (use.status === "pending" ||
                  use.scope_limit !== use.reason) && (
                  <p>适用范围　{use.scope_limit}</p>
                )}
              {use.status === "pending" ? (
                <Reasons
                  items={(use.causes ?? []).map(causeReason)}
                  onRecord={onRecord}
                />
              ) : (
                <p>{use.reason}</p>
              )}
            </div>
          ))}
        </section>
      )}
      {!!pending.length && (
        <section className="judgment-reasons" aria-label="待核实原因">
          <Reasons items={pending} onRecord={onRecord} />
        </section>
      )}
      {showHistory && !!completed.length && (
        <details>
          <summary>查看判断的核对理由</summary>
          {completed.map(({ record_id, judgment_review }) => (
            <div key={record_id}>
              <JudgmentReviewContent review={judgment_review} />
              {onRecord && (
                <button
                  type="button"
                  className="text-button"
                  onClick={() => onRecord(record_id)}
                >
                  阅读检查依据
                </button>
              )}
            </div>
          ))}
        </details>
      )}
    </>
  );
}
