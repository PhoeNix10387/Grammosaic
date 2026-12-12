// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { relationshipApi } from "../../shared/api/relationships";
import { FamilyComparisons } from "./FamilyComparisons";
import { syntheticResultValue } from "./syntheticResult.fixture";
import type { AdditiveResultValue } from "../analysis/relationshipModel";
vi.mock("../../shared/api/relationships", () => ({
  relationshipApi: { familyOptions: vi.fn(), familyComparison: vi.fn() },
}));
afterEach(cleanup);
const posterior = { mean: 0.2, sd: 0.1, median: 0.2, q025: -0.1, q975: 0.5 };
const support = ["f1", "f2", "f3", "small"].map((family_root) => ({
  family_root,
  languages: family_root === "small" ? 9 : 10,
  contributions: 12,
  category_languages: { a: 4, b: 4 },
  category_support: { a: 3, b: 3 },
  continuous_min: null,
  continuous_max: null,
}));
const value = {
  ...syntheticResultValue,
  family_heterogeneity: {
    focal_variable_id: "x",
    kind: "categorical",
    codes: ["a", "b", "c"],
    intercept_sigma: posterior,
    coefficient_sigma: posterior,
    support,
  },
} as unknown as AdditiveResultValue;
const options = {
  result_id: value.result_id,
  input_id: value.input.input_id,
  focal_variable_id: "x",
  kind: "categorical",
  codes: ["a", "b", "c"],
  support,
  eligible_family_roots: ["f1", "f2", "f3"],
  contrast_id: "a→b",
  pair_comparison_status: "available",
  reason: null,
};
function response(
  family = "f1",
  other: string | null | undefined = "f2",
  median = 0.2,
) {
  return {
    result_id: value.result_id,
    input_id: value.input.input_id,
    focal_variable_id: "x",
    comparison: {
      family_root: family,
      comparison_family_root: other,
      contrast_id: "a→b",
      log_odds: { ...posterior, median },
      odds_ratio: posterior,
    },
  };
}
const optionsMock = vi.mocked(relationshipApi.familyOptions);
const comparisonMock = vi.mocked(relationshipApi.familyComparison);
async function choosePair() {
  await screen.findByLabelText("查看语系");
  expect(comparisonMock).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("查看语系"), {
    target: { value: "f1" },
  });
  fireEvent.change(screen.getByLabelText("比较另一语系"), {
    target: { value: "f2" },
  });
}
const pairCalls = () =>
  comparisonMock.mock.calls.filter((call) => call[4].comparison_family_root);
