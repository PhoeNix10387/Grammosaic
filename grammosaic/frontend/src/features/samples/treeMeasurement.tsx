import { explorationColumnId } from "./explorationColumns";
import { formatNumber } from "../../shared/formatNumber";
import type { VisualizationPlotData as ExplorationResult } from "../../shared/api/visualizations";
import {
  availabilityColors,
  categoryColor,
  plotColors,
  sequentialColor,
} from "../../shared/scientificVisuals";
import {
  observationAvailability,
  spatialNumericBounds,
} from "./explorationMap";
import { sampleReason } from "./sampleReasons";

type Observation = ExplorationResult["observations"][number];

const stateLabels = {
  usable: "可用",
  unavailable: "缺失／不可用",
  unresolved: "未确定",
  excluded_by_selection: "未纳入",
};

function observationReason(row: Observation) {
  if (row.unit_observation_count > 1) return "多条原观察";
  switch (row.status) {
    case "no_observation":
      return "无记录";
    case "usable":
      return stateLabels[observationAvailability(row)];
    default:
      return sampleReason(row.status);
  }
}

/** Original-unit summaries; display language IDs never replace source object keys. */
export function treeMeasurement(data: ExplorationResult) {
  const languages = new Map(
    data.topology.languages.map((l) => [l.language_id, l.object_key]),
  );
  const sites = data.descriptive.sample_sites ?? [];
  const observations = new Map<string, Map<string, Observation[]>>();
  for (const o of data.observations) {
    const byKey =
      observations.get(explorationColumnId(o)) ??
      new Map<string, Observation[]>();
    byKey.set(o.object_key, [...(byKey.get(o.object_key) ?? []), o]);
    observations.set(explorationColumnId(o), byKey);
  }
  const summarize = (
    ids: string[],
    variableId: string,
    mode: "availability" | "value" = "value",
  ) => {
    const languageKeys = [
      ...new Set(
        ids.flatMap((id) => (languages.has(id) ? [languages.get(id)!] : [])),
      ),
    ];
    const social =
      data.variables.find((v) => explorationColumnId(v) === variableId)
        ?.unit === "original_society_record";
    const related = sites.filter(
      (site) => site.language_key && languageKeys.includes(site.language_key),
    );
    const keys = social
      ? [
          ...new Set(
            related.flatMap((site) =>
              site.society_key ? [site.society_key] : [],
            ),
          ),
        ]
      : languageKeys;
    const unpaired = social
      ? languageKeys.filter(
          (key) =>
            !related.some(
              (site) => site.language_key === key && site.society_key,
            ),
        ).length
      : 0;
    const distribution = data.descriptive.variables.find(
      (v) => explorationColumnId(v) === variableId,
    );
    const variable = data.variables.find(
      (v) => explorationColumnId(v) === variableId,
    );
    const counts = new Map<
      string,
      { label: string; count: number; color: string }
    >();
    const numbers: number[] = [];
    const add = (identity: string, label: string, color: string) => {
      const previous = counts.get(identity);
      counts.set(identity, { label, color, count: (previous?.count ?? 0) + 1 });
    };
    for (const key of keys) {
      const records = observations.get(variableId)?.get(key) ?? [];
      const row = records[0];
      const state =
        records.length > 1
          ? "unresolved"
          : row
            ? observationAvailability(row)
            : "unresolved";
      if (mode === "availability" || state !== "usable") {
        const label =
          mode === "availability"
            ? stateLabels[state]
            : records.length > 1
              ? "多条原观察"
              : row
                ? observationReason(row)
                : "无记录";
        add(
          `state:${state}:${label}`,
          label,
          state === "excluded_by_selection"
            ? plotColors.axis
            : availabilityColors[state],
        );
        continue;
      }
      if (
        distribution?.kind === "continuous" &&
        typeof row.value === "number" &&
        Number.isFinite(row.value)
      ) {
        numbers.push(row.value);
        add("numeric", "有效", availabilityColors.usable);
      } else {
        const code = String(row.value);
        const label =
          distribution?.categories?.find((c) => c.code === code)?.label ??
          String(
            variable?.measurement?.value_domain.categories?.find(
              (c) => String(c.code) === code,
            )?.label ?? code,
          );
        add(`category:${code}`, label, categoryColor(code, variableId));
      }
    }
    const segments = [...counts.values()];
    const description = [
      `${social ? "配对原社会" : "原语言"} ${keys.length}`,
      segments.map((s) => `${s.label} ${s.count}`).join(" · "),
      unpaired ? `无配对 ${unpaired} 语言` : "",
      numbers.length
        ? `范围 ${formatNumber(Math.min(...numbers))} 至 ${formatNumber(Math.max(...numbers))}`
        : "",
    ]
      .filter(Boolean)
      .join("；");
    return {
      keys,
      unpaired,
      segments,
      numbers,
      bounds: spatialNumericBounds(distribution),
      description,
    };
  };
  return { languages, summarize };
}

