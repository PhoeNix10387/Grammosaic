// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useState } from "react";
import { ResearchResults } from "../analysis/ResearchResults";
import { CodeRunReading, CodeRunsPanel, RunDirectory, SavedCodeArtifact } from "./CodeRunsPanel";
import { useCodeRuns } from "./useCodeRuns";
import { codeApi, type CodeRun } from "../../shared/api/code";
vi.mock("../../shared/api/code", () => ({
  codeApi: {
    findings: vi.fn(),
    read: vi.fn(),
    list: vi.fn(),
    stop: vi.fn(),
    text: vi.fn(),
    results: vi.fn(),
    measurements: vi.fn(),
    saveMeasurement: vi.fn(),
  },
}));
vi.mock("./LazyNativeCodeView", () => ({
  NativeChartPreview: () => null,
  NativeCodeView: ({ artifact, navigation, selectionIds }: {
    artifact: { view?: { title: string } };
    navigation?: import("react").ReactNode;
    selectionIds?: string[] | null;
  }) => <><h3 data-selection={selectionIds?.join(",")}>{artifact.view?.title}</h3>{navigation}</>,
}));
const run = {
  id: "run-1",
  research_id: "study-1",
  title: "词序描述",
  language: "python",
  code: "print(2)",
  inputs: {},
  source_refs: [],
  status: "succeeded",
  artifacts: [
    {
      name: "table.csv",
      origin: "execution",
      media_type: "text/csv",
      size: 12,
      sha256: "digest",
      url: "/api/original/table.csv",
    },
  ],
} as unknown as CodeRun;
beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  vi.mocked(codeApi.list).mockResolvedValue([run]);
  vi.mocked(codeApi.read).mockResolvedValue(run);
  vi.mocked(codeApi.text).mockResolvedValue("language,value\na,2");
});
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  vi.useRealTimers();
});
it("distinguishes input preparation, queueing and actual work inside the execution record", () => {
  const timed = {
    ...run,
    created_at: "2026-12-16T08:00:00Z",
    queued_at: "2026-12-16T08:00:00.125Z",
    started_at: "2026-12-16T08:00:02.625Z",
    finished_at: "2026-12-16T08:00:05.625Z",
  };
  const { rerender } = render(<CodeRunReading run={timed} />);
  const timing = screen.getByLabelText("计算时间");
  expect(timing.closest("details")?.open).toBe(false);
  expect(timing.textContent).toContain("准备 125 毫秒");
  expect(timing.textContent).toContain("等待 2.5 秒");
  expect(timing.textContent).toContain("运行与保存 3 秒");
  rerender(<CodeRunReading run={{ ...timed, started_at: null, status: "stopped" }} />);
  expect(timing.textContent).not.toContain("开始计算");
  expect(timing.textContent).not.toContain("运行与保存");
  expect(timing.textContent).toContain("等待 5.5 秒");
});
it("allows plotting only after the table can be parsed, keeping a malformed source downloadable", async () => {
  vi.mocked(codeApi.text).mockResolvedValueOnce('language,value\n"unfinished');
  render(<SavedCodeArtifact artifact={run.artifacts![0]} researchId="study-1" runId={run.id}
    onChartSaved={vi.fn()} />);
  expect((await screen.findByRole("alert")).textContent).toContain("CSV 引号未闭合");
  expect(screen.queryByRole("button", {name: "从数表创建图形"})).toBeNull();
  expect(screen.getByRole("link", {name: "下载 table.csv"})).toBeTruthy();
});

it("opens the chart editor from a parsed table without requesting the original again", async () => {
  render(<SavedCodeArtifact artifact={run.artifacts![0]} researchId="study-1" runId={run.id}
    onChartSaved={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", {name: "从数表创建图形"}));
  expect(screen.getByLabelText("原生图形设置")).toBeTruthy();
  expect(codeApi.text).toHaveBeenCalledOnce();
});

it("restores a row only after the original file version is available", async () => {
  const props = {
    research: "study-1",
    busy: false,
    error: "",
    refresh: vi.fn(),
    onOpen: vi.fn(),
    onReference: vi.fn(),
    reading: { run_id: run.id, artifact_name: "table.csv", row_indices: [0] },
    expectedDigest: "digest",
  };
  const changed = {
    ...run,
    artifacts: run.artifacts!.map((file) => ({ ...file, sha256: "different-version" })),
  };
  const page = render(<CodeRunsPanel {...props} runs={[changed]} />);
  expect(screen.getByRole("alert").textContent).toContain("与上次阅读的版本不一致");
  expect(props.onReference).toHaveBeenLastCalledWith(null);
  expect(codeApi.text).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "刷新产物" }));
  expect(props.refresh).toHaveBeenCalledOnce();

  page.rerender(<CodeRunsPanel {...props} runs={[run]} />);
  await screen.findByRole("link", { name: "下载 table.csv" });
  expect(props.onReference).toHaveBeenCalledWith(expect.objectContaining(props.reading));
  page.rerender(<CodeRunsPanel {...props} runs={[{ ...run, artifacts: [] }]} />);
  expect(props.onReference).toHaveBeenLastCalledWith(null);
  expect(props.onOpen).not.toHaveBeenCalled();
});

it("reads the selected original table inline and sends artifact navigation to the display", async () => {
  const onOpen = vi.fn();
  render(
    <CodeRunsPanel
      research="study-1"
      runs={[run]}
      busy={false}
      error=""
      refresh={vi.fn()}
      onOpen={onOpen}
      reading={{ run_id: run.id, artifact_name: "table.csv" }}
    />,
  );
  await screen.findByRole("link", { name: "下载 table.csv" });
  await waitFor(() =>
    expect(codeApi.text).toHaveBeenCalledWith(
      "/api/original/table.csv",
      expect.any(AbortSignal),
    ),
  );
  expect(screen.queryByText("文件、代码与运行记录")).toBeNull();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByText("print(2)")).toBeNull();
  expect(codeApi.read).not.toHaveBeenCalled();
});
it.each([false, true])("keeps one independent table heading and makes its calculation inspectable (tab title %s)", async (titleInTab) => {
  const first = run.artifacts![0];
  const current = titleInTab ? {
    ...run,
    artifacts: [first, {
      ...first, name: "later.view.json", media_type: "application/json",
      origin: "authored_view" as const, view: {
        title: "后来保存的图", primary: true, description: "",
        chart: {kind: "bar" as const, source: { artifact_name: first.name },
          x: "language", y: "value", show_legend: false},
      },
    }],
  } : run;
  vi.mocked(codeApi.findings).mockResolvedValue([]);
  vi.mocked(codeApi.read).mockResolvedValue(current);
  const onOpen = vi.fn();
  render(<ResearchResults research={run.research_id} runs={[current]} active
    question={run.title} version="1" visualizations={[]} titleInTab={titleInTab}
    busy={false} error="" refresh={vi.fn()} onDiscussion={vi.fn()} onOpen={onOpen}
    reading={{run_id: run.id, artifact_name: first.name, row_indices: [0]}} />);
  const header = screen.getByRole("heading", { name: run.title });
  expect(header.classList.contains("sr-only")).toBe(false);
  const original = await screen.findByRole("checkbox", {name: "选择第 1 条记录"});
  expect((original as HTMLInputElement).checked).toBe(true);
  expect(codeApi.read).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("文件、代码与运行记录"));
  expect(await screen.findByText(run.code)).toBeTruthy();
  expect(screen.queryByRole("combobox", {name: "代码执行记录"})).toBeNull();
  expect(screen.getByRole("link", {name: "下载原文件 table.csv"}).getAttribute("href")).toBe(first.url);
  fireEvent.click(screen.getByText("文件、代码与运行记录"));
  expect((original as HTMLInputElement).checked).toBe(true);
  expect(onOpen).not.toHaveBeenCalled();
});

