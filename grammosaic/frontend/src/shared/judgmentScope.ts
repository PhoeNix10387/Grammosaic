import type { MemoryEntry } from "./api/memory";

type Use = NonNullable<MemoryEntry["question_uses"]>[number];

export function judgmentScope(use?: Pick<Use, "status" | "scope_basis" | "scope_limit">) {
  if (use?.status !== "current") return;
  if (use.scope_basis === "current") return "按当前条件解读";
  if (use.scope_basis === "frozen") return use.scope_limit ? "仅按原条件解读" : "仅限原始范围";
}

export function judgmentUseLabel(use: Pick<Use, "status" | "scope_basis" | "scope_limit">) {
  if (use.status === "history") return "仅作历史记录";
  if (use.status === "pending") return "需复核";
  return ["仍可沿用", judgmentScope(use)].filter(Boolean).join("　");
}
