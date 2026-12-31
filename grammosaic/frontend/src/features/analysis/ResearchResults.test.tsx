import { memoryApi, type ResearchFinding } from "../../shared/api/memory";
// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useState } from "react";
import {
  visualizationsApi,
  type VisualizationSummary,
} from "../../shared/api/visualizations";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import type { ReadingPosition } from "../sources/evidenceNavigation";
import type { CodeRun } from "../../shared/api/code";
import { ResearchResults } from "./ResearchResults";
import { Icon } from "../../shared/Icon";
import { codeApi } from "../../shared/api/code";
import {
  researchActionsApi,
  type ResearchQuestion,
} from "../../shared/api/researchActions";

vi.mock("../../shared/api/visualizations", () => ({
  visualizationsApi: { list: vi.fn() },
}));
vi.mock("../samples/LazyDomainVisualization", () => ({
  DomainVisualizationReading: ({
    id,
    opening,
    onReference,
  }: {
    id: string;
    opening?: {object_keys?: string[]};
    onReference?: (reference: ResearchObjectReference | null) => void;
  }) => {
    const [currentKeys, setCurrentKeys] = useState(opening?.object_keys ?? []);
    return (
      <div>
        领域图 {id}
        <output aria-label="图形对象键">{currentKeys.join(", ")}</output>
        <button
          onClick={() => {
            setCurrentKeys(["original-member"]);
            onReference?.({
              kind: "visualization",
              visualization_id: id,
              object_keys: ["original-member"],
              reading: "phylogeny",
            });
          }}
        >
          选择领域对象
        </button>
      </div>
    );
  },
}));
vi.mock("../../shared/api/memory", () => ({
  memoryApi: { record: vi.fn(), findings: vi.fn() },
}));
vi.mock("../../shared/api/code", () => ({ codeApi: { findings: vi.fn() } }));
vi.mock("../../shared/api/researchActions", () => ({
  researchActionsApi: { questions: vi.fn() },
}));
vi.mock("../code/CodeRunsPanel", () => ({
  CodeRunsPanel: ({
    reading,
    overview,
    selectionRequest,
    discussionRecords,
    figureFindings,
    active,
    onReference,
  }: {
    onReference?: (reference: ResearchObjectReference | null) => void;
    reading?: { run_id: string };
    overview?: React.ReactNode;
    selectionRequest?: { artifact_name?: string };
    discussionRecords: React.ReactNode;
    figureFindings?: React.ReactNode;
    active: boolean;
  }) => (
    <div
      data-testid="code-reader"
      data-active={active}
      data-request={selectionRequest?.artifact_name}
      data-run={reading?.run_id}
    >
      {!reading && overview}
      已保存的研究图形
      {figureFindings}
      <button
        onClick={() =>
          onReference?.({
            kind: "code",
            run_id: "current",
            artifact_name: "figure.view.json",
            selection_ids: ["saved-group"],
          })
        }
      >
        选择图中对象
      </button>
      <details>
        <summary>文件、代码与运行记录</summary>
        {discussionRecords}
      </details>
    </div>
  ),
}));
const claim = {
  id: "claim",
  artifact_names: [],
  source_task: "original-task",
  created_at: "2026-10-22",
  status: "active",
  claim: {
    text: "共同支持的语系内差异较小",
    basis: "inference",
    qualification: "不能推断因果",
    evidence_refs: [],
  },
} as unknown as ResearchFinding;
const question = {
  id: "q2",
  research_id: "r",
  question: "待核的居住类别是否应单列？",
  origin: { task_id: "question-task" },
} as ResearchQuestion;
const props = {
  research: "r",
  question: "婚后居住方式与领属表达有什么关联？",
  version: "v1",
  active: true,
  runs: [],
  busy: false,
  error: "",
  refresh: vi.fn(),
  reading: { run_id: "current" },
  onOpen: vi.fn(),
  onOpenFigures: vi.fn(),
  onDiscussion: vi.fn(),
};

const run = { id: "current", artifacts: [] } as unknown as CodeRun;
const map = { id: "map", title: "本分析地图" } as VisualizationSummary;
it("keeps the shared figure toolbar in the heading and hides it on the linked map", async () => {
  const { container } = render(
    <ResearchResults {...props} runs={[run]} visualizations={[map]} />,
  );
  const toolbar = container.querySelector(
    ".research-results-heading .research-figure-toolbar",
  ) as HTMLElement;
  expect(toolbar.hidden).toBe(false);
  fireEvent.change(await screen.findByRole("combobox", { name: "结果内容" }), {
    target: { value: "domain:map" },
  });
  expect(toolbar.hidden).toBe(true);
});
beforeEach(() => {
  vi.mocked(memoryApi.findings).mockResolvedValue([]);
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  vi.mocked(visualizationsApi.list).mockResolvedValue([]);
  vi.mocked(codeApi.findings).mockResolvedValue([claim]);
  vi.mocked(researchActionsApi.questions).mockResolvedValue([question]);
});

it("only activates the figure reader in an active tab on the current calculation", async () => {
  const input = { ...props, runs: [run], visualizations: [map] };
  const view = render(<ResearchResults {...input} active={false} />);
  expect(screen.getByTestId("code-reader").dataset.active).toBe("false");
  expect(codeApi.findings).not.toHaveBeenCalled();
  view.rerender(<ResearchResults {...input} />);
  expect(screen.getByTestId("code-reader").dataset.active).toBe("true");
  fireEvent.change(await screen.findByRole("combobox", { name: "结果内容" }), {
    target: { value: "domain:map" },
  });
  expect(screen.getByTestId("code-reader").dataset.active).toBe("false");
  view.rerender(
    <ResearchResults
      {...input}
      requestedReading={{
        kind: "code",
        run_id: "current",
        scroll: 0,
        artifact_name: "selected.view.json",
      }}
      reading={{ run_id: "current", artifact_name: "selected.view.json" }}
    />,
  );
  expect(screen.getByTestId("code-reader").dataset.active).toBe("true");
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it("offers a single way back for adjacent judgments from the same discussion", async () => {
  vi.mocked(codeApi.findings).mockResolvedValue([
    claim, { ...claim, id: "also" }, { ...claim, id: "another", source_task: "another-task" },
  ]);
  render(<ResearchResults {...props} />);
  await screen.findAllByText("不能推断因果");
  fireEvent.click(screen.getByRole("button", { name: "解读与讨论" }));
  const links = screen.getAllByRole("button", { name: "查看原讨论" });
  expect(links).toHaveLength(2);
  fireEvent.click(links[1]);
  expect(props.onDiscussion).toHaveBeenCalledWith("another-task");
});

it("shows the exact analysis interpretation and keeps unrelated questions out of the result", async () => {
  render(<ResearchResults {...props} />);
  expect(screen.getByRole("heading", { name: props.question })).toBeTruthy();
  expect(screen.queryByRole("button", { name: question.question })).toBeNull();
  expect(researchActionsApi.questions).not.toHaveBeenCalled();
  expect(await screen.findAllByText("不能推断因果")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "解读与讨论" }));
  fireEvent.click(screen.getAllByRole("button", { name: "查看原讨论" })[0]);
  expect(props.onDiscussion).toHaveBeenCalledWith("original-task");
  expect(codeApi.findings).toHaveBeenCalledWith(
    "r",
    "current",
    expect.any(AbortSignal),
  );
});

