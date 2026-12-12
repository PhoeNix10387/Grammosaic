// @vitest-environment jsdom

import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { GroupComparison } from "./GroupComparison";

const result = (name: string) => ({
  kind: "result",
  result_handle: `result-${name}`,
  input_id: `input-${name}`,
  content_result_id: `content-${name}`,
});
const baseline = {
  plan_id: "baseline",
  label: "谱系与空间",
  role: "baseline",
  status: "ready",
  result: result("baseline"),
  loo: { status: "complete", reliable: true },
};
const comparison = {
  comparable: true,
  reasons: [],
  elpd_new_minus_old: 8,
  paired_se: 2,
  limitations: ["每次留出一种语言。"],
  old_loo: { status: "complete", reliable: true },
  new_loo: { status: "complete", reliable: false, bad_pareto_k_count: 3 },
};
const candidate = (name: string, label: string, values: object) => ({
  plan_id: name,
  label,
  role: "alternative",
  status: "ready",
  result: result(name),
  loo: comparison.new_loo,
  comparison,
  ...values,
});
const props = { researchId: "study/1", comparisonId: "prep 1" };

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("reads the saved group and displays paired scores, failed and noncomparable branches, and source results", async () => {
  const fetch = vi.fn().mockResolvedValue({
    ok: true,
    json: async () => ({
      sample_id: "sample",
      outcome_name: "研究保存的语言特征",
      languages: 43,
      contributions: 58,
      branches: [
        baseline,
        candidate("high", "加入接触变量", {}),
        candidate("low", "加入人口变量", {
          comparison: {
            ...comparison,
            elpd_new_minus_old: -3,
            paired_se: null,
          },
        }),
        candidate("unpaired", "不同条件", {
          comparison: {
            ...comparison,
            comparable: false,
            reasons: ["逐语言记录未对齐"],
          },
        }),
        candidate("failed", "无可用输入", {
          status: "failed",
          result: null,
          loo: null,
          comparison: null,
          reason: "没有共同记录",
        }),
      ],
    }),
  });
  vi.stubGlobal("fetch", fetch);
  const onOpenResult = vi.fn();
  const { container } = render(
    <GroupComparison {...props} onOpenResult={onOpenResult} />,
  );
  expect(screen.getByRole("status").textContent).toContain("正在读取");
  const list = await screen.findByRole("list", {
    name: "候选方案相对共享基线的预测分数",
  });
  expect(fetch).toHaveBeenCalledWith(
    "/api/researches/study%2F1/common-sample/prep%201",
    expect.anything(),
  );
  expect(
    screen.getByRole("heading", { name: "研究保存的语言特征" }),
  ).toBeTruthy();
  expect(screen.getByText("种语言").textContent).toBe("43 种语言");
  expect(screen.getByText(/取得预测评分的 2 项方案中，1 项得分高于共享基线/)).toBeTruthy();
  expect(screen.getByText("条语言与社会的配对记录").textContent).toBe(
    "58 条语言与社会的配对记录",
  );
  const high = within(list).getByRole("button", {
    name: "打开原结果：加入接触变量",
  });
  expect(within(high).getByText("+8")).toBeTruthy();
  const low = within(list).getByRole("button", {
    name: "打开原结果：加入人口变量",
  });
  expect(within(low).getByText("-3")).toBeTruthy();
  expect(within(low).getByText("未提供估计误差")).toBeTruthy();
  expect(
    within(list).queryByRole("button", { name: "打开原结果：无可用输入" }),
  ).toBeNull();
  expect(
    within(list).getAllByText("个别语言的预测评分可能不稳定"),
  ).toHaveLength(2);
  expect(within(list).queryByText(/Pareto k/)).toBeNull();
  fireEvent.click(screen.getByText("评分方法与诊断"));
  expect(screen.getAllByText(/3 种语言超阈值/)).toHaveLength(3);
  expect(within(list).getByText("无可比的配对预测分数")).toBeTruthy();
  expect(within(list).getByText("逐语言记录未对齐")).toBeTruthy();
  expect(within(list).getByText("执行失败 · 没有共同记录")).toBeTruthy();
  expect(container.querySelectorAll(".group-comparison-point")).toHaveLength(2);
  expect(container.querySelectorAll(".group-comparison-interval")).toHaveLength(
    1,
  );
  fireEvent.click(within(high).getByText("+8"));
  fireEvent.click(screen.getByRole("button", { name: "打开原结果：不同条件" }));
  fireEvent.click(
    screen.getByRole("button", { name: "打开原结果：谱系与空间" }),
  );
  expect(onOpenResult.mock.calls).toEqual([
    [result("high"), { plan_id: "high", label: "加入接触变量" }],
    [result("unpaired"), { plan_id: "unpaired", label: "不同条件" }],
    [result("baseline"), { plan_id: "baseline", label: "谱系与空间" }],
  ]);
});

