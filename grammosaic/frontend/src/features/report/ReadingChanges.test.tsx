// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Study } from "../../shared/study";
import { changesFor, type ReadingUpdate } from "../../shared/api/report";
import { ReadingChanges } from "./ReadingChanges";
import { reviewSummary } from "./reportMargins";
import { otherChanges, type GraphChange } from "../research-history/graphChanges";

vi.mock("../../shared/api/report", () => ({ changesFor: vi.fn() }));
beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

const check = vi.mocked(changesFor);
const prior = {
  record_id: "a",
  title: "两种语序",
  statement: "差异较小",
  scope: "所有语言",
  chart: null,
  report_id: "old",
};
const update: ReadingUpdate = {
  id: "update-one",
  question_id: "q",
  question: "位置有差异吗？",
  reason: "分母范围改变",
  before: prior,
  after: {
    ...prior,
    record_id: "b",
    scope: "排除无主导顺序",
    report_id: "new",
    chart: {
      run_id: "b", artifact_name: "position.view.json", selection_ids: ["adposition"],
      member_focus: { run_id: "source", artifact_name: "members.csv", role: "numerator",
        row_indices: [1, 3], reference_rows: [1, 3, 5, 7] },
    },
  },
};
const rate = (label: string, n: number, d: number) => ({
  label,
  numerator: String(n),
  denominator: String(d),
  rate: n / d,
});
const detailed: ReadingUpdate = {
  ...update,
  matched: [
    {
      before: {
        index: 0,
        outcome: "后置比例",
        scope: "所有语言",
        focal: rate("SOV", 13, 21),
        reference: rate("SVO", 12, 19),
        difference: 13 / 21 - 12 / 19,
      },
      after: {
        index: 1,
        outcome: "后置比例",
        scope: "有主导顺序",
        focal: rate("SOV", 13, 19),
        reference: rate("SVO", 12, 18),
        difference: 13 / 19 - 12 / 18,
      },
    },
  ],
};
const save = vi.fn(),
  openEdition = vi.fn(),
  openChart = vi.fn();
const view = (reviewed: string[] = [], report_id = "old", notify?: (items: ReadingUpdate[] | undefined) => void) => {
  const study = {
    server: { id: "study" },
    context: { reading_place: { reviewed_changes: reviewed } },
    updateContext: save,
  } as unknown as Study;
  return (
    <ReadingChanges
      study={study}
      revision="q-3"
      target={{ report_id }}
      onComparisons={notify}
      openEdition={openEdition}
      openChart={openChart}
    />
  );
};
it("covers only the same question and original while its comparison is available to read", async () => {
  const judgment: GraphChange = {
    kind:"judgment",question:"q",title:update.question,label:"判断已修订",records:["b"],
  };
  const report: GraphChange = {kind:"report",title:"同名报告",label:"报告已完成",report:"new"};
  const separate = [
    {...judgment,question:"other"},
    {...judgment,review:true},
    {...judgment,records:["b","another"]},
    {...judgment,records:[]},
    {...report,report:"previous"},
  ];
  const changes = [judgment,report,...separate];
  const notify = vi.fn();
  check.mockResolvedValue([update]);
  const ui = render(view([], "old", notify));
  await waitFor(() => expect(notify).toHaveBeenLastCalledWith([update]));
  expect(otherChanges(changes, notify.mock.calls.at(-1)![0])).toEqual(separate);
  expect(check).toHaveBeenCalledOnce();
  ui.unmount();
  expect(notify).toHaveBeenLastCalledWith(undefined);
  expect(otherChanges(changes, notify.mock.calls.at(-1)![0])).toEqual(changes);
});
it("reads detail only on demand and marks only the version the researcher opened", async () => {
  check.mockResolvedValueOnce([update]).mockResolvedValueOnce([detailed]).mockResolvedValue([]);
  const rendered = render(view());
  const action = await screen.findByRole("button", { name: "对照两次结果" });
  expect(check).toHaveBeenCalledOnce();
  expect(check.mock.calls[0][3]).toBeUndefined();
  expect(save).not.toHaveBeenCalled();
  fireEvent.click(action);
  expect(await screen.findByText("13 / 21")).toBeTruthy();
  expect(screen.getByText("13 / 19")).toBeTruthy();
  expect(screen.getByText("12 / 18")).toBeTruthy();
  expect(screen.getByText("−1.3 个百分点")).toBeTruthy();
  expect(screen.getByText("+1.8 个百分点")).toBeTruthy();
  expect(check.mock.calls[1][3]).toBe(update.id);
  expect(save).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "打开相关报告" }));
  expect(openEdition).toHaveBeenCalledExactlyOnceWith("new");
  expect(save).toHaveBeenCalledExactlyOnceWith({
    reading_place: { reviewed_changes: [update.id] },
  });
  rendered.rerender(view([update.id]));
  expect(screen.getByRole("button", { name: "回看两次结果" })).toBeTruthy();
  expect(screen.queryByText("同一问题有新比较")).toBeNull();
  rendered.rerender(view([update.id], "elsewhere"));
  expect(screen.queryByRole("button", { name: "回看两次结果" })).toBeNull();
});
it("lists incompatible comparisons separately and can open a chart before a report exists", async () => {
  const chartOnly = { ...update, after: { ...update.after, report_id: null } };
  const change = { ...chartOnly, before: { ...prior, separate: [detailed.matched![0].before] } };
  check.mockResolvedValueOnce([chartOnly]).mockResolvedValueOnce([change]);
  render(view());
  fireEvent.click(await screen.findByRole("button", { name: "对照两次结果" }));
  expect(await screen.findByText(/未能一一对应/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "打开相关报告" })).toBeNull();
  expect(screen.queryByRole("columnheader", { name: /后来的范围/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "查看新图" }));
  expect(openChart).toHaveBeenCalledExactlyOnceWith(update.after.chart);
});
it("keeps a failed check unread, and ignores notices arriving after leaving a report", async () => {
  check.mockResolvedValueOnce([update]).mockRejectedValueOnce(new Error("网络中断"));
  const rendered = render(view());
  fireEvent.click(await screen.findByRole("button", { name: "对照两次结果" }));
  expect((await screen.findByRole("alert")).textContent).toContain("网络中断");
  fireEvent.click(screen.getByRole("button", { name: "留在原处" }));
  expect(save).not.toHaveBeenCalled();
  check.mockImplementationOnce(() => new Promise(() => {})).mockResolvedValueOnce([]);
  rendered.rerender(view([], "other"));
  rendered.rerender(view([], "last"));
  await waitFor(() => expect(check.mock.calls[2][2].aborted).toBe(true));
  expect(screen.queryByText("同一问题有新比较")).toBeNull();
});
it("counts repeated judgments once without merging unrelated passages", () => {
  const reading = { status: "review" as const, path: "claim", label: "判断" };
  const repeated = Array.from({ length: 3 }, () => ({ ...reading, judgments: ["one"] }));
  expect(reviewSummary(repeated)).toBe("1 项判断有变化，涉及 3 处");
  expect(reviewSummary([reading, ...repeated])).toBe("4 处待核对");
  expect(reviewSummary(["a", "b"].map((id) => ({ ...reading, judgments: [id] })))).toBe(
    "2 处待核对",
  );
});

