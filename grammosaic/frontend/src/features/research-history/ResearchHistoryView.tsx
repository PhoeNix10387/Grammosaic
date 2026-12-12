import { progressFor, useGroupProgress } from "../analysis/groupProgress";
import {
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  workspaceApi,
  type PathNode,
  type ResearchObjectReference,
  type ResearchPath,
} from "../../shared/api/workspace";
import { MarkdownReading } from "../../shared/MarkdownReading";
import Markdown from "react-markdown";
import type { MemoryEntry } from "../../shared/api/memory";
import { literatureAuthors, webReadingLabel } from "../../shared/literature";
import { PendingReferenceReading } from "../assistant/ReferenceReading";
import { ActivityCanvas, type HistoryGraphPlace } from "./ActivityCanvas";
import { Icon } from "../../shared/Icon";
import type { HistoryReader } from "./useHistoryWindow";
import { ResearchQuestionPath } from "./ResearchQuestionPath";
import { ResearchRecordDetail } from "./ResearchRecordDetail";
import {
  layoutResearchPath,
} from "./researchPathLayout";
import {
  historyDateBounds,
  isDiscussion,
  originalMessage,
  productNode,
  readableDate,
  record,
  savedWorkProjection,
  sourceKey,
  sourceNode,
  type Activity,
  type ActivityArrival,
  type HistoryReading,
  type HistorySelection,
  type HistorySource,
  type SourceRef,
} from "./researchHistoryProjection";
import "./research-history.css";

export type FindingOriginal =
  | { kind: "code"; id: string; artifact_name?: string | null; selection_ids?: string[] | null; row_indices?: number[] | null }
  | { kind: "common_sample"; id: string }
  | { kind: "visualization"; id: string; reading?: Extract<ResearchObjectReference, { kind: "visualization" }> }
  | { kind: "result"; id: string; input_id?: string; content_result_id?: string };
type Props = {
  reader?: HistoryReader;
  bookmark?: React.RefObject<HistoryGraphPlace | undefined>;
  question?: string;
  directory?: React.ReactNode;
  onOpenLatest?: () => void;
  research: string;
  version: string;
  path: ResearchPath | undefined;
  catalog: Awaited<ReturnType<typeof workspaceApi.activityWork>> | undefined;
  requestSavedWork?: () => void;
  active: boolean;
  selection?: HistorySelection;
  arrival?: ActivityArrival;
  onSelect: (selection: HistorySelection) => void;
  onOpen: (node: PathNode) => void;
  onOpenFinding?: (target: FindingOriginal) => void;
  onOpenSource?: (source: { document_id: string; release: string }) => void;
  onDiscuss?: (reference: ResearchObjectReference) => void;
};
const sourceLabels: Partial<Record<SourceRef["kind"], string>> = {
  message: "讨论",
  record: "研究判断",
  visualization: "研究图表",
  report: "研究报告",
  analysis: "分析",
  result: "分析结果",
  preparation: "资料准备",
  material: "材料",
  transform: "加工结果",
  reduction: "降维结果",
  operation: "实际操作",
  code: "分析产物",
  plan: "分析设置",
  literature: "参考文献",
  file: "文件",
  task: "工作详情",
  job: "执行详情",
  revision: "修订",
};
function sourceTitle(source: HistorySource) {
  return source.title && source.title !== source.ref.kind
    ? source.title
    : sourceLabels[source.ref.kind] ?? "研究内容";
}

const attention: Record<string, string> = {
  running: "进行中",
  queued: "排队中",
  waiting_for_input: "等待补充",
  failed: "未完成",
  interrupted: "已中断",
  needs_review: "待核实",
  stopped: "已停止",
};
const objects = new Set<SourceRef["kind"]>([
  "analysis",
  "plan",
  "visualization",
  "report",
  "result",
  "transform",
  "reduction",
  "preparation",
  "code",
  "literature",
]);

export function ResearchHistoryView(props: Props) {
  return <HistoryView key={props.research} {...props} />;
}

