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
  literatureAuthors as authorsText,
  webReadingLabel,
} from "../../shared/literature";
import {
  LiteratureLocations,
  readingUrl,
} from "../../shared/LiteratureLocations";
import "./LiteratureShelf.css";

type ShelfItem = Omit<LiteratureMaterial, "year"> & {
  year?: string | number | null;
};
function literatureReference(item: ShelfItem): ResearchObjectReference {
  return item.source_ref
    ? { kind: "literature", source_ref: item.source_ref }
    : { kind: "literature", work_id: item.work_id, release: item.release };
}
type OpenSource = (source: { document_id: string; release: string }) => void;
type CatalogueItem = {
  work_id: string;
  metadata: {
    title?: string;
    authors?: unknown[];
    year?: string | number;
    doi?: string;
  };
  document_id: string | null;
  readable: boolean;
};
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
        setPageSize(Math.max(1, Math.floor(entry.contentRect.height / 83)));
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
  const row = (item: ShelfItem, inCatalogue = false) => {
    const saved = materials.find(
      (value) =>
        value.work_id === item.work_id ||
        (inCatalogue &&
          value.readings?.some(
            (r) =>
              r.library_work_id === item.work_id && r.release === item.release,
          )),
    );
    const title = item.title || item.work_id;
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
          <small>
            {authorsText(item.authors) || "作者未提供"}
            {item.year ? `，${item.year}` : ""}
            {item.readings && item.readings.length > 1
              ? `，${item.readings.length} 处阅读位置`
              : item.origin === "web"
                ? `，${webReadingLabel(item.reading_scope)}`
                : item.origin === "upload"
                  ? "，上传文献"
                  : !item.readable && "，仅书目"}
          </small>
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
          {item.origin !== "web" &&
            item.readable &&
            item.document_id &&
            item.release &&
            openSource && (
              <button
                type="button"
                title="阅读全文"
                aria-label={`阅读 ${title}`}
                onClick={() => {
                  setBrowse(false);
                  openSource({
                    document_id: item.document_id!,
                    release: item.release!,
                  });
                }}
              >
                <Icon name="book" size={16} />
              </button>
            )}
          <button
            type="button"
            disabled={!!busy}
            title={saved ? "移出材料架" : "收藏文献"}
            aria-label={`${saved ? "移除" : "收藏"} ${title}`}
            onClick={() => void change(saved ?? item, !!saved)}
          >
            <Icon name={saved ? "close" : "plus"} size={16} />
          </button>
        </div>
        {inCatalogue && saved && (
          <span className="literature-saved">已收藏</span>
        )}
      </li>
    );
  };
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
              placeholder="搜索标题、作者或书目信息"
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
            {catalogue?.items.map((item) =>
              row(
                {
                  work_id: item.work_id,
                  origin: "library",
                  release: catalogue.release,
                  document_id: item.document_id,
                  title: item.metadata.title || item.work_id,
                  authors: item.metadata.authors ?? [],
                  year: item.metadata.year ?? null,
                  doi: item.metadata.doi ?? null,
                  file_sha256: null,
                  readable: item.readable,
                },
                true,
              ),
            )}
          </ul>
          {catalogue?.total === 0 && (
            <p className="bag-empty">没有匹配的文献</p>
          )}
        </Modal>
      )}
      {details && (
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
            {details.readings?.length ? (
              <LiteratureLocations
                readings={details.readings}
                researchId={study.server.id}
                openSource={
                  openSource &&
                  ((source) => {
                    setDetails(undefined);
                    setBrowse(false);
                    openSource(source);
                  })
                }
              />
            ) : (
              <>
                <p>
                  {details.origin === "web"
                    ? webReadingLabel(details.reading_scope)
                    : details.readable
                      ? "此文献有可读全文"
                      : "此文献当前仅有书目信息，未提供可读全文"}
                </p>
                {details.origin === "web" &&
                  /^https?:\/\//i.test(details.url ?? "") && (
                    <a href={details.url!} target="_blank" rel="noreferrer">
                      打开网页
                    </a>
                  )}
                {details.origin !== "web" &&
                  details.readable &&
                  details.document_id &&
                  details.release &&
                  openSource && (
                    <button
                      type="button"
                      onClick={() => {
                        setDetails(undefined);
                        setBrowse(false);
                        openSource({
                          document_id: details.document_id!,
                          release: details.release!,
                        });
                      }}
                    >
                      阅读全文
                    </button>
                  )}
              </>
            )}
          </div>
        </Modal>
      )}
    </>
  );
}
