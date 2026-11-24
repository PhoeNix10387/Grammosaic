import { formatNumberText } from "../../shared/formatNumberText";
import { ResearchMarkdown } from "./ResearchMarkdown";
import type {
  EvidenceNavigation,
  ReadingPosition,
} from "../sources/evidenceNavigation";
import type { Study } from "../../shared/study";
import { LocatedEvidence } from "../sources/LocatedEvidence";
import type { Source, Task } from "./taskState";

export function ResultInterpretations({
  study,
  task,
  sources,
  openCard,
  onNavigate,
}: {
  study: Study;
  onNavigate?: EvidenceNavigation;
  task: Task;
  sources: Source[];
  openCard: (id: string) => void;
}) {
  return task.result?.result_interpretations?.map((interpretation, index) => {
    const returnTo: ReadingPosition = {
      kind: "interpretation",
      task_id: task.id,
      pointer: `/result/result_interpretations/${index}`,
      scroll: 0,
    };
    return (
      <section
        className="prepared-note result-interpretation"
        key={`${task.id}:${index}`}
      >
        <h3>结果解释</h3>
        {!!interpretation.contrast_names.length && (
          <p>{interpretation.contrast_names.join(" · ")}</p>
        )}
        <LocatedEvidence
          mode="object"
          label="查看结果"
          study={study}
          research={study.server.id}
          task={task.id}
          reference={interpretation.result_ref}
          returnTo={returnTo}
          onNavigate={onNavigate}
        />
        {interpretation.claims.map((claim, claimIndex) => {
          const references = Array.from(new Set(claim.evidence_refs)).filter(
            (reference) =>
              reference.split("#")[0] !==
                interpretation.result_ref.split("#")[0] &&
              sources.some(
                (source) => source.result_ref === reference.split("#")[0],
              ),
          );
          const definitions = Array.from(
            new Set(
              (task.result?.measurements ?? [])
                .filter((measurement) =>
                  measurement.definition_differences.some((difference) =>
                    difference.evidence_refs.some((reference) =>
                      claim.evidence_refs.includes(reference),
                    ),
                  ),
                )
                .map((measurement) => measurement.measurement.id),
            ),
          );
          return (
            <div className="assistant-claim" key={claimIndex}>
              <ResearchMarkdown text={claim.text} />
              {claim.qualification && (
                <small>{formatNumberText(claim.qualification)}</small>
              )}
              {(references.length > 0 || definitions.length > 0) && (
                <div className="interpretation-citation">
                  {references.map((reference) => {
                    const source = sources.find(
                      (item) => item.result_ref === reference.split("#")[0],
                    );
                    return (
                      <LocatedEvidence
                        key={reference}
                        mode="object"
                        label={`查看文献 · ${source?.title ?? "原文"}`}
                        study={study}
                        research={study.server.id}
                        task={task.id}
                        reference={reference}
                        returnTo={{
                          ...returnTo,
                          pointer: `/result/result_interpretations/${index}/claims/${claimIndex}`,
                        }}
                        onNavigate={onNavigate}
                      />
                    );
                  })}
                  {definitions.map((id, definitionIndex) => (
                    <button key={id} onClick={() => openCard(id)}>
                      查看变量定义
                      {definitions.length > 1 ? ` ${definitionIndex + 1}` : ""}
                    </button>
                  ))}
                </div>
              )}
            </div>
          );
        })}
        {interpretation.caveats?.map((caveat, caveatIndex) => (
          <div className="interpretation-caveat" key={caveatIndex}>
            <ResearchMarkdown text={caveat.explanation} />
          </div>
        ))}
        {!!interpretation.limitations.length && <h4>解释限制</h4>}
        {interpretation.limitations.map((limitation, i) => (
          <ResearchMarkdown key={i} text={limitation} />
        ))}
      </section>
    );
  });
}
