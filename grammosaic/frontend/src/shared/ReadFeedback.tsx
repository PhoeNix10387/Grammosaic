import { useId } from "react";

/** Feedback for manual retries of existing read-only requests. */
export function ReadFeedback({
  label,
  error,
  pending,
  retry,
}: {
  label: string;
  error?: string;
  pending: boolean;
  retry?: () => void;
}) {
  const id = useId();
  return (
    <div className="read-feedback" aria-busy={pending}>
      {pending && !(error && retry) && <p role="status">正在读取{label}…</p>}
      {error && (
        <p id={id} role="alert">
          {label}读取失败：{error}
        </p>
      )}
      {error && retry && (
        <button
          type="button"
          aria-describedby={id}
          aria-disabled={pending}
          onClick={() => {
            if (!pending) retry();
          }}
        >
          {pending ? "正在重试…" : "重试读取"}
        </button>
      )}
    </div>
  );
}
