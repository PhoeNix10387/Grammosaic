// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ReportDelivery } from "../../shared/api/workspace";
import { ResearchDelivery } from "./ResearchDelivery";

const delivery: ReportDelivery = {
  research_id: "research-original",
  delegation_id: "delegation-original",
  report_id: "report-saved",
  title: "保存的有限研究答案",
  created_at: "2026-11-04T10:00:00Z",
  closure_record_id: "closure-saved",
  closure_status: "active",
  replacement_record_id: null,
  latest_report: null,
  closure: {
    outcome: "evidence_limited",
    answer: "总体关联得到支持；语系内关联尚未单独识别。",
    stop_reason: "原始语法证据尚不可得，保留当前有条件的回答。",
    remaining_uncertainties: [
      "测量边界仍需原文核查。",
      "稀疏组别不能支持组内解释。",
    ],
  },
  artifacts: [
    {
      label: "主图",
      target: { kind: "code", id: "run-original", artifact_name: "main.svg" },
    },
    { label: "原结果", target: {kind:"code",id:"run-original",artifact_name:"estimates.science.json"} },
  ],
};
afterEach(cleanup);

it("opens the saved report directly without a duplicate delivery directory", () => {
  const onOpen = vi.fn();
  const { container } = render(<ResearchDelivery value={delivery} onOpen={onOpen} />);
  expect(screen.getAllByRole("button")).toHaveLength(1);
  expect(container.querySelector("details")).toBeNull();
  expect(screen.queryByText(delivery.closure!.answer)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "阅读研究报告" }));
  expect(onOpen).toHaveBeenCalledExactlyOnceWith({ kind: "report", id: "report-saved" });
});

it("identifies the original delivery even if a later draft exists", () => {
  const onOpen = vi.fn();
  render(<ResearchDelivery value={{ ...delivery, closure_status: "superseded", latest_report: { id: "new-draft", title: "新修订", created_at: "2026-11-05T12:25:00Z" } }} onOpen={onOpen} />);
  expect(screen.getByText("交付时的结论 · 后续有更新")).toBeTruthy();
  expect(screen.getAllByRole("button")).toHaveLength(1);
  expect(screen.queryByText(/交付详情|收束理由|保存时的回答|原交付/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "阅读研究报告" }));
  expect(onOpen).toHaveBeenCalledExactlyOnceWith({ kind: "report", id: "report-saved" });
});

it("keeps the report readable when no closure record was saved", () => {
  const onOpen = vi.fn();
  render(<ResearchDelivery value={{ ...delivery, closure: null, closure_record_id: null, artifacts: [] }} onOpen={onOpen} />);
  fireEvent.click(screen.getByRole("button", { name: "阅读研究报告" }));
  expect(onOpen).toHaveBeenCalledExactlyOnceWith({ kind: "report", id: "report-saved" });
});