it("never highlights a sibling as the current file when a citation is missing", () => {
  const first = run.artifacts![0];
  const second = {...first, name: "original.csv"};
  const props = {
    research: run.research_id, busy: false, error: "", onOpen: vi.fn(), refresh: vi.fn(),
    reading: {run_id: run.id, artifact_name: "missing.csv"},
  };
  const view = render(<CodeRunsPanel {...props} runs={[{...run, artifacts: [first, second]}]} />);
  const picker = screen.getByRole("combobox", {name: "选择本次产物"}) as HTMLSelectElement;
  expect(picker.value).toBe("");
  expect(picker.selectedOptions[0].disabled).toBe(true);
  view.rerender(<CodeRunsPanel {...props} runs={[{...run, artifacts: [second, first]}]} />);
  expect(picker.value).toBe("");
  expect(codeApi.text).not.toHaveBeenCalled();
  expect(props.onOpen).not.toHaveBeenCalled();
  fireEvent.change(picker, {target: {value: second.name}});
  expect(props.onOpen).toHaveBeenCalledWith(run.id, second.name);
});

it("keeps a single table's declared use visible even without a file picker", async () => {
  const file = run.artifacts![0];
  const revised = {...run, output_links: [{
    name: "original", output: file.name, source_rows_column: "source", rowwise: true,
  }]};
  render(<CodeRunsPanel research={run.research_id} runs={[revised]} active
    busy={false} error="" refresh={vi.fn()} onOpen={vi.fn()}
    reading={{run_id: run.id, artifact_name: file.name}} />);
  await screen.findByRole("table");
  expect(screen.queryByRole("combobox", {name: "选择本次产物"})).toBeNull();
  expect(screen.getByText("逐行整理")).toBeTruthy();
});

it("explains how to inspect a raw-file-only run without opening the first file", async () => {
  const record = {
    ...run,
    artifacts: ["data.bin", "intermediate.bin"].map((name) => ({
      ...run.artifacts![0], name, url: "/run/" + name, media_type: "application/octet-stream",
    })),
  };
  const onOpen = vi.fn();
  render(<CodeRunsPanel research={run.research_id} runs={[record]} active
    busy={false} error="" refresh={vi.fn()} onOpen={onOpen} reading={{run_id: run.id}} />);
  expect(screen.getByText(/在运行记录中查看或下载 2 个计算文件/)).toBeTruthy();
  expect(onOpen).not.toHaveBeenCalled();
  expect(codeApi.read).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("文件、代码与运行记录"));
  const file = await screen.findByRole("link", {name: "下载原文件 intermediate.bin"});
  expect(file.getAttribute("href")).toBe("/run/intermediate.bin");
  expect(screen.queryByRole("combobox", {name: "代码执行记录"})).toBeNull();
});

it("shows the failed declaration on its original file while retaining the published main figure", () => {
  const good = {
    ...run.artifacts![0],
    name: "good.view.json",
    view: { title: "有效主图", primary: true },
  } as NonNullable<CodeRun["artifacts"]>[number];
  const bad = {
    ...run.artifacts![0],
    name: "bad.view.json",
    media_type: "application/json",
    url: "/api/original/bad.view.json",
    view_error: "数表中缺少列 missing",
  };
  const published = { ...run, artifacts: [bad, good] };
  const page = render(<CodeRunReading run={published} />);
  expect(screen.getByRole("heading", { name: "有效主图" })).toBeTruthy();
  expect(screen.queryByText("文件、代码与运行记录")).toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();

  page.rerender(<CodeRunReading run={published} artifactName={bad.name} />);
  const download = screen.getByRole("link", { name: "下载 bad.view.json" });
  expect(download.getAttribute("href")).toBe(bad.url);
  expect(
    screen.getByText("图形声明未发布：数表中缺少列 missing", { selector: "p" }),
  ).toBeTruthy();
});

function Reader({
  version = "initial",
  visible = false,
}: {
  version?: string;
  visible?: boolean;
}) {
  const state = useCodeRuns("study-1", version, visible);
  return (
    <div>
      {state.runs.map((run) => (
        <span key={run.id}>{run.title}</span>
      ))}
    </div>
  );
}
it("discovers new assistant runs after an empty list and after all runs have completed", async () => {
  vi.mocked(codeApi.list)
    .mockResolvedValueOnce([])
    .mockResolvedValueOnce([run])
    .mockResolvedValueOnce([run, { ...run, id: "run-2", title: "新图" }]);
  const view = render(<Reader />);
  await waitFor(() => expect(codeApi.list).toHaveBeenCalledTimes(1));
  view.rerender(<Reader version="assistant-feedback-1" />);
  await screen.findByText("词序描述");
  view.rerender(<Reader version="assistant-feedback-2" />);
  await screen.findByText("新图");
});
it("refreshes a visible empty display without requiring an existing running execution", async () => {
  vi.useFakeTimers();
  vi.mocked(codeApi.list).mockResolvedValueOnce([]).mockResolvedValue([run]);
  await act(async () => { render(<Reader visible />); });
  expect(screen.queryByText("词序描述")).toBeNull();
  await act(async () => { await vi.advanceTimersByTimeAsync(30000); });
  expect(screen.getByText("词序描述")).toBeTruthy();
});
it("keeps an explicitly selected execution while another result arrives", async () => {
  const props = {
    research: "study-1",
    busy: false,
    error: "",
    refresh: vi.fn(),
    onOpen: vi.fn(),
    reading: { run_id: run.id, artifact_name: "table.csv" },
  };
  const view = render(<CodeRunsPanel {...props} runs={[run]} />);
  await screen.findByRole("link", { name: "下载 table.csv" });
  view.rerender(
    <CodeRunsPanel
      {...props}
      runs={[{ ...run, id: "new", title: "new result" }, run]}
    />,
  );
  expect(screen.getByRole("link", {name:"下载 table.csv"}).getAttribute("href")).toBe(run.artifacts![0].url);
  expect(props.onOpen).not.toHaveBeenCalled();
});

