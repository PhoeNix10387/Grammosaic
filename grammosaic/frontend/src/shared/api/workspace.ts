import type { components } from "./generated";
import { request } from "./client";
import { readQuery } from "./readQuery";

type S = components["schemas"];
export type ReductionFit = S["ReductionFit"];
export type ReductionSummary = S["ReductionSummary"];
export type TransformRequest = S["TransformDraft"];
export type TransformSummary = S["TransformSummary"];
export type Measurement = S["Measurement"];
export type Material = S["Material"];
export type LiteratureMaterial = S["LiteratureMaterial"];
export type AddLiterature = S["AddLiterature"];
export type ResearchAnalysis = S["ResearchAnalysis"];
export type InquiryOverview = S["InquiryOverview"];
export type InquiryItem = S["InquiryItem"];
export type InquiryContent = InquiryItem["content"];
export type ResearchPath = S["ResearchPath"];
export type Activity = S["Activity"];
export type ActivitySourceKind = S["ActivitySourceRef"]["kind"];
export type HistorySource = S["HistoryReadingSource"];
export type HistoryReading = S["HistoryReading"];
export type HistoryTurn = S["HistoryTurn"];
export type TurnNote = S["TurnNote"];
export type HistoryQuery = {
  activity_id?: string;
  query?: string;
  after?: string;
  before?: string;
  offset?: number;
  limit?: number;
};
export type ReportDelivery = S["ReportDelivery"];
export type ResearchDelivery = ReportDelivery | S["ReplyDelivery"];
export type PathTarget = S["PathTarget"];
export type PathNode = S["PathNode"];
export type PathEdge = S["PathEdge"];
export type ResearchTrial = S["ResearchTrial"];
export type ExplorationQuery = S["ExplorationQuery"];
export type ResearchExplorationQuery = S["ResearchExplorationQuery"];
export type ExplorationResult = S["ExplorationResult"];
export type ResearchObjectReference = NonNullable<
  S["StartTask"]["references"]
>[number];

const root = (research: string) =>
  `/researches/${encodeURIComponent(research)}`;
const post = <T>(path: string, body: unknown) =>
  request<T>(path, { method: "POST", body: JSON.stringify(body) });
