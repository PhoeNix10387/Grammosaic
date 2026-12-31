import type { ReadingCaption } from "../../shared/ResearchElement";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import { createPortal } from "react-dom";
import {
  useEffect,
  useLayoutEffect,
  useId,
  useRef,
  useState,
  type ComponentProps,
  type CSSProperties,
  type ReactNode,
} from "react";
import type { ReadingPosition } from "../sources/evidenceNavigation";
import { codeApi, type ObjectSelection } from "../../shared/api/code";
import { MarkdownReading } from "../../shared/MarkdownReading";
import type { InterpretationTarget } from "../assistant/taskState";
import { formatNumberText } from "../../shared/formatNumberText";
import { JudgmentReading } from "../../shared/JudgmentReading";
import { ResearchConcernContent } from "../../shared/ResearchRecordContent";
import { DisclosureIcon, Icon } from "../../shared/Icon";
import { memoryApi, type ResearchFinding } from "../../shared/api/memory";
import { DomainVisualizationReading } from "../samples/LazyDomainVisualization";
import {
  visualizationsApi,
  type VisualizationSummary,
} from "../../shared/api/visualizations";
import { CodeRunsPanel } from "../code/CodeRunsPanel";
import { isTable, runReading } from "../code/runOutputs";
import { CheckCalculation, FindingComparisons } from "../code/FigureCaption";
import "./research-results.css";

// Only repeated citations of the exact same saved fact may share a paragraph.
// Preserve every field (including original rows, scope, limits and checks)
// except the provenance of the discussion, which stays available below it.
function citationGroups(items: ResearchFinding[]) {
  const groups: ResearchFinding[][] = [];
  let previous: string | undefined;
  for (const item of items) {
    const { id: _id, source_task, created_at: _time, origin, ...record } = item;
    const key = source_task && origin?.actor === "assistant" && record.status === "active"
      && record.claim.basis === "program_fact" && !record.corrected && !record.supersedes
      && !record.question_uses?.length && !record.judgment_checks?.length
      ? JSON.stringify(record) : undefined;
    if (key && key === previous) groups[groups.length - 1].push(item);
    else groups.push([item]);
    previous = key;
  }
  return groups;
}

function FigureNotes({ findings, citations, renderItem, clearLocation, research, table }: {
  research: string;
  table: boolean;
  clearLocation?: () => void;
  findings: ResearchFinding[];
  citations: ResearchFinding[];
  renderItem: (item: ResearchFinding, discussions?: ResearchFinding[]) => ReactNode;
}) {
  const id = useId();
  const disclosure = useRef<HTMLButtonElement>(null);
  const [panel, setPanel] = useState("findings");
  const [chosen, setChosen] = useState<string>();
  const [collapsed, setCollapsed] = useState(!findings.length);
  const groups = [
    { key: "findings", label: table ? "表中发现" : "图中发现", region: "对应解读", items: findings },
    { key: "citations", label: "引用此文件的判断", region: "引用此文件的判断", items: citations },
  ].filter((group) => group.items.length);
  const active = groups.find((group) => group.key === panel) ?? groups[0];
  const index = Math.max(0, findings.findIndex(item => item.id === chosen));
  const current = active.key === "findings" ? findings[index] : undefined;
  const paged = active.key === "findings" && findings.length > 1;
  const simple = groups.length === 1 && active.key === "findings" && !paged;
  const switchFinding = (offset: number) => {
    clearLocation?.();
    setChosen(findings[(index + offset + findings.length) % findings.length].id);
    setCollapsed(false);
  };
  const toggle = (collapsed ? "展开" : "收起") + (table ? "表下解读" : "图下解读");
  return (
    <div className="figure-notes" data-single={(simple && !collapsed) || undefined}>
      <div className="figure-notes-heading">
        {!simple && groups.map((group) => {
          const expanded = !collapsed && group === active;
          return (
            <h3 key={group.key} aria-label={group.label}>
              <button type="button" ref={group === active ? disclosure : undefined}
                aria-controls={id + group.key} aria-expanded={expanded}
                onClick={() => {
                  if (group !== active) clearLocation?.();
                  setPanel(group.key);
                  setCollapsed(expanded);
                }}>
                {group.label}{group.key === "citations" && <> <span>{group.items.length}</span></>}
                <DisclosureIcon expanded={expanded} size={16} />
              </button>
            </h3>
          );
        })}
        {paged && (
          <div className="finding-pager">
            <button className="icon-button" aria-label="上一项发现" onClick={() => switchFinding(-1)}>
              <Icon name="chevron-left" size={16}/>
            </button>
            <span aria-live="polite" aria-atomic="true">{index + 1} / {findings.length}</span>
            <button className="icon-button" aria-label="下一项发现" onClick={() => switchFinding(1)}>
              <Icon name="chevron-right" size={16}/>
            </button>
          </div>
        )}
        {clearLocation && (!simple || collapsed) && (
          <button type="button" className="figure-location-reset" onClick={() => {
            clearLocation();
            disclosure.current?.focus({ preventScroll: true });
          }}>
            <Icon name="locate" size={15} /> 结束定位
          </button>
        )}
        {!!current?.key_comparisons?.length &&
          <CheckCalculation research={research} key={current.id} items={current.key_comparisons}>
            {current.research_question && <p>{current.research_question}</p>}
            <MarkdownReading text={current.summary || current.claim.text} />
          </CheckCalculation>}
        {simple && (
          <button type="button" ref={disclosure} className={collapsed ? "text-button" : "icon-button"}
            aria-expanded={!collapsed} aria-controls={id + active.key} title={toggle}
            aria-label={toggle} onClick={() => setCollapsed(!collapsed)}>
            {collapsed && toggle}
            <DisclosureIcon expanded={!collapsed} size={16} />
          </button>
        )}
      </div>
      {groups.map((group) => (
        <section key={group.key === "findings" ? findings[index].id : group.key}
          id={id + group.key} className="research-figure-findings"
          hidden={collapsed || active !== group} tabIndex={0} aria-label={group.region}>
          {group.key === "findings" ? renderItem(findings[index]) : citationGroups(group.items).map(
            (records, i, groups) => renderItem(records[0],
              records.length === 1 && groups[i + 1]?.[0].source_task === records[0].source_task ? [] : records),
          )}
        </section>
      ))}
    </div>
  );
}

