import { expect, it } from "vitest";
import type { Research } from "../shared/api/client";
import type { CodeRunSummary } from "../shared/api/code";
import { analysisPageTitles } from "./workPageTitles";

it("labels repeated questions by saved work and keeps distinct short titles", () => {
  const title = "两组语言的介词位置有差异吗？";
  const analyses = ["a", "b", "c", "d", "e"].map((id) => ({
    id, title: id === "c" ? "原始比例" : title, question: "",
    code_run_ids: [id], common_sample_refs: [], visualization_ids: [],
  }));
  const study = { title, analyses } as unknown as Research;
  const runs = [
    {id: "a", title:"抽样轮次"},
    {id: "b", title:"语系权重"},
    {id: "c", title:"运行脚本"},
  ] as CodeRunSummary[];
  const names = analysisPageTitles(study, runs, a => a.title);
  expect([...names.values()]).toEqual([
    "抽样轮次", "语系权重", "原始比例", title + "（分析 4）", title + "（分析 5）",
  ]);
});

it("does not borrow a run or figure title for a multi-run analysis", () => {
  const title = "总体与组内是否相同？";
  const runs = [{id: "a", title: "总体同侧率"}, {id: "b", title: "系内比较"}] as CodeRunSummary[];
  const analyses = [title, "两个尺度的同侧率", runs[0].title].map((label, i) => ({
    id: String(i), title: label, question: "", code_run_ids: ["a", "b"],
  }));
  const study = { title, analyses } as unknown as Research;
  for (const item of analyses) {
    const names = analysisPageTitles(study, runs, a => a.title);
    expect([...names.values()]).toEqual(["分析 1", "两个尺度的同侧率", "分析 3"]);
    item.code_run_ids.reverse();
  }
});
