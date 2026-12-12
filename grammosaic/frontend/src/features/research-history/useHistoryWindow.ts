import { useEffect, useMemo, useRef, useState } from "react";
import type { ActivityArrival, HistorySelection } from "./researchHistoryProjection";

import type { HistoryGraphPlace } from "./ActivityCanvas";

type TurnArrival = ActivityArrival & { taskId: string; generation: number; related: string[] };

/** Preserve a selection when reopening the same turn; reveal each new delivery once. */
export function useHistoryWindow(research: string, latest: TurnArrival | undefined, suppressOpen: boolean) {
  const [isOpen, setOpen] = useState(false);
  const bookmark = useMemo<{current: HistoryGraphPlace | undefined}>(() => ({ current: undefined }), [research, latest?.key]);
  const [canReturn, setReturn] = useState(false);
  const [selection, select] = useState<HistorySelection>();
  const [arrival, setArrival] = useState<TurnArrival>();
  const announced = useRef(new Set<string>());
  useEffect(() => {
    setReturn(false);
    announced.current.clear();
    setOpen(false);
    select(undefined);
    setArrival(undefined);
  }, [research]);
  useEffect(() => {
    if (!latest || announced.current.has(latest.key)) return;
    announced.current.add(latest.key);
    setReturn(false);
    select(undefined);
    setArrival(latest);
    if (!suppressOpen) setOpen(true);
  }, [research, latest?.key, suppressOpen]);

  return {
    isOpen, selection, select, arrival, bookmark, canReturn,
    leaveForEvidence: () => { setReturn(true); setOpen(false); },
    close: () => setOpen(false),
    open: () => {
      setReturn(false);
      if (latest && latest.key !== arrival?.key) select(undefined);
      setArrival(latest);
      setOpen(true);
    },
  };
}
