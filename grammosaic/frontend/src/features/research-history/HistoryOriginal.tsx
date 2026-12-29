import { codeLocator, codePart } from "../evidence/codeLocator";
import { locatedSampleTitle } from "../samples/sampleReadings";
import { useContext, useState, useEffect } from "react";
import { ResearchMarkdown } from "../assistant/ResearchMarkdown";
import { ReplyReading } from "../assistant/ReplyReading";
import { workspaceApi } from "../../shared/api/workspace";
import { MarkdownReading } from "../../shared/MarkdownReading";
import type { MemoryEntry } from "../../shared/api/memory";
import { literatureAuthors, webReadingLabel } from "../../shared/literature";
import { LiteratureLocations } from "../../shared/LiteratureLocations";
import Markdown from "react-markdown";
import remarkCjkFriendly from "remark-cjk-friendly/parseOnly";
import {
  PendingReferenceReading,
  ReferenceReading,
  type ReferenceSnapshot,
} from "../assistant/ReferenceReading";
import {
  originalMessage,
  readableDate,
  record,
  sourceKey,
  type SourceRef,
} from "./researchHistoryProjection";
import type { FindingOriginal, HistoryViewProps as Props } from "./ResearchHistoryView";

// A sentence can end before the closing emphasis marker. Excerpts appear
// inside buttons, so they cannot themselves contain links or controls.
export function MessageExcerpt({ text }: { text: string }) {
  return (
    <Markdown
      remarkPlugins={[remarkCjkFriendly]}
      allowedElements={["strong", "em", "code", "br", "img"]}
      unwrapDisallowed
      components={{ img: ({ alt }) => <span>{alt}</span> }}
    >
      {text.replace(/^\*\*(?=[^*]+$)/, "")}
    </Markdown>
  );
}

function Attachments({
  references,
  research,
  version,
}: {
  references: unknown[];
  research: string;
  version: string;
}) {
  const [open, setOpen] = useState(false);
  const snapshots = references.filter((ref): ref is ReferenceSnapshot => {
    const data = record(ref);
    if (data.kind === "processing_draft") return !!record(data.request).draft;
    return !!data.kind && !!data.request && !!data.value;
  });
  if (!snapshots.length) return <p className="history-source-meta">附有 {references.length} 项研究对象</p>;
  return (
    <details className="turn-attachments" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>查看当时引用的研究对象（{snapshots.length}）</summary>
      {open &&
        snapshots.map((snapshot, i) => (
          <ReferenceReading
            key={i}
            research={research}
            measurementVersion={version}
            snapshot={snapshot}
            retained
          />
        ))}
    </details>
  );
}

export function FindingOriginals({
  entry,
  open,
  work,
}: {
  work?: Awaited<ReturnType<typeof workspaceApi.activityWork>>["items"];
  entry: MemoryEntry;
  open: (target: FindingOriginal) => void;
}) {
  if (entry.record_type !== "finding" || entry.closure_review) return null;
  const originals = new Map<string, FindingOriginal>();
  const targets = [...(entry.targets ?? []), ...(entry.evidence_objects ?? [])];
  const artifactRuns = new Set(
    targets.filter((target) => target.kind === "code" && target.artifact_name).map((target) => target.id),
  );
  for (const target of targets) {
    if (
      ["passage", "message", "record", "measurement", "observation", "inquiry", "input", "upload", "knowledge"].includes(
        target.kind,
      ) ||
      target.column ||
      target.pointer ||
      target.version
    ) {
      originals.set(JSON.stringify(target), { kind: "evidence", target });
      continue;
    }
    if (
      target.kind !== "code" &&
      target.kind !== "common_sample" &&
      target.kind !== "visualization"
    )
      continue;
    if (target.kind === "code" && !target.artifact_name && artifactRuns.has(target.id)) continue;
    if (
      target.kind === "code" &&
      target.artifact_name &&
      !target.row_indices?.length &&
      !target.selection_ids?.length &&
      targets.some(
        (other) =>
          other.id === target.id &&
          other.artifact_name === target.artifact_name &&
          (other.selection_ids?.length || other.row_indices?.length),
      )
    )
      continue;
    const original: FindingOriginal =
      target.kind === "code"
        ? {
            kind: target.kind,
            id: target.id,
            artifact_name: target.artifact_name ?? null,
            ...codeLocator(target),
          }
        : target.kind === "common_sample"
          ? { kind: target.kind, id: target.id, sample_reading: target.sample_reading }
          : { kind: target.kind, id: target.id };
    originals.set(JSON.stringify(original), original);
  }
  if (!originals.size) return null;
  const artifactLabel = (target: Extract<FindingOriginal, { kind: "code" }>) => {
    const saved = work?.find(
      (item) =>
        item.target.kind === "code" &&
        item.target.id === target.id &&
        item.target.artifact_name === target.artifact_name,
    );
    if (saved?.artifact_category === "figure") return "查看原图";
    if (saved?.artifact_category === "table") return "查看原表";
    return target.artifact_name ? "打开 " + target.artifact_name : "打开原代码运行";
  };
  const resultLabel = (target: FindingOriginal) => {
    if (target.kind === "evidence") return "查看原始依据";
    if (target.kind === "visualization") return "打开原探索视图";
    if (target.kind === "common_sample") return "查看" + locatedSampleTitle(target.id, target.sample_reading);
    if (target.member_focus) return "查看原图选区　" + codePart(target);
    if (target.selection_ids?.length) return `查看原图选区（${target.selection_ids.length} 项）`;
    if (target.row_indices?.length === 1) return "查看原表　" + codePart(target);
    if (target.row_indices?.length) return `查看原表选区（${target.row_indices.length} 行）`;
    return artifactLabel(target);
  };
  const counts = new Map<string, number>();
  for (const target of originals.values()) {
    const label = resultLabel(target);
    counts.set(label, (counts.get(label) ?? 0) + 1);
  }
  return (
    <section className="research-record-detail-references" aria-label="原成果">
      <h4>原成果</h4>
      {[...originals].map(([key, target], index) => {
        const label = resultLabel(target);
        return (
          <button key={key} type="button" onClick={() => open(target)}>
            {label}
            {(counts.get(label) ?? 0) > 1 ? `（${index + 1}）` : ""}
          </button>
        );
      })}
    </section>
  );
}

