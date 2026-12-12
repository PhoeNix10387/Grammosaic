import { useEffect, useMemo, useRef, useState } from "react";
import type { ActivityArrival, HistorySelection } from "./researchHistoryProjection";

import type { HistoryGraphPlace } from "./ActivityCanvas";

type TurnArrival = ActivityArrival & { taskId: string; generation: number; related: string[] };

export type HistoryReadingPlace = {
  filter: { query: string; after: string; before: string };
  count: number;
  list: number;
  original: number;
  path: number;
  expanded: string[];
  link?: string;
};
export type HistoryReader = {
  place?: HistoryReadingPlace;
  capture?: () => HistoryReadingPlace;
};

/** Preserve a selection when reopening the same turn; reveal each new delivery once. */
export function useHistoryWindow(research: string, latest: TurnArrival | undefined, suppressOpen: boolean) {
  const [isOpen, setOpen] = useState(false);
  const bookmark = useMemo<{current: HistoryGraphPlace | undefined}>(() => ({ current: undefined }), [research]);
  const reader = useMemo<HistoryReader>(() => ({}), [research]);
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
    // A delivery may arrive while reading a source, or while away checking its evidence.
    if (isOpen || canReturn || (suppressOpen && selection)) return;
    bookmark.current = undefined;
    reader.place = undefined;
    select(undefined);
    setArrival(latest);
    if (!suppressOpen) setOpen(true);
  }, [research, latest?.key, suppressOpen, isOpen, canReturn, selection, bookmark, reader]);

  function close() {
    // Closing the dialog makes its scroll containers non-measurable.
    if (reader.capture) reader.place = reader.capture();
    setOpen(false);
  }

  return {
    isOpen, selection, select, arrival, bookmark, reader, canReturn,
    leaveForEvidence: () => { setReturn(true); close(); },
    close,
    open: () => {
      setReturn(false);
      if (!canReturn && !selection) setArrival(latest);
      setOpen(true);
    },
    openAt: (place: HistorySelection) => {
      bookmark.current = undefined;
      reader.place = undefined;
      setReturn(false);
      setArrival(undefined);
      select(place);
      setOpen(true);
    },
  };
}
