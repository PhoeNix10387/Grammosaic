import { useEffect, useRef, useState } from "react";
import { ApiError } from "./api/client";

export function readSignal(controller: AbortController) {
  return AbortSignal.any([controller.signal, AbortSignal.timeout(30000)]);
}

/** Local object reads: abort on identity changes and reject late replies. */
export function useObjectRead<T>(
  identity: string | null,
  read: (signal: AbortSignal) => Promise<T>,
  refreshKey?: string,
  {
    enabled = true,
    reuseCompleted = false,
  }: { enabled?: boolean; reuseCompleted?: boolean } = {},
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
  const lastSuccess = useRef<
    { identity: string; refreshKey?: string; attempt: number } | undefined
  >(undefined);
  useEffect(() => {
    if (identity === null || !enabled) return;
    const last = lastSuccess.current;
    if (
      reuseCompleted &&
      last?.identity === identity &&
      last.refreshKey === refreshKey &&
      last.attempt === attempt
    )
      return;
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
    state.identity === identity
      ? state
      : { identity, pending: !!identity && enabled };
  return {
    ...visible,
    retry: () => {
      if (inFlight.current) return;
      inFlight.current = true;
      setAttempt((value) => value + 1);
    },
  };
}
