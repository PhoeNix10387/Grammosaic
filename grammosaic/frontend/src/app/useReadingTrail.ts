import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { ViewState } from "../shared/api/client";
import type { BrowserDrafts } from "../shared/browserDrafts";
import type { ProcessingEdits } from "../shared/processingEdits";
import type { ReaderPlaces } from "../shared/readerPlace";
import {
  ReadingTrail,
  snapshot,
  type Stop,
  type WindowReading,
} from "./readingTrail";

interface ReadingState {
  book?: BrowserDrafts;
  research: string;
  view: ViewState;
  processing: ProcessingEdits;
  current: Stop;
  opened: string[];
  initial?: WindowReading;
  changes?: WindowReading["changes"];
  restore: (place: Stop, reopen: boolean) => void;
  unavailable: (place: Stop) => string | undefined;
  waiting?: (place: Stop) => string | undefined;
  warn: (message: string) => void;
  captureRecords: () => Stop["records"];
  captureReport?: () => NonNullable<ViewState["reading_place"]>["report"];
}

export function useReadingTrail(state: ReadingState) {
  const { current, opened, book, research } = state;
  const [trail] = useState(() => new ReadingTrail(state.initial));
  const [cache] = useState(
    () =>
      new Map<string, ReaderPlaces>(
        state.initial?.pages.map((stop) => [stop.id, stop.cursors ?? {}]),
      ),
  );
  const [serials, restart] = useState<Record<string, number>>({});
  const [, refresh] = useState(0);
  const [undo, setUndo] = useState<Stop>();
  const pending = useRef<Stop>(undefined);
  const navigation = useRef(0);
  const resuming = useRef(false);
  const closing = useRef(false);
  // A reader can change its own table without changing its work page. Capture
  // before it writes its cursor, then commit once the child has switched views.
  const visitTable = (opening = true) => {
    if (opening) begin();
    else leaveDetail("table");
    refresh(n => n + 1);
  };
  const save = useRef<() => void>(() => {});
  const cursors = (id: string) => {
    if (!cache.has(id)) cache.set(id, {});
    return cache.get(id)!;
  };
  const remember = (place: Stop): Stop => ({
    ...place,
    cursors: cursors(place.id),
  });
  const capture = () => {
    const stop = remember(current);
    const place = stop.page.kind === "report" && state.captureReport?.();
    if (place && stop.page.kind === "report" && stop.page.report === place.report_id)
      stop.page = { ...stop.page, place };
    stop.records = state.captureRecords();
    return stop;
  };
  const leaveDetail = (kind: "table" | "citation") => {
    unchanged();
    trail.leaveDetail(kind, capture());
  };
  const begin = () => {
    navigation.current++;
    if (!resuming.current && !pending.current)
      // The next row's child layout effects can update the same cursor
      // before the parent commits the new address.
      pending.current = snapshot(capture());
  };
  const unchanged = () => {
    navigation.current++;
    pending.current = undefined;
    resuming.current = true;
  };
  // An intervening navigation supersedes an outstanding read, even if both
  // links open the same tab. A background refresh alone does not.
  const whileCurrent = async <T>(read: Promise<T>) => {
    const request = navigation.current;
    try {
      const value = await read;
      return navigation.current === request ? { value } : undefined;
    } catch (error) {
      if (navigation.current === request) throw error;
    }
  };
  const enter = (target: Stop, reopen = false) => {
    unchanged();
    trail.opened(target.id);
    if (target.id === undo?.id) setUndo(undefined);
    // Retain a mounted reader in place when the user merely visited the graph.
    // Restoring an earlier cursor for this same page must reset its local controls.
    const old = trail.pages.get(target.id);
    if (
      !old ||
      JSON.stringify(old.page) !== JSON.stringify(target.page) ||
      JSON.stringify(old.cursors) !== JSON.stringify(target.cursors)
    ) {
      cache.set(target.id, target.cursors ?? {});
      restart((versions) => ({
        ...versions,
        [target.id]: (versions[target.id] ?? 0) + 1,
      }));
    } else refresh((n) => n + 1);
    state.restore(target, reopen);
  };
  const move = (direction: "previous" | "next") => {
    const target = trail[direction].at(-1);
    if (!target) return;
    const waiting = state.waiting?.(target);
    if (waiting) return state.warn(waiting);
    const reason = state.unavailable(target);
    if (reason) {
      // The current reader stays put. A removed item must not permanently
      // block access to earlier destinations further down this stack.
      trail[direction].pop();
      refresh((n) => n + 1);
      return state.warn(reason);
    }
    const value = trail.move(direction, capture());
    if (value) enter(value);
  };
  const reopen = (target: Stop) => {
    const reason = state.waiting?.(target) ?? state.unavailable(target);
    if (reason) {
      state.warn(reason);
      return false;
    }
    trail.visit(capture(), target);
    enter(target, true);
    return true;
  };
  const close = (id: string, fallback?: Stop) => {
    unchanged();
    closing.current = id === current.id;
    const stop =
      id === current.id ? remember(current) : (trail.pages.get(id) ?? fallback);
    if (stop) {
      setUndo(trail.close(stop));
      cache.delete(id);
    }
  };
  const discard = (id: string) => {
    if (id === current.id) {
      unchanged();
      closing.current = true;
    }
    trail.discard(id);
    cache.delete(id);
    if (undo?.id === id) setUndo(undefined);
    refresh((n) => n + 1);
  };
  useLayoutEffect(() => {
    const place = remember(current);
    const previous = pending.current;
    pending.current = undefined;
    resuming.current = false;
    if (closing.current) {
      closing.current = false;
      trail.atDestination(place);
      refresh((n) => n + 1);
    }
    if (previous && trail.visit(previous, place)) refresh((n) => n + 1);
    trail.remember(place);
    if (trail.closed.some((x) => x.id === place.id)) {
      trail.opened(place.id);
      if (undo?.id === place.id) setUndo(undefined);
      refresh((n) => n + 1);
    }
    save.current = () => {
      if (!book || book.status() !== "enabled") return;
      const editors = new Set([...opened, ...trail.closed.map((s) => s.id)]);
      const unedited = state.processing.pages.filter(
        (page) => editors.has(page.id) && !state.processing.edited(page.id),
      );
      if (trail.pages.has(current.id)) trail.pages.set(current.id, capture());
      trail.save(
        book,
        research,
        state.view,
        current.id,
        new Set(opened),
        unedited,
        state.changes,
      );
    };
  });
  // Share one timer between the workspace and its readers. A burst of events
  // while dragging a map must not serialize the trail on each pointer move.
  const timer = useRef<number>(undefined);
  const saveSoon = useCallback(() => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => save.current(), 320);
  }, []);
  useEffect(() => {
    const flush = () => {
      window.clearTimeout(timer.current);
      save.current();
    };
    window.addEventListener("pagehide", flush);
    return () => {
      window.removeEventListener("pagehide", flush);
      flush();
    };
  }, [book, research]);
  useEffect(saveSoon);
  useEffect(() => {
    if (!undo) return;
    const timer = window.setTimeout(() => setUndo(undefined), 6500);
    return () => window.clearTimeout(timer);
  }, [undo]);
  return {
    begin,
    visitTable,
    leaveCitation: () => leaveDetail("citation"),
    whileCurrent,
    unchanged,
    close,
    afterClose: trail.afterClose.bind(trail),
    discard,
    reopen,
    cursors,
    saveSoon,
    version: (id: string) => serials[id] ?? 0,
    last: (id: string) => trail.pages.get(id),
    back: trail.previous.at(-1),
    forward: trail.next.at(-1),
    move,
    closed: trail.closed,
    undo,
    dismiss: () => setUndo(undefined),
  };
}
