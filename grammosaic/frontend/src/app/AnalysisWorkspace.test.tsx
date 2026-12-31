// @vitest-environment jsdom
import { useState, type ComponentProps, type ReactNode } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Study } from "../shared/study";
import type { ResearchAnalysis } from "../shared/api/workspace";
import { AnalysisWorkspace } from "./AnalysisWorkspace";
import { codeApi, type CodeRun } from "../shared/api/code";

vi.mock("../shared/api/code", () => ({ codeApi: { read: vi.fn() } }));

vi.mock("../features/analysis/ResearchResults", () => ({
  ResearchResults: ({
    question,
    analysisId,
    runs,
    visualizationIds,
    active,
    actions,
  }: {
    question: string;
    analysisId: string;
    runs: { id: string }[];
    visualizationIds: string[];
    active: boolean;
    actions?: ReactNode;
  }) => (
    <section aria-label="分析产物" data-active={String(active)}>
      {actions}
      <p>{question}</p>
      <output aria-label="代码产物归属">
        {analysisId}:{runs.map((run) => run.id).join(",")}
      </output>
      <output aria-label="领域视图归属">{visualizationIds.join(",")}</output>
    </section>
  ),
}));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});
type Props = ComponentProps<typeof AnalysisWorkspace>;
const analysis: ResearchAnalysis = {
  id: "a",
  title: "语系差异分析",
  question: "同题比较",
  common_sample_refs: [],
  code_run_ids: ["code-a"],
  visualization_ids: ["view-a"],
};
function fixtures(value: ResearchAnalysis = analysis): Props {
  return {
    analysis: value,
    study: {
      server: {
        id: "r",
      },
      context: {},
      updateContext: vi.fn(),
    } as unknown as Study,
    active: true,
    results: {
      research: "r",
      version: "v1",
      runs: [
        {
          id: "code-a",
          title: "本题代码",
          status: "succeeded",
          research_id: "r",
        },
        {
          id: "code-b",
          title: "另一题代码",
          status: "succeeded",
          research_id: "r",
        },
      ],
      busy: false,
      error: "",
      refresh: vi.fn(),
      onOpen: vi.fn(),
      onDiscussion: vi.fn(),
    } as unknown as Props["results"],
    onOpenCode: vi.fn(),
  };
}
function Harness({ props }: { props: Props }) {
  const [context, setContext] = useState(props.study.context);
  return (
    <AnalysisWorkspace
      {...props}
      study={{
        ...props.study,
        context,
        updateContext: (patch) =>
          setContext((previous) => ({ ...previous, ...patch })),
      }}
    />
  );
}
it("keeps the comparison, sample and underlying calculations scoped to this analysis", () => {
  const props = fixtures();
  render(<Harness props={props} />);
  expect(screen.getByLabelText("代码产物归属").textContent).toBe("a:code-a");
  expect(screen.getByLabelText("领域视图归属").textContent).toBe("view-a");
  fireEvent.click(screen.getByRole("button", { name: "运行记录" }));
  expect(screen.getByRole("button", { name: "运行记录" })).toHaveProperty("disabled", true);
  expect(screen.getByLabelText("分析产物").dataset.active).toBe("false");
  expect(screen.queryByText("另一题代码")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /本题代码/ }));
  expect(props.onOpenCode).toHaveBeenCalledWith("code-a");
  fireEvent.click(screen.getByRole("button", { name: "主要发现" }));
  expect(screen.getByLabelText("分析产物").dataset.active).toBe("true");
});
it("opens the current method on request without loading unrelated code", async () => {
  vi.mocked(codeApi.read).mockResolvedValue({
    id: "code-a",
    research_id: "r",
    code: "print('a')",
    resolved_files: [{ name: "材料a.csv" }],
  } as CodeRun);
  const codeOnly: ResearchAnalysis = {
    ...analysis,
    id: "code-analysis",
    title: "开放代码分析",
  };
  render(<Harness props={fixtures(codeOnly)} />);
  expect(screen.getByLabelText("分析产物").getAttribute("data-active")).toBe(
    "true",
  );
  expect(screen.queryByRole("button", { name: "结果" })).toBeNull();
  expect(codeApi.read).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "查看方法" }));
  expect(screen.getByText("本题代码", { selector: "summary" }).parentElement?.hasAttribute("open")).toBe(true);
  expect(await screen.findByText("print('a')")).toBeTruthy();
  expect(screen.getByText("材料a.csv")).toBeTruthy();
  expect(screen.queryByText("print('b')")).toBeNull();
});
it("clears an outgoing reference while reading a run's method and restores the same result section", () => {
  vi.mocked(codeApi.read).mockResolvedValue({ id: "code-a", research_id: "r", code: "pass" } as CodeRun);
  const props = { ...fixtures(), onReference: vi.fn(), onOpenChoices: vi.fn() };
  render(<Harness props={props} />);
  fireEvent.click(screen.getByRole("button", { name: "查看方法" }));
  expect(props.onReference).toHaveBeenLastCalledWith(null);
  fireEvent.click(screen.getByRole("button", { name: "研究目标、指导与建议" }));
  expect(props.onOpenChoices).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button", { name: "主要发现" }));
  expect(screen.getByLabelText("分析产物").dataset.active).toBe("true");
  expect(codeApi.read).toHaveBeenCalledTimes(1);
});
it("leaves an empty analysis available for discussion without launching or borrowing another calculation", () => {
  const props = fixtures({ ...analysis, code_run_ids: [] });
  render(<Harness props={props} />);
  expect(screen.queryByRole("button", { name: "运行记录" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "查看方法" }));
  expect(screen.getByRole("heading", { name: "还没有计算记录" })).toBeTruthy();
  expect(screen.queryByText("本题代码")).toBeNull();
  expect(props.onOpenCode).not.toHaveBeenCalled();
  expect(codeApi.read).not.toHaveBeenCalled();
});
it("keeps the work page actions in one place and distinguishes unavailable runs from an empty analysis", () => {
  const props = fixtures();
  const bar = document.createElement("header");
  Object.assign(props.results, { toolbarHome: bar, runs: [], error: "读取中断" });
  render(<Harness props={props} />);
  fireEvent.click(screen.getByRole("button", { name: "运行记录" }));
  expect(bar.querySelectorAll("nav")).toHaveLength(1);
  expect(screen.getByRole("alert").textContent).toContain("读取中断");
  expect(screen.queryByText("还没有计算记录")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "重试读取" }));
  expect(props.results.refresh).toHaveBeenCalledOnce();
  fireEvent.click(bar.querySelector("button")!);
  expect(bar.childElementCount).toBe(0);
});
