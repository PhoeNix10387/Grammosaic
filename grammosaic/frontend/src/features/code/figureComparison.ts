import { createContext, useContext, useLayoutEffect } from "react";
import type { ReaderPlaces } from "../../shared/readerPlace";
import type { FigureReference } from "./chartMemberTables";

// A plot and its own table already share the same selection. While both are
// open, the plot itself supplies the comparison instead of a second reader.
export const FigureComparison = createContext<
  | { automatic: true; sideBySide: boolean; fix: (selection: FigureReference) => void }
  | {
      research: string;
      run: string;
      artifact: string;
      sha256: string;
      ids?: string[] | null;
      memberFocus?: FigureReference["member_focus"];
      cursors?: ReaderPlaces;
      sideBySide?: boolean;
      showTable: (open: boolean) => void;
    }
  | undefined
>(undefined);

export function useFigureTable(
  activeTable: boolean,
  run: { research_id: string; id: string },
  artifact: { name: string; sha256: string },
) {
  const reading = useContext(FigureComparison);
  const pin = reading && !("automatic" in reading) ? reading : undefined;
  const paired =
    activeTable &&
    pin?.research === run.research_id &&
    pin.run === run.id &&
    pin.artifact === artifact.name &&
    pin.sha256 === artifact.sha256;
  const show = pin?.showTable;
  useLayoutEffect(() => {
    if (!paired || !show) return;
    show(true);
    return () => show(false);
  }, [paired, show]);
  const automatic = activeTable && reading && "automatic" in reading ? reading : undefined;
  return {
    paired: paired ? pin.sideBySide !== false : !!automatic?.sideBySide,
    held: paired && pin.ids?.length ? pin.ids : undefined,
    heldFocus: paired ? pin.memberFocus : undefined,
    heldPlaces: paired ? pin.cursors : undefined,
    fix: automatic?.fix,
  };
}