it("shows an identical cited fact once and retains each original discussion, scope and review", async () => {
  const original = {
    ...claim, id: "first", summary: "共同样本有 26 种语言",
    origin: { actor: "assistant" as const, task_id: "original-task" },
    claim: { ...claim.claim, basis: "program_fact" as const, evidence_refs: ["table-one"] },
    cited_code_targets: [{ kind: "code" as const, id: "current", artifact_name: "counts.csv", row_indices: [3] }],
  };
  const repeated = {
    ...original, id: "again", source_task: "repeated-task", created_at: "2026-10-23",
    origin: { actor: "assistant" as const, task_id: "repeated-task" },
  };
  vi.mocked(codeApi.findings).mockResolvedValue([
    original, repeated,
    { ...original, id: "new-scope", cited_code_targets: [{ ...original.cited_code_targets[0], row_indices: [6] }] },
    { ...original, id: "other-source", claim: { ...original.claim, evidence_refs: ["table-two"] } },
    { ...original, id: "first-unresolved", status: "needs_review" },
    { ...repeated, id: "also-unresolved", status: "needs_review" },
  ]);
  render(<ResearchResults {...props} reading={{run_id: "current", artifact_name: "counts.csv"}} />);
  fireEvent.click(await screen.findByRole("button", { name: "引用此文件的判断 6" }));
  const list = within(screen.getByRole("region", { name: "引用此文件的判断" }));
  expect(list.getAllByText(original.summary)).toHaveLength(5);
  expect(list.getAllByText("待核实")).toHaveLength(2);
  const sources = list.getByText("2 次引用，查看原讨论");
  fireEvent.click(sources);
  const buttons = within(sources.closest("details")!).getAllByRole("button");
  expect(buttons).toHaveLength(2);
  buttons.forEach((button, i) => {
    fireEvent.click(button);
    expect(props.onDiscussion).toHaveBeenLastCalledWith([original, repeated][i].source_task);
  });
});

it("shows judgments citing the selected original table without presenting them as figure findings", async () => {
  const table = {
    kind: "code" as const,
    id: "current",
    artifact_name: "counts.csv",
    row_indices: [3],
  };
  vi.mocked(codeApi.findings).mockResolvedValue([
    {
      ...claim,
      code_targets: [
        { kind: "code", id: "current", artifact_name: "contrast.view.json" },
      ],
      cited_code_targets: [table],
    },
    {
      ...claim,
      id: "cross-figure",
      summary: "跨图综合引用原表",
      code_targets: [
        { kind: "code", id: "current", artifact_name: "contrast.view.json" },
        { kind: "code", id: "current", artifact_name: "second.view.json" },
      ],
      cited_code_targets: [table],
    },
    {
      ...claim,
      id: "whole-run",
      summary: "运行判断引用原表",
      code_targets: [{ kind: "code", id: "current" }],
      cited_code_targets: [table],
    },
    {
      ...claim,
      id: "other-run",
      claim: { ...claim.claim, text: "另一次运行的判断" },
      cited_code_targets: [
        { kind: "code", id: "earlier", artifact_name: "counts.csv" },
      ],
    },
  ]);
  const view = render(
    <ResearchResults
      {...props}
      reading={{ run_id: "current", artifact_name: "counts.csv" }}
    />,
  );
  const toggle = await screen.findByRole("button", { name: "引用此文件的判断 3", expanded: false });
  expect(screen.queryByRole("button", { name: /展开[图表]下解读/ })).toBeNull();
  fireEvent.click(toggle);
  const section = await screen.findByRole("region", {
    name: "引用此文件的判断",
  });
  expect(section.textContent).toContain(claim.claim.text);
  expect(section.textContent).toContain("跨图综合引用原表");
  expect(section.textContent).toContain("运行判断引用原表");
  expect(screen.getAllByText("跨图综合引用原表")).toHaveLength(1);
  expect(screen.getAllByText("运行判断引用原表")).toHaveLength(1);
  expect(screen.queryByRole("heading", { name: "图中发现" })).toBeNull();
  expect(screen.queryByText("另一次运行的判断")).toBeNull();
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
  fireEvent.click(toggle);
  expect(screen.queryByRole("region", { name: "引用此文件的判断" })).toBeNull();

  view.rerender(
    <ResearchResults
      {...props}
      reading={{ run_id: "current", artifact_name: "contrast.view.json" }}
    />,
  );
  expect(await screen.findByRole("region", { name: "对应解读" })).toBeTruthy();
  expect(screen.queryByRole("heading", { name: "图中发现" })).toBeNull();
  expect(screen.queryByRole("region", { name: "引用此文件的判断" })).toBeNull();
});

