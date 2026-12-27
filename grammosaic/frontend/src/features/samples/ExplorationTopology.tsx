import { explorationColumnId } from "./explorationColumns";
import { useMemo, useState } from "react";
import type { components } from "../../shared/api/generated";
import type { VisualizationPlotData } from "../../shared/api/visualizations";
import { MeasurementGlyph, treeMeasurement } from "./treeMeasurement";
import {
  ClassificationForest,
  type ClassificationCoverage,
  type ClassificationColorSegment,
  classificationForest,
} from "./ClassificationForest";

type S = components["schemas"];
/** Point selection is local viewing; filtering and adoption are explicit actions. */
export function ExplorationTopology({
  placeKey,
  layoutKey = placeKey,
  topology,
  sampleOverview,
  selectedLanguage,
  highlightedLanguageIds,
  onSelection,
  coverage,
  measurements,
  languageColorSegments,
  measurementId,
  measurementMode = "value",
  selectedObjects,
  onObjectSelection,
  onInspectLanguage,
  name = (id) => id,
}: {
  placeKey?: string;
  layoutKey?: string;
  topology: S["ExplorationClassificationTopology"];
  sampleOverview?: boolean;
  coverage?: ClassificationCoverage;
  selectedLanguage?: string;
  highlightedLanguageIds?: string[] | null;
  languageColorSegments?: ReadonlyMap<
    string,
    readonly ClassificationColorSegment[]
  >;
  measurements?: VisualizationPlotData;
  measurementId?: string | null;
  measurementMode?: "availability" | "value";
  selectedObjects?: string[];
  onObjectSelection?: (keys: string[], operation: "replace" | "toggle") => void;
  onInspectLanguage?: (key: string) => void;
  name?: (id: string) => string;
  onSelection: (
    selection: { languageIds: string[]; familyRoot?: string; label?: string },
    operation: "replace" | "toggle",
    mapMode?: "dim" | "isolate",
  ) => void;
}) {
  const model = useMemo(() => classificationForest(topology), [topology]);
  const measurementIndex = useMemo(
    () =>
      measurements && measurementId ? treeMeasurement(measurements) : null,
    [measurements, !!measurementId],
  );
  const [readout, setReadout] = useState<{ key: string; text: string }>();
  const activeVariable = measurements?.variables?.find(
    (v) => explorationColumnId(v) === measurementId,
  );
  const readoutKey = `${activeVariable ? explorationColumnId(activeVariable) : ""}:${measurementMode}`;
  const linkedHighlights = useMemo(() => {
    const keys = new Set(selectedObjects ?? []);
    const linkedLanguageKeys = new Set(
      (measurements?.descriptive.sample_sites ?? [])
        .filter((site) => site.object_keys.some((key) => keys.has(key)))
        .map((site) => site.language_key),
    );
    return topology.languages
      .filter(
        (language) =>
          keys.has(language.object_key) ||
          linkedLanguageKeys.has(language.object_key),
      )
      .map((language) => language.language_id);
  }, [selectedObjects, measurements, topology]);
  const structure = (
    <ClassificationForest
      key={layoutKey}
      layoutKey={layoutKey}
      placeKey={placeKey}
      value={topology}
      sampleOverview={sampleOverview}
      languageColorSegments={languageColorSegments}
      coverage={coverage}
      onInspectLanguage={
        onInspectLanguage
          ? (id) => {
              const key = model.languages.get(id)?.object_key;
              if (key) onInspectLanguage(key);
            }
          : undefined
      }
      annotationReadout={
        readout?.key === readoutKey ? (
          <>
            <output aria-live="polite">{readout.text}</output>
            <button
              type="button"
              aria-label="关闭测量读数"
              title="关闭测量读数"
              onClick={() => setReadout(undefined)}
            >
              ×
            </button>
          </>
        ) : undefined
      }
      renderNodeAnnotation={
        measurementIndex && activeVariable && onObjectSelection
          ? (id, ids) => (
              <MeasurementGlyph
                summary={measurementIndex.summarize(
                  ids,
                  explorationColumnId(activeVariable),
                  measurementMode,
                )}
                label={`${model.nodes.get(id)?.name ?? model.languages.get(ids[0])?.name ?? id} · ${name(explorationColumnId(activeVariable))}`}
                selected={selectedObjects ?? []}
                onSelection={onObjectSelection}
                onReadout={(text) => setReadout({ key: readoutKey, text })}
              />
            )
          : undefined
      }
      keepLanguageListOpen
      model={model}
      highlightedIds={
        highlightedLanguageIds == null && !selectedObjects
          ? null
          : [
              ...new Set([
                ...(highlightedLanguageIds ?? []),
                ...linkedHighlights,
              ]),
            ]
      }
      activeLanguageId={selectedLanguage}
      selectBranch={() => onSelection({ languageIds: [] }, "replace")}
      onFocusCrown={(id, languageIds) =>
        onSelection(
          { languageIds, label: (id ? model.nodes.get(id)?.name : undefined) ?? undefined },
          "replace",
          languageIds.length ? (sampleOverview ? "dim" : "isolate") : undefined,
        )
      }
      onSelectNode={(id, ids, operation = "replace") => {
        const node = model.nodes.get(id)!;
        onSelection(
          {
            languageIds: ids,
            label: node.name ?? undefined,
            ...(node.parent_id === null ? { familyRoot: node.glottocode } : {}),
          },
          operation,
          "dim",
        );
      }}
      chooseLanguage={(id, _trigger, operation = "replace") => {
        onSelection({ languageIds: [id], label: model.languages.get(id)?.name ?? undefined }, operation);
      }}
    />
  );
  return structure;
}
