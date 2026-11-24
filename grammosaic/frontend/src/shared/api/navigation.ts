import type { components } from "./generated";
import { request } from "./client";

export type NavigationRequest = components["schemas"]["NavigationRequest"];
export type NavigationOut = components["schemas"]["NavigationOut"];

export const navigationApi = {
  resolve: (research: string, body: NavigationRequest, signal?: AbortSignal) =>
    request<NavigationOut>(
      `/researches/${encodeURIComponent(research)}/evidence/resolve`,
      {
        method: "POST",
        body: JSON.stringify(body),
        signal,
      },
    ),
};
