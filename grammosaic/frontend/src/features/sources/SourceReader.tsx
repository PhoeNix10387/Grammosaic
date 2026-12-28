import { useEffect, useLayoutEffect, useRef, useState } from "react";
import * as pdfjs from "pdfjs-dist";
import pdfWorker from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { CiteSelection } from "../../shared/ResearchElement";
import { PageImageButton } from "./PageImageButton";
import { libraryFileUrl, literatureAuthors } from "../../shared/literature";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import {
  type Chapter,
  type Publication,
  type PublishedTable,
  chapterLabel,
  PublicationTable,
  RelatedMeasurements,
} from "./PublicationReading";
import { request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import type { ResearchContinuity } from "../../shared/api/continuity";
import type { Study } from "../../shared/study";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { ContinuityControls } from "../analysis/ContinuityControls";
import {
  applyReadingPosition,
  type ReadingPosition,
} from "./evidenceNavigation";
pdfjs.GlobalWorkerOptions.workerSrc = pdfWorker;
type SourceOut = components["schemas"]["SourceOut"];
type Unit = {
  id?: string;
  text?: string;
  source_text?: string;
  page?: number;
  pages?: number[];
  bbox?: number[];
  role?: string;
  kind?: string;
  navigation?: "work" | "chapter" | "heading" | "marginal";
  section?: string;
  anchor?: string;
  chapter?: Chapter;
  native_anchor?: string;
  table?: PublishedTable;
};
const navigationLabels = {
  work: "作品入口",
  chapter: "章节入口",
  heading: "标题",
  marginal: "版面信息",
};
export function SourceReader({
  study,
  onResume,
  embedded = false,
  onPassage,
  openMeasurement,
  returnLabel,
  onReturn,
}: {
  study: Study;
  onResume?: (position: ReadingPosition) => void;
  embedded?: boolean;
  onPassage?: (reference: ResearchObjectReference | null) => void;
  openMeasurement?: (id: string) => void;
  returnLabel?: string;
  onReturn?: () => void;
}) {
  const reader = study.context.reader!;
  // Keep the entry passage while expanding nearby text in this reading window.
  // This is a local reading position, not a new research/continuity record.
  const entry = useRef({
    document: JSON.stringify([
      study.server.id,
      reader.document_id,
      reader.release,
    ]),
    position: { ...reader },
  });
  const documentKey = JSON.stringify([
    study.server.id,
    reader.document_id,
    reader.release,
  ]);
  if (entry.current.document !== documentKey)
    entry.current = { document: documentKey, position: { ...reader } };
  const saved = study.context.continuity;
  const original =
    saved?.reading?.kind === "source" &&
    saved.reading.document_id === reader.document_id &&
    saved.reading.release === reader.release &&
    saved.reading.identity === reader.identity
      ? saved.reading
      : null;
  const [returnValue, setReturnValue] = useState<ResearchContinuity | null>(
    null,
  );
  const returning = returnValue !== null;
  const position = original ? { ...original, ...reader } : null;
  useEffect(
    () => setReturnValue(null),
    [study.server.id, reader.document_id, reader.release, reader.identity],
  );
  const [value, setValue] = useState<SourceOut>();
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [pending, setPending] = useState(true);
  const [directoryDocument, setDirectoryDocument] = useState<string | null>(
    null,
  );
  const [related, setRelated] = useState(false);
  useEffect(() => {
    setDirectoryDocument(null);
    setRelated(false);
  }, [documentKey, reader.identity, reader.offset]);
  const readingRequest = useRef(false);
  const requestIdentity = useRef("");
  const offset = reader.offset ?? 0;
  const scroll = useRef<HTMLDivElement>(null);
  const key = JSON.stringify([
    reader.document_id,
    reader.release,
    reader.identity ?? null,
    offset,
  ]);
  useEffect(() => {
    const controller = new AbortController();
    setValue(undefined);
    const identity = study.server.id + key;
    if (requestIdentity.current !== identity) setError("");
    requestIdentity.current = identity;
    setPending(true);
    readingRequest.current = true;
    const query = new URLSearchParams({
      release: reader.release,
      offset: String(offset),
    });
    if (reader.identity) query.set("identity", reader.identity);
    void request<SourceOut>(
      `/researches/${study.server.id}/sources/${encodeURIComponent(reader.document_id)}?${query}`,
      {
        signal: AbortSignal.any([
          controller.signal,
          AbortSignal.timeout(30000),
        ]),
      },
    )
      .then((v) => {
        if (!controller.signal.aborted) {
          setError("");
          setValue(v);
        }
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          readingRequest.current = false;
          setPending(false);
        }
      });
    return () => {
      controller.abort();
    };
  }, [key, study.server.id, attempt]);
  // Restore before the first visible frame, including a retry or a return
  // from the original document. Do not replay the offset while scrolling.
  useLayoutEffect(() => {
    if (!value || !scroll.current) return;
    const container = scroll.current;
    container.scrollTop = reader.scroll;
    if (!reader.scroll && reader.identity) {
      const focus = container.querySelector<HTMLElement>(".source-passage.focused");
      if (focus) {
        const shift = focus.getBoundingClientRect().top - container.getBoundingClientRect().top;
        if (shift > container.clientHeight / 3) container.scrollTop = Math.max(0, shift - 40);
      }
    }
  }, [value, reader.mode]);
  const patch = (p: Partial<typeof reader>) =>
    study.updateContext({ reader: { ...reader, ...p } });
  const content = value?.content as
    | {
        hit?: Unit;
        adjacent_blocks?: (Unit & { direction: "previous" | "next" })[];
        related_units?: Unit[];
        units?: Unit[];
        next_offset?: number | null;
        deferred_context_ids?: string[];
        deferred_neighbor_ids?: string[];
      }
    | undefined;
  const hit = content?.hit ?? (content?.units ? undefined : content as Unit | undefined);
  const neighbors = content?.adjacent_blocks ?? [];
  // The library knows which notes or tables it passed to find the next prose block.
  const previous = neighbors.filter(unit => unit.direction === "previous");
  const next = neighbors.filter(unit => unit.direction !== "previous");
  const units = content?.units ??
    (hit ? [...previous, hit, ...next, ...(content?.related_units ?? [])] : []);
  const source = value?.source as
    | {
        title?: string;
        authors?: unknown[];
        year?: string;
        source_format?: "pdf" | "html";
        work_id?: string;
        chapter?: Chapter;
        publication?: Publication;
      }
    | undefined;
  const html = source?.source_format === "html";
  const chapter = hit?.chapter ?? source?.chapter ?? units[0]?.chapter;
  const selected = reader.identity && hit?.id === reader.identity ? hit : undefined;
  const workId = source?.work_id;
  const activeId = reader.mode === "pdf" && !html &&
    (selected?.page || selected?.pages?.length) &&
    selected.page !== reader.page && !selected.pages?.includes(reader.page)
    ? undefined : selected?.id;
  const address = workId && activeId ? {
    kind: "literature" as const,
    work_id: workId,
    document_id: reader.document_id,
    release: reader.release,
    identity: activeId,
  } : null;
  useLayoutEffect(() => {
    onPassage?.(address ?? (workId && !reader.identity
      ? { kind: "literature", work_id: workId, release: reader.release }
      : null));
    return () => onPassage?.(null);
  }, [workId, activeId, reader.identity, reader.document_id, reader.release, onPassage]);
  const nativeAnchor = selected?.native_anchor ?? chapter?.anchor;
  const volume = html && !reader.identity && !!source?.title;
  const title = volume ? source.title : chapter?.title ?? source?.title;
  const byline = volume ? literatureAuthors(source.authors ?? []) : chapter ? chapterLabel(chapter) : "";
  const info = source?.publication;
  const openUnit = (identity: string, page?: number) =>
    patch({ identity, offset: 0, scroll: 0, mode: "text", ...(page && { page }) });
  const originalUrl = libraryFileUrl(study.server.id, {
    document_id: reader.document_id, release: reader.release,
  });
  const focus = selected ?? units[0];
  const focusPage = focus?.pages?.includes(reader.page)
    ? reader.page : focus?.page ?? focus?.pages?.[0];
  return (
    <section className="source-reader" aria-label="来源阅读器">
      <header className="reader-header">
        {original && position && (
          <ContinuityControls
            study={study}
            autoSave={returning}
            quiet={returning}
            value={
              returnValue ?? {
                version: "research-continuity-v1",
                ...saved,
                reading: position,
              }
            }
            label={
              returning ? "保存来源位置并返回原阅读" : "保存原来源阅读位置"
            }
            onSaved={() => {
              if (!returnValue) return;
              if (returnValue.return_to) {
                if (onResume) onResume(returnValue.return_to);
                else applyReadingPosition(study, returnValue.return_to);
              } else
                study.updateContext({
                  center: study.context.reader_return ?? "exploration",
                });
            }}
          />
        )}
        {!embedded && (
          <button
            type="button"
            disabled={returning}
            aria-busy={returning}
            onClick={() =>
              onReturn
                ? onReturn()
                : original && position
                  ? setReturnValue({
                      version: "research-continuity-v1",
                      ...saved,
                      reading: position,
                    })
                  : study.updateContext({
                      center: study.context.reader_return ?? "exploration",
                    })
            }
          >
            {returning
              ? "返回中…"
              : returnLabel
                ? `← 返回${returnLabel}`
                : `← 返回${
original && saved?.return_to?.kind === "reference" ? "原引用"
: original && saved?.return_to?.kind === "code" ? "原图表与数表"
: original && saved?.return_to?.kind === "visualization" ? "原分布图"
: study.context.reader_return === "analysis" ? "分析"
: study.context.reader_return === "candidates" ? "候选测量"
: study.context.reader_return === "overview" ? "研究图" : "图形"
                  }`}
          </button>
        )}
        <div>
          <strong title={title}>
            {title ?? "读取来源…"}
          </strong>
          <small>{[byline, source?.year].filter(Boolean).join("　")}</small>
        </div>
        {address && (
          <CiteSelection
            researchId={study.server.id} reference={address}
            selectionLabel={selected?.table?.caption || chapter?.title || source?.title}
          />
        )}
        <div className="reader-switch">
          {source && !html && (
            <PageImageButton
              research={study.server.id}
              source={{kind: "library", id: reader.document_id, release: reader.release}}
              page={reader.mode === "pdf" ? reader.page : focusPage ?? reader.page}
              label="原页图像与授权"
            />
          )}
          {info && info.measurements.length > 0 && openMeasurement && (
            <button
              type="button" aria-expanded={related}
              onClick={() => {
                setDirectoryDocument(null);
                setRelated(!related);
              }}
            >
              关联测量
            </button>
          )}
          <button
            aria-expanded={directoryDocument === documentKey}
            onClick={() => {
              setRelated(false);
              setDirectoryDocument(
                directoryDocument === documentKey ? null : documentKey,
              );
            }}
          >
            {html ? "章节目录" : "标题目录"}
          </button>
          {(["text", "pdf"] as const).map((mode) => (
            <button
              key={mode}
              className={reader.mode === mode ? "selected" : ""}
              aria-pressed={reader.mode === mode}
              onClick={() => patch({
                mode,
                ...(mode === "pdf" && !html && mode !== reader.mode && focusPage && { page: focusPage }),
              })}
            >
              {mode === "text" ? "正文" : html ? "HTML 原文" : "PDF 原文"}
            </button>
          ))}
        </div>
        {(reader.identity !== entry.current.position.identity ||
          (reader.offset ?? 0) !== (entry.current.position.offset ?? 0)) && (
          <button onClick={() => patch(entry.current.position)}>
            返回原定位段落
          </button>
        )}
      </header>
      {related && info && openMeasurement && (
        <RelatedMeasurements publication={info} open={openMeasurement} />
      )}
      {directoryDocument === documentKey && (
        <SourceDirectory
          key={documentKey}
          studyId={study.server.id}
          documentId={reader.document_id}
          release={reader.release}
          select={(item) => {
            patch({
              identity: html ? item.unit_id : null,
              offset: html ? 0 : item.offset,
              scroll: 0,
              mode: "text",
              page: item.page ?? reader.page,
            });
            setDirectoryDocument(null);
          }}
        />
      )}
      {error || pending ? (
        <ReadFeedback
          label="来源正文"
          error={error}
          pending={pending}
          retry={() => {
            if (readingRequest.current) return;
            readingRequest.current = true;
            setPending(true);
            setAttempt((n) => n + 1);
          }}
        />
      ) : reader.mode === "pdf" && html ? (
        <>
          <iframe
            className="reader-html"
            title={`${source?.title ?? "来源"} HTML 原文`}
            sandbox=""
            referrerPolicy="no-referrer"
            src={`${originalUrl}${nativeAnchor ? `#${encodeURIComponent(nativeAnchor)}` : ""}`}
          />
        </>
      ) : reader.mode === "pdf" ? (
        <PdfPage
          url={originalUrl}
          page={reader.page}
          zoom={reader.zoom}
          unit={hit}
          change={(page, zoom) => patch({ page, zoom })}
        />
      ) : (
        <div
          className="reader-text"
          ref={scroll}
          onScroll={(e) => {
            const y = e.currentTarget.scrollTop;
            if (Math.abs(reader.scroll - y) > 5) patch({ scroll: y });
          }}
        >
          {units.length === 0 && <p>该来源没有可展示的正文单元。</p>}
          {units.map((u, i) => {
            const page = u.page ?? u.pages?.[0];
            const endPage = u.pages?.at(-1);
            const previousPage = i
              ? (units[i - 1].page ?? units[i - 1].pages?.[0])
              : undefined;
            const role = u.role ?? u.kind;
            const unitChapter = u.chapter ?? source?.chapter;
            const relatedStart = u === content?.related_units?.[0];
            const chapterStart = unitChapter?.id !== units[i - 1]?.chapter?.id;
            return (
              <article
                key={u.id ?? i}
                data-source-unit={u.id}
                className={
                  u === hit ? "source-passage focused" : "source-passage"
                }
              >
                {(i === 0 || page !== previousPage || chapterStart || relatedStart) && (
                  <div className="source-page-marker">
                    <span>
                      {relatedStart && "关联材料，"}
                      {html
                        ? (!volume && i === 0 && unitChapter?.title === chapter?.title
                          ? source?.title ?? "章节"
                          : unitChapter?.title ?? "章节")
                        : `第 ${page ?? "—"}${endPage && endPage !== page ? "–" + endPage : ""} 页`}
                    </span>
                    {(page != null || (html && unitChapter?.anchor)) && (
                      <button onClick={() => patch({
                        mode: "pdf",
                        ...(page != null && { page }),
                        ...(html && u.id && unitChapter?.anchor !== chapter?.anchor &&
                          { identity: u.id, scroll: 0, offset: 0 }),
                      })}>
                        {html ? "查看原章" : "查看原页"}
                      </button>
                    )}
                  </div>
                )}
                {u.navigation && (
                  <small className="source-navigation">{navigationLabels[u.navigation]}，仅作定位</small>
                )}
                {u.table ? (
                  <PublicationTable value={u.table} />
                ) : role === "heading" ||
                u.kind === "doc_title" ||
                u.kind === "paragraph_title" ? (
                  <h2>{u.source_text ?? u.text}</h2>
                ) : (
                  <p>
                    {u.source_text ?? u.text ?? "该来源单元没有可展示的正文。"}
                  </p>
                )}
                {u.id && u.id !== selected?.id && (
                  <button type="button" className="passage-select" onClick={() => openUnit(u.id!, page)}>
                    定位此处
                  </button>
                )}
              </article>
            );
          })}
          {[
            ...(content?.deferred_neighbor_ids ?? []),
            ...(content?.deferred_context_ids ?? []),
          ].map((identity) => (
            <button
              key={identity}
              onClick={() => patch({ identity, scroll: 0, offset: 0 })}
            >
              {identity.startsWith("unit:")
                ? "展开关联表格／例子"
                : "展开邻近正文"}
            </button>
          ))}
          {content?.next_offset != null && (
            <button
              onClick={() => patch({ offset: content.next_offset!, scroll: 0 })}
            >
              下一段
            </button>
          )}
          {!reader.identity && offset > 0 && (
            <button
              onClick={() =>
                patch({ offset: Math.max(0, offset - 30), scroll: 0 })
              }
            >
              上一段
            </button>
          )}
          {reader.identity && (
            <button
              onClick={() => {
                patch({ identity: null, scroll: 0, offset: 0 });
              }}
            >
              浏览全文单元
            </button>
          )}
        </div>
      )}
    </section>
  );
}
type DirectoryEntry = {
  unit_id: string;
  title: string;
  offset: number;
  page?: number;
};
type DirectoryContent = {
  structure: "chapters" | "source_headings" | "unavailable";
  total: number;
  entries: DirectoryEntry[];
  next_offset: number | null;
};
function SourceDirectory({
  studyId,
  documentId,
  release,
  select,
}: {
  studyId: string;
  documentId: string;
  release: string;
  select: (item: DirectoryEntry) => void;
}) {
  const [offset, setOffset] = useState(0);
  const [attempt, setAttempt] = useState(0);
  const [value, setValue] = useState<DirectoryContent>();
  const [error, setError] = useState("");
  const [pending, setPending] = useState(true);
  const busy = useRef(false);
  useEffect(() => {
    const controller = new AbortController();
    setPending(true);
    setValue(undefined);
    setError("");
    busy.current = true;
    const query = new URLSearchParams({
      release,
      view: "overview",
      offset: String(offset),
    });
    void request<SourceOut>(
      `/researches/${studyId}/sources/${encodeURIComponent(documentId)}?${query}`,
      {
        signal: AbortSignal.any([
          controller.signal,
          AbortSignal.timeout(30000),
        ]),
      },
    )
      .then((result) => {
        if (!controller.signal.aborted)
          setValue(result.content as DirectoryContent);
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setError(reason.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          busy.current = false;
          setPending(false);
        }
      });
    return () => controller.abort();
  }, [studyId, documentId, release, offset, attempt]);
  return (
    <nav className="reader-directory" aria-label="阅读目录">
      {pending || error ? (
        <ReadFeedback
          label="阅读目录"
          pending={pending}
          error={error}
          retry={() => {
            if (busy.current) return;
            busy.current = true;
            setPending(true);
            setAttempt((n) => n + 1);
          }}
        />
      ) : (
        value && (
          <>
            <strong>
              {value.structure === "chapters" ? "章节目录" : "标题目录"}
            </strong>
            {value.structure === "source_headings" && (
              <p>根据来源中的标题整理，可能不完整。</p>
            )}
            {value.entries.length === 0 && (
              <p>该来源暂无可用目录，可继续浏览正文。</p>
            )}
            <ul>
              {value.entries.map((item) => (
                <li key={item.unit_id}>
                  <button onClick={() => select(item)}>{item.title}</button>
                </li>
              ))}
            </ul>
            <div className="reader-directory-pages">
              {offset > 0 && (
                <button onClick={() => setOffset(Math.max(0, offset - 30))}>
                  上一页目录
                </button>
              )}
              {value.next_offset != null && (
                <button onClick={() => setOffset(value.next_offset!)}>
                  下一页目录
                </button>
              )}
            </div>
          </>
        )
      )}
    </nav>
  );
}
function PdfPage({
  url,
  page,
  zoom,
  unit,
  change,
}: {
  url: string;
  page: number;
  zoom: number;
  unit?: Unit;
  change: (page: number, zoom: number) => void;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [pdf, setPdf] = useState<pdfjs.PDFDocumentProxy>();
  const [error, setError] = useState("");
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [rendered, setRendered] = useState(false);
  useEffect(() => {
    setPdf(undefined);
    setError("");
    let alive = true;
    const task = pdfjs.getDocument({ url, withCredentials: true });
    void task.promise
      .then((v) => {
        if (alive) setPdf(v);
      })
      .catch((e) => {
        if (alive) setError(e.message);
      });
    return () => {
      alive = false;
      void task.destroy();
    };
  }, [url]);
  useEffect(() => {
    if (!pdf) return;
    setRendered(false);
    let cancelled = false;
    let render: pdfjs.RenderTask | undefined;
    void pdf
      .getPage(Math.min(page, pdf.numPages))
      .then((p) => {
        if (cancelled || !canvas.current) return;
        const viewport = p.getViewport({ scale: zoom });
        setSize({ width: viewport.width, height: viewport.height });
        const c = canvas.current;
        const scale = window.devicePixelRatio || 1;
        c.width = viewport.width * scale;
        c.height = viewport.height * scale;
        c.style.width = viewport.width + "px";
        c.style.height = viewport.height + "px";
        render = p.render({
          canvas: c,
          viewport,
          transform: scale === 1 ? undefined : [scale, 0, 0, scale, 0, 0],
        });
        return render.promise.then(() => {
          if (!cancelled) setRendered(true);
        });
      })
      .catch((e) => {
        if (!cancelled) setError(e.message);
      });
    return () => {
      cancelled = true;
      render?.cancel();
    };
  }, [pdf, page, zoom]);
  return (
    <>
      <div className="pdf-toolbar">
        <button disabled={page <= 1} onClick={() => change(page - 1, zoom)}>
          上一页
        </button>
        <label>
          页{" "}
          <input
            aria-label="PDF 页码"
            type="number"
            min={1}
            max={pdf?.numPages}
            value={page}
            onChange={(e) =>
              change(
                Math.max(
                  1,
                  Math.min(pdf?.numPages ?? 1, Number(e.target.value)),
                ),
                zoom,
              )
            }
          />
        </label>
        <span>/ {pdf?.numPages ?? "—"}</span>
        <button
          disabled={!pdf || page >= pdf.numPages}
          onClick={() => change(page + 1, zoom)}
        >
          下一页
        </button>
        <button
          aria-label="缩小 PDF"
          disabled={zoom <= 0.25}
          onClick={() => change(page, Math.max(0.25, zoom - 0.25))}
        >
          −
        </button>
        <span>{Math.round(zoom * 100)}%</span>
        <button
          aria-label="放大 PDF"
          disabled={zoom >= 4}
          onClick={() => change(page, Math.min(4, zoom + 0.25))}
        >
          ＋
        </button>
        <small>
          {unit?.bbox && unit.page === page ? "块级定位" : "页级定位"}
        </small>
      </div>
      <div className="pdf-page">
        {error && <p role="alert">{error}</p>}
        {!pdf && !error && <p>读取 PDF…</p>}
        <div
          className="pdf-sheet"
          style={{ width: size.width || "auto", height: size.height || "auto" }}
        >
          <canvas
            aria-busy={!rendered}
            ref={canvas}
            aria-label={`PDF 第 ${page} 页`}
          />
          {unit?.bbox?.length === 4 &&
            unit.page === page &&
            unit.bbox.every((n) => n >= 0 && n <= 1) && (
              <div
                className="pdf-highlight"
                title="块级定位"
                style={{
                  left: `${unit.bbox[0] * 100}%`,
                  top: `${unit.bbox[1] * 100}%`,
                  width: `${(unit.bbox[2] - unit.bbox[0]) * 100}%`,
                  height: `${(unit.bbox[3] - unit.bbox[1]) * 100}%`,
                }}
              />
            )}
        </div>
      </div>
    </>
  );
}
