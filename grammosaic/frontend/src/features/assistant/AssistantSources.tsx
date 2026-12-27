import { literatureAuthors, sourceLocation } from "../../shared/literature";
import { ResearchElement, writeResearchElementsDrag } from "../../shared/ResearchElement";
import type { Study } from "../../shared/study";
import type { EvidenceNavigation } from "../sources/evidenceNavigation";
import { LocatedEvidence } from "../sources/LocatedEvidence";
import { SaveLiterature } from "../sources/SaveLiterature";
import type { Source } from "./taskState";
import "./assistant-sources.css";

/** Several tools can cite the same installed unit. Keep distinct selections
 * within a unit, and never merge two references with no known location. */
function citedLocations(entries: Source[]) {
  const seen = new Set<string>();
  return entries.filter((entry) => {
    if (!entry.identity) return true;
    const fragment = entry.result_ref.indexOf("#");
    const pointer = fragment < 0 ? "" : entry.result_ref.slice(fragment + 1);
    const key = JSON.stringify([
      entry.identity,
      entry.page,
      pointer === "/data/value" ? "" : pointer,
    ]);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

export function AssistantSources({
  study,
  task,
  sources,
  openSource,
  onNavigate,
}: {
  study: Study;
  task: string;
  sources: Source[];
  openSource?: (source: Pick<Source, "document_id" | "release" | "identity">) => void;
  onNavigate?: EvidenceNavigation;
}) {
  const documents = new Map<string, Map<string, Source>>();
  for (const source of sources) {
    const key = JSON.stringify([
      source.work_id,
      source.release,
      source.document_id,
      source.file_sha256,
      source.chapter && [source.chapter.id, source.chapter.id == null ? source.chapter.title : null],
    ]);
    const references = documents.get(key) ?? new Map<string, Source>();
    references.set(source.result_ref, source);
    documents.set(key, references);
  }
  if (!documents.size) return null;

  return (
    <section className="assistant-sources" aria-label="讨论文献">
      {[...documents].map(([key, references]) => {
        const entries = [...references.values()];
        const source = entries.find((entry) => entry.title) ?? entries[0];
        const byline = source.chapter ? source.chapter.authors : source.authors;
        const locations = citedLocations(entries);
        const title = String(source.chapter?.title || source.title || "原文");
        // Bind a chapter title only to an unambiguous location. Multiple
        // original addresses remain separate in the list below.
        const identity = source.chapter && locations.length === 1 ? locations[0].identity : null;
        const direct = !source.chapter || !!identity;
        const pages = new Map<string, Source[]>();
        for (const entry of locations) {
          const label = sourceLocation(entry);
          const page = pages.get(label) ?? [];
          page.push(entry);
          pages.set(label, page);
        }
        return (
          <div className="assistant-source" key={key}>
            <div className="assistant-source-work">
              <ResearchElement
                researchId={study.server.id}
                reference={direct ? {
                  kind: "literature",
                  work_id: source.work_id,
                  release: source.release,
                  ...(identity && { document_id: source.document_id, identity }),
                } : null}
                label={title}
                detail={[literatureAuthors(Array.isArray(byline) ? byline : [byline]), source.year]
                  .filter(Boolean)
                  .join("，")}
                onOpen={openSource && direct ? () => openSource({
                  document_id: source.document_id,
                  release: source.release,
                  ...(identity && { identity }),
                }) : undefined}
              />
              <SaveLiterature
                study={study} material={source}
                readings={source.chapter ? entries.map(entry => entry.result_ref) : undefined}
              />
            </div>
            <ul className="assistant-source-pages" aria-label={title + "的引用位置"}>
              {[...pages].flatMap(([page, citations]) =>
                citations.map((citation, index) => (
                  <li key={citation.result_ref}
                    draggable
                    onDragStart={(event) => writeResearchElementsDrag(
                      event.dataTransfer,
                      study.server.id,
                      [{ kind: "literature", source_ref: citation.result_ref }],
                    )}>
                    <LocatedEvidence
                      mode="object"
                      label={citations.length > 1
                        ? `${page}（引文 ${index + 1}）`
                        : page}
                      study={study}
                      research={study.server.id}
                      task={task}
                      reference={citation.result_ref}
                      onNavigate={onNavigate}
                    />
                  </li>
                )),
              )}
            </ul>
          </div>
        );
      })}
    </section>
  );
}
