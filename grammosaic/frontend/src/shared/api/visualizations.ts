import type { components } from "./generated";
import { request } from "./client";
type S = components["schemas"];
export type VisualizationSummary = S["VisualizationSummary"];
export type Visualization = S["Visualization"];
export type VisualizationDrawing = S["VisualizationDrawing"];
export type VisualizationPlotData = S["VisualizationPlotData"];
export type DomainView = VisualizationSummary["view"];
export type VisualizationReference = S["VisualizationReference"];
export type VisualizationSnapshot = S["VisualizationSnapshot"];
const root = (research: string) =>
  `/researches/${encodeURIComponent(research)}/visualizations`;
export const visualizationsApi = {
  list: (research: string, signal?: AbortSignal) =>
    request<VisualizationSummary[]>(root(research), { signal }),
  read: (research: string, id: string, signal?: AbortSignal) =>
    request<VisualizationDrawing>(
      `${root(research)}/${encodeURIComponent(id)}`,
      {
        signal,
      },
    ),
  observations: (
    research: string,
    id: string,
    objectKey: string,
    signal?: AbortSignal,
  ) =>
    request<S["ExplorationObservation"][]>(
      `${root(research)}/${encodeURIComponent(id)}/observations?${new URLSearchParams({ object_key: objectKey })}`,
      { signal },
    ),
};