it("opens this run's declared comparison table before its auxiliary files and leaves the earlier plot in its own run", async () => {
  const original = run.artifacts![0];
  const earlier = {
    ...run, id: "earlier", title: "仅有继承规则的社会",
    artifacts: [{
      ...original, name: "plot.png", media_type: "image/png", url: "/earlier/plot.png",
    }],
  };
  const denominators = { ...original, name: "contrast.csv", url: "/current/contrast.csv" };
  const current = {
    ...run,
    title: "加回没有个人土地权的社会",
    artifacts: [
      { ...original, name: "bounds.csv" },
      { ...original, name: "science.json", media_type: "application/json",
        science: { title: "逐项估计", count: 2, kinds: {}, restricted: 0, unreadable: 0, unassigned: 0 } },
      denominators,
    ],
    output_links: [{ name: "ea", output: denominators.name }],
  };
  vi.mocked(codeApi.text).mockResolvedValue("范围,分母\n有规则,42\n计入第1类,59");
  const props = {
    research: run.research_id, busy: false, error: "", refresh: vi.fn(), onOpen: vi.fn(),
    onReference: vi.fn(), reading: { run_id: run.id, artifact_name: null },
  };
  const page = render(<CodeRunsPanel {...props} runs={[earlier, current]} />);
  const table = await screen.findByRole("table");
  expect(table.textContent).toContain("42");
  expect(table.textContent).toContain("59");
  expect(props.onOpen).toHaveBeenCalledWith(run.id, denominators.name);
  expect(props.onReference).toHaveBeenLastCalledWith(expect.objectContaining({
    run_id: run.id, artifact_name: denominators.name,
  }));
  expect(screen.queryByRole("navigation", { name: "研究图形" })).toBeNull();
  expect(screen.queryByText("返回图表")).toBeNull();
  expect(screen.queryByRole("img")).toBeNull();
  expect(codeApi.results).not.toHaveBeenCalled();
  expect(codeApi.text).toHaveBeenCalledOnce();
  expect(codeApi.text).toHaveBeenCalledWith(denominators.url, expect.any(AbortSignal));
  page.rerender(<CodeRunsPanel {...props} runs={[current, earlier]} reading={{ run_id: "earlier" }} />);
  expect(screen.getByRole("img").getAttribute("src")).toBe("/earlier/plot.png");
  expect(codeApi.read).not.toHaveBeenCalled();
});

it("keeps both declared tables selectable when no unique result was specified", async () => {
  const first = run.artifacts![0];
  const other = { ...first, name: "summary.csv", url: "/second" };
  const current = {
    ...run, artifacts: [first, other],
    output_links: [first, other].map((file) => ({ name: "original", output: file.name })),
  };
  vi.mocked(codeApi.read).mockResolvedValueOnce(current);
  const props = {
    research: run.research_id, busy: false, error: "", refresh: vi.fn(), onOpen: vi.fn(),
    reading: { run_id: run.id },
  };
  const page = render(<CodeRunsPanel {...props} runs={[current]} />);
  await screen.findByRole("button", { name: /summary.csv.*结果表/ });
  page.rerender(<CodeRunsPanel {...props} runs={[{ ...current, artifacts: [other, first] }]} />);
  expect(props.onOpen).not.toHaveBeenCalled();
  expect(codeApi.text).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: /table.csv.*结果表/ }));
  expect(props.onOpen).toHaveBeenCalledWith(run.id, first.name);
  fireEvent.click(screen.getByText("文件、代码与运行记录"));
  await screen.findByText(run.code);
  expect(codeApi.read).toHaveBeenCalledOnce();
});

it("does not let a late run response redirect an explicit file or a row", async () => {
  let complete!: (value: CodeRun) => void;
  vi.mocked(codeApi.read).mockImplementationOnce(() => new Promise((resolve) => { complete = resolve; }));
  const first = run.artifacts![0];
  const other = { ...run, id: "other", artifacts: [first, { ...first, name: "more.csv" }] };
  const props = {
    research: run.research_id, busy: false, error: "", refresh: vi.fn(), onOpen: vi.fn(),
    runs: [other, run],
  };
  const page = render(<CodeRunsPanel {...props} reading={{ run_id: other.id }} />);
  expect(codeApi.text).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("文件、代码与运行记录"));
  await waitFor(() => expect(codeApi.read).toHaveBeenCalledOnce());
  page.rerender(<CodeRunsPanel {...props}
    reading={{ run_id: run.id, artifact_name: first.name, row_indices: [0] }} />);
  await act(async () => complete(other));
  expect((await screen.findByRole("checkbox", { name: "选择第 1 条记录" }) as HTMLInputElement).checked).toBe(true);
  expect(props.onOpen).not.toHaveBeenCalled();
  expect(codeApi.text).toHaveBeenCalledOnce();
});

it("distinguishes the upload, its derived file, the plotting table, and the frozen command", async () => {
  const file = run.artifacts![0];
  const support = { ...file, name: "extra.bin", media_type: "application/octet-stream", url: "/frozen/extra.bin" };
  const plotted = {
    ...file, name: "figure.view.json", origin: "authored_view" as const, media_type: "application/json",
    view: { title: "按 Gil 标准计数", primary: true, description: "", chart: {
      source: { run_id: run.id, artifact_name: file.name }, x: "language", y: "value",
      kind: "bar" as const, show_legend: true,
    } },
  };
  const edited = { ...run, title: "量词分类表修订版", artifacts: [file, support] };
  const other = { ...run, id: "plot", title: "同名表对照", artifacts: [file, plotted] };
  const browse = vi.fn();
  vi.mocked(codeApi.read).mockResolvedValueOnce({
    ...edited, resolved_files: [{ name: "source", kind: "upload", sha256: "frozen" }],
  } as CodeRun);
  render(<RunDirectory runs={[edited, other]} onOpen={browse}
    links={{ runs: [{
      run_id: run.id, title: edited.title, status: "succeeded", inputs: [], analysis_id: "a",
      originals: [{ title: "原始分类.csv", name: "source",
        target: { kind: "upload", id: "source", version: "frozen" },
        outputs: [{ name: file.name }] }],
    }] }} />);
  expect(codeApi.read).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: /上传原件.*原始分类.csv/ })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /table.csv.*作图依据/ }));
  expect(browse).toHaveBeenLastCalledWith(run.id, file.name);
  fireEvent.click(screen.getByRole("button", { name: /table.csv.*数表/ }));
  expect(browse).toHaveBeenLastCalledWith("plot", file.name);
  fireEvent.click(screen.getByRole("button", { name: /按 Gil 标准计数.*另存的图/ }));
  expect(browse).toHaveBeenLastCalledWith("plot", plotted.name);
  expect(screen.queryByText("extra.bin")).toBeNull();
  fireEvent.click(screen.getAllByText("文件、代码与运行记录")[0]);
  expect(await screen.findByText(run.code)).toBeTruthy();
  expect(screen.getByRole("button", { name: "查看冻结输入" })).toBeTruthy();
  const download = screen.getByRole("link", {name: "下载原文件 extra.bin"});
  expect(download.getAttribute("download")).toBe(support.name);
  expect(download.getAttribute("href")).toBe(support.url);
  fireEvent.click(screen.getByRole("button", { name: /extra.bin.*计算文件/ }));
  expect(browse).toHaveBeenLastCalledWith(run.id, support.name);
  expect(codeApi.read).toHaveBeenCalledOnce();
  expect(codeApi.read).toHaveBeenCalledWith(run.research_id, run.id, expect.any(AbortSignal));
});
it("keeps an opened figure mounted across reading switches without navigating while inactive", async () => {
  const props = {
    research: "study-1",
    runs: [run],
    busy: false,
    error: "",
    refresh: vi.fn(),
    onOpen: vi.fn(),
    reading: { run_id: run.id, artifact_name: "table.csv" },
  };
  const rendered = render(<CodeRunsPanel {...props} />);
  const table = await screen.findByRole("table");
  rendered.rerender(<CodeRunsPanel {...props} active={false} />);
  expect(screen.getByRole("table")).toBe(table);
  rendered.rerender(<CodeRunsPanel {...props} />);
  expect(screen.getByRole("table")).toBe(table);
  expect(props.onOpen).not.toHaveBeenCalled();
  expect(codeApi.text).toHaveBeenCalledTimes(1);
});