function HistoricalAnswer({ text, task, openTarget, lead }:{
  text: string; task: React.ComponentProps<typeof ResearchMarkdown>["task"];
  openTarget: React.ComponentProps<typeof ResearchMarkdown>["onOpenDelivery"];
  lead?: boolean;
}) {
  const [expanded,setExpanded] = useState(false);
  // A self-contained opening paragraph can precede the figure. Do not break
  // a table, an equation, a fenced program or an inline reference in two.
  const opening=text.split(/\n\s*\n/,1)[0];
  const fold=lead && opening.length>=24 && text.length>opening.length+80 &&
    !/^(?:#|>|[-*]\s|\d+\.|\||~~~|\x60\x60\x60|\$\$)/.test(opening.trim());
  return <>
    <ResearchMarkdown text={fold&&!expanded ? opening:text} task={task} verbatim onOpenDelivery={openTarget}/>
    {fold && <button type="button" className="turn-full-answer" aria-expanded={expanded}
      onClick={()=>setExpanded(!expanded)}>{expanded?"收起完整答复":"展开完整答复"}</button>}
  </>;
}

export function OriginalContent({
  research,
  source,
  version,
  onOpen,
  onOpenSource,
  inline,
  lead,
}: {
  inline?: boolean;
  lead?: boolean;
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
    workspaceApi.historySource(research, source.kind, source.id, controller.signal).then(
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
  const workspace = useContext(ReplyReading);
  // A retry may have reused the task id. Never resolve an old answer against
  // a later generation's links, even if it used the same display labels.
  const original = workspace?.research === research && message.assistant
    ? workspace.tasks.find(t => t.research_id === research && t.id === body.task_id && t.generation === body.generation)
    : undefined;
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
          原内容暂未读取：{error} <button onClick={() => setRetry((value) => value + 1)}>重试</button>
        </p>
      )}
      {error ? null : current === undefined ? (
        <p role="status" data-reader-pending="">正在读取原内容…</p>
      ) : (
        <>
          {!inline && source.kind === "message" && (
            <p className="history-source-meta">
              {message.assistant ? "助手原回复" : "研究者原话"}
              {typeof body.at === "string" && ` · ${readableDate(body.at)}`}
            </p>
          )}
          {source.kind === "literature" ? (
            <LiteratureOriginal research={research} body={body} onOpenSource={onOpenSource} />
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
          ) : inline && source.kind === "message" && !message.assistant ? (
            <p className="turn-literal">{text}</p>
          ) : source.kind === "message" && message.assistant && text ? (
            <HistoricalAnswer text={text} task={original ?? {research_id:research}} lead={lead}
              openTarget={workspace?.openTarget}/>
          ) : text ? (
            <MarkdownReading text={text} />
          ) : (
            <p>这项内容保存在原工作对象中。</p>
          )}
          {!!message.references.length &&
            (inline ? (
              <Attachments references={message.references} research={research} version={version} />
            ) : (
              <p className="history-source-meta">附有 {message.references.length} 项研究对象</p>
            ))}
          {onOpen && source.kind !== "message" && <button onClick={onOpen}>打开原成果</button>}
        </>
      )}
    </div>
  );
}

function LiteratureOriginal({
  research,
  body,
  onOpenSource,
}: {
  research: string;
  body: Record<string, unknown>;
  onOpenSource: Props["onOpenSource"];
}) {
  const authors = Array.isArray(body.authors) ? literatureAuthors(body.authors) : "";
  const year = typeof body.year === "number" || typeof body.year === "string" ? body.year : null;
  const saved = record(body.saved_reading);
  const passages = [
    saved.summary,
    saved.snippet,
    saved.text,
    ...(Array.isArray(saved.passages) ? saved.passages : []),
  ].filter((value): value is string => typeof value === "string" && !!value);
  const { document_id, release, url } = body;
  return (
    <>
      {(authors || year) && <p>{[authors, year].filter(Boolean).join("　")}</p>}
      {Array.isArray(body.readings) && body.readings.length > 0 ? (
        <LiteratureLocations researchId={research} readings={body.readings}
          readable={typeof body.readable === "boolean" ? body.readable : undefined}
          openSource={onOpenSource} />
      ) : body.origin === "web" ? (
        <>
          <p>{webReadingLabel(typeof body.reading_scope === "string" ? body.reading_scope : undefined)}</p>
          {typeof url === "string" && /^https?:\/\//i.test(url) && (
            <a href={url} target="_blank" rel="noreferrer">
              打开网页
            </a>
          )}
        </>
      ) : body.readable &&
        typeof document_id === "string" &&
        typeof release === "string" &&
        onOpenSource ? (
        <button type="button" onClick={() => onOpenSource({ document_id, release })}>
          阅读全文
        </button>
      ) : (
        <p>仅书目信息，未提供可读全文。</p>
      )}
      {!!passages.length && (
        <details>
          <summary>{body.reading_scope === "search_snippet" ? "查看保存的搜索摘录" : "查看保存的原文"}</summary>
          <MarkdownReading text={[...new Set(passages)].join("\n\n")} />
        </details>
      )}
    </>
  );
}
