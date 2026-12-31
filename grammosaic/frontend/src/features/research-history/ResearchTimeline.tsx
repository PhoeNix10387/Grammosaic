import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { workspaceApi, type HistoryTurn } from "../../shared/api/workspace";
import { MessageExcerpt } from "./HistoryOriginal";
import { Icon } from "../../shared/Icon";
import type { HistoryViewProps } from "./ResearchHistoryView";
import { historyDateBounds, workSourceKey } from "./researchHistoryProjection";
import type { HistoryReadingPlace } from "./useHistoryWindow";
import { branchesOf } from "./inquiryLayout";
import { capturePosition, restorePosition, type ReadingPosition } from "./readingPosition";
import { TurnArticle, TurnRecord } from "./TurnArticle";
import { day, matchTitle, time, turnParts } from "./turnReading";
import "./timeline.css";

const blank = { query: "", after: "", before: "" };
type Filter = NonNullable<HistoryReadingPlace["filter"]>;
type Page = Awaited<ReturnType<typeof workspaceApi.historyTurns>>;

// Background delivery can append an answer to an older discussion. Compare
// event identities, not labels, activity membership or the length of the list.
function unreadTurns(previous: Page, current: Page, unread: Map<string, string | null>) {
  const old = new Map(previous.turns.map((t) => [t.id, t]));
  const next = new Map<string, string | null>();
  let reachedExisting = false;
  for (const t of current.turns) {
    const before = old.get(t.id);
    if (!before) {
      // Rows exposed at the bottom after withdrawal of an earlier message
      // are older records, not new work.
      if (!reachedExisting || previous.next_offset == null) next.set(t.id, null);
      continue;
    }
    reachedExisting = true;
    const prior = new Set([
      ...(before.sources ?? []).map(workSourceKey),
      ...(before.notes ?? []).map((note) => note.id),
    ]);
    const newSource = (t.sources ?? [])
      .filter((s) => s.details?.event_kind !== "model_completed")
      .map(workSourceKey)
      .reverse()
      .find((id) => !prior.has(id));
    const item = newSource ?? t.notes?.find((n) => !prior.has(n.id))?.id;
    if (item || unread.has(t.id)) next.set(t.id, item ?? unread.get(t.id) ?? null);
  }
  return next;
}

function Title({ text, query }: { text: string; query: string }) {
  const at = query ? text.toLowerCase().indexOf(query.toLowerCase()) : -1;
  if (at < 0) return <>{text}</>;
  return (
    <>
      {text.slice(0, at)}
      <mark>{text.slice(at, at + query.length)}</mark>
      {text.slice(at + query.length)}
    </>
  );
}

function IndexRow({
  turn,
  query,
  selected,
  choose,
}: {
  turn: HistoryTurn;
  query: string;
  selected: boolean;
  choose: () => void;
}) {
  const { title, labels, alert, question, subtitle, quoted } = turnParts(turn);
  const match = query ? matchTitle(turn, query) : null;
  return (
    <button
      type="button"
      className="turn-index-row"
      aria-current={selected ? "true" : undefined}
      onClick={choose}
      title={title}
    >
      <span className="turn-meta">
        <time>{time(turn.at)}</time>
        {labels.map((label) => (
          <span key={label}>{label}</span>
        ))}
        {!!alert && <span className="turn-amended">有后续变化</span>}
      </span>
      <strong>{quoted ? <MessageExcerpt text={title} /> : <Title text={title} query={query} />}</strong>
      {match && match.text !== title && (
        <span className="turn-hit">
          {match.markdown ? (
            <MessageExcerpt text={match.text} />
          ) : (
            <Title text={match.text} query={query} />
          )}
        </span>
      )}
      {!question && !match && subtitle && subtitle !== title && (
        <span className="turn-hit">{subtitle}</span>
      )}
    </button>
  );
}