export const workspaceApi = {
  materialReadings: (research: string, references: S["ContentReference"][], signal?: AbortSignal) =>
    request<S["MaterialReadingSummary"][]>(`${root(research)}/materials/readings`, {
      method: "POST", body: JSON.stringify(references), signal, readOnly:true,
    }),
  activityWork: (research: string, signal?: AbortSignal) =>
    request<S["ActivityWorkCatalog"]>(`${root(research)}/history/work`, { signal }),
  saveInquiry: (research: string, body: S["SaveInquiry"]) =>
    post<InquiryItem>(`${root(research)}/inquiry`, body),
  inquiryVersions: (research: string, subject: string, signal?: AbortSignal) =>
    request<InquiryItem[]>(`${root(research)}/inquiry/${encodeURIComponent(subject)}/versions`, { signal }),
  history: (research: string, query: HistoryQuery = {}, signal?: AbortSignal) => {
    const params = new URLSearchParams();
    Object.entries(query).forEach(([key, value]) => {
      if (value !== undefined && value !== "") params.set(key, String(value));
    });
    return request<HistoryReading>(`${root(research)}/history?${params}`, { signal });
  },
  historyTurns: (research: string, query: Omit<HistoryQuery, "activity_id"> & { question_id?: string } = {}, signal?: AbortSignal) => {
    const params = new URLSearchParams();
    Object.entries(query).forEach(([key, value]) => {
      if (value !== undefined && value !== "") params.set(key, String(value));
    });
    return request<S["HistoryTurns"]>(`${root(research)}/history/turns?${params}`, { signal });
  },
  historySource: (research: string, kind: ActivitySourceKind, id: string, signal?: AbortSignal) =>
    request<Record<string, unknown>>(
      kind === "message"
        ? `${root(research)}/history/messages/${encodeURIComponent(id)}`
        : `${root(research)}/activities/sources/${encodeURIComponent(kind)}/${encodeURIComponent(id)}`,
      { signal },
    ),
  delivery: (research: string, signal?: AbortSignal) =>
    request<ResearchDelivery | null>(`${root(research)}/delivery`, { signal }),
  analyses: (research: string, signal?: AbortSignal) =>
    request<ResearchAnalysis[]>(`${root(research)}/analyses`, { signal }),
  saveAnalysis: (research: string, body: S["SaveAnalysis"], id?: string) =>
    request<ResearchAnalysis>(
      `${root(research)}/analyses${id ? `/${encodeURIComponent(id)}` : ""}`,
      {
        method: id ? "PATCH" : "POST",
        body: JSON.stringify(body),
      },
    ),
  scopeMaterials: (research: string, body: S["ScopeMaterials"]) =>
    post<S["ScopedMaterialsOut"]>(`${root(research)}/materials/scope`, body),
  selectMaterialCategories: (research: string, body: S["SelectMaterialCategories"]) =>
    post<S["ScopedMaterialsOut"]>(`${root(research)}/materials/categories`, body),
  materialScopeOptions: (research: string, signal?: AbortSignal) =>
    request<{
      nodes: { id: string; name: string; parent_id: string | null }[];
      areas: string[];
    }>(`${root(research)}/material-scope-options`, { signal }),
  addLiterature: (research: string, body: AddLiterature) =>
    post<S["ResearchOut"]>(`${root(research)}/literature`, body),
  removeLiterature: (research: string, work: string) =>
    request<S["ResearchOut"]>(
      `${root(research)}/literature/${encodeURIComponent(work)}`,
      {
        method: "DELETE",
      },
    ),
  readReference: (
    research: string,
    reference: ResearchObjectReference,
    signal?: AbortSignal,
  ) =>
    readQuery<S["TaskOut"]["references"][number]>(
      `${root(research)}/references/read`,
      reference,
      signal,
    ),
  reduction: (research: string, id: string, signal?: AbortSignal) =>
    request<ReductionFit>(
      `${root(research)}/reductions/${encodeURIComponent(id)}`,
      { signal },
    ),
  transformMaterials: (research: string, body: S["TransformMaterials"]) =>
    post<S["SavedTransformOut"] | S["SavedReductionOut"]>(`${root(research)}/materials/transform`, body),
  selectMaterialReductionComponents: (research: string, id: string, body: S["SelectMaterialReductionComponents"]) =>
    post<S["ReductionMaterialsOut"]>(`${root(research)}/reductions/${encodeURIComponent(id)}/materials`, body),
  transformProduct: (
    research: string,
    variable: string,
    signal?: AbortSignal,
  ) =>
    request<S["TransformProduct"]>(
      `${root(research)}/transforms/${encodeURIComponent(variable)}`,
      { signal },
    ),
  transformComparison: (
    research: string,
    variable: string,
    signal?: AbortSignal,
  ) =>
    request<S["TransformComparison"]>(
      `${root(research)}/transforms/${encodeURIComponent(variable)}/comparison`,
      { signal },
    ),
  saveTrialMaterials: (research: string, body: S["SaveTrialMaterials"]) =>
    post<S["ResearchOut"]>(`${root(research)}/trial/save-materials`, body),
  discardTrial: (research: string, body: S["DiscardResearchTrial"]) =>
    post<S["ResearchOut"]>(`${root(research)}/trial/discard`, body),
  add: (research: string, measurements: Measurement[]) =>
    post<S["ResearchOut"]>(`${root(research)}/bag`, {
      variables: measurements,
      restore_excluded: false,
    }),
  remove: (research: string, variable: string) =>
    request<S["ResearchOut"]>(
      `${root(research)}/bag/${encodeURIComponent(variable)}`,
      { method: "DELETE" },
    ),
  renameMaterial: (
    research: string,
    material: string,
    body: S["RenameMaterial"],
  ) =>
    request<S["ResearchOut"]>(
      `${root(research)}/materials/${encodeURIComponent(material)}`,
      {
        method: "PATCH",
        body: JSON.stringify(body),
      },
    ),
  exclude: (research: string, body: S["ExcludeResearchObject"]) =>
    post<S["ResearchOut"]>(`${root(research)}/exclusions`, body),
  restoreExclusion: (
    research: string,
    kind: "material" | "measurement",
    id: string,
    operation_id: string,
  ) =>
    request<S["ResearchOut"]>(
      `${root(research)}/exclusions/${kind}/${encodeURIComponent(id)}`,
      {
        method: "DELETE",
        body: JSON.stringify({ operation_id }),
      },
    ),
  collectMaterials: (research: string, material_ids: string[]) =>
    post<S["ResearchOut"]>(`${root(research)}/bag`, {
      material_ids,
      restore_excluded: false,
    }),
  explore: (
    research: string,
    query: ResearchExplorationQuery,
    signal?: AbortSignal,
  ) =>
    readQuery<ExplorationResult>(`${root(research)}/exploration/read`, query, signal),
  exploreMap: (
    research: string,
    query: ResearchExplorationQuery,
    signal?: AbortSignal,
  ) =>
    readQuery<ExplorationResult>(`${root(research)}/exploration/map`, query, signal),
  saveExploration: (research: string, query: ResearchExplorationQuery) =>
    request<S["ResearchOut"]>(`${root(research)}/exploration`, {
      method: "PUT",
      body: JSON.stringify({ query }),
    }),
};
