// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "../../shared/api/client";
import { reportApi, type EditableText, type ProgressReport } from "../../shared/api/report";
import type { Study } from "../../shared/study";
import { ReportEditing } from "./ReportEditing";
import { ReportPanel } from "./ReportPanel";
import { reportDate } from "./reportEdition";

vi.mock("../../shared/api/report", () => ({
  reportApi: {
    list: vi.fn(), read: vi.fn(), changes: vi.fn(), decide: vi.fn(),
    primary: vi.fn(), text: vi.fn(), replace: vi.fn(),
  },
}));

const study = { server: { id: "r" } } as unknown as Study;
const first: ProgressReport = {
  id: "original", research_id: "r", title: "语系内比较", publication: "published",
  created_at: "2026-11-01T08:37:00Z",
  edition: { work_id: "work", number: 1, editor: "assistant", delivered_at: "2026-12-18T09:37:00Z" },
  html: "<p>差距缩小。</p>",
};
const second: ProgressReport = {
  ...first, id: "second", html: "<p>在这批语系中，差距缩小。</p>",
  edition: {
    work_id: "work", number: 2, editor: "assistant", previous_id: first.id,
    delivered_at: "2026-12-20T12:41:00Z", changed_paths: ["p_2233445566778899"],
  },
};
const part: EditableText = { path: "p_2233445566778899", field: "text", before: "差距缩小。" };
const draft = "这组观察不足以说明差距稳定缩小。";
const comparison = {
  base_id: first.id, report_id: second.id, partial: false, reason: "只有部分语系可比。",
  changes: [{ path: part.path, before: part.before, after: "在这批语系中，差距缩小。",
    manual_fields: [] as string[], citations_changed: false, moved:false, disposition:"retained" as const, links: [] }],
};
const button = (name: string) => screen.getByRole("button", { name });
const click = (name: string) => fireEvent.click(button(name));

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  vi.mocked(reportApi.text).mockResolvedValue([part]);
  vi.mocked(reportApi.list).mockResolvedValue([first]);
  vi.mocked(reportApi.read).mockImplementation(async (_, id) => {
    if (id === first.id) return first;
    if (id === second.id) return second;
    throw new Error("这份报告不存在");
  });
});
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

it("opens citation-only changes before adoption and keeps the selected judgment address", async () => {
  const pending = { ...first, suggestion: { report_id: second.id, paths: ["p_2233445566778899"], reason: comparison.reason } };
  const target = { kind: "knowledge", id: "note-one", version: "edition-two" } as const;
  vi.mocked(reportApi.list).mockResolvedValue([pending]);
  vi.mocked(reportApi.changes).mockResolvedValue({
    ...comparison, decision_required: true, changes: [{
      ...comparison.changes[0], after: part.before, citations_changed: true, links: [
        { label: "Davison & Hinkley (1997)", change: "removed", url: "https://doi.org/10.1017/CBO9780511802843" },
        { label: "仅用于本语系的试算", change: "added" },
        { label: "查看本版编码或笔记", change: "added", target },
      ],
    }],
  });
  const onOriginal = vi.fn();
  render(<ReportPanel study={study} onOriginal={onOriginal} />);
  await screen.findByTitle("研究报告预览");
  click("查看修订建议");
  const old = await screen.findByRole("link", { name: "Davison & Hinkley (1997)" });
  expect(old.closest("details")?.open).toBe(true);
  expect(old.closest("div")?.textContent).toContain("拟移除");
  expect(old.getAttribute("rel")).toContain("noreferrer");
  expect(screen.getByText("仅用于本语系的试算").closest("div")?.textContent).toContain("拟新增");
  expect(screen.getAllByText(part.before)).toHaveLength(1);
  click("查看本版编码或笔记");
  expect(onOriginal).toHaveBeenCalledWith({ kind: "evidence", target }, expect.objectContaining({ id: first.id }));
  expect(reportApi.decide).not.toHaveBeenCalled();
});

