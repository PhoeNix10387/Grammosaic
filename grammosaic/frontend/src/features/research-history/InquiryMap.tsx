import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { DisclosureIcon, Icon } from "../../shared/Icon";
import { judgmentScope } from "../../shared/judgmentScope";
import type { GraphChange } from "./graphChanges";
import type { InquiryOverview } from "../../shared/api/workspace";
import { byWork, editionCaption } from "../report/reportEdition";
import { InquiryRoutes, type Link } from "./InquiryRoutes";
import { useGraphViewport } from "./useGraphViewport";
import { InquiryMiniature, FigurePreview } from "./InquiryMiniature";
import { InquirySource } from "./InquirySources";
import { mapEvidence } from "./inquiryReadings";
import { comparisonsFor } from "./ResearchComparisons";
import { InquiryDossier, type Dossier } from "./InquiryDossier";
import { AnalysisReadingLink } from "./AnalysisReadingLink";
import { QuestionHistory } from "./QuestionLink";
import { codePart, readingKey } from "../evidence/codeLocator";
import {
  graphPage,
  findingLabel,
  analysisName,
  branchesOf,
  basis,
  position,
  roles,
  sameFile,
  citedFigure,
  citedLocations,
  measurementKey,
  type Branch,
  type Card,
  type Concept,
  type Fact,
  type Open,
  type Visit,
} from "./inquiryLayout";
import "./inquiry.css";
import "./inquiry-graph.css";
import "./inquiry-reading.css";

export type InquiryFocus = {
  questionId?: string;
  select: (id: string) => void;
  explicit?: boolean;
  reset?: () => void;
};
export type GraphPlace = {
  locateJudgment?: boolean;
  reveal?: GraphChange;
  selectedFact?: string;
  page?: number;
  compact?: boolean;
  concept?: string;
  origin?: boolean;
  detail?: Dossier;
  graphTop?: number;
  graphLeft?: number;
  zoom?: number;
  returnPort?: string;
  returnAction?: string;
};
type Props = {
  children?: React.ReactNode;
  directory?: React.ReactNode;
  workPages?: React.ReactNode;
  toolbarHome?: HTMLDivElement | null;
  shortcuts?: React.ReactNode;
  overview: InquiryOverview;
  changes?: GraphChange[];
  research?: string;
  version?: string;
  onJudgmentSaved?: () => void;
  selected?: string;
  explicit?: boolean;
  reset?: () => void;
  reader?: { graph?: GraphPlace };
  locateMaterial?: object;
  onNavigate?: () => void;
  materialHighlights?: ReadonlyMap<string, { label: string; used: boolean }>;
  onInspect?: (current?: Dossier) => void;
  onSelect: (id: string) => void;
  onOpen: Open;
  onEdit?: (id: string) => void;
};

type WorkProps = {
  relation?: { label: string; used: boolean };
  follow?: React.HTMLAttributes<HTMLElement>;
  card: Card;
  displayed: ReturnType<typeof graphPage>["displayed"];
  progress?: GraphChange;
  overview: InquiryOverview;
  research?: string;
  compact?: boolean;
  lit: boolean;
  visit: Visit;
  inspect: (detail: Dossier) => void;
  wide: boolean;
};

function sharedRoles(card: Card, overview: InquiryOverview) {
  const questions = branchesOf(overview);
  const labels: string[] = [];
  for (const { question, usage } of card.uses) {
    if (!question || !usage?.role) return "查看这项分析在各题中的用途";
    labels.push("问题 " + (questions.indexOf(question) + 1) + "　" + roles[usage.role]);
  }
  return labels.join("，");
}