// Mark rendered text only. Never rewrite Markdown, URLs, or literal quotations.
function markMatches(body: HTMLElement, query: string, reveal: boolean) {
  if (!query || typeof Highlight === "undefined" || !globalThis.CSS?.highlights) return;
  const needle = query.toLowerCase();
  function paint() {
    const ranges: Range[] = [];
    const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
    let node: Node | null;
    while ((node = walker.nextNode())) {
      const text = node.textContent?.toLowerCase() ?? "";
      let i = text.indexOf(needle);
      while (i >= 0) {
        const range = new Range();
        if (i + query.length <= (node.textContent?.length ?? 0)) {
          range.setStart(node, i);
          range.setEnd(node, i + query.length);
          ranges.push(range);
        }
        i = text.indexOf(needle, i + needle.length);
      }
    }
    CSS.highlights.set("record-search", new Highlight(...ranges));
    const visible = reveal && ranges.find(range => range.getClientRects().length);
    if (visible) {
      const rect = visible.getBoundingClientRect();
      const viewport = body.getBoundingClientRect();
      if (rect.bottom > viewport.bottom - 45 || rect.top < viewport.top + 54)
        body.scrollTop += rect.top - viewport.top - 100;
      reveal = false;
    }
  }
  paint();
  const observer = new MutationObserver(paint);
  observer.observe(body, { childList: true, subtree: true });
  const cancel = () => {
    reveal = false;
  };
  const events = ["wheel", "keydown", "pointerdown"];
  for (const e of events) body.addEventListener(e, cancel, true);
  return () => {
    observer.disconnect();
    for (const e of events) body.removeEventListener(e, cancel, true);
    CSS.highlights.delete("record-search");
  };
}