beforeEach(() => {
  vi.clearAllMocks();
  optionsMock.mockResolvedValue(options as never);
  comparisonMock.mockImplementation((_r, _h, _i, _v, request) =>
    Promise.resolve(
      response(request.family_root, request.comparison_family_root) as never,
    ),
  );
});
it("requests only selected category and family pair and displays actual support", async () => {
  render(<FamilyComparisons value={value} research="r" resultHandle="saved" />);
  await choosePair();
  await screen.findByLabelText("组间关联差点区间图");
  expect(optionsMock.mock.calls[0].slice(0, 5)).toEqual([
    "r",
    "saved",
    value.input.input_id,
    value.result_id,
    "a→b",
  ]);
  expect(pairCalls()[0][4]).toEqual({
    family_root: "f1",
    comparison_family_root: "f2",
    contrast_id: "a→b",
  });
  const select = screen.getByLabelText("X 对比") as HTMLSelectElement;
  expect(Array.from(select.options).map((item) => item.value)).toEqual([
    "a→b",
    "a→c",
    "b→a",
    "b→c",
    "c→a",
    "c→b",
  ]);
  expect(
    (screen.getByLabelText("查看语系") as HTMLSelectElement).options.length,
  ).toBe(5);
  expect(
    screen.getAllByText("类别甲: 3 · 类别乙: 3", { exact: true }),
  ).toHaveLength(4);
  fireEvent.change(screen.getByLabelText("比较另一语系"), {
    target: { value: "f3" },
  });
  await waitFor(() => expect(pairCalls()).toHaveLength(2));
  expect(pairCalls()[1][4]).toEqual({
    family_root: "f1",
    comparison_family_root: "f3",
    contrast_id: "a→b",
  });
});
it("hides stale responses when selections change", async () => {
  let resolveOld!: (value: never) => void;
  comparisonMock.mockImplementation((_r, _h, _i, _v, request) => {
    if (!request.comparison_family_root)
      return Promise.resolve(response(request.family_root, null) as never);
    if (request.comparison_family_root === "f2")
      return new Promise((resolve) => {
        resolveOld = resolve;
      });
    return Promise.resolve(response("f1", "f3", 7) as never);
  });
  render(<FamilyComparisons value={value} research="r" resultHandle="saved" />);
  await choosePair();
  fireEvent.change(screen.getByLabelText("比较另一语系"), {
    target: { value: "f3" },
  });
  await screen.findByText("7 [-0.1, 0.5]");
  resolveOld(response("f1", "f2", 99) as never);
  await waitFor(() => expect(screen.queryByText("99 [-0.1, 0.5]")).toBeNull());
  expect(screen.getByText("7 [-0.1, 0.5]")).toBeTruthy();
});
it("uses server eligibility even when displayed support looks sufficient", async () => {
  optionsMock.mockResolvedValue({
    ...options,
    eligible_family_roots: ["f1"],
  } as never);
  render(<FamilyComparisons value={value} research="r" resultHandle="saved" />);
  await screen.findByText(/不足两个符合/);
  expect(pairCalls()).toHaveLength(0);
});
it("keeps a single-family lack-of-information warning beside the pooled estimate", async () => {
  comparisonMock.mockResolvedValue({
    ...response("small", null),
    estimand: "within_family",
    information_reason:
      "Selected family has no identifiable observed within-family contrast; estimate uses pooling and prior information.",
    conditioning: "Frozen family composition held fixed.",
  } as never);
  render(
    <FamilyComparisons
      value={value}
      research="r"
      resultHandle="saved"
      initialSelection={{ family_root: "small", contrast_id: "a→b" }}
    />,
  );
  expect(
    await screen.findByText(/原样本无法辨识这一语系的组内对比/),
  ).toBeTruthy();
  expect(
    screen.getByText("Frozen family composition held fixed."),
  ).toBeTruthy();
  expect(pairCalls()).toHaveLength(0);
});
it("clears old eligibility while changing category pair", async () => {
  optionsMock.mockResolvedValueOnce(options as never).mockResolvedValueOnce({
    ...options,
    eligible_family_roots: [],
    contrast_id: "a→c",
  } as never);
  render(<FamilyComparisons value={value} research="r" resultHandle="saved" />);
  await choosePair();
  await screen.findByLabelText("组间关联差点区间图");
  fireEvent.change(screen.getByLabelText("X 对比"), {
    target: { value: "a→c" },
  });
  await screen.findByText(/不足两个符合/);
  expect(screen.queryByLabelText("组间关联差点区间图")).toBeNull();
  expect(pairCalls()).toHaveLength(1);
});
it("shows a continuous comparison limitation and preserves within-family reading", async () => {
  const continuous = {
    ...value,
    input: {
      ...value.input,
      terms: [
        {
          variable_id: "x",
          kind: "continuous",
          resolved_scale: { original_delta: 2, original_unit: "年" },
        },
      ],
    },
    family_heterogeneity: {
      ...value.family_heterogeneity!,
      kind: "continuous",
      codes: [],
    },
  } as unknown as AdditiveResultValue;
  optionsMock.mockResolvedValue({
    ...options,
    kind: "continuous",
    codes: [],
    contrast_id: "increment",
    eligible_family_roots: [],
    pair_comparison_status: "not_supported",
    reason: "连续组间准入尚未定义",
  } as never);
  render(
    <FamilyComparisons value={continuous} research="r" resultHandle="saved" />,
  );
  await screen.findByText(/此关注 X 的语系间比较准入尚未确定/);
  expect(screen.getByRole("option", { name: "增加 2 年" })).toBeTruthy();
  expect(pairCalls()).toHaveLength(0);
  expect(comparisonMock).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("查看语系"), {
    target: { value: "f1" },
  });
  await waitFor(() => expect(comparisonMock).toHaveBeenCalledTimes(1));
  expect(comparisonMock.mock.calls[0][4]).toEqual({
    family_root: "f1",
    contrast_id: "increment",
  });
});
it("shows failed reads explicitly", async () => {
  optionsMock.mockRejectedValue(new Error("支持读取失败"));
  render(<FamilyComparisons value={value} research="r" resultHandle="saved" />);
  expect((await screen.findByRole("alert")).textContent).toBe("支持读取失败");
  expect(pairCalls()).toHaveLength(0);
});
it("reads intercept-only scale without requesting coefficient comparisons", () => {
  render(
    <FamilyComparisons
      value={{
        ...value,
        family_heterogeneity: {
          ...value.family_heterogeneity!,
          focal_variable_id: null,
          kind: null,
          codes: [],
          coefficient_sigma: null,
        },
      }}
      research="r"
      resultHandle="saved"
    />,
  );
  expect(screen.getByRole("heading", { name: "语系基线" })).toBeTruthy();
  expect(screen.getByText(/截距标准差：0.2/)).toBeTruthy();
  expect(optionsMock).not.toHaveBeenCalled();
  expect(comparisonMock).not.toHaveBeenCalled();
});

