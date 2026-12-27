// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ApiError } from "../../shared/api/client";
import { workspaceApi, type InquiryOverview } from "../../shared/api/workspace";
import { researchReferenceKey } from "../../shared/ResearchElement";
import { linkContent, QuestionLink, QuestionLinks } from "./QuestionLink";
import type { Branch } from "./inquiryLayout";

beforeEach(() => {
  if (!HTMLDialogElement.prototype.showModal) {
    HTMLDialogElement.prototype.showModal = function () { this.open = true; };
    HTMLDialogElement.prototype.close = function () { this.open = false; };
  }
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const observation = {
  kind: "observation" as const, id: "sample",
  source_record: { column_id: "original", object_key: "object", observation_id: "row", ordinal: 0 },
};
const description = { role: "challenge" as const, purpose: "原始记录与一般化不符" };
const question: Branch = {
  id: "q", version: 3, updated_at: "2026-12-27", origin: { actor: "user" },
  content: { kind: "question", text: "这些语言都是主宾动吗？", uses: [] },
};
const overview: InquiryOverview = {
  title: "语序", interest: { text: "语序" }, measurements: [], items: [question], analyses: [],
};

function dialog(inquiry = overview) {
  const actions = { research: "r", inquiry, saved: vi.fn(), refresh: vi.fn(), open: vi.fn(), history: vi.fn() };
  render(<QuestionLinks.Provider value={actions}>
    <QuestionLink target={observation} title="81A SVO" />
  </QuestionLinks.Provider>);
  fireEvent.click(screen.getByRole("button", { name: /关联/ }));
  return actions;
}

it("keeps frozen observations separate from a different version or a neighboring record", () => {
  const content = linkContent(overview, observation, "Abu", undefined, "  语序？ ", description);
  expect(content.text).toBe("语序？");
  expect(content.evidence_uses).toEqual([{ target: observation, title: "Abu", ...description }]);
  const identity = researchReferenceKey(observation);
  expect(researchReferenceKey({ ...observation, id: "later" })).not.toBe(identity);
  expect(researchReferenceKey({ ...observation, source_record: {
    ...observation.source_record, ordinal: 1,
  } })).not.toBe(identity);
});

it("uses the actual producer and falls back to the precise original for cells or standalone files", () => {
  const inquiry = { ...overview, analyses: ["old", "new"].map(run_id => ({
    id: "a-" + run_id, title: "同名计算", tables: [{run_id, artifact_name: "table.csv"}],
  })) };
  const target = { kind: "code" as const, id: "old", artifact_name: "table.csv", row_indices: [6, 1] };
  const use = linkContent(inquiry, target, "表", question, "", description);
  expect(use.uses).toEqual([{ analysis_id: "a-old", table: {
    run_id: "old", artifact_name: "table.csv", row_indices: [6, 1],
  }, ...description }]);
  expect(use.evidence_uses).toBeUndefined();
  const shared = [...inquiry.analyses, { ...inquiry.analyses[0], id: "also-old" }];
  const other = linkContent({ ...inquiry, analyses: shared }, target, "表", question, "", description);
  expect(other.evidence_uses?.[0].target).toEqual(target);
  expect(other.uses).toEqual([]);
  for (const precise of [{ ...target, column: "sample" }, { ...target, id: "separate" }]) {
    expect(linkContent(inquiry, precise, "表", question, "", description).evidence_uses?.[0].target).toEqual(precise);
  }
});

it("compares reordered uploads and library rows by identity, leaving the display order intact", () => {
  for (const kind of ["upload", "knowledge"] as const) {
    const target = { kind, id: "original", row_indices: [3, 0], column: "order" };
    expect(researchReferenceKey(target)).toBe(researchReferenceKey({ ...target, row_indices: [0, 3] }));
    expect(researchReferenceKey(target)).not.toBe(researchReferenceKey({ ...target, column: "note" }));
    expect(target.row_indices).toEqual([3, 0]);
  }
});

it("retries only the unchanged operation, and leaves an edited question intact on a conflict", async () => {
  const save = vi.spyOn(workspaceApi, "saveInquiry")
    .mockRejectedValueOnce(new Error("连接断开"))
    .mockRejectedValueOnce(new Error("仍未收到回执"))
    .mockRejectedValueOnce(new ApiError(409, "版本冲突"));
  const actions = dialog();
  const submit = () => fireEvent.click(screen.getByRole("button", {name: "保存关联"}));
  submit();
  await screen.findByText("连接断开");
  submit();
  await screen.findByText("仍未收到回执");
  expect(save.mock.calls[1]).toEqual(save.mock.calls[0]);
  fireEvent.change(screen.getByLabelText("说明（可选）"), {target:{value: "只说明这条记录"}});
  submit();
  await screen.findByText(/问题已更新/);
  const body = save.mock.calls[2][1];
  expect(body.operation_id).not.toBe(save.mock.calls[0][1].operation_id);
  expect(body).toMatchObject({subject_id:"q", expected_version:3,
    content:{evidence_uses:[{target: observation, purpose: "只说明这条记录"}]}});
  expect(actions.refresh).toHaveBeenCalledOnce();
  expect(actions.saved).not.toHaveBeenCalled();
  expect(screen.getByRole("button", {name:"保存关联"}).hasAttribute("disabled")).toBe(true);
});

it("offers the existing question for an attached original, and allows a distinct purpose", async () => {
  const content = linkContent(overview, observation, "Abu", question, "", description);
  const inquiry = {...overview, items:[{ ...question, content }]};
  const save = vi.spyOn(workspaceApi, "saveInquiry").mockResolvedValue({...question, version:4});
  const actions = dialog(inquiry);
  const roles = screen.getByLabelText(/这处资料的作用/);
  fireEvent.change(roles, {target: {value:"challenge"}});
  expect(screen.getByText(/本题已经关联/)).toBeTruthy();
  fireEvent.change(roles, {target: {value:"check"}});
  fireEvent.click(screen.getByRole("button", {name:"保存关联"}));
  await waitFor(() => expect(actions.saved).toHaveBeenCalledOnce());
  expect(save.mock.calls[0][1].content).toMatchObject({ evidence_uses:[
    {target:observation, role:"challenge"}, {target:observation, role:"check"},
  ]});
});
