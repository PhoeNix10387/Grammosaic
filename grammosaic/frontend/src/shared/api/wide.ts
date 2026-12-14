import type { components } from "./generated";
import { readQuery } from "./readQuery";

type S = components["schemas"];
const base = (research: string, job: string) =>
  `/researches/${encodeURIComponent(research)}/preparations/${encodeURIComponent(job)}`;

export const wide = {
  measurement: (
    research: string,
    job: string,
    body: S["WideMeasurementRequest"],
    signal?: AbortSignal,
  ) =>
    readQuery<S["OwnedWideMeasurement"]>(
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
    readQuery<S["OwnedWideOverview"]>(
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
    readQuery<S["OwnedClassificationTopology"]>(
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
    readQuery<Blob>(
      base(research, job) + "/wide/export",
      body,
      signal,
      (response) => response.blob(),
    ),
  availability: (
    research: string,
    job: string,
    body: S["WideRead"],
    signal?: AbortSignal,
  ) =>
    readQuery<S["OwnedAvailability"]>(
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
    readQuery<S["OwnedWideSchema"]>(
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
    readQuery<S["OwnedWideSummary"]>(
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
    readQuery<S["OwnedWidePage"]>(base(research, job) + "/wide/page", body, signal),
};
