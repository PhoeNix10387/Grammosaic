import { useEffect, useRef, useState } from "react";
import type { Study } from "../../shared/study";
import { request } from "../../shared/api/client";
import {
  workspaceApi,
  type LiteratureMaterial,
  type ResearchObjectReference,
} from "../../shared/api/workspace";
import { Icon } from "../../shared/Icon";
import { Modal } from "../../shared/Modal";
import { writeResearchElementsDrag } from "../../shared/ResearchElement";
import {
  hasLibraryText,
  libraryAccess,
  libraryLinks,
  libraryReadingLabel,
  libraryTarget,
  type LibraryAccess,
  type LibraryTarget,
  literatureAuthors as authorsText,
  webReadingLabel,
} from "../../shared/literature";
import { chapterLabel, type Chapter } from "./PublicationReading";
import {
  LiteratureLocations,
  readingUrl,
} from "../../shared/LiteratureLocations";
import "./LiteratureShelf.css";

type ShelfItem = Omit<LiteratureMaterial, "year"> & LibraryAccess & {
  year?: string | number | null;
  matches?: ChapterMatch[];
};
function literatureReference(item: ShelfItem): ResearchObjectReference {
  return item.source_ref
    ? { kind: "literature", source_ref: item.source_ref }
    : { kind: "literature", work_id: item.work_id, release: item.release };
}
type OpenSource = (source: LibraryTarget) => void;
type ChapterMatch = {
  chapter: Chapter;
  chapter_id: string;
  unit_id: string;
  variable_id?: string;
  name?: string;
};
type CatalogueItem = LibraryAccess & {
  work_id: string;
  metadata: {
    title?: string;
    authors?: unknown[];
    year?: string | number;
    doi?: string;
  };
  document_id: string | null;
  readable: boolean;
  status?: string;
  canonical_work_id?: string;
  canonical_work?: CatalogueItem;
  matched_chapters?: ChapterMatch[];
};
function catalogueEdition(item: CatalogueItem, release: string): ShelfItem {
  return {
    ...libraryAccess(item),
    work_id: item.work_id,
    origin: "library",
    release,
    document_id: item.document_id,
    title: item.metadata.title || item.work_id,
    authors: item.metadata.authors ?? [],
    year: item.metadata.year,
    doi: item.metadata.doi,
    readable: item.readable,
    matches: item.matched_chapters,
  };
}

function libraryDetails(item: ShelfItem, research: string) {
  const primary = item.readings?.[0];
  const reading = item.readings?.find(hasLibraryText) ?? primary;
  const sameEdition = reading?.document_id === item.document_id && reading?.release === item.release;
  const edition = reading && !sameEdition
    ? { ...reading, readable: reading.scope !== "catalogue" }
    : { ...item, ...libraryAccess(item, primary) };
  return {
    ...libraryLinks(research, item.origin === "library" ? edition : {}, reading),
    conflict: item.doi_conflict || (
      !item.revisions?.some(rev => "doi" in rev.fields) &&
      item.readings?.some(r => r.received?.doi_conflict === true)
    ),
    scope: libraryReadingLabel(reading?.scope ?? item.reading_scope, reading?.location),
  };
}

function ChapterLinks({ item, open, research }: { item: ShelfItem; open?: OpenSource; research: string }) {
  if (!item.matches?.length) return null;
  const target = item.readable && libraryTarget(item);
  const link = ({ chapter, chapter_id, unit_id, variable_id, name }: ChapterMatch) => {
    const label = (
      <>
        <span>{chapterLabel({ ...chapter, id: chapter_id })}</span>
        {chapter.title}
        {variable_id && <span>{variable_id} {name}</span>}
      </>
    );
    return (
      <li key={unit_id + (variable_id ?? "")}>
        {target && open ? (
          <button type="button" onClick={() => open({ ...target, identity: unit_id })}
            draggable
            onDragStart={(event) => {
              event.stopPropagation();
              writeResearchElementsDrag(event.dataTransfer, research, [{
                kind: "literature", work_id: item.work_id, ...target, identity: unit_id,
              }]);
            }}>
            {label}
          </button>
        ) : label}
      </li>
    );
  };
  return (
    <div className="literature-chapters">
      <ul aria-label="匹配章节">{item.matches.slice(0, 3).map(link)}</ul>
      {item.matches.length > 3 && (
        <details>
          <summary>另有 {item.matches.length - 3} 个匹配章节</summary>
          <ul>{item.matches.slice(3).map(link)}</ul>
        </details>
      )}
    </div>
  );
}