it("matches a run's automatically opened table to findings from that calculation only", async () => {
  const file = "counts.csv";
  const runs = ["earlier", "current"].map((id) => ({
    id,
    status: "succeeded",
    artifacts: [{name: file, media_type: "text/csv", size: 64}],
  } as CodeRun));
  vi.mocked(codeApi.findings).mockResolvedValue([
    ...runs.map(({id}) => ({
      ...claim,
      id,
      summary: id === "earlier" ? "用旧分母计算" : "重新核对两种分母",
      code_targets: [{kind: "code" as const, id, artifact_name: file}],
    })),
    {
      ...claim,
      id: "old-run",
      summary: "此前计算的判断",
      code_targets: [{kind: "code", id: "earlier"}],
    },
  ]);
  const common = {...props, runs, analysisId: "inheritance"};
  const view = render(<ResearchResults {...common} />);
  expect((await screen.findByLabelText("对应解读")).textContent).toContain("重新核对两种分母");
  expect(screen.queryByText("用旧分母计算")).toBeNull();
  expect(screen.queryByText("此前计算的判断")).toBeNull();
  fireEvent.click(screen.getByRole("button", {name: "收起表下解读"}));
  view.rerender(<ResearchResults {...common} reading={{run_id: "earlier"}} />);
  expect(screen.getByRole("region", {name: "对应解读"}).textContent).toContain("用旧分母计算");
  expect(screen.getByLabelText("分析整体解读").textContent).toContain("此前计算的判断");
  expect(screen.queryByText("重新核对两种分母")).toBeNull();
  expect(codeApi.findings).toHaveBeenCalledTimes(1);
});

it("never displays an old run's interpretation while the newly selected run loads", async () => {
  const view = render(<ResearchResults {...props} />);
  await screen.findAllByText(claim.claim.text);
  let finish!: (value: ResearchFinding[]) => void;
  vi.mocked(codeApi.findings).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  view.rerender(<ResearchResults {...props} reading={{ run_id: "old" }} />);
  expect(screen.queryByText(claim.claim.text)).toBeNull();
  finish([{ ...claim, claim: { ...claim.claim, text: "原样本的分析" } }]);
  await screen.findAllByText("原样本的分析");
});

it("keeps run-wide findings separate and shows only the selected artifact's interpretation", async () => {
  vi.mocked(codeApi.findings).mockResolvedValue([
    claim,
    {
      ...claim,
      id: "a",
      code_targets: [
        { kind: "code", id: "current", artifact_name: "a.view.json" },
      ],
      claim: { ...claim.claim, text: "图 A 解读" },
    },
    {
      ...claim,
      id: "b",
      code_targets: [
        { kind: "code", id: "current", artifact_name: "b.view.json" },
      ],
      claim: { ...claim.claim, text: "图 B 解读" },
    },
  ]);
  const view = render(<ResearchResults {...props} />);
  await screen.findByLabelText("分析整体解读");
  expect(screen.queryByLabelText("对应解读")).toBeNull();
  view.rerender(
    <ResearchResults
      {...props}
      reading={{ run_id: "current", artifact_name: "a.view.json" }}
    />,
  );
  await waitFor(() =>
    expect(screen.getByLabelText("对应解读").textContent).toContain(
      "图 A 解读",
    ),
  );
  expect(screen.getByLabelText("对应解读").textContent).not.toContain(
    "图 B 解读",
  );
  expect(screen.getByLabelText("分析整体解读").textContent).toContain(
    claim.claim.text,
  );
  expect(
    screen
      .getByRole("button", { name: "解读与讨论" })
      .getAttribute("aria-expanded"),
  ).toBe("false");
  view.rerender(
    <ResearchResults
      {...props}
      reading={{ run_id: "current", artifact_name: "b.view.json" }}
    />,
  );
  await waitFor(() =>
    expect(screen.getByLabelText("对应解读").textContent).toContain(
      "图 B 解读",
    ),
  );
  expect(screen.getByLabelText("对应解读").textContent).not.toContain(
    "图 A 解读",
  );
  fireEvent.click(screen.getByRole("button", { name: "解读与讨论" }));
  expect(codeApi.findings).toHaveBeenCalledTimes(1);
  expect(screen.getByRole("region", { name: "分析整体解读" })).toBeTruthy();
});

it("reads program facts with the substantive interpretation without a records disclosure", async () => {
  const artifact = "a.view.json";
  const fact = "共同样本已核对为原始对象交集";
  vi.mocked(codeApi.findings).mockResolvedValue([
    {
      ...claim,
      code_targets: [{ kind: "code", id: "current", artifact_name: artifact }],
    },
    {
      ...claim,
      id: "fact",
      code_targets: [{ kind: "code", id: "current", artifact_name: artifact }],
      claim: { ...claim.claim, basis: "program_fact", text: fact },
    },
  ]);
  vi.mocked(researchActionsApi.questions).mockResolvedValue([]);
  render(
    <ResearchResults
      {...props}
      reading={{ run_id: "current", artifact_name: artifact }}
    />,
  );
  const interpretation = await screen.findByLabelText("对应解读");
  expect(interpretation.textContent).toContain(claim.claim.text);
  expect(interpretation.textContent).not.toContain(fact);
  fireEvent.click(screen.getByRole("button", { name: "下一项发现" }));
  const factPanel = screen.getByLabelText("对应解读");
  expect(factPanel.textContent).toContain(fact);
  expect(
    screen.queryByRole("button", { name: /解读与讨论|收起解读/ }),
  ).toBeNull();
  expect(factPanel.querySelector("details")).toBeNull();
  expect(screen.queryByText(/资料与计算记录/)).toBeNull();
});

it("keeps synthesis across original runs separate from the exact figure finding", async () => {
  const name = "same.view.json";
  const targets = ["current", "earlier"].map((id) => ({
    kind: "code" as const,
    id,
    artifact_name: name,
  }));
  vi.mocked(codeApi.findings).mockResolvedValue([
    {
      ...claim,
      id: "first",
      summary: "当前图的观察",
      code_targets: [{ ...targets[0], selection_ids: ["row:3"] }],
    },
    {
      ...claim,
      id: "second",
      summary: "另一运行的观察",
      code_targets: targets.slice(1),
    },
    {
      ...claim,
      id: "both",
      summary: "两份图的科学综合",
      code_targets: targets,
    },
  ]);
  render(
    <ResearchResults
      {...props}
      reading={{ run_id: "current", artifact_name: name }}
    />,
  );
  const current = await screen.findByRole("region", { name: "对应解读" });
  expect(current.closest('[data-testid="code-reader"]')).toBeTruthy();
  const locate = screen.getByRole("button", {
    name: "在图中定位：当前图的观察",
  });
  fireEvent.click(locate);
  expect(locate.getAttribute("aria-pressed")).toBe("true");
  const fold = screen.getByRole("button", { name: "收起图下解读" });
  const expected = render(<Icon name="chevron-up" size={16} />);
  expect(fold.querySelector("svg")?.isEqualNode(expected.container.firstChild)).toBe(true);
  fireEvent.click(fold);
  expect(screen.queryByRole("button", { name: "图中发现" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "结束定位" }));
  expect(locate.getAttribute("aria-pressed")).toBe("false");
  const expand = screen.getByRole("button", { name: "展开图下解读" });
  expected.rerender(<Icon name="chevron-down" size={16} />);
  expect(expand.querySelector("svg")?.isEqualNode(expected.container.firstChild)).toBe(true);
  expect(document.activeElement).toBe(expand);
  fireEvent.click(expand);
  fireEvent.click(locate);
  fireEvent.keyDown(window, { key: "Escape" });
  expect(locate.getAttribute("aria-pressed")).toBe("false");
  expect(current.textContent).toContain("当前图的观察");
  expect(current.textContent).not.toContain("两份图的科学综合");
  expect(screen.queryByText("另一运行的观察")).toBeNull();
  expect(screen.queryByRole("region", { name: "跨图综合" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "解读与讨论" }));
  expect(
    screen.getByRole("region", { name: "跨图综合" }).textContent,
  ).toContain("两份图的科学综合");
});