it("reads both marginal families separately from the joint difference", async () => {
  comparisonMock.mockImplementation((_r, _h, _i, _v, request) =>
    Promise.resolve(
      response(
        request.family_root,
        request.comparison_family_root,
        request.comparison_family_root
          ? 7
          : request.family_root === "f1"
            ? 2
            : 4,
      ) as never,
    ),
  );
  render(
    <FamilyComparisons
      value={value}
      research="r"
      resultHandle="saved"
      initialSelection={{
        family_root: "f1",
        comparison_family_root: "f2",
        contrast_id: "a→b",
      }}
    />,
  );
  await screen.findByLabelText("组间关联差点区间图");
  expect(screen.getByText("2 [-0.1, 0.5]")).toBeTruthy();
  expect(screen.getByText("4 [-0.1, 0.5]")).toBeTruthy();
  expect(screen.getByText("7 [-0.1, 0.5]")).toBeTruthy();
  expect(comparisonMock.mock.calls.map((c) => c[4])).toEqual(
    expect.arrayContaining([
      { family_root: "f1", contrast_id: "a→b" },
      { family_root: "f2", contrast_id: "a→b" },
      { family_root: "f1", comparison_family_root: "f2", contrast_id: "a→b" },
    ]),
  );
});
it("preserves exact single-family and pair discussion references and selection callbacks", async () => {
  const onSelectionChange = vi.fn();
  render(
    <FamilyComparisons
      value={value}
      research="r"
      resultHandle="saved"
      onSelectionChange={onSelectionChange}
      initialSelection={{ family_root: "small", contrast_id: "a→b" }}
    />,
  );
  await screen.findByLabelText("单语系关联点区间图");
  expect(
    (screen.getByLabelText("比较另一语系") as HTMLSelectElement).disabled,
  ).toBe(true);
  const setData = vi.fn();
  fireEvent.dragStart(screen.getByText("small · 类别甲 → 类别乙"), {
    dataTransfer: { setData },
  });
  expect(JSON.parse(setData.mock.calls[0][1]).references[0]).toMatchObject({
    kind: "result",
    result_handle: "saved",
    input_id: value.input.input_id,
    content_result_id: value.result_id,
    family_comparison: { family_root: "small", contrast_id: "a→b" },
  });
  fireEvent.change(screen.getByLabelText("查看语系"), {
    target: { value: "f1" },
  });
  expect(onSelectionChange).toHaveBeenLastCalledWith({
    family_root: "f1",
    contrast_id: "a→b",
  });
});
it("reopens selections and puts each pair in its exact discussion reference", async () => {
  const view = render(
    <FamilyComparisons
      value={value}
      research="r"
      resultHandle="saved"
      initialSelection={{
        family_root: "f1",
        comparison_family_root: "f2",
        contrast_id: "a→b",
      }}
    />,
  );
  await screen.findByLabelText("组间关联差点区间图");
  const setData = vi.fn();
  fireEvent.dragStart(screen.getByText("f2 − f1 · 类别甲 → 类别乙"), {
    dataTransfer: { setData },
  });
  expect(
    JSON.parse(setData.mock.calls[0][1]).references[0].family_comparison,
  ).toEqual({
    family_root: "f1",
    comparison_family_root: "f2",
    contrast_id: "a→b",
  });
  view.rerender(
    <FamilyComparisons
      value={value}
      research="r"
      resultHandle="saved"
      initialSelection={{ family_root: "f3", contrast_id: "a→c" }}
    />,
  );
  await waitFor(() =>
    expect((screen.getByLabelText("查看语系") as HTMLSelectElement).value).toBe(
      "f3",
    ),
  );
  expect((screen.getByLabelText("X 对比") as HTMLSelectElement).value).toBe(
    "a→c",
  );
  expect(
    (screen.getByLabelText("比较另一语系") as HTMLSelectElement).value,
  ).toBe("");
  expect(screen.queryByLabelText("组间关联差点区间图")).toBeNull();
});
it("notifies the parent when contrast changes or the family selection is cleared", async () => {
  const onSelectionChange = vi.fn();
  render(
    <FamilyComparisons
      value={value}
      research="r"
      resultHandle="saved"
      onSelectionChange={onSelectionChange}
      initialSelection={{ family_root: "f1", contrast_id: "a→b" }}
    />,
  );
  await screen.findByLabelText("单语系关联点区间图");
  fireEvent.change(screen.getByLabelText("X 对比"), {
    target: { value: "a→c" },
  });
  expect(onSelectionChange).toHaveBeenLastCalledWith(undefined);
  fireEvent.change(screen.getByLabelText("查看语系"), {
    target: { value: "f1" },
  });
  await screen.findByLabelText("单语系关联点区间图");
  fireEvent.change(screen.getByLabelText("查看语系"), {
    target: { value: "" },
  });
  expect(onSelectionChange).toHaveBeenLastCalledWith(undefined);
});
it("does not substitute the first contrast when reopening an unknown contrast", async () => {
  render(
    <FamilyComparisons
      value={value}
      research="r"
      resultHandle="saved"
      initialSelection={{ family_root: "f1", contrast_id: "retired" }}
    />,
  );
  expect((await screen.findByRole("alert")).textContent).toContain(
    "X 对比在此结果中不可用",
  );
  expect(optionsMock).not.toHaveBeenCalled();
  expect(comparisonMock).not.toHaveBeenCalled();
});
it("does not replace an unavailable saved pair with a single-family estimate", async () => {
  render(
    <FamilyComparisons
      value={value}
      research="r"
      resultHandle="saved"
      initialSelection={{
        family_root: "small",
        comparison_family_root: "f2",
        contrast_id: "a→b",
      }}
    />,
  );
  expect((await screen.findByRole("alert")).textContent).toContain(
    "未替换为单语系读数",
  );
  expect(comparisonMock).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("比较另一语系"), {
    target: { value: "" },
  });
  await screen.findByLabelText("单语系关联点区间图");
  expect(screen.queryByRole("alert")).toBeNull();
});
it("clears a previous error when the same selection is successfully revisited", async () => {
  comparisonMock.mockRejectedValueOnce(new Error("暂时读取失败"));
  render(
    <FamilyComparisons
      value={value}
      research="r"
      resultHandle="saved"
      initialSelection={{ family_root: "f1", contrast_id: "a→b" }}
    />,
  );
  await screen.findByRole("alert");
  fireEvent.change(screen.getByLabelText("查看语系"), {
    target: { value: "f2" },
  });
  await screen.findByLabelText("单语系关联点区间图");
  fireEvent.change(screen.getByLabelText("查看语系"), {
    target: { value: "f1" },
  });
  await screen.findByLabelText("单语系关联点区间图");
  expect(screen.queryByRole("alert")).toBeNull();
});
it("shows compact significant figures without rounding tiny nonzero effects to zero", async () => {
  comparisonMock.mockResolvedValue({
    ...response(),
    comparison: {
      ...response().comparison,
      log_odds: { ...posterior, median: 0.0000000123456 },
      odds_ratio: { ...posterior, median: 1.23456789 },
    },
  } as never);
  render(
    <FamilyComparisons
      value={value}
      research="r"
      resultHandle="saved"
      initialSelection={{ family_root: "f1", contrast_id: "a→b" }}
    />,
  );
  await screen.findByLabelText("单语系关联点区间图");
  expect(screen.getByText("1.235e-8 [-0.1, 0.5]")).toBeTruthy();
  expect(screen.getByText("OR 1.235 [-0.1, 0.5]").getAttribute("title")).toBe(
    "1.235 [-0.1, 0.5]",
  );
});

