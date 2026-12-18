import { afterEach, expect, it, vi } from "vitest";
import { operationId, request } from "./client";
import { workspaceApi } from "./workspace";

afterEach(() => vi.unstubAllGlobals());

it("distinguishes an expired workbench from a rejected login without replaying a write", async () => {
  const dispatchEvent = vi.fn();
  vi.stubGlobal("window", { dispatchEvent });
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({detail: "Authentication required"}, {status: 401}))
    .mockResolvedValueOnce(Response.json({detail: "Authentication required"}, {status: 401}))
    .mockResolvedValueOnce(Response.json({detail: "用户名或密码不正确"}, {status: 401}));
  vi.stubGlobal("fetch", fetch);
  await expect(request("/researches/r/tasks")).rejects.toMatchObject({
    status: 401, message: "会话已过期，请重新登录。",
  });
  await expect(request("/researches/r", {method: "PATCH"})).rejects.toMatchObject({
    status: 401, message: expect.stringContaining("核对操作结果"),
  });
  await expect(request("/auth/login", {method: "POST"})).rejects.toMatchObject({
    status: 401, message: "用户名或密码不正确",
  });
  expect(fetch).toHaveBeenCalledTimes(3);
  expect(dispatchEvent.mock.calls.map(([e]) => e.type)).toEqual(["session-expired", "session-expired"]);
});

it("lets a researcher retry a map query without implying a change to the study", async () => {
  const fetch = vi.fn()
    .mockRejectedValueOnce(new TypeError("Failed to fetch"))
    .mockResolvedValueOnce(new Response(null, { status: 502 }))
    .mockRejectedValueOnce(new TypeError("Failed to fetch"));
  vi.stubGlobal("fetch", fetch);
  const query = { variables: ["a", "b"], offset: 0, limit: 100 };
  const { signal } = new AbortController();
  await expect(workspaceApi.exploreMap("r", query, signal)).rejects.toMatchObject({
    message: "网络连接中断，请检查连接后重试。",
  });
  expect(fetch.mock.calls[0][1]).toMatchObject({ method: "POST", body: JSON.stringify(query) });
  expect(fetch.mock.calls[0][1].signal).toBe(signal);
  await expect(workspaceApi.explore("r", query)).rejects.toMatchObject({
    message: "暂时无法连接服务，请稍后重试。",
  });
  await expect(workspaceApi.saveExploration("r", query)).rejects.toMatchObject({
    message: expect.stringContaining("尚未确认请求结果"),
  });
});

it("distinguishes failed reads from unconfirmed writes through an unavailable proxy", async () => {
  vi.stubGlobal("fetch", vi.fn(async () =>
    new Response("Bad Gateway", {status: 502, statusText: "Bad Gateway"})));
  await expect(request("/researches")).rejects.toMatchObject({
    status: 502, message: "暂时无法连接服务，请稍后重试。",
  });
  await expect(request("/researches", {method: "POST"})).rejects.toMatchObject({
    status: 502, message: expect.stringContaining("操作结果尚未确认"),
  });
});

it("keeps a specific service explanation even on a 503", async () => {
  vi.stubGlobal("fetch", vi.fn(async () =>
    Response.json({detail: "工作台正在维护。", code: "maintenance"}, {status: 503})));
  await expect(request("/researches")).rejects.toMatchObject({
    status: 503, code: "maintenance", message: "工作台正在维护。",
  });
});

it("explains native request timeouts without exposing the browser message", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockRejectedValue(new DOMException("signal timed out", "TimeoutError")),
  );
  await expect(
    request("/researches/r", { method: "DELETE" }),
  ).rejects.toMatchObject({
    status: 0,
    code: "request_timeout",
    message: "请求超时，尚未确认操作结果，请检查后重试。",
  });
});

it("describes a failed read without suggesting that pending edits were saved", async () => {
  const fetch = vi.fn()
    .mockRejectedValueOnce(new DOMException("signal timed out", "TimeoutError"))
    .mockRejectedValueOnce(new TypeError("Failed to fetch"));
  vi.stubGlobal("fetch", fetch);
  await expect(request("/researches/r/files/f/preview")).rejects.toMatchObject({
    code: "request_timeout", message: "读取超时，请重试。",
  });
  await expect(request("/researches/r/files/f/preview")).rejects.toMatchObject({
    status: 0, message: "网络连接中断，请检查连接后重试。",
  });
});

it("preserves explicit cancellation as AbortError", async () => {
  const controller = new AbortController();
  controller.abort();
  const error = new DOMException("cancelled", "AbortError");
  const fetch = vi.fn().mockRejectedValue(error);
  vi.stubGlobal("fetch", fetch);
  await expect(
    request("/researches", { signal: controller.signal }),
  ).rejects.toBe(error);
  expect(fetch.mock.calls[0][1].signal).toBe(controller.signal);
});

it("preserves the host's public refusal code without interpreting scientific issues", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          detail: "Frozen binding changed",
          code: "data_asset_changed",
        }),
        { status: 409, headers: { "Content-Type": "application/json" } },
      ),
    ),
  );
  await expect(
    request("/researches/r/samples/read"),
  ).rejects.toMatchObject({
    status: 409,
    message: "Frozen binding changed",
    code: "data_asset_changed",
  });
});

it("uses native UUIDs when available", () => {
  const randomUUID = vi.fn(() => "native-operation-id");
  vi.stubGlobal("crypto", { randomUUID });
  expect(operationId()).toBe("native-operation-id");
});

it("generates independent RFC 4122 v4 IDs on HTTP origins without randomUUID", () => {
  const getRandomValues = globalThis.crypto.getRandomValues.bind(
    globalThis.crypto,
  );
  vi.stubGlobal("crypto", { getRandomValues });
  const ids = Array.from({ length: 100 }, operationId);
  for (const id of ids)
    expect(id).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
    );
  expect(new Set(ids).size).toBe(ids.length);
});