it("presents the chart finding and observed counts before scope, then shows the question it supports", async () => {
  const file = "current.view.json";
  const count = "其中 23 种语言使用后置词。";
  const scope = "限于两项都有记录的语言。";
  const item = {
    ...claim, title: "共同样本中后置词较常见", summary: count,
    claim: { ...claim.claim, text: count, qualification: scope },
    limitations: [scope, count, "不代表各语系内部的差异。", "不代表各语系内部的差异。"],
    code_targets: [{ kind: "code" as const, id: "current", artifact_name: file, selection_ids: ["one"] }],
    question_uses: [{
      record_id: claim.id, scope_basis: "frozen" as const, decision_id: "adopt",
      decision: "adopt", researcher_confirmed: true, origin: { actor: "user" as const },
      reason: "原样本没有变化。", question_id: "q", question: "共同样本的分布如何？", status: "current" as const,
    }],
  };
  vi.mocked(codeApi.findings).mockResolvedValue([item]);
  render(<ResearchResults {...props} reading={{run_id: "current", artifact_name: file}} />);
  const result = within(await screen.findByRole("region", { name: "对应解读" }));
  const title = result.getByRole("heading", { name: item.title });
  expect(result.getByRole("button", { name: /在图中定位/ }).nextElementSibling).toBe(title);
  const ordered = [title, result.getByText(count), result.getByText(scope),
    result.getByText("不代表各语系内部的差异。"), result.getByText(item.question_uses[0].question)];
  ordered.slice(1).forEach((element, i) =>
    expect(ordered[i].compareDocumentPosition(element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy());
});

it("keeps a chart summary and its qualification in view while checking the saved comparison", async () => {
  const target = {
    kind: "code" as const,
    id: "current",
    artifact_name: "contrast.view.json",
  };
  vi.mocked(codeApi.findings).mockResolvedValue([
    {
      ...claim,
      code_targets: [target],
      title: "共同样本内差异较小",
      research_question: "样本如何改变差异？",
      summary: "语系内差异较小",
      key_comparisons: [
        {
          kind: "proportion",
          scope: "共同样本",
          outcome: "后置",
          focal: {
            label: "语序组",
            numerator: [],
            denominator: [],
            numerator_count: 1,
            denominator_count: 2,
            rate: 0.5,
          },
          caption: "语序组 1/2 (50%)",
        },
      ],
    },
  ]);
  render(
    <ResearchResults
      {...props}
      reading={{ run_id: "current", artifact_name: target.artifact_name }}
    />,
  );
  const toggle = await screen.findByRole("button", { name: "核对计算" });
  expect(screen.getByRole("heading", { name: "共同样本内差异较小" })).toBeTruthy();
  expect(screen.getByText(claim.claim.text)).toBeTruthy();
  expect(screen.getByText("不能推断因果")).toBeTruthy();
  expect(screen.queryByText("样本如何改变差异？")).toBeNull();
  fireEvent.click(toggle);
  const modal = screen.getByRole("dialog", {name: "比较依据与计算"});
  expect(modal.textContent).toContain("语序组");
  expect(modal.textContent).toContain("50.0%");
  expect(screen.getByText("语系内差异较小").closest("details")?.open).toBe(false);
  expect(screen.getByText("样本如何改变差异？").closest("details")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: "关闭窗口"}));
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("does not create a duplicate question disclosure for a short analysis title", async () => {
  vi.mocked(researchActionsApi.questions).mockResolvedValue([]);
  vi.mocked(codeApi.findings).mockResolvedValue([]);
  render(<ResearchResults {...props} title="婚后居住与领属" />);
  expect(screen.getByRole("heading", { name: "婚后居住与领属" })).toBeTruthy();
  await waitFor(() => expect(codeApi.findings).toHaveBeenCalled());
  expect(screen.queryByRole("button", { name: "研究问题" })).toBeNull();
  expect(screen.queryByRole("complementary")).toBeNull();
});

it("refreshes scientific uncertainty from the current saved finding", async () => {
  vi.mocked(codeApi.findings).mockResolvedValue([
    { ...claim, status: "needs_review" },
  ]);
  const view = render(<ResearchResults {...props} />);
  expect(await screen.findAllByText("待核实")).toHaveLength(1);
  vi.mocked(codeApi.findings).mockResolvedValue([claim]);
  view.rerender(<ResearchResults {...props} version="checked" />);
  await waitFor(() => expect(screen.queryByText("待核实")).toBeNull());
});

it("keeps the displayed domain view until the workspace requests a different one", async () => {
  const original = {
    id: "first",
    title: "原地图",
    replaces: null,
  } as VisualizationSummary;
  vi.mocked(visualizationsApi.list).mockResolvedValue([original]);
  const rendered = render(<ResearchResults {...props} reading={null} />);
  expect(await screen.findByText("领域图 first")).toBeTruthy();
  vi.mocked(visualizationsApi.list).mockResolvedValue([
    original,
    { ...original, id: "second", title: "更新地图", replaces: "first" },
  ]);
  rendered.rerender(<ResearchResults {...props} reading={null} version="v2" />);
  await screen.findByRole("option", { name: "更新地图" });
  expect(screen.getByText("领域图 first")).toBeTruthy();
  rendered.rerender(
    <ResearchResults
      {...props}
      reading={null}
      version="v2"
      domainPosition={{
        kind: "visualization",
        visualization_id: "second",
        reading: "map",
        object_keys: [],
        scroll: 0,
      }}
    />,
  );
  expect(await screen.findByText("领域图 second")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("结果内容"), {
    target: { value: "domain:first" },
  });
  expect(await screen.findByText("领域图 first")).toBeTruthy();
  rendered.rerender(<ResearchResults {...props} reading={null} version="v3" />);
  await waitFor(() => expect(visualizationsApi.list).toHaveBeenCalledTimes(3));
  expect(screen.getByText("领域图 first")).toBeTruthy();
});

it("isolates saved domain views by exact analysis membership and ignores another analysis reference", async () => {
  const first = {
    id: "first",
    title: "分析一地图",
    replaces: null,
  } as VisualizationSummary;
  const other = {
    id: "other",
    title: "分析二地图",
    replaces: null,
  } as VisualizationSummary;
  vi.mocked(visualizationsApi.list).mockResolvedValue([first, other]);
  const rendered = render(
    <ResearchResults {...props} reading={null} analysisId="a" visualizationIds={["first"]} />,
  );
  expect(await screen.findByText("领域图 first")).toBeTruthy();
  expect(screen.queryByText("领域图 other")).toBeNull();
  expect(screen.queryByRole("button", { name: question.question })).toBeNull();
  expect(screen.queryByRole("tab", { name: "模型读数" })).toBeNull();
  rendered.rerender(
    <ResearchResults
      {...props}
      reading={null}
      analysisId="a"
      visualizationIds={["first"]}
      domainPosition={{
        kind: "visualization",
        visualization_id: "other",
        reading: "map",
        object_keys: [],
        scroll: 0,
      }}
    />,
  );
  expect(screen.getByText("领域图 first")).toBeTruthy();
  expect(screen.queryByText("领域图 other")).toBeNull();
  rendered.rerender(
    <ResearchResults {...props} reading={null} analysisId="b" visualizationIds={["other"]} />,
  );
  expect(await screen.findByText("领域图 other")).toBeTruthy();
  expect(screen.queryByText("领域图 first")).toBeNull();
});

it("does not fall back to all domain views for an empty analysis scope", async () => {
  vi.mocked(visualizationsApi.list).mockResolvedValue([
    { id: "other", title: "其他分析" } as VisualizationSummary,
  ]);
  render(<ResearchResults {...props} analysisId="a" visualizationIds={[]} />);
  await waitFor(() => expect(visualizationsApi.list).toHaveBeenCalled());
  expect(screen.queryByRole("tab", { name: "领域视图" })).toBeNull();
  expect(codeApi.findings).not.toHaveBeenCalled();
});

it("keeps an unavailable run address while other plots and calculations are available", () => {
  render(<ResearchResults {...props} analysisId="a" visualizationIds={["map"]} visualizations={[map]}
    overview={<p>完整目录</p>}
    reading={{ run_id: "missing", artifact_name: "original.csv" }}
    runs={[run]} />);
  expect(screen.getByTestId("code-reader").dataset.run).toBe("missing");
  expect(screen.queryByText("领域图 map")).toBeNull();
  expect(screen.queryByText("完整目录")).toBeNull();
  expect(codeApi.findings).not.toHaveBeenCalled();
  expect(memoryApi.findings).not.toHaveBeenCalled();
});

it("offers every saved domain view in the full analysis and does not pick one by its position", async () => {
  const other = { ...map, id: "map2", title: "另一个范围" };
  const index = { ...props, reading: null, analysisId: "a",
    visualizationIds: ["map", "map2"], overview: <p>完整目录</p> };
  const view = render(<ResearchResults {...index} visualizations={[map, other]} />);
  expect(await screen.findByText("完整目录")).toBeTruthy();
  expect(screen.queryByText(/领域图 /)).toBeNull();
  expect(memoryApi.findings).not.toHaveBeenCalled();
  view.rerender(<ResearchResults {...index} visualizations={[other, map]} />);
  expect(screen.queryByText(/领域图 /)).toBeNull();
  expect(screen.queryByRole("combobox", { name: "结果内容" })).toBeNull();
  const open = screen.getByRole("button", { name: "另一个范围" });
  fireEvent.click(open);
  expect(await screen.findByText("领域图 map2")).toBeTruthy();
  const picker = screen.getByRole("combobox", { name: "结果内容" });
  expect(document.activeElement).toBe(picker);
  fireEvent.change(picker, { target: { value: "code" } });
  expect(document.activeElement).toBe(open);
  expect(screen.queryByRole("combobox", { name: "结果内容" })).toBeNull();
  expect(screen.getByText("完整目录").closest("[hidden]")).toBeNull();
  expect(screen.getByText("领域图 map2").closest("[hidden]")).toBeTruthy();
  expect(props.onOpen).not.toHaveBeenCalled();
});

it("switches the main reading area between figures and sample maps without re-reading an unchanged finding", async () => {
  render(<ResearchResults {...props} runs={[run]} visualizations={[map]} />);
  const content = await screen.findByRole("combobox", { name: "结果内容" });
  fireEvent.change(content, { target: { value: "domain:map" } });
  await screen.findByText("领域图 map");
  expect(screen.getByTestId("code-reader").dataset.active).toBe("false");
  expect(screen.getByTestId("code-reader").closest("[hidden]")).toBeTruthy();
  fireEvent.change(content, { target: { value: "code" } });
  expect(props.onOpenFigures).toHaveBeenCalledOnce();
  expect(screen.queryByRole("region", { name: "样本与分布" })).toBeNull();
  expect(screen.getByTestId("code-reader").closest("[hidden]")).toBeNull();
  expect(codeApi.findings).toHaveBeenCalledTimes(1);
});
it("opens the exact saved domain reference in the main area without changing figure identity", async () => {
  vi.mocked(visualizationsApi.list).mockResolvedValue([
    { id: "map", title: "原图" } as VisualizationSummary,
  ]);
  const position: ReadingPosition = {
    kind: "visualization",
    visualization_id: "map",
    reading: "map",
    object_keys: ["captured-member"],
    scroll: 0,
  };
  const reader = (request: typeof position) => (
    <ResearchResults
      {...props}
      domainPosition={request}
      requestedReading={request}
    />
  );
  const rendered = render(reader(position));
  await screen.findByText("领域图 map");
  expect(screen.getByRole("region", { name: "样本与分布" })).toBeTruthy();
  expect(screen.getByTestId("code-reader").closest("[hidden]")).toBeTruthy();
  expect(props.onOpen).not.toHaveBeenCalled();
  expect(screen.getByLabelText("图形对象键").textContent).toBe(
    "captured-member",
  );
  fireEvent.click(screen.getByRole("button", { name: "选择领域对象" }));
  expect(screen.getByLabelText("图形对象键").textContent).toBe(
    "original-member",
  );
  rendered.rerender(reader({ ...position }));
  expect(screen.getByLabelText("图形对象键").textContent).toBe(
    "captured-member",
  );
});

it("shows the full analysis question without a duplicate report entry", async () => {
  render(<ResearchResults {...props} analysisId="analysis" />);
  await waitFor(() => expect(visualizationsApi.list).toHaveBeenCalled());
  expect(screen.getByRole("heading", { name: props.question })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "查看研究报告" })).toBeNull();
});

