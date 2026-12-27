import type { components } from "../../shared/api/generated";
import { researchReferenceKey } from "../../shared/ResearchElement";
import { memberFocusLabel } from "../code/chartMemberTables";

type Reading = components["schemas"]["CodeReading"];
export type CodeLocator = Pick<
  Reading,
  "row_indices" | "selection_ids" | "member_focus"
>;

/** Rows refer to the saved file. A chart's member rows live in their own
 * source file and retain their role and reference population together. */
export function codeLocator({
  row_indices,
  selection_ids,
  member_focus,
}: CodeLocator): CodeLocator {
  return {
    ...(row_indices?.length && { row_indices }),
    ...(selection_ids?.length && { selection_ids }),
    ...(member_focus && { member_focus }),
  };
}

export function codePart({
  row_indices: rows,
  selection_ids: marks,
  member_focus: focus,
}: CodeLocator) {
  if (focus) return memberFocusLabel(focus, (marks?.length ?? 0) > 1);
  if (marks?.length) return "图中选区（" + marks.length + " 项）";
  if (rows?.length === 1) return "第 " + (rows[0] + 1) + " 行";
  return rows?.length ? "选中 " + rows.length + " 行" : "";
}

export function readingKey(reading: Reading) {
  return researchReferenceKey({
    kind: "code",
    run_id: reading.run_id,
    artifact_name: reading.artifact_name,
    ...codeLocator(reading),
  });
}

export function codeTarget(reading: Reading) {
  return {
    kind: "code" as const,
    id: reading.run_id,
    artifact_name: reading.artifact_name,
    ...codeLocator(reading),
  };
}

/** File readers support rows and marks. Cell and document pointers are
 * resolved by the evidence reader, keeping their exact source version. */
export function fileReading(source: components["schemas"]["RecordTarget"]) {
  if (
    source.kind !== "code" ||
    !source.artifact_name ||
    source.pointer ||
    source.column ||
    source.version
  )
    return;
  return {
    run_id: source.id,
    artifact_name: source.artifact_name,
    ...codeLocator(source),
  };
}
