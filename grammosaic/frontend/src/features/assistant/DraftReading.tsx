import { useState, type ReactNode } from "react";
import {
  researchReferenceKey,
  type ReadingCaption,
} from "../../shared/ResearchElement";
import type { ResearchObjectReference } from "../../shared/api/workspace";

/** The implicit reading belongs to the draft. Explicit citations stay independently editable. */
export type DraftReading = {
  parentTaskId: string | null;
  /** Local only. The task list was still loading when this draft started. */
  pendingParent?: boolean;
  /** An explicit null parent starts a separate discussion, even before typing. */
  explicitParent?: boolean;
  parentEventId?: number;
  viewing?: ResearchObjectReference;
  caption?: ReadingCaption;
  inquiry_id?: string;
  reading_cleared?: boolean;
};

/** Editing the subject or undoing a citation must not change the discussion. */
export function withDiscussion(subject: DraftReading, discussion: DraftReading): DraftReading {
  const { parentTaskId, pendingParent, explicitParent, parentEventId } = discussion;
  // Keep the graph position for "return to current". The send path only uses
  // its inquiry when the researcher has not explicitly chosen a discussion.
  return { ...subject, parentTaskId, pendingParent, explicitParent, parentEventId };
}

export function readingKey(reading: DraftReading & { new_discussion?: boolean }) {
  return JSON.stringify([
    reading.parentTaskId,
    ...(reading.parentEventId != null ? [reading.parentEventId] : []),
    reading.inquiry_id,
    reading.viewing && researchReferenceKey(reading.viewing),
    ...(reading.reading_cleared ? ["cleared"] : []),
    ...(reading.new_discussion ? ["new_discussion"] : []),
  ]);
}

function distinguishRows(
  value: ResearchObjectReference | undefined,
  other: ResearchObjectReference | undefined,
) {
  if (value?.kind !== "code" || !value.row_indices?.length) return "";
  const rows = value.row_indices;
  const compared = new Set(other?.kind === "code" ? other.row_indices : []);
  const unique = rows.find((row) => !compared.has(row));
  if (unique === undefined) return "";
  return rows.length > 3
    ? `包含原表第 ${unique + 1} 条`
    : `原表第 ${rows.map((row) => row + 1).join("、")} 条`;
}

export function changedScope(
  saved?: ResearchObjectReference,
  current?: ResearchObjectReference,
) {
  if (saved?.kind !== "code" || current?.kind !== "code") return;
  if (saved.run_id !== current.run_id) return "来自两次计算";
  if (saved.artifact_name !== current.artifact_name) return "来自不同的原件";
  if (saved.selection_ids?.length || current.selection_ids?.length)
    return "图中选区不同";
  if (saved.row_indices?.length || current.row_indices?.length)
    return "原表记录不同";
}

export function DraftReadingNotice({
  saved,
  current,
  inquiryTitle,
  label,
  inspect,
  detach,
  change,
  cancel,
}: {
  saved: DraftReading;
  current: DraftReading;
  inquiryTitle?: (id: string) => string | undefined;
  label: (value: ResearchObjectReference) => string;
  inspect: (reference: ResearchObjectReference, label: string) => ReactNode;
  detach: () => void;
  change: () => void;
  cancel: () => void;
}) {
  const [comparing, setComparing] = useState(false);
  function description(reading: DraftReading) {
    return reading.viewing
      ? reading.caption?.label || label(reading.viewing)
      : reading.inquiry_id
        ? inquiryTitle?.(reading.inquiry_id) || "研究图中的问题"
        : "未指定阅读对象";
  }
  const original = description(saved);
  const next = description(current);
  const sameTitle = original === next;
  const distinction = sameTitle && changedScope(saved.viewing, current.viewing);
  function scope(reading: DraftReading, text: string) {
    return reading.viewing ? inspect(reading.viewing, text) : <span>{text}</span>;
  }
  return (
    <div
      className="assistant-draft-reading"
      onKeyDown={(event) => {
        if (!comparing || event.key !== "Escape" || !event.currentTarget.contains(event.target as Node)) return;
        event.preventDefault();
        event.stopPropagation();
        setComparing(false);
        cancel();
      }}
    >
      <div>
        <strong>草稿所指</strong>
        {comparing
          ? scope(saved, original)
          : <span title={original}>{distinction || original}</span>}
        {!comparing && (
          <button
            type="button"
            className="text-button"
            onClick={() => setComparing(true)}
          >
            更换
          </button>
        )}
      </div>
      {comparing && (
        <>
          {sameTitle && distinguishRows(saved.viewing, current.viewing)}
          <div>
            <strong>当前查看</strong>
            {scope(current, next)}
          </div>
          {sameTitle &&
            (distinguishRows(current.viewing, saved.viewing) ||
              (!distinction && "名称相同，所指的对象或范围不同。"))}
          <div className="draft-reading-actions">
            {saved.viewing && (
              <button className="text-button" type="button" onClick={detach}>解除引用</button>
            )}
            <button
              type="button"
              className="text-button"
              onClick={() => {
                setComparing(false);
                cancel();
              }}
            >
              保留原处
            </button>
            <button type="button" onClick={change}>
              改用当前
            </button>
          </div>
        </>
      )}
    </div>
  );
}
