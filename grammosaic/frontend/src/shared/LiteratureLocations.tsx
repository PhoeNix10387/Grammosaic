import type { LiteratureMaterial } from "./api/workspace";
import { TraceButton } from "../features/evidence/EvidenceReader";
import { readingUrl, webReadingLabel } from "./literature";
import { writeResearchElementsDrag } from "./ResearchElement";
import "./LiteratureLocations.css";

type Reading = NonNullable<LiteratureMaterial["readings"]>[number];
type OpenSource = (source: { document_id: string; release: string; identity?: string }) => void;

export { readingUrl } from "./literature";

function position(entry: Reading) {
  const { location, locator } = entry;
  const label =
    entry.origin === "web"
      ? webReadingLabel(entry.scope)
      : entry.origin === "upload"
        ? "上传文献"
        : entry.document_id
          ? "馆藏文献"
          : "仅书目信息，未提供可读全文";
  const page = location?.page_start ?? location?.page;
  const pages = Array.isArray(location?.pages)
    ? location.pages.join("、")
    : page;
  return [
    label,
    location?.chapter && typeof location.chapter === "object" && "title" in location.chapter
      ? String(location.chapter.title) : pages && `文件第 ${pages} 页`,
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
}: {
  readings: Reading[];
  openSource?: OpenSource;
  researchId?: string;
}) {
  return (
    <ul className="literature-locations" aria-label="来源和阅读位置">
      {readings.map((entry) => {
        const url = readingUrl(entry);
        const { document_id, release, source_ref } = entry;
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
            <span>{position(entry)}</span>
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
            {entry.origin === "library" &&
              openSource &&
              document_id &&
              release && (
                <button
                  type="button"
                  onClick={() => openSource({
                    document_id, release,
                    ...(typeof entry.location?.id === "string" && { identity: entry.location.id }),
                  })}
                >
                  阅读全文
                </button>
              )}
          </li>
        );
      })}
    </ul>
  );
}
