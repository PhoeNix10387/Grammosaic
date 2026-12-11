import { availabilityLabel } from "./sampleReasons";
import { FrozenPreparationMeasurement } from "./FrozenPreparationMeasurement";
import { formatNumber, formatNumericText } from "../../shared/formatNumber";
import { ResearchElement } from "../../shared/ResearchElement";
import { Icon } from "../../shared/Icon";
import { useEffect, useRef, useState } from "react";
import type { components } from "../../shared/api/generated";
import { wide } from "../../shared/api/wide";
import { ApiError } from "../../shared/api/client";
import { frozenRead } from "../../shared/api/frozenReviews";
import { checkFrozenIdentity, useFrozenOptions } from "./useFrozenOptions";
import {
  FrozenRecordMap,
  worldViewport,
  type RecordMapPoint,
} from "./FrozenRecordMap";
import {
  availabilityColors,
  categoryColor,
  sequentialColor,
} from "../../shared/scientificVisuals";
import { CountBar } from "./CountBar";
import { VariableRoleCards } from "./VariableRoleCards";
import { ClassificationForest } from "./ClassificationForest";
import { useClassificationTopology } from "./useClassificationTopology";
import { PreparationSource } from "../results/PreparationSource";
import {
  languageInclusionLabel,
  wideSites,
  wideSiteCoordinates,
  wideSiteValue,
  wideText,
  type WideRow,
} from "./wideMap";
import "./member-explorer.css";
import "./wide-preparation.css";

type S = components["schemas"];
type PreparationOverviewProps = {
  researchId: string;
  preparation: S["PreparationOut"];
  names?: Record<string, string>;
  specification?: S["Specification"];
  initialWideRead?: S["WidePageRequest-Output"];
  presentation?: "default" | "map";
};
type State = {
  key: string;
  loading: boolean;
  error: string;
  schema?: S["OwnedWideSchema"]["value"];
  summary?: S["WideSummary"];
  availability?: S["ValueAvailabilityReview"];
  rows?: WideRow[];
};
type Facet = "all" | "no_pair" | "common" | "incomplete" | "unknown";
const setKey = (values?: string[] | null) =>
  values == null ? null : [...new Set(values)].sort();
const scopeKey = (query: S["WideQuery-Output"]) =>
  JSON.stringify([
    setKey(query.scope?.family_roots),
    setKey(query.scope?.society_areas),
    setKey(query.scope?.excluded_family_roots),
    setKey(query.scope?.excluded_society_areas),
    setKey(query.scope?.glottocodes),
  ]);
const records = (value: unknown): Record<string, unknown>[] =>
  Array.isArray(value)
    ? value.filter(
        (v) => v !== null && typeof v === "object" && !Array.isArray(v),
      )
    : [];
const number = (value: unknown) =>
  typeof value === "number" && Number.isFinite(value) ? value : null;

