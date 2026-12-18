import type { BrowserDrafts } from "../../shared/browserDrafts";
import type { ResearchObjectReference as Reference } from "../../shared/api/workspace";
import type { DraftReading } from "./DraftReading";
import type { RecommendationDraft } from "./Assistant";

export type QuestionDraft = { text: string; references: Reference[] };
export type LocalComposer = {
  prompt: string;
  web: boolean;
  references: Reference[];
  labels: [string, string][];
  recommendation?: RecommendationDraft | null;
  reading?: DraftReading;
  newDiscussion?: boolean;
  quotation?: { taskId: string; excerpt: string; references: Reference[] };
  revision?: QuestionDraft & { event_id: number };
  replies: Record<string, QuestionDraft>;
};

const refs = (values: unknown) =>
  Array.isArray(values) && values.every((item) => typeof item?.kind === "string");

/** Stored text remains editable. No credentials, file bodies, tool returns or assistant history. */
export function readComposer(book: BrowserDrafts | undefined, research: string) {
  const value = book?.read<LocalComposer>("question", research);
  if (
    !value ||
    typeof value.prompt !== "string" ||
    typeof value.web !== "boolean" ||
    !refs(value.references) ||
    !Array.isArray(value.labels) ||
    !value.labels.every((label) =>
      Array.isArray(label) && label.length === 2 && label.every((part) => typeof part === "string")
    ) ||
    !value.replies ||
    !Object.values(value.replies).every(
      (d) => d && typeof d.text === "string" && refs(d.references),
    ) ||
    (value.recommendation && !refs(value.recommendation.references)) ||
    (value.quotation && !refs(value.quotation.references)) ||
    (value.revision && !refs(value.revision.references))
  )
    return;
  return value;
}

export function writeComposer(book: BrowserDrafts, research: string, value: LocalComposer) {
  const hasContent =
    value.prompt ||
    value.reading?.reading_cleared ||
    value.references.length ||
    value.recommendation ||
    value.quotation ||
    value.revision ||
    Object.values(value.replies).some((d) => d.text || d.references.length);
  book.write("question", research, hasContent ? value : undefined);
}
