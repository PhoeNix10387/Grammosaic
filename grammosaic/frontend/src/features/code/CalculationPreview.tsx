import type { CodeRunSummary } from "../../shared/api/code";
import "./calculation-preview.css";

/** A live observation can change between polls. It has no saved artifact identity. */
export function CalculationPreview({ run }: { run: CodeRunSummary }) {
  const preview = run.progress?.preview;
  if (run.status !== "running" || run.progress?.phase !== "running" || !preview) return null;
  return (
    <details className="calculation-preview">
      <summary>查看中间结果</summary>
      <small>{preview.name}　程序还在运行，最终结果可能变化。</small>
      <pre>{preview.text}</pre>
    </details>
  );
}
