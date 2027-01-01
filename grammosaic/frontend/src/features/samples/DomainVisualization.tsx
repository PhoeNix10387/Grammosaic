import { columnMembers } from "./explorationMembers";
import { explorationColumnId } from "./explorationColumns";
import { formatNumericText } from "../../shared/formatNumber";
import { Fragment, useEffect, useLayoutEffect, useMemo, useState } from "react";
import {
  visualizationsApi,
  type VisualizationDrawing as Visualization,
  type DomainView,
  type VisualizationReference,
} from "../../shared/api/visualizations";
import { CiteSelection, dragSelectedMark, ResearchElement } from "../../shared/ResearchElement";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useSavedObservations, VisualizationMember } from "./VisualizationMember";
import { Modal } from "../../shared/Modal";
import { ReadingTable } from "../../shared/ReadingTable";
import { CorrespondenceLens } from "./CorrespondenceLens";
import { FrozenRecordMap } from "./FrozenRecordMap";
import { readerPlaceKey, useReaderControls } from "../../shared/readerPlace";
import { useSpatialDisplay } from "./spatialPlace";
import { CommonSampleDialog } from "./CommonSampleDialog";
import { selectedSampleReading, selectedCoverageSites, selectionObjects, spatialOverview } from "./spatialOverview";
import { labelColumns, patternDimensions, patternFocus, type MissingScope } from "./patternComparison";
import { ExplorationTopology } from "./ExplorationTopology";
import { ExplorationDescription } from "./ExplorationDescription";
import {
  GroupCoverageView,
} from "./GroupCoverageView";
import { coverageSelectionLabel, type GroupCoverageSelection } from "./coverageSelection";
import { domainViews as viewNames } from "./readingLabels";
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
import { availabilityLabel, languageEntries } from "./sampleReasons";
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
  const read = useSavedObservations(value, languageKey);
  if (!read.value) return <ReadFeedback label="所选语言与社会的原观察" {...read} />;
  return (
    <CorrespondenceLens
      data={{ ...value.data, observations: read.value }}
      languageKey={languageKey}
      selected={selected}
      onSelection={onSelection}
      name={name}
    />
  );
}

type ReadingProps = {
  opening?: VisualizationReference;
  onSelection?: (keys: string[]) => void;
  onReference?: (reference: VisualizationReference | null) => void;
};

export function DomainVisualizationReading({
  research, id, ...props
}: ReadingProps & { research: string; id: string }) {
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
    <DomainVisualization key={id} value={value} {...props} />
  ) : (
    <p role="status">正在读取领域视图…</p>
  );
}

