import type { components } from "./generated";
import { readQuery } from "./readQuery";

export type NavigationRequest = components["schemas"]["NavigationRequest"];
export type NavigationOut = components["schemas"]["NavigationOut"];

export const navigationApi = {
  resolve: (research: string, body: NavigationRequest, signal?: AbortSignal) =>
    readQuery<NavigationOut>(
      `/researches/${encodeURIComponent(research)}/evidence/resolve`,
      body,
      signal,
    ),
};
