// @vitest-environment jsdom
import { useState, type ComponentProps, type ReactNode } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Study } from "../shared/study";
import type { ResearchAnalysis } from "../shared/api/workspace";
import { AnalysisWorkspace } from "./AnalysisWorkspace";
import { codeApi, type CodeRun, type ExecutionRecord } from "../shared/api/code";

vi.mock("../shared/api/code", () => ({ codeApi: { read: vi.fn(), execution: vi.fn() } }));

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
it("loads a truncated software record only when opened and explains the limits of import checks", async () => {
  const software: NonNullable<ExecutionRecord["software"]> = {
    runtimes: { python: "3.12.4", r: "4.5.0" },
    packages: [{ language: "r", name: "dplyr", source: "installed", version: "1.1.4" }],
    package_count: 1,
    differences: [{ kind: "declaration", language: "r", path: "renv.lock",
      name: "dplyr", constraint: "==1.0.3", actual: "1.1.4" }],
    difference_count: 2,
    issue_count: 1,
    alternative: "仅改用新版 dplyr 汇总，未验证其他步骤。",
  };
  vi.mocked(codeApi.read).mockResolvedValue({
    id: "code-a", research_id: "r", code: "sh main.sh",
    operation_id: "check", title: "汇总", language: "r", fresh_inputs: false,
    status: "succeeded", created_at: "2026-12-31", background: false,
    auto_background: false, stdout: "", stderr: "",
    project: { project_id: "p", revision: "a", cwd: ".", argv: ["sh", "main.sh"] },
    environment: { software },
  });
  vi.mocked(codeApi.execution).mockRejectedValueOnce(new Error("读取中断")).mockResolvedValue({
    interpreter: "r", version: "4.5.0", packages: {}, runtime_sha256: "env",
    invocation_sha256: "run", changed_inputs: [], changed_helpers: [],
    same_outputs: [], changed_outputs: [], previous_only: [], current_only: [],
    rebuild: {
      state: "failed", started: false, program: "project", mounted_files: 0, project_files: 1,
      supplied_values: 0, declared_uses: 0, case_seeds: {}, assessment_seed: null,
      stated_randomness: null, outputs: {}, indexed_results: [], recovery_inputs: [],
    },
    software: { ...software, differences: [...software.differences, {
      kind: "import", language: "python", path: "analysis.py", name: "sklearn",
      constraint: "", actual: null,
    }] },
  });
  render(<Harness props={fixtures()} />);
  fireEvent.click(screen.getByRole("button", { name: "查看方法" }));
  const summary = await screen.findByText(/软件环境.*Python 3.12.4、R 4.5.0/);
  expect(summary.textContent).toContain("替代方案，2 处差异，1 项未能解析");
  expect(codeApi.execution).not.toHaveBeenCalled();
  fireEvent.click(summary);
  expect(await screen.findByRole("alert")).toHaveProperty("textContent", "完整软件清单读取失败：读取中断");
  expect(screen.getByText(/仅显示部分/)).toBeTruthy();
  expect(screen.queryByText("analysis.py")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "重试读取" }));
  expect(await screen.findByText("analysis.py")).toBeTruthy();
  expect(codeApi.execution).toHaveBeenCalledWith("r", "code-a", expect.any(AbortSignal));
  expect(screen.getByText(/仅改用新版/)).toBeTruthy();
  expect(screen.getByText(/dplyr 1.1.4（已预装）/)).toBeTruthy();
  expect(screen.getByText("renv.lock").parentElement?.textContent).toContain("dplyr ==1.0.3，环境中为 1.1.4");
  expect(screen.getByText(/仅凭名称无法断定缺少软件/)).toBeTruthy();
  expect(screen.getByText(/有 1 项软件环境信息/)).toBeTruthy();
  expect(screen.getByText(/实际调用了哪些/)).toBeTruthy();
  expect(screen.queryByText(/仅显示部分/)).toBeNull();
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