it("publishes only the visible reader's exact current object", async () => {
  const onReference = vi.fn();
  const domain = {
    id: "domain",
    title: "原样本",
    view: "linked",
  } as VisualizationSummary;
  render(
    <ResearchResults
      {...props}
      runs={[run]}
      reading={{ run_id: "current", artifact_name: "figure.view.json" }}
      visualizations={[domain]}
      onReference={onReference}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "选择图中对象" }));
  expect(onReference).toHaveBeenLastCalledWith({
    kind: "code",
    run_id: "current",
    artifact_name: "figure.view.json",
    selection_ids: ["saved-group"],
  });
  await screen.findByRole("option", { name: "原样本" });
  fireEvent.change(screen.getByRole("combobox", { name: "结果内容" }), {
    target: { value: "domain:domain" },
  });
  expect(onReference).toHaveBeenLastCalledWith(null);
  fireEvent.click(screen.getByRole("button", { name: "选择领域对象" }));
  expect(onReference).toHaveBeenLastCalledWith({
    kind: "visualization",
    visualization_id: "domain",
    object_keys: ["original-member"],
    reading: "phylogeny",
  });
  const calls = onReference.mock.calls.length;
  // A mounted hidden code reader can finish loading, but must not replace the domain reference.
  fireEvent.click(screen.getByText("选择图中对象"));
  expect(onReference).toHaveBeenCalledTimes(calls);
});

