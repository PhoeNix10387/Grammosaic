import { literatureAuthors, sourceLocation } from "../../shared/literature";
import { ResearchElement } from "../../shared/ResearchElement";
import type { Study } from "../../shared/study";
import type { EvidenceNavigation } from "../sources/evidenceNavigation";
import { LocatedEvidence } from "../sources/LocatedEvidence";
import { SaveLiterature } from "../sources/SaveLiterature";
import type { Source } from "./taskState";
import "./assistant-sources.css";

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
      source.chapter?.id ?? source.chapter?.title,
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
        const pages = new Map<string, Source[]>();
        const destinations = new Set<string>();
        for (const entry of entries) {
          // The measurement and library readers can land at the same unit.
          // Keep all receipts for saving, and distinct selections for navigation.
          if (entry.identity && !entry.result_ref.includes("#")) {
            const address = JSON.stringify([entry.identity, entry.page]);
            if (destinations.has(address)) continue;
            destinations.add(address);
          }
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
                reference={{
                  kind: "literature",
                  work_id: source.work_id,
                  release: source.release,
                  ...(source.chapter && source.identity && { document_id: source.document_id, identity: source.identity }),
                }}
                label={String(source.chapter?.title || source.title || "原文")}
                detail={[literatureAuthors(Array.isArray(byline) ? byline : [byline]), source.year]
                  .filter(Boolean)
                  .join("，")}
                onOpen={openSource && (() => openSource({
                  document_id: source.document_id,
                  release: source.release,
                  ...(source.chapter && source.identity && { identity: source.identity }),
                }))}
              />
              <SaveLiterature
                study={study} material={source}
                readings={source.chapter ? entries.map(entry => entry.result_ref) : undefined}
              />
            </div>
            <ul className="assistant-source-pages" aria-label="引用页">
              {[...pages].flatMap(([page, citations]) =>
                citations.map((citation, index) => (
                  <li key={citation.result_ref}>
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
