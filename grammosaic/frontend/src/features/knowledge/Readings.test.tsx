// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, request } from "../../shared/api/client";
import { CompareEditions } from "./CompareEditions";
import { ContrastFigure, type Comparison } from "./ContrastFigure";
import { EditionText, PersonalDetail } from "./Readings";
import { RelatedReadings } from "./RelatedReadings";
import { type Edition } from "./editions";

vi.mock("../../shared/api/client", async (original) => ({
  ...(await original<typeof import("../../shared/api/client")>()),
  request: vi.fn(),
}));
const fetchItem = vi.mocked(request);

it("keeps private matches separate and clears stale results on a new lookup", async () => {
  fetchItem.mockResolvedValueOnce({
    items: [{ id: "a", title: "私人标题" }],
    total: 1,
  });
  const view = render(<RelatedReadings research="r" query="" />);
  expect(fetchItem).not.toHaveBeenCalled();
  view.rerender(<RelatedReadings research="r" query="WALS 88A" />);
  await screen.findByRole("button", { name: "个人笔记 1" });
  expect(screen.queryByText("私人标题")).toBeNull();
  expect(JSON.parse(String(fetchItem.mock.calls[0][1]?.body))).toEqual({
    collection: "personal",
    query: "WALS 88A",
    limit: 1,
  });
  view.rerender(<RelatedReadings research="r" query="WALS 87A" />);
  expect(screen.queryByRole("button", { name: "个人笔记 1" })).toBeNull();
});
afterEach(() => {
  cleanup();
  fetchItem.mockReset();
});

it("offers the column selector without comparing every field with itself", async () => {
  const entry = {
    id: "a",
    collection: "study",
    revision: 1,
    statement: "保留两列",
    title: "词表",
    table: { fields: { g: "原判", h: "词形" } },
  } as unknown as Edition;
  fetchItem.mockResolvedValueOnce({ items: [entry], total: 1 });
  render(<CompareEditions entry={entry} research="r" select={vi.fn()} />);
  fireEvent.click(await screen.findByText("比较本表中的两列"));
  expect(fetchItem).toHaveBeenCalledTimes(1);
  expect(screen.queryByText("按同名列核对")).toBeNull();
  fireEvent.click(screen.getByText("按题意选择对应列"));
  fireEvent.click(screen.getByText("添加一组对应列"));
  for (const name of ["前者字段 1", "后者字段 1"]) {
    fireEvent.change(screen.getByLabelText(name), { target: { value: "g" } });
  }
  const confirm = screen.getByText("核对所选列") as HTMLButtonElement;
  expect(confirm.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("后者字段 1"), {
    target: { value: "h" },
  });
  fetchItem.mockResolvedValueOnce({
    left: entry,
    right: entry,
    membership: { common: 3, left_only: 0, right_only: 0 },
    sources: { overlap: [], left: [], right: [] },
    fields: [
      {
        left: { meaning: "原判", field: "g" },
        right: { meaning: "词形", field: "h" },
        relation: "unresolved",
        raw_equal: 2,
        raw_different: 1,
      },
    ],
  });
  fireEvent.click(confirm);
  await screen.findByText(/同表逐行核对/);
  expect(screen.queryByText("保留两列")).toBeNull();
  expect(JSON.parse(String(fetchItem.mock.calls[1][1]?.body)).fields).toEqual([
    { left: "g", right: "h", relation: "unresolved" },
  ]);
});

