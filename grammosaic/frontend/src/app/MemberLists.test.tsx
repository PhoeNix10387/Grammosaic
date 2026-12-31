// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  BrowseMembers,
  KeepMembers,
  MemberListScope,
} from "../shared/MemberLists";
import type { ListPage, ListRule } from "../shared/api/memberLists";
import { material } from "../test/materials";
import { MemberListManager } from "./MemberListManager";
import { materialExploration } from "./explorationPages";
import { useMemberListTitles } from "./useMemberListTitles";

HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
HTMLDialogElement.prototype.close = function () {
  this.open = false;
};
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const root = "/api/researches/project/member-lists";
const measure = material({ id: "wals:37A", sha256: "v1" }, "冠词");
const source = {
  ...materialExploration(["number"]),
  common_sample_ref: "sample:a",
  object_keys: ["wals:fin", "wals:hun"],
};
const rule: ListRule = {
  sample_ref: "sample:a",
  audit: {
    base: "joint",
    codes: [{ column_id: "number", codes: ["2"] }],
    complement: false,
    by: ["wals_family"],
    group: ["Uralic"],
  },
};
const member = (label: string, id: string) => ({
  label,
  language_keys: ["wals:" + id],
  society_key: null,
});
const finnish = member("Finnish", "fin"),
  hungarian = member("Hungarian", "hun"),
  estonian = member("Estonian", "est");
const original: ListPage = {
  summary: {
    title: "名词复数",
    ref: "list:a",
    edition: 1,
    count: 2,
    parent_ref: null,
    created_at: "2026-01-01",
    added_count: 0,
    removed_count: 0,
    rule,
  },
  source,
  alongside: null,
  members: [finnish, hungarian],
  rule_columns: [{ id: "number", title: "复数", levels: { "2": "必标复数" } }],
  added: [],
  removed: [],
};
const next: ListPage = {
  ...original,
  source: null,
  summary: {
    ...original.summary,
    ref: "list:b",
    edition: 2,
    parent_ref: "list:a",
    added_count: 1,
    removed_count: 1,
    rule: { ...rule, sample_ref: "sample:b" },
  },
  members: [finnish, estonian],
  added: [estonian],
  removed: [hungarian],
};
const frame = {
  sample_ref: "sample:a",
  count: 5,
  columns: [{ id: "number", measurement_id: "wals:33A", name: "复数" }],
};
const tables = {
  samples: [
    frame,
    { ...frame, sample_ref: "sample:b", count: 4 },
    { ...frame, sample_ref: "nested", member_list_ref: "list:a" },
    { ...frame, sample_ref: "hypothesis", counterfactual: true },
  ],
};
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const change = (el: HTMLElement, value: string) =>
  fireEvent.change(el, { target: { value } });

function mount(available = [measure]) {
  const open = vi.fn(),
    sample = vi.fn();
  const fetch =
    vi.fn<(path: string, options: RequestInit) => Promise<Response>>();
  vi.stubGlobal("fetch", fetch);
  render(
    <MemberListManager
      research="project"
      available={available}
      open={open}
      sample={sample}
    >
      <KeepMembers source={source} />
      <BrowseMembers />
    </MemberListManager>,
  );
  return { open, sample, fetch };
}

it("keeps a manual selection verbatim and opens a different measurement with only its saved list reference", async () => {
  const { open, fetch } = mount();
  fetch.mockResolvedValueOnce(
    Response.json({
      ...original,
      summary: { ...original.summary, rule: null },
    }),
  );
  fireEvent.click(button("保存名单"));
  change(screen.getByLabelText("名单名称"), " 名词复数 ");
  fireEvent.click(button("保存固定名单"));
  const destination = await screen.findByLabelText(/用这份名单查/);
  expect(fetch).toHaveBeenCalledTimes(1);
  const [url, options] = fetch.mock.calls[0];
  expect([url, options.method, JSON.parse(String(options.body))]).toEqual([
    root,
    "POST",
    { title: "名词复数", source },
  ]);
  expect(screen.queryByRole("button", { name: "按条件重筛" })).toBeNull();
  change(destination, measure.id);
  fireEvent.click(button("查看分布"));
  expect(open).toHaveBeenCalledWith(
    {
      kind: "exploration",
      query: {
        variables: [measure.id],
        member_list_ref: "list:a",
        offset: 0,
        limit: 100,
      },
      reading: { view: "distribution" },
    },
    { ...original.summary, rule: null },
  );
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("shares list titles with new tabs and resolves restored tabs in one directory read scoped to this study", async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(Response.json([original.summary, next.summary]))
    .mockResolvedValueOnce(Response.json([]));
  vi.stubGlobal("fetch", fetch);
  const { result, rerender } = renderHook(
    ({ id, refs }) => useMemberListTitles(id, refs),
    { initialProps: { id: "project", refs: [] as string[] } },
  );
  act(() => result.current.remember(original.summary));
  rerender({ id: "project", refs: ["list:a"] });
  expect(result.current.get("list:a")).toEqual({
    ref: "list:a",
    title: "名词复数",
    edition: 1,
    count: 2,
  });
  expect(fetch).not.toHaveBeenCalled();
  rerender({ id: "project", refs: ["list:b", "list:a", "list:b"] });
  await waitFor(() => expect(result.current.get("list:b")?.edition).toBe(2));
  rerender({ id: "project", refs: ["list:a", "list:b"] });
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch.mock.calls[0][0]).toBe(root);
  rerender({ id: "other", refs: ["list:a"] });
  expect(result.current.get("list:a")).toBeUndefined();
  await waitFor(() =>
    expect(fetch.mock.calls[1][0]).toBe("/api/researches/other/member-lists"),
  );
});