function LocalReading({
  card,
  overview,
  displayed,
  heading,
  research,
  visit: openSource,
  inspect,
  lit,
  reading,
  split,
}: Pick<WorkProps, "card" | "overview" | "displayed" | "research" | "visit" | "inspect" | "lit"> & {
  heading: string;
  reading: Card["reading"];
  split?: boolean;
}) {
  const { analysis } = card;
  const { fact, question, usage, purposes, locations, other } = reading;
  // A sole owner or a clicked side is unambiguous. A shared, unsplit
  // overview has no chosen side and must not invent a question.
  const visit: Visit = (target, name) =>
    openSource(target, name, split || lit || card.all.length === 1 ? question?.id : undefined);
  const figure = !other.length && purposes.length <= 1 && !locations.some(codePart) &&
    (locations.length === 1
      ? analysis.figures?.find(f => readingKey(f) === readingKey(locations[0]) && !!fact)
      : citedFigure(analysis, fact));
  const declared = purposes.flatMap(use => use.table ? [{ table: use.table, use }] : []);
  const cited = citedLocations(fact).filter(c => !other.length ||
    analysis.tables.some(t => sameFile(c, t)) || analysis.figures?.some(t => sameFile(c, t)));
  // The preview has its own source link. A precise citation takes precedence
  // over a whole-file shortcut, while the dossier retains every stated use.
  const links = declared.length
    ? declared
    : cited.map(table => ({ table, use: undefined }));
  // A preparatory reference often precedes the result. If the complete list
  // will not fit, retain the question's direct evidence (in either direction)
  // together or offer the full set, without breaking ties by file order.
  const direct = links.filter(({use}) =>
    use?.role === "support" || use?.role === "challenge" || use?.role === "subject");
  const shown = links.length <= 4 ? links : direct.length <= 4 ? direct : [];
  const shared = !split && !lit && card.here.length > 1;
  // Only suppress a repeated reading, never the figure or the question-specific use.
  const repeated = !!fact && displayed.some(g => !g.scope && g.facts[0].id === fact.id);
  const purpose = !shared && !other.length && usage?.purpose;
  const message = [
    !repeated && fact?.title,
    purpose && !displayed.some(g => g.q?.id === question?.id && g.scope?.text === purpose) && purpose,
    !figure && !repeated && fact?.statement,
    purposes.length > links.length && purposes.length > 1 && `查看本题中的 ${purposes.length} 种用途`,
    shared && !fact && sharedRoles(card, overview),
  ].find(text => text && text !== heading);
  const open = () =>
    inspect({
      question: shared ? undefined : question?.id,
      analysis: analysis.id,
    });
  return (
    <>
      {message && !figure && (
        <button className="graph-local" type="button" onClick={open} title={message}>
          <span>{message}</span>
        </button>
      )}
      {figure ? (
        <FigurePreview
          key={JSON.stringify([research, figure])}
          heading={heading}
          comparison={fact}
          figure={figure}
          research={research}
          visit={visit}
        />
      ) : fact?.comparisons?.length ? (
        <InquiryMiniature fact={fact} visit={visit} />
      ) : !split && !repeated && fact && fact.statement !== message && fact.statement !== heading ? (
        <p className="graph-extract">{fact.statement}</p>
      ) : null}
      {!figure && shown.map(({ table, use }, i) => (
        <AnalysisReadingLink
          key={readingKey(table) + i}
          analysis={analysis} reading={table} compact visit={visit}
          role={use && (links.length > 1 || other.length) ? use.role ? roles[use.role] : "查阅"
            : other.length ? "判断引用" : undefined}
          purpose={use?.purpose}
        />
      ))}
      {!!other.length ? (
        <button className="graph-table" type="button" onClick={open}>查看全部 {purposes.length + other.length} 项用途</button>
      ) : !figure && links.length > shown.length && (
        <button className="graph-table" type="button" onClick={open}>查看全部 {links.length} 处依据</button>
      )}
    </>
  );
}

function WorkCard(props: WorkProps) {
  const { card, overview, compact, lit, inspect, wide } = props;
  const { analysis, all, scoped, usage, distinct } = card;
  const shared = all.length > 1;
  const split = distinct && (wide || !lit || !card.owner);
  const role = !split && !card.reading.other.length && usage?.role;
  const open = () =>
    inspect({
      question: split || (!lit && shared) ? undefined : scoped?.q.id,
      analysis: analysis.id,
    });
  const name =
    split && analysis.title === overview.title
      ? "同一项分析的不同用途"
      : analysisName(analysis, overview, card.reading.fact, !split && lit ? card.owner?.q : undefined);
  return (
    <article
      className={"graph-card" + (lit && !card.owner ? " outside" : "") + (wide && split ? " divided" : "")}
      data-port={analysis.id}
      data-material={props.relation && (props.relation.used ? "used" : "related")}
      aria-description={props.relation?.label}
      {...props.follow}
      data-progress={props.progress?.kind}
    >
      <button className="graph-card-head" type="button" onClick={open} title={analysis.title}>
        <Icon name={role === "check" ? "link" : role === "limit" ? "expand" : "chart"} size={16} />
        <h4>{name}</h4>
        {props.progress && <b className="graph-delta">{props.progress.label}</b>}
        {shared ? (
          <small>
            {lit && card.owner && role
              ? roles[role]
              : all.length === 2
                ? "两题共用"
                : all.length + " 题共用"}
          </small>
        ) : (
          role && !card.reading.fact && <small>{roles[role]}</small>
        )}
        <Icon name="undock" size={14} />
      </button>
      {!compact &&
        (split ? (
          <div className="graph-uses" data-n={card.uses.length}>
            {card.uses.map((u) => (
              <div
                key={u.question?.id}
                data-finding={u.question?.id}
                className={lit && card.owner?.q !== u.question ? "outside" : ""}
              >
                {u.question && (
                  <span className="graph-reading-role">
                    问题 {branchesOf(overview).indexOf(u.question) + 1}
                    {(wide || !u.usage?.table) && u.usage?.role && "　" + roles[u.usage.role]}
                  </span>
                )}
                {wide ? (
                  <LocalReading {...props} heading={name} reading={u} split />
                ) : <>
                  {!!u.fact?.comparisons?.length && (
                    <InquiryMiniature fact={u.fact}
                      visit={(target, title) => props.visit(target, title, u.question?.id)} />
                  )}
                  {u.usage?.table ? (
                    <AnalysisReadingLink analysis={analysis} reading={u.usage.table} compact
                      role={u.usage.role ? roles[u.usage.role] : "查阅"}
                      purpose={u.usage.purpose}
                      visit={(target, title) => props.visit(target, title, u.question?.id)} />
                  ) : (
                    <button type="button" className="graph-use-summary"
                      onClick={() => inspect({question: u.question?.id, analysis: analysis.id})}>
                      <span>{u.usage?.purpose || (u.purposes.length > 1
                        ? `查看本题的 ${u.purposes.length} 处依据`
                        : u.fact?.title || u.question?.content.text)}</span>
                      <Icon name="chevron-right" size={15} />
                    </button>
                  )}
                </>}
              </div>
            ))}
          </div>
        ) : (
          <LocalReading {...props} heading={name} reading={card.reading} />
        ))}
    </article>
  );
}

