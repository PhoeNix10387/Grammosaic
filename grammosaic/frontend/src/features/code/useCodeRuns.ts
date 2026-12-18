import { useContext, useEffect, useRef, useState } from "react";
import { SessionPaused } from "../../shared/session";
import { codeApi, type CodeRunSummary } from "../../shared/api/code";

/** One workspace reader; task feedback refreshes even an empty or completed list. */
export function useCodeRuns(
  research: string,
  taskVersion: string,
  visible = false,
  onSettled?: () => void,
) {
  const paused = useContext(SessionPaused);
  const pending = useRef(new Set<string>());
  const [runs, setRuns] = useState<CodeRunSummary[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    pending.current.clear();
    setRuns([]);
    setError("");
  }, [research]);
  useEffect(() => {
    if (paused) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function refresh() {
      setBusy(true);
      try {
        const values = await codeApi.list(research, controller.signal);
        if (controller.signal.aborted) return;
        setRuns(values);
        setError("");
        // The code reader can see saved output before the next idle task poll.
        // Signal a transition once, even when several siblings finish together.
        const active = new Set(values
          .filter(run => run.status === "running" || run.status === "queued")
          .map(run => run.id));
        if (values.some(run => pending.current.has(run.id) && !active.has(run.id)))
          onSettled?.();
        pending.current = active;
        if (active.size)
          timer = setTimeout(() => void refresh(), 2500);
        else if (visible) timer = setTimeout(() => void refresh(), 30000);
      } catch (cause) {
        if (!controller.signal.aborted) {
          setError(cause instanceof Error ? cause.message : "代码执行读取失败");
          timer = setTimeout(() => void refresh(), 5000);
        }
      } finally {
        if (!controller.signal.aborted) setBusy(false);
      }
    }
    void refresh();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [research, taskVersion, retry, visible, onSettled, paused]);
  return {
    runs: runs.filter((run) => run.research_id === research),
    error,
    busy,
    refresh: () => setRetry((value) => value + 1),
  };
}