it("separates changed weights from membership and links the two original rows after paging", async () => {
  const source = detailed.matched![0];
  const rate = (index: number, weight: string) => ({
    index, weight, group: "focal" as const, value: "yes",
  });
  const paired: ReadingUpdate = {
    ...update,
    matched: [{
      ...source,
      after: { ...source.after, weighting: "每种语言等权" },
      contributions: {
        target: "有记录的配对", unit: "配对", shared: 40, keys: ["语言", "社会"],
        before_table: ["first", "original.csv"], after_table: ["next", "reviewed.csv"],
        delta: 0.031, parts: {
          removed: 0, added: 0, observations_first: 0, observations_second: 0,
          weights_first: 0.031, weights_second: 0.031, interaction: 0,
        },
        changes: Array.from({ length: 21 }, (_, i) => ({
          keys: ["L" + i, "S" + i], changes: ["weight"],
          before: rate(i, "1"), after: rate(39 - i, "0.5"),
        })),
      },
    }],
  };
  check.mockResolvedValueOnce([update]).mockResolvedValueOnce([paired]);
  render(view());
  fireEvent.click(await screen.findByRole("button", { name: "对照两次结果" }));
  expect(await screen.findByText(/共有 40 条记录，退出 0 条，加入 0 条/)).toBeTruthy();
  expect(screen.getByText("+3.1 个百分点")).toBeTruthy();
  const toggle = screen.getByText("核对成员和计算");
  expect(toggle.closest("details")?.open).toBe(false);
  fireEvent.click(toggle);
  expect(screen.getByText(/两种顺序给出相同的贡献/)).toBeTruthy();
  expect(screen.queryByText("L20 / S20")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "下一页" }));
  expect(screen.getByText("L20 / S20")).toBeTruthy();
  expect(screen.getByText("原表第 21 条")).toBeTruthy();
  expect(screen.getByText("新表第 20 条")).toBeTruthy();
  expect(screen.queryByText("L0 / S0")).toBeNull();
  expect(save).not.toHaveBeenCalled();
});

it("distinguishes one original row leaving one denominator and entering another", async () => {
  const row = {
    file_id: "file", sha256: "digest", filename: "rows.csv", number: 7,
    columns: ["语言"], cells: ["A"],
  };
  const members = [{ group: "SOV", entered: false, row }, { group: "SVO", entered: true, row }];
  const other = { ...update, id: "second", question: "另一项比较？" };
  check.mockResolvedValueOnce([update, other]).mockResolvedValueOnce([{
    ...detailed, matched: [{ ...detailed.matched![0], members }],
  }]).mockResolvedValueOnce([other]);
  render(view());
  fireEvent.click(await screen.findByRole("button", { name: "对照两次结果" }));
  const summary = await screen.findByText("查看 2 项分母变动，涉及 1 条原始记录");
  fireEvent.click(summary);
  const rows = summary.closest("details")!.querySelectorAll("tbody tr");
  expect(rows[0].textContent).toContain("第 7 行SOV本次未计入");
  expect(rows[1].textContent).toContain("第 7 行SVO本次计入");
  fireEvent.click(rows[0].querySelector("button")!);
  expect(screen.getByRole("alert").textContent).toContain("找不到当时那份原表");
  expect(screen.getByRole("option", { name: /另一项比较？/ })).toBeTruthy();
  fireEvent.change(screen.getByLabelText("选择相关比较"), { target: { value: other.id } });
  expect(await screen.findByText(/未能一一对应/)).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});