it("restores and reads a directed reverse contrast without negating a forward interval", async () => {
  optionsMock.mockResolvedValue({ ...options, contrast_id: "b→a" } as never);
  comparisonMock.mockImplementation((_r, _h, _i, _v, request) =>
    Promise.resolve({
      ...response(request.family_root, request.comparison_family_root),
      comparison: {
        ...response(request.family_root, request.comparison_family_root)
          .comparison,
        contrast_id: request.contrast_id,
        log_odds: { ...posterior, median: -0.31, q025: -0.73, q975: 0.17 },
      },
    } as never),
  );
  render(
    <FamilyComparisons
      value={value}
      research="r"
      resultHandle="saved"
      initialSelection={{
        family_root: "f1",
        comparison_family_root: "f2",
        contrast_id: "b→a",
      }}
    />,
  );
  await screen.findByLabelText("组间关联差点区间图");
  expect((screen.getByLabelText("X 对比") as HTMLSelectElement).value).toBe(
    "b→a",
  );
  expect(optionsMock.mock.calls[0][4]).toBe("b→a");
  expect(comparisonMock.mock.calls.map((c) => c[4])).toEqual([
    { family_root: "f1", contrast_id: "b→a" },
    { family_root: "f2", contrast_id: "b→a" },
    { family_root: "f1", comparison_family_root: "f2", contrast_id: "b→a" },
  ]);
  expect(screen.getAllByText("-0.31 [-0.73, 0.17]")).toHaveLength(3);
  expect(screen.queryByRole("alert")).toBeNull();
});