it("keeps unspecified basis separate from a judgment requiring review", async () => {
  vi.mocked(codeApi.findings).mockResolvedValue([
    { ...claim, corrected: true, claim: { ...claim.claim, basis: "unknown" } },
  ]);
  vi.mocked(researchActionsApi.questions).mockResolvedValue([]);
  render(<ResearchResults {...props} />);
  await screen.findAllByText("依据未指明");
  expect(screen.getAllByText("解释已修订").length).toBeGreaterThan(0);
  expect(screen.queryByText("已依据专业意见修订")).toBeNull();
  expect(screen.queryByText("待核实")).toBeNull();
});

it("keeps the current figure's answer, limits and saved scientific concern together", async () => {
  vi.mocked(codeApi.findings).mockResolvedValue([
    {
      ...claim,
      code_targets: [
        { kind: "code", id: "current", artifact_name: "current.view.json" },
      ],
      research_question: "区域差异能否解释？",
      limitations: ["只覆盖原始样本"],
      concern: {
        question: "地区定义是否一致？",
        why_it_matters: "分组定义会改变解释对象",
        conclusion_impact: "当前仅支持样本内关联",
        next_step_or_reason: "先核对原始定义",
        status: "open",
        expected_answer_change: "若定义不一致则收窄比较范围",
      },
      reconsider_when: "取得完整地区定义后重审",
    },
    {
      ...claim,
      id: "other",
      code_targets: [
        { kind: "code", id: "current", artifact_name: "other.view.json" },
      ],
      claim: { ...claim.claim, text: "其他图的不同解释" },
    },
  ] as ResearchFinding[]);
  render(
    <ResearchResults
      {...props}
      reading={{ run_id: "current", artifact_name: "current.view.json" }}
    />,
  );
  const current = await screen.findByLabelText("对应解读");
  expect(current.textContent).toContain("区域差异能否解释？");
  expect(current.textContent).toContain(claim.claim.text);
  expect(current.textContent).toContain("不能推断因果");
  expect(current.textContent).toContain("只覆盖原始样本");
  expect(current.textContent).toContain("研究疑点 · 待处理");
  expect(
    screen
      .getByText("不能推断因果", { selector: ".research-figure-findings p" })
      .closest("details"),
  ).toBeNull();
  expect(
    screen
      .getByText("只覆盖原始样本", { selector: ".research-figure-findings li" })
      .closest("details"),
  ).toBeNull();
  expect(
    screen
      .getByText("当前仅支持样本内关联", {
        selector: ".research-figure-findings p",
      })
      .closest("details"),
  ).toBeNull();
  expect(current.querySelector("details")?.open).toBe(false);
  expect(current.querySelector("details")?.textContent).toContain("区域差异能否解释？");
  expect(current.textContent).not.toContain("分组定义会改变解释对象");
  expect(current.textContent).not.toContain("先核对原始定义");
  expect(current.textContent).not.toContain("其他图的不同解释");
});

it("shows linked expert guidance without claiming a new computation and keeps dismissed concerns on demand", async () => {
  vi.mocked(codeApi.findings).mockResolvedValue([
    {
      ...claim,
      code_targets: [
        { kind: "code", id: "current", artifact_name: "a.view.json" },
      ],
      corrected: true,
      claim: {
        ...claim.claim,
        text: "当前解释保留总体关联，组内含义尚未确定。",
      },
      linked_guidance: [
        {
          id: "expert",
          summary: "不要把总体关联解释成语系内关系",
          origin: { actor: "user" },
        },
      ],
      linked_concerns: [
        {
          id: "dismissed",
          summary: "旧问题",
          concern: {
            status: "not_applicable",
            question: "旧定义疑问",
            why_it_matters: "限定解释",
            conclusion_impact: "已核对定义一致",
            next_step_or_reason: "已读原文",
          },
        },
      ],
    } as ResearchFinding,
  ]);
  render(
    <ResearchResults
      {...props}
      reading={{ run_id: "current", artifact_name: "a.view.json" }}
    />,
  );
  expect(await screen.findByText("已依据专业意见修订")).toBeTruthy();
  expect(
    screen.getByText("当前解释保留总体关联，组内含义尚未确定。"),
  ).toBeTruthy();
  expect(
    screen.getByText("不要把总体关联解释成语系内关系").closest("details"),
  ).toBeNull();
  expect(screen.queryByText("旧定义疑问")).toBeNull();
  expect(screen.queryByText("新产物已形成")).toBeNull();
  expect(screen.queryByText("研究疑点 · 待处理")).toBeNull();
  expect(screen.queryByText(claim.claim.text)).toBeNull();
});

