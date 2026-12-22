import { useContext, useState } from "react";
import { request } from "../../shared/api/client";
import type { components } from "../../shared/api/generated";
import type { LiteratureMaterial } from "../../shared/api/workspace";
import { literatureAuthors } from "../../shared/literature";
import { Icon } from "../../shared/Icon";
import { ModalAssistantContext } from "../../shared/ModalAssistant";
import { Modal } from "../../shared/Modal";
import { ReadFeedback } from "../../shared/ReadFeedback";
import { useObjectRead } from "../../shared/useObjectRead";
import { WebExcerpt } from "./WebExcerpt";

type Document = components["schemas"]["WebDocument"];
type Position = components["schemas"]["WebPosition"];
type Trace = components["schemas"]["EvidenceTrace"];

function ReadingPane({
  research,
  position,
}: {
  research: string;
  position: Position;
}) {
  const [id, pointer] = position.reference.split("#", 2);
  const read = useObjectRead(research + position.reference, (signal) =>
    request<Trace>(`/researches/${research}/evidence/trace`, {
      method: "POST",
      readOnly: true,
      signal,
      body: JSON.stringify({ kind: "passage", id, pointer }),
    }),
  );
  return (
    <article>
      <ReadFeedback label="保存原文" {...read} />
      {read.value &&
        (read.value.original?.web_excerpt ? (
          <WebExcerpt
            key={position.reference}
            research={research}
            target={{ kind: "passage", id, pointer }}
            original={read.value.original}
          />
        ) : (
          <p>这处原文未能定位。可以从左侧选择同一来源的其他段落。</p>
        ))}
    </article>
  );
}

function order(a: Position, b: Position) {
  return (a.line ?? 0) - (b.line ?? 0);
}

function location(p: Position) {
  return (
    [p.page && "第 " + p.page + " 页", p.line && "第 " + p.line + " 行"]
      .filter(Boolean)
      .join("　") ||
    p.section ||
    "保存原文"
  );
}

/** A link is a locator, not proof of quotation. Keep the two distinct. */
function replyPages(text: string) {
  const links = new Map<string, { title: string; pages: Set<number> }>();
  for (const match of text.matchAll(
    /\[([^\]]*)\]\((https?:\/\/[^\s]+?)\)(?=[^a-zA-Z0-9/]|$)/gu,
  )) {
    const [base, hash] = match[2].split("#");
    const entry = links.get(base) ?? {
      title: match[1].replace(/^\*+|\*+$/g, ""),
      pages: new Set<number>(),
    };
    if (hash && /^page=[1-9]\d*$/.test(hash))
      entry.pages.add(Number(hash.slice(5)));
    links.set(base, entry);
  }
  return links;
}

