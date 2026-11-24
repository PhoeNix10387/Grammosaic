import { pendingImpactText, type MemoryEntry } from "./api/memory";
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

export function JudgmentReading({
  checks,
  impacts,
  onRecord,
}: {
  checks?: {
    record_id: string;
    judgment_review: NonNullable<MemoryEntry["judgment_review"]>;
  }[];
  impacts?: MemoryEntry["pending_impacts"];
  onRecord?: (id: string) => void;
}) {
  if (!checks?.length && !impacts?.length) return null;
  return (
    <>
      {!!impacts?.length && <p>{pendingImpactText}</p>}
      {!!checks?.length && (
        <details>
          <summary>查看判断的核对理由</summary>
          {checks.map(({ record_id, judgment_review }) => (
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