it("reads the saved summary once without duplicating the complete technical record", async () => {
  vi.mocked(codeApi.findings).mockResolvedValue([
    { ...claim, corrected: true, supersedes: "old", summary: "当前解释摘要" },
  ]);
  render(<ResearchResults {...props} />);
  await screen.findByText("当前解释摘要");
  expect(screen.queryByText(claim.claim.text)).toBeNull();
  expect(screen.queryByRole("button", { name: "阅读完整解释" })).toBeNull();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(memoryApi.record).not.toHaveBeenCalled();
});

it("reads only the exact calculation and never carries its interpretation to a different run", async () => {
  vi.mocked(codeApi.findings).mockResolvedValueOnce([
    {
      ...claim,
      artifact_names: [],
      claim: {
        ...claim.claim,
        text: "总体条件关联仍成立，within-family尚未单独识别。",
      },
    } as ResearchFinding,
  ]);
  const view = render(
    <ResearchResults {...props} reading={{ run_id: "result-1" }} />,
  );
  await screen.findByText("总体条件关联仍成立，within-family尚未单独识别。");
  expect(codeApi.findings).toHaveBeenCalledWith(
    "r",
    "result-1",
    expect.any(AbortSignal),
  );
  view.rerender(
    <ResearchResults {...props} reading={{ run_id: "result-2" }} />,
  );
  expect(
    screen.queryByText("总体条件关联仍成立，within-family尚未单独识别。"),
  ).toBeNull();
  await waitFor(() =>
    expect(codeApi.findings).toHaveBeenCalledWith(
      "r",
      "result-2",
      expect.any(AbortSignal),
    ),
  );
});

it("switches by finding identity, clears location and keeps the reader's choice across refresh", async () => {
  const one = {
    ...claim,
    id: "one",
    claim: { ...claim.claim, text: "原范围内的解释" },
    code_targets: [
      { kind: "code", id: "current", artifact_name: "a.view.json", selection_ids: ["row:1"] },
    ],
  } as ResearchFinding;
  const two = {
    ...claim,
    id: "two",
    claim: { ...claim.claim, text: "最近保存的补充" },
    code_targets: [
      { kind: "code", id: "current", artifact_name: "a.view.json" },
    ],
  } as ResearchFinding;
  vi.mocked(codeApi.findings).mockResolvedValue([one, two]);
  const view = render(
    <ResearchResults
      {...props}
      reading={{ run_id: "current", artifact_name: "a.view.json" }}
    />,
  );
  await screen.findByText("原范围内的解释");
  expect(screen.queryByText("最近保存的补充")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /在图中定位/ }));
  expect(screen.getByRole("button", { name: "结束定位" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "下一项发现" }));
  expect(screen.getByText("最近保存的补充")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "结束定位" })).toBeNull();
  expect(screen.queryByRole("button", { name: /解释记录/ })).toBeNull();
  vi.mocked(codeApi.findings).mockResolvedValue([
    two,
    { ...two, id: "three", claim: { ...claim.claim, text: "后台新增的记录" } },
    one,
  ]);
  view.rerender(
    <ResearchResults
      {...props}
      version="v2"
      reading={{ run_id: "current", artifact_name: "a.view.json" }}
    />,
  );
  await screen.findByText("1 / 3");
  expect(screen.getByText("最近保存的补充")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "下一项发现" }));
  expect(screen.getByText("后台新增的记录")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "上一项发现" }));
  fireEvent.click(screen.getByRole("button", { name: "上一项发现" }));
  expect(screen.getByText("原范围内的解释")).toBeTruthy();
});

it("loads findings for the actual domain view and clears them on a different view", async () => {
  const original = {
    id: "original-map",
    title: "原范围图",
    replaces: null,
  } as VisualizationSummary;
  const next = {
    id: "other-map",
    title: "其他范围图",
    replaces: null,
  } as VisualizationSummary;
  vi.mocked(visualizationsApi.list).mockResolvedValue([original]);
  vi.mocked(memoryApi.findings).mockImplementation(async (_r, _kind, id) =>
    id === "original-map"
      ? [
          {
            ...claim,
            title: "原范围图中的发现",
            claim: { ...claim.claim, text: "原地图范围的专业限定" },
          } as ResearchFinding,
        ]
      : [],
  );
  const view = render(<ResearchResults {...props} reading={undefined} />);
  await screen.findByText("原地图范围的专业限定");
  expect(screen.getByRole("heading", { name: "原范围图中的发现" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: /在图中定位/ })).toBeNull();
  expect(
    screen
      .getByRole("region", { name: "对应解读" })
      .closest(".research-results-domain"),
  ).toBe(screen.getByRole("region", { name: "样本与分布" }));
  expect(screen.queryByRole("complementary", { name: "研究解读" })).toBeNull();
  expect(memoryApi.findings).toHaveBeenCalledWith(
    "r",
    "visualization",
    "original-map",
    expect.any(AbortSignal),
  );
  vi.mocked(visualizationsApi.list).mockResolvedValue([next]);
  view.rerender(
    <ResearchResults {...props} reading={undefined} version="v2" />,
  );
  await screen.findByText("领域图 other-map");
  expect(screen.queryByText("原地图范围的专业限定")).toBeNull();
});

it("gives the figure space when notes close and retains the selected record", async () => {
  render(<ResearchResults {...props} />);
  await screen.findByText(claim.claim.text);
  expect(screen.getByRole("heading", { name: props.question })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "解读与讨论" }));
  const divider = screen.getByRole("separator", { name: "调整解读宽度" });
  expect(divider.getAttribute("aria-valuenow")).toBe("320");
  fireEvent.keyDown(divider, { key: "ArrowLeft" });
  expect(divider.getAttribute("aria-valuenow")).toBe("340");
  fireEvent.click(screen.getByRole("button", { name: "收起解读" }));
  expect(screen.queryByRole("separator")).toBeNull();
  expect(document.querySelector(".research-results-body.has-notes")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "解读与讨论" }));
  expect(screen.getByText(claim.claim.text)).toBeTruthy();
  expect(screen.getByRole("separator").getAttribute("aria-valuenow")).toBe(
    "340",
  );
});

