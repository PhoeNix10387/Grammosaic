import type { components } from "./generated";
export type Research = components["schemas"]["ResearchOut"];
export type ResearchSummary = components["schemas"]["ResearchSummary"];
export type Revision = components["schemas"]["RevisionOut"];
export type Proposal = components["schemas"]["ProposalOut"];
export type ViewState = components["schemas"]["ViewState"];
export type User = components["schemas"]["UserOut"];
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code?: string,
    public collections?: components["schemas"]["Collection"][],
  ) {
    super(message);
  }
}
export async function request<T>(
  path: string,
  { readOnly, ...init }: RequestInit & { readOnly?: true } = {},
  decode?: (response: Response) => Promise<T>,
): Promise<T> {
  const readsOnly = readOnly || ["GET", "HEAD"].includes((init.method ?? "GET").toUpperCase());
  const response = await fetch("/api" + path, {
    ...init,
    signal: init.signal ?? AbortSignal.timeout(30000),
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...init.headers },
  }).catch((error: unknown) => {
    if (error instanceof Error && error.name === "TimeoutError")
      throw new ApiError(
        0,
        readsOnly ? "读取超时，请重试。" : "请求超时，尚未确认操作结果，请检查后重试。",
        "request_timeout",
      );
    if (error instanceof TypeError)
      throw new ApiError(0, readsOnly ? "网络连接中断，请检查连接后重试。" : "网络连接中断，尚未确认请求结果。");
    throw error;
  });
  if (response.status === 304 && decode && new Headers(init.headers).has("If-None-Match"))
    return decode(response);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    if (response.status === 401 && !path.startsWith("/auth/")) {
      window.dispatchEvent(new Event("session-expired"));
      throw new ApiError(401, readsOnly
        ? "会话已过期，请重新登录。"
        : "会话已过期，请重新登录后核对操作结果。", body?.code);
    }
    const gatewayError = [502, 503, 504].includes(response.status);
    const fallback = gatewayError
      ? readsOnly
        ? "暂时无法连接服务，请稍后重试。"
        : "与服务的连接中断，操作结果尚未确认，请先检查当前进度。"
      : "服务器未能完成请求。";
    throw new ApiError(
      response.status,
      typeof body?.detail === "string" ? body.detail : fallback,
      typeof body?.code === "string" ? body.code : undefined,
      Array.isArray(body?.collections) ? body.collections : undefined,
    );
  }
  return response.status === 204
    ? (undefined as T)
    : decode
      ? await decode(response)
      : await response.json();
}
export function operationId(): string {
  if (typeof globalThis.crypto.randomUUID === "function")
    return globalThis.crypto.randomUUID();
  // Internal HTTP origins lack randomUUID; getRandomValues remains available.
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (value) => value.toString(16).padStart(2, "0"));
  return [
    hex.slice(0, 4),
    hex.slice(4, 6),
    hex.slice(6, 8),
    hex.slice(8, 10),
    hex.slice(10),
  ]
    .map((part) => part.join(""))
    .join("-");
}
