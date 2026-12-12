import type { ResearchObjectReference } from "../../shared/api/workspace";
import {
  useEffect,
  useId,
  useRef,
  useState,
  type ComponentProps,
  type CSSProperties,
  type ReactNode,
} from "react";
import type { ReadingPosition } from "../sources/evidenceNavigation";
import type { RelationshipJob } from "../../shared/api/relationships";
import { codeApi, type ObjectSelection } from "../../shared/api/code";
import { MarkdownReading } from "../../shared/MarkdownReading";
import type { InterpretationTarget } from "../assistant/taskState";
import { formatNumberText } from "../../shared/formatNumberText";
import { pendingImpactText } from "../../shared/api/memory";
import { ResearchConcernContent } from "../../shared/ResearchRecordContent";
import { Icon } from "../../shared/Icon";
import { memoryApi, type ResearchFinding } from "../../shared/api/memory";
import { DomainVisualizationReading } from "../samples/DomainVisualization";
import {
  visualizationsApi,
  type VisualizationSummary,
} from "../../shared/api/visualizations";
import { CodeRunsPanel } from "../code/CodeRunsPanel";
import "./research-results.css";

function FigureNotes({ findings, citations, renderItem, clearLocation }: {
  clearLocation?: () => void;
  findings: ResearchFinding[];
  citations: ResearchFinding[];
  renderItem: (item: ResearchFinding) => ReactNode;
}) {
  const id = useId();
  const disclosure = useRef<HTMLButtonElement>(null);
  const [panel, setPanel] = useState("findings");
  const [collapsed, setCollapsed] = useState(false);
  const groups = [
    { key: "findings", label: "图中发现", region: "对应解读", items: findings },
    { key: "citations", label: "引用此文件的判断", region: "引用此文件的判断", items: citations },
  ].filter((group) => group.items.length);
  const active = groups.find((group) => group.key === panel) ?? groups[0];
  const toggle = collapsed ? "展开图下解读" : "收起图下解读";
  return (
    <div className="figure-notes">
      <div className="figure-notes-heading">
        {groups.map((group) => (
          <h3 key={group.key} aria-label={group.label}>
            <button aria-controls={id + group.key} aria-pressed={!collapsed && group === active}
              onClick={() => {
                if (group.key !== active.key) clearLocation?.();
                setPanel(group.key);
                setCollapsed(false);
              }}>
              {group.label} <span>{group.items.length}</span>
            </button>
          </h3>
        ))}
        {clearLocation && (
          <button type="button" className="figure-location-reset" onClick={() => {
            clearLocation();
            disclosure.current?.focus({ preventScroll: true });
          }}>
            <Icon name="locate" size={15} /> 结束定位
          </button>
        )}
        <button ref={disclosure} className="icon-button" aria-expanded={!collapsed} title={toggle}
          aria-label={toggle} onClick={() => setCollapsed(!collapsed)}>
          <Icon name={collapsed ? "chevron-up" : "chevron-down"} size={16} />
        </button>
      </div>
      {groups.map((group) => (
        <section key={group.key} id={id + group.key} className="research-figure-findings"
          hidden={collapsed || active !== group} tabIndex={0} aria-label={group.region}>
          {group.items.map(renderItem)}
        </section>
      ))}
    </div>
  );
}

