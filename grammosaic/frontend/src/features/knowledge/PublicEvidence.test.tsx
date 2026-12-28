// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiError, request } from "../../shared/api/client";
import { EditionText, type Edition } from "./Readings";

vi.mock("../../shared/api/client", async (original) => ({
  ...(await original<typeof import("../../shared/api/client")>()),
  request: vi.fn(),
}));
const fetchItem = vi.mocked(request);
afterEach(() => {
  cleanup();
  fetchItem.mockReset();
});

function reading(
  address: Edition["sources"][number]["address"] = { type: "public" },
  research = "study",
) {
  const entry = {
    collection: "study",
    kind: "annotation",
    id: "q/1",
    revision: 1,
    title: "编码核对",
    sources: [
      { label: "私有资料", address: { type: "upload" } },
      {
        label: "资料出处",
        address,
        excerpt: { code_id: "A", comment: "Uncertain." },
      },
    ],
  } as unknown as Edition;
  return <EditionText entry={entry} research={research} select={vi.fn()} />;
}

function open(address?: Edition["sources"][number]["address"]) {
  const view = render(reading(address));
  fireEvent.click(screen.getByText("记录与出处"));
  expect(fetchItem).not.toHaveBeenCalled();
  expect(screen.getByText("Uncertain.")).toBeTruthy();
  return view;
}

it("keeps rereading strict and compares only the selected source on demand", async () => {
  open();
  fetchItem.mockRejectedValueOnce(new ApiError(409, "所用版本已变"));
  fireEvent.click(screen.getByText("核对公共原表"));
  await screen.findByText(/所用版本已变/);
  const path = "/researches/study/knowledge/editions/q%2F1/public/1";
  expect(fetchItem.mock.calls.map(([url]) => url)).toEqual([path]);
  fetchItem.mockResolvedValueOnce({
    status: "changed",
    saved_version: "v1",
    current_version: "v2",
    saved_record: { comment: "Uncertain.", language_id: "A04" },
    saved_meaning: { category: { name: "No" } },
    current_meaning: { category: { name: "Yes" } },
    differences: {
      record: {
        code_id: { saved: 0, current: 1 },
        comment: { saved: "Uncertain.", current: "New reading" },
      },
      variable: { description: { saved: "Broad", current: "Narrow" } },
      codes: {
        C: { saved: { name: "Other" }, current: null },
        D: { saved: null, current: { name: "New class" } },
      },
    },
  });
  fireEvent.click(screen.getByText("与当前库对照"));
  const table = within(await screen.findByRole("table"));
  expect(fetchItem.mock.calls.map(([url]) => url)).toEqual([
    path,
    path + "?compare=true",
  ]);
  expect(screen.queryByText(/所用版本已变/)).toBeNull();
  expect(screen.getByText(/原码的含义/)).toBeTruthy();
  for (const text of [
    "0 No",
    "1 Yes",
    "Uncertain.",
    "New reading",
    "Broad",
    "Narrow",
    "Other",
    "不再列出",
  ])
    expect(table.getByText(text)).toBeTruthy();
  expect(table.queryByText("New class")).toBeNull();
  fireEvent.click(screen.getByText(/查看其余/));
  expect(table.getByText("New class")).toBeTruthy();
  fireEvent.click(screen.getByText("版本与原记录"));
  expect(screen.getByText(/记录时.*v1/)).toBeTruthy();
  expect(screen.getByText(/当前库.*v2/)).toBeTruthy();
  expect(screen.getByText("A04")).toBeTruthy();
  fireEvent.click(screen.getByText("收起对照"));
  expect(screen.queryByRole("table")).toBeNull();
});

it.each([
  ["same_version", "资料版本相同"],
  ["same_content", "资料版本已更新，这处内容一致"],
  ["unresolved", "无法确认这处来源"],
  ["not_frozen", "无法据此核对或复算"],
  ["unavailable", "当前资料库暂时无法读取"],
])("explains %s without inferring a change", async (status, message) => {
  open();
  fetchItem.mockResolvedValueOnce({ status });
  fireEvent.click(screen.getByText("与当前库对照"));
  await screen.findByText(new RegExp(message));
  expect(screen.queryByRole("table")).toBeNull();
});

