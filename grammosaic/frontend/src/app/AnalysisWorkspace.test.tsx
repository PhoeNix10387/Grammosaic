// @vitest-environment jsdom
import { useState, type ComponentProps, type ReactNode } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Study } from "../shared/study";
import type { ResearchAnalysis } from "../shared/api/workspace";
import { AnalysisWorkspace } from "./AnalysisWorkspace";
import { codeApi, type CodeRun } from "../shared/api/code";

vi.mock("../shared/api/code", () => ({ codeApi: { read: vi.fn() } }));

vi.mock("../features/analysis/Relationships", () => ({
  Relationships: ({
    analysisId,
    controller,
    active,
    onResultReference,
  }: {
    analysisId: string;
    controller: { plans: { id: string }[]; jobs: { id: string }[] };
    active: boolean;
    onResultReference?: (
      reference:
        | import("../shared/api/workspace").ResearchObjectReference
        | null,
    ) => void;
  }) => (
    <section aria-label="模型结果" data-active={String(active)}>
      <output aria-label="结果规格归属">
        {analysisId}:{controller.plans.map((plan) => plan.id).join(",")}
      </output>
      <output aria-label="结果任务归属">
        {controller.jobs.map((job) => job.id).join(",")}
      </output>
      <button
        onClick={() =>
          onResultReference?.({
            kind: "result",
            result_handle: "result-a",
            input_id: "input-a",
            content_result_id: "content-a",
            contrast_index: 3,
          })
        }
      >
        选择图内对比
      </button>
    </section>
  ),
}));
vi.mock("../features/analysis/ResearchResults", () => ({
  ResearchResults: ({
    question,
    analysisId,
    runs,
    visualizationIds,
    active,
    model,
    hasModelResults,
    modelReference,
    actions,
  }: {
    question: string;
    analysisId: string;
    runs: { id: string }[];
    visualizationIds: string[];
    active: boolean;
    model: (active: boolean) => ReactNode;
    hasModelResults: boolean;
    modelReference?: unknown;
    actions?: ReactNode;
  }) => (
    <section aria-label="分析产物" data-active={String(active)}>
      {actions}
      <p>{question}</p>
      <output aria-label="代码产物归属">
        {analysisId}:{runs.map((run) => run.id).join(",")}
      </output>
      <output aria-label="领域视图归属">{visualizationIds.join(",")}</output>
      <output aria-label="具有模型结果">{String(hasModelResults)}</output>
      <output aria-label="当前模型引用">
        {JSON.stringify(modelReference)}
      </output>
      {model(active)}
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
  workspace_plan_ids: ["method-a"],
  relationship_plan_ids: ["plan-a", "old-plan-a"],
  code_run_ids: ["code-a"],
  visualization_ids: ["view-a"],
};
function fixtures(value: ResearchAnalysis = analysis): Props {
  return {
    analysis: value,
    study: {
      server: {
        id: "r",
        plans: [
          {
            id: "method-a",
            title: "当前方法",
            preparation_job_id: "prepared-a",
            variables: [],
            definition: { terms: [], parameters: {} },
            objective: { detail: "先检查两份测量的共同覆盖。" },
            choice_reasons: [{ reason: "使用原来源的分档。" }],
          },
          {
            id: "method-b",
            title: "另一分析方法",
            preparation_job_id: "prepared-b",
          },
        ],
      },
      context: {},
      updateContext: vi.fn(),
    } as unknown as Study,
    active: true,
    controller: {
      plans: [{ id: "plan-a" }, { id: "old-plan-a" }, { id: "plan-b" }],
      jobs: [
        { id: "job-a", plan_id: "plan-a", kind: "run", status: "succeeded" },
        {
          id: "old-job-a",
          plan_id: "old-plan-a",
          kind: "run",
          status: "succeeded",
        },
        { id: "job-b", plan_id: "plan-b", kind: "run", status: "succeeded" },
      ],
      loaded: true,
      busy: false,
      refresh: vi.fn(),
    } as unknown as Props["controller"],
    preparations: [{ id: "prepared-a", status: "ready" }] as Props["preparations"],
    results: {
      research: "r",
      version: "v1",
      runs: [
        {
          id: "code-a",
          title: "本题代码",
          status: "succeeded",
          code: "print('a')",
          resolved_files: [{ name: "材料a.csv" }],
        },
        {
          id: "code-b",
          title: "另一题代码",
          status: "succeeded",
          code: "print('b')",
          resolved_files: [],
        },
      ],
      busy: false,
      error: "",
      refresh: vi.fn(),
      onOpen: vi.fn(),
      onView: vi.fn(),
      onDiscussion: vi.fn(),
    } as unknown as Props["results"],
    variableNames: {},
    onOpenJob: vi.fn(),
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
it("keeps a model analysis's methods, original comparison runs, samples and code within explicit ownership", () => {
  const props = fixtures();
  render(<Harness props={props} />);
  fireEvent.click(screen.getByRole("button", { name: "查看方案" }));
  const plan = screen.getByRole("article", { name: "助手保存的方案" });
  expect(within(plan).getByText("当前方法")).toBeTruthy();
  expect(within(plan).getByText("样本已准备")).toBeTruthy();
  expect(within(plan).getByText("先检查两份测量的共同覆盖。")).toBeTruthy();
  expect(within(plan).getByText("使用原来源的分档。")).toBeTruthy();
  expect(within(plan).queryByRole("textbox")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "运行记录" }));
  expect(screen.queryByRole("button", { name: /另一分析方法/ })).toBeNull();
  expect(screen.queryByRole("button", { name: /另一题代码/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /本题代码/ }));
  expect(props.onOpenCode).toHaveBeenCalledWith("code-a");
  fireEvent.click(screen.getByRole("button", { name: "主要发现" }));
  expect(screen.getByLabelText("代码产物归属").textContent).toBe("a:code-a");
  expect(screen.getByLabelText("领域视图归属").textContent).toBe("view-a");
  expect(screen.getByLabelText("结果规格归属").textContent).toBe(
    "a:plan-a,old-plan-a",
  );
  expect(screen.getByLabelText("结果任务归属").textContent).toBe(
    "job-a,old-job-a",
  );
});
it("reads original code and input files only when that method is expanded", async () => {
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
    workspace_plan_ids: [],
    relationship_plan_ids: [],
  };
  render(<Harness props={fixtures(codeOnly)} />);
  expect(screen.getByLabelText("分析产物").getAttribute("data-active")).toBe(
    "true",
  );
  expect(screen.queryByRole("button", { name: "结果" })).toBeNull();
  expect(screen.queryByLabelText("助手保存的方案")).toBeNull();
  expect(screen.getByLabelText("具有模型结果").textContent).toBe("false");
  expect(codeApi.read).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "查看方法" }));
  expect(codeApi.read).not.toHaveBeenCalled();
  const details = screen.getByText("本题代码", { selector: "summary" })
    .parentElement as HTMLDetailsElement;
  details.open = true;
  fireEvent(details, new Event("toggle"));
  expect(await screen.findByText("print('a')")).toBeTruthy();
  expect(screen.getByText("材料a.csv")).toBeTruthy();
  expect(screen.queryByText("print('b')")).toBeNull();
});
it("publishes a model reference only for the exact original plan, input and result identities", () => {
  const props = fixtures();
  const context = {
    ...props.study.context,
    analysis_plan: "plan-a",
    analysis_revision: 2,
    analysis_input_job: "input-job-a",
    analysis_input_id: "input-a",
    analysis_result: "result-a",
    analysis_content_result_id: "content-a",
  };
  props.study = { ...props.study, context } as Study;
  props.controller = {
    ...props.controller,
    jobs: [
      {
        ...props.controller.jobs[0],
        revision: 2,
        input_job_id: "input-job-a",
        input_id: "input-a",
        result_handle: "result-a",
        content_result_id: "content-a",
      },
    ],
  };
  const view = render(<AnalysisWorkspace {...props} />);
  expect(
    JSON.parse(screen.getByLabelText("当前模型引用").textContent!),
  ).toEqual({
    kind: "result",
    result_handle: "result-a",
    input_id: "input-a",
    content_result_id: "content-a",
  });
  fireEvent.click(screen.getByRole("button", { name: "选择图内对比" }));
  expect(
    JSON.parse(screen.getByLabelText("当前模型引用").textContent!),
  ).toEqual({
    kind: "result",
    result_handle: "result-a",
    input_id: "input-a",
    content_result_id: "content-a",
    contrast_index: 3,
  });
  expect(props.study.updateContext).not.toHaveBeenCalled();
  for (const patch of [
    { analysis_plan: "plan-b" },
    { analysis_revision: 3 },
    { analysis_input_job: "other-job" },
    { analysis_input_id: "other-input" },
    { analysis_content_result_id: "other-content" },
  ]) {
    view.rerender(
      <AnalysisWorkspace
        {...props}
        study={{ ...props.study, context: { ...context, ...patch } }}
      />,
    );
    expect(screen.getByLabelText("当前模型引用").textContent).toBe("null");
  }
});

it("returns to the saved plan from an empty execution list without starting work", () => {
  const props = fixtures({ ...analysis, relationship_plan_ids: [], code_run_ids: [] });
  render(<Harness props={props} />);
  fireEvent.click(screen.getByRole("button", { name: "运行记录" }));
  expect(screen.getByRole("heading", { name: "还没有计算记录" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "核对方案" }));
  expect(screen.getByRole("article", { name: "助手保存的方案" })).toBeTruthy();
  expect(props.onOpenCode).not.toHaveBeenCalled();
  expect(props.onOpenJob).not.toHaveBeenCalled();
});