export function ResearchResults({
  title,
  titleInTab,
  interpretationTargets,
  question,
  analysisId,
  visualizationIds,
  visualizations,
  visualizationError,
  version,
  view,
  domainPosition,
  requestedReading,
  onView,
  model,
  hasModelResults,
  hasSavedFit,
  modelReference,
  onReference,
  onDiscussion,
  actions,
  ...code
}: ComponentProps<typeof CodeRunsPanel> & {
  requestedReading?: ReadingPosition | RelationshipJob;
  analysisId?: string;
  visualizationIds?: string[];
  /** The workspace already reads the shared presentation inventory to follow work. */
  visualizations?: VisualizationSummary[];
  visualizationError?: string;
  domainPosition?: import("../../shared/api/visualizations").VisualizationReference & {
    scroll: number;
  };
  title?: string;
  titleInTab?: boolean;
  interpretationTargets?: InterpretationTarget[];
  question: string;
  version: string;
  view?: "code" | "model" | null;
  onView: (view: "code" | "model") => void;
  model: (active: boolean, toolbarTarget?: HTMLElement | null) => ReactNode;
  hasModelResults: boolean;
  hasSavedFit?: boolean;
  modelReference?: ResearchObjectReference | null;
  onDiscussion: (taskId: string, questionId?: string) => void;
  actions?: ReactNode;
}) {
  const [modelToolbar, setModelToolbar] = useState<HTMLDivElement | null>(null);
  const [figureToolbar, setFigureToolbar] = useState<HTMLDivElement | null>(null);
  const notesId = useId();
  const [notesPreference, setNotesPreference] = useState<{ key: string; open: boolean }>();
  const [notesWidth, setNotesWidth] = useState(320);
  const bodyElement = useRef<HTMLDivElement>(null);
  const notesDrag = useRef<{ x: number; width: number } | null>(null);
  const resizeNotes = (width: number) =>
    setNotesWidth(
      Math.round(
        Math.max(
          260,
          Math.min(
            560,
            (bodyElement.current?.clientWidth || 1400) * 0.48,
            width,
          ),
        ),
      ),
    );
  const [codeReference, setCodeReference] =
    useState<{scope: string; reference: ResearchObjectReference | null}>();
  const [domainReference, setDomainReference] =
    useState<ResearchObjectReference | null>(null);
  const [objects, setObjects] = useState<ObjectSelection[]>([]);
  const [linkedSelection, setLinkedSelection] = useState<
    ObjectSelection & { scope: string }
  >();
  const selectionScope = `${code.reading?.run_id ?? ""}:${code.reading?.artifact_name ?? ""}`;
  const visualizationScope = JSON.stringify(visualizationIds);
  const [domainViews, setDomainViews] = useState<VisualizationSummary[]>([]);
  const [domainReading, setDomainReading] = useState<string | null>(null);
  const [domainOpening, setDomainOpening] = useState(0);
  const [domainOpen, setDomainOpen] = useState<boolean | null>(null);
  const [domainVisited, setDomainVisited] = useState(false);
  const [domainError, setDomainError] = useState("");
  const selected =
    domainOpen === true ||
    (domainOpen === null &&
      domainViews.length > 0 &&
      !code.runs.length &&
      !hasSavedFit &&
      !view)
      ? "domain"
      : (view ?? (hasSavedFit || (hasModelResults && !code.runs.length) ? "model" : "code"));
  useEffect(() => {
    setObjects([]);
    setLinkedSelection(undefined);
    setDomainViews([]);
    setDomainReading(null);
    setDomainOpen(null);
    setDomainVisited(false);
  }, [code.research, analysisId]);
  useEffect(() => {
    if (selected === "domain") setDomainVisited(true);
  }, [selected]);
  useEffect(() => {
    if (!code.active) return;
    const controller = new AbortController();
    setDomainError(visualizationError ?? "");
    const receive = (values: VisualizationSummary[]) => {
      if (controller.signal.aborted) return;
      const items = values.filter(
        (item) =>
          visualizationIds === undefined || visualizationIds.includes(item.id),
      );
      setDomainViews(items);
      setDomainReading((current) => {
        if (domainPosition?.visualization_id === current) return current;
        if (!current || !items.some((item) => item.id === current))
          return items[items.length - 1]?.id ?? null;
        return current;
      });
    };
    if (visualizations !== undefined) receive(visualizations);
    else
      visualizationsApi
        .list(code.research, controller.signal)
        .then(receive)
        .catch((cause) => {
          if (!controller.signal.aborted) setDomainError(cause.message);
        });
    return () => controller.abort();
  }, [
    code.active,
    code.research,
    version,
    analysisId,
    visualizationScope,
    visualizations,
    visualizationError,
  ]);
  const positionKey = JSON.stringify([
    code.research,
    analysisId,
    domainPosition,
  ]);
  const appliedDomainPosition = useRef<{
    key: string;
    request?: ReadingPosition;
  }>(undefined);
  useEffect(() => {
    if (
      !code.active ||
      !domainPosition ||
      (visualizationIds !== undefined &&
        !visualizationIds.includes(domainPosition.visualization_id))
    )
      return;
    const explicitRequest =
      requestedReading?.kind === "visualization" ? requestedReading : undefined;
    if (
      appliedDomainPosition.current?.key === positionKey &&
      (!explicitRequest ||
        appliedDomainPosition.current.request === explicitRequest)
    )
      return;
    appliedDomainPosition.current = {
      key: positionKey,
      request: explicitRequest,
    };
    setObjects([]);
    setDomainOpening((current) => current + 1);
    setDomainReading(domainPosition.visualization_id);
    setDomainOpen(true);
  }, [positionKey, code.active, visualizationScope, requestedReading]);
  useEffect(() => {
    if (!requestedReading) return;
    if (
      [
        "code",
        "relationship",
        "diagnostic",
        "run",
        "input",
        "inclusion",
      ].includes(requestedReading.kind)
    )
      setDomainOpen(false);
  }, [requestedReading]);
  const visibleReference =
    selected === "code"
      ? codeReference?.scope === selectionScope
        ? codeReference.reference
        : null
      : selected === "domain"
        ? domainReference?.kind === "visualization" &&
          domainReference.visualization_id === domainReading
          ? domainReference
          : null
        : modelReference;
  const visibleReferenceKey = JSON.stringify([code.active, visibleReference]);
  useEffect(() => {
    if (code.active) onReference?.(visibleReference ?? null);
  }, [visibleReferenceKey]);
  const [saved, setSaved] = useState<
    Record<string, { version: string; items: ResearchFinding[] }>
  >({});
  const [failedReading, setFailedReading] = useState<{key: string; message: string}>();
  const runId =
    analysisId && !code.runs.some((run) => run.id === code.reading?.run_id)
      ? undefined
      : code.reading?.run_id;
  const artifactName = code.reading?.artifact_name;
  const targetKind =
    selected === "model"
      ? "result"
      : selected === "domain"
        ? "visualization"
        : "code";
  const targetId =
    selected === "model"
      ? modelReference?.kind === "result"
        ? modelReference.result_handle
        : undefined
      : selected === "domain"
        ? domainReading
        : runId;
  const analysisFindingsId = targetKind === "code" && targetId ? analysisId : undefined;
  const key = JSON.stringify([code.research, targetKind, analysisFindingsId ?? targetId]);
  const findings = saved[key]?.items ?? [];
  const findingError = failedReading?.key === key ? failedReading.message : "";

  useEffect(() => {
    if (!code.active || !targetId || saved[key]?.version === version) return;
    const controller = new AbortController();
    setFailedReading(undefined);
    (targetKind === "code"
      ? analysisFindingsId
        ? codeApi.findings(code.research, targetId, controller.signal, undefined, true)
        : codeApi.findings(code.research, targetId, controller.signal)
      : memoryApi.findings(
          code.research,
          targetKind,
          targetId,
          controller.signal,
        )
    )
      .then((items) => {
        if (!controller.signal.aborted)
          setSaved((old) => ({ ...old, [key]: { version, items } }));
      })
      .catch((cause: Error) => {
        if (!controller.signal.aborted) setFailedReading({key, message: cause.message});
      });
    return () => controller.abort();
  }, [code.active, code.research, targetKind, targetId, key, version]);

  const figureFindings: ResearchFinding[] = [];
  const fileCitations: ResearchFinding[] = [];
  const crossFigureFindings: ResearchFinding[] = [];
  const analysisFindings: ResearchFinding[] = [];
  if (selected === "code") {
    const figureFiles = new Set(code.runs.flatMap((run) =>
      (run.artifacts ?? [])
        .filter((item) => item.view || item.media_type.startsWith("image/"))
        .map((item) => JSON.stringify([run.id, item.name])),
    ));
    for (const item of findings) {
      const targets = item.code_targets ?? [];
      const citesOpenFile = !!artifactName && item.cited_code_targets?.some(
        (target) => target.id === runId && target.artifact_name === artifactName,
      );
      const figures = new Set(targets.flatMap((target) => {
        if (!target.artifact_name) return [];
        const identity = JSON.stringify([target.id, target.artifact_name]);
        return figureFiles.has(identity) || target.artifact_name.endsWith(".view.json")
          ? [identity] : [];
      }));
      if (figures.size === 1 && artifactName && figures.has(JSON.stringify([runId, artifactName]))
          && targets.every((target) => target.id === runId)) figureFindings.push(item);
      else if (citesOpenFile) fileCitations.push(item);
      else if (figures.size > 1) crossFigureFindings.push(item);
      else if (new Set(targets.map((target) => target.id)).size > 1) analysisFindings.push(item);
      else if (targets.length
        ? targets.some((target) => !target.artifact_name) || !figures.size
        : !item.cited_code_targets?.some((target) => target.artifact_name)) {
        analysisFindings.push(item);
      }
    }
  } else {
    figureFindings.push(...findings);
  }
  const readings = [
    ...(selected === "code" ||
    code.runs.length ||
    code.reading ||
    (!domainViews.length && !hasModelResults)
        ? [{ id: "code" as const, label: "图表与数表" }]
      : []),
    ...domainViews.map((item) => ({
      id: `domain:${item.id}`,
      label: item.title,
    })),
    ...(hasModelResults ? [{ id: "model" as const, label: "模型结果" }] : []),
  ];
  const preparingNotes = interpretationTargets?.some(target => target.kind === targetKind && target.id === targetId &&
    (!target.artifact_name || target.artifact_name === artifactName));
  const hasNotes = Boolean(
    (selected === "model" && figureFindings.length) || crossFigureFindings.length ||
    analysisFindings.length || (targetId && findingError),
  );
  const noteKey = selected === "code" ? key : JSON.stringify([key, artifactName]);
  const notesOpen = notesPreference?.key === noteKey && notesPreference.open;
  const [emphasizedFinding, setEmphasizedFinding] = useState<string>();
  useEffect(() => setEmphasizedFinding(undefined), [selected, code.research, runId, artifactName]);
  const markIds = (item: ResearchFinding) => [...new Set(
    (item.code_targets ?? []).filter(target => target.id === runId && target.artifact_name === artifactName)
      .flatMap(target => target.selection_ids ?? []),
  )];
  const activeFinding = figureFindings.find(item => selected === "code" && item.id === emphasizedFinding);
  useEffect(() => {
    if (!activeFinding || code.active === false) return;
    const clear = (event: KeyboardEvent) => {
      if (event.key === "Escape") setEmphasizedFinding(undefined);
    };
    window.addEventListener("keydown", clear);
    return () => window.removeEventListener("keydown", clear);
  }, [activeFinding?.id, code.active]);
  function finding(item: ResearchFinding) {
    const toggleEmphasis = () => setEmphasizedFinding(activeFinding?.id === item.id ? undefined : item.id);
    const programFact = item.claim.basis === "program_fact";
    const formatNumbers = item.origin?.actor === "assistant";
    const takeaway = item.summary || item.claim.text;
    const qualification = item.claim.qualification?.trim();
    const comparisons = item.key_comparisons?.map((comparison, index) => (
      <p className="finding-comparison" key={index}>{comparison.caption}</p>
    ));
    const limits = [...new Set((item.limitations ?? []).map(text => text.trim()))]
      .filter(text => text && text !== qualification && text !== takeaway.trim());
    return (
      <article key={item.id} className="research-finding">
        {item.research_question && item.research_question !== question && (
          <section className="finding-question" aria-label="所回答的研究问题">
            <MarkdownReading text={item.research_question} />
          </section>
        )}
          {item.status === "needs_review" ? (
            <span className="research-finding-pending">待核实</span>
          ) : null}
        {selected === "code" && figureFindings.includes(item) && markIds(item).length > 0 ? (
          <div className="finding-locator" onClick={event => {
            if (!(event.target as Element).closest("a, button") && !window.getSelection()?.toString())
              toggleEmphasis();
          }}>
            <button type="button" aria-label={`在图中定位：${takeaway}`} title="在图中定位"
              aria-pressed={activeFinding?.id === item.id}
              onClick={toggleEmphasis}>
              <Icon name="locate" size={16} />
            </button>
            <MarkdownReading text={takeaway} formatNumbers={formatNumbers} />
          </div>
        ) : <MarkdownReading text={takeaway} formatNumbers={formatNumbers} />}
        {selected === "code" && item.summary && comparisons?.length ? (
          <details className="finding-comparisons">
            <summary>比较明细{comparisons.length > 1 && ` · ${comparisons.length} 项`}</summary>
            {comparisons}
          </details>
        ) : comparisons}
        {!!item.pending_impacts?.length && <p>{pendingImpactText}</p>}
        {item.status === "needs_review" &&
          !!item.pending_impacts?.length &&
          item.judgment_checks
            ?.slice(-1)
            .map(({ record_id, judgment_review }) => (
              <MarkdownReading key={record_id} text={judgment_review.reason} />
            ))}
        {qualification && qualification !== takeaway.trim() && (
          <div className="research-finding-limit">
            <MarkdownReading
              text={qualification}
              formatNumbers={formatNumbers}
            />
          </div>
        )}
        {limits.length > 0 && (
          <ul className="research-finding-limit">
            {limits.map((text, index) => (
              <li key={index}>
                {formatNumbers ? formatNumberText(text) : text}
              </li>
            ))}
          </ul>
        )}
        {!!item.linked_guidance?.length && (
          <section className="research-finding-guidance" aria-label="专业意见">
            <h4>专业意见</h4>
            {item.linked_guidance.map((guidance) => (
              <MarkdownReading key={guidance.id} text={guidance.summary} />
            ))}
          </section>
        )}
        {item.linked_concerns?.map((linked) => (
          <ResearchConcernContent
            key={linked.id}
            concern={linked.concern}
            mode="summary"
          />
        ))}
        <ResearchConcernContent
          concern={item.concern}
          mode="summary"
          reconsiderWhen={item.reconsider_when}
        />
        <div className="research-finding-meta">
          {item.corrected && (
            <span>
              {item.origin?.actor === "user"
                ? "研究者已修订"
                : item.linked_guidance?.length
                  ? "已依据专业意见修订"
                  : programFact
                    ? "记录已修订"
                    : "解释已修订"}
            </span>
          )}
          <span>
            {
              {
                source: "来源判断",
                program_fact: "资料与计算结果",
                researcher_decision: "研究者判断",
                inference: "研究解释",
                unknown: "依据未指明",
              }[item.claim.basis]
            }
          </span>
          {item.supersedes && !item.corrected && <span>已修订</span>}
          {item.source_task && (
            <button
              className="icon-button"
              title="打开对应讨论"
              aria-label="打开对应讨论"
              onClick={() => onDiscussion(item.source_task)}
            >
              <Icon name="chat" />
            </button>
          )}
        </div>
      </article>
    );
  }
  const inlineFindings = selected === "domain" && !!figureFindings.length && (
    <section className="research-figure-findings" tabIndex={0} aria-label="对应解读">
      <h3>图中发现</h3>
      {figureFindings.map(finding)}
    </section>
  );
  const headerActions = (
    <div className="research-results-heading-actions">
      <div className="research-notes-slot">
      {hasNotes ? (
        <button
          aria-expanded={notesOpen}
          aria-controls={notesId}
          onClick={() => setNotesPreference({ key: noteKey, open: !notesOpen })}
        >
          <Icon name="book" size={15} />
          <span>{notesOpen ? "收起解读" : "解读与讨论"}</span>
        </button>
      ) : preparingNotes ? <span role="status">正在准备解读</span> : null}
      </div>
      {actions}
    </div>
  );
  return (
    <section className="research-results" aria-label="研究发现">
      <header className="research-results-heading">
        <h2 className={titleInTab ? "sr-only" : undefined} title={title || question || undefined}>
          {title || question || "研究产物"}
        </h2>
        {readings.length > 1 && (
          <select
            className="research-results-picker"
            aria-label="结果内容"
            value={selected === "domain" ? `domain:${domainReading}` : selected}
            onChange={(event) => {
              const target = event.target.value;
              if (target === "code" || target === "model") {
                setDomainOpen(false);
                onView(target);
              } else {
                setDomainReading(target.slice("domain:".length));
                setDomainOpen(true);
              }
            }}
          >
            {readings.map(({ id, label }) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
        )}
        <div
          ref={setModelToolbar}
          className="research-results-model-toolbar"
          hidden={selected !== "model"}
        />
        <div ref={setFigureToolbar} className="research-figure-toolbar" hidden={selected !== "code"} />
        {headerActions}
      </header>
      <div
        ref={bodyElement}
        className={`research-results-body${hasNotes && notesOpen ? " has-notes" : ""}`}
        style={{ "--research-notes-width": `${notesWidth}px` } as CSSProperties}
      >
        <div className="research-results-content">
          {domainError && (
            <p role="alert">领域视图列表读取失败：{domainError}</p>
          )}
          <div
            className="research-results-figures"
            hidden={selected !== "code"}
          >
            <CodeRunsPanel
              {...code}
              figureToolbar={selected === "code" ? figureToolbar : null}
              selectionRequest={
                requestedReading?.kind === "code" && requestedReading.run_id === runId &&
                requestedReading.artifact_name === artifactName ? requestedReading : undefined
              }
              runOverview={requestedReading?.kind === "code" && requestedReading.run_id === runId && !requestedReading.artifact_name && !code.reading?.artifact_name}
              reading={runId ? code.reading : undefined}
              emphasizedIds={activeFinding ? markIds(activeFinding) : undefined}
              figureFindings={selected === "code" && (figureFindings.length || fileCitations.length)
                ? <FigureNotes key={JSON.stringify([key, artifactName])} findings={figureFindings}
                    citations={fileCitations} renderItem={finding}
                    clearLocation={activeFinding ? () => setEmphasizedFinding(undefined) : undefined} />
                : undefined}
              active={code.active && selected === "code"}
              linkedSelection={
                linkedSelection?.scope === selectionScope
                  ? linkedSelection
                  : undefined
              }
              onObjects={setObjects}
              onReference={reference => setCodeReference({scope: selectionScope, reference})}
            />
          </div>
          {!!(domainViews.length || domainReading) && (
            <section
              className="research-results-domain"
              aria-label="样本与分布"
              hidden={selected !== "domain"}
            >
              {domainReading && (selected === "domain" || domainVisited) && (
                <DomainVisualizationReading
                  key={`${domainReading}:${domainOpening}`}
                  research={code.research}
                  id={domainReading}
                  initialPattern={
                    domainPosition?.visualization_id === domainReading
                      ? domainPosition.missing_pattern
                      : undefined
                  }
                  initialCoverage={
                    domainPosition?.visualization_id === domainReading
                      ? domainPosition.coverage
                      : undefined
                  }
                  initialObservationMaterialId={
                    domainPosition?.visualization_id === domainReading
                      ? domainPosition.observation_material_id
                      : undefined
                  }
                  initialView={
                    domainPosition?.visualization_id === domainReading
                      ? domainPosition.reading
                      : undefined
                  }
                  objectKeys={
                    objects.some((m) => m.visualization_id === domainReading)
                      ? [
                          ...new Set(
                            objects
                              .filter(
                                (m) => m.visualization_id === domainReading,
                              )
                              .flatMap((m) => m.keys),
                          ),
                        ]
                      : domainPosition?.visualization_id === domainReading
                        ? domainPosition.object_keys
                        : undefined
                  }
                  onReference={setDomainReference}
                  onSelection={(keys) =>
                    setLinkedSelection({
                      visualization_id: domainReading,
                      keys,
                      scope: selectionScope,
                    })
                  }
                />
              )}
              {selected === "domain" && inlineFindings}
            </section>
          )}
          {hasModelResults && (
            <section
              hidden={selected !== "model"}
              className="research-results-model"
              aria-label="模型结果"
            >
              {model(
                (code.active ?? true) && selected === "model",
                modelToolbar,
              )}
            </section>
          )}
        </div>
        {hasNotes && (
          <div
            className="research-notes-divider"
            hidden={!notesOpen}
            role="separator"
            aria-label="调整解读宽度"
            aria-orientation="vertical"
            aria-valuemin={260}
            aria-valuemax={560}
            aria-valuenow={notesWidth}
            tabIndex={0}
            onPointerDown={(event) => {
              if (event.button !== 0) return;
              notesDrag.current = { x: event.clientX, width: notesWidth };
              event.currentTarget.setPointerCapture(event.pointerId);
              event.preventDefault();
            }}
            onPointerMove={(event) => {
              const start = notesDrag.current;
              if (start) resizeNotes(start.width + start.x - event.clientX);
            }}
            onPointerUp={() => {
              notesDrag.current = null;
            }}
            onPointerCancel={() => {
              notesDrag.current = null;
            }}
            onKeyDown={(event) => {
              if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
                event.preventDefault();
                resizeNotes(
                  notesWidth + (event.key === "ArrowLeft" ? 20 : -20),
                );
              }
            }}
          />
        )}
        {hasNotes && (
          <aside
            hidden={!notesOpen}
            id={notesId}
            className="research-results-notes"
            aria-label="研究解读"
          >
            {selected === "model" && !!figureFindings.length && (
              <section aria-label="对应解读">
                <h3>结果解读</h3>
                {figureFindings.map(finding)}
              </section>
            )}
            {!!crossFigureFindings.length && (
              <section aria-label="跨图综合">
                <h3>跨图综合</h3>
                {crossFigureFindings.map(finding)}
              </section>
            )}
            {!!analysisFindings.length && (
              <section aria-label="分析整体解读">
                <h3>分析整体解读</h3>
                {analysisFindings.map(finding)}
              </section>
            )}
            {findingError && targetId && (
              <p role="alert">解读读取失败：{findingError}</p>
            )}
          </aside>
        )}
      </div>
    </section>
  );
}