function HistoryView({
  reader,
  bookmark,
  research,
  version,
  question,
  directory,
  onOpenLatest,
  path,
  catalog,
  requestSavedWork,
  active,
  selection,
  arrival,
  onSelect,
  onOpen,
  onOpenFinding,
  onOpenSource,
  onDiscuss,
}: Props) {
  const [reading, setReading] = useState<HistoryReading>();
  const resume = useRef(reader?.place);
  const savedFilter = selection?.chronological ? resume.current?.filter : undefined;
  const [searchOpen, setSearchOpen] = useState(
    Boolean(savedFilter?.query || savedFilter?.after || savedFilter?.before),
  );
  const searchInput = useRef<HTMLInputElement>(null);
  const historyPane = useRef<HTMLElement>(null);
  const [query, setQuery] = useState(savedFilter?.query ?? "");
  const [after, setAfter] = useState(savedFilter?.after ?? "");
  const [before, setBefore] = useState(savedFilter?.before ?? "");
  const [mode, setMode] = useState<"overview" | "chronological">(selection?.chronological ? "chronological" : "overview");
  const [submitted, setSubmitted] = useState(savedFilter ?? {
    query: "",
    after: "",
    before: "",
  });
  useEffect(() => {
    if (!arrival || selection) return;
    setMode("overview");
    setSearchOpen(false);
    setQuery("");
    setAfter("");
    setBefore("");
    setSubmitted({ query: "", after: "", before: "" });
    setFallbackId(undefined);
  }, [arrival?.key, arrival?.activity]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [pageBusy, setPageBusy] = useState(false);
  const [fallbackId, setFallbackId] = useState<string>();
  const sourceHeading = useRef<HTMLHeadingElement>(null);
  const localHeading = useRef<HTMLHeadingElement>(null);
  const focusOriginal = useRef(false);
  const focusActivity = useRef(false);
  const recordReading = useRef<
    { base: string; current: string; activity?: string | null } | undefined
  >(undefined);
  const pageRequest = useRef<AbortController | null>(null);
  const readingScope = `${mode}:${submitted.query}:${submitted.after}:${submitted.before}:${mode === "overview" ? (selection?.activity_id ?? "") : ""}`;
  const [loadedScope, setLoadedScope] = useState("");
  const activities =
    catalog?.activities ?? reading?.activities ?? path?.activities ?? [];
  const chosenActivity = activities.find(
    (item) => item.id === selection?.activity_id,
  );
  const selectedSource = selection?.source ?? undefined;
  const searching = !!(submitted.query || submitted.after || submitted.before);
  const matchingActivities =
    submitted.query && !submitted.after && !submitted.before
      ? activities.filter((activity) =>
          `${activity.title}\n${activity.question}`
            .toLocaleLowerCase()
            .includes(submitted.query.toLocaleLowerCase()),
        )
      : [];
  const sourceListVisible =
    mode === "chronological" ||
    searching ||
    !!selection?.activity_id ||
    selectedSource?.kind === "message";
  const directRecord = !sourceListVisible && selectedSource?.kind === "record";
  const requestOptions = () => ({
    ...(mode === "overview" && !searching && selection?.activity_id
      ? { activity_id: selection.activity_id }
      : {}),
    ...(submitted.query ? { query: submitted.query } : {}),
    ...historyDateBounds(submitted.after, submitted.before),
    limit: 50,
  });

  useEffect(() => {
    pageRequest.current?.abort();
    setPageBusy(false);
    if (!active || !sourceListVisible) return;
    const controller = new AbortController();
    setBusy(true);
    setError("");
    // A live update refreshes already loaded pages without collapsing local reading.
    const limit =
      loadedScope === readingScope
        ? Math.max(50, reading?.sources.length ?? 50)
        : Math.max(50, resume.current?.count ?? 0);
    workspaceApi
      .history(
        research,
        { ...requestOptions(), limit: Math.min(limit, 1000) },
        controller.signal,
      )
      .then(
        (value) => {
          if (controller.signal.aborted) return;
          setReading(value);
          setLoadedScope(readingScope);
          setBusy(false);
        },
        (reason: Error) => {
          if (!controller.signal.aborted) {
            setError(reason.message);
            setBusy(false);
          }
        },
      );
    return () => controller.abort();
  }, [research, version, active, readingScope, sourceListVisible, retry]);

  useEffect(() => () => pageRequest.current?.abort(), []);
  useEffect(() => {
    if (!focusOriginal.current || !selectedSource) return;
    focusOriginal.current = false;
    const heading = directRecord ? localHeading.current : sourceHeading.current;
    const original = heading?.closest(directRecord ? ".history-local" : ".history-original");
    if (original) original.scrollTop = 0;
    heading?.focus({ preventScroll: true });
    heading?.scrollIntoView?.({ block: "nearest" });
  }, [selectedSource?.kind, selectedSource?.id]);
  useEffect(() => {
    if (
      !focusActivity.current ||
      !selection?.activity_id ||
      !localHeading.current
    )
      return;
    focusActivity.current = false;
    localHeading.current.focus({ preventScroll: true });
    localHeading.current.scrollIntoView?.({
      block: "start",
      behavior: "smooth",
    });
  }, [selection?.activity_id]);

  const currentReading = loadedScope === readingScope ? reading : undefined;
  const sources = currentReading?.sources ?? [];
  // These entries are views of existing objects. Only real activities can receive a discussion.
  const ungroupedId = "history:unassigned-work";
  const methodsByActivity = useMemo(() => {
    const groups = new Map<string, PathNode[]>();
    for (const item of catalog?.analyses ?? []) {
      const owner = item.activity_id ?? ungroupedId;
      const methods = groups.get(owner) ?? [];
      methods.push({ id: `history:method:${item.id}`, title: item.title, summary: "", status: item.status,
        kind: "work", role: "analysis", target: item.target });
      groups.set(owner, methods);
    }
    return groups;
  }, [catalog]);
  const work = useMemo(
    () => (path ? savedWorkProjection(path) : undefined),
    [path],
  );
  const fallbackNode = path?.nodes.find((node) => node.id === fallbackId);
  const judgmentSources = sources.filter(
    (source) =>
      source.ref.kind === "record" &&
      source.status !== "superseded" && source.status !== "retired" &&
      !source.ref.id.startsWith("operation:") &&
      (["finding", "expert_guidance", "reason"].includes(
        String(source.details?.record_type),
      ) ||
        source.details?.has_concern === true ||
        sourceNode(source.ref, path)?.role === "finding"),
  );
  const workByActivity = useMemo(() => {
    const byActivity = new Map<string, PathNode[]>();
    const visibleRuns = new Map((catalog?.analyses ?? [])
      .filter(item => item.target?.kind === "job").map(item => [item.target!.id, item.activity_id ?? ungroupedId]));
    const counts = new Map<string, number>();
    for (const item of catalog?.items ?? []) {
      if (item.method_id) counts.set(item.method_id, (counts.get(item.method_id) ?? 0) + 1);
    }
    for (const item of catalog?.items ?? []) {
      const distinguishRun = item.method_id && (counts.get(item.method_id) ?? 0) > 1 && item.run_at;
      const saved = path?.nodes.find(node => node.target?.kind === item.target.kind && node.target.id === item.target.id);
      const node: PathNode = {
        id: JSON.stringify(item.target),
        kind: "work", role: saved?.role ?? "analysis", status: saved?.status ?? "saved",
        summary: "", title: distinguishRun ? item.title + " · " + new Date(item.run_at!).toLocaleString("zh-CN", {
          month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit",
        }) : item.title,
        target: item.target,
      };
      for (const id of item.activity_ids.length ? item.activity_ids : [ungroupedId]) {
        if (item.target.kind === "job" && visibleRuns.get(item.target.id) === id) continue;
        const entries = byActivity.get(id) ?? [];
        if (!entries.some(entry => entry.id === node.id)) entries.push(node);
        byActivity.set(id, entries);
      }
    }
    return byActivity;
  }, [catalog, path]);
  const researchPath = catalog?.research_path;
  const showQuestionPath = Boolean(researchPath && (researchPath.question || researchPath.findings.length || researchPath.pending_judgments));
  const additionalWork = useMemo(() => {
    if (!researchPath) return [];
    const cited = researchPath.findings.flatMap(finding => finding.evidence.map(item => item.target));
    return [...(methodsByActivity.get(ungroupedId) ?? []), ...(workByActivity.get(ungroupedId) ?? [])]
      .filter(node => !cited.some(target => target.id === node.target?.id && target.kind === node.target.kind &&
        target.artifact_name === node.target.artifact_name && target.result_id === node.target.result_id));
  }, [researchPath, methodsByActivity, workByActivity]);
  const displayActivities = useMemo(() => {
    if (showQuestionPath) return activities;
    if (!methodsByActivity.has(ungroupedId) && !workByActivity.has(ungroupedId)) return activities;
    return [...activities, { id: ungroupedId, title: "研究中的分析与成果", question: "", created_at: "~", updated_at: "" }];
  }, [activities, methodsByActivity, workByActivity, showQuestionPath]);
  const products = sources.filter(
    (source) =>
      objects.has(source.ref.kind) &&
      !(mode === "overview" && chosenActivity && workByActivity.get(chosenActivity.id)?.some(node => {
        const target = productNode(source, path)?.target;
        return target && node.target?.kind === target.kind && node.target.id === target.id;
      })) &&
      !(
        source.ref.kind === "plan" && source.details?.plan_type === "numerical"
      ),
  );
  const discussion = sources.filter(isDiscussion);
  const currentProgress = progressFor(useGroupProgress(), selectedSource ? [selectedSource] : sources.map(source => source.ref));
  const selectedSummary = sources.find(
    (source) =>
      selectedSource && sourceKey(source.ref) === sourceKey(selectedSource),
  );
  const selectedNode = selectedSummary ? productNode(selectedSummary, path)
    : selectedSource ? sourceNode(selectedSource, path) : undefined;
  const renderOriginals = onOpenFinding
    ? (entry: MemoryEntry) => <FindingOriginals entry={entry} work={catalog?.items} open={onOpenFinding} />
    : undefined;
  if (
    selectedSource?.kind === "record" &&
    (recordReading.current?.current !== selectedSource.id ||
      recordReading.current?.activity !== selection?.activity_id)
  )
    recordReading.current = {
      base: selectedSource.id,
      current: selectedSource.id,
      activity: selection?.activity_id,
    };
  const recordBase =
    selectedSource?.kind === "record" ? recordReading.current!.base : undefined;

  function readingRecord(id: string) {
    if (
      !recordReading.current ||
      selectedSource?.kind !== "record" ||
      selectedSource.id === id
    )
      return;
    recordReading.current.current = id;
    onSelect({
      activity_id: selection?.activity_id ?? null,
      source: { kind: "record", id },
      ...(mode === "chronological" && { chronological: true }),
    });
  }

  function selectActivity(id: string) {
    focusActivity.current = true;
    setFallbackId(undefined);
    onSelect({ activity_id: id, source: null });
  }
  function openMatchedActivity(id: string) {
    setSearchOpen(false);
    setMode("overview");
    setQuery("");
    setAfter("");
    setBefore("");
    setSubmitted({ query: "", after: "", before: "" });
    selectActivity(id);
  }
  function selectSource(source: HistorySource) {
    focusOriginal.current = true;
    recordReading.current = undefined;
    onSelect({
      activity_id:
        mode === "overview" && chosenActivity
          ? chosenActivity.id
          : (source.primary_activity_id ?? source.activity_ids?.[0] ?? null),
      source: source.ref,
      ...(mode === "chronological" && { chronological: true }),
    });
  }
  function readRelation(activityId: string | null, recordId: string) {
    focusOriginal.current = true;
    recordReading.current = undefined;
    setFallbackId(undefined);
    onSelect({
      activity_id: activityId,
      source: { kind: "record", id: recordId },
    });
  }
  function selectWork(node: PathNode) {
    setFallbackId(node.id);
    onSelect({
      activity_id: null,
      source: node.record_id ? { kind: "record", id: node.record_id } : node.target && node.target.kind !== "common_sample"
        ? { kind: node.target.kind === "comparison_group" ? "preparation" : node.target.kind, id: node.target.id }
        : null,
    });
  }
  function overview() {
    setSearchOpen(false);
    setMode("overview");
    setQuery("");
    setAfter("");
    setBefore("");
    setSubmitted({ query: "", after: "", before: "" });
    setFallbackId(undefined);
    onSelect({ activity_id: null, source: null });
  }
  async function loadMore() {
    if (currentReading?.next_offset == null || pageBusy) return;
    pageRequest.current?.abort();
    const controller = new AbortController();
    pageRequest.current = controller;
    setPageBusy(true);
    try {
      const next = await workspaceApi.history(
        research,
        { ...requestOptions(), offset: currentReading.next_offset },
        controller.signal,
      );
      if (controller.signal.aborted) return;
      setReading((previous) =>
        previous
          ? {
              ...next,
              sources: [
                ...new Map(
                  [...previous.sources, ...next.sources].map((source) => [
                    sourceKey(source.ref),
                    source,
                  ]),
                ).values(),
              ],
            }
          : next,
      );
    } catch (reason) {
      if (!controller.signal.aborted)
        setError(reason instanceof Error ? reason.message : "读取失败");
    } finally {
      if (!controller.signal.aborted) setPageBusy(false);
    }
  }
  const discussActivity = () =>
    onDiscuss?.({
      kind: "activity",
      activity_id: chosenActivity?.id ?? selection?.activity_id ?? null,
      source: selectedSource ?? null,
    });

  const showGraph = mode === "overview" && !searching;
  const sourceList = useRef<HTMLDivElement>(null);
  const previousRow = useRef<HTMLButtonElement | null>(null);
  const returnToList = useRef(false);
  useLayoutEffect(() => {
    if (showGraph) return;
    if (selectedSource) {
      const row = sourceList.current?.querySelector<HTMLButtonElement>(".history-source.is-selected");
      if (!row) return;
      previousRow.current = row;
      row.scrollIntoView?.({ block: "nearest" });
    } else if (returnToList.current) {
      returnToList.current = false;
      const row = previousRow.current;
      if (row?.isConnected) {
        row.focus({ preventScroll: true });
        row.scrollIntoView?.({ block: "nearest" });
      } else {
        sourceList.current?.focus();
      }
    }
  }, [showGraph, selectedSource?.kind, selectedSource?.id, loadedScope]);
  function closeOriginal() {
    returnToList.current = true;
    onSelect({ chronological: true, activity_id: null, source: null });
  }
  useLayoutEffect(() => {
    const pane = historyPane.current;
    if (!pane || !reader) return;
    reader.capture = () => {
      const link = pane.querySelector<HTMLElement>("[data-evidence]:focus");
      const top = (selector: string) => pane.querySelector(selector)?.scrollTop ?? 0;
      return {
        filter: submitted,
        count: sources.length,
        list: top(".history-source-list"),
        original: top(showGraph ? ".history-local" : ".history-original"),
        path: top(".history-path-scroll"),
        expanded: Array.from(pane.querySelectorAll(".history-path-scroll details[open]"), disclosureKey),
        link: link ? evidenceKey(link) : undefined,
      };
    };
    return () => { reader.capture = undefined; };
  }, [reader, submitted, sources.length, showGraph]);

  useEffect(() => {
    const place = resume.current;
    const pane = historyPane.current;
    if (!place || !pane || (showGraph ? !catalog && !path : !currentReading)) return;
    resume.current = undefined;
    const pathScroll = pane.querySelector(".history-path-scroll");
    if (pathScroll) {
      pathScroll.querySelectorAll("details").forEach(details => {
        details.open = place.expanded.includes(disclosureKey(details));
      });
      pathScroll.scrollTop = place.path;
      if (place.link) {
        const link = Array.from(pathScroll.querySelectorAll<HTMLElement>("[data-evidence]"))
          .find(item => evidenceKey(item) === place.link);
        link?.focus({ preventScroll: true });
        link?.scrollIntoView({ block: "nearest" });
      }
    }
    if (sourceList.current) sourceList.current.scrollTop = place.list;
    const reader = pane.querySelector(showGraph ? ".history-local" : ".history-original");
    if (!reader || !place.original) return;
    // The original is loaded separately from the index. Wait for the saved
    // text before restoring its scroll offset, and stop on a new selection.
    const restore = () => {
      reader.scrollTop = place.original;
      if (reader.scrollTop >= place.original - 1) observer.disconnect();
    };
    const observer = new MutationObserver(restore);
    observer.observe(reader, { childList: true, subtree: true });
    restore();
    return () => observer.disconnect();
  }, [!!catalog, !!path, !!currentReading, showGraph, selectedSource?.kind, selectedSource?.id]);

  const showReader = sourceListVisible || directRecord || !!fallbackNode;
  const readingJudgment = directRecord && showQuestionPath && !displayActivities.length;
  const selectedFinding = readingJudgment && recordBase
    ? researchPath?.findings.find(item => item.id === recordBase)?.title ?? researchPath?.pending_judgments?.[recordBase]
    : undefined;
  const [readerLeft, setReaderLeft] = useState(false);
  useLayoutEffect(() => {
    if (!active || !showGraph || !showReader) return;
    function placeReader() {
      const pane = historyPane.current?.getBoundingClientRect();
      const panel = document.querySelector("#workspace-assistant.floating")?.getBoundingClientRect();
      setReaderLeft(Boolean(pane && panel?.width && pane.width > 760 &&
        panel.bottom > pane.top && panel.top < pane.bottom &&
        panel.left - pane.left > pane.right - panel.right));
    }
    placeReader();
    window.addEventListener("resize", placeReader);
    window.addEventListener("pointerup", placeReader);
    return () => {
      window.removeEventListener("resize", placeReader);
      window.removeEventListener("pointerup", placeReader);
    };
  }, [active, showGraph, showReader]);

  function closeReading() {
    const trigger = historyPane.current?.querySelector<HTMLButtonElement>(
      '.history-overview button[aria-pressed="true"]',
    );
    overview();
    trigger?.focus({ preventScroll: true });
    if (trigger?.closest(".history-question-path"))
      requestAnimationFrame(() => trigger.scrollIntoView?.({ block: "nearest" }));
  }

  const questionPath = showQuestionPath && researchPath && (
    <ResearchQuestionPath path={researchPath} onOpen={onOpen}
      selected={directRecord ? recordBase : undefined}
      onRead={id => readRelation(null, id)} additional={additionalWork} />
  );

  return (
    <section
      ref={historyPane}
      className="research-history"
    >
      <div className="history-toolbar">
        <header className="history-heading">
          <nav aria-label="历程阅读方式">
            <button
              aria-pressed={mode === "overview" && !searching}
              onClick={overview}
            >
              研究脉络
            </button>
            <button
              aria-pressed={mode === "chronological" && !searching}
              onClick={() => {
                setMode("chronological");
                onSelect({ ...selection, chronological: true });
                setSearchOpen(false);
                setQuery("");
                setAfter("");
                setBefore("");
                setSubmitted({ query: "", after: "", before: "" });
              }}
            >
              按时间阅读
            </button>
          </nav>
        </header>
        <button
          type="button"
          className="history-search-toggle"
          aria-label="查找研究原话"
          title="查找研究原话"
          aria-expanded={searchOpen}
          onClick={() => {
            if (searching && searchOpen) overview();
            else setSearchOpen(!searchOpen);
            if (!searchOpen)
              requestAnimationFrame(() => searchInput.current?.focus());
          }}
        >
          <Icon name="search" size={16} />
        </button>
        {directory}
        {onOpenLatest && (
          <button type="button" className="history-progress-action" onClick={onOpenLatest}
            aria-label="前往最新进展页面" title="前往最新进展页面">
            最新进展 <Icon name="arrow-right" size={15} />
          </button>
        )}
      </div>
      {searchOpen && (
          <form
            className="history-find"
            role="search"
            aria-label="查找研究原话"
            onSubmit={(event) => {
              event.preventDefault();
              onSelect({ chronological: true, activity_id: null, source: null });
              setSubmitted({ query: query.trim(), after, before });
              setMode("chronological");
            }}
          >
            <input
              type="search"
              ref={searchInput}
              aria-label="搜索原话、活动或判断"
              placeholder="搜索原话、活动或判断…"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
            <label>
              从{" "}
              <input
                type="date"
                aria-label="开始日期"
                value={after}
                onChange={(event) => setAfter(event.target.value)}
              />
            </label>
            <label>
              至{" "}
              <input
                type="date"
                aria-label="结束日期"
                value={before}
                min={after || undefined}
                onChange={(event) => setBefore(event.target.value)}
              />
            </label>
            <button type="submit">查找</button>
            {searching && (
              <button type="button" onClick={overview}>
                清除查找
              </button>
            )}
          </form>
        )}
      {error && (
        <p className="history-feedback" role="alert">
          历程暂未更新：{error}{" "}
          <button onClick={() => setRetry((value) => value + 1)}>重试</button>
        </p>
      )}
      <div
        className={[
          "history-scroll",
          !showGraph ? "is-timeline" : showReader ? "with-local-reader" : "is-overview-only",
          showGraph && showReader && readerLeft && "reader-left",
          readingJudgment && "is-judgment-reader",
        ].filter(Boolean).join(" ")}
      >
        {showGraph && (
          <div className="history-overview" aria-label="研究脉络画布">
            <div className={showQuestionPath ? "history-path-scroll" : "history-canvas-container"}>
            {questionPath && displayActivities.length > 0 ? (
              <details className="history-path-index">
                <summary>研究问题与判断{additionalWork.length ? "、其他成果" : ""}</summary>
                {questionPath}
              </details>
            ) : questionPath}
            {!catalog && !path && !error ? <div aria-busy="true" /> : displayActivities.length > 0 ? (
              <ActivityCanvas
                research={research}
                bookmark={bookmark}
                findings={catalog?.finding_titles}
                activities={displayActivities}
                methodsByActivity={methodsByActivity}
                ungroupedId={ungroupedId}
                workByActivity={workByActivity}
                onOpenWork={onOpen}
                selected={selection?.activity_id ?? arrival?.activity}
                arrival={arrival}
                onSelect={selectActivity}
                onClearReading={overview}
                onReadRelation={readRelation}
              />
            ) : showQuestionPath ? null : work?.nodes.length ? (
              <SavedWorkCanvas
                value={work}
                selected={fallbackId}
                onSelect={selectWork}
              />
            ) : (
              <div className="history-empty">
                {question ? <div className="history-origin"><span>研究问题</span><blockquote>{question}</blockquote></div> : <p>暂无研究活动</p>}
                {catalog && !path && requestSavedWork && <button onClick={requestSavedWork}>查看已保存的工作关系</button>}
              </div>
            )}
            </div>
          </div>
        )}
        {sourceListVisible && (
          <section
            className="history-local"
            aria-label={
              chosenActivity && !searching && mode === "overview"
                ? "活动内容"
                : "查找与时间阅读"
            }
          >
            {showGraph && (
              <header className="history-local-heading">
                <h3 ref={localHeading} tabIndex={-1}>
                  {chosenActivity?.title ?? "有关讨论"}
                </h3>
                {chosenActivity && !selectedSource && onDiscuss && (
                  <button
                    className="history-discuss-activity"
                    onClick={discussActivity}
                    aria-label="围绕这项活动讨论"
                    title="围绕这项活动讨论"
                  >
                    <Icon name="chat" size={16} />
                  </button>
                )}
                <button
                  className="history-close-reader"
                  onClick={closeReading}
                  aria-label="关闭活动阅读"
                  title="关闭活动阅读"
                >
                  <Icon name="close" size={16} />
                </button>
              </header>
            )}
            <div className="history-local-context">
              {currentProgress && (selectedSource || chosenActivity) && <small>当前进展 · {currentProgress.label}</small>}
              {showGraph && !chosenActivity?.reviewed_change && chosenActivity?.question && chosenActivity.question.trim() !== chosenActivity.title.trim() && (
                <MarkdownReading text={chosenActivity.question} />
              )}
              {searching && currentReading && (
                <p>
                  找到 {currentReading.total} 项原内容
                  {matchingActivities.length > 0
                    ? ` · ${matchingActivities.length} 项活动`
                    : ""}
                </p>
              )}
            </div>
            {searching && matchingActivities.length > 0 && (
              <section
                className="history-matching-activities"
                aria-label="匹配的研究活动"
              >
                {matchingActivities.map((activity) => (
                  <button
                    key={activity.id}
                    onClick={() => openMatchedActivity(activity.id)}
                  >
                    <span>研究活动</span>
                    <strong>{activity.title}</strong>
                    {activity.question && <p>{activity.question}</p>}
                  </button>
                ))}
              </section>
            )}
            {chosenActivity && mode === "overview" && !searching && (
              <>
                {chosenActivity.reviewed_change && (
                  <section className="history-reviewed-change" aria-label="修订后的解释">
                    <h4>{chosenActivity.reviewed_change.title}</h4>
                    <p><strong>{chosenActivity.reviewed_change.needs_review ? "待复核判断" : "现判断"}</strong> {chosenActivity.reviewed_change.current}</p>
                    {chosenActivity.reviewed_change.reason && <p><strong>修订依据</strong> {chosenActivity.reviewed_change.reason}</p>}
                    <details><summary>查看原判断</summary><p>{chosenActivity.reviewed_change.previous}</p></details>
                  </section>
                )}
                {judgmentSources.length > 0 && (
                  <section className="history-judgments" aria-label="当前判断">
                    <h4>判断与推进理由</h4>
                    {judgmentSources.map((source) => (
                      <button
                        key={sourceKey(source.ref)}
                        onClick={() => selectSource(source)}
                      >
                        <strong>
                          {sourceTitle(source)}
                        </strong>
                        {attention[source.status ?? ""] && (
                          <span>{attention[source.status!]}</span>
                        )}
                        {source.excerpt && source.excerpt !== source.title && (
                          <p>{source.excerpt}</p>
                        )}
                      </button>
                    ))}
                  </section>
                )}
                {!!products.length && (
                  <section className="history-products" aria-label="实际成果">
                    <h4>实际成果</h4>
                    <div>
                      {products.map((source) => (
                        <button
                          key={sourceKey(source.ref)}
                          onClick={() => {
                            const node = productNode(source, path);
                            if (node?.target && node.target.kind !== "task")
                              onOpen(node);
                            else selectSource(source);
                          }}
                        >
                          {sourceLabels[source.ref.kind] !== sourceTitle(source) && (
                            <span>{sourceLabels[source.ref.kind]}</span>
                          )}
                          <strong>{sourceTitle(source)}</strong>
                          {attention[source.status ?? ""] && (
                            <small>{attention[source.status!]}</small>
                          )}
                        </button>
                      ))}
                    </div>
                  </section>
                )}
                {activities.some(
                  (activity) => activity.parent_id === chosenActivity.id,
                ) && (
                  <div className="history-child-links">
                    {activities
                      .filter(
                        (activity) => activity.parent_id === chosenActivity.id,
                      )
                      .map((activity) => (
                        <button
                          key={activity.id}
                          onClick={() => selectActivity(activity.id)}
                        >
                          {activity.title} →
                        </button>
                      ))}
                  </div>
                )}
              </>
            )}
            {busy && <p role="status">正在读取历程…</p>}
            {!busy && currentReading?.total === 0 && (
              <p className="history-feedback">
                {searching
                  ? "没有找到相关原话或研究记录。"
                  : "这项活动还没有直接关联的讨论，可从子活动继续阅读。"}
              </p>
            )}
            <div className="history-reading-columns">
              <div
                className="history-source-list"
                ref={sourceList}
                tabIndex={-1}
                aria-label={
                  chosenActivity && mode === "overview"
                    ? "有关讨论"
                    : "原内容列表"
                }
              >
                {chosenActivity && mode === "overview" && !searching ? (
                  <>
                    {!!discussion.length && <h4>有关讨论</h4>}
                    {discussion.map((source) => (
                      <SourceRow
                        key={sourceKey(source.ref)}
                        source={source}
                        activities={activities}
                        selected={selectedSource}
                        onSelect={selectSource}
                      />
                    ))}
                  </>
                ) : (
                  sources.map((source) => (
                    <SourceRow
                      key={sourceKey(source.ref)}
                      source={source}
                      activities={activities}
                      selected={selectedSource}
                      onSelect={selectSource}
                    />
                  ))
                )}
                {currentReading?.next_offset != null && (
                  <button
                    className="history-more"
                    disabled={pageBusy}
                    onClick={() => void loadMore()}
                  >
                    {pageBusy ? "正在读取…" : "继续读取较晚内容"}
                  </button>
                )}
              </div>
              {selectedSource && (
                <section className="history-original" aria-label="原内容阅读">
                  <header className="history-original-heading">
                    <h4 tabIndex={-1} ref={sourceHeading}>
                      {selectedSummary ? sourceTitle(selectedSummary) : sourceLabels[selectedSource.kind] ?? "原内容"}
                    </h4>
                    {onDiscuss && (
                      <button
                        className="history-discuss-source"
                        onClick={discussActivity}
                        title="从这条原内容继续讨论"
                        aria-label="从这条原内容继续讨论"
                      >
                        <Icon name="chat" size={16} />
                      </button>
                    )}
                    {!showGraph && <button type="button" aria-label="返回原内容列表" title="返回原内容列表"
                      onClick={closeOriginal}><Icon name="close" size={16} /></button>}
                  </header>
                  {selectedSource.kind === "record" ? (
                    <ResearchRecordDetail
                      research={research}
                      id={recordBase!}
                      revision={version}
                      onReadingChange={readingRecord}
                      renderOriginals={renderOriginals}
                    />
                  ) : (
                    <OriginalContent
                      research={research}
                      source={selectedSource}
                      version={version}
                      onOpenSource={onOpenSource}
                      onOpen={
                        selectedNode ? () => onOpen(selectedNode) : undefined
                      }
                    />
                  )}
                </section>
              )}
            </div>
          </section>
        )}
        {!sourceListVisible && fallbackNode && (
          <section className="history-local" aria-label="已保存工作">
            <header className="history-local-heading">
              <h3>{fallbackNode.title}</h3>
              <button onClick={() => onOpen(fallbackNode)}>打开原成果</button>
              <button
                className="history-close-reader"
                onClick={closeReading}
                aria-label="关闭活动阅读"
                title="关闭活动阅读"
              >
                <Icon name="close" size={16} />
              </button>
            </header>
            <MarkdownReading text={fallbackNode.summary} />
            <div className="history-fallback-records">
              {path?.edges
                .filter(
                  (edge) =>
                    edge.source === fallbackNode.id ||
                    edge.target === fallbackNode.id,
                )
                .map((edge) =>
                  path.nodes.find(
                    (node) =>
                      node.id ===
                      (edge.source === fallbackNode.id
                        ? edge.target
                        : edge.source),
                  ),
                )
                .filter(
                  (node): node is PathNode => !!node && node.kind === "finding",
                )
                .filter(
                  (node, index, all) =>
                    all.findIndex((item) => item.id === node.id) === index,
                )
                .map((node) => (
                  <article key={node.id}>
                    <h4>{node.title}</h4>
                    <MarkdownReading text={node.summary} />
                    {node.record_id && (
                      <button
                        onClick={() =>
                          onSelect({
                            source: { kind: "record", id: node.record_id! },
                            activity_id: null,
                          })
                        }
                      >
                        读取完整判断
                      </button>
                    )}
                  </article>
                ))}
            </div>
            <button onClick={() => setMode("chronological")}>
              查找当时讨论
            </button>
          </section>
        )}
        {directRecord && (
          <section className="history-local" aria-label="研究判断">
            {!fallbackNode && <header className="history-local-heading">
              <h3 ref={localHeading} tabIndex={-1}>{selectedFinding || "研究判断"}</h3>
              <button className="history-close-reader" onClick={closeReading} aria-label="关闭判断阅读" title="关闭判断阅读"><Icon name="close" size={16} /></button>
            </header>}
            <ResearchRecordDetail
              research={research}
              id={recordBase!}
              revision={version}
              onReadingChange={readingRecord}
              renderOriginals={renderOriginals}
            />
          </section>
        )}
      </div>
    </section>
  );
}

// Two findings may cite the very same table or drawing.
function evidenceKey(link: HTMLElement) {
  return JSON.stringify([link.closest<HTMLElement>("[data-finding]")?.dataset.finding, link.dataset.evidence]);
}

function disclosureKey(element: Element) {
  return element.closest<HTMLElement>("[data-finding]")?.dataset.finding ?? element.className;
}

function SourceRow({
  source,
  selected,
  activities,
  onSelect,
}: {
  source: HistorySource;
  selected?: SourceRef;
  activities: Activity[];
  onSelect: (source: HistorySource) => void;
}) {
  const activity = activities.find(
    (item) =>
      item.id === (source.primary_activity_id ?? source.activity_ids?.[0]),
  );
  const title = sourceTitle(source);
  const type = sourceLabels[source.ref.kind] ?? "研究内容";
  const excerpt = source.excerpt?.trim();
  const generic = title === type ||
    (source.ref.kind === "message" && ["用户消息", "助手交付", "助手回复"].includes(title));
  // Keep literal user text. Assistant excerpts are inside a button, so flatten links and images.
  const summary = excerpt && source.ref.kind === "message" && source.details?.event_kind !== "message" ? (
    <Markdown
      allowedElements={["strong", "em", "code", "br", "img"]}
      unwrapDisallowed
      components={{ img: ({ alt }) => <span>{alt}</span> }}
    >
      {/* A sentence excerpt can end before the closing emphasis marker. */}
      {excerpt.replace(/^\*\*(?=[^*]+$)/, "")}
    </Markdown>
  ) : excerpt;
  return (
    <button
      className={`history-source${selected && sourceKey(selected) === sourceKey(source.ref) ? " is-selected" : ""}`}
      aria-current={selected && sourceKey(selected) === sourceKey(source.ref) ? "true" : undefined}
      data-source={sourceKey(source.ref)}
      onClick={() => onSelect(source)}
    >
      <span className="history-source-meta">
        <time dateTime={source.created_at ?? undefined}>{readableDate(source.created_at)}</time>
        <span>{generic && excerpt ? title : type}</span>
      </span>
      <span className="history-source-content">
        <strong>{generic && excerpt ? summary : title}</strong>
        {!generic && excerpt && excerpt !== title && <span>{summary}</span>}
        {activity && <small>{activity.title}</small>}
      </span>
      {attention[source.status ?? ""] && (
        <span className="history-attention">{attention[source.status!]}</span>
      )}
    </button>
  );
}

function FindingOriginals({ entry, open, work }: {
  work?: Awaited<ReturnType<typeof workspaceApi.activityWork>>["items"];
  entry: MemoryEntry;
  open: (target: FindingOriginal) => void;
}) {
  if (entry.record_type !== "finding" || entry.closure_review) return null;
  const originals = new Map<string, FindingOriginal>();
  const targets = [...(entry.targets ?? []), ...(entry.evidence_objects ?? [])];
  const artifactRuns = new Set(targets
    .filter((target) => target.kind === "code" && target.artifact_name)
    .map((target) => target.id));
  for (const target of targets) {
    if (target.kind !== "code" && target.kind !== "result" && target.kind !== "common_sample" && target.kind !== "visualization") continue;
    if (target.kind === "code" && !target.artifact_name && artifactRuns.has(target.id))
      continue;
    if (target.kind === "code" && target.artifact_name && !target.row_indices?.length && !target.selection_ids?.length &&
        targets.some(other => other.id === target.id && other.artifact_name === target.artifact_name &&
          (other.selection_ids?.length || other.row_indices?.length))) continue;
    const original: FindingOriginal = target.kind === "code"
      ? { kind: target.kind, id: target.id, artifact_name: target.artifact_name ?? null, ...(target.selection_ids?.length ? { selection_ids: target.selection_ids } : {}), ...(target.row_indices?.length ? { row_indices: target.row_indices } : {}) }
      : { kind: target.kind, id: target.id };
    originals.set(JSON.stringify(original), original);
  }
  // Bind the cited working method to the exact result saved with this judgment.
  const methods = new Set(targets.filter(t => t.kind === "plan").map(t => t.id));
  const names = new Map((work ?? []).filter(w => w.target.result_id).map(w => [w.target.result_id, w]));
  for (const binding of entry.bindings ?? []) {
    const id = binding.analysis_result;
    if (!id) continue;
    const originalMethod = names.get(id)?.method_id;
    if ((originalMethod && methods.has(originalMethod)) || (binding.analysis_plan && methods.has(binding.analysis_plan))) {
      const original: FindingOriginal = { kind: "result", id };
      originals.set(JSON.stringify(original), original);
    }
  }
  if (!originals.size) return null;
  const resultLabel = (target: FindingOriginal) => target.kind === "result"
    ? (names.get(target.id)?.method_id ? names.get(target.id)!.title : "打开原分析结果")
    : target.kind === "visualization" ? "打开原探索视图"
    : target.kind === "common_sample" ? (target.id.endsWith("/exact_glottocode") ? "查看精确匹配的共同样本" : "查看共同样本")
    : target.selection_ids?.length ? `查看原图选区（${target.selection_ids.length} 项）`
    : target.row_indices?.length ? `查看原表选区（${target.row_indices.length} 行）`
    : target.artifact_name ? `打开 ${target.artifact_name}` : "打开原代码运行";
  const counts = new Map<string, number>();
  for (const target of originals.values()) {
    const label = resultLabel(target);
    counts.set(label, (counts.get(label) ?? 0) + 1);
  }
  return (
    <section className="research-record-detail-references" aria-label="原成果">
      <h4>原成果</h4>
      {[...originals].map(([key, target]) => {
        const label = resultLabel(target);
        return (
          <button key={key} type="button" onClick={() => open(target)} title={target.id}>
            {label}{(counts.get(label) ?? 0) > 1 ? ` · ${target.id.slice(0, 8)}` : ""}
          </button>
        );
      })}
    </section>
  );
}

function OriginalContent({
  research,
  source,
  version,
  onOpen,
  onOpenSource,
}: {
  research: string;
  source: SourceRef;
  version: string;
  onOpen?: () => void;
  onOpenSource?: Props["onOpenSource"];
}) {
  const [value, setValue] = useState<{ key: string; body: unknown }>();
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const key = sourceKey(source);
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    workspaceApi
      .historySource(research, source.kind, source.id, controller.signal)
      .then(
        (body) => {
          if (!controller.signal.aborted) setValue({ key, body });
        },
        (reason: Error) => {
          if (!controller.signal.aborted) setError(reason.message);
        },
      );
    return () => controller.abort();
  }, [research, key, source.kind === "message" ? null : version, retry]);
  const current = value?.key === key ? value.body : undefined;
  const body = record(current);
  const message = originalMessage(current);
  const text =
    message.text ||
    [body.summary, body.description, body.content, body.text].find(
      (item): item is string => typeof item === "string",
    ) ||
    "";
  return (
    <div className="history-original-body" data-original-source={key}>
      {error && (
        <p role="alert">
          原内容暂未读取：{error}{" "}
          <button onClick={() => setRetry((value) => value + 1)}>重试</button>
        </p>
      )}
      {current === undefined ? (
        <p role="status">正在读取原内容…</p>
      ) : (
        <>
          {source.kind === "message" && (
            <p className="history-source-meta">
              {message.assistant ? "助手原回复" : "研究者原话"}
              {typeof body.at === "string" && ` · ${readableDate(body.at)}`}
            </p>
          )}
          {source.kind === "literature" ? (
            <LiteratureOriginal body={body} onOpenSource={onOpenSource} />
          ) : source.kind === "transform" || source.kind === "reduction" ? (
            <PendingReferenceReading
              research={research}
              reference={
                source.kind === "transform"
                  ? { kind: "transform", variable_id: source.id }
                  : { kind: "reduction", calculation_id: source.id }
              }
              measurementVersion={version}
            />
          ) : text ? (
            <MarkdownReading text={text} />
          ) : (
            <p>这项内容保存在原工作对象中。</p>
          )}
          {!!message.references.length && (
            <p className="history-source-meta">
              附有 {message.references.length} 项研究对象
            </p>
          )}
          {onOpen && source.kind !== "message" && (
            <button onClick={onOpen}>打开原成果</button>
          )}
        </>
      )}
    </div>
  );
}

