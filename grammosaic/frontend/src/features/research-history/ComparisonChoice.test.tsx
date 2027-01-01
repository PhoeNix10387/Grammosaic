// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as api from "../../shared/api/client";
import { workspaceApi, type InquiryOverview } from "../../shared/api/workspace";
import { ResearchComparison } from "./ResearchComparisons";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const overview: InquiryOverview = {
  title: "比较",
  interest: null,
  items: [],
  analyses: [],
  measurements: [],
};
function plan(version: number) {
  return {
    id: "c",
    version,
    updated_at: `2026-12-0${version}T01:00:00Z`,
    origin: { actor: "assistant" as const },
    content: {
      kind: "comparison" as const,
      name: "比较",
      question_id: "q",
      reason: "复核方向",
      target: "比例差",
      baseline: { label: "所有语言" },
      alternatives: [{ label: "分组", changes: { groups: "语系" } }],
      selection: {
        focus: `选择 ${version}`,
        unselected: "其余方向未明",
        screens: [
          {
            run_id: `run${version}`,
            artifact_name: "results.csv",
            unit: "一个特征",
            selected_rows: [17, 0],
            not_estimated: { column: "status", values: ["skip", ""] },
          },
        ],
        prediction: {
          scope: "另一份样本",
          criterion: `超过 ${version}`,
          file_id: "upload",
        },
      },
    },
    selection_snapshot: {
      through_event_id: version * 10,
      tables: [
        {
          rows: 40,
          columns: 5,
          sha256: "a".repeat(64),
          not_estimated: 14,
          examples: Array.from({ length: 12 }, (_, i) => i + 1),
        },
      ],
      file: { filename: "test.csv", sha256: "f".repeat(64) },
    },
  };
}
const visit = vi.fn();
const view = (version = 1) => (
  <ResearchComparison
    item={plan(version)}
    research="r"
    overview={overview}
    visit={visit}
  />
);
const expand = () =>
  fireEvent.click(
    screen.getByRole("button", { name: "核对历次选择与送达记录" }),
  );

it("opens the source, selected and unestimated rows separately and pins the proposed upload without fetching delivery", () => {
  const request = vi.spyOn(api, "request");
  render(view());
  expect(request).not.toHaveBeenCalled();
  expect(screen.getByText("40 行 × 5 列")).toBeTruthy();
  expect(
    screen.getByText('未能估计 14 行（status 为 "skip"、""）'),
  ).toBeTruthy();
  const table = { kind: "code", id: "run1", artifact_name: "results.csv" };
  fireEvent.click(screen.getByText("results.csv"));
  expect(visit).toHaveBeenLastCalledWith(table, "results.csv");
  fireEvent.click(screen.getByText("查看选中的 2 行"));
  expect(visit).toHaveBeenLastCalledWith(
    { ...table, row_indices: [17, 0] },
    "results.csv",
  );
  fireEvent.click(screen.getByText("查看未估计的前 12 行"));
  expect(visit).toHaveBeenLastCalledWith(
    { ...table, row_indices: plan(1).selection_snapshot.tables[0].examples },
    "results.csv",
  );
  fireEvent.click(screen.getByText(/查看拟检验的原件/));
  expect(visit).toHaveBeenLastCalledWith(
    {
      kind: "evidence",
      id: "upload",
      location: { kind: "upload", id: "upload", version: "f".repeat(64) },
    },
    "test.csv",
  );
});

it("keeps each revision's criterion, time, run and prior delivery together", async () => {
  const none = {
    rows: 0,
    complete_rows: 0,
    selected_rows: 0,
    summary: false,
    other_reading: false,
    uncertain: false,
  };
  const request = vi.spyOn(api, "request").mockResolvedValue([
    {
      ...plan(1),
      prior_delivery: {
        incomplete: true,
        tables: [{ ...none, summary: true }],
        prediction_file: { ...none, uncertain: true },
      },
    },
    {
      ...plan(2),
      prior_delivery: {
        incomplete: false,
        tables: [{ ...none, rows: 6, complete_rows: 4, common_columns: 3, selected_rows: 1 }],
        prediction_file: { ...none, other_reading: true },
      },
    },
  ]);
  render(view(2));
  expand();
  await screen.findByText(/送达不能证明/);
  expect(request).toHaveBeenCalledWith(
    "/researches/r/inquiry/c/versions?delivery=true",
    { signal: expect.any(AbortSignal) },
  );
  const past = within(screen.getByRole("article", { name: "第 1 版选择" }));
  const current = within(screen.getByRole("article", { name: "第 2 版选择" }));
  expect(past.getByText(/超过 1/)).toBeTruthy();
  expect(past.getByText(/有缺档/)).toBeTruthy();
  expect(past.getByText(/没有查到逐行数据.*收到了汇总值/)).toBeTruthy();
  expect(past.getByText(/还有未确认/)).toBeTruthy();
  expect(current.getByText(/超过 2/)).toBeTruthy();
  expect(current.getByText(/4 行字段齐全，2 行只收到部分字段.*3 列.*选中的 2 行中有 1 行/)).toBeTruthy();
  expect(current.getByText(/文本或文件片段/)).toBeTruthy();
  expect(current.queryByText(/有缺档/)).toBeNull();
  expect(
    past.getByText((_, el) => el?.tagName === "TIME").getAttribute("datetime"),
  ).toBe(plan(1).updated_at);
  fireEvent.click(past.getByText("results.csv"));
  expect(visit).toHaveBeenLastCalledWith(
    { kind: "code", id: "run1", artifact_name: "results.csv" },
    "results.csv",
  );
  fireEvent.click(screen.getByRole("button", { name: /第 1 版/ }));
  expect(visit.mock.calls.at(-1)?.[0].location).toEqual({
    kind: "inquiry",
    id: "c",
    version: "1",
  });
});

it("loads even a first revision on request, drops stale history on revision change and leaves ordinary queries unchanged", async () => {
  const request = vi
    .spyOn(api, "request")
    .mockResolvedValueOnce([plan(1)])
    .mockResolvedValueOnce([])
    .mockResolvedValueOnce([]);
  const panel = render(view());
  expand();
  await screen.findByText(/截至事件 10/);
  panel.rerender(view(2));
  await screen.findByRole("alert");
  expect(screen.queryByText(/截至事件 10/)).toBeNull();
  expect(screen.getByText(/选择 2/)).toBeTruthy();
  await workspaceApi.inquiryVersions("r", "q");
  expect(request).toHaveBeenLastCalledWith("/researches/r/inquiry/q/versions", {
    signal: undefined,
  });
});
