import { useContext, useEffect, useState } from "react";
import { SessionPaused } from "../../shared/session";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { filesApi, type PreparedPdf } from "../../shared/api/files";
import { PageImageButton } from "../sources/PageImageButton";

const PAGE_SIZE = 12;

function excerpt(text: string, query: string) {
  const normalize = (value: string) => value.trim().replace(/\s+/gu, " ").normalize("NFC");
  const body = normalize(text);
  const needle = normalize(query);
  const match = body.toLowerCase().indexOf(needle.toLowerCase());
  if (body.length <= 300 || match < 0) return body;
  const start = Math.max(0, match - 90);
  const end = Math.min(body.length, match + needle.length + 140);
  return `${start ? "…" : ""}${body.slice(start, end)}${end < body.length ? "…" : ""}`;
}

export function PdfReading({ research, file }: { research: string; file: string }) {
  const paused = useContext(SessionPaused);
  const [contents, setContents] = useState<PreparedPdf | null>(null);
  const [error, setError] = useState("");
  const [term, setTerm] = useState("");
  const [search, setSearch] = useState({ query: "", offset: 0 });
  const [pageResults, setResults] = useState<PreparedPdf | null>(null);
  const [searchError, setSearchError] = useState("");
  const [selected, setSelected] = useState("");

  useEffect(() => {
    if (paused) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const load = async () => {
      try {
        const value = await filesApi.prepared(research, file, { view: "contents" });
        if (!active) return;
        setContents(value);
        setError("");
        if (value.status === "queued" || value.metadata?.status === "pending") {
          timer = setTimeout(() => void load(), 2000);
        }
      } catch (cause) {
        if (active) setError((cause as Error).message);
      }
    };
    void load();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [research, file, paused]);

  useEffect(() => {
    if (!search.query) return;
    let active = true;
    filesApi.prepared(research, file, {
      view: "search", query: search.query, offset: String(search.offset), limit: String(PAGE_SIZE),
    }).then(
      (value) => { if (active) setResults(value); },
      (cause: Error) => { if (active) setSearchError(cause.message); },
    );
    return () => { active = false; };
  }, [research, file, search]);

  const read = useObjectRead(
    selected ? JSON.stringify([research, file, selected]) : null,
    () => filesApi.prepared(research, file, { view: "passage", passage_id: selected }),
    undefined,
    { reuseCompleted: true },
  );
  const passage = read.value?.passage;

  function runSearch(query: string, offset = 0) {
    setResults(null);
    setSearchError("");
    setSelected("");
    setSearch({ query, offset });
  }

  const metadata = contents?.metadata;
  const fields = metadata?.fields;
  const isCurrent = !!search.query && search.query === term.trim();
  const results = isCurrent ? pageResults : null;
  const total = results?.total ?? 0;
  const link = (page?: number) => filesApi.original(research, file, page);
  const partial = contents?.pages?.filter((page) => page.visual_gap) ?? [];
  return (
    <>
      <p><a href={link()} target="_blank" rel="noopener">打开 PDF 原文件</a></p>
      {error ? <p role="alert">{error}</p> : !contents || contents.status === "queued" ? (
        <p role="status">正在准备 PDF 文本…</p>
      ) : contents.status === "failed" ? (
        <p>PDF 文本处理失败，仍可下载原文件。</p>
      ) : contents.status === "no_text" ? (
        <p>此 PDF 未包含可检索的内嵌文本。</p>
      ) : null}
      {fields?.title && <p><strong>{fields.title}</strong></p>}
      {Boolean(fields?.authors?.length || fields?.year || fields?.doi) && (
        <p>{[fields?.authors?.join("、"), fields?.year, fields?.doi].filter(Boolean).join(" · ")}</p>
      )}
      {metadata?.status === "matched" && <small>书目信息已匹配</small>}
      {metadata?.status === "pending" && <small role="status">正在查找书目信息…</small>}
      {metadata?.status === "not_found" && <small>未找到匹配的书目记录</small>}
      {(metadata?.status === "unavailable" || metadata?.status === "failed") && (
        <small>暂无法匹配书目记录</small>
      )}
      {Boolean(contents?.missing_pages?.length) && contents?.status === "ready" && (
        <p>{contents.missing_pages?.length} / {contents.page_count} 页无可检索文本。</p>
      )}
      {partial.length > 0 && (
        <details>
          <summary>有 {partial.length} 页可能漏掉图表或文字</summary>
          <p>
            搜索只覆盖已提取的文字。打开原页核对
            {partial.map(({ page }) => (
              <span key={page}>　<a href={link(page)} target="_blank" rel="noopener">第 {page} 页</a></span>
            ))}
          </p>
        </details>
      )}
      {Boolean(contents?.bookmarks?.length) && (
        <details>
          <summary>PDF 书签</summary>
          <ul>
            {contents?.bookmarks?.map((bookmark, index) => (
              <li key={index} style={{ marginInlineStart: `${Math.min(bookmark.level - 1, 5)}em` }}>
                {bookmark.page ? (
                  <a href={link(bookmark.page)} target="_blank" rel="noopener">{bookmark.title}</a>
                ) : bookmark.title}
              </li>
            ))}
          </ul>
        </details>
      )}
      {contents?.status === "ready" && (
        <form onSubmit={(event) => { event.preventDefault(); runSearch(term.trim()); }}>
          <label>
            搜索 PDF 文本{" "}
            <input type="search" value={term} maxLength={500} onChange={(event) => {
              setTerm(event.target.value);
              if (search.query && !event.target.value.trim()) runSearch("");
            }} />
          </label>{" "}
          <button type="submit" disabled={!term.trim()}>搜索</button>
        </form>
      )}
      {isCurrent && searchError && <p role="alert">{searchError}</p>}
      {isCurrent && !results && !searchError && <p role="status">正在搜索…</p>}
      {results?.total === 0 && <p role="status">未找到匹配段落。</p>}
      {Boolean(results?.items?.length) && (
        <ul>
          {results?.items?.map((item) => {
            const expanded = selected === item.passage_id;
            return (
              <li key={item.passage_id}>
                <button type="button" aria-expanded={expanded}
                  onClick={() => setSelected(expanded ? "" : item.passage_id)}>
                  {expanded ? "收起" : "读取"}文件第 {item.page} 页段落
                  {item.page_label && item.page_label !== String(item.page) && `（页标 ${item.page_label}）`}
                </button>
                {expanded && passage ? (
                  <div>
                    <a href={link(passage.page)} target="_blank" rel="noopener">打开原文件第 {passage.page} 页</a>
                    <PageImageButton research={research} source={{kind: "upload", id: file}}
                      page={passage.page} label="核对本页图像" />
                    {passage.visual_gap && <p>本页有部分内容未转成文字。核对图表或例句时，请查看原页。</p>}
                    <pre className="file-text">{passage.text}</pre>
                  </div>
                ) : (
                  <>
                    <p className="file-text">{excerpt(item.text, search.query)}</p>
                    {expanded && <ReadFeedback label="段落" {...read} />}
                    {expanded && read.value && <p>段落暂不可读，可打开原文件核对。</p>}
                  </>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {total > PAGE_SIZE && (
        <nav aria-label="PDF 搜索结果分页">
          <button disabled={!search.offset} onClick={() => runSearch(search.query, search.offset - PAGE_SIZE)}>上一页</button>{" "}
          <span>{search.offset + 1}–{Math.min(search.offset + PAGE_SIZE, total)} / {total}</span>{" "}
          <button disabled={search.offset + PAGE_SIZE >= total} onClick={() => runSearch(search.query, search.offset + PAGE_SIZE)}>下一页</button>
        </nav>
      )}
    </>
  );
}