function LiteratureOriginal({ body, onOpenSource }: {
  body: Record<string, unknown>;
  onOpenSource: Props["onOpenSource"];
}) {
  const authors = Array.isArray(body.authors) ? literatureAuthors(body.authors) : "";
  const year = typeof body.year === "number" || typeof body.year === "string" ? body.year : null;
  const saved = record(body.saved_reading);
  const passages = [
    saved.summary,
    saved.snippet,
    ...(Array.isArray(saved.passages) ? saved.passages : []),
  ].filter((value): value is string => typeof value === "string" && !!value);
  const { document_id, release, url } = body;
  return (
    <>
      {(authors || year) && <p>{[authors, year].filter(Boolean).join(" · ")}</p>}
      {body.origin === "web" ? (
        <>
          <p>{webReadingLabel(typeof body.reading_scope === "string" ? body.reading_scope : undefined)}</p>
          {typeof url === "string" && /^https?:\/\//i.test(url) && (
            <a href={url} target="_blank" rel="noreferrer">打开网页</a>
          )}
          {!!passages.length && (
            <details>
              <summary>查看保存的原文</summary>
              <MarkdownReading text={[...new Set(passages)].join("\n\n")} />
            </details>
          )}
        </>
      ) : body.readable && typeof document_id === "string" && typeof release === "string" && onOpenSource ? (
        <button type="button" onClick={() => onOpenSource({ document_id, release })}>阅读全文</button>
      ) : (
        <p>仅书目信息，未提供可读全文。</p>
      )}
    </>
  );
}

