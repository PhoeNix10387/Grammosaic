// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, request } from "../../shared/api/client";
import { CompareEditions, PairView } from "./CompareEditions";
import { ContrastFigure, type Comparison } from "./ContrastFigure";
import { EditionText, PersonalDetail, Readings } from "./Readings";
import { EditionActions } from "./EditionActions";
import { Decisions } from "./Decisions";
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

it("keeps the unfinished study note when folding it and reviewing personal notes", async () => {
  fetchItem.mockResolvedValue({ items: [], total: 0 });
  render(<Readings research="r" select={vi.fn()} />);
  const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
  const draft = () => screen.getByRole("textbox", { name: "比较判据" });
  await screen.findByText(/核对原行或原文/);
  press("新建比较判据");
  fireEvent.change(draft(), { target: { value: "亲属称谓按世代区分" } });
  press("本研究");
  expect(draft()).toHaveProperty("value", "亲属称谓按世代区分");
  press("收起编辑");
  expect(screen.queryByRole("textbox", { name: "比较判据" })).toBeNull();
  press("新建比较判据");
  expect(draft()).toHaveProperty("value", "亲属称谓按世代区分");
  press("个人笔记");
  await screen.findByText(/明确留给今后研究/);
  expect(screen.queryByRole("button", { name: "存入本研究" })).toBeNull();
  press("本研究");
  expect(draft()).toHaveProperty("value", "亲属称谓按世代区分");
  await waitFor(() => expect(fetchItem).toHaveBeenCalledTimes(3));
  expect(fetchItem.mock.calls.every(([path]) => path.endsWith("/find"))).toBe(true);
});

function edition(id: string, revision: number): Edition {
  return {
    id,
    series: "same-reading",
    created_at: "2026-12-28T08:00:00Z",
    revision,
    collection: "study",
    title: "缺席标记",
    kind: "annotation",
    source_count: 1,
    sources: [{
      key: "sheet-comment",
      role: "original",
      address: { type: "upload" },
      label: "原行",
      target: { kind: "upload", id: "sheet", column: "注释", row_indices: [0] },
    }],
    target: { kind: "knowledge", id },
    statement: "原码为零，注释仍有疑问。",
    recorded_by: "assistant",
  };
}

it("shows the complete table, excerpts and selected files before a retained edition is saved", async () => {
  const entry = edition("grid", 2);
  entry.kind = "coding";
  entry.sources = ["甲语", "乙语"].map(label => ({...entry.sources[0], label, excerpt: label}));
  entry.table = {
    rows: 23, fields: {lang: "语言"}, key: ["lang"], unit: "language", sha256: "hash",
    origin: "artifact", linked_inputs: ["data.csv"],
    recipe: {
      language: "python", entry: "classify.py", output: "table.csv", scripts_available: true,
      scripts: {"classify.py": "hash"}, parameters_required: true, parameters_available: true,
      inputs: [{name: "data.csv", available: true, format:"csv", sha256: "hash", kind:"upload"}],
    },
  };
  const view = render(<EditionActions entry={entry} research="r" select={vi.fn()} />);
  fireEvent.click(screen.getByText("留给今后研究"));
  const scope = () => screen.getByText(/^包含完整编码表/).textContent!;
  expect(scope()).toContain("23 行）及来源行对应表");
  expect(scope()).not.toMatch(/原文|classify.py|data.csv/);
  fireEvent.change(screen.getByLabelText("保留内容"), {target:{value:"excerpts"}});
  fireEvent.click(screen.getByText("另存复算资料（可选）"));
  fireEvent.click(screen.getByLabelText("实际执行的脚本"));
  fireEvent.click(screen.getByLabelText("运行参数与内嵌数据"));
  fireEvent.click(screen.getByLabelText(/整份输入/));
  fireEvent.click(screen.getByText("另存复算资料（可选）"));
  expect(scope()).toMatch(/全部 2 处.*脚本 classify.py.*运行参数.*整份输入文件 data.csv/);
  expect(fetchItem).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("保留内容"), {target:{value:"locations"}});
  expect(screen.queryByText(/^包含完整编码表/)).toBeNull();
  fetchItem.mockResolvedValueOnce([{retention:"locations"}]);
  fireEvent.click(screen.getByText("确认保存"));
  await screen.findByText(/已存入个人笔记/);
  expect(JSON.parse(String(fetchItem.mock.calls[0][1]?.body)).entries).toEqual([
    {id:entry.id, include:"locations", scripts:false, parameters:false, input_files:[]},
  ]);
  view.rerender(<EditionActions entry={{...entry, collection:"personal", retention:"excerpts"}} research="r" select={vi.fn()} />);
  fireEvent.click(screen.getByText("另存到本研究"));
  expect(scope()).toMatch(/全部 2 处.*脚本 classify.py.*运行参数.*整份输入文件 data.csv/);
});

