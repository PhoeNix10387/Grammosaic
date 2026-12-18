import { useEffect, useMemo, useState } from "react";
import type { ModalDockPlace } from "../../shared/Modal";
import type { HistorySelection } from "./researchHistoryProjection";

import type { ReadingPosition } from "./readingPosition";

export type HistoryReadingPlace = {
  filter?: { query: string; after: string; before: string };
  count: number;
  turn?: string;
  message?: string;
  openedRecord?: string;
  showDates?: boolean;
  list: number;
  original?: ReadingPosition;
  path?: ReadingPosition;
};
export type HistoryReader = {
  dock?: ModalDockPlace;
  place?: HistoryReadingPlace;
  capture?: () => HistoryReadingPlace;
};

/** The record reader is opened only by its reader. Delivery does not own the window. */
export function useHistoryWindow(research: string) {
  const [mode, setMode] = useState<"records" | "detail">();
  const records = useMemo<HistoryReader>(() => ({ dock: {} }), [research]);
  const detail = useMemo<HistoryReader>(() => ({ dock: {} }), [research]);
  const [activity, selectActivity] = useState<HistorySelection>({});
  const [selection, select] = useState<HistorySelection>({});
  useEffect(() => {
    setMode(undefined);
    selectActivity({});
    select({});
  }, [research]);
  const activityMode = mode === "detail";
  const reader = activityMode ? detail : records;
  function close() {
    // Closing a dialog makes its scroll containers non-measurable.
    if (reader.capture) reader.place = reader.capture();
    setMode(undefined);
  }
  return {
    isOpen: !!mode,
    selection: activityMode ? activity : selection,
    select: activityMode ? selectActivity : select,
    reader,
    activityMode,
    detailLabel: activity.activity_id ? "研究活动" : "研究判断",
    close,
    open: () => setMode("records"),
    openMessage: (id: string) => {
      records.place = { message: id, count: 0, list: 0 };
      select({source:{kind:"message",id}});
      setMode("records");
    },
    openAt: (place?: HistorySelection) => {
      if (place) {
        detail.place = undefined;
        selectActivity(place);
      }
      setMode("detail");
    },
  };
}