function SavedWorkCanvas({
  value,
  selected,
  onSelect,
}: {
  value: ResearchPath;
  selected?: string;
  onSelect: (node: PathNode) => void;
}) {
  const marker = useId().replaceAll(":", "");
  const layout = useMemo(
    () => layoutResearchPath(value, undefined, { orderingEdges: value.edges }),
    [value],
  );
  return (
    <div className="history-work-canvas">
      <svg
        role="group"
        aria-label="已保存工作的科学关系"
        viewBox={`0 0 ${layout.width} ${layout.height}`}
        style={{
          width: layout.width * 0.9,
          height: layout.height * 0.9,
          minWidth: layout.width * 0.9,
        }}
      >
        <defs>
          <marker
            id={marker}
            viewBox="0 0 8 8"
            refX="7"
            refY="4"
            markerWidth="7"
            markerHeight="7"
            orient="auto-start-reverse"
          >
            <path d="M0 0L8 4L0 8" fill="var(--color-decoration-line)" />
          </marker>
        </defs>
        {value.edges.map((edge) => (
          <path
            key={edge.id}
            className="history-work-edge"
            d={layout.paths.get(edge.id)}
            fill="none"
            markerEnd={`url(#${marker})`}
          >
            <title>{edge.reason || edge.label}</title>
          </path>
        ))}
        {value.nodes.map((node) => {
          const position = layout.positions.get(node.id);
          return (
            position && (
              <foreignObject
                key={node.id}
                x={position.x}
                y={position.y}
                width={position.width}
                height={position.height}
              >
                <button
                  className={`history-work-node${selected === node.id ? " is-selected" : ""}`}
                  aria-pressed={selected === node.id}
                  onClick={() => onSelect(node)}
                >
                  <span>
                    {node.role === "comparison"
                      ? "实际对照"
                      : node.role === "report"
                        ? "研究报告"
                        : "研究工作"}
                  </span>
                  <strong>{node.title}</strong>
                  {node.summary && <p>{node.summary}</p>}
                  {attention[node.status] && (
                    <small>{attention[node.status]}</small>
                  )}
                </button>
              </foreignObject>
            )
          );
        })}
      </svg>
    </div>
  );
}
