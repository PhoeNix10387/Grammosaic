// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ScientificReading } from "../../shared/api/code";
import { ScientificDetail, predictionAxis } from "./ScientificDetail";

afterEach(cleanup);

const source = { role: "original", run_id: "a", artifact_name: "a.json", sha256: "s" };
const members = {...source, artifact_name: "a.csv", role: "members", row_indices: [2, 7, 9]};
const item: ScientificReading["items"][number] = {
  position: 1, kind: "auxiliary_prediction", key: "expanded", label: "使用新增资料",
  source, fields: {}, diagnostics: [], references: [], point_status: "reported",
  labels: {units: "不同社会记录数"}, relations: [{...members, role: "predictions"}, members],
  values: {held_out: 9, paired: 3, units: 2, point: -0.05, baseline: 0.3, alternative: 0.25},
};

it("counts repeated tests separately and opens only the exact paired subset", () => {
  const open = vi.fn();
  const view = render(<ScientificDetail item={item} open={open}/>);
  expect(screen.getByText(/不能推广/)).toBeTruthy();
  expect(screen.getByText("降低 0.05")).toBeTruthy();
  expect(screen.getByText(/涉及 2 个不同社会记录/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: /成对评分的 3 条/}));
  expect(open).toHaveBeenCalledWith(members);
  view.rerender(<ScientificDetail item={{...item, relations: [{...members, row_indices: [1]}]}} open={open}/>);
  expect(screen.queryByRole("button")).toBeNull();
});

it("distinguishes strict eligibility and strategy fallback with the auxiliary loss sign", () => {
  const view = render(<ScientificDetail item={{...item, key: "strict", values: {...item.values, point: 0}}}/>);
  expect(screen.getByText(/才有资格入选/)).toBeTruthy();
  expect(screen.getByText("相同")).toBeTruthy();
  const strategy = {...item, key: "strategy", values: {
    ...item.values, held_out: 4, point: 0.02, alternative: 0.32, no_selection: 0, fallback: 2, unsupported: 1,
  }};
  view.rerender(<ScientificDetail item={strategy}/>);
  expect(screen.getByText("增加 0.02")).toBeTruthy();
  expect(screen.getByText(/未选中新增变量 0 次/)).toBeTruthy();
  expect(screen.getByText(/退回基准 2 次/)).toBeTruthy();
  expect(screen.getByText(/基准无法预测 1 次/)).toBeTruthy();
  expect(predictionAxis([item, strategy])).toBeUndefined();
});

it("retains the reason for an empty comparison without reporting a tie", () => {
  const empty = {...item, values: {paired: 0, units: 0}, relations: [], point_status: "not_estimable",
    diagnostics: [{severity: "warning", affects: "prediction", message: "没有可比较的记录。"}]};
  render(<ScientificDetail item={empty} open={vi.fn()} sources={<button>查看未参加检验的对象</button>}/>);
  expect(screen.getByText(/没有可比较/)).toBeTruthy();
  expect(screen.queryByText("相同")).toBeNull();
  expect(screen.getByText(/查看未参加/).closest("details")).toBeTruthy();
});
