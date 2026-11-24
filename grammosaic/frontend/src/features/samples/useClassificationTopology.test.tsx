// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { components } from "../../shared/api/generated";
import { useClassificationTopology } from "./useClassificationTopology";
import { classificationFixture } from "./__fixtures__/classification";
type S = components["schemas"];
const preparation = {
  id: "p",
  status: "ready",
  generation: 2,
  source_preparation_id: "saved",
  preparation_id: "saved",
  input: { variables: ["Y", "X"], response_variable_id: "Y" },
} as S["PreparationOut"];
const query = {
  variable_ids: ["Y", "X"],
  scope: { family_roots: null, society_areas: null },
};
const reply = (value: unknown, generation = 2) =>
  new Response(
    JSON.stringify({
      preparation_job_id: "p",
      generation,
      read_only: true,
      execution_authorized: false,
      value,
    }),
    { headers: { "Content-Type": "application/json" } },
  );
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
it("uses the formal classification reader, preserves empty language intersections, and does not read while disabled", async () => {
  const fetch = vi.fn(async (_url: unknown, init: RequestInit) => {
    const body = JSON.parse(String(init.body)),
      value = classificationFixture(body.query);
    return reply({
      ...value,
      language_ids: [],
      language_count: 0,
      unknown_language_count: 0,
      nodes: [],
      edges: [],
      display_root_ids: [],
      languages: [],
    });
  });
  vi.stubGlobal("fetch", fetch);
  const hook = renderHook(
    ({ enabled }) =>
      useClassificationTopology("r", preparation, query, enabled, []),
    { initialProps: { enabled: false } },
  );
  expect(fetch).not.toHaveBeenCalled();
  hook.rerender({ enabled: true });
  await waitFor(() => expect(hook.result.current.value).toBeTruthy());
  expect(JSON.parse(String(fetch.mock.calls[0][1].body))).toMatchObject({
    source_preparation_id: "saved",
    preparation_id: "saved",
    expected_generation: 2,
    query,
    language_ids: [],
  });
  expect(String(fetch.mock.calls[0][0])).toBe(
    "/api/researches/r/preparations/p/wide/classification",
  );
  expect(hook.result.current.value?.value.language_count).toBe(0);
});
it("rejects a different generation or requested language scope instead of showing a forest", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => reply(classificationFixture(query), 3)),
  );
  const hook = renderHook(() =>
    useClassificationTopology("r", preparation, query, true),
  );
  await waitFor(() =>
    expect(hook.result.current.error).toContain("代次不匹配"),
  );
  expect(hook.result.current.value).toBeUndefined();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      reply({ ...classificationFixture(query), language_ids: [] }),
    ),
  );
  act(() => hook.result.current.retry());
  await waitFor(() =>
    expect(hook.result.current.error).toContain("查看范围不一致"),
  );
  expect(hook.result.current.value).toBeUndefined();
});