export function ResearchTimeline(view: HistoryViewProps) {
  const { reader, research, version, onSelect } = view;
  const saved = useRef(reader?.place);
  const [filter, apply] = useState<Filter>(saved.current?.filter ?? blank);
  const [draft, edit] = useState(filter);
  const [dates, setDates] = useState(saved.current?.showDates ?? !!(filter.after || filter.before));
  const [page, setPage] = useState<Page>();
  const [unread, notify] = useState(new Map<string, string | null>());
  const [seenReply, acknowledge] = useState(view.replyKey);
  const [busy, loading] = useState(false);
  const [retry, reload] = useState(0);
  const [error, setError] = useState("");
  const [more, paging] = useState(false);
  const [chosen, choose] = useState(saved.current?.turn);
  const [record, inspect] = useState(saved.current?.openedRecord);
  const visibleRecord = useRef(record);
  const idx = useRef<HTMLDivElement>(null);
  const searchField = useRef<HTMLInputElement>(null);
  const body = useRef<HTMLElement>(null);
  const first = useRef(true);
  const count = useRef(saved.current?.count ?? 0);
  const pageRequest = useRef<AbortController | null>(null);
  const article = useRef<ReadingPosition | undefined>(saved.current?.path);
  const visible = page?.turns ?? [];
  const selected = visible.find((t) => t.id === chosen) ?? visible[0];
  const currentSelection = useRef(chosen);
  currentSelection.current = chosen;
  const question = filter.questionId && view.catalog?.inquiry
    ? branchesOf(view.catalog.inquiry).find(q => q.id === filter.questionId)
    : undefined;
  const filtered = !!(filter.questionId || filter.query || filter.after || filter.before);
  const options = {
    query: filter.query || undefined,
    ...(filter.questionId && { question_id: filter.questionId }),
    ...historyDateBounds(filter.after, filter.before),
  };

  useEffect(() => {
    const request = new AbortController();
    setError("");
    loading(true);
    paging(false);
    async function refresh() {
      const limit = Math.min(1000, Math.max(30, count.current));
      let recent = await workspaceApi.historyTurns(research, { ...options, limit }, request.signal);
      // Resolve a cited message in the original turn, irrespective of the
      // user's previous filter. Do not silently substitute the latest answer.
      const message = saved.current?.message;
      if (first.current && message) {
        const containingTurn = () => recent.turns.find(t => t.sources?.some(
          s=>s.ref.kind==="message" && s.ref.id===message,
        ));
        while (!request.signal.aborted && recent.next_offset!=null && !containingTurn()){
          const more=await workspaceApi.historyTurns(research,
            {...options,offset:recent.next_offset,limit},request.signal);
          recent={...more,turns:[...recent.turns,...more.turns]};
        }
        if(request.signal.aborted) return recent;
        const found=containingTurn();
        if (!found) throw new Error("未能在研究记录中定位这条原话。可返回报告查看当时保存的引文。");
        currentSelection.current=found.id;
        choose(found.id);
        return recent;
      }
      const extra = page ? recent.total - page.total : 0;
      // A new head can push the selected last turn just across the page boundary.
      // Re-read a displaced tail only; never keep a withdrawn message as a bookmark.
      if (
        !request.signal.aborted &&
        recent.next_offset != null &&
        extra > 0 &&
        currentSelection.current &&
        !recent.turns.some((t) => t.id === currentSelection.current)
      ) {
        const tail = await workspaceApi.historyTurns(
          research,
          { ...options, offset: recent.next_offset, limit: Math.min(1000, extra) },
          request.signal,
        );
        return { ...tail, turns: [...recent.turns, ...tail.turns] };
      }
      return recent;
    }
    refresh().then(
      (result) => {
        if (request.signal.aborted) return;
        if (page) notify((previous) => unreadTurns(page, result, previous));
        count.current = result.turns.length;
        setPage(result);
        loading(false);
        if (currentSelection.current && !result.turns.some((t) => t.id === currentSelection.current)) {
          inspect(undefined);
          onSelect({});
          article.current = undefined;
          saved.current = undefined;
        }
        choose((current) =>
          current && result.turns.some((t) => t.id === current) ? current : result.turns[0]?.id,
        );
      },
      (e: Error) => {
        if (!request.signal.aborted) {
          setError(e.message);
          loading(false);
        }
      },
    );
    return () => {
      request.abort();
      pageRequest.current?.abort();
    };
  }, [research, version, filter, retry]);

  // A refresh may keep the turn but replace the original message. Never
  // pass the previous message to the assistant while showing its replacement.
  const source = view.selection?.source;
  useLayoutEffect(() => {
    if (source?.kind !== "message" || !selected || selected.id !== chosen) return;
    if (!selected.sources?.some(({ ref }) => ref.kind === "message" && ref.id === source.id)) onSelect({});
  }, [selected, chosen, source, onSelect]);

  async function loadMore() {
    if (page?.next_offset == null || busy || more) return;
    const request = new AbortController();
    pageRequest.current = request;
    paging(true);
    setError("");
    try {
      const next = await workspaceApi.historyTurns(
        research,
        { ...options, offset: page.next_offset },
        request.signal,
      );
      if (request.signal.aborted) return;
      const turns = Array.from(new Map([...page.turns, ...next.turns].map((t) => [t.id, t])).values());
      count.current = turns.length;
      setPage({ ...next, turns });
    } catch (e) {
      if (!request.signal.aborted) setError((e as Error).message);
    } finally {
      if (!request.signal.aborted) paging(false);
    }
  }

  function search(value: Filter) {
    notify(new Map());
    acknowledge(view.replyKey);
    edit(value);
    const next = { ...value, query: value.query.trim() };
    // While the next page loads there is no article to capture on close.
    if (reader) reader.place = { filter: next, count: 0, list: 0, showDates: dates };
    apply(next);
    count.current = 0;
    setPage(undefined);
    saved.current = undefined;
    first.current = true;
    choose(undefined);
    inspect(undefined);
    article.current = undefined;
    if (idx.current) idx.current.scrollTop = 0;
    onSelect({});
  }
  function selectTurn(turn: HistoryTurn) {
    notify((previous) => {
      if (!previous.has(turn.id)) return previous;
      const remaining = new Map(previous);
      remaining.delete(turn.id);
      return remaining;
    });
    acknowledge(view.replyKey);
    if (turn.id !== selected?.id) article.current = undefined;
    inspect(undefined);
    choose(turn.id);
    const { question, messages } = turnParts(turn);
    const source = question ?? messages[0];
    onSelect({ activity_id: source?.primary_activity_id, source: source?.ref });
    requestAnimationFrame(() => {
      idx.current?.querySelector("[aria-current]")?.scrollIntoView?.({ block: "nearest" });
      body.current?.focus({ preventScroll: true });
    });
  }
  useLayoutEffect(() => {
    if (!reader || !page) return;
    reader.capture = () => ({
      filter,
      showDates: dates,
      turn: selected?.id,
      openedRecord: record ? visibleRecord.current : undefined,
      count: count.current,
      list: idx.current?.scrollTop ?? 0,
      path: article.current,
      original: body.current ? capturePosition(body.current) : undefined,
    });
    return () => {
      reader.capture = undefined;
    };
  });
  useLayoutEffect(() => {
    const el = body.current;
    if (!el || !selected) return;
    const resume = first.current ? saved.current : undefined;
    if (resume && idx.current) idx.current.scrollTop = resume.list;
    if (resume?.message) idx.current?.querySelector('[aria-current="true"]')?.scrollIntoView?.({block:"nearest"});
    first.current = false;
    const previous = resume?.message
      ? { top: 0, expanded: [], message: resume.message }
      : resume?.original ?? (!record ? article.current : undefined);
    if (!record) article.current = undefined;
    const cleanup = previous && restorePosition(el, previous);
    const clearMark = markMatches(el, filter.query, !previous);
    return () => {
      cleanup?.();
      clearMark?.();
    };
  }, [selected?.id, record, filter]);
  function openRecord(id: string) {
    if (body.current) article.current = capturePosition(body.current);
    reading(id);
    inspect(id);
  }
  function reading(id: string) {
    visibleRecord.current = id;
    if (view.selection?.source?.kind !== "record" || view.selection.source.id !== id) {
      onSelect({ source: { kind: "record", id } });
    }
  }
  function revisit(id: string) {
    const related = visible.find((t) => t.notes?.some((n) => n.id === id));
    return related ? () => selectTurn(related) : undefined;
  }

  const nextUnread = visible.find((t) => unread.has(t.id));
  const manual = (turn: HistoryTurn) => !turn.sources?.some(s => s.ref.kind === "message");
  const otherReply = filtered && view.replyKey && view.replyKey !== seenReply;
  return (
    <section className="records-reader" aria-label="按时间阅读研究记录">
      <aside className="records-index">
        <form
          role="search"
          aria-label="查找研究记录"
          onSubmit={(e) => {
            e.preventDefault();
            search(draft);
          }}
        >
          {filter.questionId && (
            <div className="records-question">
              <span>问题经过</span>
              <button type="button" onClick={() => search({ ...filter, questionId: undefined })}>
                全部问题
              </button>
              <strong>{question?.content.text ?? "已选问题"}</strong>
            </div>
          )}
          <div className="records-search">
            <input
              ref={searchField}
              type="search"
              value={draft.query}
              aria-label="查找原话、判断或成果"
              placeholder="查找原话、判断或成果"
              onChange={(e) => edit({ ...draft, query: e.target.value })}
            />
            <button type="submit" aria-label="查找" title="查找">
              <Icon name="search" size={17} />
            </button>
            <button
              type="button"
              onClick={() => setDates(!dates)}
              aria-expanded={dates}
              title="按日期查找"
              className={filter.after || filter.before ? "has-dates" : ""}
            >
              <Icon name="filter" size={15} />
              日期
            </button>
          </div>
          {dates && (
            <div className="records-dates">
              <label>
                从
                <input
                  type="date"
                  aria-label="开始日期"
                  value={draft.after}
                  max={draft.before || undefined}
                  onChange={(e) => edit({ ...draft, after: e.target.value })}
                />
              </label>
              <label>
                至
                <input
                  type="date"
                  aria-label="结束日期"
                  value={draft.before}
                  min={draft.after || undefined}
                  onChange={(e) => edit({ ...draft, before: e.target.value })}
                />
              </label>
              <button type="submit">应用日期</button>
            </div>
          )}
          {!!(filter.query || filter.after || filter.before) && (
            <div className="records-applied">
              <span>
                {page ? page.total + " 条相关记录" : "正在查找"}
                {filter.query && "　“" + filter.query + "”"}
                {(filter.after || filter.before) &&
                  "　" + (filter.after || "开始") + " 至 " + (filter.before || "现在")}
              </span>
              <button
                type="button"
                onClick={() => {
                  setDates(false);
                  search({ ...blank, questionId: filter.questionId });
                }}
              >
                清除查找
              </button>
            </div>
          )}
        </form>
        {nextUnread ? (
          <button
            type="button"
            className="turn-unread"
            onClick={() => {
              const anchor = unread.get(nextUnread.id);
              selectTurn(nextUnread);
              requestAnimationFrame(() => {
                const el = body.current;
                if (!el || currentSelection.current !== nextUnread.id) return;
                const node = Array.from(el.querySelectorAll<HTMLElement>("[data-turn-item]")).find(
                  (item) => item.dataset.turnItem === anchor,
                );
                if (!node) {
                  el.scrollTop = 0;
                  return;
                }
                for (let group = node.closest("details"); group; group = group.parentElement?.closest("details") ?? null)
                  group.open = true;
                node.scrollIntoView?.({ block: "start" });
              });
            }}
          >
            <span role="status">{unread.size} 条记录有更新</span>查看
            <Icon name="arrow-right" size={14} />
          </button>
        ) : otherReply && !busy ? (
          <button
            type="button"
            className="turn-unread"
            onClick={() => {
              setDates(false);
              search(blank);
            }}
          >
            <span role="status">收到新回复</span>查看全部记录
            <Icon name="arrow-right" size={14} />
          </button>
        ) : null}
        <div className="turn-index" ref={idx} aria-label="研究时间索引">
          {visible.map((turn, i) => (
            <div key={turn.id}>
              {(!i || day(turn.at) !== day(visible[i - 1].at)) && <h3>{day(turn.at)}</h3>}
              <IndexRow
                turn={turn}
                query={filter.query}
                selected={selected?.id === turn.id}
                choose={() => selectTurn(turn)}
              />
            </div>
          ))}
          {page?.next_offset != null && (
            <button type="button" className="turn-more" disabled={more || busy} onClick={loadMore}>
              {more ? "读取中…" : "查看更早的记录"}
            </button>
          )}
          {busy && <p role="status">正在读取研究记录…</p>}
          {error && (
            <p role="alert">
              研究记录暂未更新　{error}
              <button onClick={() => reload((v) => v + 1)}>重试</button>
            </p>
          )}
        </div>
      </aside>
      {selected ? (
        <article
          className="turn-reading"
          aria-label={manual(selected) ? "研究工作详情" : "本轮讨论"}
          tabIndex={-1}
          key={JSON.stringify([selected.id, record])}
          ref={body}
        >
          {record ? (
            <TurnRecord view={view} id={record} back={() => selectTurn(selected)} reading={reading} />
          ) : (
            <TurnArticle
              {...view}
              turn={selected}
              cited={saved.current?.message}
              jump={selectTurn}
              neighbours={filtered ? [] : visible}
              query={filter.query}
              inspect={openRecord}
              revisit={revisit}
            />
          )}
        </article>
      ) : (
        !busy &&
        !error &&
        page && (
          <div className="records-empty" role="status">
            <Icon name={filtered ? "search" : "history"} size={25} />
            {filtered ? <>
              没有找到符合条件的讨论或研究成果。
              <button type="button" className="text-button" onClick={() => {
                setDates(false);
                search(blank);
                searchField.current?.focus();
              }}>查看全部记录</button>
            </> : "还没有研究记录。"}
          </div>
        )
      )}
    </section>
  );
}