export function ResearchResults({
  title,
  titleInTab,
  toolbarHome,
  interpretationTargets,
  question,
  analysisId,
  visualizationIds,
  visualizations,
  visualizationError,
  version,
  domainPosition,
  requestedReading,
  onOpenFigures,
  onReference,
  onDiscussion,
  actions,
  ...code
}: ComponentProps<typeof CodeRunsPanel> & {
  requestedReading?: ReadingPosition;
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
  toolbarHome?: HTMLElement | null;
  interpretationTargets?: InterpretationTarget[];
  question: string;
  version: string;
  onOpenFigures?: () => void;
  onDiscussion: (taskId: string, questionId?: string) => void;
  actions?: ReactNode;
}) {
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
    useState<{scope: string; reference: ResearchObjectReference | null; caption?: ReadingCaption}>();
  const [domainReference, setDomainReference] =
    useState<ResearchObjectReference | null>(null);
  const [objects, setObjects] = useState<ObjectSelection[]>([]);
  const [linkedSelection, setLinkedSelection] = useState<
    ObjectSelection & { scope: string }
  >();
  const overview = !code.reading && !!code.overview;
  const { run, artifactName, artifact } = runReading(code.runs, code.reading, overview);
  const runId = run?.id ?? (analysisId ? undefined : code.reading?.run_id);
  const table = !!artifact && isTable(artifact);
  const standalone = !analysisId && !!run && code.runs.length === 1;
  const selectionScope = JSON.stringify([code.research, runId, artifactName]);
  const visualizationScope = JSON.stringify(visualizationIds);
  const [domainViews, setDomainViews] = useState<VisualizationSummary[]>([]);
  const [domainReading, setDomainReading] = useState<string | null>(null);
  const [domainOpening, setDomainOpening] = useState(0);
  const [domainOpen, setDomainOpen] = useState<boolean | null>(null);
  const [domainVisited, setDomainVisited] = useState(false);
  const [domainError, setDomainError] = useState("");
  const selected = domainReading && (domainOpen === true ||
    (domainOpen === null && !overview && !code.reading && !code.runs.length))
    ? "domain" : "code";
  const domainButton = useRef<HTMLButtonElement>(null);
  const picker = useRef<HTMLSelectElement>(null);
  const focusSwitch = useRef(false);
  useLayoutEffect(() => {
    if (!focusSwitch.current) return;
    focusSwitch.current = false;
    (selected === "domain" ? picker : domainButton).current?.focus();
  }, [selected]);
  function openDomain(id: string) {
    setDomainReading(id);
    setDomainOpen(true);
  }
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
          return items.length === 1 ? items[0].id : null;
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
  const opening = domainPosition?.visualization_id === domainReading ? domainPosition : undefined;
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
    if (requestedReading?.kind === "code" || (overview && !domainPosition))
      setDomainOpen(false);
  }, [requestedReading, overview, domainPosition?.visualization_id]);
  const visibleReference =
    selected === "code"
      ? codeReference?.scope === selectionScope
        ? codeReference.reference
        : null
      : domainReference?.kind === "visualization" && domainReference.visualization_id === domainReading
        ? domainReference : null;
  const caption = visibleReference && selected === "code" ? codeReference?.caption : undefined;
  const visibleReferenceKey = JSON.stringify([code.active, visibleReference, caption]);
  useLayoutEffect(() => {
    if (!code.active) return;
    if (caption) onReference?.(visibleReference, caption);
    else onReference?.(visibleReference ?? null);
  }, [visibleReferenceKey]);
  const [saved, setSaved] = useState<
    Record<string, { version: string; items: ResearchFinding[] }>
  >({});
  const [failedReading, setFailedReading] = useState<{key: string; message: string}>();
  const targetKind = selected === "domain" ? "visualization" : "code";
  const targetId = selected === "domain" ? domainReading : runId;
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
      const citations = item.cited_code_targets ?? [];
      const citesOpenFile = !!artifactName && citations.some(
        (target) => target.id === runId && target.artifact_name === artifactName,
      );
      const figures = new Set(targets.flatMap((target) => {
        if (!target.artifact_name) return [];
        const identity = JSON.stringify([target.id, target.artifact_name]);
        return figureFiles.has(identity) || target.artifact_name.endsWith(".view.json")
          ? [identity] : [];
      }));
      if (table && targets.length && targets.every((target) =>
        target.id === runId && target.artifact_name === artifactName)) figureFindings.push(item);
      else if (figures.size === 1 && artifactName && figures.has(JSON.stringify([runId, artifactName]))
          && targets.every((target) => target.id === runId)) figureFindings.push(item);
      else if (citesOpenFile) fileCitations.push(item);
      else if (figures.size > 1) crossFigureFindings.push(item);
      else if (new Set(targets.map((target) => target.id)).size > 1) analysisFindings.push(item);
      // Findings are fetched for the entire analysis. The same filename
      // in another execution may refer to a different denominator.
      else if (targets.length
        ? targets.some((target) => target.id === runId &&
            (!target.artifact_name || (!figures.size && target.artifact_name === artifactName)))
        : !citations.length || citations.some((target) => target.id === runId && !target.artifact_name)) {
        analysisFindings.push(item);
      }
    }
  } else {
    figureFindings.push(...findings);
  }
  const readings = [
    ...(overview || selected === "code" ||
    code.runs.length ||
    code.reading ||
    !domainViews.length
        ? [{ id: "code" as const, label: overview ? "全部成果" : "图表与数表" }]
      : []),
    ...domainViews.map((item) => ({
      id: `domain:${item.id}`,
      label: item.title,
    })),
  ];
  const preparingNotes = interpretationTargets?.some(target => target.kind === targetKind && target.id === targetId &&
    (!target.artifact_name || target.artifact_name === artifactName));
  const hasNotes = Boolean(
    crossFigureFindings.length ||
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
  function findingList(items: ResearchFinding[]) {
    return items.map((item, i) =>
      finding(item, items[i + 1]?.source_task === item.source_task ? [] : [item]));
  }
  function finding(item: ResearchFinding, discussions = [item]) {
    const toggleEmphasis = () => setEmphasizedFinding(activeFinding?.id === item.id ? undefined : item.id);
    const programFact = item.claim.basis === "program_fact";
    const direct = selected === "domain" || figureFindings.includes(item);
    const hasFigureTools = direct && selected === "code";
    const formatNumbers = item.origin?.actor === "assistant" && (hasFigureTools ? "figure" : true);
    const takeaway = (direct && item.title?.trim()) || item.summary || item.claim.text;
    const explanation = direct && item.claim.text.trim() !== takeaway.trim() ? item.claim.text : undefined;
    const separateSummary = direct && item.summary && item.summary !== takeaway && item.summary !== explanation
      ? item.summary : undefined;
    // A judgment spanning several comparisons has a separate synthesis. Keep it
    // next to the limitations, with the full account available in place.
    const synthesis = (!explanation || (item.key_comparisons?.length ?? 0) > 1) && separateSummary;
    const originalSummary = !synthesis && separateSummary;
    const originalQuestion = item.research_question && item.research_question !== question &&
      !item.question_uses?.some(use => use.question === item.research_question) && (
      <section className="finding-question" aria-label="所回答的研究问题">
        <MarkdownReading text={item.research_question} />
      </section>
    );
    const lead = direct && item.title?.trim()
      ? <h3 className="finding-title">{formatNumbers ? formatNumberText(takeaway, true) : takeaway}</h3>
      : <MarkdownReading text={takeaway} formatNumbers={formatNumbers} />;
    const qualification = item.claim.qualification?.trim();
    const comparisons = item.key_comparisons?.map((comparison, index) => (
      <p className="finding-comparison" key={index}>{comparison.caption}</p>
    ));
    // A boundary repeated only inside a disclosure must remain visible.
    const foldExplanation = synthesis && item.status === "active";
    const stated = [takeaway.trim(), synthesis && synthesis.trim(), !foldExplanation && explanation?.trim()];
    const showQualification = qualification && !stated.includes(qualification);
    const limits = [...new Set((item.limitations ?? []).map(text => text.trim()))]
      .filter(text => text && text !== qualification && !stated.includes(text));
    return (
      <article key={item.id} className="research-finding" data-figure-reading={direct || undefined}>
        {!direct && originalQuestion}
        {!item.question_uses?.length && item.status === "needs_review" && <span className="research-finding-pending">待核实</span>}
        {hasFigureTools && markIds(item).length > 0 ? (
          <div className="finding-locator" onClick={event => {
            if (!(event.target as Element).closest("a, button") && !window.getSelection()?.toString())
              toggleEmphasis();
          }}>
            <button type="button" aria-label={`在图中定位：${takeaway}`} title={activeFinding?.id === item.id ? "结束定位" : "在图中定位"}
              aria-pressed={activeFinding?.id === item.id}
              onClick={toggleEmphasis}>
              <Icon name="locate" size={16} />
            </button>
            {lead}
          </div>
        ) : lead}
        {!hasFigureTools && (selected === "code" && item.summary && comparisons?.length ? (
          <details className="finding-comparisons">
            <summary>比较明细{comparisons.length > 1 && `（${comparisons.length} 项）`}</summary>
            {comparisons}
          </details>
        ) : comparisons)}
        {synthesis && <MarkdownReading text={synthesis} formatNumbers={formatNumbers} />}
        {explanation && (foldExplanation ? (
          <details className="finding-explanation">
            <summary>详细解读</summary>
            <MarkdownReading text={explanation} formatNumbers={formatNumbers} />
          </details>
        ) : <MarkdownReading text={explanation} formatNumbers={formatNumbers} />)}
        {(showQualification || limits.length > 0) && (
          <section className="research-finding-limit" aria-label="解释范围">
            <h4>解释范围</h4>
            <div>
              {showQualification && <MarkdownReading text={qualification} formatNumbers={formatNumbers} />}
              {limits.length > 0 && (
                <ul>
                  {limits.map(text => (
                    <li key={text}>{formatNumbers ? formatNumberText(text, hasFigureTools) : text}</li>
                  ))}
                </ul>
              )}
            </div>
          </section>
        )}
        <JudgmentReading entry={item} showHistory={false} />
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
          {direct && (!hasFigureTools || !comparisons?.length) && (originalQuestion || originalSummary) && (
            <details className="finding-comparisons">
              <summary>判断记录</summary>
              {originalQuestion}
              {originalSummary && <MarkdownReading text={originalSummary} />}
            </details>
          )}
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
          {discussions.length > 1 ? (
            <details className="finding-discussion repeated-citations">
              <summary>{discussions.length} 次引用，查看原讨论</summary>
              <div>
                {Array.from(new Map(discussions.map(d => [d.source_task, d])).values(), (d, i) => (
                  <button key={d.source_task} type="button" className="text-button"
                    title={new Date(d.created_at).toLocaleString("zh-CN")}
                    onClick={() => onDiscussion(d.source_task)}>
                    讨论 {i + 1}
                  </button>
                ))}
              </div>
            </details>
          ) : discussions.length === 1 && item.source_task && (
            <button
              type="button"
              className="text-button finding-discussion"
              title="查看这项判断来自哪次讨论"
              onClick={() => onDiscussion(item.source_task)}
            >
              查看原讨论
            </button>
          )}
        </div>
      </article>
    );
  }
  const inlineFindings = selected === "domain" && !!figureFindings.length && (
    <section className="research-figure-findings" tabIndex={0} aria-label="对应解读">
      <h3>图中发现</h3>
      {findingList(figureFindings)}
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
  const tabHeading = titleInTab && !(standalone && selected === "code" && (table || !artifactName));
  const heading = <h2 className={tabHeading ? "sr-only" : undefined} title={title || question || undefined}>
    {title || question || "研究产物"}
  </h2>;
  const toolbar = (
      <header className="research-results-heading">
        {!tabHeading && heading}
        {readings.length > 1 && (!overview || selected === "domain") && (
          <select
            ref={picker}
            className="research-results-picker"
            aria-label="结果内容"
            value={selected === "domain" ? `domain:${domainReading}` : selected}
            onChange={(event) => {
              const target = event.target.value;
              if (target === "code") {
                focusSwitch.current = overview;
                setDomainOpen(false);
                onOpenFigures?.();
              } else {
                openDomain(target.slice("domain:".length));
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
        <div ref={setFigureToolbar} className="research-figure-toolbar" hidden={selected !== "code"} />
        {headerActions}
      </header>
  );
  return (
    <section className="research-results" aria-label="研究发现">
      {tabHeading && (!overview || selected === "domain") && heading}
      {toolbarHome && titleInTab && code.active ? createPortal(toolbar, toolbarHome) : toolbar}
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
            <FindingComparisons.Provider value={figureFindings.length === 1 ? figureFindings[0].key_comparisons ?? [] : []}>
            <CodeRunsPanel
              {...code}
              standalone={standalone}
              figureToolbar={selected === "code" ? figureToolbar : null}
              selectionRequest={
                requestedReading?.kind === "code" && requestedReading.run_id === runId &&
                requestedReading.artifact_name === artifactName ? requestedReading : undefined
              }
              overview={overview && (
                <>
                  {code.overview}
                  {!!domainViews.length && (
                    <nav className="run-domain-views" aria-label="分析中的样本与分布">
                      {domainViews.map((item) => (
                        <button type="button" key={item.id} ref={item.id === domainReading ? domainButton : undefined}
                          onClick={() => {
                            focusSwitch.current = true;
                            openDomain(item.id);
                          }}>
                          <Icon name="chart" size={15} /> {item.title}
                        </button>
                      ))}
                    </nav>
                  )}
                </>
              )}
              emphasizedIds={activeFinding ? markIds(activeFinding) : undefined}
              figureFindings={selected === "code" && (figureFindings.length || fileCitations.length)
                ? <FigureNotes research={code.research} key={selectionScope} table={table} findings={figureFindings}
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
              onReference={(reference, caption) => setCodeReference({scope: selectionScope, reference, caption})}
            />
            </FindingComparisons.Provider>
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
                  opening={objects.some(m => m.visualization_id === domainReading)
                    ? {
                        kind: "visualization", visualization_id: domainReading,
                        reading: opening?.reading, observation_material_id: opening?.observation_material_id,
                        object_keys: [...new Set(objects.filter(m => m.visualization_id === domainReading)
                          .flatMap(m => m.keys))],
                      }
                    : opening}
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
            {!!crossFigureFindings.length && (
              <section aria-label="跨图综合">
                <h3>跨图综合</h3>
                {findingList(crossFigureFindings)}
              </section>
            )}
            {!!analysisFindings.length && (
              <section aria-label="分析整体解读">
                <h3>分析整体解读</h3>
                {findingList(analysisFindings)}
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
