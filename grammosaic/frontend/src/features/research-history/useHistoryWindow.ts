import { useEffect, useRef, useState } from "react";
import type { ActivityArrival, HistorySelection } from "./researchHistoryProjection";

type TurnArrival = ActivityArrival & { taskId: string; generation: number; related: string[] };

/** Preserve a selection when reopening the same turn; reveal each new delivery once. */
export function useHistoryWindow(research: string, latest: TurnArrival | undefined, reportOpen: boolean) {
  const [isOpen, setOpen] = useState(false);
  const [selection, select] = useState<HistorySelection>();
  const [arrival, setArrival] = useState<TurnArrival>();
  const announced = useRef(new Set<string>());
  useEffect(() => {
    announced.current.clear();
    setOpen(false);
    select(undefined);
    setArrival(undefined);
  }, [research]);
  useEffect(() => {
    if (!latest || announced.current.has(latest.key)) return;
    announced.current.add(latest.key);
    select(undefined);
    setArrival(latest);
    if (!reportOpen) setOpen(true);
  }, [research, latest?.key, reportOpen]);

  return {
    isOpen, selection, select, arrival,
    close: () => setOpen(false),
    open: () => {
      if (latest && latest.key !== arrival?.key) select(undefined);
      setArrival(latest);
      setOpen(true);
    },
  };
}
