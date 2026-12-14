import { useRef, useState } from "react";
import type { HistorySource, HistoryTurn, TurnNote } from "../../shared/api/workspace";
import { Icon } from "../../shared/Icon";
import type { HistoryViewProps } from "./ResearchHistoryView";
import { FindingOriginals, OriginalContent } from "./HistoryOriginal";
import { ResearchRecordDetail } from "./ResearchRecordDetail";
import { readableDate, sourceKey, type SourceRef } from "./researchHistoryProjection";
import { branchesOf } from "./inquiryLayout";
import { day, destinations, noteLabel, researcher, time, turnParts } from "./turnReading";

type Props = HistoryViewProps & {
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
        <Icon name={places.length > 1 ? "chevron-down" : "arrow-right"} size={14} />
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

function TurnMessage({ source, view }: { source: HistorySource; view: Props }) {
  const mine = researcher(source);
  const title = mine
    ? "研究者原话"
    : source.details?.event_kind === "model_completed"
      ? "过程说明"
      : "助手原回复";
  const related = source.primary_activity_id ?? source.activity_ids?.[0] ?? null;
  const key = sourceKey(source.ref);
  return (
    <section
      data-turn-item={key}
      className={"turn-message" + (mine ? " from-author" : "")}
      aria-label={title}
    >
      <header>
        <Icon name={mine ? "user" : "chat"} size={16} />
        <h4>{title}</h4>
        <time title={readableDate(source.created_at)}>{time(source.created_at)}</time>
        {view.onDiscuss && (
          <button
            type="button"
            data-evidence={key}
            title="从这条原内容继续讨论"
            onClick={() => {
              view.onSelect({ activity_id: related, source: source.ref });
              view.onDiscuss?.(
                { kind: "activity", activity_id: related, source: source.ref },
                title + "　" + readableDate(source.created_at),
              );
            }}
          >
            <Icon name="reply" size={15} />
            从这里继续讨论
          </button>
        )}
      </header>
      <OriginalContent inline source={source.ref} research={view.research} version={view.version} />
    </section>
  );
}

function Product({ source, view, places }: { source: HistorySource; view: Props; places: Place[] }) {
  const items = destinations(source, view.catalog, view.turn.views);
  const report = source.ref.kind === "report";
  const single = items.length === 1 && !items[0].node.target?.artifact_name;
  const label = report
    ? "正式报告"
    : source.ref.kind === "result"
      ? "拟合结果"
      : source.ref.kind === "code"
        ? "分析"
        : "成果";
  const failed = ["failed", "stopped", "timed_out"].includes(source.status ?? "");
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
  return (
    <div className="turn-product" data-turn-item={sourceKey(source.ref)}>
      <span>
        <Icon name={report ? "book" : "chart"} size={16} />
        {failed ? "未完成" : label}
      </span>
      <div>
        {single ? (
          <button
            className="turn-direct"
            data-evidence={items[0].node.id}
            onClick={() => view.onOpen(items[0].node)}
          >
            {items[0].node.target?.visualization_reading ? items[0].node.title : source.title}
            <Icon name="undock" size={15} />
          </button>
        ) : (
          <>
            <div className="turn-work-title">
              <h4>{source.title}</h4>
              {!!places.length && view.onLocate && <Locations places={places} visit={view.onLocate} />}
            </div>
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
        {single && !!places.length && view.onLocate && <Locations places={places} visit={view.onLocate} />}
      </div>
    </div>
  );
}

const scopeLabel = { current: "仍作依据", pending: "待复核", history: "已不再采用" };

function JudgmentNote({ note, view }: { note: TurnNote; view: Props }) {
  const inquiry = view.catalog?.inquiry;
  const questions = inquiry ? branchesOf(inquiry) : [];
  const scopes = note.scopes ?? [];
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
  const warning = historical || pending || scopes.some((s) => s.status !== "current");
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
        {note.actor === "user" && <span>研究者</span>}
        {historical ? <span>已不再采用</span> : pending ? <span>待复核</span> : null}
        {note.record_id && openRecord(note.record_id, "查看依据")}
      </header>
      {note.excerpt && <blockquote>{note.excerpt}</blockquote>}
      {note.question_at_time && <p className="turn-subject">{note.question_at_time}</p>}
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
      {scopes.length > 0 && (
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
  subsequent = false,
  revisit,
}: {
  note: TurnNote;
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
        <details data-finding={note.id}>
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
  const { question, messages, products, changes, issues, judgments, reasons } = turnParts(turn);
  const answers = messages.filter((s) => s !== question && s.details?.event_kind !== "model_completed");
  const steps = messages.filter((s) => s.details?.event_kind === "model_completed");
  const inquiry = view.catalog?.inquiry;
  const questions = inquiry ? branchesOf(inquiry) : [];
  const places = (turn.question_ids ?? []).flatMap((id) => {
    const q = questions.find((q) => q.id === id);
    return q ? [{ question: id, label: q.content.text }] : [];
  });
  const placesFor = (source: HistorySource) => {
    const analysis = source.details?.analysis_id;
    if (typeof analysis !== "string" || !inquiry?.analyses.some((a) => a.id === analysis)) return [];
    return questions
      .filter((q) => q.content.uses?.some((u) => u.analysis_id === analysis))
      .map((q) => ({ question: q.id, analysis, label: q.content.text }));
  };
  const first = questions.find((q) => q.id === turn.question_ids?.[0]);
  const different = judgments.some(
    (n) =>
      n.status === "history" || n.status === "pending" || n.scopes?.some((s) => s.status !== "current"),
  );
  const matches = (ids: string[]) => !!query && ids.some((id) => turn.matches?.includes(id));
  const [showSteps, toggleSteps] = useState(() => matches(steps.map((s) => sourceKey(s.ref))));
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
  const group = (title: string, notes: TurnNote[], expanded = false) =>
    notes.length > 0 ? (
      <details
        className="turn-fold"
        data-finding={title}
        open={expanded || matches(notes.map((n) => n.id))}
      >
        <summary>
          {title}
          <span>{notes.length}</span>
        </summary>
        {notes.map((n) => (
          <JudgmentNote key={n.id} note={n} view={view} />
        ))}
      </details>
    ) : null;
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
        {changes.map((n) =>
          n.kind === "clarify" ? (
            <Clarification key={n.id} note={n} />
          ) : (
            <JudgmentNote key={n.id} note={n} view={view} />
          ),
        )}
        {issues.map((n) => (
          <div className="turn-issue" key={n.id} data-turn-item={n.id}>
            <Icon name="tree" size={15} />
            <span>研究问题</span>
            <p>{n.text}</p>
          </div>
        ))}
        {products.length > 0 && (
          <section className="turn-works" aria-label="本轮成果">
            {products.map((s) => (
              <Product key={sourceKey(s.ref)} source={s} view={view} places={placesFor(s)} />
            ))}
          </section>
        )}
        {group("当时的判断与当前适用范围", judgments, !question || different)}
        {group("当时的方法与理由", reasons, !question && !judgments.length)}
        {stages}
        {answers.map((s) => (
          <TurnMessage key={s.ref.id} source={s} view={view} />
        ))}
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
          返回本轮讨论
        </button>
        {view.onDiscuss && (
          <button onClick={() => view.onDiscuss?.({ kind: "activity", activity_id: null, source })}>
            <Icon name="reply" size={16} />
            从这里继续讨论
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