it("can defer a suggestion and publishes exactly once only after explicit acceptance", async () => {
  const pending = { ...first, suggestion: { report_id: second.id, paths: ["p_2233445566778899"], reason: comparison.reason } };
  vi.mocked(reportApi.list).mockResolvedValue([pending]);
  vi.mocked(reportApi.changes).mockResolvedValue({ ...comparison, decision_required: true });
  let complete!: (id: string) => void;
  vi.mocked(reportApi.decide).mockImplementation(() => new Promise(resolve => { complete = resolve; }));
  const onEdit = vi.fn();
  render(<ReportPanel study={study} onEdit={onEdit} />);
  const frame = await screen.findByTitle("研究报告预览");
  expect(frame.getAttribute("srcdoc")).toBe(first.html);
  expect(screen.getByRole("time").getAttribute("datetime")).toBe(first.edition!.delivered_at);
  click("查看修订建议");
  await screen.findByText(comparison.reason);
  click("稍后看");
  await waitFor(() => expect(reportApi.list).toHaveBeenCalledTimes(2));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(reportApi.decide).not.toHaveBeenCalled();
  expect(onEdit).not.toHaveBeenCalled();

  click("查看修订建议");
  const accept = await screen.findByRole("button", { name: "采用并保存为新版" });
  fireEvent.click(accept);
  fireEvent.click(accept);
  expect(button("不采用这次修订")).toHaveProperty("disabled", true);
  expect(reportApi.decide).toHaveBeenCalledExactlyOnceWith("r", first.id, {
    report_id: second.id, decision: "accept",
  });
  expect(frame.getAttribute("srcdoc")).toBe(first.html);
  expect(reportApi.read).toHaveBeenCalledTimes(1);
  expect(onEdit).not.toHaveBeenCalled();
  vi.mocked(reportApi.list).mockResolvedValue([second, first]);
  await act(async () => complete(second.id));
  await waitFor(() => expect(frame.getAttribute("srcdoc")).toBe(second.html));
  expect(onEdit).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByRole("button", { name: "查看修订建议" })).toBeNull();
});

it("keeps an old message's edition and its delivery date when comparing a published revision", async () => {
  vi.mocked(reportApi.list).mockResolvedValue([second, first]);
  vi.mocked(reportApi.changes).mockResolvedValue({ ...comparison, decision_required: false });
  const view = render(<ReportPanel study={study} reportId={first.id} />);
  const frame = await screen.findByTitle("研究报告预览");
  const picker = await screen.findByRole("combobox", { name: "已保存报告" });
  expect(picker).toHaveProperty("value", first.id);
  const old = screen.getByRole("option", { name: /旧版.*第 1 版/ });
  const current = screen.getByRole("option", { name: /第 2 版/ });
  expect(old.title).toContain(first.edition!.delivered_at!);
  expect(current.title).toContain(second.edition!.delivered_at!);
  expect(old.textContent).toContain(reportDate(first.edition!.delivered_at!));
  expect(current.textContent).toContain(reportDate(second.edition!.delivered_at!));
  click("查看第 2 版");
  fireEvent.click(await screen.findByRole("button", { name: "对照上一版" }));
  await screen.findByText(comparison.reason);
  expect(reportApi.changes).toHaveBeenCalledExactlyOnceWith(
    "r", first.id, second.id, expect.any(AbortSignal),
  );
  expect(screen.queryByRole("button", { name: "采用并保存为新版" })).toBeNull();
  click("阅读上一版");
  await waitFor(() => expect(frame.getAttribute("srcdoc")).toBe(first.html));
  expect(picker).toHaveProperty("value", first.id);
  expect(reportApi.decide).not.toHaveBeenCalled();

  view.rerender(<ReportPanel study={study} reportId={second.id} />);
  await waitFor(() => expect(frame.getAttribute("srcdoc")).toBe(second.html));
  view.rerender(<ReportPanel study={study} reportId={first.id} />);
  await waitFor(() => expect(frame.getAttribute("srcdoc")).toBe(first.html));
});