it("shows an explicitly saved checkpoint after interruption without offering it as a result", async () => {
  const saved = {
    ...run, status: "stopped" as const, interrupted_at: "running" as const, recovery_state: "checkpoint" as const,
    artifacts: [], recovery_file_count: 1,
  };
  vi.mocked(codeApi.read).mockResolvedValue({
    ...saved, recovery_files: [{ name: "iteration.json", size: 13, sha256: "binary", checkpoint: true }],
  });
  render(<CodeRunReading run={saved} />);
  expect(screen.getByText(/接续前需先核对保存的进度和输入/)).toBeTruthy();
  expect(screen.queryByText(/尚无保存产物/)).toBeNull();
  fireEvent.click(screen.getByText("文件、代码与运行记录"));
  const summary = await screen.findByText("查看保存的检查点");
  fireEvent.click(summary);
  expect(screen.getByText("iteration.json")).toBeTruthy();
  expect(screen.queryByRole("link", { name: /iteration.json/ })).toBeNull();
  expect(screen.queryByText("原始文件与下载")).toBeNull();
});

it("keeps a failed recovery check visible without prescribing a duplicate run", async () => {
  const interrupted = {
    ...run, status: "stopped" as const, interrupted_at: "running" as const,
    recovery_state: "rerun_required" as const, artifacts: [],
    error: "已确认程序退出，但无法核对本次运行的原件。请检查运行记录，系统未重新执行。",
  };
  vi.mocked(codeApi.read).mockResolvedValue(interrupted);
  render(<CodeRunReading run={interrupted} />);
  expect(screen.getByRole("alert").textContent).toBe(interrupted.error);
  fireEvent.click(screen.getByText("文件、代码与运行记录"));
  expect(await screen.findByText(/中断，无法直接接续/)).toBeTruthy();
  expect(screen.getAllByText(interrupted.error)).toHaveLength(1);
  expect(screen.queryByText(/须重新运行/)).toBeNull();
});

it("updates a live preview without publishing it, then clears it when the run ends", () => {
  const props = { research: "study-1", busy: false, error: "", refresh: vi.fn(), onOpen: vi.fn() };
  const active = (text: string) => ({
    ...run, status: "running" as const, background: true, auto_background: true, artifacts: [],
    progress: { phase: "running" as const, preview: { name: "current.txt", text, size: 12, sha256: text } },
  });
  const page = render(<CodeRunsPanel {...props} runs={[active("<b>3</b>")]} />);
  expect(screen.getByRole("status").textContent).toContain("已转入后台");
  expect(screen.queryByText("这次执行尚无保存产物。")).toBeNull();
  fireEvent.click(screen.getByText("查看中间结果"));
  expect(screen.getByText("<b>3</b>").tagName).toBe("PRE");
  expect(screen.queryByRole("link", { name: /current/ })).toBeNull();
  page.rerender(<CodeRunsPanel {...props} runs={[active("已取样 6 组")]} />);
  expect(screen.getByText("已取样 6 组").closest("details")?.open).toBe(true);
  page.rerender(<CodeRunsPanel {...props} runs={[{ ...active("已取样 6 组"), status: "stopped" }]} />);
  expect(screen.queryByText("已取样 6 组")).toBeNull();
  expect(screen.queryByText("查看中间结果")).toBeNull();
});

it("keeps files awaiting verification out of the published results", async () => {
  const failed = { ...run, status: "failed" as const, artifacts: [] };
  vi.mocked(codeApi.read).mockResolvedValue({
    ...failed,
    recovery_files: [{ name: "base/draws.csv", size: 42, sha256: "check", checkpoint: false }],
  });
  render(<CodeRunReading run={failed}/>);
  expect(screen.queryByText("base/draws.csv")).toBeNull();
  fireEvent.click(screen.getByText("文件、代码与运行记录"));
  const summary = await screen.findByText("有 1 个文件可供核验");
  expect(summary.closest("details")?.open).toBe(false);
  fireEvent.click(summary);
  expect(screen.getByText("base/draws.csv").closest("a,button")).toBeNull();
  expect(screen.queryByText("原始文件与下载")).toBeNull();
});

it("shows resolved file scope and provenance only in on-demand execution details", async () => {
  const file = {
    name: "observations.json",
    kind: "materials" as const,
    path: "/work/files/observations.json",
    format: "json",
    size: 1200,
    sha256: "original-file-digest",
    rows: 42,
    provenance: {
      materials: [{ name: "词序材料", id: "material-original" }],
      query: { family_roots: ["family-original"] },
    },
  };
  vi.mocked(codeApi.read).mockResolvedValue({
    ...run,
    files: [
      {
        kind: "materials",
        name: file.name,
        material_ids: ["material-original"],
      },
    ],
    resolved_files: [file, {
      ...file, name: "eligible", kind: "prediction_frame", rows: 51,
      provenance: { population: "eligible", target_name: "婚后居处" },
    }, {
      ...file, name: "matched", kind: "prediction_frame", rows: 29,
      provenance: { population: "joint", target_name: "婚后居处" },
    }, {
      ...file, name: "prior_fit", kind: "recovery_file", rows: null,
      provenance: { failed_output: { name: "all/draws.csv" }, requires_validation: true },
    }, {
      ...file, name: "prior_state", kind: "recovery_file", rows: null,
      provenance: { checkpoint: { name: "iteration.json" }, requires_validation: true },
    }],
  });
  render(<CodeRunReading run={run}/>);
  expect(codeApi.read).not.toHaveBeenCalled();
  expect(
    screen.queryByRole("list", { name: "可供程序读取的文件", hidden: true }),
  ).toBeNull();
  fireEvent.click(screen.getByText("文件、代码与运行记录"));
  await waitFor(() =>
    expect(codeApi.read).toHaveBeenCalledWith(
      "study-1",
      "run-1",
      expect.any(AbortSignal),
    ),
  );
  await screen.findByRole("list", { name: "可供程序读取的文件" });
  const inputs = screen.getByRole("list", {
    name: "可供程序读取的文件",
    hidden: true,
  });
  expect(inputs.textContent).toContain("observations.json json，42 行观察");
  expect(inputs.textContent).toContain("已保存材料：词序材料");
  expect(inputs.textContent).toContain("逐项预测资料，包含适用但缺少记录的对象（预测目标为婚后居处）");
  expect(inputs.textContent).toContain("逐项预测资料，仅含共同样本中已有记录的对象");
  expect(inputs.textContent).toContain("从未完成的计算中取回，使用前需核验：all/draws.csv");
  expect(inputs.textContent).toContain("来自中断计算的检查点，使用前需核验：iteration.json");
  expect(inputs.closest("details")?.open).toBe(true);
  expect(screen.getByText(/original-file-digest/).textContent).toContain(
    "family-original",
  );
  expect(
    screen.getByText(/original-file-digest/).closest("details")?.open,
  ).toBe(false);
});

