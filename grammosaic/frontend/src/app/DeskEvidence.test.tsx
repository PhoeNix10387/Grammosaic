// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "../shared/api/client";
import type { components } from "../shared/api/generated";
import { DeskEvidence, judgmentSource, selectedSource, type DeskSource } from "./DeskEvidence";

type S = components["schemas"];
type Target = S["RecordTarget"];

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function show(source: DeskSource, inputs: S["EvidenceLink"][]) {
  const api = vi.spyOn(client, "request").mockResolvedValue({ title: source.title, target: source.target, inputs });
  const inspect = vi.fn();
  const view = (current: DeskSource) =>
    <DeskEvidence research="study" refresh="revision" source={current} inspect={inspect} />;
  const { rerender } = render(view(source));
  return {
    inspect,
    change(next: DeskSource, links: S["EvidenceLink"][]) {
      api.mockResolvedValueOnce({ title: next.title, target: next.target, inputs: links });
      rerender(view(next));
    },
    targets: () => api.mock.calls.map(([path, request]) => {
      expect(path).toBe("/researches/study/evidence/trace");
      return JSON.parse(String(request?.body));
    }),
  };
}

function open(name: RegExp) {
  fireEvent.click(screen.getByRole("button", { name }));
}

const figure: S["CodeReference"] = { kind: "code", run_id: "plot", artifact_name: "rates.view.json" };
const members = { run_id: "source", artifact_name: "pairs.csv" };
const rows = (row_indices: number[]): Target => ({
  kind: "code", id: members.run_id, artifact_name: members.artifact_name, row_indices,
});

it("keeps the cited report, selected judgment and current table rows distinct when the page changes", async () => {
  const report: DeskSource = { title: "报告依据", target: { kind: "report", id: "published" } };
  const judgment = judgmentSource({ question: "q", record: "finding" })!;
  const saved: Target = { kind: "code", id: "plot", artifact_name: figure.artifact_name, selection_ids: ["west"] };
  const desk = show(report, [
    { role: "cited", label: "研究报告", detail: "西部双数分布", target: saved },
  ]);
  await screen.findByRole("button", { name: /西部双数分布/ });
  open(/西部双数分布/);
  expect(desk.inspect).toHaveBeenLastCalledWith(saved);
  open(/完整依据/);
  expect(desk.inspect).toHaveBeenLastCalledWith(report.target);

  const contribution = { ...rows([387]), column: "weight" };
  desk.change(judgment, [{ role: "cited", label: "判断", detail: "逐对贡献", target: contribution }]);
  expect(screen.queryByText(/西部双数分布/)).toBeNull();
  await screen.findByText(/逐对贡献/);
  open(/逐对贡献/);
  expect(desk.inspect).toHaveBeenLastCalledWith(contribution);

  const current = selectedSource({ kind: "code", ...members, row_indices: [387, 0, 9] })!;
  const original: Target = { kind: "upload", id: "fieldwork", version: "frozen", row_indices: [11, 4] };
  desk.change(current, [{ role: "declared", label: "转写表", target: original }]);
  await screen.findByText(/转写表/);
  expect(screen.queryByText(/逐对贡献/)).toBeNull();
  open(/转写表/);
  expect(desk.inspect).toHaveBeenLastCalledWith(original);
  open(/完整依据/);
  expect(desk.inspect).toHaveBeenLastCalledWith(rows([387, 0, 9]));
  expect(desk.targets()).toEqual([report.target, { kind: "record", id: "finding" }, rows([387, 0, 9])]);
});

it("resolves combined judgments and versioned comparisons without guessing from the current question", () => {
  const inquiry: S["InquiryOverview"] = {
    interest: null, analyses: [], measurements: [],
    items: [{
      id: "contrast", version: 3, origin: { actor: "user" }, updated_at: "2026-12-01",
      content: {
        kind: "comparison", question_id: "q", name: "计权比较", reason: "检查语言重复",
        target: "双数比例", baseline: { label: "按配对" }, alternatives: [{ label: "按语言" }],
      },
    }],
  };
  expect(judgmentSource({ combined: "joint" })?.target).toEqual({ kind: "record", id: "joint" });
  expect(judgmentSource({ comparison: "contrast" }, inquiry)?.target)
    .toEqual({ kind: "inquiry", id: "contrast", version: "3" });
  expect(judgmentSource({ comparison: "missing", question: "q" }, inquiry)).toBeUndefined();
  expect(judgmentSource({ question: "q", analysis: "a" }, inquiry)).toBeUndefined();
});

it("distinguishes the original member's retained and redistributed weights in an exact-match sample", async () => {
  const contribution = (retain_parent_weights: boolean): Target => ({
    kind: "common_sample", id: "sample:pairs/exact_glottocode",
    sample_reading: {
      weighting: "equal_language",
      estimate: {
        outcome_id: "dual", category: "GB043-1", parent_index: 387, part: "comparison",
        contrast: { column: "inheritance", reference: "EA076-7", comparison: "EA076-1" },
        allocation_scope: "sample",
        retain_parent_weights,
      },
    },
  });
  const desk = show(judgmentSource({ record: "finding" })!, [
    { role: "cited", label: "双数比例", target: contribution(true) },
    { role: "cited", label: "双数比例", target: contribution(false) },
  ]);
  const links = await screen.findAllByRole("button", { name: /原表第 388 条/ });
  expect(links).toHaveLength(2);
  expect(links[0].textContent).toMatch(/沿用原权重/);
  expect(links[1].textContent).not.toMatch(/沿用原权重/);
  fireEvent.click(links[0]);
  expect(desk.inspect).toHaveBeenLastCalledWith(contribution(true));
  fireEvent.click(links[1]);
  expect(desk.inspect).toHaveBeenLastCalledWith(contribution(false));
});