/** Read one complete owned map scope; member table pages are presentation only. */
export function WidePreparationOverview({
  researchId,
  preparation,
  names = {},
  specification,
  initialWideRead,
  presentation = "default",
}: PreparationOverviewProps) {
  const [definitionVariable, setDefinitionVariable] = useState<string | null>(
    null,
  );
  const initial = (): S["WideQuery-Output"] => ({
    variable_ids: specification
      ? [specification.y_id, ...specification.terms.map((t) => t.variable_id)]
      : preparation.input.variables,
    scope: { family_roots: null, society_areas: null },
  });
  const identity = JSON.stringify([
    researchId,
    preparation.id,
    preparation.generation,
    preparation.source_preparation_id,
    preparation.preparation_id,
    specification,
  ]);
  const [query, setQuery] = useState(() => initialWideRead?.query ?? initial());
  const [reload, setReload] = useState(0);
  const [state, setState] = useState<State>({
    key: "",
    loading: false,
    error: "",
  });
  const [viewport, setViewport] = useState(worldViewport);
  const [colorBy, setColorBy] = useState("family");
  const [hide, setHide] = useState(false);
  const [facet, setFacet] = useState<Facet>("all");
  const [selected, setSelected] = useState<string | null>(null);
  const [selectedSites, setSelectedSites] = useState<string[]>([]);
  const [treeOpened, setTreeOpened] = useState(false);
  const [panel, setPanel] = useState<"missing" | "tree" | "source" | null>(
    "missing",
  );
  const [offset, setOffset] = useState(initialWideRead?.offset ?? 0);
  const [downloadError, setDownloadError] = useState("");
  const [downloading, setDownloading] = useState(false);
  const inFlight = useRef(false),
    downloadBusy = useRef(false);
  const sourceTrigger = useRef<HTMLElement | SVGElement | null>(null);
  const sourceReturnPanel = useRef<"missing" | "tree">("missing");
  const stage = useRef<HTMLDivElement>(null);
  const {
    options,
    loading: optionsLoading,
    error: optionsError,
    retry: retryOptions,
  } = useFrozenOptions(researchId, preparation);
  const key = JSON.stringify([identity, query]);
  const visible =
    state.key === key ? state : ({ key, loading: true, error: "" } as State);
  const classification = useClassificationTopology(
    researchId,
    preparation,
    query,
    treeOpened && !!visible.rows,
  );
  useEffect(() => {
    setQuery(initialWideRead?.query ?? initial());
    setViewport(worldViewport());
    setSelected(null);
    setSelectedSites([]);
    setOffset(initialWideRead?.offset ?? 0);
    setFacet("all");
  }, [identity]);
  useEffect(() => {
    const abort = new AbortController();
    inFlight.current = true;
    setState({ key, loading: true, error: "" });
    const read = { ...frozenRead(preparation), query };
    const requested =
      query.variable_ids == null
        ? preparation.input.variables
        : query.variable_ids;
    const ids = setKey([preparation.input.response_variable_id, ...requested]);
    const checkQuery = (actual: S["WideQuery-Output"]) => {
      if (
        JSON.stringify(setKey(actual.variable_ids)) !== JSON.stringify(ids) ||
        scopeKey(actual) !== scopeKey(query)
      )
        throw new ApiError(409, "单宽表响应不属于原查看范围。");
    };
    void wide
      .overview(
        researchId,
        preparation.id,
        { ...read, specification: specification ?? null },
        abort.signal,
      )
      .then((overview) => {
        checkFrozenIdentity(preparation, overview);
        const {
          schema_value: schema,
          summary,
          availability,
          rows,
        } = overview.value;
        checkFrozenIdentity(preparation, overview, availability.binding);
        checkQuery(summary.query);
        checkQuery(availability.query);
        if (
          schema.preparation_id !== preparation.preparation_id ||
          schema.response_variable_id !==
            preparation.input.response_variable_id ||
          summary.preparation_id !== preparation.preparation_id ||
          availability.response_variable_id !==
            preparation.input.response_variable_id
        )
          throw new ApiError(409, "单宽表与原准备内容不匹配。");
        const seen = new Set<string>();
        for (const row of rows) {
          const id = wideText(row.row_id);
          if (!id || seen.has(id))
            throw new ApiError(409, "单宽表行身份缺失或重复。");
          seen.add(id);
        }
        if (rows.length !== summary.wide_rows)
          throw new ApiError(409, "单宽表范围尚未完整读取。");
        wideSites(rows, availability);
        if (!abort.signal.aborted)
          setState({
            key,
            loading: false,
            error: "",
            schema,
            summary,
            availability,
            rows,
          });
      })
      .catch((error: unknown) => {
        if (!abort.signal.aborted)
          setState({
            key,
            loading: false,
            error:
              error instanceof Error
                ? error.message
                : "单宽表读取失败，请重试。",
          });
      })
      .finally(() => {
        if (!abort.signal.aborted) inFlight.current = false;
      });
    return () => {
      abort.abort();
      inFlight.current = false;
    };
  }, [key, reload]);
  const changeQuery = (next: S["WideQuery-Output"]) => {
    setQuery(next);
    setSelected(null);
    setSelectedSites([]);
    setFacet("all");
    setOffset(0);
    if (panel === "source") setPanel(sourceReturnPanel.current);
  };
  const availability = visible.availability,
    summary = visible.summary;
  const sites =
    visible.rows && availability ? wideSites(visible.rows, availability) : [];
  const selectedRows = sites
    .filter((site) => selectedSites.includes(site.key))
    .flatMap((site) => site.rows.map((row) => wideText(row.row_id)));
  const active = sites.find((s) => s.key === selected);
  const highlightedIds = selectedSites.length
    ? [
        ...new Set(
          sites
            .filter((s) => selectedSites.includes(s.key))
            .map((s) => s.languageId),
        ),
      ]
    : null;
  const selectSites = (
    keys: string[],
    operation: "replace" | "toggle" = "replace",
  ) => {
    const unique = [...new Set(keys)];
    setSelectedSites((current) =>
      operation === "replace"
        ? unique
        : unique.every((key) => current.includes(key))
          ? current.filter((key) => !unique.includes(key))
          : [...new Set([...current, ...unique])],
    );
  };
  const selectLanguages = (
    ids: string[],
    operation: "replace" | "toggle" = "replace",
  ) =>
    selectSites(
      sites
        .filter((site) => ids.includes(site.languageId))
        .map((site) => site.key),
      operation,
    );
  const treeCoverage = availability
    ? {
        label: "共同可用（语言）",
        byLanguage: new Map(
          availability.languages.map((language) => [
            language.language_id,
            language.common_usable === true
              ? ("usable" as const)
              : language.common_usable === false
                ? ("unavailable" as const)
                : ("unresolved" as const),
          ]),
        ),
      }
    : undefined;
  const highlighted = new Set(highlightedIds ?? []);
  const matches = (s: (typeof sites)[number]) =>
    facet === "all" ||
    (facet === "no_pair"
      ? s.societyId === null
      : facet === "common"
        ? s.pair.common_usable === true
        : facet === "incomplete"
          ? s.pair.common_usable === false
          : s.pair.common_usable === null);
  const colorVariable = colorBy.startsWith("variable:") ? colorBy.slice(9) : "";
  const isContinuousVariable = (id: string) =>
    availability?.variables.find((v) => v.variable_id === id)
      ?.source_declared_type === "continuous" ||
    (specification?.terms.some(
      (t) => t.variable_id === id && t.kind === "continuous",
    ) ??
      false);
  const isContinuous = isContinuousVariable(colorVariable);
  const values = new Map(
    sites.map((s) => [
      s.key,
      wideSiteValue(s, colorVariable, options?.codes ?? [], isContinuous),
    ]),
  );
  const numericValues = isContinuous
    ? [...values.values()].flatMap((v) =>
        v.value === undefined ? [] : [v.value],
      )
    : [];
  const min = numericValues.length ? Math.min(...numericValues) : undefined,
    max = numericValues.length ? Math.max(...numericValues) : undefined;
  const points: RecordMapPoint[] = sites.flatMap((s) => {
    if (hide && s.pair.contribution_eligible === false) return [];
    const coordinates = wideSiteCoordinates(s);
    if (!coordinates) return [];
    const row = s.rows[0];
    const observation = values.get(s.key)!;
    const group =
      colorBy === "family"
        ? wideText(row.family_root)
        : colorBy === "area"
          ? wideText(row.society_area)
          : undefined;
    const color =
      group !== undefined
        ? group
          ? categoryColor(group, colorBy)
          : availabilityColors.unresolved
        : observation.state !== "usable"
          ? availabilityColors[observation.state]
          : isContinuous
            ? observation.value !== undefined &&
              min !== undefined &&
              max !== undefined
              ? sequentialColor(observation.value, min, max)
              : availabilityColors.unresolved
            : categoryColor(observation.code, colorVariable);
    return [
      {
        key: s.key,
        name: `${wideText(row.language_name) || s.languageId}${s.societyId ? ` → ${wideText(row.society_name) || s.societyId}` : " · 无社会连接"}`,
        role: "language",
        ...coordinates,
        state: s.language.inclusion,
        stateLabel: colorVariable
          ? `${observation.label} · ${languageInclusionLabel[s.language.inclusion]}`
          : languageInclusionLabel[s.language.inclusion],
        selected: selectedSites.includes(s.key),
        muted:
          !matches(s) ||
          (highlightedIds !== null && !highlighted.has(s.languageId)),
        color,
        sector: s.fraction,
        eligible:
          s.pair.contribution_eligible === true
            ? "yes"
            : s.pair.contribution_eligible === false
              ? "no"
              : "unknown",
      },
    ];
  });
  const matchingRows = new Set(
    sites
      .filter(matches)
      .flatMap((s) => s.rows.map((row) => wideText(row.row_id))),
  );
  const filteredRows =
    visible.rows?.filter((row) => matchingRows.has(wideText(row.row_id))) ?? [];
  const detailLimit = initialWideRead?.limit ?? 50;
  const unlocated = sites.filter((site) => !wideSiteCoordinates(site)).length;
  const mapHidden = hide
    ? sites.filter(
        (site) =>
          site.pair.contribution_eligible === false &&
          !!wideSiteCoordinates(site),
      ).length
    : 0;
  const detailOffset = Math.min(
    offset,
    Math.max(
      0,
      Math.floor((filteredRows.length - 1) / detailLimit) * detailLimit,
    ),
  );
  const choose = (
    site: string,
    trigger?: HTMLElement | SVGElement,
    operation?: "replace" | "toggle",
  ) => {
    sourceTrigger.current =
      trigger ??
      (document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null);
    if (panel !== "source")
      sourceReturnPanel.current = panel === "tree" ? "tree" : "missing";
    const member = sites.find((s) => s.key === site);
    if (member) selectLanguages([member.languageId], operation);
    setSelected(site);
    setPanel("source");
  };
  const closeSource = () => {
    setPanel(sourceReturnPanel.current);
    sourceTrigger.current?.isConnected && sourceTrigger.current.focus();
  };
  const groupLabel = (dimension: string, value: string) =>
    options?.groups.find((g) => g.dimension === dimension && g.key === value)
      ?.label ?? (value === "unknown" ? "未知" : value);
  const download = async () => {
    if (downloadBusy.current) return;
    downloadBusy.current = true;
    setDownloading(true);
    setDownloadError("");
    try {
      const blob = await wide.exportCsv(researchId, preparation.id, {
        ...frozenRead(preparation),
        query,
      });
      const url = URL.createObjectURL(blob),
        a = document.createElement("a");
      a.href = url;
      a.download = `wide-${preparation.preparation_id}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (error) {
      setDownloadError(
        error instanceof Error ? error.message : "读取 CSV 失败。",
      );
    } finally {
      downloadBusy.current = false;
      setDownloading(false);
    }
  };
  return (
    <section
      className="frozen-overview wide-preparation"
      aria-label="单宽表资料概览"
    >
      {presentation !== "map" && <h2>资料概览</h2>}
      {presentation !== "map" && (
        <details>
          <summary>变量角色与原编码</summary>
          <VariableRoleCards
            variables={preparation.input.variables}
            response={preparation.input.response_variable_id}
            names={names}
            codes={options?.codes}
            openDefinition={setDefinitionVariable}
          />
        </details>
      )}
      {definitionVariable && (
        <FrozenPreparationMeasurement
          research={researchId}
          preparation={preparation}
          variable={definitionVariable}
          close={() => setDefinitionVariable(null)}
        />
      )}
      {optionsLoading && !visible.loading && (
        <p role="status">读取原代码与组标签…</p>
      )}
      {optionsError && (
        <p role="alert">
          {optionsError}
          <button onClick={retryOptions}>重试读取选项</button>
        </p>
      )}
      {visible.loading && (
        <p role="status">正在读取当前范围的地图与资料摘要…</p>
      )}
      {visible.error && (
        <p role="alert">
          {visible.error}
          <button
            disabled={visible.loading}
            onClick={() => {
              if (inFlight.current) return;
              inFlight.current = true;
              setReload((v) => v + 1);
            }}
          >
            重试读取概览
          </button>
        </p>
      )}
      {summary && availability && visible.rows && (
        <>
          <div className="member-explorer-heading">
            {visible.summary && (
              <ResearchElement
                researchId={researchId}
                label="当前资料范围"
                reference={{
                  kind: "wide",
                  preparation_job_id: preparation.id,
                  read: {
                    ...frozenRead(preparation),
                    query: visible.summary!.query,
                    offset: detailOffset,
                    limit: detailLimit,
                  },
                }}
              />
            )}

            <span>
              资料覆盖：{summary.languages.toLocaleString()} 种语言 ·{" "}
              {summary.societies.toLocaleString()} 个社会
            </span>
            <details className="wide-scope-summary" aria-label="共同查看范围">
              <summary>
                范围与计数 · {points.length} 个地图位置 · {unlocated} 个无坐标
              </summary>
              <p>
                语系：
                {query.scope?.family_roots == null
                  ? "全部"
                  : query.scope.family_roots
                      .map((id) => groupLabel("family_roots", id))
                      .join("、") || "空范围"}
                {" · "}社会地区：
                {query.scope?.society_areas == null
                  ? "全部"
                  : query.scope.society_areas
                      .map((id) => groupLabel("society_areas", id))
                      .join("、") || "空范围"}
              </p>
              <p>
                变量：
                {availability.variables
                  .map(
                    (variable) =>
                      names[variable.variable_id] ?? variable.variable_id,
                  )
                  .join("、")}
              </p>
              <dl className="scope-readers">
                <div>
                  <dt>地图</dt>
                  <dd>
                    {points.length} 个可定位记录位置 · {unlocated}{" "}
                    个记录位置缺少坐标
                    {mapHidden > 0 &&
                      ` · ${mapHidden} 个非贡献候选仅在地图隐藏`}
                  </dd>
                </div>
                <div>
                  <dt>谱系树</dt>
                  <dd>
                    当前 {summary.languages}{" "}
                    种结果变量取值有效的语言，包含分类对应未知的记录
                  </dd>
                </div>
                <div>
                  <dt>表格</dt>
                  <dd>
                    同一范围的 {summary.wide_rows}{" "}
                    条资料记录，分页阅读；同一语言可对应多个社会，也保留未配对语言
                  </dd>
                </div>
              </dl>
              <small>
                这里筛选的是查看范围。分析样本仍由保存的材料与分析设置确定。
              </small>
            </details>
          </div>
          <div className="member-explorer-tools">
            {(
              [
                ["family_roots", "语系"],
                ["society_areas", "社会 Area"],
              ] as const
            ).map(([dimension, label]) => (
              <label key={dimension}>
                {label}
                <select
                  aria-label={`查看${label}`}
                  value={query.scope?.[dimension]?.[0] ?? "__all__"}
                  onChange={(e) =>
                    changeQuery({
                      ...query,
                      scope: {
                        ...query.scope,
                        [dimension]:
                          e.target.value === "__all__"
                            ? null
                            : [e.target.value],
                      },
                    })
                  }
                >
                  <option value="__all__">全部</option>
                  {options?.groups
                    .filter((g) => g.dimension === dimension)
                    .map((g) => (
                      <option key={g.key} value={g.key}>
                        {g.label ?? g.key}
                      </option>
                    ))}
                </select>
              </label>
            ))}
            <button onClick={() => changeQuery(initial())}>清除查看筛选</button>
            <small>查看筛选</small>
          </div>
          <div
            className="member-explorer-visuals language-record-view"
            ref={stage}
          >
            <div className="language-map-toolbar" aria-label="单宽表地图显示">
              {selectedRows.length > 0 && (
                <ResearchElement
                  researchId={researchId}
                  label={`${highlightedIds?.length ?? 0} 语言 · ${selectedRows.length} 行`}
                  detail="所选对象"
                  reference={{
                    kind: "wide",
                    preparation_job_id: preparation.id,
                    read: {
                      ...frozenRead(preparation),
                      query,
                      offset: 0,
                      limit: 500,
                    },
                    row_ids: selectedRows,
                  }}
                />
              )}
              <label>
                着色
                <select
                  aria-label="地图点着色"
                  value={colorBy}
                  onChange={(e) => setColorBy(e.target.value)}
                >
                  <option value="family">Family</option>
                  <option value="area">社会 Area</option>
                  {availability.variables.map((v) => (
                    <option
                      key={v.variable_id}
                      value={`variable:${v.variable_id}`}
                    >
                      {v.role === "response" ? "Y" : "X"} ·{" "}
                      {names[v.variable_id] ?? v.variable_id}
                    </option>
                  ))}
                </select>
              </label>
              <label className="language-map-toggle">
                <input
                  type="checkbox"
                  role="switch"
                  checked={hide}
                  onChange={(e) => setHide(e.target.checked)}
                />
                隐藏已知非贡献候选（仅地图）
              </label>
              <details className="language-map-group">
                <summary>变量组 · {availability.variables.length}</summary>
                <fieldset>
                  <legend>只改变资料查看</legend>
                  {preparation.input.variables.map((v) => (
                    <label key={v}>
                      <input
                        type="checkbox"
                        disabled={v === availability.response_variable_id}
                        checked={
                          availability.query.variable_ids?.includes(v) ?? false
                        }
                        onChange={(e) =>
                          changeQuery({
                            ...query,
                            variable_ids: e.target.checked
                              ? [...(availability.query.variable_ids ?? []), v]
                              : (availability.query.variable_ids ?? []).filter(
                                  (id) => id !== v,
                                ),
                          })
                        }
                      />
                      {names[v] ?? v}
                    </label>
                  ))}
                </fieldset>
              </details>
              <button
                className="icon-button"
                aria-label="展开地图"
                title="展开地图"
                onClick={() => {
                  void stage.current
                    ?.requestFullscreen?.()
                    .catch(() =>
                      setDownloadError("浏览器未允许展开地图；仍可缩放查看。"),
                    );
                }}
              >
                <Icon name="expand" size={16} />
              </button>
            </div>
            <FrozenRecordMap
              points={points}
              label="完整范围语言记录与连接社会地图"
              viewport={viewport}
              onViewport={setViewport}
              onSelection={selectSites}
              onChoose={(key, trigger) => {
                sourceTrigger.current = trigger;
                if (panel !== "source")
                  sourceReturnPanel.current =
                    panel === "tree" ? "tree" : "missing";
                setSelected(key);
                setPanel("source");
              }}
              dockWidth={panel ? 332 : 0}
            />
            <nav className="member-map-panels" aria-label="资料侧栏">
              <button
                aria-pressed={panel === "missing"}
                onClick={() => setPanel(panel === "missing" ? null : "missing")}
              >
                缺失与连接
              </button>
              <button
                aria-pressed={panel === "tree"}
                onClick={() => {
                  setTreeOpened(true);
                  setPanel(panel === "tree" ? null : "tree");
                }}
              >
                分类树
              </button>
              {active && (
                <button
                  aria-pressed={panel === "source"}
                  onClick={() => setPanel("source")}
                >
                  所选记录
                </button>
              )}
            </nav>
            <aside
              hidden={panel === null}
              className="member-map-sidebar"
              aria-label="资料联动侧栏"
            >
              <header className="member-map-sidebar-header">
                <h3>
                  {panel === "missing"
                    ? "缺失与连接"
                    : panel === "tree"
                      ? "Glottolog 分类"
                      : "记录与来源"}
                </h3>
                <button
                  aria-label="关闭资料侧栏"
                  onClick={() =>
                    panel === "source" ? closeSource() : setPanel(null)
                  }
                >
                  ×
                </button>
              </header>
              <div className="member-map-sidebar-scroll" data-panel={panel}>
                {panel === "missing" && (
                  <>
                    <p>
                      以下均以 {summary.languages}{" "}
                      种结果变量取值有效的语言为总体。
                    </p>
                    <CountBar
                      label="已配对社会资料"
                      count={summary.paired_languages}
                      denominator={summary.languages}
                      unit="语言"
                    />
                    <CountBar
                      label="未配对社会资料"
                      count={summary.no_pair_languages}
                      denominator={summary.languages}
                      unit="语言"
                      labelControl={
                        <button
                          aria-pressed={facet === "no_pair"}
                          onClick={() => {
                            setFacet(facet === "no_pair" ? "all" : "no_pair");
                            setOffset(0);
                          }}
                        >
                          高亮未配对语言
                        </button>
                      }
                    />
                    <CountBar
                      label="已知贡献候选"
                      count={availability.known_eligible_languages}
                      denominator={summary.languages}
                      unit="语言"
                    />
                    <CountBar
                      label="贡献资格未知"
                      count={availability.unknown_language_inclusion}
                      denominator={summary.languages}
                      unit="语言"
                    />
                    <fieldset>
                      <legend>高亮</legend>
                      {(
                        [
                          ["all", "全部"],
                          ["common", "共同可用"],
                          ["incomplete", "非共同可用"],
                          ["unknown", "共同可用未知"],
                        ] as const
                      ).map(([v, label]) => (
                        <button
                          key={v}
                          aria-pressed={facet === v}
                          onClick={() => {
                            setFacet(v);
                            setOffset(0);
                          }}
                        >
                          {label}
                        </button>
                      ))}
                    </fieldset>
                    {Object.entries(summary.variable_coverage).map(([v, c]) => (
                      <details key={v}>
                        <summary>{names[v] ?? v} · 原值覆盖</summary>
                        <p>
                          单位：
                          {c.unit === "language" ? "语言" : "有连接的不同社会"}
                          。同一对象的状态可重叠。
                        </p>
                        {number(c.denominator) === null ? (
                          <p>分母未提供</p>
                        ) : (
                          Object.entries(
                            c.states &&
                              typeof c.states === "object" &&
                              !Array.isArray(c.states)
                              ? c.states
                              : {},
                          ).map(([status, count]) =>
                            number(count) === null ? (
                              <p key={status}>{status}：未提供</p>
                            ) : (
                              <CountBar
                                key={status}
                                label={
                                  availabilityLabel[
                                    status as S["ValueAvailability"]["status"]
                                  ] ?? status
                                }
                                count={number(count)!}
                                denominator={number(c.denominator)}
                                unit={c.unit === "language" ? "语言" : "社会"}
                              />
                            ),
                          )
                        )}
                      </details>
                    ))}
                    <details>
                      <summary>共同可用的配对</summary>
                      {summary.joint_patterns.map((p, i) => (
                        <div key={i}>
                          <p>{JSON.stringify(p.variable_states)}</p>
                          {number(p.pairs) !== null && (
                            <CountBar
                              label="此模式配对"
                              count={number(p.pairs)!}
                              denominator={number(p.denominator)}
                              unit="不同语言×社会配对"
                            />
                          )}
                        </div>
                      ))}
                    </details>
                    <details>
                      <summary>状态含义与采用限制</summary>
                      <p>
                        共同可用与贡献候选由原资料返回，尚未检查完整模型规格。扇形表示同一语言的有效社会份额；5
                        个及以上简化显示为 1/5，原数量保留，不改变模型权重。
                      </p>
                      {availability.conditions.map((c, i) => (
                        <p key={i}>{c}</p>
                      ))}
                      {summary.sample_languages !== null && (
                        <p>
                          按原规格支持的候选：{summary.sample_languages} 语言／
                          {summary.sample_pairs ?? "未知"}{" "}
                          配对。此汇总不表示已经拟合的实际样本。
                        </p>
                      )}
                    </details>
                  </>
                )}
                <div
                  hidden={panel !== "tree"}
                  className="wide-classification-panel"
                >
                  {classification.pending && (
                    <p role="status">读取原 Glottolog 分类森林…</p>
                  )}
                  {classification.error && (
                    <p role="alert">
                      {classification.error}
                      <button onClick={classification.retry}>
                        重试读取分类树
                      </button>
                    </p>
                  )}
                  {classification.value && (
                    <ClassificationForest
                      key={JSON.stringify([
                        identity,
                        classification.value.value.query,
                        classification.value.value.glottolog_table_content_id,
                      ])}
                      value={classification.value.value}
                      model={classification.value.model}
                      highlightedIds={highlightedIds}
                      activeLanguageId={active?.languageId}
                      visible={panel === "tree"}
                      coverage={treeCoverage}
                      selectBranch={(ids) => selectLanguages(ids)}
                      onSelectNode={(_nodeId, ids, operation) =>
                        selectLanguages(ids, operation)
                      }
                      chooseLanguage={(id, trigger, operation) => {
                        const site = sites.find((s) => s.languageId === id);
                        if (site) choose(site.key, trigger, operation);
                      }}
                    />
                  )}
                </div>
                {panel === "source" && active && (
                  <>
                    <h4>
                      {wideText(active.rows[0].language_name) ||
                        active.languageId}
                    </h4>
                    <p>
                      {active.societyId
                        ? `连接社会：${wideText(active.rows[0].society_name) || active.societyId}`
                        : "无社会连接；使用语言位置。"}
                    </p>
                    <p>{languageInclusionLabel[active.language.inclusion]}</p>
                    <p>
                      共同可用：
                      {active.pair.common_usable === null
                        ? "未确定"
                        : active.pair.common_usable
                          ? "是"
                          : "否"}{" "}
                      · 完整有效社会 {active.completeSocieties ?? "未确定"} ·
                      贡献候选社会{" "}
                      {active.language.eligible_societies ?? "未确定"}
                    </p>
                    <p>
                      Family：
                      {groupLabel(
                        "family_roots",
                        wideText(active.rows[0].family_root) || "unknown",
                      )}{" "}
                      · 社会 Area：
                      {wideText(active.rows[0].society_area) || "未知"}
                    </p>
                    {availability.variables.map((v) => {
                      const cell = active.pair.cells[v.variable_id];
                      return (
                        <details key={v.variable_id}>
                          <summary>
                            {names[v.variable_id] ?? v.variable_id} ·{" "}
                            {cell ? availabilityLabel[cell.status] : "未提供"}
                          </summary>
                          <p>
                            原值：
                            {
                              wideSiteValue(
                                active,
                                v.variable_id,
                                options?.codes ?? [],
                                isContinuousVariable(v.variable_id),
                              ).label
                            }
                          </p>
                          {options?.codes
                            .filter(
                              (c) =>
                                c.variable_id === v.variable_id &&
                                active.rows.some(
                                  (r) => String(r[v.variable_id]) === c.code_id,
                                ),
                            )
                            .map((c, i) => (
                              <div key={c.code_id}>
                                <p>{c.definition ?? c.label}</p>
                                {c.source && (
                                  <PreparationSource
                                    research={researchId}
                                    preparation={preparation}
                                    location={c.source}
                                    ordinal={i + 1}
                                  />
                                )}
                              </div>
                            ))}
                        </details>
                      );
                    })}
                    <details>
                      <summary>原表行与读取身份</summary>
                      <pre>{JSON.stringify(active.rows, null, 2)}</pre>
                      <small>
                        原准备 {preparation.preparation_id}
                        。当前页面没有额外的数据库观察定位；不以筛选后的行号代替原来源。
                      </small>
                    </details>
                    <button onClick={closeSource}>
                      {sourceReturnPanel.current === "tree"
                        ? "返回分类树"
                        : "返回原地图"}
                    </button>
                  </>
                )}
              </div>
            </aside>
          </div>
          <div className="member-legend">
            <span>● 贡献候选</span>
            <span>○ 已知非候选（淡）</span>
            <span>? 未确定／不适用</span>
            <span>
              {isContinuous
                ? min !== undefined
                  ? `${names[colorVariable] ?? colorVariable}：${formatNumber(min)} → ${formatNumber(max)}（当前宽表范围）`
                  : "当前宽表范围无可用连续值"
                : "颜色区分原类别；未知与混合保留"}
            </span>
          </div>
          <details
            className="wide-more-details"
            open={initialWideRead ? true : undefined}
          >
            <summary>成员与更多资料</summary>
            <details>
              <summary>无坐标或无采用谱系参照的记录</summary>
              {sites
                .filter(
                  (s) =>
                    !wideSiteCoordinates(s) ||
                    !wideText(s.rows[0].phylogeny_reference),
                )
                .map((s) => (
                  <p key={s.key}>
                    <button onClick={(e) => choose(s.key, e.currentTarget)}>
                      {wideText(s.rows[0].language_name) || s.languageId}
                      {s.societyId &&
                        ` → ${wideText(s.rows[0].society_name) || s.societyId}`}
                    </button>{" "}
                    · {!wideSiteCoordinates(s) && "坐标未提供／不一致"}{" "}
                    {!wideText(s.rows[0].phylogeny_reference) &&
                      "采用谱系参照未提供"}
                  </p>
                ))}
            </details>
            <section aria-label="成员明细">
              <h3>成员明细 · 当前完整范围 {summary.wide_rows} 行</h3>
              <p>
                当前状态筛选明细 {filteredRows.length} 行；此页{" "}
                {filteredRows.length ? detailOffset + 1 : 0}–
                {Math.min(detailOffset + detailLimit, filteredRows.length)}{" "}
                行。地图和谱系树仍以共同查看范围为基础；点选仅联动高亮。
              </p>
              <div className="preparation-table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>语言</th>
                      <th>社会</th>
                      {availability.variables.map((v) => (
                        <th key={v.variable_id}>
                          {names[v.variable_id] ?? v.variable_id}
                        </th>
                      ))}
                      <th>共同可用</th>
                      <th>记录</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredRows
                      .slice(detailOffset, detailOffset + detailLimit)
                      .map((r) => {
                        const s = sites.find((s) =>
                          s.rows.some((row) => row.row_id === r.row_id),
                        )!;
                        return (
                          <tr
                            key={wideText(r.row_id)}
                            data-highlighted={highlighted.has(
                              wideText(r.language_id),
                            )}
                          >
                            <td>
                              {wideText(r.language_name) ||
                                wideText(r.language_id)}
                            </td>
                            <td>
                              {wideText(r.society_name) ||
                                wideText(r.society_id) ||
                                "无连接"}
                            </td>
                            {availability.variables.map((v) => (
                              <td key={v.variable_id}>
                                {options?.codes.find(
                                  (c) =>
                                    c.variable_id === v.variable_id &&
                                    c.code_id === String(r[v.variable_id]),
                                )?.label ??
                                  (isContinuousVariable(v.variable_id)
                                    ? formatNumericText(
                                        String(r[v.variable_id] ?? "未提供"),
                                      )
                                    : String(r[v.variable_id] ?? "未提供"))}
                                <small>
                                  {s.pair.cells[v.variable_id]
                                    ? availabilityLabel[
                                        s.pair.cells[v.variable_id].status
                                      ]
                                    : "未提供"}
                                </small>
                              </td>
                            ))}
                            <td>
                              {s.pair.common_usable === null
                                ? "未确定"
                                : s.pair.common_usable
                                  ? "是"
                                  : "否"}
                            </td>
                            <td>
                              <button
                                onClick={(e) => choose(s.key, e.currentTarget)}
                              >
                                查看原行
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                  </tbody>
                </table>
              </div>
              <div className="preparation-pagination">
                <button
                  disabled={detailOffset === 0}
                  onClick={() =>
                    setOffset(Math.max(0, detailOffset - detailLimit))
                  }
                >
                  上一页成员
                </button>
                <span>第 {Math.floor(detailOffset / detailLimit) + 1} 页</span>
                <button
                  disabled={detailOffset + detailLimit >= filteredRows.length}
                  onClick={() => setOffset(detailOffset + detailLimit)}
                >
                  下一页成员
                </button>
                <button disabled={downloading} onClick={() => void download()}>
                  导出当前范围 CSV
                </button>
              </div>
            </section>
            <details>
              <summary>原表字段与问题</summary>
              <pre>
                {JSON.stringify(records(visible.schema?.columns), null, 2)}
              </pre>
              {summary.issues.map((issue, i) => (
                <p key={i}>{String(issue.message ?? JSON.stringify(issue))}</p>
              ))}
            </details>
          </details>
        </>
      )}
      {downloadError && <p role="alert">{downloadError}</p>}
    </section>
  );
}