function findingPort(fact: Fact, question?: Branch) {
  return "f/" + (question?.id ?? fact.id);
}

function Finding({
  progress,
  fact,
  question,
  live,
  count,
  inspect,
  multi,
  combined,
  scope,
}: {
  progress?: GraphChange;
  scope?: { label: string; text: string };
  fact: Fact;
  question?: Branch;
  live: Fact[];
  count: number;
  inspect: (detail: Dossier) => void;
  multi: boolean;
  combined: boolean;
}) {
  const use = position(fact, question?.id);
  const pending = use?.status === "pending";
  const name = findingLabel(fact, use);
  const rolesHere = use?.argument_roles;
  const inspectLabel = rolesHere?.includes("challenge") || use?.decision === "challenge" ? "查看质疑"
    : rolesHere?.includes("limit") ? "查看限制"
    : rolesHere?.includes("support") ? "查看支持依据" : "查看依据";
  const scopeLabel = judgmentScope(use);
  const detail = () => inspect(combined ? { combined: fact.id } : { question: question?.id, record: fact.id });
  return (
    <article
      className={"graph-conclusion" + (pending ? " pending" : "")}
      data-port={findingPort(fact, question)}
      data-progress={progress?.review ? "review" : progress?.kind}
    >
      <div className="graph-conclusion-heading">
        <span className="graph-kind">
          <Icon name="overview" size={17} />
          {progress && (
            <b className="graph-delta" data-change={progress.review ? "review" : progress.kind}>
              {progress.label}
            </b>
          )}
          {pending && progress?.review ? null : use?.researcher_confirmed ? name : scope?.label ?? name}
          {scopeLabel && `　${scopeLabel}`}
          {multi && question && <span title={question.content.text}>{question.content.text}</span>}
          {count > 1 && (
            <button type="button" data-graph-action="all" onClick={() => inspect({ question: question?.id })}>
              全部 {count} 条
            </button>
          )}
        </span>
        <button type="button" className="graph-check" data-graph-action="basis" onClick={detail}>
          {inspectLabel} <Icon name="arrow-right" size={16} />
        </button>
      </div>
      <button
        type="button"
        className={"graph-claim" + (scope || !fact.title ? " untitled" : "")}
        data-graph-action="claim"
        title={scope?.text}
        onClick={detail}
      >
        <span>{scope?.text || fact.title || fact.statement}</span>
      </button>
      {!scope && (pending ? <p>{use.reason}</p> :
        fact.title && fact.statement !== fact.title && <p className="graph-statement">{fact.statement}</p>)}
      {!pending && (use?.scope_limit || fact.qualification) &&
        (use?.scope_limit || fact.qualification) !== fact.statement &&
        <p className="graph-limit">{use?.scope_limit || fact.qualification}</p>}
    </article>
  );
}
function Concepts({
  concepts,
  measurements,
  id,
  setId,
  onEdit,
  expanded,
  toggle,
}: {
  expanded: boolean;
  toggle: () => void;
  concepts: Concept[];
  measurements: InquiryOverview["measurements"];
  id?: string;
  setId: (id?: string) => void;
  onEdit: Props["onEdit"];
}) {
  const selected = concepts.find((c) => c.id === id);
  const grouped = concepts.length > 2 || concepts.some((c) => c.content.name.length > 14);
  return (
    <div className="inquiry-concepts">
      {grouped && (
        <button
          type="button"
          aria-expanded={expanded || !!selected}
          onClick={() => (selected ? setId() : toggle())}
        >
          <Icon name="book" size={16} />
          研究概念<span className="graph-count">{concepts.length}</span>
          <DisclosureIcon expanded={expanded || !!selected} size={14} />
        </button>
      )}
      {(!grouped || expanded) && (
        <div className={grouped ? "graph-tray" : "inquiry-concept-list"}>
          <Icon name="book" size={16} />
          研究概念
          {concepts.map(({ id, content }) => (
            <button
              type="button"
              key={id}
              aria-expanded={id === selected?.id}
              title={content.definition}
              onClick={() => setId(id === selected?.id ? undefined : id)}
            >
              {content.name}
              {concepts.some((c) => c.id !== id && c.content.name === content.name) && (
                <span className="graph-concept-note">（{content.definition}）</span>
              )}
              <DisclosureIcon expanded={id === selected?.id} size={14} />
            </button>
          ))}
        </div>
      )}
      {selected && (
        <article className="inquiry-definition graph-tray">
          <header>
            <strong>{selected.content.name}</strong>
            <button type="button" aria-label="收起概念" onClick={() => setId()}>
              <Icon name="close" size={15} />
            </button>
            {onEdit && (
              <button type="button" onClick={() => onEdit(selected.id)}>
                <Icon name="edit" size={15} />
                编辑概念
              </button>
            )}
          </header>
          <p>{selected.content.definition}</p>
          {selected.content.readings?.length ? (
            selected.content.readings.map(({ measurement, rationale, scope, limitation }) => {
              const key = measurementKey(measurement);
              const option = measurements.find((m) => measurementKey(m.measurement) === key);
              return (
                <section key={key}>
                  <strong>{measurement.id}</strong>
                  {option && option.name !== measurement.id && "　" + option.name}
                  <dl>
                    <dt>选择理由</dt>
                    <dd>{rationale}</dd>
                    <dt>能说明什么</dt>
                    <dd>{scope}</dd>
                    {limitation && (
                      <>
                        <dt>局限</dt>
                        <dd>{limitation}</dd>
                      </>
                    )}
                  </dl>
                </section>
              );
            })
          ) : (
            <p>还没有关联测量。</p>
          )}
        </article>
      )}
    </div>
  );
}

