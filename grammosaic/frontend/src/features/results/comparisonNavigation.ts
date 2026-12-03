import { createContext } from "react";
import type { components } from "../../shared/api/generated";

type ResultIdentity = Pick<components["schemas"]["ResultDiscussion"], "result_handle" | "input_id" | "content_result_id">;

export function comparisonResultKey(result: ResultIdentity) {
  return JSON.stringify([result.result_handle, result.input_id, result.content_result_id]);
}

/** Filled by the workbench when this exact result was opened from a comparison row. */
export const ComparisonReturnContext = createContext<
  (result: ResultIdentity) => (() => void) | undefined
>(() => undefined);
