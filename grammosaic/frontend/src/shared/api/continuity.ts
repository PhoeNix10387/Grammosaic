import type { components } from "./generated";
import { request } from "./client";

export type ResearchContinuity = components["schemas"]["ResearchContinuity-Output"];
export type ContinuityOut = components["schemas"]["ContinuityOut"];
export type SaveContinuity = components["schemas"]["SaveContinuity"];

const root = (research: string) =>
  `/researches/${encodeURIComponent(research)}/continuity`;

export const continuityApi = {
  read: (research: string, signal?: AbortSignal) =>
    request<ContinuityOut>(root(research), { signal }),
  save: (research: string, body: SaveContinuity, signal?: AbortSignal) =>
    request<ContinuityOut>(root(research), {
      method: "PUT",
      body: JSON.stringify(body),
      signal,
    }),
};
