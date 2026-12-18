import { useMemo, useState } from "react";
import type { InquiryOverview } from "../../shared/api/workspace";
import type { DirectoryPlace } from "./GraphDirectory";
import type { GraphChange } from "./graphChanges";
import type { GraphPlace } from "./InquiryMap";
import type { ReadingPosition } from "./readingPosition";

export type GraphReader = {
  graph?: GraphPlace;
  position?: ReadingPosition;
  directory?: DirectoryPlace;
};

type Focus = {
  research: string;
  selected?: string;
  anchor?: string;
  reveal?: GraphChange;
  directory?: DirectoryPlace;
  analysis?: string;
  judgment?: boolean;
  visit: number;
};

/** A suggested path can guide reading. Only an explicit choice can direct an ordinary follow-up. */
export function useResearchGraph(research: string, latest?: string, reading = false) {
  const [focus, setFocus] = useState<Focus>({ research, visit: 0 });
  if (focus.research !== research) setFocus({ research, visit: 0 });
  const reader = useMemo<GraphReader>(
    () =>
      focus.directory
        ? { directory: focus.directory }
        : focus.reveal
          ? { graph: { reveal: focus.reveal } }
          : focus.analysis
            ? {
                graph: {
                  detail: { analysis: focus.analysis, question: focus.selected },
                  returnPort: focus.analysis,
                },
              }
            : focus.judgment ? { graph: { locateJudgment: true } } : {},
    [research, focus.visit],
  );
  // Freeze the initial suggestion. A new direction can be on another page.
  if (reading && latest && !focus.selected && !focus.anchor && focus.research === research)
    setFocus({ ...focus, anchor: latest });
  const questionId = focus.selected ?? focus.anchor ?? latest;
  return {
    reader,
    key: research + ":" + focus.visit,
    focus: {
      questionId,
      explicit: !!focus.selected,
      select: (selected: string) => setFocus({ research, selected, visit: focus.visit }),
      reset: () => setFocus({ research, visit: focus.visit, anchor: questionId }),
    },
    // A link to a particular question leaves any previously opened dossier.
    locate: (selected: string, analysis?: string, judgment = false) =>
      setFocus({ research, selected, analysis, judgment, visit: focus.visit + 1 }),
    openUnassigned: (analysis: string) =>
      setFocus({ research, directory: { section: "unassigned", analysis }, visit: focus.visit + 1 }),
    reveal: (change: GraphChange) =>
      setFocus({
        research,
        selected: change.question,
        reveal: change,
        visit: focus.visit + 1,
      }),
    leaveForEvidence: () => setFocus({ ...focus, anchor: questionId }),
    inquiryAtSend: (visible: boolean, inquiry?: InquiryOverview | null) =>
      visible && inquiry?.items.some((i) => i.id === focus.selected && i.content.kind === "question")
        ? focus.selected
        : undefined,
  };
}