it("keeps revised interpretation and its check beside the unchanged numerical reader", async () => {
  vi.mocked(codeApi.findings).mockResolvedValue([
    {
      ...claim,
      claim: { ...claim.claim, text: "这一结果仅描述总体关系。" },
      corrected: true,
      judgment_checks: [
        {
          record_id: "checked-revision",
          judgment_review: {
            reviewed_record_id: "original",
            trigger_record_ids: ["guidance:v2"],
            outcome: "revise",
            reason: "总体模型不能单独回答语系内关系。",
          },
        },
      ],
    },
  ]);
  render(<ResearchResults {...props} reading={{ run_id: "current" }} />);
  expect(await screen.findByText("这一结果仅描述总体关系。")).toBeTruthy();
  expect(screen.queryByText("查看判断的核对理由")).toBeNull();
  expect(screen.queryByRole("button", { name: "阅读检查依据" })).toBeNull();
  expect(screen.queryByText("总体模型不能单独回答语系内关系。")).toBeNull();
  expect(screen.getByTestId("code-reader").dataset.active).toBe("true");
  expect(screen.getByText("已保存的研究图形")).toBeTruthy();
});

it("passes an explicit opening request only to the figure it addresses", () => {
  const position = {
    kind: "code",
    run_id: "current",
    artifact_name: "first.view.json",
    scroll: 0,
  } as const;
  const { rerender } = render(
    <ResearchResults
      {...props}
      requestedReading={position}
      reading={position}
    />,
  );
  expect(screen.getByTestId("code-reader").dataset.request).toBe(
    "first.view.json",
  );
  rerender(
    <ResearchResults
      {...props}
      requestedReading={position}
      reading={{ ...position, artifact_name: "second.view.json" }}
    />,
  );
  expect(screen.getByTestId("code-reader").dataset.request).toBeUndefined();
});

it("shares one collapsible reading area between direct findings and other judgments about the file", async () => {
  const target = {
    kind: "code" as const,
    id: "current",
    artifact_name: "contrast.view.json",
  };
  vi.mocked(codeApi.findings).mockResolvedValue([
    {
      ...claim,
      id: "chart",
      code_targets: [{ ...target, selection_ids: ["row:3"] }],
    },
    {
      ...claim,
      id: "cited",
      code_targets: [],
      cited_code_targets: [target],
      summary: "跨图结论",
    },
  ]);
  render(
    <ResearchResults
      {...props}
      reading={{ run_id: "current", artifact_name: target.artifact_name }}
    />,
  );
  expect(await screen.findByRole("region", { name: "对应解读" })).toBeTruthy();
  const cited = () =>
    screen.queryByRole("region", { name: "引用此文件的判断" });
  expect(cited()).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /^在图中定位/ }));
  expect(screen.getByRole("button", { name: "结束定位" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "引用此文件的判断 1" }));
  expect(screen.queryByRole("button", { name: "结束定位" })).toBeNull();
  expect(cited()?.textContent).toContain("跨图结论");
  expect(screen.queryByRole("region", { name: "对应解读" })).toBeNull();
  const citations = screen.getByRole("button", { name: "引用此文件的判断 1", expanded: true });
  expect(screen.queryByRole("button", { name: "收起图下解读" })).toBeNull();
  fireEvent.click(citations);
  expect(cited()).toBeNull();
  expect(citations.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(citations);
  expect(cited()?.textContent).toContain("跨图结论");
});

it("uses every unresolved check, independent of the order of completed reviews", async () => {
  const check = {
    reviewed_record_id: claim.id,
    trigger_record_ids: ["private-change"],
  };
  vi.mocked(codeApi.findings).mockResolvedValue([
    {
      ...claim,
      status: "needs_review",
      review_reasons: ["原材料的采用版本无法读取。"],
      judgment_checks: [
        {
          record_id: "private-a",
          judgment_review: {
            ...check,
            outcome: "pending",
            reason: "应核对原始编码。",
          },
        },
        {
          record_id: "private-b",
          judgment_review: {
            ...check,
            outcome: "pending",
            reason: "重新确认缺失分母。",
          },
        },
        {
          record_id: "private-c",
          judgment_review: {
            ...check,
            outcome: "retain",
            reason: "已处理的另一项。",
          },
        },
      ],
    },
  ]);
  render(<ResearchResults {...props} />);
  await screen.findByText("应核对原始编码。");
  expect(screen.getByText("原材料的采用版本无法读取。")).toBeTruthy();
  expect(screen.getByText("重新确认缺失分母。")).toBeTruthy();
  expect(screen.queryByText("已处理的另一项。")).toBeNull();
  expect(document.body.textContent).not.toContain("private-");
});

it("limits an unresolved check to its own question beside the result", async () => {
  const use = {
    record_id: claim.id,
    scope_basis: "frozen" as const,
    decision_id: "private-choice",
    decision: "adopt",
    researcher_confirmed: true,
    origin: { actor: "user" as const },
    reason: "原始样本未变。",
  };
  vi.mocked(codeApi.findings).mockResolvedValue([
    {
      ...claim,
      status: "needs_review",
      research_question: "原样本的分布如何？",
      question_uses: [
        {
          ...use,
          question_id: "one",
          question: "原样本的分布如何？",
          status: "current",
        },
        {
          ...use,
          question_id: "two",
          question: "能否推广到新样本？",
          status: "pending",
          causes: [
            {
              id: "private-change",
              kind: "material",
              reason: "新增社会的编码尚未核对。",
            },
          ],
        },
      ],
      pending_impacts: [
        {
          trigger_record_id: "private-change",
          kind: "material_adoption",
          reason: "新增社会的编码尚未核对。",
        },
      ],
    },
  ]);
  render(<ResearchResults {...props} />);
  expect(
    (await screen.findByText("原样本的分布如何？")).parentElement?.textContent,
  ).toContain("仍可沿用");
  expect(
    screen.getByText("能否推广到新样本？").parentElement?.textContent,
  ).toContain("需复核");
  expect(screen.getAllByText("新增社会的编码尚未核对。")).toHaveLength(1);
  expect(screen.queryByText("待核实")).toBeNull();
});
