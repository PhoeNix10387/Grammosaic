import {
  readerPlaceKey,
  useReaderControls,
  useReaderPlace,
} from "../../shared/readerPlace";
import type { MissingScope } from "./patternComparison";

type SpatialDisplay = {
  colorMode?: "availability" | "value";
  usableOnly?: boolean;
  isolate?: string;
};

export function useSpatialDisplay(
  sampleKey: string,
  column: string | undefined,
  scope: MissingScope | null | undefined,
  selected: string[],
) {
  const common = readerPlaceKey(sampleKey, "__common__", scope);
  const spatialId =
    column && column !== "__common__"
      ? readerPlaceKey(sampleKey, column, scope)
      : common;
  const [display, setDisplay] = useReaderControls<SpatialDisplay>(
    "display:" + spatialId,
    {},
  );
  const [joint, rememberJoint] = useReaderPlace<SpatialDisplay>(
    "display:" + common,
  );
  const { usableOnly = false, colorMode = "availability", isolate } = display;
  const mapSelectionMode =
    selected.length && isolate && isolate === readerPlaceKey(selected)
      ? "isolate"
      : "dim";
  const linkSelection = (keys: string[], mode?: "isolate" | "dim") => {
    const next =
      keys.length && mode === "isolate" ? readerPlaceKey(keys) : undefined;
    if (isolate !== next) setDisplay({ isolate: next });
  };
  const revealCommon = () => {
    // The destination is the joint population even if a different column was
    // being inspected. A hidden-missing filter would obscure the cited gap.
    const visible = { usableOnly: false, isolate: undefined };
    if (spatialId === common) setDisplay(visible);
    else if (joint?.usableOnly || joint?.isolate)
      rememberJoint({ ...joint, ...visible });
  };
  return {
    spatialId,
    usableOnly,
    colorMode,
    mapSelectionMode,
    setDisplay,
    linkSelection,
    revealCommon,
  } as const;
}
