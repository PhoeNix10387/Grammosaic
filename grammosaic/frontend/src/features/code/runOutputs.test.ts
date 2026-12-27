import { expect, it } from "vitest";
import type {
  CodeArtifact,
  CodeRun,
  CodeRunSummary,
} from "../../shared/api/code";
import { outputLinks, outputRoles, runReading, runResult } from "./runOutputs";

function table(name: string): CodeArtifact {
  return {
    name,
    media_type: "text/csv",
    origin: "execution",
    size: 100,
    sha256: name,
    url: "/" + name,
  };
}

const original = table("original.csv");
const comparison = table("comparison.csv");
const plot: CodeArtifact = {
  ...original,
  name: "edited.view.json",
  media_type: "application/json",
  origin: "authored_view",
  view: {
    title: "按另一种口径作图",
    primary: true,
    description: "",
    chart: {
      kind: "bar",
      source: { artifact_name: comparison.name },
      x: "group",
      y: "value",
      show_legend: false,
    },
  },
};
const run: CodeRunSummary = {
  id: "run",
  research_id: "research",
  status: "succeeded",
  operation_id: "op",
  language: "python",
  title: "比较两种口径",
  created_at: "2026-12-17",
  artifacts: [original, comparison, plot],
  output_links: [{ name: "mount", output: comparison.name }],
};

it("keeps a later authored chart reachable without changing which result belongs to the computation", () => {
  expect(runResult(run)).toBe(comparison);
  expect(runReading([run], null, true).artifact).toBeUndefined();
  expect(runReading([run], { run_id: run.id }, false).artifact).toBe(
    comparison,
  );
  expect(
    runReading([run], { run_id: run.id, artifact_name: plot.name }, false)
      .artifact,
  ).toBe(plot);
  expect(
    runReading([run], { run_id: run.id, artifact_name: "gone.csv" }, false)
      .artifact,
  ).toBeUndefined();
  expect(runReading([run], { run_id: "gone" }, false).artifact).toBeUndefined();
});

it("leaves ties open even when names or the order suggest a preferred result", () => {
  for (const files of [
    [original, comparison],
    [comparison, original],
  ]) {
    expect(
      runResult({ ...run, artifacts: files, output_links: [] }),
    ).toBeUndefined();
    const charts = files.map(({ name }) => ({
      ...plot,
      name: name + ".view.json",
      origin: "execution" as const,
    }));
    expect(
      runResult({ ...run, artifacts: [...files, ...charts] }),
    ).toBeUndefined();
  }
});

it("does not use the file suffix to select draws over members", () => {
  const draws = table("families.draws.csv");
  const members = table("families.members.csv");
  for (const artifacts of [[draws, members], [members, draws]]) {
    const paired = {...run, artifacts, output_links: []};
    expect(runResult(paired)).toBeUndefined();
    expect(runReading([paired], {run_id: paired.id, artifact_name: members.name}, false).artifact).toBe(members);
  }
});

it("uses only published links to mounted inputs and sibling tables when opening a discussion snapshot", () => {
  const uses = [
    {
      name: "upload",
      output: original.name,
      rowwise: true,
      source_rows_column: "source",
    },
    {
      name: "outputs/" + original.name,
      output: comparison.name,
      source_rows_column: "members",
    },
  ];
  const snapshot = {
    ...run,
    output_links: undefined,
    resolved_files: [{ name: "upload" }],
    science_choices: {
      calculation_inputs: [
        ...uses,
        { name: "missing", output: comparison.name },
        { name: "upload", output: "stdout" },
        { name: "upload", output: "missing.csv" },
        { name: "outputs/" + comparison.name, output: original.name },
      ],
    },
  } as unknown as CodeRun;
  expect(outputLinks(snapshot)).toEqual(uses);
  expect(runResult(snapshot)).toBe(comparison);
  expect(outputRoles(snapshot, [snapshot])(original)).toBe(
    "样本明细 · 逐行整理",
  );
  expect(runResult({ ...snapshot, status: "failed" })).toBeUndefined();
});
