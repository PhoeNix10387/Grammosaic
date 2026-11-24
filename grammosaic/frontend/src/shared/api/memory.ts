import type { components } from "./generated";
import { request } from "./client";

export type ResearchFinding = components["schemas"]["ResearchFinding"];
export type MemorySnapshot = components["schemas"]["MemorySnapshot"];
export type MemoryEntry = components["schemas"]["MemoryEntry"];
export type MemoryCorrection = components["schemas"]["MemoryCorrection"];
export type DiscussionTarget = components["schemas"]["RelationshipFocus"];

const root = (research: string) =>
  `/researches/${encodeURIComponent(research)}/memory`;
export const memoryApi = {
  findings: (
    research: string,
    kind: "result" | "visualization",
    id: string,
    signal?: AbortSignal,
  ) =>
    request<ResearchFinding[]>(
      `/researches/${encodeURIComponent(research)}/records?target_kind=${kind}&target_id=${encodeURIComponent(id)}`,
      { signal },
    ),
  record: (research: string, id: string, signal?: AbortSignal) =>
    request<MemoryEntry>(
      `/researches/${encodeURIComponent(research)}/records/${encodeURIComponent(id)}`,
      { signal },
    ),
  read: (
    research: string,
    discussionTarget: DiscussionTarget | null,
    signal?: AbortSignal,
  ) =>
    request<MemorySnapshot>(`${root(research)}/snapshot`, {
      method: "POST",
      body: JSON.stringify({ discussion_target: discussionTarget }),
      signal,
    }),
  correct: (
    research: string,
    command: MemoryCorrection,
    signal?: AbortSignal,
  ) =>
    request<MemorySnapshot>(root(research), {
      method: "POST",
      body: JSON.stringify(command),
      signal,
    }),
};

export const pendingImpactText =
  "有关依据已发生变化，对这一判断的影响仍待核对。";

export function reviewReasonText(reason: string): string {
  if (reason.startsWith("Changed basis requires judgment check:"))
    return pendingImpactText;
  if (reason.startsWith("Judgment check pending for record "))
    return "已有检查仍待完成，当前判断尚有未解决的问题。";
  if (reason.startsWith("Frozen adopted dependencies could not be read:"))
    return "原判断采用的材料记录无法读取，需要核实其依据。";
  if (reason.startsWith("Original frozen scope unknown: "))
    return "原判断的依据或适用条件记录不完整，需要核实。";
  if (reason === "The judgment contains unresolved evidence references.")
    return "原判断引用的依据尚未找到或核实。";
  if (
    reason.startsWith("Explicit supporting record ") &&
    reason.endsWith(" is unavailable or needs review.")
  )
    return "原判断明确依赖的记录无法读取或仍待核实，需要重新检查。";
  return reason;
}
