import type { components } from "./generated";
import { request } from "./client";

type S = components["schemas"];
const base = (research: string, job: string) =>
  `/researches/${encodeURIComponent(research)}/preparations/${encodeURIComponent(job)}`;
const post = <T>(path: string, body: unknown, signal?: AbortSignal) =>
  request<T>(path, { method: "POST", body: JSON.stringify(body), signal });

export const wide = {
  measurement: (
    research: string,
    job: string,
    body: S["WideMeasurementRequest"],
    signal?: AbortSignal,
  ) =>
    post<S["OwnedWideMeasurement"]>(
      base(research, job) + "/wide/measurement",
      body,
      signal,
    ),
  overview: (
    research: string,
    job: string,
    body: S["WideSummaryRequest"],
    signal?: AbortSignal,
  ) =>
    post<S["OwnedWideOverview"]>(
      base(research, job) + "/wide/overview",
      body,
      signal,
    ),
  classification: (
    research: string,
    job: string,
    body: S["ClassificationRequest"],
    signal?: AbortSignal,
  ) =>
    post<S["OwnedClassificationTopology"]>(
      base(research, job) + "/wide/classification",
      body,
      signal,
    ),
  exportCsv: (
    research: string,
    job: string,
    body: S["WideRead"],
    signal?: AbortSignal,
  ) =>
    request<Blob>(
      base(research, job) + "/wide/export",
      { method: "POST", body: JSON.stringify(body), signal },
      (response) => response.blob(),
    ),
  availability: (
    research: string,
    job: string,
    body: S["WideRead"],
    signal?: AbortSignal,
  ) =>
    post<S["OwnedAvailability"]>(
      base(research, job) + "/availability",
      body,
      signal,
    ),
  schema: (
    research: string,
    job: string,
    body: S["WideRead"],
    signal?: AbortSignal,
  ) =>
    post<S["OwnedWideSchema"]>(
      base(research, job) + "/wide/schema",
      body,
      signal,
    ),
  summary: (
    research: string,
    job: string,
    body: S["WideSummaryRequest"],
    signal?: AbortSignal,
  ) =>
    post<S["OwnedWideSummary"]>(
      base(research, job) + "/wide/summary",
      body,
      signal,
    ),
  page: (
    research: string,
    job: string,
    body: S["WidePageRequest-Input"],
    signal?: AbortSignal,
  ) =>
    post<S["OwnedWidePage"]>(base(research, job) + "/wide/page", body, signal),
};
