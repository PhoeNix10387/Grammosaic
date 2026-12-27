import type { LiteratureMaterial } from "./api/workspace";
import { TraceButton } from "../features/evidence/EvidenceReader";
import {
  libraryLinks,
  libraryReadingLabel,
  type LibraryTarget,
  readingUrl,
  webReadingLabel,
} from "./literature";
import { writeResearchElementsDrag } from "./ResearchElement";
import "./LiteratureLocations.css";

type Reading = NonNullable<LiteratureMaterial["readings"]>[number];
type OpenSource = (source: LibraryTarget) => void;

export { readingUrl } from "./literature";

function position(entry: Reading) {
  const { location, locator } = entry;
  const label =
    entry.origin === "web"
      ? webReadingLabel(entry.scope)
      : entry.origin === "upload"
        ? "上传文献"
        : libraryReadingLabel(entry.scope, entry.location);
  const page = location?.page_start ?? location?.page;
  const pages = Array.isArray(location?.pages)
    ? location.pages.join("、")
    : page;
  const chapter = location?.chapter;
  const publication = location?.publication;
  return [
    label,
    chapter && typeof chapter === "object" && "title" in chapter
      ? String(chapter.title) : pages && `文件第 ${pages} 页`,
    publication && typeof publication === "object" && "variable_ids" in publication &&
      Array.isArray(publication.variable_ids) && publication.variable_ids.join("、"),
    locator?.page_label && `印刷页 ${locator.page_label}`,
    locator?.section &&
      (/^[0-9.]+$/.test(locator.section)
        ? `第 ${locator.section} 节`
        : locator.section),
    locator?.table &&
      (/^[0-9.]+$/.test(locator.table) ? `表 ${locator.table}` : locator.table),
    locator?.example && `例 ${locator.example}`,
  ]
    .filter(Boolean)
    .join("，");
}

/** The shelf, an attached citation and the history reader use the same frozen positions. */
export function LiteratureLocations({
  readings,
  openSource,
  researchId,
  readable,
}: {
  readings: Reading[];
  openSource?: OpenSource;
  researchId?: string;
  readable?: boolean;
}) {
  return (
    <ul className="literature-locations" aria-label="来源和阅读位置">
      {readings.map((entry, index) => {
        const url = readingUrl(entry);
        const { source_ref } = entry;
        const links = entry.origin === "library" ? libraryLinks(researchId, {
          ...entry,
          readable: index === 0 && readable != null ? readable : entry.scope !== "catalogue",
        }, entry) : undefined;
        const [id, pointer] = source_ref?.split("#", 2) ?? [];
        return (
          <li
            key={source_ref ?? entry.source_id}
            draggable={!!researchId && !!source_ref}
            onDragStart={(event) => {
              if (researchId && source_ref)
                writeResearchElementsDrag(event.dataTransfer, researchId, [
                  { kind: "literature", source_ref },
                ]);
            }}
          >
            <span>
              {position(entry)}
              {entry.document_id && links && <small>{links.availability}</small>}
              {links?.conflict && (
                <small>馆藏中另有作品登记了相同 DOI，请核对原件。</small>
              )}
            </span>
            {researchId &&
              entry.origin === "web" &&
              (entry.scope === "page_read" || entry.scope === "abstract_only") &&
              pointer?.startsWith("/data/value/passages/") && (
                <TraceButton
                  research={researchId}
                  target={{ kind: "passage", id, pointer }}
                  label="查看保存原文"
                />
              )}
            {url && (
              <a href={url} target="_blank" rel="noreferrer" draggable={false}>
                {entry.origin === "web"
                  ? "打开网页"
                  : url.endsWith("/download")
                    ? "下载原件"
                    : "打开原件"}
              </a>
            )}
            {links?.original && (
              <a href={links.original} target="_blank" rel="noreferrer" draggable={false}>
                {links.fileLabel}
              </a>
            )}
            {links?.text && openSource && (
                <button
                  type="button"
                  onClick={() => openSource(links.text!)}
                >
                  {links.text.identity ? "回到原文位置" : "阅读转录"}
                </button>
              )}
          </li>
        );
      })}
    </ul>
  );
}
