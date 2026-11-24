import type { components } from "./api/generated";
import type { Manifest, CardRef } from "./contracts";
import { request } from "./api/client";
export interface WorkspaceData {
  manifest: Manifest;
}
export interface EvidenceAdapter {
  load(signal?: AbortSignal): Promise<WorkspaceData>;
  measurement(
    ref: CardRef,
    signal?: AbortSignal,
  ): Promise<components["schemas"]["SourceMeasurementReading"]>;
}
export const httpAdapter: EvidenceAdapter = {
  async load(signal) {
    const manifest = await request<Manifest>("/evidence/manifest", { signal });
    return { manifest };
  },
  measurement(ref, signal) {
    return request<components["schemas"]["SourceMeasurementReading"]>(
      "/measurements/" + encodeURIComponent(ref.id),
      { signal },
    );
  },
};
