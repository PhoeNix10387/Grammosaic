import {
  explorationColumnId,
  explorationCoverageColumnId,
} from "./explorationColumns";
import { formatNumericText } from "../../shared/formatNumber";
import { useEffect, useLayoutEffect, useMemo, useState } from "react";
import {
  visualizationsApi,
  type VisualizationDrawing as Visualization,
  type DomainView,
  type VisualizationReference,
} from "../../shared/api/visualizations";
import { CiteSelection, dragSelectedMark, ResearchElement } from "../../shared/ResearchElement";
import { Modal } from "../../shared/Modal";
import { CorrespondenceLens } from "./CorrespondenceLens";
import { FrozenRecordMap, worldViewport } from "./FrozenRecordMap";
import { CommonSampleDialog } from "./CommonSampleDialog";
import { selectedSampleReading, selectedCoverageSites, spatialOverview } from "./spatialOverview";
import { labelColumns, patternDimensions, patternFocus, type MissingScope } from "./patternComparison";
import { ExplorationTopology } from "./ExplorationTopology";
import { ExplorationDescription } from "./ExplorationDescription";
import {
  GroupCoverageView,
  type GroupCoverageSelection,
} from "./GroupCoverageView";
import {
  explorationRangeObjects,
  explorationSelectionLabel,
  selectExplorationObjects,
  explorationCoverage,
  explorationPatternObjects,
  missingPatternLabel,
  commonSpatialCoverage,
  selectionExcludedSite,
} from "./explorationMap";
import { availabilityLabel } from "./sampleReasons";
import { SpatialReadingLegend } from "./SpatialReadingLegend";
import "./domain-visualization.css";

function CorrespondenceDetails({
  value,
  languageKey,
  selected,
  onSelection,
  name,
}: {
  value: Visualization;
  languageKey: string;
  selected: string[];
  onSelection: (keys: string[], operation: "replace" | "toggle") => void;
  name: (id: string) => string;
}) {
  const [rows, setRows] =
    useState<Awaited<ReturnType<typeof visualizationsApi.observations>>>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    setRows(undefined);
    setError("");
    visualizationsApi
      .observations(value.research_id, value.id, languageKey, controller.signal)
      .then((rows) => {
        if (!controller.signal.aborted) setRows(rows);
      })
      .catch((e: Error) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [value.research_id, value.id, languageKey]);
  if (error) return <p role="alert">原观察读取失败：{error}</p>;
  if (!rows) return <p role="status">正在读取所选语言与社会的原观察…</p>;
  return (
    <CorrespondenceLens
      data={{ ...value.data, observations: rows }}
      languageKey={languageKey}
      selected={selected}
      onSelection={onSelection}
      name={name}
    />
  );
}

const viewNames: Record<DomainView, string> = {
  linked: "地图与谱系",
  map: "地图",
  phylogeny: "谱系",
  missing: "缺失",
  sample: "共同样本",
};
export function DomainVisualizationReading({
  research,
  id,
  initialView,
  initialObservationMaterialId,
  objectKeys,
  initialCoverage,
  initialPattern,
  initialScope,
  onSelection,
  onReference,
}: {
  research: string;
  id: string;
  initialView?: DomainView | null;
  initialObservationMaterialId?: string | null;
  objectKeys?: string[] | null;
  initialCoverage?: GroupCoverageSelection | null;
  initialPattern?: Record<string,string> | null;
  initialScope?: MissingScope | null;
  onSelection?: (keys: string[]) => void;
  onReference?: (reference: VisualizationReference | null) => void;
}) {
  const [value, setValue] = useState<Visualization>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    setValue(undefined);
    setError("");
    visualizationsApi
      .read(research, id, controller.signal)
      .then((v) => {
        if (!controller.signal.aborted) setValue(v);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(String(e.message));
      });
    return () => controller.abort();
  }, [research, id]);
  return error ? (
    <p role="alert">领域视图读取失败：{error}</p>
  ) : value ? (
    <DomainVisualization
      key={`${id}:${initialView}:${initialObservationMaterialId ?? ""}`}
      value={value}
      initialView={initialView}
      initialObservationMaterialId={initialObservationMaterialId}
      objectKeys={objectKeys}
      initialCoverage={initialCoverage}
      initialPattern={initialPattern}
      initialScope={initialScope}
      onSelection={onSelection}
      onReference={onReference}
    />
  ) : (
    <p role="status">正在读取领域视图…</p>
  );
}

