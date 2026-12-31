import { useRef, useState } from "react";
import type { HistorySource, HistoryTurn, TurnNote } from "../../shared/api/workspace";
import { editionCaption } from "../report/reportEdition";
import { MessageDiscussion } from "../../shared/MessageDiscussion";
import { DisclosureIcon, Icon } from "../../shared/Icon";
import type { HistoryViewProps } from "./ResearchHistoryView";
import { FindingOriginals, OriginalContent } from "./HistoryOriginal";
import { CurrentUses, HistoricalLinks, RevisionNote } from "./HistoryLinks";
import { ResearchRecordDetail } from "./ResearchRecordDetail";
import { readableDate, sourceKey, workSourceKey, type SourceRef } from "./researchHistoryProjection";
import { branchesOf } from "./inquiryLayout";
import { FigurePreview } from "./InquiryMiniature";
import "./inquiry-graph.css";
import "./inquiry-reading.css";
import { savedWork } from "./activityWork";
import { adjacentAnalysis, day, destinations, noteLabel, researcher, time, turnParts, turnEvidence, turnState, useChanged } from "./turnReading";

type Props = HistoryViewProps & {
  cited?: string;
  neighbours?: HistoryTurn[];
  jump?: (turn:HistoryTurn)=>void;
  turn: HistoryTurn;
  query: string;
  inspect: (id: string) => void;
  revisit: (note: string) => (() => void) | undefined;
};
type Place = { question: string; analysis?: string; label: string };

