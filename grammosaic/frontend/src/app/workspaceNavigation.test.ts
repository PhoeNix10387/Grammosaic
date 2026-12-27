// @vitest-environment jsdom
import { expect, it, vi } from "vitest";
import { readingForReference } from "../features/assistant/discussionPosition";
import { replyDestination } from "../features/assistant/taskState";
import {
  linkReportOriginals,
  originalAt,
  reportOriginal,
} from "../features/report/reportOriginals";
import { applyReadingPosition } from "../features/sources/evidenceNavigation";
import type { ProgressReport } from "../shared/api/report";
import type { Study } from "../shared/study";
import { originalDestination, pathDestination } from "./workspaceNavigation";

it("keeps the saved adoption when reopening a material from a history entry", () => {
  const material = { kind: "material" as const, id: "wals:81A", version: "saved-scope" };
  expect(pathDestination(material)).toEqual(material);
  expect(pathDestination({ kind: "material", id: material.id })).toEqual({
    kind: "material", id: material.id,
  });
});

const rows = (count: number) =>
  Array.from({ length: count }, (_, index) => index);
const mark = (count: number) => ({
  kind: "code" as const,
  id: "original",
  artifact_name: "plot.view.json",
  selection_ids: ["a"],
  member_focus: {
    run_id: "source",
    artifact_name: "raw.csv",
    role: "numerator" as const,
    row_indices: rows(58),
    reference_rows: rows(count),
  },
});

it("returns to the same 58 rows with their own 93- or 510-row basis from report, path, history and discussion", () => {
  const sources = [mark(93), mark(510)];
  const report = {
    id: "published",
    research_id: "r",
    html: sources
      .map(
        (target) =>
          "<span data-workbench-object='" +
          JSON.stringify(target) +
          "'>打开工作台原件</span>",
      )
      .join(""),
  } as ProgressReport;
  const page = new DOMParser().parseFromString(report.html, "text/html");
  linkReportOriginals(page, report);
  const links = page.querySelectorAll("a");
  sources.forEach((target, i) => {
    expect(links[i].dataset.originalPosition).toBe(String(i));
    expect(links[i].title).toContain(
      "58 行，参照 " + target.member_focus.reference_rows.length + " 行",
    );
    const { id, ...part } = target;
    const expected = { ...part, run_id: id, scroll: 0 };
    const destination = pathDestination(replyDestination(target));
    expect(destination).toEqual({ kind: "reading", position: expected });
    expect(originalDestination(reportOriginal(report, i))).toEqual(destination);
    expect(originalDestination(target)).toEqual(destination);
    expect(readingForReference({ ...part, run_id: id })).toMatchObject(
      expected,
    );
    const updateContext = vi.fn();
    const study = {
      server: { analyses: [{ id: "a", code_run_ids: [id] }] },
      context: {},
      updateContext,
    } as unknown as Study;
    applyReadingPosition(study, expected);
    expect(updateContext).toHaveBeenCalledWith(
      expect.objectContaining({
        active_analysis_id: "a",
        code_reading: expect.objectContaining({
          run_id: id,
          selection_ids: ["a"],
          member_focus: part.member_focus,
        }),
      }),
    );
  });
});

it("keeps a citation to a column, pointer, saved version or passage precise at each entry", () => {
  const source = {
    kind: "code" as const,
    id: "original",
    artifact_name: "summary.csv",
  };
  for (const target of [
    { ...source, column: "family", row_indices: [6] },
    { ...source, artifact_name: "summary.json", pointer: "/results/3" },
    { ...source, version: "v1" },
    { kind: "passage" as const, id: "p-12", version: "edition-1" },
  ]) {
    const expected = { kind: "evidence", target };
    expect(originalDestination(originalAt(JSON.stringify(target)))).toEqual(
      expected,
    );
    expect(
      pathDestination(
        replyDestination({ kind: "evidence", id: target.id, location: target }),
      ),
    ).toEqual(expected);
    if (target.kind === "code")
      expect(pathDestination(target)).toEqual(expected);
  }
});
