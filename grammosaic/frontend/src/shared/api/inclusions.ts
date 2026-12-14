import type { components } from "./generated";
import { readQuery } from "./readQuery";

type S = components["schemas"];
const base = (research: string) =>
  `/researches/${encodeURIComponent(research)}/inclusions`;

export const inclusions = {
  result: (
    research: string,
    job: string,
    body: S["InclusionRead"],
    signal?: AbortSignal,
  ) =>
    readQuery<S["OwnedInclusion"]>(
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
    readQuery<S["OwnedInclusionMembers"]>(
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
    readQuery<S["OwnedInclusionSource"]>(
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
    readQuery<S["OwnedInclusionPredictive"]>(
      `${base(research)}/${encodeURIComponent(job)}/predictive`,
      body,
      signal,
    ),
};
