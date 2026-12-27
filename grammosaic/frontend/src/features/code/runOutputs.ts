import type {
  CodeArtifact,
  CodeRun,
  CodeRunSummary,
} from "../../shared/api/code";
import { samplingTableTitle } from "../../shared/samplingArtifacts";

const tables = new Set([
  "text/csv",
  "text/tab-separated-values",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
]);

export function published(run: CodeRunSummary) {
  return (
    run.status === "succeeded" ||
    !!run.case_results?.some((item) => item.status === "succeeded")
  );
}

export function isTable(file: CodeArtifact) {
  return tables.has(file.media_type) && !file.view && !file.science;
}

// A discussion may hold the original execution instead of a workspace summary.
export function outputLinks(
  run: CodeRunSummary & Pick<CodeRun, "science_choices" | "resolved_files">,
) {
  if (run.output_links) return run.output_links;
  const inputs = run.science_choices?.calculation_inputs;
  if (!published(run) || !inputs?.length) return [];
  const mounted = new Set(run.resolved_files?.map((file) => file.name));
  const files = new Set(run.artifacts?.map((file) => file.name));
  return inputs.filter((use) => {
    if (use.output === "stdout" || !files.has(use.output)) return false;
    if (mounted.has(use.name)) return true;
    const sibling = use.name.slice("outputs/".length);
    return (
      use.source_rows_column &&
      use.name.startsWith("outputs/") &&
      sibling !== use.output &&
      sibling.toLowerCase().endsWith(".csv") &&
      files.has(sibling)
    );
  });
}

/** A chart saved later shares the file store, but wasn't produced by the script. */
function produced(run: CodeRunSummary) {
  if (!published(run)) return [];
  return (run.artifacts ?? []).filter(
    (item) =>
      item.origin !== "authored_view" && !item.view_error && item.size !== 0,
  );
}

function sourceOfSummary(name: string, links: ReturnType<typeof outputLinks>) {
  return links.some(
    (use) => use.name === "outputs/" + name && !!use.source_rows_column,
  );
}

/** Resolve only within this execution. Ties stay open for the reader. */
export function runResult(run: CodeRunSummary) {
  const files = produced(run);
  const primary = files.filter((file) => file.view?.primary);
  if (primary.length) return primary.length === 1 ? primary[0] : undefined;
  const figures = files.filter(
    (file) => file.view || file.media_type.startsWith("image/"),
  );
  const links = outputLinks(run);
  const declaredTables = files.filter(
    (file) =>
      isTable(file) &&
      links.some((use) => use.output === file.name) &&
      !sourceOfSummary(file.name, links),
  );
  if (declaredTables.length && !figures.length) {
    return declaredTables.length === 1 ? declaredTables[0] : undefined;
  }
  const named = files.filter((file) => file.science);
  if (named.length && !figures.length)
    return named.length === 1 ? named[0] : undefined;
  const candidates = files.filter(
    (file) =>
      figures.includes(file) ||
      file.science ||
      isTable(file) ||
      file.name.endsWith(".measurement.json"),
  );
  return candidates.length === 1 ? candidates[0] : undefined;
}

/** Resolve the reading once for the file, its findings, and the citation cursor. */
export function runReading(
  runs: CodeRunSummary[],
  reading: { run_id: string; artifact_name?: string | null } | null | undefined,
  overview: boolean,
) {
  const run = reading
    ? runs.find((item) => item.id === reading.run_id)
    : !overview && runs.length === 1
      ? runs[0]
      : undefined;
  const artifactName = reading?.artifact_name ?? (run && runResult(run)?.name);
  const artifact = run?.artifacts?.find((item) => item.name === artifactName);
  return { run, artifactName, artifact };
}

/** Roles are local to the file's producing run. A table may also be plotted
 * by a different run. Neither the basename nor column text establishes a use. */
export function outputRoles(run: CodeRunSummary, runs: CodeRunSummary[]) {
  const links = outputLinks(run);
  const chartSources = new Set<string>();
  const members = new Set<string>();
  for (const owner of runs) {
    if (!published(owner)) continue;
    for (const file of owner.artifacts ?? []) {
      const chart = file.view?.chart;
      if (!chart) continue;
      if ((chart.source.run_id ?? owner.id) === run.id)
        chartSources.add(chart.source.artifact_name);
      const detail = chart.contributions;
      if (detail && (detail.run_id ?? owner.id) === run.id)
        members.add(detail.artifact_name);
    }
  }
  return (file: CodeArtifact) => {
    if (file.view || file.media_type.startsWith("image/"))
      return file.origin === "authored_view"
        ? "另存的图"
        : file.view?.primary
          ? "主图"
          : "图";
    if (file.science) return "逐项结果";
    if (file.pairing_counts) return "配对表";
    if (file.name.endsWith(".measurement.json")) return "测量";
    const sampling = samplingTableTitle(file.name, run.artifacts);
    if (sampling) return sampling;
    if (!isTable(file)) return "计算文件";
    const uses = links.filter((use) => use.output === file.name);
    const roles = [];
    if (members.has(file.name) || sourceOfSummary(file.name, links))
      roles.push("样本明细");
    if (chartSources.has(file.name)) roles.push("作图依据");
    if (uses.some((use) => use.rowwise && use.source_rows_column))
      roles.push("逐行整理");
    if (roles.length) return roles.join(" · ");
    if (file.media_type.endsWith(".sheet")) return "工作簿";
    return uses.length ? "结果表" : "数表";
  };
}
