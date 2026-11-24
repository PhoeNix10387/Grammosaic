import type { components } from "./generated";
import { request } from "./client";

type S = components["schemas"];
const base = (research: string) =>
  `/researches/${encodeURIComponent(research)}/inclusions`;
const post = <T>(path: string, body: unknown, signal?: AbortSignal) =>
  request<T>(path, { method: "POST", body: JSON.stringify(body), signal });

export const inclusions = {
  result: (
    research: string,
    job: string,
    body: S["InclusionRead"],
    signal?: AbortSignal,
  ) =>
    post<S["OwnedInclusion"]>(
      `${base(research)}/${encodeURIComponent(job)}/result`,
      body,
      signal,
    ),
  members: (
    research: string,
    job: string,
    body: S["InclusionMembersRequest"],
    signal?: AbortSignal,
  ) =>
    post<S["OwnedInclusionMembers"]>(
      `${base(research)}/${encodeURIComponent(job)}/members`,
      body,
      signal,
    ),
  source: (
    research: string,
    job: string,
    body: S["InclusionSourceRequest"],
    signal?: AbortSignal,
  ) =>
    post<S["OwnedInclusionSource"]>(
      `${base(research)}/${encodeURIComponent(job)}/source`,
      body,
      signal,
    ),
  predictive: (
    research: string,
    job: string,
    body: S["InclusionPredictiveRequest"],
    signal?: AbortSignal,
  ) =>
    post<S["OwnedInclusionPredictive"]>(
      `${base(research)}/${encodeURIComponent(job)}/predictive`,
      body,
      signal,
    ),
};
