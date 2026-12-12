import { SpatialWorkbench, type SpatialLayout } from "./SpatialWorkbench";
import { useEffect, useState } from "react";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import { ResearchElement, requestResearchAttachment } from "../../shared/ResearchElement";
import { availabilityColors } from "../../shared/scientificVisuals";
import { request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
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
  const column = glottocodeColumn === "glottocode" ? "" : `?glottocode_column=${encodeURIComponent(glottocodeColumn)}`;
  return `/researches/${encodeURIComponent(research)}/code-runs/${encodeURIComponent(run)}/distribution/${name.split("/").map(encodeURIComponent).join("/")}${column}`;
}

export function SavedSampleDistribution({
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
}: {
  source?: {researchId: string; runId: string; name: string};
  groups?: {label: string; rows: number[]}[];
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
    request<components["schemas"]["SampleDistribution"]>(
      path,
      rows
        ? { signal, method: "POST", body: JSON.stringify(rows) }
        : { signal },
    ),
  );
  const [viewport, setViewport] = useState(worldViewport);
  const [selected, setSelected] = useState<string[]>([]);
  const [view, setView] = useState<SpatialLayout>("split");
  const [mode, setMode] = useState<"dim" | "isolate">("dim");
  const sample = read.value;
  const sharedIdentifiers = Object.values(sample?.source_rows_by_language ?? {})
    .filter(indices => indices.length > 1);
  const selectedTitle = rows ? scope?.label ?? scopeLabel : undefined;
  const sourceLabel = selectedTitle ? title : rows ? "选中的记录" : {
    结果: "冻结模型输入", 数表: "保存的数表", 图表: "图表原表",
  }[origin];
  const memberRows = selected.length
    ? selected.flatMap(id => sample?.source_rows_by_language?.[id] ?? []).sort((a,b) => a-b)
    : rows;
  const reference: ResearchObjectReference | null = source && sample &&
    (!selected.length || memberRows?.length)
    ? {kind: "code", run_id: source.runId, artifact_name: source.name, row_indices: memberRows}
    : null;
  useEffect(() => { if (source) onReference?.(reference); }, [JSON.stringify(reference)]);
  const points =
    sample?.points.map((point) => ({
      ...point,
      role: point.society ? "society" : "language",
      color: availabilityColors.usable,
      state: "usable",
      stateLabel: "纳入",
      selected: selected.includes(point.language_id),
      muted: selected.length > 0 && !selected.includes(point.language_id),
    })) ?? [];
  const selectLanguages = (
    ids: string[],
    operation: "replace" | "toggle",
    mapMode: "dim" | "isolate" = "dim",
  ) => {
    const next = new Set(ids);
    setMode(mapMode);
    setSelected((previous) =>
      operation === "replace"
        ? [...next]
        : [
            ...previous.filter((id) => !next.has(id)),
            ...[...next].filter((id) => !previous.includes(id)),
          ],
    );
  };
  return (
    <section className="saved-sample" aria-label="样本分布">
      <header>
        <button onClick={back}>← 返回{origin}</button>
        <div className="saved-sample-heading">
          <h3>{selectedTitle || title}</h3>
          {sourceLabel !== (selectedTitle || title) && <span>{sourceLabel}</span>}
        </div>
      {groups && <select aria-label="分布范围" value={group} onChange={event => {
        setSelected([]); setMode("dim"); setGroup(event.target.value);
      }}>
        <option value="">{initialRows ? "全部所选成员" : "全部绘图记录"}（{initialRows?.length ?? groups.reduce((total,g) => total + g.rows.length,0)} 条）</option>
        {groups.map((g,i) => <option key={i} value={i}>{g.label}（{g.rows.length} 条）</option>)}
      </select>}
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
            {source && reference && (selected.length > 0 || rows) && <ResearchElement
              researchId={source.researchId} reference={reference} contextReferences={contextReference ? [contextReference] : undefined} label="讨论这组样本"
              onOpen={() => requestResearchAttachment(source.researchId, reference, ...(contextReference ? [contextReference] : []))}
            />}
          </div>
          <SpatialWorkbench
            view={view}
            onView={setView}
            selection={
              selected.length > 0 && (
                <div
                  className="exploration-selection-bar"
                  role="toolbar"
                  aria-label="所选语言"
                >
                  <span>已选 {selected.length} 种语言</span>
                  <button
                    className="text-button"
                    onClick={() => setSelected([])}
                  >
                    清除选择
                  </button>
                </div>
              )
            }
            map={
              points.length > 0 && (
                <FrozenRecordMap
                  label="样本地理分布"
                  points={points}
                  selectionMode={selected.length ? mode : "dim"}
                  viewport={viewport}
                  onViewport={setViewport}
                  onSelection={(keys, operation) => {
                    const chosen = new Set(keys);
                    selectLanguages(
                      points
                        .filter((point) => chosen.has(point.key))
                        .map((point) => point.language_id),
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
                  topology={sample.topology}
                  highlightedLanguageIds={selected.length ? selected : null}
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
