// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ReductionResult } from "./ReductionResult";
import type {
  ReductionFit,
  ReductionSummary,
} from "../../shared/api/workspace";
afterEach(cleanup);
const fit = {
  id: "fit",
  estimation_status: "estimated",
  estimation_members: ["a", "b", "c"],
  application_members: ["a", "b", "c", "d"],
  observations: [{ value: 1 }, { value: null }],
  counts: { usable: 3 },
  components: [1, 2, 3].map((index) => ({
    index,
    name: `PC${index}`,
    eigenvalue: 4 - index,
    explained_ratio: [0.6, 0.3, 0.1][index - 1],
    cumulative_ratio: [0.6, 0.9, 1][index - 1],
    coefficients: [
      {
        variable_id: "a",
        category: null,
        label: "原输入甲",
        coefficient: 0.000123456,
        contribution: 0.7,
      },
    ],
  })),
  input_definitions: [{ id: "a", name: "原输入甲" }],
  fixed_parameters: {
    features: [
      {
        variable_id: "a",
        label: "原输入甲",
        category: null,
        center: 2.250456,
        scale: 4.75,
      },
    ],
  },
  operation_chain: [],
  read_assets_id: "assets",
  request: {},
} as unknown as ReductionFit;
const summary = {
  id: "fit",
  name: "合成降维",
  method: { kind: "reduction", algorithm: "pca" },
  outputs: [],
  estimation_scope: null,
} as unknown as ReductionSummary;
it("requires explicit axis selection, retains noncontiguous variance and sends only selected components", () => {
  const take = vi.fn();
  render(
    <ReductionResult fit={fit} summary={summary} busy={false} take={take} />,
  );
  expect(
    (
      screen.getByRole("button", {
        name: "将选中成分保存为材料",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
  expect(screen.getByText("尚未选择成分")).toBeTruthy();
  fireEvent.click(screen.getByLabelText("取用 PC1"));
  fireEvent.click(screen.getByLabelText("取用 PC3"));
  expect(screen.getByText("已选保留 70%")).toBeTruthy();
  expect(screen.getByText("1.235e-4")).toBeTruthy();
  expect(
    screen.getByText("占输入方差的比例"),
  ).toBeTruthy();
  fireEvent.click(
    screen.getByRole("button", { name: "将选中成分保存为材料 · 2" }),
  );
  expect(take).toHaveBeenCalledWith([1, 3]);
  fireEvent.click(screen.getByRole("button", { name: "输入与方法" }));
  expect(screen.getByLabelText("保存的降维依据")).toBeTruthy();
  expect(screen.getByText("2.25")).toBeTruthy();
  expect(screen.getByText("4.75")).toBeTruthy();
  expect(document.querySelector("pre")).toBeNull();
  expect(screen.queryByText(/read_assets_id/)).toBeNull();
});
it("reads a saved axis without offering component extraction and reports explicit axis changes", () => {
  const changed = vi.fn();
  render(
    <ReductionResult
      fit={fit}
      summary={summary}
      initialComponent={3}
      onActiveComponent={changed}
    />,
  );
  expect(
    screen
      .getByRole("button", { name: "查看 PC3 贡献" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
  expect(
    screen.queryByRole("button", { name: /^将选中成分保存为材料/ }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "查看 PC2 贡献" }));
  expect(changed).toHaveBeenLastCalledWith(2);
  fireEvent.click(screen.getByRole("button", { name: "输入与方法" }));
  expect(changed).toHaveBeenLastCalledWith(null);
});

it("keeps estimation, application and output coverage distinct and on demand", () => {
  render(<ReductionResult fit={fit} summary={summary} />);
  expect(screen.queryByText(/参数估计成员/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "输入与方法" }));
  expect(screen.getByText("参数估计成员：3；应用对象：4；输出观察：2")).toBeTruthy();
});
