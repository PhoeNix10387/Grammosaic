import type { components, operations } from "./generated";
import { request } from "./client";

type Schema = components["schemas"];
export type ResearchActionContext = Schema["ActionContext"];
export type ResearchQuestion = Schema["QuestionOut"];
export type ResearchChoice = Schema["ChoiceOut"];
export type ResearchActionReceipt = Schema["ActionReceipt"];
export type ResearchActionState = Schema["ActionState"];
export type ResearchActionJob = Schema["JobOut"] | Schema["PreparationOut"];
export type ResearchActionValue =
  operations["operation_api_researches__research_id__actions_operations__operation_id__get"]["responses"][200]["content"]["application/json"];

const root = (research: string) =>
  `/researches/${encodeURIComponent(research)}/actions`;
const post = <T>(
  research: string,
  path: string,
  body: unknown,
  signal?: AbortSignal,
) =>
  request<T>(`${root(research)}/${path}`, {
    method: "POST",
    body: JSON.stringify(body),
    signal,
  });

export const researchActionsApi = {
  questions: (research: string, signal?: AbortSignal) =>
    request<ResearchQuestion[]>(`${root(research)}/questions`, { signal }),
  context: (
    research: string,
    body: ResearchActionContext,
    signal?: AbortSignal,
  ) => post<ResearchActionState>(research, "context", body, signal),
  operation: (research: string, operation: string, signal?: AbortSignal) =>
    request<ResearchActionValue>(
      `${root(research)}/operations/${encodeURIComponent(operation)}`,
      { signal },
    ),
  reply: (research: string, body: Schema["UserChoice"], signal?: AbortSignal) =>
    post<ResearchChoice>(research, "choices", body, signal),
  stop: (
    research: string,
    body: Schema["StopResearchJob"],
    signal?: AbortSignal,
  ) => post<ResearchActionJob>(research, "stop", body, signal),
  job: (research: string, id: string, signal?: AbortSignal) =>
    request<ResearchActionJob>(
      `${root(research)}/jobs/${encodeURIComponent(id)}`,
      { signal },
    ),
};
