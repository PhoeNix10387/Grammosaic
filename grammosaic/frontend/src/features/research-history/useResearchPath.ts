import { useEffect, useRef, useState } from "react";
import { workspaceApi } from "../../shared/api/workspace";

/** Keep a readable graph while one request completes; coalesce newer changes. */
function useHistoryRead<T>(
  research: string,
  version: string,
  active: boolean,
  load: (research: string, signal?: AbortSignal) => Promise<T>,
) {
  const [retry, setRetry] = useState(0);
  const [settled, setSettled] = useState(0);
  const [state, setState] = useState<{
    research: string;
    value?: T;
    busy: boolean;
    error: string;
  }>({ research, busy: false, error: "" });
  const pending = useRef<AbortController | null>(null);
  const attempted = useRef("");
  const key = JSON.stringify([research, version, retry]);
  useEffect(() => {
    attempted.current = "";
    return () => {
      pending.current?.abort();
      pending.current = null;
    };
  }, [research]);
  useEffect(() => {
    if (!active || pending.current || attempted.current === key) return;
    const controller = new AbortController();
    pending.current = controller;
    setState((previous) => ({
      research,
      value: previous.research === research ? previous.value : undefined,
      busy: true,
      error: "",
    }));
    load(research, controller.signal)
      .then(
        (value) => {
          if (!controller.signal.aborted)
            setState({ research, value, busy: false, error: "" });
        },
        (error) => {
          if (!controller.signal.aborted)
            setState((previous) => ({
              ...previous,
              busy: false,
              error: error.message,
            }));
        },
      )
      .finally(() => {
        if (controller.signal.aborted) return;
        attempted.current = key;
        pending.current = null;
        setSettled((value) => value + 1);
      });
  }, [research, key, active, settled, load]);
  return {
    value: state.research === research ? state.value : undefined,
    busy: state.research === research ? state.busy : active,
    error: state.research === research ? state.error : "",
    retry: () => setRetry((value) => value + 1),
  };
}

export function useResearchPath(research: string, version: string, active: boolean) {
  return useHistoryRead(research, version, active, workspaceApi.path);
}

export function useHistoryCatalog(research: string, version: string, active: boolean) {
  return useHistoryRead(research, version, active, workspaceApi.activityWork);
}
