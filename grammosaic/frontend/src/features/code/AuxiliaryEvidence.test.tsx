// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { codeApi, type ScientificReading } from "../../shared/api/code";
import { AuxiliaryEvidence } from "./AuxiliaryEvidence";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const source = {role: "scenario", run_id: "r", artifact_name: "data.json", sha256: "s", pointer: "/frame"};
const item: ScientificReading["items"][number] = {
  position: 0, kind: "auxiliary_prediction", key: "strategy", label: "方案", values: {},
  fields: {}, references: [], diagnostics: [], source, relations: [source],
};
const props = {researchId: "r1", item, close: vi.fn()};
const frame = {
  records: {
    a: {label: "北部", target: 0, predictors: {x: 1}},
    b: {label: "南部", target: 2, predictors: {x: null}},
  },
  target_column: "y", predictor_columns: ["x"],
  measurements: {y: {categories: {"0": "未发生"}, source_categories: [
    {code: "0", description: "另一个编码"}, {code: 0, label: "未发生", description: "本地与邻近社区都没有记录到该情形"},
  ]}},
  audit: {measurement_sources: {a: {y: {
    status: "documented", origins: [{observation_id: "ref-17", location: {ordinal: 4}}],
    works: ['["db","version","work1"]'],
  }}}},
};
const csv = {role: "members", run_id: "r", artifact_name: "p.csv", sha256: "s", row_indices: [1, 2]};
function data() {
  vi.spyOn(codeApi, "part").mockResolvedValue({value: frame});
  vi.spyOn(codeApi, "text").mockResolvedValue(
    "unit_id,seed,fold,base,strict,point,source,observed,reason\n" +
    "b,5,0,,,,unsupported,2,\n" +
    "a,5,1,0.1,0,0.1,fallback,0,missing_predictor\n" +
    "a,8,0,0.2,0.3,0.5,expanded,0,\n");
}

it("keeps original CSV indices and repeated appearances distinct, including fallback", async () => {
  data();
  const onReference = vi.fn();
  render(<AuxiliaryEvidence {...props} source={csv} onReference={onReference}/>);
  expect(await screen.findByText(/退回基准.*缺少预测/)).toBeTruthy();
  expect(screen.queryByText(/南部/)).toBeNull();
  expect(screen.getByText(/未发生/)).toBeTruthy();
  fireEvent.click(screen.getByText("查看原码释义"));
  expect(screen.getByText(/本地与邻近社区/)).toBeTruthy();
  expect(screen.queryByText("另一个编码")).toBeNull();
  expect(screen.getByText(/ref-17/)).toBeTruthy();
  expect(screen.getByText("db / work1").title).toBe('["db","version","work1"]');
  await waitFor(() => expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({row_indices: [1]})));
  fireEvent.change(screen.getByLabelText("选择记录"), {target: {value: "1"}});
  expect(screen.getByText("0.5")).toBeTruthy();
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({row_indices: [2]}));
  fireEvent.change(screen.getByLabelText(/预测情况/), {target: {value: "fallback"}});
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({row_indices: [1]}));
  expect(screen.getByText("1 条记录")).toBeTruthy();
});

it("names the withheld member and explains unresolved isolation", async () => {
  vi.spyOn(codeApi, "part").mockImplementation(async (_r,_id,_n,p) => ({value: p === "/frame" ? frame :
    [{seed: 8, unit_id: "b", reason: "unresolved_group:_works,linked_languages"}]}));
  render(<AuxiliaryEvidence {...props} source={{...source, role: "excluded", pointer: "/withheld"}}/>);
  expect(await screen.findByText(/无法确认分组.*书目信息、关联语言/)).toBeTruthy();
  expect(screen.getByRole("heading", {name: /南部/})).toBeTruthy();
});

it("reads strict predictions separately even when the strategy fell back", async () => {
  data();
  render(<AuxiliaryEvidence {...props} item={{...item, key: "strict"}} source={csv}/>);
  expect(await screen.findByText(/按完整覆盖条件/)).toBeTruthy();
  expect(screen.queryByText(/退回基准/)).toBeNull();
  expect(screen.getByText(/方案概率/).textContent).toMatch(/方案概率 0$/);
});

it("rejects unbound paired rows without broadening to the whole table", async () => {
  data();
  render(<AuxiliaryEvidence {...props} source={{...csv, row_indices: [8]}}/>);
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.queryByLabelText("选择记录")).toBeNull();
});

it("looks up fold members by identity and displays the selected predictors", async () => {
  const folds = [{seed: 3, fold: 0, train: ["b"], purged: [], test: ["a"],
    selection: {required_predictors: ["x"], selected_predictors: ["x"], added: "z",
      baseline_supported_count: 22,
      candidate_scores: [{predictor: "z", supported_count: 16, strict_eligible: false,
        strict_exclusion: "incomplete_support", strategy_gain: 0.014}]}}];
  vi.spyOn(codeApi, "part").mockImplementation(async (_r,_id,_n,p) => ({value: p === "/frame" ? frame : folds}));
  render(<AuxiliaryEvidence {...props} source={{...source, role: "training", pointer: "/folds"}}/>);
  expect(await screen.findByText(/逐条方案新增.*z/)).toBeTruthy();
  fireEvent.click(screen.getByText(/查看这次训练/));
  expect(screen.getByText("16 / 22")).toBeTruthy();
  expect(screen.getByText("覆盖不足")).toBeTruthy();
  expect(screen.getByText("0.014")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: "训练 1"}));
  expect(screen.getByRole("heading", {name: "南部"})).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: "隔离剔除 0"}));
  expect(screen.getByText(/没有相应记录/)).toBeTruthy();
});

it("preserves empty bins and reads the saved calibration without recomputing", async () => {
  vi.spyOn(codeApi, "part").mockResolvedValue({value: {
    baseline: [{lower: 0, upper: .1, units: 7, mean_probability: .053, observed_frequency: 0}],
    alternative: [],
  }});
  render(<AuxiliaryEvidence {...props} source={{...source, role: "calibration"}}/>);
  expect(await screen.findByText("0.053")).toBeTruthy();
  expect(screen.getByText(/没有可用的分组/)).toBeTruthy();
});