it("keeps a zero-row numerator visible but opens only its exact denominator or the selected mark", async () => {
  const reference_rows = [0, 8, 26];
  const source = selectedSource({
    ...figure, selection_ids: ["zero"],
    member_focus: { ...members, role: "numerator", row_indices: [], reference_rows },
  })!;
  const desk = show(source, [{ role: "bound", label: "完整分母", target: rows(reference_rows) }]);
  await screen.findByRole("button", { name: /pairs\.csv/ });
  expect(screen.getByText(/分子.*0 行/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: /分子/ })).toBeNull();
  open(/完整分母记录/);
  expect(desk.inspect).toHaveBeenLastCalledWith(rows(reference_rows));
  open(/完整依据/);
  const mark = {
    kind: "code", id: "plot", artifact_name: "rates.view.json", selection_ids: ["zero"],
    member_focus: { ...members, role: "numerator", row_indices: [], reference_rows },
  };
  expect(desk.inspect).toHaveBeenLastCalledWith(mark);
  expect(desk.targets()).toEqual([mark]);
});

it("opens the selected upload rows and complete denominator with the chart's original file version", async () => {
  const upload = {file_id:"uploaded",sha256:"a".repeat(64),filename:"class.tsv"};
  const source = selectedSource({...figure,selection_ids:["yes"],
    member_focus:{upload,role:"numerator",row_indices:[8],reference_rows:[0,8,9]}})!;
  const desk=show(source,[]);
  await screen.findByText(/未登记/);
  open(/分子记录/);
  open(/完整分母记录/);
  expect(desk.inspect.mock.calls).toEqual([[{kind:"upload",id:upload.file_id,version:upload.sha256,row_indices:[8]}],
    [{kind:"upload",id:upload.file_id,version:upload.sha256,row_indices:[0,8,9]}]]);
});

it("retains each group's numerator and denominator alongside the union of overlapping original rows", async () => {
  const source = selectedSource({
    ...figure, selection_ids: ["left", "right"],
    member_focus: {
      ...members, role: "numerator", row_indices: [0, 2], reference_rows: [0, 2, 5, 9],
    },
  })!;
  const groups: S["EvidenceLink"][] = [
    { role: "bound", label: "甲组的分子", target: rows([0]) },
    { role: "bound", label: "甲组的完整分母", target: rows([0, 2, 5]) },
    { role: "bound", label: "乙组的分子", target: rows([2]) },
    { role: "bound", label: "乙组的完整分母", target: rows([2, 5, 9]) },
  ];
  const desk = show(source, [
    { role: "available", label: "备查表", target: rows([7]) },
    { role: "bound", label: "甲组的原表", target: { kind: "code", id: "plot", artifact_name: "plot.csv", row_indices: [4] } },
    ...groups,
  ]);
  await screen.findByText(/甲组的分子/);
  expect(screen.queryByText(/备查表|乙组的完整分母/)).toBeNull();
  open(/合并.*命中/);
  expect(desk.inspect).toHaveBeenLastCalledWith(rows([0, 2]));
  open(/合并.*参照/);
  expect(desk.inspect).toHaveBeenLastCalledWith(rows([0, 2, 5, 9]));
  open(/其余 1 项/);
  for (const { label, target } of groups) {
    open(new RegExp(label));
    expect(desk.inspect).toHaveBeenLastCalledWith(target);
  }
  expect(screen.queryByText(/备查表/)).toBeNull();
  expect(desk.targets()).toEqual([{
    kind: "code", id: "plot", artifact_name: figure.artifact_name, selection_ids: ["left", "right"],
    member_focus: { ...members, role: "numerator", row_indices: [0, 2], reference_rows: [0, 2, 5, 9] },
  }]);
});

it("requires a citation to inspect a whole file and never presents available or unknown inputs as direct evidence", async () => {
  expect(selectedSource(figure)).toBeUndefined();
  expect(selectedSource({ kind: "code", run_id: "plot" }, true)).toBeUndefined();
  const source = selectedSource(figure, true)!;
  const desk = show(source, [
    { role: "available", label: "仅可读取", target: rows([1]) },
    { role: "unknown", label: "无法确认所选行的来源" },
  ]);
  await screen.findByText("无法确认所选行的来源");
  expect(screen.queryByRole("heading", { name: /直接依据/ })).toBeNull();
  expect(screen.queryByRole("button", { name: /仅可读取/ })).toBeNull();
  open(/完整依据/);
  expect(desk.inspect).toHaveBeenCalledWith({ kind: "code", id: "plot", artifact_name: figure.artifact_name });
});