export function DomainVisualization({
  value, opening, onSelection, onReference,
}: ReadingProps & { value: Visualization }) {
  const {
    reading: initialView, observation_material_id: initialObservationMaterialId,
    object_keys: objectKeys, coverage: initialCoverage,
    missing_pattern: initialPattern, missing_scope: initialScope,
    site_indices, selection_mode, matrix_base, selection_label,
  } = opening?.visualization_id === value.id ? opening : {};
  const sampleKey = readerPlaceKey("visualization", value.research_id, value.id,
    value.data.descriptive.sample_ref, value.materials.map(m =>
      [m.id, m.measurement.sha256, m.adoption?.digest, m.scope, m.included_codes]));
  const [{ view, observationMaterialId }, setReading] = useReaderControls<{
    view: DomainView; observationMaterialId: string | null;
  }>("domain:" + sampleKey, {
    view: initialView ?? value.view,
    observationMaterialId: initialObservationMaterialId ?? (initialPattern != null ? "__common__" : null),
  }, initialView == null && initialObservationMaterialId == null && initialPattern == null);
  const [samplePanel, setSamplePanel] = useState<"formation" | ReturnType<typeof selectedSampleReading>>();
  // Endpoints alone may describe several different language–society links.
  // Preserve the cited slice until the reader actually replaces the selection.
  const [original, setOriginal] = useState(true);
  const [selectionName, setSelectionName] = useState<string>();
  const [scope, setScope] = useState(initialScope);
  const openingKeys = selectionObjects(value.data, {
    object_keys: objectKeys, missing_pattern: initialPattern, missing_scope: initialScope,
    coverage: initialCoverage, site_indices,
  }) ?? (objectKeys === undefined ? value.initial_object_keys : null);
  const [selected, setSelected] = useState<string[]>(openingKeys ?? []);
  const [selectedCoverage, setSelectedCoverage] = useState(
    initialCoverage ?? null,
  );
  useEffect(() => {
    setSelected(openingKeys ?? []);
    setOriginal(true);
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
  }, [JSON.stringify([openingKeys, initialCoverage, initialPattern, initialScope, site_indices, selection_mode, matrix_base, selection_label])]);
  const [{page}, setRecords] = useReaderControls("observations:" + sampleKey, {page:0});
  const [expandedKey, setExpandedKey] = useState<string>();
  const [membersOpen, setMembersOpen] = useState(false);
  const [{selection, offset}, setMembers] = useReaderControls("members:" + sampleKey,
    {selection:"", offset:0});
  const memberKey = readerPlaceKey(selected);
  const memberPage = selection === memberKey ? offset : 0;
  const setMemberPage = (offset: number) => {
    setExpandedKey(undefined);
    setMembers({selection: memberKey, offset});
  };
  const [inspectedLanguage, setInspectedLanguage] = useState<string | null>(
    null,
  );
  const [selectedPattern, setSelectedPattern] = useState<Record<
    string,
    string
  > | null>(initialPattern ?? null);
  const data = value.data;
  const columns = useMemo(() => columnMembers(data), [data]);
  const [{onlySelected}, setFilter] = useReaderControls("recordFilter:" + sampleKey, {onlySelected:false});
  const selectedSet = new Set(selected);
  const filter = onlySelected && selectedSet.size > 0;
  const visible = filter ? data.observations.filter(r => selectedSet.has(r.object_key)) : data.observations;
  const visiblePage = Math.min(page, Math.max(0, Math.ceil(visible.length / 30) - 1));
  const sites = data.descriptive.sample_sites ?? [];
  const hasTree = data.topology.languages.length > 0;
  // A saved linked reading keeps its identity even when only its map can be drawn.
  const visibleView = !hasTree && view === "linked" ? "map" : view;
  const showView = (next: DomainView) => {
    if (next === visibleView) return;
    if (
      (view === "missing" || view === "sample") &&
      (next === "map" || next === "phylogeny" || next === "linked")
    ) {
      setReading({ view: next, observationMaterialId: "__common__" });
      revealCommon();
    } else setReading({ view: next });
  };
  const material = value.materials.find(
    (m) => m.id === (observationMaterialId ?? value.color_variable_id),
  );
  const variableId = material
    ? data.query.column_ids
      ? material.id
      : material.measurement.id
    : null;
  const { spatialId, usableOnly, mapSelectionMode, setDisplay, linkSelection, revealCommon } =
    useSpatialDisplay(sampleKey, material?.id, scope, selected);
  const continuousIds = new Set(
    data.descriptive.variables
      .filter((item) => item.kind === "continuous")
      .map((item) => explorationColumnId(item)),
  );
  const spatial = view === "linked" || view === "map" || (view === "phylogeny" && hasTree);
  const objects = useMemo(() => explorationRangeObjects(data.observations, data.topology), [data]);
  const selectedMembers = objects.filter((item) =>
    selectedSet.has(item.object_key),
  );
  const languageRecords = membersOpen ? selectedMembers.filter(
    (item) => item.unit === "original_language_record",
  ).length : 0;
  const societyRecords = membersOpen ? selectedMembers.filter(
    (item) => item.unit === "original_society_record",
  ).length : 0;
  const memberPageIndex = Math.min(
    memberPage,
    Math.max(0, Math.ceil(selectedMembers.length / 30) - 1),
  );
  // A paired society opens its language's correspondence. A tree highlight
  // can additionally come from any selected observation at the same site.
  const linked = new Set(selected);
  const highlighted = new Set(selected);
  for (const site of sites) {
    if (!site.language_key) continue;
    if (site.society_key && selectedSet.has(site.society_key)) linked.add(site.language_key);
    if (spatial && site.object_keys.some(key => selectedSet.has(key))) highlighted.add(site.language_key);
  }
  const selectedLanguages = data.topology.languages.filter(language => linked.has(language.object_key));
  const choose = (
    keys: string[],
    operation: "replace" | "toggle" = "replace",
    mapMode?: "dim" | "isolate",
  ) => {
    setOriginal(false);
    setSelectionName(undefined);
    const next = selectExplorationObjects(selected, keys, operation);
    linkSelection(next, mapMode);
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
  const selectionLabel = original && selection_label ? selection_label : selectedPattern != null ? comparisonName ?? missingPatternLabel(data.descriptive, selectedPattern) : selectedCoverage
    ? coverageSelectionLabel(data.descriptive, selectedCoverage, name)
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
    ...(original && site_indices && {site_indices}),
    ...(original && selection_mode && {selection_mode}),
    ...(original && matrix_base && {matrix_base}),
    ...(selectedCoverage && { coverage: selectedCoverage }),
  };
  const referenceKey = JSON.stringify(currentSelection);
  useLayoutEffect(() => {
    onReference?.({ ...currentSelection, coverage: selectedCoverage });
  }, [referenceKey]);
  const exactSites = useMemo(() => selectedCoverageSites(data, currentSelection), [data, referenceKey]);
  const spatialProjection = useMemo(
    () => spatial && spatialOverview(data, variableId, "value", selected, usableOnly, exactSites, scope),
    [spatial, data, variableId, selected, usableOnly, exactSites, scope],
  );
  const mapObjectKeys = (keys: string[]) => spatialProjection ? [
    ...new Set(
      keys.flatMap((key) => spatialProjection.pointObjects.get(key) ?? []),
    ),
  ] : [];
  const map = spatialProjection && view !== "phylogeny" && (
    <div className="domain-map">
      <FrozenRecordMap
        key={spatialId}
        placeKey={spatialId}
        points={spatialProjection.points}
        selectionMode={mapSelectionMode}
        areaUnitLabel={spatialProjection.areaUnitLabel}
        areaWeightLabel={spatialProjection.areaWeightLabel}
        label={value.title}
        onChoose={(key) => choose(mapObjectKeys([key]))}
        onSelection={(keys, operation) =>
          choose(mapObjectKeys(keys), operation)
        }
      />
    </div>
  );
  const tree = spatialProjection && view !== "map" && hasTree && (
    <ExplorationTopology
      layoutKey={sampleKey}
      placeKey={spatialId}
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
      coverage={variableId
        ? explorationCoverage(data.observations.filter(r => explorationColumnId(r) === variableId), name(variableId), data.topology.languages)
        : commonSpatialCoverage(data.topology, sites)}
      highlightedLanguageIds={data.topology.languages
        .filter(language => highlighted.has(language.object_key))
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
      <small>{currentSelection.selection_mode === "compare" ? "选区与其余样本比较"
        : currentSelection.selection_mode === "selected" ? "只统计所选样本"
        : "仅高亮，统计范围沿用保存时的样本"}
        {currentSelection.matrix_base && "，分母为" +
          ({row: "原表行合计", column: "原表列合计", joint: "原表总计"})[currentSelection.matrix_base]}</small>
      <button onClick={() => choose([])}>清除选择</button>
      {selected.length > 0 && (
        <button onClick={() => setMembersOpen(true)}>查看所选成员</button>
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
          {(Object.keys(viewNames) as DomainView[]).filter(key =>
            hasTree || (key !== "phylogeny" && key !== "linked"),
          ).map((key) => (
            <button
              key={key}
              aria-pressed={visibleView === key}
              onClick={() => showView(key)}
            >
              {viewNames[key]}
            </button>
          ))}
          {data.descriptive.sample_ref && (view === "missing" || view === "sample") && (
            <>
              <button className="text-button" onClick={() => setSamplePanel("formation")}>
                查看样本形成
              </button>
              <button className="text-button domain-audit" onClick={() => setSamplePanel(selectedSampleReading(data, currentSelection))}>
                {selected.length || selectedPattern || selectedCoverage ? "核查所选记录" : "核查缺口与分布"}
              </button>
            </>
          )}
        </nav>
      </header>
      {samplePanel && data.descriptive.sample_ref && (
        <CommonSampleDialog
          research={value.research_id}
          sampleRef={data.descriptive.sample_ref}
          paired={data.descriptive.basis === "language_equal_paired"}
          startWithFormation={samplePanel === "formation"}
          focus={samplePanel === "formation" ? undefined : samplePanel}
          close={() => setSamplePanel(undefined)}
        />
      )}
      {view === "phylogeny" && !hasTree && <p role="status">保存的样本中没有可绘制谱系的语言条目。</p>}
      {spatialProjection && (
        <div className={visibleView === "linked" ? "domain-linked" : "domain-single"}>
          {map}
          {tree}
          <div className="spatial-canvas-overlay">
            {selectionBar}
            <div className="spatial-canvas-controls">
              {spatialProjection.scopeLabel && <small>{spatialProjection.scopeLabel}</small>}
              <label className="spatial-usable-only" title="仅显示当前读法下可用的记录"><input type="checkbox" checked={usableOnly} onChange={event => setDisplay({ usableOnly: event.target.checked })} />隐藏缺失值</label>
              <select
                aria-label="地图与谱系观察测量"
                value={material?.id ?? "__common__"}
                title={material?.name ?? "整组共同可用"}
                onChange={(event) =>
                  setReading({ observationMaterialId: event.target.value })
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
              hasTree={!!tree}
              unlocatedSites={map ? spatialProjection.unlocatedSites : 0}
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
          members={columns}
          onObjectSelection={choose}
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
          <p>
            共同可用：
            {data.descriptive.basis === "language_equal_paired"
              ? `${languageEntries(data.descriptive.language_count)}，${data.descriptive.society_count} 个社会，${data.descriptive.contribution_count} 条配对`
              : data.descriptive.basis === "society_equal"
                ? `${data.descriptive.society_count} 个社会`
                : languageEntries(data.descriptive.language_count)}
          </p>
          <div className="domain-groups">
            {objects.length > 0 && (
              <button onClick={() => choose(objects.map((r) => r.object_key))}>
                全部原对象 · {objects.length}
              </button>
            )}
            {([[true, "共同可用"], [false, "未共同可用"], [null, "未确定"], ["excluded", "未纳入"]] as const)
              .map(([status, label]) => {
                const candidates = sites.filter(site => selectionExcludedSite(site)
                  ? status === "excluded" : site.common_usable === status);
                const count = `${label} · ${candidates.length} 候选项`;
                return candidates.length > 0
                  ? <button key={label} onClick={() => choose(candidates.flatMap(site => site.object_keys))}>{count}</button>
                  : <span key={label}>{count}</span>;
              })}
          </div>
          <GroupCoverageView
            value={data.descriptive}
            name={name}
            mode="sample"
            selectedObjects={selected}
            selectedCoverage={selectedCoverage}
            onSelection={chooseCoverage}
          />
          {data.observations.length > 0 && <details>
            <summary>原观察与状态 · {data.observations.length} 条</summary>
            <label><input type="checkbox" checked={filter} disabled={!selectedSet.size}
              onChange={e => {setFilter({onlySelected:e.target.checked}); setRecords({page:0});}} />
              仅所选对象（限本表）</label>
            {filter && <span>　{visible.length} 行</span>}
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
                {visible
                  .slice(visiblePage * 30, visiblePage * 30 + 30)
                  .map((r, index) => (
                    <tr
                      key={`${explorationColumnId(r)}:${r.object_key}:${index}`}
                      aria-selected={selectedSet.has(r.object_key)}
                    >
                      <td>
                        <button
                          aria-pressed={selectedSet.has(r.object_key)}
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
            {visible.length > 30 && (
              <div>
                <button disabled={!visiblePage} onClick={() => setRecords({page: visiblePage - 1})}>
                  上一页
                </button>{" "}
                {visiblePage + 1}/{Math.ceil(visible.length / 30)}{" "}
                <button
                  disabled={(visiblePage + 1) * 30 >= visible.length}
                  onClick={() => setRecords({page: visiblePage + 1})}
                >
                  下一页
                </button>
              </div>
            )}
          </details>}
        </section>
      )}
      {!spatial && selectionBar}
      {membersOpen && (
        <Modal
          title="所选成员"
          close={() => { setMembersOpen(false); setExpandedKey(undefined); }}
          layout="reading"
          className="research-detail-window domain-members"
          discussionReference={currentSelection}
          footer={selectedMembers.length > 30 && (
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
        >
          {selectionLabel && (selectedCoverage || selectedPattern) && (
            <p>{selectionLabel}。同一对象可对应多条来源记录。</p>
          )}
          <p>
            {[
              languageRecords ? languageRecords + " 条语言记录" : "",
              societyRecords ? societyRecords + " 条社会记录" : "",
            ].filter(Boolean).join("，")}
          </p>
          {selectedMembers.length < selected.length && (
            <p>
              另有 {selected.length - selectedMembers.length}{" "}
              个所选对象未提供名称资料，原选择保持不变。
            </p>
          )}
          <ReadingTable className="domain-member-table" page={memberPageIndex} label="选区关联的来源记录">
            <thead>
              <tr>
                <th>名称与原记录</th>
                <th>来源记录标识</th>
                <th>单位</th>
                <th>语系／Area</th>
              </tr>
            </thead>
            <tbody>
              {selectedMembers
                .slice(memberPageIndex * 30, memberPageIndex * 30 + 30)
                .map((item) => (
                  <Fragment key={item.object_key}>
                    <tr>
                      <td>
                        <button type="button" className="text-button" aria-expanded={expandedKey === item.object_key}
                          title="查看来源记录" onClick={() => setExpandedKey(key =>
                            key === item.object_key ? undefined : item.object_key)}>
                          {item.name ?? item.object_id}
                        </button>
                      </td>
                      <td><code>{item.object_key}</code></td>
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
                    {expandedKey === item.object_key && (
                      <tr><td colSpan={4}><VisualizationMember value={value} objectKey={item.object_key} /></td></tr>
                    )}
                  </Fragment>
                ))}
            </tbody>
          </ReadingTable>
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
                .filter((r) => selectedSet.has(r.object_key))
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