it("saves a declared measurement and refreshes the research, allowing removed materials to be re-added", async () => {
  const declared = {
    ...run,
    artifacts: [
      ...run.artifacts!,
      { ...run.artifacts![0], name: "inventory.measurement.json" },
    ],
  };
  const preview = {
    artifact_name: "inventory.measurement.json",
    name: "音位数",
    description: null,
    declared_type: "continuous",
    estimation_status: "not_declared",
    facts_basis: "code_author_declaration",
    unit: null,
    object_count: 8,
    usable_count: 7,
    missing_count: 1,
    material_id: "saved-material",
    in_bag: false,
    error: null,
  } as const;
  vi.mocked(codeApi.measurements)
    .mockResolvedValueOnce([preview])
    .mockResolvedValue([{ ...preview, in_bag: true }]);
  vi.mocked(codeApi.saveMeasurement).mockResolvedValue({} as never);
  const onSaved = vi.fn();
  render(
    <CodeRunsPanel
      research="study-1"
      runs={[declared]}
      busy={false}
      error=""
      refresh={vi.fn()}
      onOpen={vi.fn()}
      onSaved={onSaved}
      reading={{ run_id: run.id, artifact_name: "inventory.measurement.json" }}
    />,
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "重新固定" }),
  );
  await screen.findByRole("button", { name: "已固定" });
  expect(codeApi.saveMeasurement).toHaveBeenCalledWith(
    "study-1",
    "run-1",
    "inventory.measurement.json",
  );
  await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
  expect(screen.getByText(/7 \/ 8 对象可用 · 1 缺失/)).toBeTruthy();
});

it.each(["workspace", "discussion"])("opens the sole measurement and refreshes shelf metadata in the %s", async (location) => {
  const name = "inventory.measurement.json";
  const declared = {
    ...run,
    artifacts: [{ ...run.artifacts![0], name, media_type: "application/json" }],
  };
  const preview = {
    artifact_name: name,
    name: "音位数",
    description: null,
    declared_type: "continuous",
    estimation_status: "not_declared",
    facts_basis: "code_author_declaration",
    unit: null,
    object_count: 8,
    usable_count: 7,
    missing_count: 1,
    material_id: null,
    in_bag: false,
    error: null,
  } as const;
  vi.mocked(codeApi.measurements)
    .mockResolvedValueOnce([preview])
    .mockResolvedValue([{ ...preview, material_id: "saved", in_bag: true }]);
  const props = {
    research: "study-1",
    runs: [declared],
    busy: false,
    error: "",
    refresh: vi.fn(),
    onOpen: vi.fn(),
    reading: { run_id: run.id, artifact_name: name },
  };
  const reader = (measurementVersion: string) => location === "discussion"
    ? <CodeRunReading run={declared} measurementVersion={measurementVersion} />
    : <CodeRunsPanel {...props} measurementVersion={measurementVersion} />;
  const view = render(reader("2026-10-22T00:00:00Z"));
  await screen.findByRole("button", { name: "保存到研究" });
  expect(codeApi.text).not.toHaveBeenCalled();
  expect(screen.queryByRole("link", { name: `下载 ${name}` })).toBeNull();
  view.rerender(reader("2026-10-22T00:00:01Z"));
  await screen.findByRole("button", { name: "已固定" });
  fireEvent.click(screen.getByRole("button", { name: "查看原测量文件" }));
  await screen.findByRole("link", { name: `下载 ${name}` });
  expect(codeApi.text).toHaveBeenCalled();
});

it.each(["workspace.requirement.read", "workspace.requirement.save"])(
  "opens the original selection for guidance from %s", async (tool) => {
  const reference = {
    kind: "code" as const,
    run_id: run.id,
    artifact_name: "table.csv",
    row_indices: [0],
  };
  vi.mocked(codeApi.read)
    .mockResolvedValueOnce({
      ...run,
      id: "updated",
      source_refs: [
        {
          tool,
          guidance: {
            id: "guidance",
            version: 1,
            text: "请逐一核对这些对象的分类",
            references: [reference],
          },
        },
      ],
    })
    .mockResolvedValue(run);
  render(<CodeRunReading run={{ ...run, id: "updated" }} />);
  fireEvent.click(screen.getByText("文件、代码与运行记录"));
  expect(await screen.findByText("按专业指导更新")).toBeTruthy();
  expect(screen.getByText("请逐一核对这些对象的分类")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /table.csv.*原选择/ }));
  await waitFor(() =>
    expect(
      (
        within(screen.getByRole("dialog")).getByRole("checkbox", {
          name: "选择第 1 条记录",
        }) as HTMLInputElement
      ).checked,
    ).toBe(true),
  );
  expect(codeApi.read).toHaveBeenCalledWith(
    "study-1",
    "run-1",
    expect.any(AbortSignal),
  );
});

function comparisonChart(id: string, prior?: CodeRun, name = "overview.view.json"): CodeRun {
  const artifact = {
    ...run.artifacts![0],
    name,
    media_type: "application/json",
    view: {
      title: "研究概览",
      description: "比较",
      chart: {
        show_legend: true,
        kind: "bar" as const,
        source: { artifact_name: "table.csv" },
        x: "language",
        y: "value",
      },
      primary: true,
      replaces: prior ? { run_id: prior.id, artifact_name: prior.artifacts![0].name } : null,
    },
  };
  return { ...run, id, artifacts: [artifact] };
}

