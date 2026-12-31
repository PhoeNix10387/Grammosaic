import { sourceLabel } from "../../shared/literature";
import { ActionHint } from "../../shared/ActionHint";
import { databaseName, sourceMaterialState, type MaterialReadingSummary } from "../../shared/materials";
import {
  Fragment,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
  type CSSProperties,
  type ComponentProps,
} from "react";
import { candidateGroupsForTask, type Task } from "../assistant/taskState";
import type { components } from "../../shared/api/generated";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import type { CardRef } from "../../shared/contracts";
import type { Study } from "../../shared/study";
import { ReferencedDefinition, variableLabel } from "./ReferencedDefinition";
import { Card, type DefinitionSource } from "./VariableDefinition";
import { MarkdownReading } from "../../shared/MarkdownReading";
import { Icon } from "../../shared/Icon";
import { VariableLookup, variableStatus } from "./VariableLookup";

type Measurement = { id: string; sha256: string };
const measurementKey = (value: Measurement) =>
  JSON.stringify([value.id, value.sha256]);
type Candidate = components["schemas"]["Candidate"];
type CandidateGroup = components["schemas"]["CandidateGroup"];
const groupCandidates = (group: CandidateGroup) => [
  ...group.candidates,
  ...(group.adjacent_candidates ?? []),
];
const mergeCandidates = (
  previous: Candidate[] = [],
  next: Candidate[] = [],
) => [
  ...new Map(
    [...previous, ...next].map((item) => [item.measurement.id, item]),
  ).values(),
];
// Branch numbers are local to a search. A new opinion is scoped to one question and concept.
const questionKey = (task?: Task) =>
  task?.result?.direction?.id ?? task?.inquiry_id;