function Locations({ places, visit }: { places: Place[]; visit: NonNullable<Props["onLocate"]> }) {
  const container = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  if (!places.length) return null;
  const go = (place: Place) => visit(place.question, place.analysis);
  return (
    <div
      className="turn-locations"
      ref={container}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(e) => {
        if (open && e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          setOpen(false);
          container.current?.querySelector("button")?.focus();
        }
      }}
    >
      <button
        aria-expanded={places.length > 1 ? open : undefined}
        title={places.length === 1 ? places[0].label : undefined}
        onClick={() => (places.length === 1 ? go(places[0]) : setOpen(!open))}
      >
        <Icon name="locate" size={16} />
        {places[0].analysis ? "定位分析" : "在研究图中查看"}
        {places.length > 1 ? <DisclosureIcon expanded={open} size={14} /> : <Icon name="arrow-right" size={14} />}
      </button>
      {open && (
        <div>
          {places.map((p) => (
            <button key={p.question} onClick={() => go(p)}>
              {p.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function TurnMessage({ source, view, lead }: { source: HistorySource; view: Props; lead?: boolean }) {
  const mine = researcher(source);
  const title = mine
    ? "研究者原话"
    : source.details?.event_kind === "model_completed"
      ? "过程说明"
      : "助手原回复";
  const key = sourceKey(source.ref);
  const cited = source.ref.id === view.cited;
  return (
    <section
      data-turn-item={key}
      data-cited={cited || undefined}
      tabIndex={cited ? -1 : undefined}
      className={"turn-message" + (mine ? " from-author" : "")}
      aria-label={title}
    >
      <header>
        <Icon name={mine ? "user" : "chat"} size={16} />
        <h4>{title}</h4>
        <time title={readableDate(source.created_at)}>{time(source.created_at)}</time>
        <MessageDiscussion commands={{ onQuote: view.onDiscuss, onContinue: view.onContinue }}
          eventId={source.ref.id} taskId={source.task_id} researcher={mine} />
      </header>
      <OriginalContent inline source={source.ref} research={view.research} version={view.version} lead={lead && !cited} />
    </section>
  );
}

function BaseMaterials({ source, view }: { source: HistorySource; view: Props }) {
  const inputs = source.base_materials;
  if (!inputs?.length) return null;
  const links = inputs.map(({ target, title }) => {
    const original = savedWork(target, title);
    return (
      <button key={original.id} type="button" data-evidence={original.id}
        title="打开加工前保存的材料版本"
        onClick={() => view.onOpen(original)}>
        {title}<Icon name="undock" size={14} />
      </button>
    );
  });
  if (inputs.length === 1) return <div className="turn-inputs">来源材料{links}</div>;
  return (
    <details className="turn-inputs">
      <summary>来源材料（{inputs.length} 项）</summary>
      {links}
    </details>
  );
}

function Product({ source, view, places }: { source: HistorySource; view: Props; places: Place[] }) {
  const items = destinations(source, view.catalog, view.turn.views);
  const report = source.ref.kind === "report";
  const single = items.length === 1 && !items[0].node.target?.artifact_name;
  const label = report
    ? editionCaption(view.catalog?.inquiry?.reports ?? [], {
        id: source.ref.id, title: source.title, edition: source.edition,
      }) || "研究报告"
    : source.work_label ?? (source.ref.kind === "code" ? "分析" : "成果");
  const failed = ["failed", "stopped", "timed_out"].includes(source.status ?? "");
  const finished = source.details?.finished_at;
  function labelFor(item: (typeof items)[number]) {
    const { node, category } = item;
    if (!node.target?.artifact_name) return node.title === source.title ? "查看分析" : node.title;
    if (category !== "table" && category !== "figure") return node.title;
    const group = items.filter((i) => i.category === category);
    const kind = category === "table" ? "原表" : "图";
    const name = node.target.artifact_name;
    const generic =
      node.title === name || node.title === name.replace(/\.[^.]+$/, "") || node.title === source.title;
    if (!generic) return node.title;
    return group.length === 1 ? kind : kind + " " + (group.indexOf(item) + 1);
  }
  const matched = !!view.query && source.title.toLowerCase().includes(view.query.toLowerCase());
  const directFigure = items.find(item => item.category === "figure" && labelFor(item) === item.node.title);
  const compact = directFigure && !matched && !failed && !report && items.length <= 2;
  return (
    <div className={"turn-product" + (compact ? " compact" : "")} data-turn-item={workSourceKey(source)}>
      <span title={source.title}>
        <Icon name={report ? "book" : source.target ? "table" : "chart"} size={16} />
        {failed ? "未完成" : source.ref.kind==="code" && source.status==="succeeded" ? "已完成" : label}
        {source.ref.kind==="code" && typeof finished==="string" && (
          <time title={readableDate(finished)}>{new Date(finished).toLocaleTimeString("zh-CN",{hour12:false})}</time>
        )}
      </span>
      <div>
        {single ? (
          <button
            className="turn-direct"
            data-evidence={items[0].node.id}
            title={report || (source.target?.kind === "material" && source.target.version)
              ? "打开当时保存的版本" : undefined}
            onClick={() => view.onOpen(items[0].node)}
          >
            {items[0].node.target?.visualization_reading ? items[0].node.title : source.title}
            <Icon name="undock" size={15} />
          </button>
        ) : (
          <>
            {!compact && <div className="turn-work-title">
              <h4>{source.title}</h4>
              {!!places.length && view.onLocate && <Locations places={places} visit={view.onLocate} />}
            </div>}
            {!!items.length && (
              <div className="turn-artifacts">
                {items.map((item) => (
                  <button
                    key={item.node.id}
                    data-evidence={item.node.id}
                    onClick={() => view.onOpen(item.node)}
                    title={item.node.target?.artifact_name || item.node.title}
                  >
                    <Icon
                      name={
                        item.category === "table"
                          ? "table"
                          : item.category === "figure"
                            ? "chart"
                            : "undock"
                      }
                      size={14}
                    />
                    {labelFor(item)}
                  </button>
                ))}
              </div>
            )}
            {!items.length && (
              <OriginalContent
                source={source.ref}
                research={view.research}
                version={view.version}
                onOpenSource={view.onOpenSource}
              />
            )}
          </>
        )}
        <BaseMaterials source={source} view={view} />
        {(single || compact) && !!places.length && view.onLocate && <Locations places={places} visit={view.onLocate} />}
        <CurrentUses uses={source.current_uses} view={view} empty={source.target ? "暂未关联问题" : undefined} />
      </div>
    </div>
  );
}

function JudgmentNote({ note, view, sharedSubject }: { note: TurnNote; view: Props; sharedSubject?: boolean }) {
  const inquiry = view.catalog?.inquiry;
  const hypothesis = note.record_id && inquiry?.findings?.some(
    fact => fact.id === note.record_id && fact.judgment_kind === "hypothesis",
  );
  const scopeLabel = { current: hypothesis ? "假设待检验" : "仍作依据", pending: "待复核", history: "已不再采用" };
  const questions = inquiry ? branchesOf(inquiry) : [];
  const scopes = note.scopes ?? [];
  const only = scopes.length === 1 && scopes[0];
  const sameUse = only && only.status === "current" && !only.successor &&
    only.question_id === note.question_id && view.turn.question_ids?.includes(only.question_id) &&
    note.question_at_time && questions.some(q => q.id === only.question_id && q.content.text === note.question_at_time) &&
    (!only.reason || only.reason === note.reason || only.reason === note.qualification);
  const evidence = (basis: TurnNote["basis"], label: string) =>
    basis &&
    view.onOpenFinding && (
      <button
        data-evidence={note.id + label}
        onClick={() => view.onOpenFinding?.({ kind: "evidence", target: basis })}
      >
        {label}
        <Icon name="chevron-right" size={14} />
      </button>
    );
  const historical = note.status === "history";
  const pending = note.status === "pending";
  const warning = useChanged(note, "history") || useChanged(note, "pending");
  const openRecord = (id: string, label: string) => (
    <button data-evidence={"record:" + id} onClick={() => view.inspect(id)}>
      {label}
      <Icon name="chevron-right" size={14} />
    </button>
  );
  return (
    <section className={"turn-note" + (warning ? " changed" : "")} data-turn-item={note.id}>
      <header>
        <strong>{noteLabel(note)}</strong>
        {note.actor && <span>{note.actor === "user" ? "研究者" : "助手"}</span>}
        {historical ? <span>{scopeLabel.history}</span> : pending ? <span>{scopeLabel.pending}</span>
          : sameUse ? <span>{scopeLabel.current}</span> : null}
        {note.record_id && openRecord(note.record_id, "查看依据")}
      </header>
      {note.excerpt && <blockquote>{note.excerpt}</blockquote>}
      {note.question_at_time && !sharedSubject && <p className="turn-subject">{note.question_at_time}</p>}
      {note.previous && <p className="turn-prior">原判断　{note.previous}</p>}
      <p>
        {note.kind === "challenge" && <span className="turn-hint">原判断</span>}
        {note.text}
      </p>
      {note.reason && note.reason !== note.text && (
        <p className="turn-context">
          <span className="turn-hint">{note.kind === "challenge" ? "异议理由" : "理由"}</span>
          {note.reason}
        </p>
      )}
      {note.qualification && note.qualification !== note.reason && (
        <p className="turn-condition">
          <span>适用条件</span>
          {note.qualification}
        </p>
      )}
      {note.previous_id && openRecord(note.previous_id, "对照原记录")}
      {evidence(note.basis, note.kind === "correct_fact" ? "查看原始记录" : "查看采用依据")}
      {evidence(note.replacement, "查看纠正后的记录")}
      {note.analysis_id && note.question_id && view.onLocate && (
        <button onClick={() => view.onLocate?.(note.question_id!, note.analysis_id!)}>
          定位分析
          <Icon name="locate" size={14} />
        </button>
      )}
      {!sameUse && scopes.length > 0 && (
        <div className="turn-scopes">
          {scopes.map((scope) => {
            const q = questions.find((q) => q.id === scope.question_id);
            const title = q?.content.text;
            return (
              <div key={scope.question_id} data-status={scope.status}>
                <span>{scopeLabel[scope.status]}</span>
                <div>
                  {q && view.onLocate ? (
                    <button onClick={() => view.onLocate?.(q.id)}>
                      {title}
                      <Icon name="locate" size={14} />
                    </button>
                  ) : (
                    <span>{title || "相关问题"}</span>
                  )}
                  {scope.reason && scope.reason !== note.reason && scope.reason !== note.qualification && (
                    <p>{scope.reason}</p>
                  )}
                  {scope.successor && openRecord(scope.successor, "查看后续判断")}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

function Clarification({
  note,
  query,
  subsequent = false,
  revisit,
}: {
  note: TurnNote;
  query?: string;
  subsequent?: boolean;
  revisit?: () => void;
}) {
  return (
    <aside data-turn-item={note.id} className="turn-clarification">
      <header>
        <Icon name={subsequent ? "history" : "edit"} size={16} />
        <strong>
          {subsequent
            ? "后来澄清了研究问题"
            : note.actor === "user"
              ? "研究者纠正了问题"
              : "本轮澄清了研究问题"}
        </strong>
        {subsequent && note.at && <time>{readableDate(note.at)}</time>}
        {revisit && (
          <button onClick={revisit}>
            回看这轮讨论
            <Icon name="arrow-right" size={14} />
          </button>
        )}
      </header>
      <p>{note.reason || note.text}</p>
      {note.reason && (
        <details data-finding={note.id} open={!!query && [note.previous, note.text].some(
          text => text?.toLowerCase().includes(query.toLowerCase()),
        )}>
          <summary>查看问题表述{subsequent ? "" : "的变化"}</summary>
          {note.previous && (
            <p>
              <span>原问题</span>
              {note.previous}
            </p>
          )}
          <p>
            <span>澄清后</span>
            {note.text}
          </p>
        </details>
      )}
    </aside>
  );
}

export function TurnArticle(view: Props) {
  const { turn, onLocate, query } = view;
  const { question, reply, earlier, steps, changes, issues, judgments, reasons, pending, historical } = turnParts(turn);
  const {primary, runs, result, alternatives} = turnEvidence(turn,view.catalog);
  const outcome = turn.outcome;
  const openWork = outcome && turnState[outcome.status];
  const groupRuns = runs.length > 1 || !!primary;
  const {previous,next}=adjacentAnalysis(turn,view.neighbours??[]);
  const limits=new Set(judgments.filter(n=>n.kind==="apply" && n.inference && n.qualification)
    .map(n=>n.qualification));
  const limit=limits.size===1 && new Set(judgments.map(n=>n.question_id)).size===1 && [...limits][0];
  const inquiry = view.catalog?.inquiry;
  const questions = inquiry ? branchesOf(inquiry) : [];
  const places = (turn.question_ids ?? []).flatMap((id) => {
    const q = questions.find((q) => q.id === id);
    return q ? [{ question: id, label: q.content.text }] : [];
  });
  const placesFor = (source: HistorySource) => {
    if (source.current_uses?.length) return [];
    const analysis = source.details?.analysis_id;
    if (typeof analysis !== "string" || !inquiry?.analyses.some((a) => a.id === analysis)) return [];
    return questions
      .filter((q) => q.content.uses?.some((u) => u.analysis_id === analysis &&
        (!u.table || source.ref.kind === "code" && u.table.run_id === source.ref.id)))
      .map((q) => ({ question: q.id, analysis, label: q.content.text }));
  };
  const first = questions.find((q) => q.id === turn.question_ids?.[0]);
  const exchange = !!question && !!reply;
  const matches = (ids: string[]) => ids.some((id) =>
    (view.cited != null && id === "message:" + view.cited) || (!!query && turn.matches?.includes(id)),
  );
  const matchedStep = matches(steps.map(s => sourceKey(s.ref)));
  const [showSteps, toggleSteps] = useState(matchedStep);
  const [showEarlier,toggleEarlier]=useState(matches(earlier.map(s=>sourceKey(s.ref))));
  const stages = steps.length > 0 && (
    <details
      className="turn-fold"
      data-finding="steps"
      open={showSteps}
      onToggle={(e) => toggleSteps(e.currentTarget.open)}
    >
      <summary>
        过程说明 <span>{steps.length}</span>
      </summary>
      {showSteps && steps.map((s) => <TurnMessage key={s.ref.id} source={s} view={view} />)}
    </details>
  );
  const notes = turn.notes ?? [];
  const subjects = notes.filter(n => n.question_at_time);
  const common = subjects.length > 1 && !!subjects[0].question_id && subjects.every(n =>
    n.question_id === subjects[0].question_id && n.question_at_time === subjects[0].question_at_time,
  ) && subjects[0];
  const subjectInIssue = common && issues.some(n =>
    n.question_id === common.question_id && n.text === common.question_at_time,
  );
  const cues = [...new Set(changes.map(noteLabel))];
  if (pending) cues.push("有判断待复核");
  if (historical) cues.push("有判断已不再采用");
  const context = (
    <>
      {common && !subjectInIssue && <p className="turn-shared-subject">{common.question_at_time}</p>}
      {changes.map(n => {
        if (n.kind === "clarify") return (
          <div key={n.id}>
            <Clarification note={n} query={query} />
            <HistoricalLinks note={n} view={view} />
          </div>
        );
        if (n.edition || n.kind === "sample_design") return <RevisionNote key={n.id} note={n} view={view} />;
        return <JudgmentNote key={n.id} note={n} view={view} sharedSubject={!!common} />;
      })}
      {issues.map(n => n.edition ? <RevisionNote key={n.id} note={n} view={view} /> : (
        <div className="turn-issue" key={n.id} data-turn-item={n.id}>
          <Icon name="tree" size={15} />
          <span>研究问题</span>
          <p>{n.text}</p>
        </div>
      ))}
      {[...judgments, ...reasons].map(n => <JudgmentNote key={n.id} note={n} view={view} sharedSubject={!!common} />)}
      {stages}
    </>
  );
  return (
    <>
      <div className="turn-header" data-reader-controls="">
        <span>
          {day(turn.at)} <time>{time(turn.at)}</time>
        </span>
        {onLocate && <Locations places={places} visit={onLocate} />}
      </div>
      <div className="turn-content">
        {question && <TurnMessage key={question.ref.id} source={question} view={view} />}
        {!question &&
          !changes.length &&
          !issues.length &&
          !!first &&
          !judgments.some((n) => n.question_at_time) && <h3>{first.content.text}</h3>}
        {(turn.later ?? []).map((n) => (
          <Clarification key={n.id} note={n} subsequent revisit={view.revisit(n.id)} />
        ))}
        {openWork && <aside className="turn-outcome" role="status" data-state={outcome.status}>
          <strong>{openWork}</strong>
          {outcome.outstanding?.map(item=><span key={item}>{item}</span>)}
        </aside>}
        {reply && <TurnMessage key={reply.ref.id} source={reply} view={view}
          lead={!query && !!primary && !openWork}/>}
        {!!limit && primary && !openWork && !reply?.excerpt?.includes(limit) && (
          <p className="turn-qualification">{limit}</p>
        )}
        {primary && <section className="turn-primary reading-map" aria-label="本轮结果图">
          <header>
            <Icon name="chart" size={17}/><h4>{primary.figure.title}</h4>
            {view.onLocate && <Locations places={placesFor(primary.run)} visit={view.onLocate}/>}
          </header>
          <FigurePreview key={JSON.stringify(primary.figure)} research={view.research}
            figure={primary.figure} heading={primary.figure.title}
            visit={(target,title)=>view.onOpen(savedWork(target,title))}/>
          <CurrentUses uses={primary.run.current_uses} view={view} />
        </section>}
        {alternatives.length>0 && <nav className="turn-related" aria-label="本轮结果图">
          <span>本轮结果图</span>
          {alternatives.map(({run,figure})=>{
            const target={kind:"code" as const,id:figure.run_id,artifact_name:figure.artifact_name};
            const original=savedWork(target,figure.title);
            const shared=alternatives.some(item=>item.figure!==figure && item.figure.title===figure.title);
            return <button key={original.id} data-evidence={original.id} title={run.title}
              onClick={()=>view.onOpen(original)}><Icon name="chart" size={15}/>{figure.title}
              {shared && <time>{time(run.created_at)}</time>}</button>
          })}
        </nav>}
        {result.length > 0 && (
          <section className="turn-works" aria-label={question ? "本轮成果" : "保存的成果"}>
            {result.map((s) => (
              <Product key={workSourceKey(s)} source={s} view={view} places={placesFor(s)} />
            ))}
          </section>
        )}
        {!!view.jump && !!(previous||next) && <nav className="turn-related" aria-label="同一项分析的其他轮次">
          <span>同一项分析</span>
          {previous && <button type="button" title={turnParts(previous).title}
             onClick={()=>view.jump?.(previous)}><Icon name="arrow-left" size={14}/>前一次　{time(previous.at)}</button>}
          {next && <button type="button" title={turnParts(next).title}
             onClick={()=>view.jump?.(next)}>后一次　{time(next.at)}<Icon name="arrow-right" size={14}/></button>}
        </nav>}
        {!!earlier.length && <details className="turn-fold turn-earlier" data-finding="replies"
          open={showEarlier} onToggle={(e)=>toggleEarlier(e.currentTarget.open)}>
          <summary>此前的答复 <span>{earlier.map(s=>time(s.created_at)).filter(Boolean).join("、")}</span></summary>
          {showEarlier && earlier.map(s=><TurnMessage key={s.ref.id} source={s} view={view}/>)}
        </details>}
        {groupRuns && <details className="turn-fold turn-runs" data-finding="runs"
          open={matches(runs.map(s=>sourceKey(s.ref))) || (!reply && !primary)}>
          <summary>{runs.length} 次运行记录</summary>
          <section className="turn-works" aria-label="各次运行">
            {runs.map(s=><Product key={sourceKey(s.ref)} source={s} view={view} places={placesFor(s)}/>)}
          </section>
        </details>}
        {exchange && notes.length > 0 ? (
          <details className="turn-fold turn-basis" data-finding="basis"
            open={matchedStep || matches(notes.map(n => n.id))}>
            <summary>
              本轮依据
              {cues.length > 0 && (
                <span className={pending || historical ? "turn-warning" : undefined}>{cues.join("、")}</span>
              )}
            </summary>
            {context}
          </details>
        ) : context}
      </div>
    </>
  );
}

export function TurnRecord({
  id,
  view,
  back,
  reading,
}: {
  id: string;
  view: HistoryViewProps;
  back: () => void;
  reading: (id: string) => void;
}) {
  const [recordId, setRecordId] = useState(id);
  const source: SourceRef = { kind: "record", id: recordId };
  return (
    <>
      <div className="turn-header">
        <button onClick={back}>
          <Icon name="arrow-left" size={16} />
          返回研究记录
        </button>
        {view.onDiscuss && (
          <button onClick={() => view.onDiscuss?.({ kind: "activity", activity_id: null, source })}>
            <Icon name="reply" size={16} />
            引用这条记录
          </button>
        )}
      </div>
      <div className="turn-content turn-record">
        <ResearchRecordDetail
          research={view.research}
          id={id}
          revision={view.version}
          onReadingChange={(next) => {
            setRecordId(next);
            reading(next);
          }}
          renderOriginals={
            view.onOpenFinding
              ? (entry) => (
                  <FindingOriginals entry={entry} work={view.catalog?.items} open={view.onOpenFinding!} />
                )
              : undefined
          }
        />
      </div>
    </>
  );
}