export function DomainVisualization({
  value,
  initialView,
  initialObservationMaterialId,
  objectKeys,
  initialCoverage,
  initialPattern,
  initialScope,
  onSelection,
  onReference,
}: {
  value: Visualization;
  initialView?: DomainView | null;
  initialObservationMaterialId?: string | null;
  objectKeys?: string[] | null;
  initialCoverage?: GroupCoverageSelection | null;
  initialPattern?: Record<string,string> | null;
  initialScope?: MissingScope | null;
  onSelection?: (keys: string[]) => void;
  onReference?: (reference: VisualizationReference | null) => void;
}) {
  const [view, setView] = useState<DomainView>(initialView ?? value.view);
  const [audit, setAudit] = useState<ReturnType<typeof selectedSampleReading>>();
  const [selectionName, setSelectionName] = useState<string>();
  const [scope, setScope] = useState(initialScope);
  const openingKeys = objectKeys ?? (initialPattern != null
    ? explorationPatternObjects(value.data.descriptive.sample_sites ?? [], initialPattern)
    : objectKeys === undefined ? value.initial_object_keys : null);
  const [selected, setSelected] = useState<string[]>(openingKeys ?? []);
  const [selectedCoverage, setSelectedCoverage] = useState(
    initialCoverage ?? null,
  );
  useEffect(() => {
    setSelected(openingKeys ?? []);
    setSelectionName(undefined);
    setSelectedPattern((current) => {
      if (initialScope?.group && initialPattern) return initialPattern;
      if (initialPattern && !openingKeys?.length) return initialPattern;
      const pattern = initialPattern ?? current;
      if (!pattern || !openingKeys?.length) return null;
      const keys = new Set(explorationPatternObjects(value.data.descriptive.sample_sites ?? [], pattern));
      return keys.size === openingKeys.length && openingKeys.every((key) => keys.has(key)) ? pattern : null;
    });
    setSelectedCoverage(initialCoverage ?? null);
    setScope(initialScope);
  }, [JSON.stringify(openingKeys), JSON.stringify(initialCoverage), JSON.stringify(initialPattern), JSON.stringify(initialScope)]);
  const [viewport, setViewport] = useState(worldViewport);
  const [usableOnly, setUsableOnly] = useState(false);
  const [mapSelectionMode, setMapSelectionMode] = useState<"dim" | "isolate">();
  const [page, setPage] = useState(0);
  const [membersOpen, setMembersOpen] = useState(false);
  const [memberPage, setMemberPage] = useState(0);
  const [inspectedLanguage, setInspectedLanguage] = useState<string | null>(
    null,
  );
  const [selectedPattern, setSelectedPattern] = useState<Record<
    string,
    string
  > | null>(initialPattern ?? null);
  const data = value.data;
  const sites = data.descriptive.sample_sites ?? [];
  const [observationMaterialId, setObservationMaterialId] = useState(
    initialObservationMaterialId ?? (initialPattern != null ? "__common__" : null),
  );
  const showView = (next: DomainView) => {
    if (
      (view === "missing" || view === "sample") &&
      (next === "map" || next === "phylogeny" || next === "linked")
    )
      { setObservationMaterialId("__common__"); setUsableOnly(false); }
    setView(next);
  };
  const material = value.materials.find(
    (m) => m.id === (observationMaterialId ?? value.color_variable_id),
  );
  const variableId = material
    ? data.query.column_ids
      ? material.id
      : material.measurement.id
    : null;
  const continuousIds = new Set(
    data.descriptive.variables
      .filter((item) => item.kind === "continuous")
      .map((item) => explorationColumnId(item)),
  );
  const rows = variableId
    ? data.observations.filter((r) => explorationColumnId(r) === variableId)
    : [];
  const spatial = view === "linked" || view === "map" || view === "phylogeny";
  const objects = explorationRangeObjects(data.observations, data.topology);
  const selectedMembers = objects.filter((item) =>
    selected.includes(item.object_key),
  );
  const memberPageIndex = Math.min(
    memberPage,
    Math.max(0, Math.ceil(selectedMembers.length / 30) - 1),
  );
  const selectedLanguages = data.topology.languages.filter(
    (language) =>
      selected.includes(language.object_key) ||
      sites.some(
        (site) =>
          site.language_key === language.object_key &&
          site.society_key !== null &&
          selected.includes(site.society_key),
      ),
  );
  const choose = (
    keys: string[],
    operation: "replace" | "toggle" = "replace",
    mapMode?: "dim" | "isolate",
  ) => {
    setSelectionName(undefined);
    const next = selectExplorationObjects(selected, keys, operation);
    setMapSelectionMode(next.length ? mapMode : undefined);
    setSelected(next);
    setSelectedPattern(null);
    setScope(undefined);
    setSelectedCoverage(null);
    onSelection?.(next);
  };
  const chooseCoverage = (
    keys: string[],
    selection: GroupCoverageSelection,
  ) => {
    choose(keys);
    setSelectedCoverage(selection);
  };
  const name = (id: string) =>
    value.materials.find((m) => m.id === id)?.name ??
    data.variables.find((item) => explorationColumnId(item) === id)
      ?.column_name ??
    value.materials.find((m) => m.measurement.id === id)?.name ??
    id;
  const comparisonName = useMemo(() => selectedPattern && scope
    ? patternFocus(data.descriptive, patternDimensions(data.descriptive, data.observations),
        scope, selectedPattern, labelColumns(data.descriptive, name)).label : null,
    [selectedPattern, scope, data, value.materials]);
  const selectionLabel = selectedPattern != null ? comparisonName ?? missingPatternLabel(data.descriptive, selectedPattern) : selectedCoverage
    ? `${data.descriptive.grouped_coverage?.find((d) => d.dimension === selectedCoverage.dimension)?.rows.find((r) => r.key === selectedCoverage.group_key)?.label ?? "所选组别"} · ${explorationCoverageColumnId(selectedCoverage) ? name(explorationCoverageColumnId(selectedCoverage)!) : "共同样本"}`
    : explorationSelectionLabel(selected, objects, selectionName, sites);
  const reference: VisualizationReference = {
    kind: "visualization",
    visualization_id: value.id,
    ...(selectedPattern != null ? {missing_pattern: selectedPattern} : {}),
    ...(scope && {missing_scope: scope}),
    ...(selectionLabel ? { selection_label: selectionLabel } : {}),
    reading: view,
    ...(observationMaterialId && {
      observation_material_id: observationMaterialId,
    }),
  };
  const currentSelection: VisualizationReference = {
    ...reference, object_keys: selected.length ? selected : null,
    ...(selectedCoverage && { coverage: selectedCoverage }),
  };
  const referenceKey = JSON.stringify(currentSelection);
  useLayoutEffect(() => {
    onReference?.({
      ...reference,
      object_keys: selected.length ? selected : null,
      coverage: selectedCoverage,
    });
  }, [referenceKey]);
  const spatialProjection = useMemo(
    () => spatialOverview(data, variableId, "value", selected, usableOnly, selectedCoverageSites(data, selectedPattern, selectedCoverage, scope?.group ? selected : undefined), scope),
    [data, variableId, selected, usableOnly, selectedPattern, selectedCoverage, scope],
  );
  const points = spatialProjection.points;
  const coverage = variableId
    ? explorationCoverage(rows, name(variableId), data.topology.languages)
    : commonSpatialCoverage(data.topology, sites);
  const mapObjectKeys = (keys: string[]) => [
    ...new Set(
      keys.flatMap((key) => spatialProjection.pointObjects.get(key) ?? []),
    ),
  ];
  const map = (
    <div className="domain-map">
      <FrozenRecordMap
        points={points}
        selectionMode={mapSelectionMode}
        areaUnitLabel={spatialProjection.areaUnitLabel}
        areaWeightLabel={spatialProjection.areaWeightLabel}
        label={value.title}
        viewport={viewport}
        onViewport={setViewport}
        onChoose={(key) => choose(mapObjectKeys([key]))}
        onSelection={(keys, operation) =>
          choose(mapObjectKeys(keys), operation)
        }
      />
    </div>
  );
  const tree = (
    <ExplorationTopology
      topology={spatialProjection.topology}
      languageColorSegments={spatialProjection.languageColorSegments}
      measurements={data}
      measurementId={variableId}
      selectedObjects={selected}
      onObjectSelection={choose}
      name={name}
      onInspectLanguage={(key) => {
        choose([key]);
        setInspectedLanguage(key);
      }}
      coverage={coverage}
      highlightedLanguageIds={data.topology.languages
        .filter(
          (language) =>
            selected.includes(language.object_key) ||
            sites.some(
              (site) =>
                site.language_key === language.object_key &&
                site.object_keys.some((key) => selected.includes(key)),
            ),
        )
        .map((language) => language.language_id)}
      onSelection={(selection, operation, mapMode) => {
        choose(
          data.topology.languages
            .filter((language) =>
              selection.languageIds.includes(language.language_id),
            )
            .map((language) => language.object_key),
          operation,
          mapMode,
        );
        if (operation === "replace") setSelectionName(selection.label);
      }}
    />
  );
  const selectionBar = (!!selected.length || selectedCoverage || selectedPattern != null) && (
    <div className="domain-selection">
      <CiteSelection
        researchId={value.research_id}
        reference={currentSelection}
        summary={selectionLabel ?? `所选原对象 ${selected.length} 个`}
      />
      <button onClick={() => choose([])}>清除选择</button>
      <button
        onClick={() => {
          setMemberPage(0);
          setMembersOpen(true);
        }}
      >
        查看所选成员
      </button>
      {(view === "missing" || view === "sample") && (
        <>
          <button onClick={() => showView("map")}>在地图中查看</button>
          <button onClick={() => showView("phylogeny")}>在谱系中查看</button>
        </>
      )}
      {data.descriptive.basis === "language_equal_paired" &&
        selectedLanguages.length === 1 && (
          <button
            onClick={() =>
              setInspectedLanguage(selectedLanguages[0].object_key)
            }
          >
            查看社会对应
          </button>
        )}
    </div>
  );
  return (
    <section
      className={
        spatial ? "domain-visualization domain-spatial" : "domain-visualization"
      }
      onMouseDownCapture={e => dragSelectedMark(e, value.research_id, selected.length || selectedCoverage || selectedPattern ? currentSelection : null)}
      aria-label="领域视图"
    >
      <header>
        <h3 className="scientific-reading-title">
          <ResearchElement researchId={value.research_id} reference={reference} label={value.title} />
        </h3>
        <nav aria-label="领域阅读方式">
          {(Object.keys(viewNames) as DomainView[]).map((key) => (
            <button
              key={key}
              aria-pressed={view === key}
              onClick={() => showView(key)}
            >
              {viewNames[key]}
            </button>
          ))}
          {data.descriptive.sample_ref && (view === "missing" || view === "sample") && (
            <button className="text-button domain-audit" onClick={()=>setAudit(selectedSampleReading(data,selectedPattern,selectedCoverage,scope?.group ? selected : undefined))}>
              {selectedPattern || selectedCoverage ? "核查所选记录" : "核查缺口与分布"}
            </button>
          )}
        </nav>
      </header>
      {audit && data.descriptive.sample_ref && <CommonSampleDialog research={value.research_id}
        sampleRef={data.descriptive.sample_ref} paired={data.descriptive.basis === "language_equal_paired"} focus={audit} close={()=>setAudit(undefined)}/>}
      {spatial && (
        <div className={view === "linked" && data.topology.languages.length > 0 ? "domain-linked" : "domain-single"}>
          {view !== "phylogeny" && map}
          {view !== "map" && data.topology.languages.length > 0 && tree}
          <div className="spatial-canvas-overlay">
            {selectionBar}
            <div className="spatial-canvas-controls">
              {spatialProjection.scopeLabel && <small>{spatialProjection.scopeLabel}</small>}
              <label className="spatial-usable-only" title="仅显示当前读法下可用的记录"><input type="checkbox" checked={usableOnly} onChange={event => setUsableOnly(event.target.checked)} />隐藏缺失值</label>
              <select
                aria-label="地图与谱系观察测量"
                value={material?.id ?? "__common__"}
                title={material?.name ?? "整组共同可用"}
                onChange={(event) =>
                  setObservationMaterialId(event.target.value)
                }
              >
                <option value="__common__">整组共同可用</option>
                {value.materials.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </div>
            <SpatialReadingLegend
              usableOnly={usableOnly}
              data={data}
              variableId={variableId}
              mode={variableId ? "value" : "availability"}
            />
          </div>
        </div>
      )}
      {view === "missing" && (
        <ExplorationDescription
          value={data.descriptive}
          name={name}
          mode="missing"
          patternContext={{observations:data.observations, scope, change: (pattern, next, keys) => {
            choose(keys);
            setScope(next);
            setSelectedPattern(pattern);
          }}}
          selectedPattern={selectedPattern}
          selectedObjects={selected}
          selectedCoverage={selectedCoverage}
          onCoverageSelection={chooseCoverage}
          observationUnit={(id) =>
            data.variables.find((v) => explorationColumnId(v) === id)?.unit
          }
          onCommonSelection={() => {
            choose(
              sites
                .filter((s) => s.common_usable === true)
                .flatMap((s) => s.object_keys),
            );
            setSelectedPattern({});
          }}
          onPatternSelection={(reasons) => {
            choose(explorationPatternObjects(sites, reasons));
            setSelectedPattern(reasons);
          }}
        />
      )}
      {view === "sample" && (
        <section aria-label="样本对象">
          {view === "sample" && (
            <p>
              共同可用：{data.descriptive.language_count} 种语言 ·{" "}
              {data.descriptive.society_count} 个社会 ·{" "}
              {data.descriptive.contribution_count} 条贡献
            </p>
          )}
          <div className="domain-groups">
            <button onClick={() => choose(objects.map((r) => r.object_key))}>
              全部原对象 · {objects.length}
            </button>
            {([true, false, null, "excluded"] as const).map((status) => (
              <button
                key={String(status)}
                onClick={() =>
                  choose(
                    sites
                      .filter((s) =>
                        status === "excluded"
                          ? selectionExcludedSite(s)
                          : s.common_usable === status &&
                            !selectionExcludedSite(s),
                      )
                      .flatMap((s) => s.object_keys),
                  )
                }
              >
                {status === "excluded"
                  ? "未纳入"
                  : status === true
                    ? "共同可用"
                    : status === false
                      ? "未共同可用"
                      : "未确定"}{" "}
                ·{" "}
                {
                  sites.filter((s) =>
                    status === "excluded"
                      ? selectionExcludedSite(s)
                      : s.common_usable === status && !selectionExcludedSite(s),
                  ).length
                }{" "}
                候选项
              </button>
            ))}
          </div>
          <GroupCoverageView
            value={data.descriptive}
            name={name}
            mode="sample"
            selectedObjects={selected}
            selectedCoverage={selectedCoverage}
            onSelection={chooseCoverage}
          />
          <details>
            <summary>原观察与状态 · {data.observations.length} 条</summary>
            <table>
              <thead>
                <tr>
                  <th>原对象</th>
                  <th>变量</th>
                  <th>状态</th>
                  <th>取值</th>
                </tr>
              </thead>
              <tbody>
                {data.observations
                  .slice(page * 30, page * 30 + 30)
                  .map((r, index) => (
                    <tr
                      key={`${explorationColumnId(r)}:${r.object_key}:${index}`}
                      aria-selected={selected.includes(r.object_key)}
                    >
                      <td>
                        <button
                          aria-pressed={selected.includes(r.object_key)}
                          onClick={(event) =>
                            choose(
                              [r.object_key],
                              event.shiftKey || event.ctrlKey || event.metaKey
                                ? "toggle"
                                : "replace",
                            )
                          }
                        >
                          {r.name ?? r.object_id}
                        </button>
                      </td>
                      <td>{name(explorationColumnId(r))}</td>
                      <td>
                        {r.unit_observation_count === 1 &&
                        r.unit_usable &&
                        r.selection_eligible === false
                          ? "未纳入"
                          : (availabilityLabel[r.status] ?? r.status)}
                        {r.transform_reason && ` · ${r.transform_reason}`}
                      </td>
                      <td>
                        {continuousIds.has(explorationColumnId(r))
                          ? formatNumericText(String(r.value ?? "—"))
                          : String(r.value ?? "—")}
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
            {data.observations.length > 30 && (
              <div>
                <button disabled={!page} onClick={() => setPage(page - 1)}>
                  上一页
                </button>{" "}
                {page + 1}/{Math.ceil(data.observations.length / 30)}{" "}
                <button
                  disabled={(page + 1) * 30 >= data.observations.length}
                  onClick={() => setPage(page + 1)}
                >
                  下一页
                </button>
              </div>
            )}
          </details>
        </section>
      )}
      {!spatial && selectionBar}
      {membersOpen && (
        <Modal
          title="所选成员"
          close={() => setMembersOpen(false)}
          discussionReference={{
            ...reference,
            object_keys: selected,
            coverage: selectedCoverage,
          }}
        >
          <p>
            {
              selectedMembers.filter(
                (item) => item.unit === "original_language_record",
              ).length
            }{" "}
            种原语言 ·{" "}
            {
              selectedMembers.filter(
                (item) => item.unit === "original_society_record",
              ).length
            }{" "}
            个原社会
          </p>
          {selectedMembers.length < selected.length && (
            <p>
              另有 {selected.length - selectedMembers.length}{" "}
              个所选对象未提供名称资料，原选择保持不变。
            </p>
          )}
          <table className="domain-member-table">
            <thead>
              <tr>
                <th>原对象</th>
                <th>单位</th>
                <th>语系／Area</th>
              </tr>
            </thead>
            <tbody>
              {selectedMembers
                .slice(memberPageIndex * 30, memberPageIndex * 30 + 30)
                .map((item) => (
                  <tr key={item.object_key}>
                    <td>{item.name ?? item.object_id}</td>
                    <td>
                      {item.unit === "original_language_record"
                        ? "语言"
                        : "社会"}
                    </td>
                    <td>
                      {item.unit === "original_language_record"
                        ? (item.family_name ?? "未知语系")
                        : (item.society_area ?? "未知 Area")}
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
          {selectedMembers.length > 30 && (
            <nav aria-label="所选成员分页">
              <button
                disabled={memberPageIndex === 0}
                onClick={() => setMemberPage(memberPageIndex - 1)}
              >
                上一页
              </button>
              <span>
                {memberPageIndex + 1} / {Math.ceil(selectedMembers.length / 30)}
              </span>
              <button
                disabled={(memberPageIndex + 1) * 30 >= selectedMembers.length}
                onClick={() => setMemberPage(memberPageIndex + 1)}
              >
                下一页
              </button>
            </nav>
          )}
        </Modal>
      )}
      {inspectedLanguage && (
        <Modal
          title="语言与社会对应"
          close={() => setInspectedLanguage(null)}
          layout="reading"
          className="research-detail-window"
          discussionReference={{
            ...reference,
            object_keys: selected.length ? selected : [inspectedLanguage],
          }}
        >
          <ResearchElement
            researchId={value.research_id}
            reference={{
              ...reference,
              object_keys: selected.length ? selected : [inspectedLanguage],
            }}
            label={
              objects
                .filter((r) => selected.includes(r.object_key))
                .map((r) => r.name ?? r.object_id)
                .join(" · ") ||
              data.observations.find((r) => r.object_key === inspectedLanguage)
                ?.name ||
              "当前语言对应"
            }
            detail="拖入讨论"
          />
          <CorrespondenceDetails
            value={value}
            languageKey={inspectedLanguage}
            selected={selected}
            onSelection={choose}
            name={name}
          />
        </Modal>
      )}
    </section>
  );
}
