import { afterEach, expect, it, vi } from "vitest";
import { researchActionsApi } from "./researchActions";

afterEach(() => vi.unstubAllGlobals());

function transport() {
  const value = { id: "saved-response" };
  const fetch = vi.fn().mockImplementation(
    async () =>
      new Response(JSON.stringify(value), {
        headers: { "Content-Type": "application/json" },
      }),
  );
  vi.stubGlobal("fetch", fetch);
  return { fetch, value };
}

it("posts context to the public HTTP route with one API prefix", async () => {
  const { fetch, value } = transport();
  const body = { task_id: "task", generation: 3 };
  const controller = new AbortController();
  expect(
    await researchActionsApi.context(
      "research/with space",
      body,
      controller.signal,
    ),
  ).toEqual(value);
  expect(fetch).toHaveBeenCalledWith(
    "/api/researches/research%2Fwith%20space/actions/context",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify(body),
      credentials: "same-origin",
      signal: controller.signal,
    }),
  );
});

it.each([
  [
    "operation recovery",
    "operations/op%2Fid",
    () => researchActionsApi.operation("r", "op/id"),
  ],
  ["live job", "jobs/job%2Fid", () => researchActionsApi.job("r", "job/id")],
] as const)("reads %s through the public route", async (_name, path, read) => {
  const { fetch, value } = transport();
  expect(await read()).toEqual(value);
  expect(fetch).toHaveBeenCalledWith(
    `/api/researches/r/actions/${path}`,
    expect.objectContaining({ credentials: "same-origin" }),
  );
});

it("preserves the user's original free reply and operation ID", async () => {
  const { fetch } = transport();
  const body = {
    operation_id: "original-operation",
    question_id: "original-question",
    outcome: "free_text" as const,
    text: "  请先说明原分母。\n再讨论模型选择。  ",
  };
  await researchActionsApi.reply("r", body);
  expect(fetch).toHaveBeenCalledWith(
    "/api/researches/r/actions/choices",
    expect.objectContaining({ method: "POST", body: JSON.stringify(body) }),
  );
});