it("flags a removed category even if the cited code still exists", async () => {
  open({ type: "measurement", measurement: "dplace:EA012" });
  expect(screen.queryByText("核对公共原表")).toBeNull();
  fetchItem.mockResolvedValueOnce({
    status: "changed",
    differences: {
      codes: { old: { saved: { name: "Retired class" }, current: null } },
    },
  });
  fireEvent.click(screen.getByText("与当前库对照"));
  await screen.findByText(/分类已调整/);
  expect(screen.getByText("Retired class")).toBeTruthy();
});

it.each([
  [
    "value_raw",
    { record: { comment: { saved: "A", current: "B" } } },
    "原值未变。注释有变化。",
    "注释",
  ],
  [
    "code_id",
    { codes: { A: { saved: { name: "Old" }, current: null } } },
    "类别代码未变。分类已调整",
    "类别 A",
  ],
  [
    "value_raw",
    { domain: { missing_markers: { saved: [""], current: ["", "0"] } } },
    "原值未变。缺失标记有变",
    "空字符串、0",
  ],
])(
  "distinguishes an unchanged %s from changes in its context",
  async (field, differences, message, cell) => {
    const address = { type: "public", field };
    open(address);
    fetchItem.mockResolvedValueOnce({
      status: "changed",
      source_address: address,
      selected_field_changed: false,
      differences,
    });
    fireEvent.click(screen.getByText("与当前库对照"));
    const table = within(await screen.findByRole("table"));
    expect(screen.getByRole("status").textContent).toContain(message);
    expect(table.getByText(cell)).toBeTruthy();
  },
);

it("shows a changed selected field before other changed cells and distinguishes a removed column", async () => {
  const address = { type: "public", field: "value_raw" };
  open(address);
  const context = Object.fromEntries(
    ["a", "b", "c", "d"].map((name) => [name, { saved: 1, current: 2 }]),
  );
  fetchItem.mockResolvedValueOnce({
    status: "changed",
    source_address: address,
    selected_field_changed: true,
    current_record: { a: 2, b: 2, c: 2, d: 2 },
    differences: {
      record: { ...context, value_raw: { saved: 0, current: null } },
    },
  });
  fireEvent.click(screen.getByText("与当前库对照"));
  const table = within(await screen.findByRole("table"));
  expect(screen.getByRole("status").textContent).toBe("原值有变化。");
  expect(table.getAllByRole("rowheader")[0].textContent).toBe("原值");
  expect(table.getByText("不再列出此字段")).toBeTruthy();
});

it("does not claim the quoted words changed when only a section digest differs", async () => {
  const address = { type: "document", text_range: [5, 12] };
  open(address);
  fetchItem.mockResolvedValueOnce({
    status: "changed",
    source_address: address,
    differences: { text: { saved: "old-digest", current: "new-digest" } },
  });
  fireEvent.click(screen.getByText("与当前库对照"));
  await screen.findByText(/核对这段引文是否受影响/);
  expect(screen.queryByText(/digest/)).toBeNull();
});

it("does not display document digests as changed text", async () => {
  open({ type: "document" });
  fetchItem.mockResolvedValueOnce({
    status: "changed",
    differences: { text: { saved: "old-digest", current: "new-digest" } },
  });
  fireEvent.click(screen.getByText("与当前库对照"));
  await screen.findByText(/原文已有改动/);
  expect(screen.queryByText(/digest/)).toBeNull();
});

it("discards pending comparisons when switching studies and skips private inputs", async () => {
  const view = open();
  fetchItem.mockReturnValueOnce(new Promise(() => {}));
  fireEvent.click(screen.getByText("与当前库对照"));
  const signal = fetchItem.mock.calls[0][1]?.signal;
  view.rerender(reading({ type: "public" }, "another"));
  expect(signal?.aborted).toBe(true);
  expect(fetchItem).toHaveBeenCalledTimes(1);
  for (const address of [
    { type: "measurement", measurement: "upload:my_file" },
    { type: "public", path: "/items" },
  ]) {
    view.rerender(reading(address));
    expect(screen.queryByText("与当前库对照")).toBeNull();
  }
});
