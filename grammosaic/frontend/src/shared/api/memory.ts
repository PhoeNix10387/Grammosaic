import type { components } from "./generated";
import { request } from "./client";

export type ResearchFinding = components["schemas"]["ResearchFinding"];
export type MemoryEntry = components["schemas"]["MemoryEntry"];
export const memoryApi = {
  findings: (
    research: string,
    kind: "visualization",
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
};