it("requires a complete rule and lets the researcher keep just the selection after verification fails", async () => {
  const { fetch } = mount();
  fetch
    .mockResolvedValueOnce(Response.json(tables))
    .mockResolvedValueOnce(
      Response.json({
        columns: [{ id: "number", title: "复数", levels: { "2": "后缀" } }],
        groups: { wals_family: ["Uralic"] },
      }),
    )
    .mockResolvedValueOnce(
      Response.json({ detail: "重筛范围与选区有差异" }, { status: 409 }),
    )
    .mockResolvedValueOnce(
      Response.json({
        ...original,
        summary: { ...original.summary, rule: null },
      }),
    );
  fireEvent.click(button("保存名单"));
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(await screen.findByRole("checkbox", { name: /后缀/ }));
  expect(fetch.mock.calls[1][0]).toBe(
    root + "/rule-fields?sample_ref=sample%3Aa",
  );
  const frames = screen.getByLabelText(/用哪张表核对/) as HTMLSelectElement;
  expect(Array.from(frames.options, (o) => o.value)).toEqual([
    "",
    "sample:a",
    "sample:b",
  ]);
  change(screen.getByLabelText(/限定语系/), "wals_family");
  expect(button("核对并保存").matches(":disabled")).toBe(true);
  change(screen.getByLabelText(/组别/), "Uralic");
  fireEvent.click(button("核对并保存"));
  expect((await screen.findByRole("alert")).textContent).toContain(
    "重筛范围与选区有差异",
  );
  expect(JSON.parse(String(fetch.mock.calls[2][1].body))).toMatchObject({
    source,
    rule,
  });
  fireEvent.click(screen.getByRole("checkbox", { name: /同时保留/ }));
  fireEvent.click(button("保存固定名单"));
  await screen.findByLabelText(/用这份名单查/);
  expect(JSON.parse(String(fetch.mock.calls[3][1].body))).not.toHaveProperty(
    "rule",
  );
});

it("reapplies to an independent table, distinguishes entry from exit and resolves the original edition", async () => {
  const { fetch, sample } = mount();
  fetch
    .mockResolvedValueOnce(Response.json([original.summary]))
    .mockResolvedValueOnce(Response.json(original))
    .mockResolvedValueOnce(Response.json(tables))
    .mockResolvedValueOnce(Response.json(next))
    .mockResolvedValueOnce(Response.json(original));
  fireEvent.click(button("样本名单"));
  fireEvent.click(await screen.findByRole("button", { name: /名词复数/ }));
  fireEvent.click(await screen.findByRole("button", { name: "按条件重筛" }));
  expect(screen.getByText(/必标复数（2）/)).toBeTruthy();
  const select = (await screen.findByLabelText(
    /重筛依据/,
  )) as HTMLSelectElement;
  expect(Array.from(select.options, (o) => o.value)).toEqual(["", "sample:b"]);
  change(select, "sample:b");
  expect(button("先查看所选样本表")).toBeTruthy();
  fireEvent.click(button("核对变化并保存"));
  const previous = await screen.findByRole("button", { name: "查看上一版" });
  const [url, options] = fetch.mock.calls[3];
  expect([url, options.method, JSON.parse(String(options.body))]).toEqual([
    root + "/reapply",
    "POST",
    { ref: "list:a", sample_ref: "sample:b" },
  ]);
  const members = (label: RegExp) =>
    within(screen.getByText(label).closest("details")!);
  expect(members(/^新增 1/).getByText("Estonian")).toBeTruthy();
  expect(members(/^退出 1/).getByText("Hungarian")).toBeTruthy();
  expect(members(/^原始记录/).queryByText("Hungarian")).toBeNull();
  fireEvent.click(previous);
  await screen.findByText("Hungarian");
  expect(fetch.mock.calls[4][0]).toBe(root + "/list%3Aa");
  expect(screen.queryByText("Estonian")).toBeNull();
  fireEvent.click(button("查看筛选原表"));
  expect(sample).toHaveBeenCalledWith("sample:a");
});

