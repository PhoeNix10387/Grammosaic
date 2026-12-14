import { useEffect, useRef, useState } from "react";
import {
  memoryApi,
  pendingImpactText,
  reviewReasonText,
  type MemoryEntry,
} from "../../shared/api/memory";
import { MarkdownReading } from "../../shared/MarkdownReading";
import { ResearchRecordContent } from "../../shared/ResearchRecordContent";

import "./ResearchRecordDetail.css";

export function ResearchRecordDetail(props: {
  research: string;
  id: string;
  revision: unknown;
  onReadingChange?: (recordId: string) => void;
  renderOriginals?: (entry: MemoryEntry) => React.ReactNode;
}) {
  return (
    <RecordDetail key={JSON.stringify([props.research, props.id])} {...props} />
  );
}

function RecordDetail({
  research,
  id,
  revision,
  onReadingChange,
  renderOriginals,
}: {
  research: string;
  id: string;
  revision: unknown;
  onReadingChange?: (recordId: string) => void;
  renderOriginals?: (entry: MemoryEntry) => React.ReactNode;
}) {
  const [comparisonOriginal, setComparisonOriginal] = useState<MemoryEntry>();
  const [compareError, setCompareError] = useState("");
  const [compareRequested, setCompareRequested] = useState(false);
  const [compareRetry, setCompareRetry] = useState(0);
  const [entry, setEntry] = useState<MemoryEntry>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  const [readingId, setReadingId] = useState(id);
  const onReadingChangeRef = useRef(onReadingChange);
  onReadingChangeRef.current = onReadingChange;
  useEffect(() => {
    onReadingChangeRef.current?.(readingId);
  }, [readingId]);
  useEffect(() => {
    const controller = new AbortController();
    setBusy(true);
    setError("");
    memoryApi.record(research, readingId, controller.signal).then(
      (value) => {
        if (!controller.signal.aborted) {
          setEntry(value);
          setBusy(false);
        }
      },
      (reason: Error) => {
        if (!controller.signal.aborted) {
          setError(reason.message);
          setBusy(false);
        }
      },
    );
    return () => controller.abort();
  }, [research, readingId, revision, retry]);
  useEffect(() => {
    if (!compareRequested || !entry?.supersedes || entry.id !== readingId)
      return;
    const controller = new AbortController();
    setCompareError("");
    memoryApi.record(research, entry.supersedes, controller.signal).then(
      (value) => {
        if (!controller.signal.aborted) setComparisonOriginal(value);
      },
      (reason: Error) => {
        if (!controller.signal.aborted) setCompareError(reason.message);
      },
    );
    return () => controller.abort();
  }, [research, entry, readingId, compareRequested, compareRetry]);
  const comparedOriginal =
    comparisonOriginal &&
    entry &&
    (comparisonOriginal.id === entry.supersedes ||
      comparisonOriginal.superseded_by === entry.id)
      ? comparisonOriginal
      : undefined;
  const currentInterpretation =
    entry?.status === "active" && entry.action !== "retire";
  return (
    <div
      className="research-record-detail"
      aria-label="研究记录全文"
      aria-busy={busy}
    >
      {error && (
        <p role="alert">
          研究记录暂未更新：{error}{" "}
          <button onClick={() => setRetry((n) => n + 1)}>重试</button>
        </p>
      )}
      {(!entry || entry.id !== readingId) && busy && (
        <p role="status" data-reader-pending="">正在读取完整研究记录…</p>
      )}
      {entry && entry.id === readingId && (
        <>
          <header className="research-record-detail-toolbar">
            <p className="research-record-detail-status">
              {entry.origin?.actor === "user"
                ? "研究者记录"
                : entry.origin?.actor === "assistant"
                  ? "助手整理"
                  : "来源未记录"}
              {entry.question_uses?.length ? "　适用情况按问题列出"
                : entry.fact_checks?.length ? "　需复核"
                : entry.action === "retire"
                ? " · 已撤回"
                : entry.status === "superseded"
                  ? " · 已被修订"
                  : entry.status === "needs_review"
                    ? " · 待核实"
                    : " · 当前记录"}
            </p>
            <div className="research-record-detail-actions">
              {(readingId !== id || comparedOriginal || compareRequested) && (
                <button
                  onClick={() => {
                    setReadingId(id);
                    setComparisonOriginal(undefined);
                    setCompareRequested(false);
                    setCompareError("");
                  }}
                >
                  返回原记录
                </button>
              )}
              {entry.superseded_by && (
                <button
                  onClick={() => {
                    setComparisonOriginal(entry);
                    setCompareRequested(false);
                    setCompareError("");
                    setReadingId(entry.superseded_by!);
                  }}
                >
                  查看修正
                </button>
              )}
              {entry.supersedes && !comparedOriginal && (
                <button onClick={() => setCompareRequested(true)}>
                  对照原判断
                </button>
              )}
            </div>
          </header>
          {compareError && (
            <p role="alert">
              原判断暂未读取：{compareError}{" "}
              <button onClick={() => setCompareRetry((n) => n + 1)}>
                重试对照
              </button>
            </p>
          )}
          {compareRequested && !comparedOriginal && !compareError && (
            <p role="status" data-reader-pending="">正在读取原判断…</p>
          )}
          <div
            className={
              comparedOriginal
                ? "research-record-comparison"
                : "research-record-single"
            }
          >
            {comparedOriginal && (
              <section
                aria-label="修订前的判断"
                data-record-actor={comparedOriginal.origin?.actor}
                tabIndex={0}
                onFocus={() =>
                  onReadingChangeRef.current?.(comparedOriginal.id)
                }
                onPointerDown={() =>
                  onReadingChangeRef.current?.(comparedOriginal.id)
                }
              >
                <header className="research-record-version">
                  <h4>原判断</h4>
                </header>
                {comparedOriginal.title && (
                  <h4 className="research-record-title">
                    {comparedOriginal.title}
                  </h4>
                )}
                <ResearchRecordContent entry={comparedOriginal} />
                {renderOriginals?.(comparedOriginal)}
                {comparedOriginal.applicability_note ||
                comparedOriginal.review_reasons?.length ||
                comparedOriginal.qualification ||
                comparedOriginal.limitations?.length ? (
                  <details className="research-record-detail-notes">
                    <summary>原判断的适用条件与限制</summary>
                    {comparedOriginal.applicability_note && (
                      <MarkdownReading
                        text={comparedOriginal.applicability_note}
                      />
                    )}
                    {comparedOriginal.review_reasons?.map((reason) => (
                      <p key={reason}>{reviewReasonText(reason)}</p>
                    ))}
                    {comparedOriginal.qualification && (
                      <MarkdownReading
                        text={comparedOriginal.qualification}
                        formatNumbers={
                          comparedOriginal.origin?.actor === "assistant"
                        }
                      />
                    )}
                    {comparedOriginal.limitations?.map((text, index) => (
                      <MarkdownReading
                        key={index}
                        text={text}
                        formatNumbers={
                          comparedOriginal.origin?.actor === "assistant"
                        }
                      />
                    ))}
                  </details>
                ) : null}
              </section>
            )}
            <section
              aria-label={comparedOriginal ? "修订后的判断" : "完整判断"}
              data-record-actor={entry.origin?.actor}
              tabIndex={comparedOriginal ? 0 : undefined}
              onFocus={() => onReadingChangeRef.current?.(entry.id)}
              onPointerDown={() => onReadingChangeRef.current?.(entry.id)}
            >
              {comparedOriginal && (
                <header
                  className={
                    currentInterpretation
                      ? "research-record-version research-record-version-current"
                      : "research-record-version"
                  }
                >
                  <h4>
                    {currentInterpretation
                      ? "当前解释"
                      : "后续修订（非当前有效判断）"}
                  </h4>
                </header>
              )}
              {(comparedOriginal || readingId !== id) && entry.title && (
                <h4 className="research-record-title">{entry.title}</h4>
              )}
              <ResearchRecordContent entry={entry} />
              {renderOriginals?.(entry)}
              {!!entry.related_record_ids?.length && (
                <section
                  className="research-record-detail-references"
                  aria-label="相关依据记录"
                >
                  <h4>相关依据记录</h4>
                  {entry.related_record_ids.map((recordId, index) => (
                    <button
                      key={recordId}
                      onClick={() => {
                        setComparisonOriginal(undefined);
                        setCompareRequested(false);
                        setCompareError("");
                        setReadingId(recordId);
                      }}
                    >
                      读取相关记录 {index + 1}
                    </button>
                  ))}
                </section>
              )}
              {!!entry.challenges_record_ids?.length && (
                <section
                  className="research-record-detail-references"
                  aria-label="所质疑的判断"
                >
                  <h4>所质疑的判断</h4>
                  {entry.challenges_record_ids.map((recordId, index) => (
                    <button
                      key={recordId}
                      onClick={() => {
                        setComparisonOriginal(undefined);
                        setCompareRequested(false);
                        setCompareError("");
                        setReadingId(recordId);
                      }}
                    >
                      读取判断 {index + 1}
                    </button>
                  ))}
                </section>
              )}
              {entry.applicability === "other_scope" && (
                <p>原判断适用于其他范围。</p>
              )}
              {entry.applicability === "unknown" && <p>适用范围尚不能确认。</p>}
              {!entry.question_uses?.length && entry.status === "needs_review" && (
                <section aria-label="待核实原因">
                  {(entry.review_reasons?.length
                    ? [...new Set(entry.review_reasons.map(reviewReasonText))]
                    : ["原判断或所依赖的依据需要重新检查。"]
                  )
                    .filter(
                      (reason) =>
                        !entry.pending_impacts?.length ||
                        reason !== pendingImpactText,
                    )
                    .map((reason) => (
                      <p key={reason}>{reason}</p>
                    ))}
                </section>
              )}
              {entry.qualification && (
                <>
                  <h4>适用条件</h4>
                  <MarkdownReading
                    text={entry.qualification}
                    formatNumbers={entry.origin?.actor === "assistant"}
                  />
                </>
              )}
              {!!entry.limitations?.length && (
                <>
                  <h4>限制与未确定部分</h4>
                  {entry.limitations.map((text, index) => (
                    <MarkdownReading
                      key={index}
                      text={text}
                      formatNumbers={entry.origin?.actor === "assistant"}
                    />
                  ))}
                </>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
}