export function MeasurementGlyph({
  summary,
  label,
  selected,
  onSelection,
  onReadout,
}: {
  summary: ReturnType<ReturnType<typeof treeMeasurement>["summarize"]>;
  label: string;
  selected: string[];
  onSelection: (keys: string[], operation: "replace" | "toggle") => void;
  onReadout: (text: string) => void;
}) {
  const activate = (toggle: boolean) => {
    onReadout(`${label}：${summary.description}`);
    if (summary.keys.length)
      onSelection(summary.keys, toggle ? "toggle" : "replace");
  };
  let offset = 0;
  const x = (n: number) => {
    const [low, high] = summary.bounds ?? [n, n];
    return high === low
      ? 48
      : 2 + 92 * Math.max(0, Math.min(1, (n - low) / (high - low)));
  };
  return (
    <g
      className="classification-measurement"
      role="button"
      tabIndex={0}
      aria-label={`${label} · ${summary.description}`}
      aria-pressed={
        summary.keys.length > 0 &&
        summary.keys.every((key) => selected.includes(key))
      }
      onClick={(event) => {
        event.stopPropagation();
        activate(event.shiftKey || event.ctrlKey || event.metaKey);
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          event.stopPropagation();
          activate(event.shiftKey || event.ctrlKey || event.metaKey);
        }
      }}
      style={{ cursor: "pointer" }}
    >
      <title>{summary.description}</title>
      <rect
        width={96}
        height={10}
        fill="var(--color-plot-subtle)"
        stroke="var(--color-plot-reference)"
        strokeWidth={0.4}
      />
      {summary.segments.map((segment, i) => {
        const start = offset;
        const width = (96 * segment.count) / summary.keys.length;
        offset += width;
        return (
          <rect
            key={i}
            x={start}
            y={summary.numbers.length ? 7 : 0}
            width={width}
            height={summary.numbers.length ? 3 : 10}
            fill={segment.color}
          />
        );
      })}
      {summary.numbers.length > 0 && (
        <>
          <line
            x1={x(Math.min(...summary.numbers))}
            x2={x(Math.max(...summary.numbers))}
            y1={3}
            y2={3}
            stroke={plotColors.axis}
            strokeWidth={2}
          />
          {[
            ...new Set([
              Math.min(...summary.numbers),
              Math.max(...summary.numbers),
            ]),
          ].map((n) => (
            <circle
              key={n}
              cx={x(n)}
              cy={3}
              r={2}
              fill={sequentialColor(n, ...(summary.bounds ?? [n, n]))}
            />
          ))}
        </>
      )}
      {!summary.keys.length && (
        <text
          x={48}
          y={8}
          textAnchor="middle"
          fontSize={8}
          fill="var(--color-plot-muted)"
        >
          {summary.unpaired ? "无配对" : "无记录"}
        </text>
      )}
      <rect
        className="classification-measurement-outline"
        x={-1.5}
        y={-1.5}
        width={99}
        height={13}
        aria-hidden="true"
      />
    </g>
  );
}