const branchKey = ({ concept }: CandidateGroup["branch"]) => concept.trim();
const definitionLabel = (candidate: Candidate) => {
  switch (candidate.definition_status) {
    case "source_text":
      return "助手已查原文";
    case "definition":
      return "助手已读定义";
    case "codes_only":
      return "仅查到编码";
    default:
      return "定义待核查";
  }
};
const sentences = new Intl.Segmenter(undefined, { granularity: "sentence" });
const paragraphs = (value: string) =>
  value
    .replace(/^#{1,6}[^\r\n]*(?:\r?\n|$)/gm, "")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .split(/\n\s*\n/)
    .map((paragraph) => paragraph.replace(/\s+/g, " ").trim());
const candidateExcerpt = (candidate: Candidate) => {
  const card = candidate.card;
  const parameter = card?.parameter;
  const context = card?.context;
  const labels = [candidate.name, candidate.measurement.id].map((label) =>
    label
      .trim()
      .replace(/[.!?。！？]+$/, "")
      .toLowerCase(),
  );
  const sources = [
    candidate.measurement_definition?.definition,
    card?.description,
    card?.definition,
    parameter && typeof parameter === "object" && "Description" in parameter
      ? parameter.Description
      : undefined,
    parameter && typeof parameter === "object" && "description" in parameter
      ? parameter.description
      : undefined,
    candidate.definition,
    context && typeof context === "object" && "chapter_text" in context
      ? context.chapter_text
      : undefined,
    candidate.source_summary,
  ];
  for (const source of sources) {
    if (typeof source !== "string") continue;
    for (const paragraph of paragraphs(source)) {
      for (const { segment } of sentences.segment(paragraph)) {
        const sentence = segment.trim();
        if (
          sentence &&
          !labels.includes(sentence.replace(/[.!?。！？]+$/, "").toLowerCase())
        )
          return sentence;
      }
    }
  }
};

// A candidate can outlive its catalogue card. Keep its own evidence and
// assessment together, without asking the current catalogue for a substitute.
function CandidateCard({ saved, research, ...props }: ComponentProps<typeof Card> & {
  saved?: Candidate; research: string;
}) {
  if (!saved) return <Card {...props} />;
  const text = saved.measurement_definition?.definition || saved.definition;
  return (
    <section className="variable-reading" aria-label="查找时的候选">
      <header className="variable-reading-heading">
        <div>
          <p className="variable-reading-identity">查找时的候选　{variableLabel(saved.measurement.id)}</p>
          <h1>{saved.name}</h1>
        </div>
        <ReferencedDefinition research={research}
          basis={{ measurement: saved.measurement, definition: saved.measurement_ref }} />
      </header>
      <div className="card-reader" hidden={!!props.sourcePreview}>
        {text && <MarkdownReading text={text} />}
        {props.relatedContent}
        {props.assessmentContent}
        {props.assessmentAction}
      </div>
      {props.sourcePreview && <>
        <button type="button" onClick={props.closeSource}>返回候选</button>
        {props.sourcePreview}
      </>}
    </section>
  );
}

export function Candidates({
  study,
  task,
  requestedGroup,
  tasks = [],
  cards: catalogue,
  readings,
  openCard,
  openSource,
  sourcePreview,
  closeSource,
  assess,
  save,
  retry,
  onDiscussionReference,
}: {
  study: Study;
  onDiscussionReference?: (reference: ResearchObjectReference | null) => void;
  task?: Task;
  /** A new request object explicitly returns to this saved group's beginning. */
  requestedGroup?: { id: string };
  tasks?: Task[];
  cards?: CardRef[];
  readings?: ReadonlyMap<string, MaterialReadingSummary>;
  openCard?: (card: CardRef) => void;
  openSource?: (source: DefinitionSource) => void;
  sourcePreview?: ReactNode;
  closeSource?: () => void;
  assess?: (measurement: Measurement, concept: string) => Promise<unknown>;
  save?: (measurements: Measurement[]) => Promise<void>;
  retry?: (description: string, supplement: boolean) => Promise<void>;
}) {
  const cards = catalogue ?? [];
  const draft = study.context.candidates;
  const { groups, groupIds, history } = useMemo(() => {
    const saved = new Map<string, CandidateGroup>();
    const groupIds = new Map<string, string>();
    const batchIndex = tasks.findIndex((value) => value.id === task?.id);
    const earlierTasks = batchIndex < 0 ? tasks : tasks.slice(0, batchIndex);
    const history = [...earlierTasks, ...(task ? [task] : [])];
    for (const search of history) {
      // Opening searches can precede the first named question. Retain their cards, but
      // never transfer a judgment from one explicit question into another.
      if (questionKey(search) && questionKey(search) !== questionKey(task))
        continue;
      for (const group of candidateGroupsForTask(search)) {
        // Search branches can reuse local IDs for different concepts.
        const key = branchKey(group.branch);
        const id =
          groupIds.get(key) ??
          (saved.has(group.branch.id)
            ? `${search.id}:${group.branch.id}`
            : group.branch.id);
        groupIds.set(key, id);
        const previous = saved.get(id);
        const pending = !search.result?.candidate_groups?.length;
        const previousIds = new Set(
          previous
            ? groupCandidates(previous).map((item) => item.measurement.id)
            : [],
        );
        const newer = new Set(
          groupCandidates(group).map((item) => item.measurement.id),
        );
        const replaceLane = (old: Candidate[] = [], next: Candidate[] = []) =>
          mergeCandidates(
            old.filter((item) => pending || !newer.has(item.measurement.id)),
            next.filter(
              (item) => !pending || !previousIds.has(item.measurement.id),
            ),
          );
        saved.set(id, {
          ...group,
          branch: { ...group.branch, id },
          candidates: replaceLane(previous?.candidates, group.candidates),
          adjacent_candidates: replaceLane(
            previous?.adjacent_candidates,
            group.adjacent_candidates,
          ),
        });
      }
    }
    return { groups: [...saved.values()], groupIds, history };
  }, [tasks, task]);
  const [selected, setSelected] = useState(draft?.selected ?? []);
  const [supplement, setSupplement] = useState(false);
  const supplementId = useId();
  const excerptId = useId();
  const supplementButton = useRef<HTMLButtonElement>(null);
  const wasSupplementOpen = useRef(false);
  const [description, setDescription] = useState("");
  const descriptionField = useRef<HTMLTextAreaElement>(null);
  const [lookup, setLookup] = useState(false);
  const canLookUp = !!(cards.length && openCard && save);
  const browsing = canLookUp && lookup;
  const [listWidth, setListWidth] = useState(270);
  const browser = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; width: number } | null>(null);
  const [concept, setConcept] = useState(draft?.group_id ?? "");
  const [active, setActive] = useState(
    draft?.active ? measurementKey(draft.active) : "",
  );
  const [detail, setDetail] = useState(draft?.detail ?? false);
  const [page, setPage] = useState(draft?.page ?? 0);
  const [error, setError] = useState("");
  const [activity, setActivity] = useState("");
  const [saving, setSaving] = useState<"lookup" | "candidates">();
  const busy = !!activity || saving === "candidates";
  const [added, setAdded] = useState<Measurement[]>([]);
  const list = useRef<HTMLDivElement>(null);
  const previewButton = useRef<HTMLButtonElement | null>(null);
  const readingPanel = useRef<HTMLElement>(null);
  const assessmentSourceTrigger = useRef<HTMLButtonElement | null>(null);
  const wasShowingSource = useRef(false);
  const focusTarget = useRef<HTMLElement | "reading" | null>(null);
  const positions = useRef(new Map<string, number>());
  const readingPositions = useRef(new Map<string, number>());
  const appliedGroup = useRef<typeof requestedGroup>(undefined);
  const [readingRequest, setReadingRequest] = useState(0);
  const draftRef = useRef(draft);
  useLayoutEffect(() => {
    draftRef.current = draft;
  }, [draft]);
  const patch = (value: Partial<NonNullable<typeof draft>>) => {
    if (!draftRef.current) return;
    const next = { ...draftRef.current, ...value };
    draftRef.current = next;
    study.updateContext({ candidates: next });
  };
  useLayoutEffect(() => {
    positions.current.clear();
    readingPositions.current.clear();
    setConcept(draft?.group_id ?? "");
    setSelected(draft?.selected ?? []);
    setPage(draft?.page ?? 0);
    setActive(draft?.active ? measurementKey(draft.active) : "");
    setDetail(draft?.detail ?? false);
  }, [draft?.task_id]);
  useLayoutEffect(() => {
    if (!requestedGroup || appliedGroup.current === requestedGroup) return;
    setLookup(false);
    const source = candidateGroupsForTask(task).find(
      (value) => value.branch.id === requestedGroup.id,
    );
    const id = source
      ? groupIds.get(branchKey(source.branch))
      : requestedGroup.id;
    const requested = groups.find((value) => value.branch.id === id);
    if (!requested) return;
    appliedGroup.current = requestedGroup;
    positions.current.set(`${requested.branch.id}::0`, 0);
    for (const candidate of groupCandidates(requested))
      readingPositions.current.delete(measurementKey(candidate.measurement));
    setConcept(requested.branch.id);
    setPage(0);
    setActive("");
    setDetail(false);
    setReadingRequest((value) => value + 1);
    patch({
      group_id: requested.branch.id,
      page: 0,
      active: null,
      detail: false,
      scroll: 0,
      reading_scroll: 0,
    });
    closeSource?.();
  }, [requestedGroup, groups, groupIds, task]);
  const group = concept
    ? groups.find((value) => value.branch.id === concept)
    : groups[0];
  const candidates = useMemo(
    () =>
      new Map(
        groups
          .flatMap(groupCandidates)
          .map((candidate) => [candidate.measurement.id, candidate]),
      ),
    [groups],
  );
  const unique = group ? groupCandidates(group) : [];
  const pages = Math.max(1, Math.ceil(unique.length / 10));
  const currentPage = Math.min(page, pages - 1);
  const shown = unique.slice(currentPage * 10, currentPage * 10 + 10);
  const current = detail
    ? shown.find(
        (candidate) => measurementKey(candidate.measurement) === active,
      )
    : undefined;
  const currentId = current?.measurement.id;
  const currentIdentity = current ? measurementKey(current.measurement) : "";
  const showingSource = !!current && !!sourcePreview;
  useLayoutEffect(() => {
    if (!showingSource && wasShowingSource.current) {
      assessmentSourceTrigger.current?.focus({ preventScroll: true });
      assessmentSourceTrigger.current = null;
    }
    wasShowingSource.current = showingSource;
  }, [showingSource]);
  useLayoutEffect(() => {
    if (!supplement && wasSupplementOpen.current)
      supplementButton.current?.focus({ preventScroll: true });
    wasSupplementOpen.current = supplement;
  }, [supplement]);
  useLayoutEffect(() => {
    if (focusTarget.current === "reading")
      readingPanel.current?.focus({ preventScroll: true });
    else focusTarget.current?.focus({ preventScroll: true });
    focusTarget.current = null;
  }, [currentIdentity]);
  const listIdentity = `${group?.branch.id}::${currentPage}`;
  const listPosition = (identity: string) =>
    positions.current.get(identity) ??
    (!draft?.query &&
    identity ===
      `${draft?.group_id || groups[0]?.branch.id}::${draft?.page ?? 0}`
      ? (draft?.scroll ?? 0)
      : 0);
  const readingPosition = (identity: string) =>
    readingPositions.current.get(identity) ??
    (draft?.active && measurementKey(draft.active) === identity
      ? (draft.reading_scroll ?? 0)
      : 0);
  useLayoutEffect(() => {
    if (list.current) list.current.scrollTop = listPosition(listIdentity);
  }, [listIdentity, readingRequest, draft?.task_id]);
  useEffect(() => {
    // A successful write can finish before its refreshed study is rendered.
    const unacknowledged = added.filter(item => !sourceMaterialState(study.server, item, readings));
    if (unacknowledged.length !== added.length) setAdded(unacknowledged);
  }, [study.server.materials, study.server.exclusions, readings, added]);
  const stateFor = (measurement: Measurement) =>
    sourceMaterialState(study.server, measurement, readings) ??
    (added.some(item => measurementKey(item) === measurementKey(measurement)) ? "pinned" : undefined);
  const pending = selected
    .map((id) => candidates.get(id)?.measurement)
    .filter((item): item is Measurement => !!item && !stateFor(item));
  const toggle = (id: string) => {
    const next = selected.includes(id)
      ? selected.filter((value) => value !== id)
      : [...selected, id];
    setSelected(next);
    patch({ selected: next });
  };
  const addSelected = async (submitted: Measurement[]) => {
    if (!save) return;
    setSaving(browsing ? "lookup" : "candidates");
    try {
      await save(submitted);
      setAdded(values => [...values, ...submitted]);
    } finally {
      setSaving(undefined);
    }
  };
  const submit = async () => {
    if (!save || !pending.length || activity || saving) return;
    setError("");
    const submitted = pending;
    const submittedTask = draftRef.current?.task_id;
    try {
      await addSelected(submitted);
      if (draftRef.current?.task_id === submittedTask) {
        const submittedIds = new Set(submitted.map((value) => value.id));
        const next = (draftRef.current?.selected ?? selected).filter(
          (id) => !submittedIds.has(id),
        );
        setSelected(next);
        patch({ selected: next });
      }
    } catch (cause) {
      setError((cause as Error).message);
    }
  };
  const ask = async () => {
    if (!assess || !current || busy) return;
    setActivity(current.measurement.id);
    setError("");
    try {
      await assess(
        current.measurement,
        group?.branch.id === "current-measurements"
          ? study.draft.question
          : (group?.branch.concept ?? study.draft.question),
      );
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setActivity("");
    }
  };
  const turnPage = (nextPage: number) => {
    setPage(nextPage);
    setActive("");
    setDetail(false);
    closeSource?.();
    patch({
      page: nextPage,
      detail: false,
      active: null,
      reading_scroll: 0,
      scroll: listPosition(`${group?.branch.id}::${nextPage}`),
    });
  };
  const assessmentConcept =
    group?.branch.id === "current-measurements"
      ? study.draft.question
      : group?.branch.concept;
  useLayoutEffect(() => {
    onDiscussionReference?.(
      current && !sourcePreview && !browsing
        ? {
            kind: "variable",
            measurement: current.measurement,
            concept: assessmentConcept,
          }
        : null,
    );
  }, [
    currentIdentity,
    assessmentConcept,
    !!sourcePreview,
    browsing,
    onDiscussionReference,
  ]);
  // Include follow-up assessments up to the next search revising this reading.
  const assessmentEnd = tasks.findIndex(
    (item, index) =>
      index >= history.length &&
      questionKey(item) === questionKey(task) &&
      candidateGroupsForTask(item).some(
        (branch) =>
          branch.branch.concept === assessmentConcept &&
          groupCandidates(branch).some(
            (card) => measurementKey(card.measurement) === currentIdentity,
          ),
      ),
  );
  const assessment =
    current &&
    tasks
      .slice(0, assessmentEnd < 0 ? undefined : assessmentEnd)
      .reverse()
      .find(
        (value) =>
          questionKey(value) === questionKey(task) &&
          value.references.some(
            (reference) =>
              reference.request.kind === "variable" &&
              reference.request.measurement.id === current.measurement.id &&
              reference.request.measurement.sha256 ===
                current.measurement.sha256 &&
              reference.request.concept === assessmentConcept,
          ),
      );
  const outdated =
    !!task &&
    ("input" in task ? task.input.question : task.input_question) !==
      study.draft.question;
  const finding = task?.status === "queued" || task?.status === "running";
  const firstSearch = groups.length === 0 && !finding;
  const starting = firstSearch && !!retry;
  const status =
    group?.status === "available" || group?.status === "no_matches"
      ? "查找已完成"
      : task?.status === "failed"
        ? "查找未完成"
        : finding
          ? unique.length
            ? "查找中，已有候选可看"
            : "查找中"
          : group?.status === "unavailable"
            ? "候选暂不可用"
            : group?.status === "partial"
              ? "部分候选已返回"
              : outdated
                ? "较早的候选"
                : "";
  const feedback = (status || error) && (
    <span
      className="candidate-status"
      role={error || status === "查找未完成" ? "alert" : "status"}
    >
      {error || status}
    </span>
  );
  const exact = current && cards.find(card =>
    card.id === current.measurement.id && card.sha256 === current.measurement.sha256);
  const reference: CardRef | undefined =
    current && (exact ?? {
      ...current.measurement,
      name: current.name,
      database: current.database,
      description: current.definition,
      path: "",
    });
  function openConcept(groupId: string) {
    if (groupId === group?.branch.id) return;
    setConcept(groupId);
    setPage(0);
    setActive("");
    setDetail(false);
    patch({
      group_id: groupId,
      page: 0,
      active: null,
      detail: false,
      reading_scroll: 0,
      scroll: listPosition(`${groupId}::0`),
    });
    closeSource?.();
  }

  return (
    <section className="candidate-workspace">
      {canLookUp && (
        <nav className="lookup-navigation" aria-label="查找方式">
          <button
            type="button"
            aria-pressed={!browsing}
            onClick={() => setLookup(false)}
          >
            <Icon name="chat" size={15} />
            按研究问题
          </button>
          <button
            type="button"
            aria-pressed={browsing}
            onClick={() => setLookup(true)}
          >
            <Icon name="search" size={15} />
            按名称或编号
          </button>
        </nav>
      )}
      {canLookUp && (
        <VariableLookup
          key={study.server.id}
          research={study.server.id}
          active={browsing}
          cards={cards}
          stateFor={stateFor}
          saving={saving}
          save={addSelected}
          openCard={openCard}
        />
      )}
      <div
        className="candidate-discovery"
        hidden={browsing}
        data-starting={starting || undefined}
      >
        <header className="candidate-toolbar">
          {groups.length > 3 ? (
            <label className="candidate-concept-picker">
              <span>研究概念</span>
              <select
                title={group?.branch.concept}
                value={group?.branch.id ?? ""}
                onChange={(event) => openConcept(event.target.value)}
              >
                {!group && <option value="">请选择研究概念</option>}
                {groups.map((value) => (
                  <option key={value.branch.id} value={value.branch.id}>
                    {value.branch.concept} · {groupCandidates(value).length} 项
                  </option>
                ))}
              </select>
            </label>
          ) : groups.length > 1 ? (
            <nav className="candidate-concepts" aria-label="研究概念">
              {groups.map((value) => (
                <button
                  type="button"
                  key={value.branch.id}
                  title={value.branch.concept}
                  aria-pressed={group?.branch.id === value.branch.id}
                  onClick={() => openConcept(value.branch.id)}
                >
                  <strong>{value.branch.concept}</strong>
                  <small>{groupCandidates(value).length} 项</small>
                </button>
              ))}
            </nav>
          ) : null}
          {!starting && feedback}
          {retry && !firstSearch && (
            <button
              type="button"
              className="text-button candidate-supplement-trigger"
              ref={supplementButton}
              disabled={busy}
              onClick={() => setSupplement(!supplement)}
              aria-expanded={supplement}
              aria-controls={supplement ? supplementId : undefined}
            >
              补充寻找
            </button>
          )}
        </header>
        {(firstSearch || supplement) && retry && (
          <form
            className="candidate-supplement"
            id={supplementId}
            onSubmit={async (event) => {
              event.preventDefault();
              if (!description.trim() || busy) return;
              setActivity("search");
              setError("");
              try {
                await retry(description.trim(), !firstSearch);
                setSupplement(false);
                setDescription("");
              } catch (cause) {
                setError((cause as Error).message);
              } finally {
                setActivity("");
              }
            }}
          >
            <label htmlFor={`${supplementId}-description`}>
              {firstSearch
                ? "想查找什么变量？"
                : "描述希望补充寻找的变量或研究概念"}
            </label>
            <textarea
              ref={descriptionField}
              id={`${supplementId}-description`}
              value={description}
              placeholder="描述想比较的现象，以及希望观察哪些语言或社会。"
              onChange={(event) => setDescription(event.target.value)}
              autoFocus={supplement}
            />
            {firstSearch && (
              <div
                className="lookup-prompts"
                role="group"
                aria-label="填入查找示例"
              >
                <span>填入示例</span>
                {[
                  [
                    "语序与介词",
                    "查找描述主语、宾语和动词顺序，以及介词在名词短语前后位置的变量。",
                  ],
                  [
                    "亲属称谓",
                    "哪些变量能区分父系和母系的亲属称谓？我想比较不同语言中的称谓系统。",
                  ],
                  [
                    "生计方式",
                    "查找记录社会对采集、捕鱼或农业依赖程度的变量，保留原始计量单位。",
                  ],
                ].map(([name, text]) => (
                  <button
                    key={name}
                    type="button"
                    onClick={() => {
                      setDescription(text);
                      descriptionField.current?.focus();
                    }}
                  >
                    {name}
                  </button>
                ))}
              </div>
            )}
            <button
              className="primary"
              disabled={!description.trim() || busy}
              type="submit"
            >
              {activity === "search" ? "正在提交…" : "请助手寻找"}
            </button>
            {starting && feedback}
            {!firstSearch && (
              <button
                type="button"
                className="text-button"
                disabled={activity === "search"}
                onClick={() => setSupplement(false)}
              >
                取消
              </button>
            )}
          </form>
        )}
        <div
          ref={browser}
          hidden={starting}
          style={
            { "--candidate-list-width": `${listWidth}px` } as CSSProperties
          }
          className={`candidate-browser${current ? " candidate-show-detail" : ""}`}
        >
          <section className="candidate-list-panel" aria-label="候选列表">
            <div className="candidate-list-heading">
              <strong>
                {groups.length > 3
                  ? "候选测量"
                  : group?.branch.concept || "候选变量"}
              </strong>
              <span>{unique.length} 项</span>
              {shown.some(c => !stateFor(c.measurement)) &&
                <ActionHint name="候选测量">点名称查看定义，勾选后可加入研究。</ActionHint>}
            </div>
            <div
              className="candidate-list"
              ref={list}
              onScroll={(event) => {
                positions.current.set(
                  listIdentity,
                  event.currentTarget.scrollTop,
                );
                patch({
                  group_id: group?.branch.id,
                  scroll: event.currentTarget.scrollTop,
                });
              }}
            >
              {!unique.length && (
                <p className="candidate-empty">
                  {!group && concept && groups.length
                    ? "原候选分组当前不可读，请选择研究概念。"
                    : finding
                      ? "等待候选返回…"
                      : "暂无可审阅的候选。"}
                </p>
              )}
              {shown.map((candidate, index) => {
                const state = stateFor(candidate.measurement);
                const definition = candidateExcerpt(candidate);
                const definitionId = `${excerptId}-${index}`;
                const adjacent =
                  group?.adjacent_candidates?.includes(candidate);
                const startsLane =
                  index === 0 ||
                  adjacent !==
                    group?.adjacent_candidates?.includes(shown[index - 1]);
                return (
                  <Fragment key={candidate.measurement.id}>
                    {startsLane &&
                      Boolean(group?.adjacent_candidates?.length) && (
                        <h3 className="candidate-lane">
                          {adjacent ? "其他检索线索" : "候选测量"}
                        </h3>
                      )}
                    <article
                      className={`candidate-row${currentId === candidate.measurement.id ? " candidate-current" : ""}`}
                    >
                      <input
                        type="checkbox"
                        aria-label={`选择 ${candidate.name}`}
                        checked={!state && selected.includes(candidate.measurement.id)}
                        disabled={!!state || saving === "candidates"}
                        onChange={() => toggle(candidate.measurement.id)}
                      />
                      <button
                        className="candidate-preview-button"
                        aria-label={`预览 ${candidate.name}`}
                        aria-describedby={definition ? definitionId : undefined}
                        aria-current={
                          currentId === candidate.measurement.id
                            ? "true"
                            : undefined
                        }
                        ref={
                          currentId === candidate.measurement.id
                            ? previewButton
                            : undefined
                        }
                        onClick={() => {
                          if (currentId !== candidate.measurement.id)
                            focusTarget.current = "reading";
                          const identity = measurementKey(
                            candidate.measurement,
                          );
                          setActive(identity);
                          setDetail(true);
                          patch({
                            group_id: group?.branch.id,
                            active: candidate.measurement,
                            detail: true,
                            reading_scroll: readingPosition(identity),
                          });
                          closeSource?.();
                        }}
                      >
                        <strong>{candidate.name}</strong>
                        {definition && (
                          <span
                            id={definitionId}
                            className="candidate-excerpt"
                            title={definition}
                          >
                            {definition}
                          </span>
                        )}
                        <small className="candidate-row-meta">
                          <span>{databaseName(candidate.database)}</span>
                          <code>
                            {candidate.measurement.id.split(":").pop()}
                          </code>
                          <span>{definitionLabel(candidate)}</span>
                          {state && state !== "excluded" && (
                            <span className="candidate-saved" title={variableStatus[state].hint}>
                              {variableStatus[state].label}
                            </span>
                          )}
                        </small>
                      </button>
                      {state === "excluded" && (
                        <small className="candidate-excluded">
                          已排除。{variableStatus.excluded.hint}
                        </small>
                      )}
                    </article>
                  </Fragment>
                );
              })}
            </div>
            {pages > 1 && (
              <nav className="candidate-pagination" aria-label="候选分页">
                <button
                  className="text-button"
                  disabled={!currentPage}
                  onClick={() => turnPage(currentPage - 1)}
                >
                  上一页
                </button>
                <span>
                  {currentPage + 1} / {pages}
                </span>
                <button
                  className="text-button"
                  disabled={currentPage + 1 >= pages}
                  onClick={() => turnPage(currentPage + 1)}
                >
                  下一页
                </button>
              </nav>
            )}
          </section>
          <div
            className="candidate-splitter"
            hidden={!current}
            role="separator"
            aria-label="调整候选列表宽度"
            aria-orientation="vertical"
            tabIndex={0}
            aria-valuemin={220}
            aria-valuemax={520}
            aria-valuenow={Math.round(listWidth)}
            onPointerDown={(event) => {
              drag.current = { x: event.clientX, width: listWidth };
              event.currentTarget.setPointerCapture(event.pointerId);
            }}
            onPointerMove={(event) => {
              if (drag.current)
                setListWidth(
                  Math.max(
                    220,
                    Math.min(
                      520,
                      (browser.current?.clientWidth || 900) - 280,
                      drag.current.width + event.clientX - drag.current.x,
                    ),
                  ),
                );
            }}
            onPointerUp={() => {
              drag.current = null;
            }}
            onPointerCancel={() => {
              drag.current = null;
            }}
            onKeyDown={(event) => {
              if (
                ["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)
              ) {
                event.preventDefault();
                setListWidth((width) =>
                  event.key === "Home"
                    ? 220
                    : event.key === "End"
                      ? 520
                      : Math.max(
                          220,
                          Math.min(
                            520,
                            width + (event.key === "ArrowRight" ? 20 : -20),
                          ),
                        ),
                );
              }
            }}
          />
          <section
            className="candidate-preview"
            aria-label="当前定义预览"
            tabIndex={-1}
            hidden={!current}
            ref={readingPanel}
          >
            <button
              className="text-button candidate-list-back"
              onClick={() => {
                focusTarget.current = previewButton.current;
                setDetail(false);
                setActive("");
                patch({ detail: false, active: null });
                closeSource?.();
              }}
            >
              返回候选列表
            </button>
            {current?.applicability && reference && !showingSource && (
              <details className="candidate-applicability">
                <summary>助手如何理解它与当前问题的关系</summary>
                <MarkdownReading text={current.applicability} />
              </details>
            )}
            {current && reference && (
              <CandidateCard
                key={`${currentIdentity}:${readingRequest}`}
                research={study.server.id}
                saved={catalogue && !exact ? current : undefined}
                reference={reference}
                initialValue={current.card}
                definitionOverview={{
                  recordUnit:
                    current.unit && current.unit !== "Source unit not specified"
                      ? current.unit
                      : undefined,
                }}
                position={readingPosition(currentIdentity)}
                savePosition={(value) => {
                  readingPositions.current.set(currentIdentity, value);
                  patch({
                    group_id: group?.branch.id,
                    page: currentPage,
                    active: current.measurement,
                    reading_scroll: value,
                  });
                }}
                openSource={
                  openSource &&
                  ((source) => {
                    assessmentSourceTrigger.current = null;
                    openSource(source);
                  })
                }
                sourcePreview={sourcePreview}
                closeSource={closeSource}
                assessmentAction={
                  assess && (
                    <button
                      className="primary"
                      disabled={busy}
                      onClick={() => void ask()}
                    >
                      {activity === current.measurement.id
                        ? "正在提交评估…"
                        : "请助手评估概念对应"}
                    </button>
                  )
                }
                assessmentContent={
                  (assessment && (
                    <div className="candidate-assessment" aria-live="polite">
                      <strong>
                        概念对应评估 ·{" "}
                        {assessment.status === "succeeded"
                          ? "已完成"
                          : assessment.status === "failed"
                            ? "未完成"
                            : "进行中"}
                      </strong>
                      {assessment.result?.text && (
                        <MarkdownReading
                          text={assessment.result.text}
                          formatNumbers
                        />
                      )}
                      {(assessment.result?.measurements ?? []).map(
                        (value, index) => (
                          <MarkdownReading
                            key={index}
                            formatNumbers
                            text={[value.mapping, ...value.limitations]
                              .filter(Boolean)
                              .join("\n\n")}
                          />
                        ),
                      )}
                      {assessment.error && (
                        <p role="alert">{assessment.error}</p>
                      )}
                      {!!assessment.result?.sources?.length && (
                        <ul className="variable-source-links">
                          {assessment.result.sources.map((value) => (
                            <li key={value.result_ref}>
                              {openSource ? (
                                <button
                                  className="definition-source-link"
                                  onClick={(event) => {
                                    assessmentSourceTrigger.current =
                                      event.currentTarget;
                                    openSource({ ...value, page: value.page ?? undefined });
                                  }}
                                >
                                  {sourceLabel(value)}
                                </button>
                              ) : (
                                sourceLabel(value)
                              )}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )) ||
                  (assess ? (
                    <p>尚未评估此变量与当前研究概念的对应。</p>
                  ) : undefined)
                }
                relatedContent={
                  current &&
                  current.source_summary.trim() &&
                  current.source_summary.trim() !== current.name.trim() && (
                    <div className="candidate-context">
                      <section aria-label="候选记录">
                        <strong>发现摘要</strong>
                        <MarkdownReading text={current.source_summary} />
                      </section>
                    </div>
                  )
                }
              />
            )}
          </section>
        </div>
        <footer className="candidate-decision" hidden={!pending.length}>
          <ul className="candidate-selection-tags" aria-label="待加入变量">
            {pending.map((measurement) => {
              const name =
                candidates.get(measurement.id)?.name ?? measurement.id;
              return (
                <li key={measurement.id}>
                  <button
                    className="candidate-selection-tag"
                    disabled={saving === "candidates"}
                    aria-label={`取消选择 ${name}`}
                    title={name}
                    onClick={() => toggle(measurement.id)}
                  >
                    <span>{name}</span>
                    <Icon name="close" size={16} />
                  </button>
                </li>
              );
            })}
          </ul>
          <button
            className="primary"
            disabled={!save || !pending.length || !!activity || !!saving}
            onClick={() => void submit()}
          >
            {saving === "candidates" ? "正在加入…" : `加入研究（${pending.length}）`}
          </button>
        </footer>
      </div>
    </section>
  );
}