function data(): Comparison {
  const frame = (id: string) => ({
    title: "社会",
    revision: 1,
    criteria: {
      label: id,
      id,
      outcome: "y",
      where: {},
      group: { column: "g", reference: "0", comparison: "1" },
    },
    outcome_meaning: "偏好",
    outcome_label: "记有偏好",
    group_labels: { reference: "同称组", focal: "区分组" },
    included: 3,
    considered: 3,
    excluded: 0,
    overlapping_reasons: {},
  });
  const group = (group: "reference" | "focal", n: number) => ({
    group,
    estimate: 1 / n,
    observed_event_count: 1,
    observed_units: n,
    contributing_units: n,
    weight_denominator: n,
    weighted_numerator: 1,
  });
  return {
    left: frame("初读"),
    right: frame("复读"),
    event: "1",
    unit: "社会",
    question: "两组相差多少？",
    fixed_outcome: true,
    changes: { group_changed: 1 },
    directions: [{ from: "focal", to: "reference", count: 1 }],
    membership: { shared: 3, left_only: 0, right_only: 0 },
    changed_conditions: ["资料", "分法"],
    stages: [
      {
        label: "初读",
        stage: "left",
        scope: "共同样本",
        show: true,
        origin: "left",
        weight_origin: "left",
        units: 3,
        language_ids: 2,
        estimate: -0.5,
        groups: [group("reference", 1), group("focal", 2)],
      },
    ],
  };
}
it("keeps the comparison direction and opens the exact members of each count", async () => {
  const select = vi.fn();
  render(<ContrastFigure research="r" data={data()} select={select} />);
  expect(screen.getByText(/区分组转为同称组的有 1 条/)).toBeTruthy();
  expect(screen.getByText("-50.00 个百分点")).toBeTruthy();
  expect(screen.getByText(/同时改变的条件无法单独归因/)).toBeTruthy();
  for (const [part, pattern] of [
    [true, /区分组，符合条件 1 条/],
    [false, /区分组，全部纳入 2 条/],
  ] as const) {
    const target = { kind: "knowledge", id: "a", row_indices: [part ? 7 : 9] };
    const key = part ? "A5" : "A6";
    fetchItem.mockResolvedValueOnce({
      records: [
        {
          key: [key],
          left: {
            value: "1",
            group: "focal",
            weight: 1,
            excluded_by: [],
            target,
          },
        },
      ],
      matched: part ? 1 : 2,
    });
    fireEvent.click(screen.getByRole("button", { name: pattern }));
    await screen.findByText(key);
    expect(
      JSON.parse(String(fetchItem.mock.calls.at(-1)?.[1]?.body)).contribution,
    ).toEqual({ stage: "left", group: "focal", numerator: part });
    fireEvent.click(screen.getByRole("button", { name: "区分组，记有偏好" }));
    expect(select).toHaveBeenLastCalledWith(target);
  }
});

it("keeps separate estimates readable without claiming zero overlap", async () => {
  const result = data();
  result.membership = null;
  result.identity = { status: "unresolved", reason: "尚未核对观察范围。" };
  result.fixed_outcome = null;
  result.changes = {};
  result.directions = [];
  result.stages[0].scope = "本表样本";
  render(<ContrastFigure research="r" data={result} select={vi.fn()} />);
  expect(screen.getByText(/尚未核对观察范围/)).toBeTruthy();
  expect(screen.queryByText(/没有共同记录/)).toBeNull();
  expect(screen.queryByRole("button", { name: /共同/ })).toBeNull();
  fetchItem.mockResolvedValueOnce({
    records: [{ key: ["01"], left: { value: "1", excluded_by: [] } }],
    matched: 1,
  });
  fireEvent.click(screen.getByRole("button", { name: /区分组，符合条件/ }));
  await screen.findByText("未作对应");
  expect(
    JSON.parse(String(fetchItem.mock.calls[0][1]?.body)).contribution.stage,
  ).toBe("left");
});

it("replays a saved crosswalk and shows both original record keys", async () => {
  const result = data();
  result.left.criteria.language = result.right.criteria.language = "lang";
  result.changes.language_cluster_changed = 1;
  result.key_alignment = {
    basis: "据野外手册核对原始编号。",
    pairs: [{ left: ["01"], right: ["9"] }],
  };
  fetchItem.mockResolvedValueOnce({
    records: [
      {
        key: ["01"],
        left: {
          key: ["01"],
          language_id: "angl1262",
          value: "1",
          excluded_by: [],
        },
        right: {
          key: ["9"],
          language_id: "ewee1241",
          value: "1",
          excluded_by: [],
        },
      },
    ],
    matched: 1,
  });
  render(<ContrastFigure research="r" data={result} select={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "共同 3" }));
  await screen.findByText("01 ↔ 9");
  expect(screen.getByText(/1 条记录的语言标识不同/)).toBeTruthy();
  expect(screen.getByText(/angl1262/)).toBeTruthy();
  expect(screen.getByText(/ewee1241/)).toBeTruthy();
  expect(
    JSON.parse(String(fetchItem.mock.calls[0][1]?.body)).key_alignment,
  ).toEqual(result.key_alignment);
});