it("defaults to the primary view but leaves replacement navigation to the workspace", () => {
  const viewArtifact = comparisonChart(run.id).artifacts![0];
  const current = {
    ...run,
    created_at: "2026-10-20T00:00:00Z",
    artifacts: [...run.artifacts!, viewArtifact],
  };
  const onOpen = vi.fn();
  const props = {
    research: "study-1",
    busy: false,
    error: "",
    refresh: vi.fn(),
    onOpen,
  };
  const view = render(<CodeRunsPanel {...props} runs={[current]} />);
  expect(onOpen).toHaveBeenCalledWith(run.id, "overview.view.json");
  expect(screen.queryByRole("navigation", { name: "研究视图" })).toBeNull();
  expect(screen.getByRole("heading", { name: "研究概览" })).toBeTruthy();
  expect(screen.queryByText("文件、代码与运行记录")).toBeNull();
  onOpen.mockClear();
  const unrelated = {
    ...current,
    id: "other",
    created_at: "2026-10-21T00:00:00Z",
  };
  view.rerender(
    <CodeRunsPanel
      {...props}
      runs={[unrelated, current]}
      reading={{ run_id: run.id, artifact_name: "overview.view.json" }}
    />,
  );
  expect(onOpen).not.toHaveBeenCalled();
  const replacement = {
    ...current,
    id: "new",
    created_at: "2026-10-22T00:00:00Z",
    artifacts: [
      {
        ...viewArtifact,
        view: {
          ...viewArtifact.view!,
          replaces: { run_id: run.id, artifact_name: "overview.view.json" },
        },
      },
    ],
  };
  const olderReplacement = {
    ...replacement,
    id: "older-new",
    created_at: "2026-10-21T01:00:00Z",
  };
  view.rerender(
    <CodeRunsPanel
      {...props}
      runs={[olderReplacement, replacement, current]}
      reading={{
        run_id: run.id,
        artifact_name: "overview.view.json",
        selection_ids: ["old-selection"],
      }}
    />,
  );
  expect(onOpen).not.toHaveBeenCalled();
  onOpen.mockClear();
  view.rerender(
    <CodeRunsPanel
      {...props}
      runs={[replacement, current]}
      reading={{ run_id: replacement.id, artifact_name: "overview.view.json" }}
    />,
  );
  expect(screen.queryByText("文件、代码与运行记录")).toBeNull();
  onOpen.mockClear();
  view.rerender(
    <CodeRunsPanel
      {...props}
      runs={[replacement, current]}
      reading={{ run_id: current.id, artifact_name: "overview.view.json" }}
    />,
  );
  expect(onOpen).not.toHaveBeenCalled();
  view.rerender(
    <CodeRunsPanel
      {...props}
      runs={[{ ...replacement }, current]}
      reading={{ run_id: current.id, artifact_name: "overview.view.json" }}
    />,
  );
  expect(onOpen).not.toHaveBeenCalled();
  view.rerender(
    <CodeRunsPanel {...props} runs={[current, unrelated, replacement]} />,
  );
  expect(onOpen).not.toHaveBeenCalled();
  expect(screen.getByRole("region", { name: "按计算查看成果" })).toBeTruthy();
  expect(screen.getAllByRole("button", { name: /研究概览/ })).toHaveLength(3);
});

it("keeps a selected original until the reader opens the surviving revision, including an edit in the same run", () => {
  const original = comparisonChart("original");
  const revised = comparisonChart("revised", original);
  const edited = comparisonChart(revised.id, revised, "edited.view.json");
  const later = { ...revised, artifacts: [...revised.artifacts!, ...edited.artifacts!] };
  const props = {
    research: run.research_id, busy: false, error: "", refresh: vi.fn(), onOpen: vi.fn(),
    reading: { run_id: original.id, artifact_name: "overview.view.json", selection_ids: ["mark"] },
  };
  const page = render(<CodeRunsPanel {...props} runs={[original]} />);
  const title = screen.getByRole("heading", { name: "研究概览" });
  expect(screen.queryByText("当前为旧版")).toBeNull();
  page.rerender(<CodeRunsPanel {...props} runs={[later, original]} />);
  expect(screen.getByRole("heading", { name: "研究概览" })).toBe(title);
  expect(title.dataset.selection).toBe("mark");
  expect(screen.getByText("当前为旧版")).toBeTruthy();
  expect(screen.queryByText("返回图表")).toBeNull();
  expect(props.onOpen).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "查看新版 研究概览" }));
  expect(props.onOpen.mock.calls).toEqual([[revised.id, "edited.view.json"]]);
  page.rerender(<CodeRunsPanel {...props} runs={[original, later]}
    reading={{ run_id: revised.id, artifact_name: "edited.view.json" }} />);
  expect(screen.getByRole("heading", { name: "研究概览" }).dataset.selection).toBeUndefined();
  expect(screen.queryByText("当前为旧版")).toBeNull();
  expect(screen.queryByRole("navigation", { name: "研究图形" })).toBeNull();
  page.rerender(<CodeRunsPanel {...props} runs={[original, later]} />);
  expect(screen.getByRole("heading", { name: "研究概览" }).dataset.selection).toBe("mark");
  expect(screen.getByText("当前为旧版")).toBeTruthy();
  page.rerender(<CodeRunsPanel {...props} runs={[original]} />);
  expect(screen.queryByText("当前为旧版")).toBeNull();
  expect(props.onOpen).toHaveBeenCalledOnce();
});

it.each([false, true])("marks both revisions of this branch and leaves siblings and namesakes unmarked (picker %s)", (picker) => {
  const root = comparisonChart("root");
  const branch = comparisonChart("branch", root);
  const runs = [
    root, branch, comparisonChart("sibling", root), comparisonChart("one", branch),
    comparisonChart("independent"), comparisonChart("two", branch),
  ];
  if (picker) runs.push(comparisonChart("other"));
  const onOpen = vi.fn();
  render(<CodeRunsPanel research={run.research_id} busy={false} error="" refresh={vi.fn()}
    runs={runs} onOpen={onOpen} reading={{ run_id: branch.id, artifact_name: "overview.view.json" }} />);
  const nav = within(screen.getByRole("navigation", { name: "研究图形" }));
  expect(nav.getByText("当前为旧版")).toBeTruthy();
  const role = picker ? "option" : "button";
  expect(nav.getAllByRole(role, { name: /新版/ })).toHaveLength(2);
  expect(onOpen).not.toHaveBeenCalled();
  for (const number of [2, 4]) {
    const target = nav.getByRole(role, { name: `图 ${number} · 新版 研究概览` });
    if (picker) fireEvent.change(nav.getByRole("combobox"), { target: { value: target.getAttribute("value") } });
    else fireEvent.click(target);
  }
  expect(onOpen.mock.calls).toEqual([["one", "overview.view.json"], ["two", "overview.view.json"]]);
});

it("requires a published, readable replacement in the current scope with an unbroken path", () => {
  const original = comparisonChart("original");
  const failed = comparisonChart("failed", original);
  const broken = comparisonChart("broken", original);
  broken.artifacts![0].view_error = "invalid";
  const empty = comparisonChart("empty", original);
  empty.artifacts![0].size = 0;
  const renamed = comparisonChart("rename", original);
  renamed.artifacts![0].view!.replaces!.artifact_name = "elsewhere.view.json";
  const runs = [
    original, { ...failed, status: "failed" as const }, broken, empty, renamed,
    comparisonChart("later", failed),
    { ...comparisonChart("outside", original), analysis_id: "elsewhere" },
    { ...comparisonChart("foreign", original), research_id: "different" },
  ];
  const onOpen = vi.fn();
  render(<CodeRunsPanel research={run.research_id} busy={false} error="" refresh={vi.fn()}
    runs={runs} onOpen={onOpen} reading={{ run_id: original.id, artifact_name: "overview.view.json", selection_ids: ["retained"] }} />);
  expect(screen.queryByText("当前为旧版")).toBeNull();
  expect(screen.queryByRole("button", { name: /新版/ })).toBeNull();
  const current = screen.getByRole("button", { name: "图 1 研究概览" });
  expect(current.getAttribute("aria-current")).toBe("page");
  fireEvent.click(current);
  expect(screen.getByRole("heading", { name: "研究概览" }).getAttribute("data-selection")).toBe("retained");
  expect(onOpen).not.toHaveBeenCalled();
});