it("distinguishes repeated captions and edits the chosen occurrence only", async () => {
  const caption: EditableText = { ...part, field: "caption", before: "地区分布" };
  const other = { ...caption, path: "p_9900112233445566" };
  vi.mocked(reportApi.text).mockResolvedValue([caption, other]);
  vi.mocked(reportApi.replace).mockResolvedValue("manual");
  render(<ReportEditing item={first} reports={[first]} onSaved={vi.fn()} />);
  click("编辑与维护");
  const location = await screen.findByRole("combobox", { name: "修改位置" });
  expect(screen.getAllByRole("option").map(i => i.textContent)).toEqual([
    "图注（第 1 处）　地区分布", "图注（第 2 处）　地区分布",
  ]);
  fireEvent.change(location, { target: { value: "1" } });
  fireEvent.change(screen.getByRole("textbox", { name: "改为" }), { target: { value: draft } });
  click("保存为新版");
  await waitFor(() => expect(reportApi.replace).toHaveBeenCalledExactlyOnceWith("r", first.id, {
    ...other, after: draft, operation_id: expect.any(String),
  }));
});

it("saves only the selected field and reuses the edit identity on a retry", async () => {
  const onSaved = vi.fn();
  const title: EditableText = { path: "title", field: "title", before: first.title };
  vi.mocked(reportApi.text).mockResolvedValue([title, part]);
  vi.mocked(reportApi.replace)
    .mockRejectedValueOnce(new Error("回执未收到"))
    .mockResolvedValueOnce("manual");
  render(<ReportEditing item={first} reports={[first]} onSaved={onSaved} />);
  click("编辑与维护");
  const location = await screen.findByRole("combobox", { name: "修改位置" });
  fireEvent.change(location, { target: { value: "1" } });
  const field = screen.getByRole("textbox", { name: "改为" });
  expect(field).toHaveProperty("value", part.before);
  fireEvent.change(field, { target: { value: draft } });
  fireEvent.change(location, { target: { value: "0" } });
  click("继续编辑");
  expect(field).toHaveProperty("value", draft);
  expect(button("阅读与维护")).toHaveProperty("disabled", true);
  click("保存为新版");
  await screen.findByText("回执未收到");
  expect(reportApi.replace).toHaveBeenCalledExactlyOnceWith("r", first.id, {
    ...part, after: draft, operation_id: expect.stringMatching(/\S+/),
  });
  expect(onSaved).not.toHaveBeenCalled();
  click("保存为新版");
  await waitFor(() => expect(onSaved).toHaveBeenCalledExactlyOnceWith("manual"));
  const attempts = vi.mocked(reportApi.replace).mock.calls;
  expect(attempts).toHaveLength(2);
  expect(attempts[1]).toEqual(attempts[0]);
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("keeps the typed text and finds the same field of this work on conflict", async () => {
  const other = {
    ...second, id: "another", edition: { ...second.edition!, work_id: "other-work", number: 3 },
  };
  const onSaved = vi.fn();
  vi.mocked(reportApi.list).mockResolvedValue([other, first, second]);
  vi.mocked(reportApi.text).mockResolvedValueOnce([part]).mockResolvedValueOnce([
    { ...part, field: "qualification", before: "不是正文。" },
    { ...part, before: "其他窗口已修改此段。" },
  ]);
  vi.mocked(reportApi.replace).mockRejectedValue(new ApiError(409, "版本冲突"));
  render(<ReportEditing item={first} reports={[first]} onSaved={onSaved} />);
  click("编辑与维护");
  const field = await screen.findByRole("textbox", { name: "改为" });
  fireEvent.change(field, { target: { value: draft } });
  click("保存为新版");
  const warning = await screen.findByRole("alert");
  expect(warning.textContent).toContain(part.before);
  expect(warning.textContent).toContain("其他窗口已修改此段。");
  expect(warning.textContent).not.toContain("不是正文。");
  expect(reportApi.text).toHaveBeenLastCalledWith("r", second.id);
  expect(field).toHaveProperty("readOnly", true);
  expect(field).toHaveProperty("value", draft);
  expect(screen.queryByRole("button", { name: "保存为新版" })).toBeNull();
  expect(onSaved).not.toHaveBeenCalled();
  click("查看新版");
  expect(onSaved).toHaveBeenCalledExactlyOnceWith(second.id);
  expect(reportApi.replace).toHaveBeenCalledTimes(1);
});

it("retains a draft if a publication arrives while the researcher is typing", async () => {
  const onEdit = vi.fn();
  const view = render(<ReportPanel study={study} onEdit={onEdit} />);
  await screen.findByTitle("研究报告预览");
  click("编辑与维护");
  const field = await screen.findByRole("textbox", { name: "改为" });
  fireEvent.change(field, { target: { value: draft } });

  vi.mocked(reportApi.list).mockResolvedValue([second, first]);
  view.rerender(<ReportPanel study={study} onEdit={onEdit} savedEvent="publication" />);
  await screen.findByRole("option", { name: /第 2 版/ });
  expect(screen.getByRole("textbox", { name: "改为" })).toHaveProperty("value", draft);
  expect(reportApi.read).toHaveBeenCalledTimes(1);
  expect(reportApi.replace).not.toHaveBeenCalled();
  vi.mocked(reportApi.replace).mockRejectedValue(new ApiError(409, "版本冲突"));
  click("保存为新版");
  await screen.findByText(/本次修改没有写入/);
  expect(reportApi.replace).toHaveBeenCalledExactlyOnceWith("r", first.id,
    expect.objectContaining({ ...part, after: draft }));
  expect(field).toHaveProperty("value", draft);
  expect(field).toHaveProperty("readOnly", true);
  click("取消");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByRole("button", { name: "编辑与维护" })).toBeNull();
  expect(screen.getByRole("combobox", { name: "已保存报告" })).toHaveProperty("value", first.id);
  click("查看第 2 版");
  await screen.findByRole("button", { name: "编辑与维护" });
  expect(screen.getByRole("combobox", { name: "已保存报告" })).toHaveProperty("value", second.id);
  expect(onEdit).not.toHaveBeenCalled();
});

it("switches the primary work without inheriting permission to draft revisions", async () => {
  const previous = {
    ...first, id: "other", title: "位置注释",
    edition: { ...first.edition!, work_id: "prior" },
    primary: { work_id: "prior", maintain: true },
  };
  const onSaved = vi.fn();
  vi.mocked(reportApi.primary).mockResolvedValue({ work_id: "work", maintain: false });
  render(<ReportEditing item={first} reports={[previous, first]} onSaved={onSaved} />);
  click("编辑与维护");
  await screen.findByRole("textbox", { name: "改为" });
  click("阅读与维护");
  const maintain = screen.getByRole("checkbox", { name: /允许助手/ });
  expect(maintain).toHaveProperty("disabled", true);
  expect(screen.getByText(/原报告停止自动拟稿/).textContent).toContain(previous.title);
  const select = screen.getByRole("checkbox", { name: "设为主要报告" });
  fireEvent.click(select);
  expect(maintain).toHaveProperty("checked", false);
  fireEvent.click(maintain);
  expect(maintain).toHaveProperty("checked", true);
  fireEvent.click(select);
  fireEvent.click(select);
  expect(maintain).toHaveProperty("checked", false);
  expect(reportApi.primary).not.toHaveBeenCalled();
  click("保存设置");
  await waitFor(() => expect(onSaved).toHaveBeenCalledExactlyOnceWith(first.id));
  expect(reportApi.primary).toHaveBeenCalledExactlyOnceWith("r", {
    expected: previous.primary, report_id: first.id, maintain: false,
  });
  expect(reportApi.replace).not.toHaveBeenCalled();
  expect(reportApi.decide).not.toHaveBeenCalled();
});

const otherPath = "p_9900112233445566";
const target = { kind: "knowledge", id: "note-one", version: "edition-two" } as const;
const split = {
  ...comparison, report_id: "proposed", partial: true, decision_required: true,
  changes: [
    { ...comparison.changes[0], manual_fields: ["text"] },
    { ...comparison.changes[0], path: otherPath, after: part.before, citations_changed: true,
      links: [{ label: "查看所引笔记", change: "added" as const, target }] },
  ],
};
const proposed = {
  ...first, edition: { ...first.edition!, manual_fields: { [part.path]: ["text"], [otherPath]: ["text"] } },
  suggestion: { report_id: split.report_id, paths: [part.path, otherPath], reason: comparison.reason },
};
const remaining = { report_id: "remaining", paths: [otherPath], reason: comparison.reason };
const boxes = () => screen.getAllByRole("checkbox") as HTMLInputElement[];
async function openSplit() {
  vi.mocked(reportApi.list).mockResolvedValue([proposed]);
  vi.mocked(reportApi.changes).mockResolvedValue(split);
  vi.mocked(reportApi.read).mockResolvedValueOnce(proposed);
  const onEdit = vi.fn(), onOriginal = vi.fn();
  const panel = render(<ReportPanel study={study} onOriginal={onOriginal} onEdit={onEdit} />);
  await screen.findByTitle("研究报告预览");
  click("查看修订建议");
  await screen.findByText(comparison.reason);
  return { panel, onEdit, onOriginal };
}

it("accepts only the chosen path, keeping history and the remaining proposal independently addressable", async () => {
  const { onEdit } = await openSplit();
  expect(boxes().map(box => box.checked)).toEqual([false, false]);
  expect(button("采用所选并保存为新版")).toHaveProperty("disabled", true);
  expect(button("不采用所选")).toHaveProperty("disabled", true);
  expect(screen.getAllByText(/采用会替换你改写的正文/)).toHaveLength(1);
  expect(screen.getByText("此处含研究者改写的文字。")).toBeTruthy();
  click("选择全部");
  expect(boxes().map(box => box.checked)).toEqual([true, true]);
  click("清除选择");
  fireEvent.click(boxes()[0]);
  expect(screen.getByText(/未选 1 处仍待决定/)).toBeTruthy();
  vi.mocked(reportApi.decide).mockResolvedValueOnce(second.id);
  vi.mocked(reportApi.list).mockResolvedValue([{ ...second, suggestion: remaining }, first]);
  click("采用所选并保存为新版");
  await screen.findByRole("button", { name: "对照上一版" });
  expect(reportApi.decide).toHaveBeenCalledExactlyOnceWith("r", first.id, {
    report_id: "proposed", decision: "accept", paths: [part.path],
  });
  expect(reportApi.read).toHaveBeenLastCalledWith("r", second.id, expect.any(AbortSignal));
  expect(onEdit).toHaveBeenCalledOnce();
  vi.mocked(reportApi.changes).mockResolvedValueOnce({
    ...split, partial: false, base_id: second.id, report_id: remaining.report_id, changes: [split.changes[1]],
  });
  click("查看修订建议");
  await screen.findByText(comparison.reason);
  expect(reportApi.changes).toHaveBeenLastCalledWith("r", second.id, "remaining", expect.any(AbortSignal));
  expect(screen.queryByRole("checkbox")).toBeNull();
  click("稍后看");
  vi.mocked(reportApi.changes).mockResolvedValueOnce({ ...comparison, decision_required: false });
  click("对照上一版");
  await screen.findByText(comparison.reason);
  expect(reportApi.changes).toHaveBeenLastCalledWith("r", first.id, second.id, expect.any(AbortSignal));
  click("阅读上一版");
  await waitFor(() => expect(screen.getByTitle("研究报告预览").getAttribute("srcdoc")).toBe(first.html));
  expect(onEdit).toHaveBeenCalledOnce();
});

it("replays an uncertain refusal with its exact scope and refreshes the proposal on the same edition", async () => {
  await openSplit();
  vi.mocked(reportApi.decide)
    .mockRejectedValueOnce(new ApiError(0, "回执未收到"))
    .mockResolvedValueOnce(first.id);
  fireEvent.click(boxes()[0]);
  click("不采用所选");
  await screen.findByText("回执未收到");
  expect(boxes()[1].disabled).toBe(true);
  vi.mocked(reportApi.list).mockResolvedValue([{ ...first, suggestion: remaining }]);
  click("重试原决定");
  await waitFor(() => expect(reportApi.list).toHaveBeenCalledTimes(2));
  expect(reportApi.read).toHaveBeenCalledTimes(1);
  expect(vi.mocked(reportApi.decide).mock.calls).toEqual(Array(2).fill([
    "r", first.id, { report_id: "proposed", decision: "decline", paths: [part.path] },
  ]));
  vi.mocked(reportApi.changes).mockResolvedValueOnce({
    ...split, report_id: remaining.report_id, changes: [split.changes[1]], partial: false,
  });
  click("查看修订建议");
  await screen.findByText(comparison.reason);
  expect(reportApi.changes).toHaveBeenLastCalledWith("r", first.id, remaining.report_id, expect.any(AbortSignal));
  expect(screen.queryByRole("checkbox")).toBeNull();
});

it("stops stale decisions after a conflict and requires a fresh selection", async () => {
  await openSplit();
  fireEvent.click(boxes()[1]);
  vi.mocked(reportApi.decide).mockRejectedValueOnce(new ApiError(409, "建议已经变动"));
  click("采用所选并保存为新版");
  await screen.findByText("建议已经变动");
  expect(screen.queryByRole("button", { name: "不采用所选" })).toBeNull();
  expect(boxes()[0].disabled).toBe(true);
  click("刷新报告列表");
  await waitFor(() => expect(reportApi.list).toHaveBeenCalledTimes(2));
  click("查看修订建议");
  await screen.findByText(comparison.reason);
  expect(boxes().map(box => box.checked)).toEqual([false, false]);
  expect(reportApi.decide).toHaveBeenCalledExactlyOnceWith("r", first.id, {
    report_id: "proposed", decision: "accept", paths: [otherPath],
  });
});

it("restores the source and provisional choice on return, without deciding or rearranging the passages", async () => {
  const { panel, onOriginal } = await openSplit();
  fireEvent.click(boxes()[0]);
  click("查看所引笔记");
  expect(onOriginal).toHaveBeenCalledWith({kind: "evidence", target}, proposed);
  panel.rerender(<ReportPanel study={study} onOriginal={onOriginal} checking />);
  expect(screen.queryByRole("dialog")).toBeNull();
  panel.rerender(<ReportPanel study={study} onOriginal={onOriginal} checking={false} />);
  await waitFor(() => expect(document.activeElement).toBe(button("查看所引笔记")));
  expect(button("查看所引笔记").closest("details")?.open).toBe(true);
  expect(boxes().map(box => box.checked)).toEqual([true, false]);
  expect(reportApi.changes).toHaveBeenCalledTimes(2);
  expect(reportApi.decide).not.toHaveBeenCalled();
  click("稍后看");
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("does not offer individual choices for inseparable edits", async () => {
  vi.mocked(reportApi.list).mockResolvedValue([proposed]);
  vi.mocked(reportApi.changes).mockResolvedValue({ ...split, partial: false });
  vi.mocked(reportApi.decide).mockResolvedValueOnce(first.id);
  render(<ReportPanel study={study} />);
  await screen.findByTitle("研究报告预览");
  click("查看修订建议");
  await screen.findByText(/这组改动需要一起处理/);
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(button("全部采用并保存为新版")).toBeTruthy();
  click("全部不采用");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(reportApi.decide).toHaveBeenCalledExactlyOnceWith("r", first.id, {
    report_id: "proposed", decision: "decline",
  });
});

it("disables a replaced suggestion while it is being reviewed", async () => {
  const { panel } = await openSplit();
  fireEvent.click(boxes()[1]);
  vi.mocked(reportApi.list).mockResolvedValue([{ ...first, suggestion: remaining }]);
  panel.rerender(<ReportPanel study={study} savedEvent="changed in another window" />);
  await screen.findByText(/建议已在其他窗口变动/);
  expect(boxes()[1].disabled).toBe(true);
  expect(screen.queryByRole("button", { name: "采用所选并保存为新版" })).toBeNull();
  expect(reportApi.decide).not.toHaveBeenCalled();
});

it("does not jump to a delayed acceptance after moving to a different edition", async () => {
  const { panel, onEdit } = await openSplit();
  let complete!: (id: string) => void;
  vi.mocked(reportApi.decide).mockImplementation(() => new Promise(resolve => { complete = resolve; }));
  fireEvent.click(boxes()[1]);
  click("采用所选并保存为新版");
  panel.rerender(<ReportPanel study={study} reportId={second.id} onEdit={onEdit} />);
  await waitFor(() => expect(screen.getByTitle("研究报告预览").getAttribute("srcdoc")).toBe(second.html));
  await act(async () => complete("accepted"));
  expect(reportApi.read).toHaveBeenLastCalledWith("r", second.id, expect.any(AbortSignal));
  expect(onEdit).not.toHaveBeenCalled();
});

it("uses the saved reading preference on immediate reopen without turning a late list into a local edit", async () => {
  const preference = { work_id: "work", maintain: true };
  const updated = { ...first, primary: preference };
  let publish!: (reports: ProgressReport[]) => void;
  vi.mocked(reportApi.list).mockResolvedValueOnce([first])
    .mockReturnValueOnce(new Promise(resolve => { publish = resolve; }))
    .mockResolvedValue([updated]);
  vi.mocked(reportApi.primary).mockResolvedValueOnce(preference).mockResolvedValueOnce({ ...preference, maintain: false });
  render(<ReportPanel study={study} />);
  await screen.findByTitle("研究报告预览");
  click("编辑与维护");
  click("阅读与维护");
  fireEvent.click(screen.getByRole("checkbox", { name: "设为主要报告" }));
  fireEvent.click(screen.getByRole("checkbox", { name: /允许助手/ }));
  click("保存设置");
  await waitFor(() => expect(reportApi.list).toHaveBeenCalledTimes(2));
  click("编辑与维护");
  await screen.findByRole("textbox", { name: "改为" });
  click("阅读与维护");
  expect(screen.getByRole("checkbox", { name: /允许助手/ })).toHaveProperty("checked", true);
  click("修改文字");
  await act(async () => publish([updated]));
  expect(button("修改文字")).toHaveProperty("disabled", false);
  expect(button("修改文字").getAttribute("title")).toBeNull();
  click("阅读与维护");
  expect(button("保存设置")).toHaveProperty("disabled", true);
  fireEvent.click(screen.getByRole("checkbox", { name: /允许助手/ }));
  click("保存设置");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(reportApi.primary).toHaveBeenLastCalledWith("r", {
    expected: preference, report_id: first.id, maintain: false,
  });
});

it("tracks incoming preferences until the first local change, then keeps the original expected value on conflict", async () => {
  const onSaved = vi.fn();
  const previous = { ...first, id: "other", title: "另一份作品",
    edition: { ...first.edition!, work_id: "other-work" },
    primary: { work_id: "other-work", maintain: false } };
  const view = render(<ReportEditing item={first} reports={[]} onSaved={onSaved} />);
  click("编辑与维护");
  await screen.findByRole("textbox", { name: "改为" });
  click("阅读与维护");
  view.rerender(<ReportEditing item={first} reports={[previous, first]} onSaved={onSaved} />);
  expect(screen.getByText(/更换后，原报告停止自动拟稿/).textContent).toContain(previous.title);
  fireEvent.click(screen.getByRole("checkbox", { name: "设为主要报告" }));
  const elsewhere = { ...first, primary: { work_id: "work", maintain: true } };
  view.rerender(<ReportEditing item={elsewhere} reports={[elsewhere]} onSaved={onSaved} />);
  expect(screen.getByRole("checkbox", { name: /允许助手/ })).toHaveProperty("checked", false);
  expect(button("修改文字")).toHaveProperty("disabled", true);
  vi.mocked(reportApi.primary).mockRejectedValueOnce(new ApiError(409, "设置冲突"));
  click("保存设置");
  await screen.findByText(/主要报告已在其他窗口改变/);
  expect(reportApi.primary).toHaveBeenCalledExactlyOnceWith("r", {
    expected: previous.primary, report_id: first.id, maintain: false,
  });
  expect(button("保存设置")).toHaveProperty("disabled", true);
  expect(screen.getByRole("checkbox", { name: /允许助手/ })).toHaveProperty("checked", false);
});
