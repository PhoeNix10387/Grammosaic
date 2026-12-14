import { request } from "./client";

// These queries need a POST body but do not change the study. A lost
// response can be read again without asking the user to check for a write.
export function readQuery<T>(
  path: string,
  body: unknown,
  signal?: AbortSignal,
  decode?: (response: Response) => Promise<T>,
) {
  return request<T>(path, { method: "POST", body: JSON.stringify(body), signal, readOnly: true }, decode);
}
