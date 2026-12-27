import { request } from "./client";
import type { components } from "./generated";

type S = components["schemas"];
export type ListPage = S["MemberListPage"];
export type ListSummary = S["MemberListSummary"];
export type ListRule = S["SelectionRule"];
export type RuleFields = S["RuleFields"];

export function memberLists(research: string) {
  const url = `/researches/${encodeURIComponent(research)}/member-lists`;
  return {
    all: (signal: AbortSignal) => request<ListSummary[]>(url, { signal }),
    read: (ref: string, signal: AbortSignal) =>
      request<ListPage>(url + "/" + encodeURIComponent(ref), { signal }),
    fields: (ref: string, signal: AbortSignal) =>
      request<RuleFields>(
        url + "/rule-fields?sample_ref=" + encodeURIComponent(ref),
        { signal },
      ),
    save: (body: S["KeepMemberList"]) =>
      request<ListPage>(url, { method: "POST", body: JSON.stringify(body) }),
    reapply: (body: S["ReapplyMemberList"]) =>
      request<ListPage>(url + "/reapply", {
        method: "POST",
        body: JSON.stringify(body),
      }),
  };
}
