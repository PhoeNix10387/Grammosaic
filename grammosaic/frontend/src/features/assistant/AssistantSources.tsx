import { literatureAuthors } from "../../shared/literature";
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
  openSource?: (source: Pick<Source, "document_id" | "release">) => void;
  onNavigate?: EvidenceNavigation;
}) {
  const documents = new Map<string, Map<string, Source>>();
  for (const source of sources) {
    const key = JSON.stringify([
      source.work_id,
      source.release,
      source.document_id,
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
        const pages = new Map<number, Source[]>();
        for (const entry of entries) {
          const page = pages.get(entry.page) ?? [];
          page.push(entry);
          pages.set(entry.page, page);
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
                }}
                label={source.title || "原文"}
                detail={[literatureAuthors(source.authors ?? []), source.year]
                  .filter(Boolean)
                  .join("，")}
                onOpen={openSource && (() => openSource({
                  document_id: source.document_id,
                  release: source.release,
                }))}
              />
              <SaveLiterature study={study} material={source} />
            </div>
            <ul className="assistant-source-pages" aria-label="引用页">
              {[...pages].flatMap(([page, citations]) =>
                citations.map((citation, index) => (
                  <li key={citation.result_ref}>
                    <LocatedEvidence
                      mode="object"
                      label={citations.length > 1
                        ? `第 ${page} 页（引文 ${index + 1}）`
                        : `第 ${page} 页`}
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