it("separates unmatched members from matched but unusable observations without a write context", () => {
  render(
    <>
      <KeepMembers source={source} />
      <MemberListScope
        reading={{
          title: "配对记录",
          ref: "list:a",
          count: 7,
          matched: 5,
          unmatched: [
            { ...finnish, reason: "ambiguous" },
            { ...hungarian, society_key: "soc:1", reason: "changed_pair" },
          ],
        }}
        usable={3}
        candidates={5}
      />
    </>,
  );
  expect(screen.queryByRole("button", { name: "保存名单" })).toBeNull();
  const scope = screen.getByRole("group", { name: "固定名单范围" });
  expect(scope.textContent).toMatch(
    /原名单 7 条.*未对应 2 条.*本次可用 3 条.*未纳入 2 条/,
  );
  fireEvent.click(button(/未对应/));
  const reasons = within(screen.getByRole("dialog")).getAllByRole("listitem");
  expect(reasons[0].textContent).toMatch(/Finnish.*多条/);
  expect(reasons[1].textContent).toMatch(/Hungarian.*配对已改变/);
});

it("creates a conditional list from a table without inventing a manual selection", async () => {
  const { fetch, open } = mount();
  const allUsable = {
    sample_ref: "sample:a",
    audit: { base: "joint", codes: [], complement: false },
  };
  fetch
    .mockResolvedValueOnce(Response.json([]))
    .mockResolvedValueOnce(Response.json({ samples: [{ ...frame, count: 2 }] }))
    .mockResolvedValueOnce(Response.json({ columns: [], groups: {} }))
    .mockResolvedValueOnce(
      Response.json({
        ...original,
        source: null,
        summary: { ...original.summary, rule: allUsable },
      }),
    );
  fireEvent.click(button("样本名单"));
  fireEvent.click(button("按条件选取"));
  change(screen.getByLabelText("名单名称"), "名词复数");
  const option = await screen.findByRole("option", { name: /共同可用/ });
  change(option.closest("select")!, "sample:a");
  const base = await screen.findByLabelText(/起始范围/);
  expect(base).toHaveProperty("value", "joint");
  expect(screen.queryByRole("button", { name: "仅使用起始范围" })).toBeNull();
  expect(screen.queryByLabelText(/限定语系/)).toBeNull();
  expect(screen.queryByText(/同一列内/)).toBeNull();
  expect(screen.getByText("各项均可用")).toBeTruthy();
  expect(button("核对并保存")).toHaveProperty("disabled", false);
  expect(fetch).toHaveBeenCalledTimes(3);
  fireEvent.click(button("核对并保存"));
  await screen.findByRole("button", { name: "按条件重筛" });
  expect(JSON.parse(String(fetch.mock.calls[3][1].body))).toEqual({
    title: "名词复数",
    rule: allUsable,
  });
  expect(screen.queryByRole("button", { name: "回到原选区" })).toBeNull();
  expect(open).not.toHaveBeenCalled();
});

it("keeps saved members readable without an empty measurement or reapply picker", async () => {
  const { fetch } = mount([]);
  fetch
    .mockResolvedValueOnce(Response.json([original.summary]))
    .mockResolvedValueOnce(Response.json(original))
    .mockResolvedValueOnce(Response.json({ samples: [frame] }));
  fireEvent.click(button("样本名单"));
  fireEvent.click(await screen.findByRole("button", { name: /名词复数/ }));
  await screen.findByText("Finnish");
  expect(screen.queryByLabelText(/用这份名单查/)).toBeNull();
  expect(screen.queryByRole("button", { name: "查看分布" })).toBeNull();
  expect(screen.getByText(/先从查找与导入/)).toBeTruthy();
  fireEvent.click(button("按条件重筛"));
  await screen.findByRole("button", { name: "核对变化并保存" });
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(screen.getByText(/重新读取这几项测量的当前版本/)).toBeTruthy();
  expect(fetch).toHaveBeenCalledTimes(3);
});

it("requires a new choice if the selected reapply table has disappeared", async () => {
  const { fetch } = mount();
  fetch
    .mockResolvedValueOnce(Response.json([original.summary]))
    .mockResolvedValueOnce(Response.json(original))
    .mockResolvedValueOnce(Response.json(tables))
    .mockResolvedValueOnce(Response.json({ samples: [frame] }));
  fireEvent.click(button("样本名单"));
  fireEvent.click(await screen.findByRole("button", { name: /名词复数/ }));
  const review = await screen.findByRole("button", { name: "按条件重筛" });
  fireEvent.click(review);
  change(await screen.findByLabelText(/重筛依据/), "sample:b");
  fireEvent.click(review);
  fireEvent.click(review);
  await screen.findByText(/所选样本表不可用/);
  expect(button("核对变化并保存")).toHaveProperty("disabled", true);
  expect(screen.queryByRole("button", { name: "先查看所选样本表" })).toBeNull();
  change(screen.getByLabelText(/重筛依据/), "");
  expect(button("核对变化并保存")).toHaveProperty("disabled", false);
  expect(fetch).toHaveBeenCalledTimes(4);
});
