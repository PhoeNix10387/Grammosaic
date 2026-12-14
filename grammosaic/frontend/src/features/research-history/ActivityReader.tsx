import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { workspaceApi } from "../../shared/api/workspace";
import { Icon } from "../../shared/Icon";
import { MarkdownReading } from "../../shared/MarkdownReading";
import { progressFor, useGroupProgress } from "../analysis/groupProgress";
import { FindingOriginals, MessageExcerpt, OriginalContent } from "./HistoryOriginal";
import { ResearchRecordDetail } from "./ResearchRecordDetail";
import type { HistoryViewProps } from "./ResearchHistoryView";
import { activityWork, workKey } from "./activityWork";
import { destinations } from "./turnReading";
import { capturePosition, restorePosition } from "./readingPosition";
import {
  isDiscussion,
  readableDate,
  relationLabels,
  sourceKey,
  type HistoryReading,
  type HistorySource,
  type SourceRef,
} from "./researchHistoryProjection";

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
    : (sourceLabels[source.ref.kind] ?? "研究内容");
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

// Activity membership comes from the catalog. Only its source list is paginated here.
// Reading an individual finding does not require loading discussions or another graph.
export function ActivityReader({
  reader,
  research,
  version,
  catalog,
  selection,
  onSelect,
  onDiscuss,
  onOpen,
  onOpenFinding,
  onOpenSource,
}: HistoryViewProps) {
  const id = selection?.activity_id;
  const selected = selection?.source ?? undefined;
  const activities = catalog?.activities ?? [];
  const activity = activities.find((a) => a.id === id);
  const resume = useRef(reader?.place);
  const [page, setPage] = useState<HistoryReading>();
  const [error, setError] = useState("");
  const [busy, loading] = useState(false);
  const [retry, reload] = useState(0);
  const requested = useRef<AbortController | null>(null);
  const count = useRef(resume.current?.count ?? 0);
  const list = useRef<HTMLElement>(null);
  const original = useRef<HTMLElement>(null);
  const base = useRef(selected?.id);
  const sources = page?.sources ?? [];
  const change = activity?.reviewed_change;
  const progress = progressFor(useGroupProgress(), selected ? [selected] : sources.map((s) => s.ref));
  const work = useMemo(() => activityWork(catalog), [catalog]);

  async function load(offset?: number) {
    if (!id) return;
    requested.current?.abort();
    const request = new AbortController();
    requested.current = request;
    loading(true);
    setError("");
    try {
      const next = await workspaceApi.history(
        research,
        {
          activity_id: id,
          limit: offset == null ? Math.min(1000, Math.max(50, count.current)) : 50,
          ...(offset == null ? {} : { offset }),
        },
        request.signal,
      );
      if (request.signal.aborted) return;
      const rows =
        offset == null
          ? next.sources
          : [...new Map([...sources, ...next.sources].map((s) => [sourceKey(s.ref), s])).values()];
      count.current = rows.length;
      setPage({ ...next, sources: rows });
    } catch (e) {
      if (!request.signal.aborted) setError((e as Error).message);
    } finally {
      if (!request.signal.aborted) loading(false);
    }
  }
  useEffect(() => {
    void load();
    return () => requested.current?.abort();
  }, [research, id, version, retry]);
  useLayoutEffect(() => {
    if (!reader) return;
    reader.capture = () => ({
      count: count.current,
      list: list.current?.scrollTop ?? 0,
      original: original.current ? capturePosition(original.current) : undefined,
    });
    return () => {
      reader.capture = undefined;
    };
  });
  useLayoutEffect(() => {
    if (!resume.current || (id && !page)) return;
    if (list.current) list.current.scrollTop = resume.current.list;
    const position = resume.current.original;
    resume.current = undefined;
    if (original.current && position) return restorePosition(original.current, position);
  }, [!!page, id]);

  const choose = (source?: SourceRef) => {
    base.current = source?.id;
    onSelect({ activity_id: id, source });
    requestAnimationFrame(() => {
      if (source && original.current) {
        original.current.scrollTop = 0;
        original.current.focus({ preventScroll: true });
      } else list.current?.focus({ preventScroll: true });
    });
  };
  const selectActivity = (activity_id: string) => onSelect({ activity_id });
  const judgmentSources = sources.filter(
    (s) =>
      s.ref.kind === "record" &&
      !["superseded", "retired"].includes(s.status ?? "") &&
      !s.ref.id.startsWith("operation:") &&
      (["finding", "expert_guidance", "reason"].includes(String(s.details?.record_type)) ||
        s.details?.has_concern === true),
  );
  const discussion = sources.filter(isDiscussion);
  const entries = id
    ? [...(work.methodsByActivity.get(id) ?? []), ...(work.workByActivity.get(id) ?? [])]
    : [];
  const products = new Map(entries.map((n) => [n.target ? workKey(n.target) : n.id, n]));
  const extras: HistorySource[] = [];
  for (const s of sources) {
    if (!objects.has(s.ref.kind) || (s.ref.kind === "plan" && s.details?.plan_type === "numerical"))
      continue;
    const found = destinations(s, catalog);
    if (!found.length) extras.push(s);
    for (const { node } of found)
      if (node.target) {
        const key = workKey(node.target);
        if (!products.has(key)) products.set(key, node);
      }
  }
  const summary = selected && sources.find((s) => sourceKey(s.ref) === sourceKey(selected));
  const discuss = (source?: SourceRef) =>
    onDiscuss?.({ kind: "activity", activity_id: id ?? null, source: source ?? null });
  const parent = activities.find((a) => a.id === activity?.parent_id);
  const children = activities.filter((a) => a.parent_id === id);
  return (
    <div className="activity-reading">
      {id && (
        <section ref={list} className="activity-members" aria-label="活动内容" tabIndex={-1}>
          {parent && (
            <button onClick={() => selectActivity(parent.id)}>
              <Icon name="arrow-left" size={15} />
              {parent.title}
            </button>
          )}
          <header>
            <h3>{activity?.title}</h3>
            {onDiscuss && (
              <button onClick={() => discuss()} title="围绕这项活动讨论" aria-label="围绕这项活动讨论">
                <Icon name="chat" size={17} />
              </button>
            )}
          </header>
          {progress && <small>当前进展　{progress.label}</small>}
          {activity?.question && activity.question !== activity.title && (
            <MarkdownReading text={activity.question} />
          )}
          {change && (
            <section className="activity-correction" aria-label="修订后的解释">
              <h4>{change.title}</h4>
              <p>
                <strong>{change.needs_review ? "待复核判断" : "现判断"}</strong>　{change.current}
              </p>
              {change.reason && <p>{change.reason}</p>}
              <details>
                <summary>查看原判断</summary>
                <p>{change.previous}</p>
              </details>
              {change.record_id && (
                <button onClick={() => choose({ kind: "record", id: change.record_id! })}>
                  查看修订依据
                </button>
              )}
            </section>
          )}
          {activity?.relations?.map((r) => (
            <button
              key={r.record_id + r.target_id}
              onClick={() => choose({ kind: "record", id: r.record_id })}
            >
              {relationLabels[r.kind]}　{activities.find((a) => a.id === r.target_id)?.title ?? "查看依据"}
            </button>
          ))}
          {!!judgmentSources.length && (
            <section aria-label="判断与推进理由">
              <h4>判断与推进理由</h4>
              {judgmentSources.map((s) => (
                <button
                  key={sourceKey(s.ref)}
                  onClick={() => choose(s.ref)}
                  aria-current={(s.ref.id === base.current && selected?.kind === "record") || undefined}
                >
                  <strong>{sourceTitle(s)}</strong>
                  {s.status === "needs_review" && "　待复核"}
                  {s.excerpt && s.excerpt !== s.title && <span>{s.excerpt}</span>}
                </button>
              ))}
            </section>
          )}
          {(products.size > 0 || extras.length > 0) && (
            <section aria-label="实际成果">
              <h4>分析与成果</h4>
              {Array.from(products.values(), (n) =>
                n.target ? (
                  <button key={n.id} onClick={() => onOpen(n)}>
                    {n.title} <Icon name="arrow-right" size={14} />
                  </button>
                ) : (
                  <p key={n.id}>
                    {n.title}　{n.status}
                  </p>
                ),
              )}
              {extras.map((s) => (
                <button key={sourceKey(s.ref)} onClick={() => choose(s.ref)}>
                  {sourceTitle(s)}
                </button>
              ))}
            </section>
          )}
          {!!children.length && (
            <section>
              <h4>子活动</h4>
              {children.map((a) => (
                <button key={a.id} onClick={() => selectActivity(a.id)}>
                  {a.title} <Icon name="arrow-right" size={14} />
                </button>
              ))}
            </section>
          )}
          {!!discussion.length && (
            <section>
              <h4>有关讨论</h4>
              {discussion.map((s) => (
                <SourceRow
                  key={sourceKey(s.ref)}
                  source={s}
                  selected={selected}
                  onSelect={() => choose(s.ref)}
                />
              ))}
            </section>
          )}
          {page?.next_offset != null && (
            <button disabled={busy} onClick={() => void load(page.next_offset!)}>
              继续读取较晚内容
            </button>
          )}
          {busy && <p role="status">正在读取活动内容…</p>}
          {error && (
            <p role="alert">
              {error}
              <button onClick={() => reload((n) => n + 1)}>重试</button>
            </p>
          )}
          {!busy && page?.total === 0 && !products.size && <p>这项活动还没有直接关联的讨论。</p>}
        </section>
      )}
      {selected && (
        <section className="activity-original" ref={original} aria-label="原内容阅读" tabIndex={-1}>
          <header>
            <h3>{summary ? sourceTitle(summary) : (sourceLabels[selected.kind] ?? "原内容")}</h3>
            {onDiscuss && (
              <button
                onClick={() => discuss(selected)}
                aria-label="从这条原内容继续讨论"
                title="从这条原内容继续讨论"
              >
                <Icon name="reply" size={16} />
              </button>
            )}
            {id && (
              <button aria-label="关闭原内容" title="关闭原内容" onClick={() => choose()}>
                <Icon name="close" size={16} />
              </button>
            )}
          </header>
          {selected.kind === "record" ? (
            <ResearchRecordDetail
              key={base.current}
              research={research}
              id={base.current ?? selected.id}
              revision={version}
              onReadingChange={(next) => {
                if (selected.id !== next)
                  onSelect({ activity_id: id, source: { kind: "record", id: next } });
              }}
              renderOriginals={
                onOpenFinding
                  ? (entry) => <FindingOriginals entry={entry} work={catalog?.items} open={onOpenFinding} />
                  : undefined
              }
            />
          ) : (
            <OriginalContent
              research={research}
              source={selected}
              version={version}
              onOpenSource={onOpenSource}
            />
          )}
        </section>
      )}
    </div>
  );
}
function SourceRow({
  source,
  selected,
  onSelect,
}: {
  source: HistorySource;
  selected?: SourceRef;
  onSelect: (source: HistorySource) => void;
}) {
  const title = sourceTitle(source);
  const type = sourceLabels[source.ref.kind] ?? "研究内容";
  const excerpt = source.excerpt?.trim();
  const generic =
    title === type ||
    (source.ref.kind === "message" && ["用户消息", "助手交付", "助手回复"].includes(title));
  // Keep literal user text. Assistant excerpts are inside a button, so flatten links and images.
  const summary =
    excerpt && source.ref.kind === "message" && source.details?.event_kind !== "message" ? (
      <MessageExcerpt text={excerpt} />
    ) : (
      excerpt
    );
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
      </span>
      {attention[source.status ?? ""] && (
        <span className="history-attention">{attention[source.status!]}</span>
      )}
    </button>
  );
}
