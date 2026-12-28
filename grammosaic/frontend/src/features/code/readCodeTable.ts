import { codeApi, type CodeArtifact } from "../../shared/api/code";
import { csvRows } from "./csvRows";

// A compact CSV is cheaper to parse once in place. Never request a large
// artifact just to determine whether it fits in the browser.
export const LARGE_TABLE_BYTES = 8192;

export function pageTable(artifact: CodeArtifact) {
  return artifact.media_type === "text/csv" && artifact.size >= LARGE_TABLE_BYTES;
}

async function findTable(
  researchId: string,
  runId: string,
  name: string,
  signal: AbortSignal,
) {
  const run = await codeApi.read(researchId, runId, signal);
  const artifact = run.artifacts?.find((item) => item.name === name);
  if (!artifact) throw new Error("找不到原始数表。");
  return artifact;
}

export async function browseCodeTable(research: string, run: string, name: string, signal: AbortSignal) {
  const artifact = await findTable(research, run, name, signal);
  return pageTable(artifact)
    ? { artifact, text: undefined, table: undefined }
    : loadTable(artifact, signal);
}

export async function readCodeTable(research: string, run: string, name: string, signal: AbortSignal) {
  return loadTable(await findTable(research, run, name, signal), signal);
}

async function loadTable(artifact: CodeArtifact, signal: AbortSignal) {
  const text = await codeApi.text(artifact.url, signal);
  const [columns, ...rows] = csvRows(text);
  if (!columns?.length) throw new Error("原表缺少列名。");
  return { artifact, text, table: { columns, rows } };
}