it("offers both estimates before an optional declaration and reuses it for the trial", async () => {
  const entry = {
    id: "a",
    collection: "study",
    revision: 1,
    statement: "两表独立",
    title: "最初记录",
    table: { unit: "观察", key: ["id"], fields: { id: "编目号", y: "值" } },
  } as unknown as Edition;
  const other = { ...entry, id: "b", title: "复核记录" };
  const pair = {
    left: entry,
    right: other,
    sources: { overlap: [], left: [], right: [] },
    unit_labels_equal: true,
    identity: { status: "unresolved", reason: "两表尚未对应。" },
  };
  fetchItem
    .mockResolvedValueOnce({ items: [other], total: 1 })
    .mockResolvedValueOnce(pair);
  render(<CompareEditions research="r" entry={entry} select={vi.fn()} />);
  fireEvent.click(await screen.findByText("复核记录"));
  await screen.findByText(/两表尚未对应/);
  expect(screen.getByText("试算两种读法下的比例")).toBeTruthy();
  expect(screen.queryByLabelText("查看记录范围")).toBeNull();
  const basis = "复用同一份观察清单和编号。";
  fetchItem.mockResolvedValueOnce({
    ...pair,
    identity: { status: "declared", reason: "按完整键对应。" },
    key_alignment: { basis },
    membership: { common: 2, left_only: 0, right_only: 0 },
  });
  fireEvent.click(screen.getByText(/说明两表可按相同键值/));
  fireEvent.change(screen.getByLabelText(/为什么两表/), {
    target: { value: basis },
  });
  fireEvent.click(screen.getByText("本次按相同键值核对"));
  await screen.findByText(/共同记录 2 条/);
  expect(
    JSON.parse(String(fetchItem.mock.calls[2][1]?.body)).key_alignment,
  ).toEqual({ basis });
  fireEvent.click(screen.getByText("试算两种读法下的比例"));
  fireEvent.change(screen.getByLabelText("比较的问题"), {
    target: { value: "比例有变化吗" },
  });
  fireEvent.change(screen.getByLabelText("两边都计入分子的取值"), {
    target: { value: "1" },
  });
  for (const field of screen.getAllByLabelText(/^结果/)) {
    fireEvent.change(field, { target: { value: "y" } });
  }
  fetchItem.mockResolvedValueOnce(data());
  fireEvent.click(screen.getByText("按所选条件试算"));
  await screen.findByText("-50.00 个百分点");
  expect(
    JSON.parse(String(fetchItem.mock.calls[3][1]?.body)).key_alignment,
  ).toEqual({ basis });
  fetchItem.mockResolvedValueOnce(pair);
  fireEvent.click(screen.getByText("取消本次对应"));
  await screen.findByText(/两表尚未对应/);
  expect(screen.queryByText("-50.00 个百分点")).toBeNull();
});

it("does not offer to retry a revoked citation, but permits retrying an interrupted read", async () => {
  fetchItem
    .mockRejectedValueOnce(new ApiError(503, "暂时无法连接"))
    .mockRejectedValueOnce(new ApiError(404, "不存在"));
  render(
    <PersonalDetail summary={{ id: "x" }} research="r" select={vi.fn()} />,
  );
  fireEvent.click(await screen.findByRole("button", { name: "重试读取" }));
  await waitFor(() =>
    expect(screen.getByText(/这版笔记已撤回或无法访问/)).toBeTruthy(),
  );
  expect(screen.queryByRole("button", { name: "重试读取" })).toBeNull();
});

it("keeps one working review form when the same edition is marked, refreshed and unmarked", async () => {
  const edition = (checked_sources: number[]) => (
    <EditionText entry={{
      collection: "study", kind: "annotation", id: "same", revision: 1,
      sources: [{ label: "原表第一行", address: { type: "code" } }],
      review: { checked_sources },
    } as unknown as Edition} research="r" select={vi.fn()} />
  );
  fetchItem.mockResolvedValue({});
  const view = render(edition([]));
  for (const undo of [false, true]) {
    fireEvent.click(screen.getByRole("button", { name: "标记核读" }));
    fireEvent.click(screen.getByRole("checkbox", { name: /原表第一行/ }));
    if (undo) fireEvent.change(screen.getByRole("combobox"), { target: { value: "undo" } });
    fireEvent.click(screen.getByRole("button", { name: "保存核读范围" }));
    await waitFor(() => expect(screen.queryByText("保存核读范围")).toBeNull());
    const next = undo ? [] : [0];
    view.rerender(edition(next));
    view.rerender(edition(next));
    expect(screen.getByText(/已核对 .* 处来源/).textContent).toBe(`已核对 ${next.length} / 1 处来源`);
    expect(screen.getByRole("button", { name: "按问题采用" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "留给今后研究" })).toBeTruthy();
  }
});
