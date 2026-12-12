import { expect, it } from "vitest";
import type { Research } from "../shared/api/client";
import type { CodeRunSummary } from "../shared/api/code";
import { analysisPageTitles } from "./workPageTitles";

it("labels repeated questions by saved work and keeps distinct short titles", () => {
  const title = "两组语言的介词位置有差异吗？";
  const analyses = ["a", "b", "c", "d", "e"].map((id) => ({
    id, title: id === "c" ? "原始比例" : title, question: "",
    code_run_ids: [id], workspace_plan_ids: [], relationship_plan_ids: [], visualization_ids: [],
  }));
  const study = { title, analyses, plans: [] } as unknown as Research;
  const runs = [
    {id: "a", title:"抽样轮次"},
    {id: "b", title:"语系权重"},
    {id: "c", title:"运行脚本"},
  ] as CodeRunSummary[];
  const names = analysisPageTitles(study, runs, a => a.title);
  expect([...names.values()]).toEqual([
    "抽样轮次", "语系权重", "原始比例", "分析 4 · " + title, "分析 5 · " + title,
  ]);
});
