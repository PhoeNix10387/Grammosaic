import { useEffect, useMemo, useRef, useState } from "react";
import type { ModalDockPlace } from "../../shared/Modal";
import type { HistorySelection } from "./researchHistoryProjection";

import type { ReadingPosition } from "./readingPosition";

export type HistoryReadingPlace = {
  filter?: { query: string; after: string; before: string; questionId?: string };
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
export function useHistoryWindow(
  research: string,
  initial?: {
    detail: boolean;
    selection: HistorySelection;
    place?: HistoryReadingPlace;
  },
) {
  const [mode, setMode] = useState<"records" | "detail" | undefined>(
    initial ? (initial.detail ? "detail" : "records") : undefined,
  );
  const owner = useRef(research);
  const records = useMemo<HistoryReader>(
    () => ({
      dock: {},
      place: initial?.detail ? undefined : initial?.place,
    }),
    [research],
  );
  const detail = useMemo<HistoryReader>(
    () => ({
      dock: {},
      place: initial?.detail ? initial.place : undefined,
    }),
    [research],
  );
  const [activity, selectActivity] = useState<HistorySelection>(
    initial?.detail ? initial.selection : {},
  );
  const [selection, select] = useState<HistorySelection>(
    initial && !initial.detail ? initial.selection : {},
  );
  // A question visit can own the active reader and the Back destination
  // without replacing the sidebar's study-wide search and selected source.
  const allRecords = useMemo<{ place?: HistoryReadingPlace; selection: HistorySelection }>(
    () => ({ selection: {} }),
    [research],
  );
  useEffect(() => {
    if (owner.current === research) return;
    owner.current = research;
    setMode(undefined);
    selectActivity({});
    select({});
  }, [research]);
  const activityMode = mode === "detail";
  const reader = activityMode ? detail : records;
  function close() {
    // Closing a dialog makes its scroll containers non-measurable.
    if (reader.capture) reader.place = reader.capture();
    if (mode === "records" && !reader.place?.filter?.questionId) {
      allRecords.place = reader.place;
      allRecords.selection = selection;
    }
    setMode(undefined);
  }
  return {
    isOpen: !!mode,
    selection: activityMode ? activity : selection,
    select: activityMode ? selectActivity : select,
    reader,
    activityMode,
    detailLabel: activity.activity_id ? "研究活动" : "研究判断",
    restore: (location: {
      detail: boolean;
      selection: HistorySelection;
      place?: HistoryReadingPlace;
    }) => {
      (location.detail ? detail : records).place = location.place;
      (location.detail ? selectActivity : select)(location.selection);
      setMode(location.detail ? "detail" : "records");
    },
    close,
    open: () => {
      if (records.place?.filter?.questionId) {
        records.place = allRecords.place;
        select(allRecords.selection);
      }
      setMode("records");
    },
    openQuestion: (questionId: string) => {
      records.place = {
        count: 0,
        list: 0,
        filter: { query: "", after: "", before: "", questionId },
      };
      select({});
      setMode("records");
    },
    openMessage: (id: string) => {
      records.place = { message: id, count: 0, list: 0 };
      select({ source: { kind: "message", id } });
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
