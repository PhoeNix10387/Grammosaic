import {
  createContext,
  useCallback,
  useContext,
  useLayoutEffect,
  useState,
} from "react";

// A page owns these mutable cursors. They describe where to resume reading an
// immutable original. Content, draft edits and scientific selections live elsewhere.
export type FigureTablePlace = {
  run: string;
  file: string;
  sha256: string;
  source?: { basis: string; kind: string };
};
export type ReaderPlaces = Record<string, object> & { figureTable?: FigureTablePlace };

// Opening a table from a figure is one navigation step. Filters, pagination
// and checked rows within it remain local to the reader.
const VisitTable = createContext<((opening?: boolean) => void) | undefined>(undefined);
export const VisitTableProvider = VisitTable.Provider;
export const useVisitTable = () => useContext(VisitTable);

const ReaderPlace = createContext<ReaderPlaces | undefined>(undefined);
// A child can change a filter, a comparison or a scroll position without
// rendering the workspace. Request a local save without updating React state.
export const ReaderChanges = createContext<(() => void) | undefined>(undefined);
export const ReaderPlaceProvider = ReaderPlace.Provider;
export const useReaderPlaces = () => useContext(ReaderPlace);

export function useReaderPlace<T extends object>(
  key: string,
): [T | undefined, (value: T) => void] {
  const places = useReaderPlaces();
  const changed = useContext(ReaderChanges);
  const record = useCallback(
    (value: T) => {
      if (!places) return;
      places[key] = value;
      changed?.();
    },
    [places, key, changed],
  );
  return [places?.[key] as T | undefined, record];
}

// A bound table can be a large, arbitrary subset of the original rows. Keep
// only a compact UI cache key, never those rows or any scientific selection.
export function readerPlaceKey(...parts: unknown[]) {
  const value = JSON.stringify(parts);
  let a = 5381,
    b = 0;
  for (let i = 0; i < value.length; i++) {
    const c = value.charCodeAt(i);
    a = Math.imul(a, 33) ^ c;
    b = Math.imul(b, 31) + c;
  }
  return (a >>> 0).toString(36) + "." + (b >>> 0).toString(36);
}

// Reading controls change together in one event. Restore before painting even
// when the host keeps the same component mounted for another measurement.
export function useReaderControls<T extends object>(
  key: string,
  initial: T,
  resume = true,
) {
  const [stored, remember] = useReaderPlace<T>(key);
  const saved = resume ? stored : undefined;
  const [entry, setEntry] = useState({
    remember,
    value: saved ?? initial,
    edited: false,
  });
  const current =
    entry.remember === remember
      ? entry
      : { remember, value: saved ?? initial, edited: false };
  if (current !== entry) setEntry(current);
  useLayoutEffect(() => {
    if (entry.edited) entry.remember(entry.value);
  }, [entry]);
  const update = useCallback(
    (patch: Partial<T>) =>
      setEntry((old) =>
        old.remember !== remember
          ? old
          : { remember, value: { ...old.value, ...patch }, edited: true },
      ),
    [remember],
  );
  // A dialog that closes in the same event will unmount before layout effects.
  // It can commit its final local cursor synchronously with the third function.
  return [current.value, update, remember] as const;
}