test("reads again after a failed group request", async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: false,
      status: 404,
      json: async () => ({ detail: "比较暂不可访问" }),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({ branches: [baseline] }),
    });
  vi.stubGlobal("fetch", fetch);
  render(<GroupComparison {...props} onOpenResult={vi.fn()} />);
  expect((await screen.findByRole("alert")).textContent).toContain(
    "比较暂不可访问",
  );
  fireEvent.click(screen.getByRole("button", { name: "重试读取" }));
  expect(await screen.findByText("共享基线 · 谱系与空间")).toBeTruthy();
  expect(screen.getByText("Pareto k 未提示异常")).toBeTruthy();
});

test("updates pending scores while the surrounding workspace rerenders", async () => {
  const settled = candidate("ready", "加入接触变量", {});
  const fetch = vi
    .fn()
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({
        branches: [
          baseline,
          {
            ...settled,
            status: "pending",
            result: null,
            loo: null,
            comparison: null,
          },
        ],
      }),
    })
    .mockResolvedValueOnce({
      ok: true,
      json: async () => ({ branches: [baseline, settled] }),
    });
  vi.stubGlobal("fetch", fetch);
  const { rerender } = render(
    <GroupComparison {...props} readVersion="pending" onOpenResult={vi.fn()} />,
  );
  expect(await screen.findByText("等待原结果")).toBeTruthy();
  rerender(
    <GroupComparison {...props} readVersion="pending" onOpenResult={vi.fn()} />,
  );
  expect(fetch).toHaveBeenCalledTimes(1);
  rerender(
    <GroupComparison {...props} readVersion="settled" onOpenResult={vi.fn()} />,
  );
  expect(await screen.findByText("+8")).toBeTruthy();
  expect(fetch).toHaveBeenCalledTimes(2);
});

test("restores the source row on return and leaves subsequent focus alone", async () => {
  const settled = candidate("return/row", "加入接触变量", {});
  const fetch = vi.fn().mockImplementation(async () => ({
    ok: true,
    json: async () => ({ branches: [baseline, settled] }),
  }));
  vi.stubGlobal("fetch", fetch);
  const view = (readVersion: string) => (
    <GroupComparison
      {...props}
      readVersion={readVersion}
      restorePlanId="return/row"
      onOpenResult={vi.fn()}
      onOpenDiscussion={() => {}}
    />
  );
  const { rerender } = render(view("original"));
  const row = await screen.findByRole("button", {
    name: "打开原结果：加入接触变量",
  });
  // The row is rendered before the effect that restores keyboard focus.
  await vi.waitFor(() => expect(document.activeElement).toBe(row));

  const discussion = screen.getByRole("button", { name: "打开对应讨论" });
  discussion.focus();
  rerender(view("refresh"));
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  expect(document.activeElement).toBe(discussion);
});

test("leaves focus on another control when a return read finishes", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ branches: [baseline] }),
    }),
  );
  render(
    <GroupComparison
      {...props}
      restorePlanId="baseline"
      onOpenResult={vi.fn()}
      onOpenDiscussion={() => {}}
    />,
  );
  const discussion = screen.getByRole("button", { name: "打开对应讨论" });
  discussion.focus();
  await screen.findByRole("button", { name: "打开原结果：谱系与空间" });
  expect(document.activeElement).toBe(discussion);
});

test("keeps saved models openable when the baseline or paired score is unavailable", async () => {
  const fetch = vi.fn().mockResolvedValue({
    ok: true,
    json: async () => ({
      branches: [
        { ...baseline, status: "pending", loo: null },
        candidate("unscored", "候选模型", { comparison: null, loo: null }),
        candidate("scoring", "等待评分的模型", {
          status: "pending",
          comparison: null,
          loo: null,
        }),
      ],
    }),
  });
  vi.stubGlobal("fetch", fetch);
  const onOpenResult = vi.fn();
  const { container } = render(
    <GroupComparison {...props} onOpenResult={onOpenResult} />,
  );
  const row = await screen.findByRole("button", {
    name: "打开原结果：候选模型",
  });
  expect(within(row).getByText("原结果已保存，等待基线评分")).toBeTruthy();
  expect(screen.getAllByText("正在准备评分")).toHaveLength(2);
  expect(container.querySelector(".group-comparison-point")).toBeNull();
  fireEvent.click(row);
  expect(onOpenResult).toHaveBeenCalledWith(result("unscored"), { plan_id: "unscored", label: "候选模型" });
});
