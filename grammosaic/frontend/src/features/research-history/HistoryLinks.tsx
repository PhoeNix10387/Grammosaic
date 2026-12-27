import { Icon } from "../../shared/Icon";
import type {
  HistorySource,
  PathTarget,
  TurnNote,
} from "../../shared/api/workspace";
import { codePart } from "../evidence/codeLocator";
import { locatedSampleTitle } from "../samples/sampleReadings";
import { savedWork } from "./activityWork";
import { branchesOf, roles } from "./inquiryLayout";
import type { HistoryViewProps } from "./ResearchHistoryView";
import { noteLabel } from "./turnReading";

const purposeLabels: Record<string, string> = {
  ...roles,
  adopted: "采用材料",
  alternative: "备选材料",
  candidate: "候选材料",
};

function describe(role?: string | null) {
  return (role && purposeLabels[role]) || "用途";
}

export function CurrentUses({
  uses,
  view,
  empty,
}: {
  uses: HistorySource["current_uses"];
  view: HistoryViewProps;
  empty?: string;
}) {
  if (!uses?.length)
    return empty ? <p className="turn-unused">{empty}</p> : null;
  const questions = view.catalog?.inquiry
    ? branchesOf(view.catalog.inquiry)
    : [];
  return (
    <div className="turn-uses">
      <span>当前用途</span>
      {uses.map((use, index) => {
        const question = questions.find((item) => item.id === use.question_id);
        const reading =
          use.reading &&
          savedWork(use.reading, readingName(use.reading, use.title ?? "原件"));
        return (
          <div key={index}>
            {question && view.onLocate ? (
              <button
                onClick={() =>
                  view.onLocate?.(question.id, use.analysis_id ?? undefined)
                }
              >
                <Icon name="locate" size={14} />
                {question.content.text}
              </button>
            ) : (
              question?.content.text
            )}
            <span>
              {describe(use.role)}　{use.purpose}
            </span>
            {reading && (
              <button
                data-evidence={reading.id}
                onClick={() => view.onOpen(reading)}
              >
                {reading.title}
                <Icon name="undock" size={14} />
              </button>
            )}
          </div>
        );
      })}
    </div>
  );
}

function readingName(target: PathTarget, title: string) {
  if (target.kind === "common_sample" && target.sample_reading)
    return locatedSampleTitle(target.id, target.sample_reading, title);
  const reading = target.location ?? target;
  const position = reading.kind === "upload" && reading.row_indices?.length === 1
    ? `第 ${reading.row_indices[0] + 2} 行`
    : codePart(reading);
  return [title, position, reading.column, reading.pointer]
    .filter(Boolean)
    .join("　");
}

type Edition = { note: TurnNote; view: HistoryViewProps };

export function HistoricalLinks({ note, view }: Edition) {
  const edition = note.edition;
  const question = ["question", "organization", "clarify"].includes(note.kind);
  return (
    <>
      {note.links?.map((link, index) => {
        const title = readingName(link.target, link.title);
        const original = savedWork(link.target, title);
        const plan = note.kind === "sample_design";
        return (
          <div className="turn-link" key={index}>
            {!plan && (
              <p>
                <span>
                  {link.removed ? "已解除" : question ? "当时关联" : ""}　
                  {describe(link.role)}
                </span>
                {link.purpose}
              </p>
            )}
            <button
              data-evidence={original.id}
              onClick={() => view.onOpen(original)}
            >
              {title}
              <Icon name="undock" size={14} />
            </button>
            {link.target.kind === "material" && link.target.version && (
              <span title={link.target.version}>
                版本 {link.target.version.slice(0, 8)}
              </span>
            )}
            <CurrentUses
              uses={link.current_uses}
              view={view}
              empty={question ? "这份原件目前未关联问题" : undefined}
            />
          </div>
        );
      })}
      {edition && view.onOpenFinding && (
        <button
          className="turn-edition"
          data-evidence={JSON.stringify(edition)}
          onClick={() =>
            view.onOpenFinding?.({ kind: "evidence", target: edition })
          }
        >
          <Icon name="history" size={14} />
          查看当时的
          {question
            ? "问题"
            : note.kind === "concept"
              ? "概念"
              : "比较"}（第 {edition.version} 版）
        </button>
      )}
    </>
  );
}

export function RevisionNote({ note, view }: Edition) {
  return (
    <section className="turn-note turn-revision" data-turn-item={note.id}>
      <header>
        <strong>{noteLabel(note)}</strong>
        {note.actor && <span>{note.actor === "user" ? "研究者" : "助手"}</span>}
      </header>
      <p>{note.text}</p>
      {note.reason && <p className="turn-context">{note.reason}</p>}
      <HistoricalLinks note={note} view={view} />
    </section>
  );
}