it("suggests the displayed rows without marking them when only a source is confirmed", async () => {
  const entry = {...edition("grid", 2), kind:"coding", table:{rows:24}} as Edition;
  render(<Decisions entry={entry} research="r" select={vi.fn()}
    selection={{kind:"knowledge", id:entry.id, row_indices:[3,8]}} />);
  fireEvent.click(screen.getByText("标记核读"));
  expect((screen.getByLabelText("亲自核过的记录序号") as HTMLInputElement).value).toBe("");
  expect(screen.getByText("填入正在查看的 2 行")).toBeTruthy();
  fireEvent.click(screen.getByLabelText(/原行/));
  fetchItem.mockResolvedValueOnce({});
  fireEvent.click(screen.getByText("保存核读范围"));
  await screen.findByText(/核读范围已保存/);
  expect(JSON.parse(String(fetchItem.mock.calls[0][1]?.body)).entries).toEqual([
    {id:entry.id, accept_rule:false, row_indices:[], source_indices:[0], undo:false},
  ]);
});

it("keeps adoptions on their exact edition when another source has a newer revision", async () => {
  const select = vi.fn();
  const first = edition("one", 1);
  const second = { ...edition("two", 2), scope: "仅调查点甲" };
  fetchItem.mockResolvedValueOnce({
    items: [second, first],
    total: 2,
    current_uses: [
      { edition_id: first.id, question_id: "a", question: "原表取值", purpose: "复现原码" },
      { edition_id: second.id, question_id: "b", question: "缺席的证据", purpose: "确定性" },
    ],
    newer_revisions: { one: 3, two: 3 },
  });
  render(<Readings research="r" source={first.sources[0].target!} select={select} />);
  const original = await screen.findByRole("button", { name: /复现原码/ });
  const revised = screen.getByRole("button", { name: /确定性/ });
  expect(original.textContent).toContain("第 1 版");
  expect(original.textContent).not.toContain("确定性");
  expect(revised.textContent).toContain("仅调查点甲");
  expect(revised.textContent).not.toContain("复现原码");
  expect(screen.getAllByText("另有第 3 版")).toHaveLength(2);
  fireEvent.click(original);
  fireEvent.click(revised);
  expect(select.mock.calls).toEqual([[first.target], [second.target]]);
  expect(fetchItem).toHaveBeenCalledTimes(1);
  expect(JSON.parse(String(fetchItem.mock.calls[0][1]?.body)).source).toEqual(first.sources[0].target);
});

it("never treats a retained location as a local interpretation", () => {
  const entry = { ...edition("local", 1), retention: "locations" as const };
  const select = vi.fn();
  render(<EditionText entry={entry} research="r" select={select} />);
  expect(screen.queryByText("按问题采用")).toBeNull();
  expect(screen.getByText(/要用于判读，请先修订笔记/)).toBeTruthy();
  fireEvent.click(screen.getByText("记录与出处"));
  fireEvent.click(screen.getByText("查看原件"));
  expect(select).toHaveBeenCalledWith(entry.sources[0].target);
  expect(fetchItem).not.toHaveBeenCalled();
});

