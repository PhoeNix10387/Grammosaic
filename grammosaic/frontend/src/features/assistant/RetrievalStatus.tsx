import { useContext, useEffect, useState } from "react";
import { SessionPaused } from "../../shared/session";
import { request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";

type Status = components["schemas"]["RetrievalStatus"];

export function RetrievalStatus() {
  const paused = useContext(SessionPaused);
  const [status, setStatus] = useState<Status>();
  const [error, setError] = useState("");
  useEffect(() => {
    if (paused) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const value = await request<Status>("/retrieval/status", {
          signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        setStatus(value);
        setError("");
        if (value.state === "ready" || value.state === "failed") return;
      } catch {
        if (controller.signal.aborted) return;
        setError("暂时无法读取检索初始化进度");
      }
      timer = setTimeout(poll, 2000);
    }
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [paused]);
  if (!error && (!status || status.state === "ready")) return null;
  return (
    <div
      className="assistant-retrieval-status"
      data-error={!!error || status?.state === "failed" || undefined}
      role="status"
    >
      <span>
        {error ||
          (status?.state === "failed"
            ? `检索初始化失败：${status.error}`
            : status?.stage)}
      </span>
      {!error && status?.state === "loading" && (
        <small>{Math.floor(status.elapsed_seconds)} 秒</small>
      )}
    </div>
  );
}
