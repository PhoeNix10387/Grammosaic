import { SpatialWorkbench, type SpatialLayout } from "./SpatialWorkbench";
import { useEffect, useMemo, useState } from "react";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import {
  askAboutSelection,
  ResearchElement,
  requestResearchAttachment,
} from "../../shared/ResearchElement";
import { availabilityColors, categoricalColors, plotColors } from "../../shared/scientificVisuals";
import { request } from "../../shared/api/client";
import type { BoundTable } from "../code/chartMemberTables";
import { Icon } from "../../shared/Icon";
import { PairReading, RecordReading } from "./SampleReading";
import { useSamplePreview } from "./useSamplePreview";
import {
  rowLanguages,
  updateSelection,
  useSampleTable,
  verifiedPairs,
  type Sample,
  type SampleSource,
} from "./sampleRecords";
import { useRelationshipRead } from "../analysis/useRelationships";
import { ExplorationTopology } from "./ExplorationTopology";
import { FrozenRecordMap, worldViewport } from "./FrozenRecordMap";
import "./saved-sample.css";

export function tableDistributionPath(
  research: string,
  run: string,
  name: string,
  glottocodeColumn = "glottocode",
) {
  const column =
    glottocodeColumn === "glottocode" ? "" : `?glottocode_column=${encodeURIComponent(glottocodeColumn)}`;
  return `/researches/${encodeURIComponent(research)}/code-runs/${encodeURIComponent(run)}/distribution/${name.split("/").map(encodeURIComponent).join("/")}${column}`;
}

type Reading = "space" | "pairs" | "members";
type Choice = { ids: string[]; rows?: number[] };
const groupColors = [
  availabilityColors.usable,
  categoricalColors[2],
  ...categoricalColors.filter((_, i) => i !== 2 && i !== 3),
];

type SampleGroup = { label: string; rows: number[]; color?: string };
const groupColor = (group: SampleGroup, index: number) =>
  group.color ?? groupColors[index % groupColors.length];

function selectionSummary(ids: number, rows: Set<number>, languages: Map<number, string>) {
  if (!rows.size) return `已选 ${ids} 种语言`;
  const count = `已选 ${rows.size} 条`;
  if (!ids) return `${count}，${rows.size > 1 ? "均" : ""}缺少语言标识`;
  const missing = [...rows].filter((index) => !languages.has(index)).length;
  return `${count}，${ids} 个不同的语言标识` + (missing ? `，${missing} 条缺少标识` : "");
}

export function SavedSampleDistribution(props: Parameters<typeof Distribution>[0]) {
  // A different bound population cannot inherit a selection or a camera.
  return (
    <Distribution
      key={JSON.stringify([props.path, props.rows, props.initialGroup, props.companion])}
      {...props}
    />
  );
}