it("navigates successful figures by title while keeping failed attempts and files in details", async () => {
  const figure = {
    ...run.artifacts![0],
    name: "main_comparison.svg",
    url: "/api/original/main_comparison.svg",
    media_type: "image/svg+xml",
  };
  const older = { ...run, artifacts: [figure] };
  const newer = {
    ...run,
    id: "new",
    artifacts: [{ ...figure, name: "overlap.svg" }],
  };
  const failed = {
    ...run,
    id: "failed",
    title: "绘图失败尝试",
    status: "failed" as const,
  };
  const running = {
    ...run,
    id: "running",
    title: "计算中",
    status: "running" as const,
    artifacts: [],
  };
  const onOpen = vi.fn();
  render(
    <CodeRunsPanel
      research="study-1"
      runs={[failed, running, newer, older]}
      busy={false}
      error=""
      refresh={vi.fn()}
      onOpen={onOpen}
      reading={{ run_id: older.id, artifact_name: figure.name }}
    />,
  );
  expect(screen.queryByRole("combobox", { name: "已保存代码执行" })).toBeNull();
  expect(screen.getByRole("img", { name: figure.name }).getAttribute("src")).toBe(figure.url + "?preview=true");
  expect(screen.getByRole("link", { name: `下载 ${figure.name}` }).getAttribute("href")).toBe(figure.url);
  expect(codeApi.text).not.toHaveBeenCalled();
  const figures = screen.getByRole("navigation", { name: "研究图形" });
  expect(figures.closest("header")?.querySelector("h3")?.textContent).toContain("main comparison");
  const current = screen.getByRole("button", { name: /^图 2 .*main comparison/ });
  expect(current.title).toContain("main comparison");
  expect(screen.queryByRole("combobox", {name: "代码执行记录", hidden: true})).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /^图 1/ }));
  expect(onOpen).toHaveBeenLastCalledWith("new", "overlap.svg");
  expect(current.getAttribute("aria-current")).toBe("page");
  fireEvent.click(screen.getByRole("button", { name: "停止代码执行" }));
  expect(codeApi.stop).toHaveBeenCalledWith("study-1", "running");
});

it("offers a saved static figure alongside its table without assuming which one to open", () => {
  const staticRun = {
    ...run,
    artifacts: [
      ...run.artifacts!,
      { ...run.artifacts![0], name: "comparison.png", media_type: "image/png" },
    ],
  };
  const onOpen = vi.fn();
  render(
    <CodeRunsPanel
      research="study-1"
      runs={[{ ...run, id: "failed", status: "failed" }, staticRun]}
      busy={false}
      error=""
      refresh={vi.fn()}
      onOpen={onOpen}
    />,
  );
  expect(onOpen).not.toHaveBeenCalled();
  expect(screen.queryByRole("img")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /comparison.png/ }));
  expect(onOpen).toHaveBeenCalledWith(run.id, "comparison.png");
  fireEvent.click(screen.getByRole("button", { name: /table.csv/ }));
  expect(onOpen).toHaveBeenLastCalledWith(run.id, "table.csv");
});

it("opens the scientific reading ahead of raw draws, preserving an explicit table and primary chart", async () => {
  const table = run.artifacts![0];
  const title = "语言重抽的比较";
  const summary = {
    ...table, name: "unit.science.json", media_type: "application/json",
    science: { title, count: 1, kinds: { resampling: 1 }, restricted: 0, unreadable: 0, unassigned: 0 },
  };
  const draws = { ...table, name: "unit.draws.csv" };
  const members = { ...table, name: "unit.members.csv" };
  const published = { ...run, artifacts: [table, draws, members, summary] };
  vi.mocked(codeApi.results).mockResolvedValueOnce({
    run_id: run.id, name: summary.name, title, unreadable: [], unassigned: [],
    items: [{
      position: 0, kind: "resampling", key: "equal", label: "语言等权", values: { point: 0.25 },
      source: { run_id: run.id, role: "original", artifact_name: draws.name, sha256: draws.sha256 },
      fields: {}, relations: [], diagnostics: [], references: [],
    }],
  });
  const props = { research: run.research_id, busy: false, error: "", refresh: vi.fn(), onOpen: vi.fn() };
  const page = render(<CodeRunsPanel {...props} runs={[published]} />);
  expect(await screen.findByRole("heading", { name: title })).toBeTruthy();
  expect(props.onOpen).toHaveBeenLastCalledWith(run.id, summary.name);
  expect(codeApi.text).not.toHaveBeenCalled();

  page.rerender(<CodeRunsPanel {...props} runs={[published]}
    reading={{ run_id: run.id, artifact_name: table.name }} />);
  expect(await screen.findByRole("link", { name: "下载 table.csv" })).toBeTruthy();
  expect(codeApi.text).toHaveBeenCalledWith(table.url, expect.any(AbortSignal));

  const chart = {
    ...summary, name: "main.view.json", science: null, view: { primary: true, title: "主要比较" },
  } as NonNullable<CodeRun["artifacts"]>[number];
  page.rerender(<CodeRunsPanel {...props} runs={[{ ...published, artifacts: [...published.artifacts, chart] }]} />);
  expect(screen.getByRole("heading", { name: "主要比较" })).toBeTruthy();
  expect(props.onOpen).toHaveBeenLastCalledWith(run.id, chart.name);
  expect(codeApi.results).toHaveBeenCalledOnce();
});

it("limits navigation to unreplaced interactive views and still permits reading the original", () => {
  const artifact = {
    ...run.artifacts![0],
    name: "overview.view.json",
    media_type: "application/json",
    view: {
      title: "原研究图",
      description: "",
      chart: {
        show_legend: true,
        kind: "bar" as const,
        source: { artifact_name: "table.csv" },
        x: "language",
        y: "value",
      },
      primary: true,
      replaces: null,
    },
  };
  const original = {
    ...run,
    artifacts: [
      artifact,
      { ...run.artifacts![0], name: "static.svg", media_type: "image/svg+xml" },
    ],
  };
  const updated = {
    ...run,
    id: "updated",
    artifacts: [
      {
        ...artifact,
        view: {
          ...artifact.view,
          title: "更新研究图",
          replaces: { run_id: run.id, artifact_name: artifact.name },
        },
      },
    ],
  };
  const other = {
    ...run,
    id: "other",
    artifacts: [{ ...artifact, view: { ...artifact.view, title: "可比范围" } }],
  };
  const onOpen = vi.fn();
  render(
    <CodeRunsPanel
      research="study-1"
      runs={[updated, other, original]}
      busy={false}
      error=""
      refresh={vi.fn()}
      onOpen={onOpen}
      reading={{ run_id: run.id, artifact_name: artifact.name }}
    />,
  );
  expect(screen.getByRole("button", { name: /图 1.*更新研究图/ })).toBeTruthy();
  expect(screen.getByRole("button", { name: /图 2.*可比范围/ })).toBeTruthy();
  expect(screen.getByRole("navigation", { name: "研究图形" }).querySelector("[aria-current]")).toBeNull();
  expect(
    screen.getByRole("heading", { name: "原研究图", hidden: true }),
  ).toBeTruthy();
  expect(onOpen).not.toHaveBeenCalled();
  expect(screen.queryByText("文件、代码与运行记录")).toBeNull();
});