export function LiteratureShelf({
  study,
  openSource,
}: {
  study: Study;
  openSource?: OpenSource;
}) {
  const [query, setQuery] = useState("");
  const [pageSize, setPageSize] = useState(5);
  const pane = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!pane.current || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.height > 0)
        setPageSize(Math.max(1, Math.floor(entry.contentRect.height / 100)));
    });
    observer.observe(pane.current);
    return () => observer.disconnect();
  }, []);
  const [page, setPage] = useState(0);
  const [browse, setBrowse] = useState(false);
  const [catalogueQuery, setCatalogueQuery] = useState("");
  const [cataloguePage, setCataloguePage] = useState(0);
  const [catalogue, setCatalogue] = useState<{
    release: string;
    total: number;
    items: CatalogueItem[];
  }>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string>();
  const [details, setDetails] = useState<ShelfItem>();
  const materials = study.server.literature ?? [];
  const visible = materials.filter((item) =>
    `${item.title ?? ""} ${authorsText(item.authors)} ${item.year ?? ""} ${item.doi ?? ""}`
      .toLocaleLowerCase()
      .includes(query.trim().toLocaleLowerCase()),
  );
  const pages = Math.max(1, Math.ceil(visible.length / pageSize));
  const currentPage = Math.min(page, pages - 1);
  const root = `/researches/${encodeURIComponent(study.server.id)}/literature`;
  useEffect(() => {
    if (!browse) return;
    const controller = new AbortController();
    setLoading(true);
    setError("");
    setCatalogue(undefined);
    void (async () => {
      try {
        const release = await request<{ release: string }>(`${root}/release`, {
          signal: controller.signal,
        });
        const params = new URLSearchParams({
          release: release.release,
          query: catalogueQuery,
          offset: String(cataloguePage * 20),
          limit: "20",
        });
        const result = await request<{
          release: string;
          total: number;
          items: CatalogueItem[];
        }>(`${root}/catalogue?${params}`, { signal: controller.signal });
        if (!controller.signal.aborted) setCatalogue(result);
      } catch (cause) {
        if (!controller.signal.aborted) setError((cause as Error).message);
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    })();
    return () => controller.abort();
  }, [browse, root, catalogueQuery, cataloguePage]);
  const change = async (
    work: { work_id: string; release?: string | null },
    remove: boolean,
  ) => {
    setBusy(work.work_id);
    setError("");
    try {
      await study.flush();
      if (remove)
        await workspaceApi.removeLiterature(study.server.id, work.work_id);
      else
        await workspaceApi.addLiterature(study.server.id, {
          work_id: work.work_id,
          release: work.release,
        });
      await study.refresh();
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(undefined);
    }
  };
  const open = openSource && ((source: LibraryTarget) => {
    setDetails(undefined);
    setBrowse(false);
    openSource(source);
  });
  const row = (item: ShelfItem, inCatalogue = false) => {
    // A chapter reading shares its containing volume's library_work_id.
    // Removing a volume must never remove a separately saved contribution.
    const saved = materials.find((value) => value.work_id === item.work_id);
    const title = item.title || item.work_id;
    const { summary, text, original, fileLabel, conflict, scope: libraryScope } =
      libraryDetails(item, study.server.id);
    const scope = item.readings?.[0]?.scope ?? item.reading_scope;
    const url = readingUrl(
      item.readings?.[0] ?? { origin: item.origin ?? "library", url: item.url },
    );
    return (
      <li
        key={item.work_id}
        className="literature-row"
        draggable
        onDragStart={(event) =>
          writeResearchElementsDrag(event.dataTransfer, study.server.id, [
            literatureReference(item),
          ])
        }
      >
        <button
          type="button"
          className="literature-label"
          title={title}
          onClick={() => setDetails(item)}
        >
          <span>{title}</span>
          <small className="literature-byline">
            {authorsText(item.authors) || "作者未提供"}
            {item.year ? `，${item.year}` : ""}
          </small>
          <small className="literature-status">
            {item.origin === "library"
              ? inCatalogue || !scope || (scope === "catalogue" && !text) ? summary : libraryScope
              : item.origin === "web" ? webReadingLabel(scope) : "上传文献"}
            {item.readings && item.readings.length > 1 && `，共 ${item.readings.length} 条记录`}
          </small>
          {conflict && <small className="literature-conflict">相同 DOI 登记在多项作品中，请核对原件</small>}
        </button>
        <div className="literature-actions">
          {url && (
            <a
              href={url}
              target="_blank"
              rel="noreferrer"
              aria-label={`阅读 ${title}`}
              title={item.origin === "upload" ? "打开原件" : "打开网页"}
            >
              <Icon name="book" size={16} />
            </a>
          )}
          {original && (
            <a
              href={original}
              target="_blank"
              rel="noreferrer"
              draggable={false}
              title={fileLabel}
              aria-label={`${fileLabel} ${title}`}
            >
              <Icon name="window" size={16} />
            </a>
          )}
          {text && open && (
              <button
                type="button"
                title={text.identity ? "回到原文位置" : "阅读转录"}
                aria-label={`阅读 ${title}`}
                onClick={() => open(text)}
              >
                <Icon name="book" size={16} />
              </button>
            )}
          <button
            type="button"
            disabled={!!busy}
            title={saved ? "取消收藏" : "收藏文献"}
            aria-label={`${saved ? "移除" : "收藏"} ${title}`}
            onClick={() => void change(saved ?? item, !!saved)}
          >
            <Icon name={saved ? "close" : "plus"} size={16} />
          </button>
        </div>
        {inCatalogue && saved && (
          <span className="literature-saved">已收藏</span>
        )}
        <ChapterLinks item={item} open={open} research={study.server.id} />
      </li>
    );
  };
  const detail = details && libraryDetails(details, study.server.id);
  const detailSaved = details && materials.some(item => item.work_id === details.work_id);
  return (
    <>
      <div className="bag-search-add">
        <input
          type="search"
          aria-label="查找本研究文献"
          placeholder="查找标题、作者或年份"
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setPage(0);
          }}
        />
        <button
          type="button"
          title="浏览文献目录"
          aria-label="浏览文献目录"
          onClick={() => setBrowse(true)}
        >
          <Icon name="plus" size={18} />
        </button>
      </div>
      <div className="literature-list-pane" ref={pane}>
        <ul className="literature-items">
          {visible
            .slice(currentPage * pageSize, (currentPage + 1) * pageSize)
            .map((item) => row(item))}
        </ul>
        {!visible.length && (
          <p className="bag-empty">
            {materials.length ? "没有匹配的文献" : "暂无收藏文献"}
          </p>
        )}
      </div>
      <nav className="bag-pagination" aria-label="文献分页">
        <button
          type="button"
          aria-label="文献上一页"
          disabled={!currentPage}
          onClick={() => setPage(currentPage - 1)}
        >
          <Icon name="chevron-left" size={16} />
        </button>
        <span>
          {currentPage + 1} / {pages} · {visible.length} 项
        </span>
        <button
          type="button"
          aria-label="文献下一页"
          disabled={currentPage + 1 >= pages}
          onClick={() => setPage(currentPage + 1)}
        >
          <Icon name="chevron-right" size={16} />
        </button>
      </nav>
      {!browse && error && (
        <p role="alert" className="bag-error">
          {error}
        </p>
      )}
      {browse && (
        <Modal
          title="文献目录"
          layout="reading"
          className="literature-catalogue"
          close={() => setBrowse(false)}
          footer={
            <nav className="bag-pagination" aria-label="文献目录分页">
              <button
                type="button"
                disabled={loading || !cataloguePage}
                onClick={() => setCataloguePage(cataloguePage - 1)}
              >
                上一页
              </button>
              <span>
                {catalogue
                  ? `${cataloguePage + 1} / ${Math.max(1, Math.ceil(catalogue.total / 20))} · ${catalogue.total} 项`
                  : ""}
              </span>
              <button
                type="button"
                disabled={
                  loading ||
                  !catalogue ||
                  (cataloguePage + 1) * 20 >= catalogue.total
                }
                onClick={() => setCataloguePage(cataloguePage + 1)}
              >
                下一页
              </button>
            </nav>
          }
        >
          <div className="literature-catalogue-search">
            <input
              type="search"
              aria-label="搜索文献目录"
              placeholder="搜索标题、作者、章节或测量编号"
              value={catalogueQuery}
              onChange={(event) => {
                setCatalogueQuery(event.target.value);
                setCataloguePage(0);
              }}
            />
          </div>
          {loading && <p role="status">正在读取文献目录…</p>}
          {error && (
            <p role="alert" className="bag-error">
              {error}
            </p>
          )}
          <ul className="literature-items">
            {catalogue?.items.map((item) => {
              if (item.status !== "suppressed")
                return row(catalogueEdition(item, catalogue.release), true);
              const current = item.canonical_work ??
                catalogue.items.find(work => work.work_id === item.canonical_work_id);
              return (
                <li key={item.work_id} className="literature-row literature-superseded">
                  <div className="literature-label">
                    <span>{item.metadata.title || item.work_id}</span>
                    <small>已被其他版本替代</small>
                  </div>
                  {current?.status === "active" && current.work_id === item.canonical_work_id && (
                    <button type="button" onClick={() => setDetails(catalogueEdition(current, catalogue.release))}>
                      查看现用版本
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
          {catalogue?.total === 0 && (
            <p className="bag-empty">没有匹配的文献</p>
          )}
        </Modal>
      )}
      {details && detail && (
        <Modal
          title="文献书目信息"
          discussionReference={literatureReference(details)}
          layout="reading"
          close={() => setDetails(undefined)}
        >
          <div className="literature-details">
            <h3>{details.title || details.work_id}</h3>
            <p>{authorsText(details.authors)}</p>
            {details.year && <p>{details.year}</p>}
            {details.doi && <p>DOI: {details.doi}</p>}
            {detail.conflict && !details.readings?.length && (
              <p className="literature-conflict">馆藏中另有作品登记了相同 DOI，请核对原件。</p>
            )}
            {details.readings?.length ? (
              <LiteratureLocations
                readings={details.readings}
                researchId={study.server.id}
                readable={details.readable}
                openSource={open}
              />
            ) : (
              <>
                <p>
                  {details.origin === "web"
                    ? webReadingLabel(details.reading_scope)
                    : detail.availability}
                </p>
                {details.origin === "web" &&
                  /^https?:\/\//i.test(details.url ?? "") && (
                    <a href={details.url!} target="_blank" rel="noreferrer">
                      打开网页
                    </a>
                  )}
                <ChapterLinks item={details} open={open} research={study.server.id} />
                <div className="literature-detail-actions">
                  {detail.original && (
                    <a href={detail.original} target="_blank" rel="noreferrer">{detail.fileLabel}</a>
                  )}
                  {detail.text && open && (
                    <button type="button" onClick={() => open(detail.text!)}>
                      阅读转录
                    </button>
                  )}
                  {browse && (
                    <button type="button" disabled={!!busy || detailSaved} onClick={() => void change(details, false)}>
                      {detailSaved ? "已收藏" : "收藏文献"}
                    </button>
                  )}
                </div>
                {error && <p role="alert" className="bag-error">{error}</p>}
              </>
            )}
          </div>
        </Modal>
      )}
    </>
  );
}