function Distribution({
  path,
  title,
  origin,
  back,
  rows: initialRows,
  groups,
  initialGroup,
  source,
  onReference,
  scopeLabel,
  memberUnit,
  contextReference,
  companion,
  tableText,
}: {
  source?: SampleSource;
  companion?: BoundTable;
  tableText?: string;
  groups?: SampleGroup[];
  scopeLabel?: string;
  memberUnit?: string;
  contextReference?: ResearchObjectReference;
  initialGroup?: string;
  onReference?: (ref: ResearchObjectReference | null) => void;
  rows?: number[];
  path: string;
  title: string;
  origin: "图表" | "数表" | "结果";
  back: () => void;
}) {
  const [group, setGroup] = useState(initialGroup ?? "");
  const scope = group === "" ? undefined : groups?.[Number(group)];
  const rows = scope?.rows ?? initialRows;
  const read = useRelationshipRead(JSON.stringify([path, rows]), (signal) =>
    request<Sample>(path, rows ? { signal, method: "POST", body: JSON.stringify(rows) } : { signal }),
  );
  const [viewport, setViewport] = useState(worldViewport);
  const [choice, setChoice] = useState<Choice>({ ids: [] });
  const [reading, setReading] = useState<Reading>("space");
  const [direction, setDirection] = useState("");
  const [visitedRecords, setVisitedRecords] = useState(false);
  const [recordsFilter, setRecordsFilter] = useState<"all" | "selected" | "missing">("all");
  const [view, setView] = useState<SpatialLayout>("split");
  const [mode, setMode] = useState<"dim" | "isolate">("dim");
  const sample = read.value;
  const sharedIdentifiers = Object.values(sample?.source_rows_by_language ?? {})
    .filter(indices => indices.length > 1);
  const preview = useSamplePreview(sample);
  const selectedTitle = rows ? (scope?.label ?? scopeLabel) : undefined;
  const sourceLabel = selectedTitle
    ? title
    : rows
      ? "选中的记录"
      : {
          结果: "冻结模型输入",
          数表: "保存的数表",
          图表: "图表原表",
        }[origin];
  const languages = useMemo(() => (sample ? rowLanguages(sample) : new Map<number, string>()), [sample]);
  const indices = useMemo(
    () => rows ?? Array.from({ length: sample?.records ?? 0 }, (_, i) => i),
    [rows, sample],
  );
  const selected = new Set(choice.ids);
  const hasSelection = selected.size > 0 || !!choice.rows?.length;
  const selectedRows = new Set(choice.rows);
  const memberRows = hasSelection ? choice.rows : rows;
  const reference: ResearchObjectReference | null =
    source && sample?.records && (!hasSelection || memberRows?.length)
      ? { kind: "code", run_id: source.runId, artifact_name: source.name, row_indices: memberRows }
      : null;
  useEffect(() => {
    if (source) onReference?.(reference);
  }, [JSON.stringify(reference)]);
  const clear = () => {
    setMode("dim");
    setChoice({ ids: [] });
  };
  const changeGroup = (next: string) => {
    if (next === group) return;
    clear();
    setReading("space");
    setDirection("");
    setGroup(next);
  };
  const selectRows = (
    items: number[],
    operation: "replace" | "toggle",
    mapMode: "dim" | "isolate" = "dim",
  ) => {
    const next = updateSelection(choice.rows ?? [], items, operation).sort((a, b) => a - b);
    const ids = new Set(next.flatMap((i) => languages.get(i) ?? []));
    setChoice({ rows: next, ids: [...ids] });
    setMode(mapMode);
  };
  const selectLanguages = (
    ids: string[],
    operation: "replace" | "toggle",
    mapMode: "dim" | "isolate" = "dim",
  ) => {
    const mapping = sample?.source_rows_by_language;
    if (mapping && ids.every((id) => mapping[id]?.length)) {
      selectRows(
        ids.flatMap((id) => mapping[id]),
        operation,
        mapMode,
      );
    } else {
      setChoice({ ids: updateSelection(choice.ids, ids, operation) });
      setMode(mapMode);
    }
  };
  const canCompare = !scope && !!companion && !!source;
  const table = useSampleTable(canCompare || visitedRecords ? source : undefined, tableText);
  const other = useSampleTable(canCompare ? { ...companion!, researchId: source!.researchId } : undefined);
  const valid =
    table.value &&
    indices.length === sample?.records &&
    indices.every((index) => !!table.value!.rows[index]);
  const pairs = useMemo(
    () =>
      valid && table.value && other.value && companion
        ? verifiedPairs(table.value, indices, other.value, companion)
        : undefined,
    [valid, table.value, indices, other.value, companion],
  );
  const located = new Set(sample?.points.map((p) => p.language_id));
  const missing = new Set(
    sample?.source_rows_by_language
      ? indices.filter((index) => !located.has(languages.get(index) ?? ""))
      : [],
  );
  const selectedPair =
    selectedRows.size === 2
      ? pairs?.find((p) => p.sides.every((side) => selectedRows.has(side.row)))
      : undefined;
  const groupIndex = useMemo(() => {
    const colors = new Map<number, string>();
    const labels = new Map<number, string>();
    groups?.forEach((g, i) => {
      for (const row of g.rows) {
        const mixed = labels.has(row) && labels.get(row) !== g.label;
        labels.set(row, mixed ? "多组" : g.label);
        colors.set(row, mixed ? plotColors.axis : groupColor(g, i));
      }
    });
    return { colors, labels };
  }, [groups]);
  const segments = new Map<string, { color: string; label: string }[]>();
  for (const { language_id: id } of sample?.topology.languages ?? []) {
    const records = sample?.source_rows_by_language?.[id] ?? [];
    const labels = new Map<string, string>();
    for (const i of records) {
      const label = groupIndex.labels.get(i);
      if (label) labels.set(label, groupIndex.colors.get(i)!);
    }
    segments.set(
      id,
      labels.size
        ? [...labels].map(([label, color]) => ({ label, color }))
        : [{ color: availabilityColors.usable, label: "纳入" }],
    );
  }
  const points =
    sample?.points.map((point) => {
      const groups = segments.get(point.language_id);
      return {
        ...point,
        role: point.society ? "society" : "language",
        color:
          groups && groups.length > 1 ? plotColors.axis : (groups?.[0]?.color ?? availabilityColors.usable),
        state: "usable",
        stateLabel: groups?.map((g) => g.label).join(" / ") ?? "纳入",
        selected: selected.has(point.language_id),
        muted: hasSelection && !selected.has(point.language_id),
      };
    }) ?? [];
  const openRecords = (filter: typeof recordsFilter) => {
    setVisitedRecords(true);
    setRecordsFilter(filter);
    setReading("members");
  };
  const detail =
    reading === "pairs" && pairs && companion ? (
      <PairReading
        pairs={pairs}
        file={companion.name}
        selected={selectedRows}
        selectRows={selectRows}
        colors={groupIndex.colors}
        direction={direction}
        filter={setDirection}
        onReadPair={() => openRecords("selected")}
      />
    ) : reading === "members" && source ? (
      table.pending ? (
        <p role="status">正在读取成员原行…</p>
      ) : valid && table.value ? (
        <RecordReading
          key={recordsFilter}
          data={table.value}
          indices={indices}
          file={source.name}
          selected={selectedRows}
          selectRows={selectRows}
          missing={missing}
          initialFilter={recordsFilter}
        />
      ) : (
        <p role="alert">
          {table.error || "原表和保存的行号不一致。"} <button onClick={table.retry}>重新读取</button>
        </p>
      )
    ) : undefined;
  const inlineGroups = groups && groups.length <= 4 && groups.every(g => g.label.length <= 12);
  const total = initialRows?.length ?? (groups && new Set(groups.flatMap(g => g.rows)).size);
  return (
    <section ref={preview.section} className="saved-sample" aria-label="样本分布">
      <header>
        <button autoFocus={origin === "数表"} onClick={back}>← 返回{origin}</button>
        <div className="saved-sample-heading">
          <h3>{selectedTitle || title}</h3>
          {sourceLabel !== (selectedTitle || title) && <span>{sourceLabel}</span>}
        </div>
        {!!groups?.length && (inlineGroups ? (
          <div className="sample-legend sample-group-picker" role="group" aria-label="分布范围">
            <button type="button" aria-pressed={!scope} onClick={() => changeGroup("")}>
              全部 <span>{total}</span>
            </button>
            {groups.map((g, i) => (
              <button key={i} type="button" aria-pressed={scope === g}
                onClick={() => changeGroup(String(i))}>
                <i aria-hidden="true" style={{ background: groupColor(g, i) }} />
                {g.label} <span>{g.rows.length}</span>
              </button>
            ))}
          </div>
        ) : (
          <select aria-label="分布范围" value={group} onChange={event => changeGroup(event.target.value)}>
            <option value="">
              {initialRows ? "全部所选成员" : "全部绘图记录"}（{total} 条）
            </option>
            {groups.map((g, i) => (
              <option key={i} value={i}>{g.label}（{g.rows.length} 条）</option>
            ))}
          </select>
        ))}
      </header>

      {read.pending && <p role="status">正在读取样本分布…</p>}
      {read.error && (
        <p role="alert">
          {read.error} <button onClick={read.retry}>重新读取</button>
        </p>
      )}
      {sample && (
        <>
          <div className="saved-sample-count">
            <span>
              {sample.records} 条{rows ? "选中" : origin === "结果" ? "输入" : "原表"}记录
              {memberUnit && `（${memberUnit}）`}中，
              {sample.unidentified_records > 0 && `${sample.unidentified_records} 条缺少语言标识，`}
              {sample.source_rows_by_language
                ? `有 ${sample.topology.language_count} 个不同的语言标识`
                : `涉及 ${sample.topology.language_count} 种语言`}
              {sharedIdentifiers.length > 0 &&
                `（${sharedIdentifiers.reduce((n, indices) => n + indices.length, 0)} 条记录共用 ${sharedIdentifiers.length} 个标识）`}
            </span>
            {source && !!missing.size && (
              <button
                className="text-button"
                onClick={() => openRecords("missing")}
                title="所属语言没有任何地图点的原行，包括缺少语言标识的记录"
              >
                未定位 {missing.size} 条
              </button>
            )}
            <span ref={preview.readout} className="sample-preview" aria-hidden="true" />
            {!inlineGroups && !!groups?.length && (
              <div className="sample-legend" role="group" aria-label="分组图例">
                {groups.map((g, i) => (!scope || scope === g) && (
                  <span key={i}>
                    <i aria-hidden="true" style={{ background: groupColor(g, i) }} />
                    {g.label} {g.rows.length}
                  </span>
                ))}
              </div>
            )}
          </div>
          <SpatialWorkbench
            view={view}
            onView={(layout) => {
              setReading("space");
              setView(layout);
            }}
            reading={detail}
            controls={
              source && (
                <div className="sample-views" role="group" aria-label="核对原行">
                  {pairs && (
                    <button
                      type="button"
                      aria-pressed={reading === "pairs"}
                      onClick={() => setReading("pairs")}
                    >
                      配对 <b>{pairs.length}</b>
                    </button>
                  )}
                  <button
                    type="button"
                    aria-pressed={reading === "members"}
                    onClick={() => openRecords(selectedRows.size ? "selected" : "all")}
                  >
                    成员
                  </button>
                  {canCompare && !table.pending && !other.pending && !pairs && (
                    <span
                      title={other.error || table.error || "表中没有能唯一对应到本次全部成员的两侧标识"}
                    >
                      配对未核实
                    </span>
                  )}
                </div>
              )
            }
            selection={
              <div className="sample-selection" role="group" aria-label="样本选区">
                {hasSelection && (
                  <span role="status">
                    {selectedPair && <strong>{selectedPair.label} · </strong>}
                    {selectionSummary(selected.size, selectedRows, languages)}
                  </span>
                )}
                {source && reference && (hasSelection || rows) && (
                  <>
                    <ResearchElement
                      researchId={source.researchId}
                      reference={reference}
                      contextReferences={contextReference ? [contextReference] : undefined}
                      label={hasSelection ? "引用选区" : "讨论这组样本"}
                      onOpen={() =>
                        requestResearchAttachment(
                          source.researchId,
                          reference,
                          ...(contextReference ? [contextReference] : []),
                        )
                      }
                    />
                    {hasSelection && (
                      <button
                        type="button"
                        className="primary"
                        onClick={() =>
                          askAboutSelection(source.researchId, reference, {
                            context: contextReference,
                            label: selectedPair?.label,
                          })
                        }
                      >
                        <Icon name="chat" size={14} /> 询问助手
                      </button>
                    )}
                  </>
                )}
                {hasSelection && (
                  <button className="icon-button" title="清除选择" aria-label="清除选择" onClick={clear}>
                    <Icon name="close" size={14} />
                  </button>
                )}
              </div>
            }
            map={
              points.length > 0 && (
                <FrozenRecordMap
                  groupNearby
                  label="样本地理分布"
                  points={points}
                  selectionMode={hasSelection ? mode : "dim"}
                  viewport={viewport}
                  onViewport={setViewport}
                  onSelection={(keys, operation) => {
                    const chosen = new Set(keys);
                    selectLanguages(
                      points.filter((point) => chosen.has(point.key)).map((point) => point.language_id),
                      operation,
                    );
                  }}
                  onChoose={(key) => {
                    const point = points.find((item) => item.key === key);
                    if (point) selectLanguages([point.language_id], "replace");
                  }}
                />
              )
            }
            tree={
              sample.topology.languages.length > 0 && (
                <ExplorationTopology
                  sampleOverview
                  topology={sample.topology}
                  highlightedLanguageIds={selected.size ? choice.ids : null}
                  languageColorSegments={sample.topology.languages.length > 1 ? segments : undefined}
                  onSelection={({ languageIds }, operation, mapMode) =>
                    selectLanguages(languageIds, operation, mapMode)
                  }
                />
              )
            }
          />
        </>
      )}
    </section>
  );
}
