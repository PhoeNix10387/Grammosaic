import { useContext, useEffect, useRef, useState } from "react";
import { SessionPaused } from "../../shared/session";
import { codeApi, type CodeArtifact, type CodeRunSummary } from "../../shared/api/code";

const idleInterval = 30_000;

/** One workspace reader; task feedback refreshes even an empty or completed list. */
export function useCodeRuns(
  research: string,
  taskVersion: string,
  visible = false,
  onSettled?: () => void,
  latestWorkbenchPoll?: () => { tag: string; checkedAt: number } | undefined,
) {
  const paused = useContext(SessionPaused);
  const pending = useRef(new Set<string>());
  const listing = useRef<AbortController | null>(null);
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
    listing.current = controller;
    let timer: ReturnType<typeof setTimeout> | undefined;
    function checkIdle(tag?: string) {
      // Every code run write advances the workbench tag. A matching check
      // extends the idle deadline only from the start of that check.
      const latest = latestWorkbenchPoll?.();
      const remaining = latest && latest.tag === tag
        ? latest.checkedAt + idleInterval - performance.now()
        : 0;
      if (remaining > 0) timer = setTimeout(() => checkIdle(tag), Math.ceil(remaining));
      else void refresh();
    }
    async function refresh() {
      const tag = latestWorkbenchPoll?.()?.tag;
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
        else if (visible) timer = setTimeout(() => checkIdle(tag), idleInterval);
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
  }, [research, taskVersion, retry, visible, onSettled, paused, latestWorkbenchPoll]);
  // The save receipt is already a committed artifact. Make it available to
  // every reader before navigation, even if a pre-save listing arrives late.
  const onArtifactSaved = (runId: string, artifact: CodeArtifact) => {
    listing.current?.abort();
    setRuns(current => current.map(run => {
      if (run.research_id !== research || run.id !== runId) return run;
      const artifacts = run.artifacts ?? [];
      if (artifacts.some(item => item.name === artifact.name)) return run;
      return { ...run, artifacts: [...artifacts, artifact] };
    }));
    setRetry(value => value + 1);
  };
  return {
    onArtifactSaved,
    runs: runs.filter((run) => run.research_id === research),
    error,
    busy,
    refresh: () => setRetry((value) => value + 1),
  };
}
