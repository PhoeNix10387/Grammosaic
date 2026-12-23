import { useState } from "react";
import { codeApi } from "../../shared/api/code";

export function StopCalculation({ research, id, title, refresh }: {
  research: string; id: string; title?: string; refresh: () => void;
}) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  async function stop() {
    setPending(true);
    setError("");
    try {
      await codeApi.stop(research, id);
      refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "停止未确认");
    } finally {
      setPending(false);
    }
  }
  return <>
    <button type="button" className={title ? "text-button" : undefined}
      aria-label={title ? `停止计算《${title}》` : undefined}
      disabled={pending} onClick={() => void stop()}>
      {pending ? "正在确认停止" : title ? "停止这项计算" : "停止代码执行"}
    </button>
    {error && <span role="alert">{error}</span>}
  </>;
}
