import { withAnalysisRunLabels, type Catalog } from "./activityWork";
import { useEffect, useRef, useState } from "react";
import { workspaceApi, type InquiryItem } from "../../shared/api/workspace";

/** Keep a readable graph while one request completes; coalesce newer changes. */
function useCatalogRead(research: string, version: string, active: boolean, checkpoint?: string) {
  const [retry, setRetry] = useState(0);
  const [settled, setSettled] = useState(0);
  const [state, setState] = useState<{
    research: string;
    value?: Catalog;
    busy: boolean;
    error: string;
  }>({ research, busy: false, error: "" });
  const pending = useRef<AbortController | null>(null);
  const currentResearch = useRef(research);
  const attempted = useRef("");
  const observed = useRef<string | undefined>(undefined);
  const key = JSON.stringify([research, version, retry]);
  useEffect(() => {
    currentResearch.current = research;
    attempted.current = "";
    observed.current = undefined;
    return () => {
      pending.current?.abort();
      pending.current = null;
    };
  }, [research]);
  useEffect(() => {
    // Away from the graph, read only the initial catalog and a changed
    // publication checkpoint. Keep the ordinary version key for re-entry.
    if ((!active && observed.current === checkpoint) || pending.current) return;
    if (attempted.current === key) {
      observed.current = checkpoint;
      return;
    }
    const controller = new AbortController();
    pending.current = controller;
    setState((previous) => ({
      research,
      value: previous.research === research ? previous.value : undefined,
      busy: true,
      error: "",
    }));
    workspaceApi
      .activityWork(research, controller.signal)
      .then(
        (value) => {
          if (!controller.signal.aborted)
            setState({ research, value: withAnalysisRunLabels(value), busy: false, error: "" });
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
        observed.current = checkpoint;
        attempted.current = key;
        pending.current = null;
        setSettled((value) => value + 1);
      });
  }, [research, key, active, settled, checkpoint]);
  function applyReceipt(update: (value: Catalog) => Catalog) {
    if (currentResearch.current !== research) return;
    // A catalog read already in flight can predate this acknowledged edit.
    if (pending.current) {
      pending.current.abort();
      pending.current = null;
      setRetry((value) => value + 1);
    }
    setState((previous) =>
      previous.research === research && previous.value
        ? { ...previous, value: update(previous.value), busy: false }
        : previous,
    );
  }
  return {
    value: state.research === research ? state.value : undefined,
    busy: state.research === research ? state.busy : active,
    error: state.research === research ? state.error : "",
    retry: () => setRetry((value) => value + 1),
    applyReceipt,
  };
}

export function useHistoryCatalog(research: string, version: string, active: boolean, checkpoint?: string) {
  const { applyReceipt, ...catalog } = useCatalogRead(research, version, active, checkpoint);
  function saved(item?: InquiryItem) {
    if (!item) return catalog.retry();
    applyReceipt((value) => {
      if (!value.inquiry) return value;
      const items = value.inquiry.items;
      const existing = items.find((i) => i.id === item.id);
      if (existing && existing.version >= item.version) return value;
      return {
        ...value,
        inquiry: {
          ...value.inquiry,
          items: existing ? items.map((i) => (i.id === item.id ? item : i)) : [...items, item],
        },
      };
    });
  }
  return { ...catalog, saved };
}
