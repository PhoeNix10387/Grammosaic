import { languageEntries, unitNames } from "../samples/sampleReasons";
import type { Event, Task } from "./taskState";

type WorkStamp = { at: string; label: string };
type SampleRead = { ref: string; text: string };
export type ResearchProgress = {
  intent?: string;
  sample?: SampleRead;
  latest?: WorkStamp;
  connectionAt?: string;
};

function count(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

/** Only offer the original if it opens the exact population being counted. */
function sampleRead(summary: unknown): SampleRead | undefined {
  if (!summary || typeof summary !== "object") return;
  const sample = summary as Record<string, unknown>;
  const { sample_ref, unit, language_count, society_count, language_object_levels } = sample;
  if (typeof sample_ref !== "string" || !sample_ref || !count(sample.count) ||
      sample.match_filter || sample.selected_cell || sample.diagnosis || sample.sample_reading) return;
  const languages = count(language_count) && language_count > 0
    ? language_object_levels
      ? languageEntries(language_count, language_object_levels as Record<string, number>)
      : `${language_count} 个语言条目`
    : undefined;
  if (unit === "language_society_pair") {
    const detail = [
      count(society_count) && society_count > 0 && `${society_count} 个社会`,
      languages,
    ].filter(Boolean).join("、");
    return { ref: sample_ref, text: `${sample.count} 项配对${detail ? "，涉及 " + detail : ""}` };
  }
  if (typeof unit !== "string" || !Object.hasOwn(unitNames, unit)) return;
  return { ref: sample_ref, text: `共同样本有 ${sample.count} ${unitNames[unit]}` };
}

const readings = new Set([
  "data.connections", "variables.read", "variables.source", "literature.read", "literature.quote",
  "code.artifact", "evidence.result", "research.files", "workspace.visualization.read",
  "exploration.read", "exploration.sample", "exploration.missing_records", "exploration.pairing",
]);

export function isReviewCall(event: Event) {
  return event.kind.startsWith("model_") && event.data.review_step != null;
}

/** Keep completed research work separate from activity on the model connection.
 * A delivered stage takes the place of the brief that prompted that work. */
export function researchProgress(task: Task, events: Event[]): ResearchProgress {
  const progress: ResearchProgress = {};
  if (task.status !== "running") return progress;
  const seen = new Set<string>();
  for (const event of events) {
    if (event.generation !== task.generation || isReviewCall(event)) continue;
    const { kind, data, at } = event;
    if (kind === "result" || kind === "error" || kind === "stopped") return {};
    if (kind === "work_intent" && typeof data.text === "string") {
      progress.intent = data.text.trim();
    } else if (kind === "model_progress" || kind === "model_completed") {
      progress.connectionAt = at;
    } else if (kind === "progress" && data.disposition === "continue") {
      progress.intent = undefined;
      progress.sample = undefined;
      progress.latest = { at, label: "阶段答复" };
    } else if (kind === "code_work" && data.status === "succeeded") {
      progress.latest = { at, label: "完成计算" };
    } else if (kind === "tool_completed" && data.status === "ok" && !data.error) {
      const sample = sampleRead(data.common_sample);
      if (data.common_sample) progress.sample = sample;
      const ref = sample?.ref ?? data.result_ref;
      if (typeof ref === "string") {
        if (seen.has(ref)) continue;
        seen.add(ref);
      }
      if (sample) progress.latest = { at, label: "取得样本" };
      else if (data.tool === "research.review")
        progress.latest = { at, label: "收到复核意见" };
      else if (data.tool === "chart.save" || data.tool === "workspace.visualize")
        progress.latest = { at, label: "保存图表" };
      else if (readings.has(String(data.tool)))
        progress.latest = { at, label: "读取资料" };
    }
  }
  return progress;
}
