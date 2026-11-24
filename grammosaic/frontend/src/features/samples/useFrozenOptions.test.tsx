// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "../../shared/api/generated";
import { useFrozenOptions } from "./useFrozenOptions";
const preparation = {
  id: "p",
  status: "ready",
  generation: 2,
  source_preparation_id: "original",
  preparation_id: "original",
  input: { variables: ["Y", "X"] },
} as components["schemas"]["PreparationOut"];
const response = (generation = 2) =>
  new Response(
    JSON.stringify({
      preparation_job_id: "p",
      generation,
      read_only: true,
      execution_authorized: false,
      value: {
        codes: [{ variable_id: "Y", code_id: "present", label: "present" }],
        groups: [],
      },
      measurements: [],
    }),
    { headers: { "Content-Type": "application/json" } },
  );
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
it("reads once for a stable owned preparation and rejects a changed generation", async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(response())
    .mockResolvedValueOnce(response(3));
  vi.stubGlobal("fetch", fetch);
  const hook = renderHook(() => useFrozenOptions("r", preparation));
  expect(hook.result.current.loading).toBe(true);
  await waitFor(() =>
    expect(hook.result.current.options?.codes[0].label).toBe("present"),
  );
  hook.rerender();
  expect(fetch).toHaveBeenCalledOnce();
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({
    source_preparation_id: "original",
    preparation_id: "original",
    expected_generation: 2,
    variable_ids: ["Y", "X"],
  });
  act(() => hook.result.current.retry());
  await waitFor(() =>
    expect(hook.result.current.error).toContain("身份或代次不匹配"),
  );
  expect(hook.result.current.options).toBeUndefined();
});
it("keeps public failure reasons visible and retries the same original read", async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          detail: "冻结读取未完成，请检查返回的原因。",
          code: "frozen_asset_changed",
          issues: [{ message: "冻结身份、状态或资源不匹配，请检查原准备。" }],
        }),
        { status: 409 },
      ),
    )
    .mockResolvedValueOnce(response());
  vi.stubGlobal("fetch", fetch);
  const hook = renderHook(() => useFrozenOptions("r", preparation));
  await waitFor(() =>
    expect(hook.result.current.error).toContain("请检查原准备"),
  );
  expect(hook.result.current.error).toContain("frozen_asset_changed");
  act(() => hook.result.current.retry());
  await waitFor(() => expect(hook.result.current.options).toBeTruthy());
  expect(fetch.mock.calls[1][1].body).toEqual(fetch.mock.calls[0][1].body);
});
it("does not read options for queued preparation", () => {
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  const hook = renderHook(() =>
    useFrozenOptions("r", { ...preparation, status: "queued" }),
  );
  expect(hook.result.current.loading).toBe(false);
  expect(hook.result.current.options).toBeUndefined();
  expect(fetch).not.toHaveBeenCalled();
});