export function InquiryMap({
  overview,
  changes = [],
  research,
  version,
  onJudgmentSaved,
  selected,
  explicit,
  reset,
  reader,
  locateMaterial,
  onNavigate,
  materialHighlights,
  onInspect,
  onSelect,
  onOpen,
  onEdit,
  directory,
  workPages,
  toolbarHome,
  shortcuts,
  children,
}: Props) {
  const root = useRef<HTMLElement>(null);
  const canvas = useRef<HTMLDivElement>(null);
  const [state, set] = useState<GraphPlace>(() => reader?.graph ?? {});
  const [width, measure] = useState(1100);
  useLayoutEffect(() => {
    if (reader) reader.graph = state;
  }, [reader, state]);
  useLayoutEffect(() => {
    const el = root.current!;
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width) measure(entry.contentRect.width);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const change = (patch: Partial<GraphPlace>) => set((old) => ({ ...old, ...patch }));
  const scale = state.zoom ?? 1;
  const viewport = useGraphViewport(canvas, scale, zoom => change({ zoom }));
  // Looking up a source temporarily shows all the questions using it. Keep
  // the previous focus intact so cancelling the lookup restores this page.
  const focused =
    !locateMaterial &&
    !!selected &&
    (explicit ?? true) &&
    overview.items.some((item) => item.id === selected && item.content.kind === "question");
  // A shared analysis can open a question outside the current page. Resolve its
  // evidence in that question while preserving the canvas selection for Back.
  const readingQuestion = state.detail?.question ?? selected;
  const chosenFact = state.reveal?.records?.[0] ?? state.selectedFact;
  const showFact = readingQuestion === selected && changes.some(
    (c) => c.question === selected && chosenFact && c.records?.includes(chosenFact),
  )
    ? chosenFact
    : undefined;
  const page = graphPage(overview, readingQuestion, focused, state.page, width, state.reveal?.analysis, showFact);
  const questionMark = (id: string) =>
    changes.find((c) => c.question === id && c.review) ??
    changes.find((c) => c.kind === "question" && c.question === id) ??
    changes.find((c) => c.kind === "judgment" && c.question === id);
  // Move only when the reader explicitly picked an update. Ordinary refreshes
  // keep the current branch, page, open dossier and scroll position.
  useLayoutEffect(() => {
    const reveal = state.reveal;
    if (!(reveal || state.locateJudgment) || !root.current) return;
    const ports = Array.from(root.current.querySelectorAll<HTMLElement>("[data-port]"));
    const question = reveal?.question ?? selected;
    const node =
      ((showFact || state.locateJudgment) && ports.find((el) => el.dataset.port === "f/" + (question ?? showFact))) ||
      ports.find((el) => el.dataset.port === (reveal?.analysis ?? question));
    if (!node) {
      change({ reveal: undefined, locateJudgment: undefined });
      return;
    }
    const frame = requestAnimationFrame(() => {
      node.scrollIntoView?.({ block: "nearest" });
      const target = state.locateJudgment && node.querySelector<HTMLButtonElement>(".graph-claim");
      (target || (node.matches("button") ? node : node.querySelector("button")))?.focus({ preventScroll: true });
      change({ reveal: undefined, locateJudgment: undefined, page: page.index, selectedFact: showFact });
    });
    return () => cancelAnimationFrame(frame);
  }, [state.reveal, state.locateJudgment, selected, page.index, width, overview, showFact]);
  const { current, branches, questions, visible, cards, groups, allCards } = page;
  // The reset control disappears in the full graph. Return to the same
  // question, without moving focus on a refresh or a change of research.
  const currentHeading = useRef<HTMLButtonElement>(null);
  const returning = useRef(false);
  useLayoutEffect(() => {
    if (focused || !returning.current) return;
    returning.current = false;
    currentHeading.current?.focus();
  }, [focused]);
  const lit = focused && questions.length > 1;
  const concepts = overview.items.filter((x): x is Concept => x.content.kind === "concept");
  const linked =
    focused && current ? concepts.filter((c) => current.content.concept_ids?.includes(c.id)) : concepts;
  const interest = overview.interest?.text;
  const hasSubject = !!(questions.length || overview.analyses.length || overview.findings?.length);
  const name = overview.title !== "未命名研究" ? overview.title : undefined;
  const fullTitle = name || interest;
  const title = questions.length === 1 ? undefined :
    fullTitle && fullTitle === interest && fullTitle.length > 48
      ? (fullTitle.match(/^.{6,48}?[？?。]/u)?.[0] ?? fullTitle)
      : fullTitle;
  const related = current
    ? questions.filter(
        (q) => current.content.related_ids?.includes(q.id) || q.content.related_ids?.includes(current.id),
      )
    : [];
  const missing = current?.content.uses?.filter(
    (u) => !overview.analyses.some((a) => u.analysis_id === a.id),
  );
  const visit: Visit = (target, name, questionId) =>
    onOpen({
      id: JSON.stringify(target),
      title: name,
      summary: "",
      kind: "work",
      role: target.kind === "report" ? "report" : "analysis",
      status: "saved",
      target,
    }, questionId ?? state.detail?.question);
  const focus = (id: string) => {
    onNavigate?.();
    showTray(undefined);
    if (focused && selected === id && reset) {
      returning.current = true;
      reset();
      change({ page: undefined, concept: undefined, selectedFact: undefined });
      return;
    }
    change({ page: undefined, detail: undefined, concept: undefined, selectedFact: undefined });
    onSelect(id);
  };
  const detail = state.detail;
  useLayoutEffect(() => {
    onInspect?.(detail);
    return () => onInspect?.();
  }, [onInspect, detail]);
  const subject = questions.find((q) => q.id === detail?.question);
  function inspect(next: Dossier) {
    onNavigate?.();
    const viewport = canvas.current ?? root.current?.parentElement;
    const port = document.activeElement?.closest<HTMLElement>("[data-port]")?.dataset.port;
    const action = document.activeElement?.getAttribute("data-graph-action") ?? undefined;
    showTray(undefined);
    change({
      detail: next,
      concept: undefined,
      ...(!detail && { graphTop: viewport?.scrollTop, graphLeft: viewport?.scrollLeft, returnPort: port, returnAction: action }),
    });
    if (viewport) viewport.scrollTop = 0;
    if (!detail)
      requestAnimationFrame(() =>
        root.current?.querySelector<HTMLElement>(".graph-back")?.focus({ preventScroll: true }),
      );
  }
  function back() {
    change({ detail: undefined });
    requestAnimationFrame(() => {
      const viewport = canvas.current ?? root.current?.parentElement;
      if (viewport) {
        viewport.scrollTop = state.graphTop ?? 0;
        viewport.scrollLeft = state.graphLeft ?? 0;
      }
      const port = Array.from(root.current?.querySelectorAll<HTMLElement>("[data-port]") ?? []).find(
        (node) => node.dataset.port === state.returnPort,
      );
      const action = Array.from(port?.querySelectorAll<HTMLElement>("[data-graph-action]") ?? [])
        .find(button => button.dataset.graphAction === state.returnAction);
      (action ?? port?.querySelector<HTMLElement>("button") ?? port)?.focus({
        preventScroll: true,
      });
    });
  }
  // Only the explicit lookup returns to the graph. A refreshed directory or
  // a later inspection of a highlighted card must not move the reader.
  useLayoutEffect(() => {
    if (locateMaterial && detail) back();
  }, [locateMaterial]);
  const { common, displayed } = page;
  function findingChange(fact: Fact, question?: Branch) {
    const marked = (q?: Branch) =>
      changes.find((c) => c.kind === "judgment" && c.question === q?.id && c.records?.includes(fact.id));
    const local = marked(question);
    // A shared card cannot show a change confined to one of its uses.
    return common && groups.some((g) => marked(g.q)?.label !== local?.label) ? undefined : local;
  }
  const { routes, cells } = mapEvidence(overview,page,lit);
  const [tracking, track] = useState<string>();
  const active = tracking || (lit ? current.id : undefined);
  const relatedPorts = new Set(routes.filter(r => r.from === active || r.to === active)
    .flatMap(r => [r.to, r.from]));
  const follow = (id:string) => ({
    onMouseEnter: () => track(id),
    onMouseLeave: () => track(undefined),
    onFocus: () => track(id),
    onBlur: () => track(undefined),
    "data-linked": relatedPorts.has(id) || undefined,
  });
  const links: Link[] = displayed.flatMap((group) => {
    const fact = group.facts[0];
    const support = new Set((common ? groups : [group])
      .flatMap((g) => [...basis(fact, g.scopeLinks?.cited ?? g.live)]));
    return visible.flatMap((card) => {
      if (!support.has(card.analysis.id)) return [];
      const active = common || !group.q ? card.here : card.here.filter(({ q }) => q === group.q);
      if (group.q && !active.length) return [];
      const labels = new Set(card.uses.filter(u => active.some(g => g.q === u.question))
        .map(u => u.usage?.role).filter(Boolean));
      const label = Array.from(labels, (key) => (key ? roles[key] : "")).join("、");
      return [
        {
          from: card.analysis.id,
          to: findingPort(fact, group.q),
          highlight: lit,
          label: displayed.length === 1 && group.live.includes(fact) && label ? label : undefined,
        },
      ];
    });
  });
  const divided = cells.length === 1 && !!visible[0]?.distinct && visible[0].here.length === branches.length;
  const hasReading = (q: Branch) => overview.judgment_questions?.includes(q.id);
  const judged = questions.filter(hasReading);
  const comparisons = comparisonsFor(overview, focused ? current?.id : undefined);
  const paged = questions.length > branches.length;
  const first = questions.indexOf(branches[0]);
  const last = first + branches.length;
  const clarification =
    (focused || questions.length === 1) &&
    current?.clarification &&
    displayed[0]?.scope?.text !== current.clarification &&
    current.clarification;
  const foot = useRef<HTMLDivElement>(null);
  const [tray, showTray] = useState<"judgments" | "related" | "concepts" | "comparisons">();
  const closeTray = () => {
    showTray(undefined);
    change({ concept: undefined });
  };
  const concept = linked.find((c) => c.id === state.concept);
  useEffect(() => {
    if (!tray && !concept) return;
    function outside(event: PointerEvent) {
      if (!foot.current?.contains(event.target as Node)) closeTray();
    }
    document.addEventListener("pointerdown", outside, true);
    return () => document.removeEventListener("pointerdown", outside, true);
  }, [tray, concept]);
  function toggle(next: typeof tray) {
    change({ concept: undefined });
    showTray(next === tray ? undefined : next);
  }
  const prompt = (q: Branch) =>
    !q.content.uses?.length && !q.content.evidence_uses?.length && !hasReading(q) &&
    !allCards.some((c) => c.all.some((a) => a.q === q));
  const early = !comparisons.length && !overview.analyses.length && !overview.findings?.length &&
    !current?.content.evidence_uses?.length && questions.length <= 1;
  const toolbar = !detail && (
    <div role="group" aria-label="研究图工具" data-reader-controls className="graph-bar">
      {focused && reset ? (
        <button type="button" className="graph-reset" onClick={() => focus(current.id)}>
          <Icon name="arrow-left" size={15} />
          {paged ? "取消聚焦" : "回到全图"}
        </button>
      ) : (
        <span>
          <Icon name="tree" size={17} />
          研究图
        </span>
      )}
      {paged && (
        <label className="graph-index">
          <select aria-label="全部问题" value="" onChange={(e) => focus(e.target.value)}>
            <option disabled value="">
              问题 {first + 1}
              {first + 1 !== last && "–" + last} / {questions.length}
            </option>
            {questions.map((q, index) => (
              <option value={q.id} key={q.id}>
                {index + 1}　{q.content.text}
                {overview.pending_questions?.includes(q.id)
                  ? "（需复核）"
                  : prompt(q)
                    ? "（尚无分析）"
                    : ""}
              </option>
            ))}
          </select>
        </label>
      )}
      {workPages}
      <div className="graph-tools">
        {hasSubject && interest && interest !== title && (
          <button
            type="button"
            aria-expanded={!!state.origin}
            onClick={() => change({ origin: !state.origin })}
          >
            <Icon name="chat" size={15} />
            {state.origin ? "收起原话" : "原始提问"}
          </button>
        )}
        {onEdit && (
          <button type="button" onClick={() => onEdit(current?.id ?? "question")}>
            <Icon name="edit" size={15} />
            整理问题与概念
          </button>
        )}
        {visible.length > 0 && (
          <button
            type="button"
            aria-expanded={!state.compact}
            onClick={() => change({ compact: !state.compact })}
          >
            <Icon name={state.compact ? "expand" : "contract"} size={15} />
            {state.compact ? "展开发现" : "收起发现"}
          </button>
        )}
        {directory}
      </div>
    </div>
  );
  return (
    <section
      className={
        "inquiry-map" + (lit ? " has-focus" : "") + (detail ? " reading" : early ? " initial" : "")
      }
      aria-label="研究问题与共享分析"
      ref={root}
    >
      {detail && workPages}
      {detail ? (
        <InquiryDossier
          question={subject}
          cards={allCards}
          detail={detail}
          overview={overview}
          research={research}
          version={version}
          visit={visit}
          open={inspect}
          back={back}
          saved={onJudgmentSaved}
        />
      ) : (
        <>
          {toolbarHome ? createPortal(toolbar, toolbarHome) : toolbar}
          <div ref={canvas} className="graph-scroll" data-reader-scroll role="region" aria-label="研究图画布"
            tabIndex={0} {...viewport.pan}>
            <div className="graph-sheet" ref={viewport.sheet} style={{ zoom: scale, width: scale * 100 + "%" }}>
            {hasSubject && state.origin && interest && <blockquote className="graph-quote">{interest}</blockquote>}
            <div className={"graph-board reading-map" + (state.compact ? " compact" : "")}>
              {!hasSubject && interest && (
                <section className="graph-opening">
                  <span><Icon name="chat" size={16} />最初的提问</span>
                  {name && name !== interest && <h3>{name}</h3>}
                  <blockquote>{interest}</blockquote>
                </section>
              )}
              {title && (hasSubject || !interest) && (
                <h3 className="graph-title" data-port="origin" title={fullTitle}>
                  {title}
                </h3>
              )}
              {title && branches.length > 0 && (
                <InquiryRoutes scale={scale}
                  level="root"
                  links={branches.map((q) => ({
                    from: "origin",
                    to: q.id,
                    highlight: lit && current === q,
                  }))}
                />
              )}
              {branches.length > 0 && (
                <div className="graph-questions" aria-label="切换研究问题" data-n={branches.length}
                  data-active={focused ? branches.indexOf(current) + 1 : undefined}
                  data-single={questions.length === 1 || undefined}>
                  {branches.map((q,i) => {
                    const reading = !common && displayed.find(d=>d.q===q);
                    const reviewOnCard = reading && position(reading.facts[0], q.id)?.status === "pending"
                      && !reading.facts.slice(1).some(f => position(f, q.id)?.status === "pending");
                    return (
                    <section key={q.id} className="graph-branch" data-port={q.id}
                      data-material={materialHighlights?.has(q.id) ? materialHighlights.get(q.id)?.used ? "used" : "related" : undefined}
                      aria-description={materialHighlights?.get(q.id)?.label}
                      data-progress={questionMark(q.id)?.review ? "review" : questionMark(q.id)?.kind}
                      {...follow(q.id)}>
                    <button
                      className="graph-branch-head"
                      ref={current === q ? currentHeading : undefined}
                      type="button"
                      title={q.content.text}
                      aria-pressed={focused && current === q}
                      onClick={() => focus(q.id)}
                    >
                      <span className="graph-ordinal" aria-hidden="true">
                      <b>{String(first+i+1).padStart(2,"0")}</b>研究问题
                      {questionMark(q.id) && !overview.pending_questions?.includes(q.id) ? (
                        <small className="graph-delta">{questionMark(q.id)?.label}</small>
                      ) : overview.pending_questions?.includes(q.id) ? (
                        !reviewOnCard && <small>需复核</small>
                      ) : (
                        branches.length > 1 && prompt(q) && <small className="unexplored">尚无分析</small>
                      )}
                      <Icon name="arrow-right" size={15} /></span>
                      <strong>{q.content.text}</strong>
                    </button>
                    {!!q.content.evidence_uses?.length && cards.some(c => c.here.some(h => h.q.id === q.id)) && (
                      <button type="button" className="graph-direct-link" onClick={() => inspect({question:q.id})}>
                        {q.content.evidence_uses.length} 处直接引用的资料 <Icon name="chevron-right" size={13}/>
                      </button>
                    )}
                    {focused && current !== q && hasReading(q) && (
                      <button className="graph-branch-sibling" type="button" onClick={()=>focus(q.id)}>
                        转到这一问<Icon name="chevron-right" size={14}/>
                      </button>
                    )}
                    {reading && <Finding question={q} fact={reading.facts[0]}
                      progress={findingChange(reading.facts[0], q)} live={reading.live}
                      count={reading.facts.length} scope={reading.scope} combined={false}
                      multi={false} inspect={inspect} />}
                    </section>
                  )})}
                </div>
              )}
              {!branches.length && visible.length > 0 && <p className="graph-ungrouped">已有分析</p>}
              {cells.length > 0 && (
                <>
                  {!!routes.length && <InquiryRoutes scale={scale} level="work" links={routes.map(r=>({
                    ...r, highlight: tracking ? r.from === tracking || r.to === tracking : r.highlight
                  }))} />}
                  <div className={"graph-work" + (divided ? " wide" : "")} data-n={cells.length}>
                    {cells.map(({card,source}) => card ? (
                      <WorkCard
                        key={card.analysis.id}
                        relation={materialHighlights?.get(card.analysis.id)}
                        follow={follow(card.analysis.id)}
                        card={card}
                        displayed={displayed}
                        progress={changes.find((c) => c.analysis === card.analysis.id)}
                        overview={overview}
                        compact={state.compact}
                        lit={lit}
                        wide={divided}
                        visit={visit}
                        research={research}
                        inspect={inspect}
                      />
                    ) : source && <InquirySource key={source.id} card={source} visit={visit}
                        follow={follow(source.id)} compact={state.compact} research={research}
                        outside={lit && !routes.some(r=>r.from===current.id && r.to===source.id)}
                        detail={()=>inspect({question:source.branch.id})} />)}
                  </div>
                </>
              )}
              {(common || !branches.length) && displayed.length > 0 && (
                <>
                  {!!links.length && <InquiryRoutes scale={scale} level="finding" links={links} />}
                  <div className="graph-judgments" data-n={displayed.length}>
                    {displayed.map(({ q, facts, live, scope }) => (
                      <Finding
                        key={q?.id ?? "all"}
                        question={q}
                        fact={facts[0]}
                        progress={findingChange(facts[0], q)}
                        live={live}
                        inspect={inspect}
                        scope={scope}
                        combined={common}
                        count={common ? 1 : facts.length}
                        multi={!common && !focused && branches.length > 1}
                      />
                    ))}
                  </div>
                </>
              )}
              {page.pages > 1 && (
                <nav aria-label="更多分析" className="graph-pages">
                  <button
                    type="button"
                    disabled={!page.index}
                    onClick={() => change({ page: page.index - 1 })}
                  >
                    <Icon name="chevron-left" size={15} />
                    上一组
                  </button>
                  <span>
                    {page.index + 1} / {page.pages}　共 {cards.length} 项分析
                  </span>
                  <button
                    type="button"
                    disabled={page.index === page.pages - 1}
                    onClick={() => change({ page: page.index + 1 })}
                  >
                    下一组
                    <Icon name="chevron-right" size={15} />
                  </button>
                </nav>
              )}
              {current && (
                <>
                  {clarification && (
                    <details className="graph-clarified" key={current.id}
                      data-finding={"clarification/" + current.id} open={!displayed.length}>
                      <summary>问题已调整，查看原因</summary>
                      <p>{clarification}</p>
                    </details>
                  )}
                  {(focused || questions.length === 1) &&
                    !cards.some((c) => c.owner) &&
                    !current.content.evidence_uses?.length &&
                    !missing?.length &&
                    !current.clarification &&
                    !overview.judgment_questions?.includes(current.id) && (
                      <p className="inquiry-open">这个问题还没有关联分析。</p>
                    )}
                  {!!missing?.length && (
                    <p className="inquiry-open">有 {missing.length} 项相关分析暂不可用。</p>
                  )}
                </>
              )}
              {!!overview.reports?.length && (
                <section className="graph-editions" aria-label="研究报告">
                  {byWork(overview.reports).map((report) => {
                    const count = new Set(report.judgments?.map((j) => j.record_id)).size;
                    const taskId = report.task_id;
                    return (
                      <article key={report.id} data-new={changes.some((c) => c.report === report.id) || undefined}>
                        <div>
                          <span><Icon name="book" size={16} />
                            {editionCaption(overview.reports ?? [], report) || "研究报告"}
                          </span>
                          {!!count && <small>引用 {count} 项判断</small>}
                          {!!report.passages_to_review && <strong>{report.passages_to_review} 处待核对</strong>}
                          {!!report.unresolved_passages && <small>{report.unresolved_passages} 处关联待查</small>}
                          {!!report.revised_passages && <small>{report.revised_passages} 处有后续判断</small>}
                          {taskId && (
                            <button type="button" onClick={() =>
                              visit({ kind: "task", id: taskId }, report.title)}>
                              查看相关讨论
                            </button>
                          )}
                        </div>
                        <button type="button" className="graph-edition-link"
                          onClick={() => visit({ kind: "report", id: report.id }, report.title)}>
                          <span>{report.title}</span><Icon name="arrow-right" size={19} />
                        </button>
                      </article>
                    );
                  })}
                </section>
              )}
            </div>
            </div>
          </div>
          <footer
            data-reader-controls
            className="graph-foot"
            ref={foot}
            onKeyDown={(e) => {
              if (e.key !== "Escape" || (!tray && !concept)) return;
              e.preventDefault();
              foot.current?.querySelector<HTMLButtonElement>('button[aria-expanded="true"]')?.focus();
              closeTray();
            }}
          >
            {current && (focused || questions.length === 1) && <QuestionHistory id={current.id} />}
            {judged.length > 0 &&
              (!focused || hasReading(current)) &&
              (!focused && judged.length > 1 ? (
                <button
                  type="button"
                  aria-expanded={tray === "judgments"}
                  onClick={() => toggle("judgments")}
                >
                  <Icon name="history" size={16} />
                  判断与变化
                  <DisclosureIcon expanded={tray === "judgments"} size={13} />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => inspect({ question: focused ? current.id : judged[0].id })}
                >
                  <Icon name="history" size={16} />
                  判断与变化
                </button>
              ))}
            {focused && related.length > 0 && (
              <button type="button" aria-expanded={tray === "related"} onClick={() => toggle("related")}>
                <Icon name="link" size={15} />
                相关问题<span className="graph-count">{related.length}</span>
              </button>
            )}
            {!!comparisons.length && (
              <button type="button" aria-expanded={comparisons.length > 1 ? tray === "comparisons" : undefined}
                onClick={() => comparisons.length > 1 ? toggle("comparisons") :
                  inspect({question: comparisons[0].content.question_id, comparison: comparisons[0].id})}>
                <Icon name="overview" size={16} />比较方案<span className="graph-count">{comparisons.length}</span>
              </button>
            )}
            {tray==="comparisons" && <section className="graph-tray" aria-label="选择比较方案">
              <h4>查看哪组比较？</h4>
              {comparisons.map(item=>
                <button type="button" key={item.id}
                  onClick={()=>inspect({question:item.content.question_id,comparison:item.id})}>
                  <span>{item.content.name}</span><small>{item.content.alternatives.length + 1} 种方案</small>
                </button>)}
            </section>}
            {shortcuts}
            {(tray === "judgments" || tray === "related") && (
              <section
                className="graph-tray"
                aria-label={tray === "related" ? "相关问题" : "按问题查看判断"}
              >
                <h4>{tray === "related" ? "相关问题" : "查看哪个问题的判断？"}</h4>
                {(tray === "related" ? related : judged).map((q) => (
                  <button
                    key={q.id}
                    type="button"
                    onClick={() => (tray === "related" ? focus(q.id) : inspect({ question: q.id }))}
                  >
                    <span>{q.content.text}</span>
                    {overview.pending_questions?.includes(q.id) && <small>需复核</small>}
                    <Icon name="chevron-right" size={14} />
                  </button>
                ))}
              </section>
            )}
            {linked.length > 0 && (
              <Concepts
                id={concept?.id}
                setId={(concept) => {
                  showTray(undefined);
                  change({ concept });
                }}
                concepts={linked}
                measurements={overview.measurements}
                onEdit={onEdit}
                expanded={tray === "concepts"}
                toggle={() => toggle("concepts")}
              />
            )}
            {(!early || hasSubject || !!overview.reports?.length) && viewport.controls}
          </footer>
          {children}
        </>
      )}
    </section>
  );
}
