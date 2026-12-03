import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, operationId } from "../../shared/api/client";
import {
  relationshipApi,
  type RelationshipJob,
  type RelationshipPlan,
} from "../../shared/api/relationships";

export const relationshipActive = (job: RelationshipJob) =>
  job.status === "queued" || job.status === "running";

export const predictiveActive = (job: RelationshipJob) =>
  job.kind === "run" &&
  job.status === "succeeded" &&
  (job.predictive?.prior === "running" ||
    job.predictive?.posterior === "running");
const jobActive = (job: RelationshipJob) =>
  relationshipActive(job) || predictiveActive(job);

export function readSignal(controller: AbortController) {
  return AbortSignal.any([controller.signal, AbortSignal.timeout(30000)]);
}

/** Local relationship reads: abort on identity changes and reject late replies. */
export function useRelationshipRead<T>(
  identity: string | null,
  read: (signal: AbortSignal) => Promise<T>,
  refreshKey?: string,
  { enabled = true, reuseCompleted = false }: { enabled?: boolean; reuseCompleted?: boolean } = {},
) {
  const reader = useRef(read);
  reader.current = read;
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<{
    identity: string | null;
    value?: T;
    pending: boolean;
    error?: string;
    collections?: ApiError["collections"];
  }>({ identity: null, pending: false });
  const inFlight = useRef(false);
  const lastSuccess = useRef<{ identity: string; refreshKey?: string; attempt: number } | undefined>(undefined);
  useEffect(() => {
    if (identity === null || !enabled) return;
    const last = lastSuccess.current;
    if (reuseCompleted && last?.identity === identity && last.refreshKey === refreshKey && last.attempt === attempt) return;
    lastSuccess.current = undefined;
    const controller = new AbortController();
    inFlight.current = true;
    setState((previous) => ({
      identity,
      pending: true,
      value: previous.identity === identity ? previous.value : undefined,
    }));
    void reader
      .current(readSignal(controller))
      .then(
        (value) => {
          if (!controller.signal.aborted) {
            lastSuccess.current = { identity, refreshKey, attempt };
            setState({ identity, value, pending: false });
          }
        },
        (error: Error) => {
          if (!controller.signal.aborted)
            setState({
              identity,
              error:
                error instanceof ApiError && error.code === "request_timeout"
                  ? "读取超时，请重新读取已保存资料。"
                  : error.message,
              collections:
                error instanceof ApiError &&
                error.code === "society_collection_required"
                  ? error.collections
                  : undefined,
              pending: false,
            });
        },
      )
      .finally(() => {
        if (!controller.signal.aborted) inFlight.current = false;
      });
    return () => {
      controller.abort();
      inFlight.current = false;
    };
  }, [identity, attempt, refreshKey, enabled, reuseCompleted]);
  const visible: typeof state =
    state.identity === identity ? state : { identity, pending: !!identity && enabled };
  return {
    ...visible,
    retry: () => {
      if (inFlight.current) return;
      inFlight.current = true;
      setAttempt((value) => value + 1);
    },
  };
}

/** Remains mounted with the workbench so leaving the result does not lose jobs. */
export function useRelationships(
  research: string,
  enabled: boolean,
  refreshKey?: string,
  pollIdle = true,
) {
  const currentResearch = useRef(research);
  currentResearch.current = research;
  const [plans, setPlans] = useState<RelationshipPlan[]>([]);
  const [jobs, setJobs] = useState<RelationshipJob[]>([]);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);
  const activeJobs = useRef(false);
  const controller = useRef<AbortController | null>(null);
  const serial = useRef(0);
  const refreshing = useRef<Promise<void> | null>(null);
  const refresh = useCallback(
    (force = false) => {
      if (currentResearch.current !== research) return Promise.resolve();
      if (refreshing.current && !force) return refreshing.current;
      const generation = ++serial.current;
      const abort = new AbortController();
      controller.current?.abort();
      controller.current = abort;
      let promise: Promise<void>;
      promise = (async () => {
        try {
          const values = await relationshipApi.plans(
            research,
            readSignal(abort),
          );
          const lists = await Promise.all(
            values.map((plan) =>
              relationshipApi.jobs(research, plan.id, readSignal(abort)),
            ),
          );
          if (
            abort.signal.aborted ||
            generation !== serial.current ||
            currentResearch.current !== research
          )
            return;
          setPlans(values);
          setJobs(lists.flat());
          activeJobs.current = lists.flat().some(jobActive);
          setLoaded(true);
          setError("");
        } catch (e) {
          if (
            abort.signal.aborted ||
            generation !== serial.current ||
            currentResearch.current !== research
          )
            return;
          setError((e as Error).message);
          throw e;
        } finally {
          if (generation === serial.current) refreshing.current = null;
        }
      })();
      refreshing.current = promise;
      return promise;
    },
    [research],
  );
  useEffect(() => {
    setPlans([]);
    setJobs([]);
    setLoaded(false);
    setError("");
    activeJobs.current = false;
    return () => {
      serial.current++;
      controller.current?.abort();
      refreshing.current = null;
    };
  }, [enabled, refresh]);
  useEffect(() => {
    if (enabled) void refresh().catch(() => {});
  }, [enabled, refresh, refreshKey, pollIdle]);
  useEffect(() => {
    if (!enabled || (!error && (!loaded || (!activeJobs.current && !pollIdle)))) return;
    let stopped = false;
    const poll = async () => {
      try {
        await refresh();
      } catch {
        if (!stopped) timer = setTimeout(poll, 5000);
      }
    };
    let timer = setTimeout(poll, error ? 5000 : activeJobs.current ? 2000 : 30000);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [enabled, refresh, pollIdle, jobs, loaded, error]);
  const stopAll = async () => {
    const values = await relationshipApi.plans(research);
    for (const plan of values) {
      const current = await relationshipApi.jobs(research, plan.id);
      for (const job of current.filter(jobActive)) {
        await relationshipApi.stop(research, job.id, {
          operation_id: operationId(),
          expected_generation: job.generation,
        });
        await relationshipApi.job(research, job.id);
      }
    }
    await refresh();
  };
  return {
    plans,
    jobs,
    loaded,
    error,
    refresh,
    stopAll,
    busy: jobs.some(jobActive),
  };
}

export type RelationshipController = ReturnType<typeof useRelationships>;
