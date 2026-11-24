import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../../shared/api/client";
import { frozenRead, frozenReviewApi } from "../../shared/api/frozenReviews";
import type { components } from "../../shared/api/generated";

type Schema = components["schemas"];
type Preparation = Schema["PreparationOut"];
type Binding = Schema["FrozenBinding"];

export function checkFrozenIdentity(
  preparation: Preparation,
  owned: {
    preparation_job_id: string;
    generation: number;
    read_only: true;
    execution_authorized: false;
  },
  binding?: Binding,
) {
  if (
    owned.preparation_job_id !== preparation.id ||
    owned.generation !== preparation.generation ||
    owned.read_only !== true ||
    owned.execution_authorized !== false ||
    (binding &&
      binding.source_preparation_id !== preparation.source_preparation_id)
  )
    throw new ApiError(409, "冻结读取身份或代次不匹配，请重新读取原准备。");
  const expected = preparation.frozen_binding;
  if (
    binding &&
    ((preparation.population_id &&
      binding.population_id !== preparation.population_id) ||
      (preparation.matching_id &&
        binding.matching_id !== preparation.matching_id) ||
      (preparation.catalog_context_id &&
        binding.catalog_context_id !== preparation.catalog_context_id))
  )
    throw new ApiError(409, "冻结读取与原内容绑定不匹配，请重新读取原准备。");
  if (binding && expected) {
    for (const field of [
      "source_version",
      "population_id",
      "matching_id",
      "catalog_context_id",
      "actual_society_collection_id",
    ] as const) {
      if ((binding[field] ?? null) !== (expected[field] ?? null))
        throw new ApiError(
          409,
          "冻结读取与原内容绑定不匹配，请重新读取原准备。",
        );
    }
  }
}

export function useFrozenOptions(
  researchId: string,
  preparation: Preparation | undefined,
  variableIds?: string[],
) {
  const [state, setState] = useState<{
    key: string;
    options?: Schema["PreparationOptions"];
    measurements?: Schema["FrozenMeasurementOption"][];
    loading: boolean;
    error: string;
  }>({ key: "", loading: false, error: "" });
  const generation = useRef(0);
  const inFlight = useRef(false);
  const [reload, setReload] = useState(0);
  const retry = useCallback(() => {
    if (inFlight.current) return;
    inFlight.current = true;
    setReload((value) => value + 1);
  }, []);
  const variables = variableIds ?? preparation?.input.variables ?? [];
  const key = JSON.stringify([
    researchId,
    preparation?.id,
    preparation?.generation,
    preparation?.status,
    preparation?.frozen_binding_state,
    preparation?.source_preparation_id,
    preparation?.preparation_id,
    preparation?.frozen_binding,
    variables,
    reload,
  ]);

  useEffect(() => {
    const g = ++generation.current;
    const abort = new AbortController();
    if (preparation?.status !== "ready" || !preparation.source_preparation_id) {
      inFlight.current = false;
      setState({ key, loading: false, error: "" });
      return;
    }
    inFlight.current = true;
    setState({ key, loading: true, error: "" });
    void frozenReviewApi
      .options(
        researchId,
        preparation.id,
        {
          ...frozenRead(preparation),
          variable_ids: variables,
        },
        abort.signal,
      )
      .then((response) => {
        checkFrozenIdentity(preparation, response, response.value.binding);
        if (!abort.signal.aborted && g === generation.current)
          setState({
            key,
            options: response.value,
            measurements: response.measurements ?? [],
            loading: false,
            error: "",
          });
      })
      .catch((error: unknown) => {
        if (!abort.signal.aborted && g === generation.current)
          setState({
            key,
            loading: false,
            error:
              error instanceof ApiError
                ? [
                    error.message,
                    ...(error.issues ?? []).map((issue) => issue.message),
                    error.code ? `原因：${error.code}` : "",
                  ]
                    .filter(Boolean)
                    .join(" ")
                : "冻结选项读取失败，请重试。",
          });
      })
      .finally(() => {
        if (g === generation.current) inFlight.current = false;
      });
    return () => {
      abort.abort();
      generation.current++;
      inFlight.current = false;
    };
    // key binds the complete owned identity and the requested variable list.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  return {
    ...(state.key === key
      ? state
      : {
          key,
          loading:
            preparation?.status === "ready" &&
            !!preparation.source_preparation_id,
          error: "",
          options: undefined,
        }),
    retry,
  };
}
