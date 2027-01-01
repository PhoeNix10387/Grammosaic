import type { components } from "./generated";
import { request } from "./client";
export type CodeMeasurementPreview =
  components["schemas"]["CodeMeasurementPreview"];
export type CodeRun = components["schemas"]["CodeRun"];
export type CodeRunSummary = components["schemas"]["CodeRunSummary"];
import type { ResearchFinding } from "./memory";
export type CodeArtifact = NonNullable<CodeRun["artifacts"]>[number];
const root = (research: string) =>
  `/researches/${encodeURIComponent(research)}/code-runs`;
export type NativeView = components["schemas"]["ResolvedCodeView"];
export type ObjectSelection = { visualization_id: string; keys: string[] };
export type ExecutionRecord = components["schemas"]["ExecutionRecord"];
export type ScientificReading = components["schemas"]["ScientificReading"];
export type ResultSource = components["schemas"]["ResultSource"];
export type CodeTablePage = components["schemas"]["CodeTablePage"];
export type ReadTablePage = components["schemas"]["ReadTablePage"];
export type ProjectTable = components["schemas"]["ProjectTable"];
const tablePath = (research: string, run: string, operation: "table" | "columns", name: string) =>
  `${root(research)}/${encodeURIComponent(run)}/${operation}/${name.split("/").map(encodeURIComponent).join("/")}`;
export function readTablePage(path: string, query: ReadTablePage, signal?: AbortSignal) {
  return request<CodeTablePage>(path, {
    method: "POST", body: JSON.stringify(query), readOnly: true, signal,
  });
}
export function projectColumns(path: string, query: ProjectTable, signal?: AbortSignal) {
  return request<Blob>(path, {
    method: "POST", body: JSON.stringify(query), headers: { Accept: "text/csv" }, readOnly: true, signal,
  }, response => {
    if (response.headers.get("content-type")?.split(";")[0].trim().toLowerCase() !== "text/csv")
      throw new Error("无法确认返回的数表格式。");
    return response.blob();
  });
}
export const codeApi = {
  rebuildPath: (research: string, id: string) =>
    `${root(research)}/${encodeURIComponent(id)}/rebuild`,
  table: (research: string, run: string, name: string, query: ReadTablePage, signal?: AbortSignal) =>
    readTablePage(tablePath(research, run, "table", name), query, signal),
  columns: (research: string, run: string, name: string, query: ProjectTable, signal?: AbortSignal) =>
    projectColumns(tablePath(research, run, "columns", name), query, signal),
  revision: (research: string, id: string, fromRevision: string | undefined, signal?: AbortSignal) =>
    request<components["schemas"]["ScriptRevision" | "ScriptComparison"]>(
      `/researches/${encodeURIComponent(research)}/script-revisions/${encodeURIComponent(id)}` +
        (fromRevision ? `?from_revision=${encodeURIComponent(fromRevision)}` : ""),
      { signal },
    ),
  fileUrl: (research: string, run: string, name: string) =>
    "/api" + root(research) + "/" + encodeURIComponent(run) + "/files/" +
    name.split("/").map(encodeURIComponent).join("/"),
  results: (research: string, id: string, name: string, signal?: AbortSignal) =>
    request<ScientificReading>(
      `${root(research)}/${encodeURIComponent(id)}/results/${name.split("/").map(encodeURIComponent).join("/")}`, { signal },
    ),
  part: (research: string, id: string, name: string, pointer: string, signal?: AbortSignal) =>
    request<{ value: unknown }>(
      `${root(research)}/${encodeURIComponent(id)}/part/${name.split("/").map(encodeURIComponent).join("/")}?pointer=${encodeURIComponent(pointer)}`, { signal },
    ),
  execution: (research: string, id: string, signal?: AbortSignal) =>
    request<ExecutionRecord>(
      `${root(research)}/${encodeURIComponent(id)}/execution`, { signal },
    ),
  saveChart: (
    research: string,
    id: string,
    value: components["schemas"]["SaveChart"],
  ) =>
    request<CodeArtifact>(`${root(research)}/${encodeURIComponent(id)}/views`, {
      method: "POST",
      body: JSON.stringify(value),
    }),
  view: (research: string, id: string, name: string, signal?: AbortSignal) =>
    request<NativeView>(
      `${root(research)}/${encodeURIComponent(id)}/views/${name.split("/").map(encodeURIComponent).join("/")}`,
      { signal },
    ),
  list: (research: string, signal?: AbortSignal) =>
    request<CodeRunSummary[]>(root(research), { signal }),
  read: (research: string, id: string, signal?: AbortSignal) =>
    request<CodeRun>(`${root(research)}/${encodeURIComponent(id)}`, { signal }),
  script: (research: string, id: string, name: string, signal?: AbortSignal) =>
    request<string>(`${root(research)}/${encodeURIComponent(id)}/scripts/${encodeURIComponent(name)}`, { signal }),
  findings: (
    research: string,
    id: string,
    signal?: AbortSignal,
    artifactName?: string | null,
    analysisScope = false,
  ) =>
    request<ResearchFinding[]>(
      `${root(research)}/${encodeURIComponent(id)}/findings${artifactName ? `?artifact_name=${encodeURIComponent(artifactName)}` : analysisScope ? "?analysis_scope=true" : ""}`,
      { signal },
    ),
  stop: (research: string, id: string) =>
    request<CodeRun>(`${root(research)}/${encodeURIComponent(id)}/stop`, {
      method: "POST",
    }),
  measurements: (research: string, id: string, signal?: AbortSignal) =>
    request<CodeMeasurementPreview[]>(
      `${root(research)}/${encodeURIComponent(id)}/measurements`,
      { signal },
    ),
  saveMeasurement: (research: string, id: string, name: string) =>
    request<components["schemas"]["ResearchOut"]>(
      `${root(research)}/${encodeURIComponent(id)}/measurements`,
      {
        method: "POST",
        body: JSON.stringify({ name }),
      },
    ),
  text: (url: string, signal?: AbortSignal) =>
    request<string>(url.replace(/^\/api/, ""), { signal }, (response) =>
      response.text(),
    ),
};