it("opens only matching editions and changes a named purpose in the explicitly chosen question", async () => {
  const select = vi.fn();
  const first = edition("one", 1), second = edition("two", 2);
  const other = { ...edition("other", 2), series: "another" };
  const use = (id: string, purpose: string, edition?: Edition) => ({
    id, decision: { purpose }, edition, reason: "判读依据 " + id,
  });
  const response = {
    questions: [
      { id: "a", version: 1, question: "原表取值", uses: [
        use("first", "复现", first), use("parallel", "另一次核读", other),
      ] },
      { id: "b", version: 7, question: "缺席的证据", uses: [
        use("second", "复现", second), use("undone", "已停止的用途"),
      ] },
    ],
  };
  render(<EditionText entry={first} research="r" select={select} />);
  expect(fetchItem).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("记录与出处"));
  fireEvent.click(screen.getByText("查看原件"));
  expect(select).toHaveBeenCalledWith(first.sources[0].target);
  fetchItem.mockResolvedValueOnce(response);
  fireEvent.click(screen.getByText("按问题采用"));
  const list = within(await screen.findByRole("list", { name: "各问题采用的版本" }));
  expect(list.getAllByRole("listitem")).toHaveLength(2);
  expect(list.queryByText(/另一次核读|已停止的用途/)).toBeNull();
  expect(list.getByText("采用本版（第 1 版）")).toBeTruthy();
  fireEvent.click(list.getByText("查看采用的第 2 版"));
  expect(select).toHaveBeenLastCalledWith(second.target);
  const choice = screen.getByLabelText("研究问题") as HTMLSelectElement;
  expect(choice.value).toBe("");
  expect(screen.queryByLabelText("判断依据")).toBeNull();
  fireEvent.change(choice, { target: { value: "a" } });
  fireEvent.click(screen.getByRole("button", { name: "复现" }));
  expect(screen.getByText("撤回这项采用")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("判断依据"), { target: { value: "甲问题" } });
  fireEvent.change(choice, { target: { value: "b" } });
  fireEvent.click(screen.getByRole("button", { name: "复现" }));
  expect((screen.getByLabelText("判断依据") as HTMLTextAreaElement).value).toBe("");
  expect(fetchItem).toHaveBeenCalledTimes(1);
  fetchItem.mockResolvedValueOnce({});
  fireEvent.change(screen.getByLabelText("判断依据"), { target: { value: "乙问题" } });
  fireEvent.click(screen.getByText("改用当前查看的版本"));
  await screen.findByText(/缺席的证据.*复现.*已采用第 1 版/);
  expect(JSON.parse(String(fetchItem.mock.calls[1][1]?.body))).toMatchObject({
    decision: {
      question_id: "b", purpose: "复现", expected_question_version: 7,
      previous_id: "second", edition_id: "one",
    },
    reason: "乙问题",
  });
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

it("describes source coincidences without exposing digests or claiming independence", () => {
  render(<PairView select={vi.fn()} data={{
    left: edition("first", 1), right: edition("second", 1), alignment: "none",
    unit_labels_equal: false, sources: { left: [], right: [], overlap: [
      { by:"file", key:"internal-digest", left:[1], right:[2] },
      { by:"native_row", key:["wals","release-id",42], left:[0], right:[0] },
      { by:"physical_page", key:["internal-digest",146], left:[1], right:[2] },
    ] },
  }} />);
  fireEvent.click(screen.getByText(/两处依据有交集/));
  expect(screen.getByText(/同一文件的同一物理页.*第 146 页/)).toBeTruthy();
  expect(screen.getByText(/同一版数据库的同一观察行/)).toBeTruthy();
  expect(screen.getByText(/同一份文件/)).toBeTruthy();
  expect(screen.queryByText(/internal-digest|release-id/)).toBeNull();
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

it("leaves carrying source judgments into a revision up to the researcher", async () => {
  const entry = edition("named", 2);
  entry.sources.push({ ...entry.sources[0], key: "another" });
  entry.relations = [{left: 0, right: 1, relation:"unresolved", basis:"未读到原句。"}];
  render(<EditionActions entry={entry} research="r" select={vi.fn()} />);
  fireEvent.click(screen.getByText("修订笔记"));
  const carry = screen.getByLabelText(/新版沿用这 1 条出处关系/) as HTMLInputElement;
  expect(carry.checked).toBe(false);
  fireEvent.click(carry);
  fetchItem.mockResolvedValueOnce({ id: "saved" });
  fireEvent.click(screen.getByText("保存为新版"));
  await waitFor(() => expect(fetchItem).toHaveBeenCalled());
  expect(JSON.parse(String(fetchItem.mock.calls[0][1]?.body)).keep_relations).toBe(true);
});

it("attributes directional source judgments to this edition and keeps source positions distinct", () => {
  const entry = edition("copy", 3);
  entry.sources = ["上传原件", "馆藏本", "数据库引文"].map(label => ({...entry.sources[0], label}));
  entry.relations = [
    {left: 2, right: 0, relation: "transcription", basis: "转引原书第 52 页。"},
    {left: 1, right: 0, relation: "includes", basis: "还包括附录。"},
    {left: 1, right: 2, relation: "independent_readings", basis: "逐词释义不同。"},
  ];
  const view = render(<EditionText entry={entry} research="r" select={vi.fn()} />);
  fireEvent.click(screen.getByText("记录与出处"));
  const judgments = screen.getByLabelText("本版来源关系判读");
  for (const phrase of ["第 3 版　助手", "出处 3 与出处 1 转录了同一条观察", "转引原书第 52 页。", "出处 2 的范围包含出处 1",
    "出处 2 与出处 3 对同一材料各自判读"]) expect(judgments.textContent).toContain(phrase);
  expect(screen.getByText("出处 3").parentElement?.textContent).toContain("数据库引文");
  const images = entry.sources.map(s => ({ ...s, address: { type: "page_image" } }));
  images[2].key = "crop";
  view.rerender(<EditionText entry={{ ...entry, sources: images }} research="r" select={vi.fn()} />);
  expect(judgments.textContent).toContain("出处 2 与出处 1 指向相同的书页区域");
  expect(screen.getAllByText(/同一文件的同一页、同一区域/)).toHaveLength(1);
  view.rerender(<EditionText entry={edition("old", 2)} research="r" select={vi.fn()} />);
  expect(screen.queryByLabelText("本版来源关系判读")).toBeNull();
});