export function WebReadings({
  research,
  literature = [],
  task,
  text = "",
  citations = [],
  version,
}: {
  research: string;
  literature?: LiteratureMaterial[];
  task?: string;
  text?: string;
  citations?: string[];
  version?: string;
}) {
  const dock = useContext(ModalAssistantContext);
  const scope = task ? "?task_id=" + encodeURIComponent(task) : "";
  const path = `/researches/${research}/evidence/web-readings` + scope;
  const read = useObjectRead(
    path,
    (signal) => request<Document[]>(path, { signal }),
    version,
  );
  const [active, setActive] = useState<string>();
  const links = replyPages(text);
  const link = (doc: Document) => links.get(doc.url.split("#")[0]);
  const pageLink = (doc: Document, p: Position) =>
    p.page != null && link(doc)?.pages.has(p.page);
  const documents = (Array.isArray(read.value) ? read.value : []).filter(
    (doc) =>
      !task ||
      link(doc) ||
      doc.positions.some((p) => citations.includes(p.reference)),
  );
  const works = new Map(
    literature.flatMap((w) =>
      (w.readings ?? []).map((r) => [r.source_ref, w] as const),
    ),
  );
  const preferred = (p: Position) =>
    task ? citations.includes(p.reference) : works.has(p.reference);
  const first = (doc: Document) =>
    doc.positions.find(preferred) ??
    doc.positions.find((p) => pageLink(doc, p)) ??
    doc.positions.find((p) => p.hit) ??
    doc.positions[0];
  const selected = documents
    .flatMap((doc) => doc.positions)
    .find((p) => p.reference === active);
  if (!documents.length)
    return read.error ? (
      <button type="button" onClick={read.retry}>
        重新读取网页出处
      </button>
    ) : null;
  const direct = documents.flatMap((doc) => {
    const refs = doc.positions.filter(preferred);
    if (refs.length) return refs;
    const pages = new Map<number, Position>();
    for (const p of [...doc.positions].sort(order))
      if (p.page && pageLink(doc, p) && !pages.has(p.page))
        pages.set(p.page, p);
    return [...pages.values()];
  });
  return (
    <>
      {task && direct.length > 1 ? (
        <button type="button" className="reading-index-open"
          onClick={() => setActive(direct[0].reference)}>
          {direct.every(preferred) ? "引用原文" : "已查阅的原文"}（{direct.length} 处）
        </button>
      ) : task && direct.length > 0 ? (
        <div className="answer-passages">
          <span>{direct.every(preferred) ? "引用原文" : "已查阅的原文"}</span>
          {direct.map((p) => (
            <button
              type="button"
              key={p.reference}
              onClick={() => setActive(p.reference)}
            >
              {p.page ? "第 " + p.page + " 页" : p.section || location(p)}
            </button>
          ))}
        </div>
      ) : (
        <button
          className="reading-index-open"
          type="button"
          onClick={() => setActive(first(documents[0]).reference)}
        >
          <Icon name="book" size={16} />
          查阅原文<span className="graph-count">{documents.length}</span>
        </button>
      )}
      {selected && (
        <ModalAssistantContext.Provider value={task ? null : dock}>
          <Modal
            title="查阅原文"
            layout="reading"
            className="web-readings"
            close={() => setActive(undefined)}
          >
            <div className="web-library">
              <nav aria-label="已查阅的来源和位置">
                {documents.map((doc) => {
                  const work = works.get(first(doc).reference);
                  const cited = doc.positions.some(preferred);
                  const marked = doc.positions.filter((p) =>
                    cited ? preferred(p) : pageLink(doc, p),
                  );
                  const markedSet = new Set(marked);
                  const related = doc.positions.filter(
                    (p) => !markedSet.has(p),
                  );
                  const row = (p: Position) => (
                    <button
                      type="button"
                      key={p.reference}
                      aria-current={
                        active === p.reference ? "location" : undefined
                      }
                      onClick={() => setActive(p.reference)}
                    >
                      <strong>{location(p)}</strong>
                      {p.section && <small>{p.section}</small>}
                    </button>
                  );
                  return (
                    <section key={doc.positions[0].reference}>
                      <small>
                        {work
                          ? [
                              literatureAuthors(work.authors),
                              work.year,
                              work.venue,
                            ]
                              .filter(Boolean)
                              .join("　")
                          : new URL(doc.url).hostname}
                      </small>
                      <h3>
                        {work?.title ||
                          (doc.title === doc.url
                            ? link(doc)?.title || "保存的网页资料"
                            : doc.title)}
                      </h3>
                      {!!marked.length && (
                        <h4>
                          {!task
                            ? "文献架中的位置"
                            : marked.some(preferred)
                              ? "本轮引用"
                              : "答复链接指向的页面"}
                        </h4>
                      )}
                      {marked.sort(order).map(row)}
                      {!!related.length && (
                        <details
                          open={!marked.length || related.includes(selected)}
                        >
                          <summary>
                            {marked.length ? "其他查阅位置" : "已查阅的位置"}（
                            {related.length}）
                          </summary>
                          {related.sort(order).map(row)}
                        </details>
                      )}
                    </section>
                  );
                })}
              </nav>
              <ReadingPane
                key={selected.reference}
                research={research}
                position={selected}
              />
            </div>
          </Modal>
        </ModalAssistantContext.Provider>
      )}
    </>
  );
}