it("handles empty runs and absent figures without selecting an unrelated result", () => {
  const onOpen = vi.fn();
  const props = {
    research: "study-1",
    busy: false,
    error: "",
    refresh: vi.fn(),
    onOpen,
  };
  const view = render(<CodeRunsPanel {...props} runs={[]} emptyAction={<button>核对分析方案</button>} />);
  expect(screen.getByRole("heading", {name: "尚无图表与数表"})).toBeTruthy();
  expect(screen.getByRole("button", {name: "核对分析方案"})).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: "刷新产物"}));
  expect(props.refresh).toHaveBeenCalledTimes(1);
  expect(onOpen).not.toHaveBeenCalled();
  view.rerender(
    <CodeRunsPanel {...props} runs={[{ ...run, artifacts: [] }]} />,
  );
  expect(onOpen).toHaveBeenCalledWith(run.id, null);
  expect(screen.queryByRole("img")).toBeNull();
  onOpen.mockClear();
  const reading = { run_id: "missing-original", artifact_name: "original.png" };
  view.rerender(<CodeRunsPanel {...props} runs={[]} reading={reading} />);
  expect(screen.getByText("这份研究产物尚未载入，请刷新。")).toBeTruthy();
  view.rerender(
    <CodeRunsPanel
      {...props}
      reading={reading}
      runs={[
        {
          ...run,
          artifacts: [
            {
              ...run.artifacts![0],
              name: "unrelated.png",
              media_type: "image/png",
            },
          ],
        },
      ]}
    />,
  );
  expect(screen.getByText("这份研究产物尚未载入，请刷新。")).toBeTruthy();
  expect(onOpen).not.toHaveBeenCalled();
  expect(screen.queryByRole("img")).toBeNull();
});

it("keeps polling queued calculations while the results panel is hidden", async () => {
  vi.mocked(codeApi.list)
    .mockResolvedValueOnce([{ ...run, status: "queued", title: "等待计算" }])
    .mockResolvedValue([run]);
  render(<Reader />);
  await screen.findByText("词序描述", {}, { timeout: 4000 });
  expect(codeApi.list).toHaveBeenCalledTimes(2);
});

it("shows queued calculation and stops its original run", async () => {
  vi.mocked(codeApi.stop).mockResolvedValue({ ...run, status: "stopped" });
  render(
    <CodeRunsPanel
      research="study-1"
      runs={[{ ...run, status: "queued", artifacts: [] }]}
      busy={false}
      error=""
      refresh={vi.fn()}
      onOpen={vi.fn()}
    />,
  );
  expect(screen.getByRole("status").textContent).toContain("计算排队中");
  fireEvent.click(screen.getByRole("button", { name: "停止代码执行" }));
  await waitFor(() =>
    expect(codeApi.stop).toHaveBeenCalledWith("study-1", "run-1"),
  );
});

it("selects the original row when viewing only unresolved pairings", async () => {
  const artifact = {...run.artifacts![0], name:"sample.pairing.csv",
    pairing_counts:{usable:1,pending:1}};
  vi.mocked(codeApi.text).mockResolvedValue("source_id,pairing_status\na,usable\nb,pending");
  render(<CodeRunReading run={{...run,artifacts:[artifact]}} artifactName={artifact.name}/>);
  fireEvent.click(await screen.findByRole("button",{name:"待判对应 1"}));
  expect(screen.queryByText("a")).toBeNull();
  fireEvent.click(screen.getByRole("checkbox",{name:"选择第 2 条记录"}));
  expect(screen.getByText("已勾选 1 条")).toBeTruthy();
});

it("finds a reported percentage, reads a sibling result and returns to the cited item", async () => {
  const result = (name: string, title: string) => ({
    ...run.artifacts![0], name, media_type: "application/json",
    science: { title, count: 6, kinds: { estimate: 6 }, restricted: 0, unreadable: 0, unassigned: 0 },
  });
  const first = result("first.science.json", "遮盖后估计");
  const second = result("other.science.json", "揭开后核查");
  const base = {
    source: { run_id: run.id, role: "original", artifact_name: "table.csv", sha256: "digest" },
    fields: {}, relations: [], diagnostics: [], references: [], unit: "比例", kind: "estimate",
  };
  vi.mocked(codeApi.results).mockResolvedValueOnce({
    run_id: run.id, name: first.name, title: first.science.title, unreadable: [], unassigned: [],
    items: [
      { ...base, label: "可见记录", key: "a", position: 0, values: { point: 35 / 58, numerator: 35, denominator: 58 } },
      { ...base, label: "多层模型", key: "b", position: 1, values: { point: 0.5827439 } },
      ...["c","d","e","f"].map((key, index) => ({
        ...base, key, label: key, position: index + 2, unit: "百分点", values: { point: 0.5827439 },
      })),
    ],
  }).mockResolvedValueOnce({
    run_id: run.id, name: second.name, title: second.science.title, unreadable: [], unassigned: [],
    items: [{ ...base, kind: "holdout", label: "揭开后的实测", key: "a", position: 0,
      values: { n: 82, count: 51, groups: 12, masked: 24, events: 16 }, labels: { count: "实测事件" } }],
  });
  render(<CodeRunReading run={{ ...run, artifacts: [first, second] }} artifactName={first.name} />);
  const filter = await screen.findByRole("searchbox");
  fireEvent.change(filter, { target: { value: "35/58" } });
  expect(screen.getByRole("heading", { name: "可见记录" })).toBeTruthy();
  fireEvent.change(filter, { target: { value: "61.1%" } });
  expect(screen.getByText("没有找到对应的结果。")).toBeTruthy();
  fireEvent.change(filter, { target: { value: "58.3%" } });
  expect(screen.getByRole("heading", { name: "多层模型" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: /^c / })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "揭开后核查" }));
  await screen.findByRole("heading", { name: "揭开后的实测" });
  expect(screen.getByText("实测事件").closest("details")).toBeNull();
  expect(screen.getByText("51")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "关闭窗口" }));
  expect(screen.getByRole("heading", { name: "多层模型" })).toBeTruthy();
  expect(codeApi.results).toHaveBeenCalledTimes(2);
});
