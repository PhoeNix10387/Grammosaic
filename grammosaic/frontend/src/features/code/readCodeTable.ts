import { codeApi } from "../../shared/api/code";
import { csvRows } from "./csvRows";

export async function readCodeTable(
  researchId: string,
  runId: string,
  name: string,
  signal: AbortSignal,
) {
  const run = await codeApi.read(researchId, runId, signal);
  const artifact = run.artifacts?.find((item) => item.name === name);
  if (!artifact) throw new Error("找不到原始数表。");
  const text = await codeApi.text(artifact.url, signal);
  const [columns, ...rows] = csvRows(text);
  if (!columns?.length) throw new Error("原表缺少列名。");
  return { artifact, text, table: { columns, rows } };
}
