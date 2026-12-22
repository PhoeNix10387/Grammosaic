// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useState } from "react";
import { CodeRunReading, CodeRunsPanel, SavedCodeArtifact } from "./CodeRunsPanel";
import { useCodeRuns } from "./useCodeRuns";
import { codeApi, type CodeRun } from "../../shared/api/code";
vi.mock("../../shared/api/code", () => ({
  codeApi: {
    read: vi.fn(),
    list: vi.fn(),
    stop: vi.fn(),
    text: vi.fn(),
    measurements: vi.fn(),
    saveMeasurement: vi.fn(),
  },
}));
vi.mock("./NativeCodeView", () => ({
  NativeChartPreview: () => null,
  NativeCodeView: ({ artifact, navigation }: {
    artifact: { view?: { title: string } };
    navigation?: import("react").ReactNode;
  }) => <><h3>{artifact.view?.title}</h3>{navigation}</>,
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
  vi.mocked(codeApi.list).mockResolvedValue([run]);
  vi.mocked(codeApi.read).mockResolvedValue(run);
  vi.mocked(codeApi.text).mockResolvedValue("language,value\na,2");
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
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

it("keeps files awaiting verification out of the published results", async () => {
  const failed = { ...run, status: "failed" as const, artifacts: [] };
  vi.mocked(codeApi.read).mockResolvedValue({
    ...failed,
    recovery_files: [{ name: "base/draws.csv", size: 42, sha256: "check" }],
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
    }],
  });
  render(<CodeRunReading run={run}/>);
  expect(codeApi.read).not.toHaveBeenCalled();
  expect(
    screen.queryByRole("list", { name: "执行使用的文件输入", hidden: true }),
  ).toBeNull();
  fireEvent.click(screen.getByText("文件、代码与运行记录"));
  await waitFor(() =>
    expect(codeApi.read).toHaveBeenCalledWith(
      "study-1",
      "run-1",
      expect.any(AbortSignal),
    ),
  );
  await screen.findByRole("list", { name: "执行使用的文件输入" });
  const inputs = screen.getByRole("list", {
    name: "执行使用的文件输入",
    hidden: true,
  });
  expect(inputs.textContent).toContain("observations.json json，42 行观察");
  expect(inputs.textContent).toContain("已保存材料：词序材料");
  expect(inputs.textContent).toContain("逐项预测资料，包含适用但缺少记录的对象（预测目标为婚后居处）");
  expect(inputs.textContent).toContain("逐项预测资料，仅含共同样本中已有记录的对象");
  expect(inputs.textContent).toContain("从未完成的计算中取回，使用前需核验：all/draws.csv");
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
    await screen.findByRole("button", { name: "重新加入材料架" }),
  );
  await screen.findByRole("button", { name: "已在材料架" });
  expect(codeApi.saveMeasurement).toHaveBeenCalledWith(
    "study-1",
    "run-1",
    "inventory.measurement.json",
  );
  await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
  expect(screen.getByText(/7 \/ 8 对象可用 · 1 缺失/)).toBeTruthy();
});

it("keeps measurement declarations behind source reading and refreshes shelf metadata when research changes", async () => {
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
  const view = render(
    <CodeRunsPanel {...props} measurementVersion="2026-10-22T00:00:00Z" />,
  );
  await screen.findByRole("button", { name: "保存到材料架" });
  expect(codeApi.text).not.toHaveBeenCalled();
  expect(screen.queryByRole("link", { name: `下载 ${name}` })).toBeNull();
  view.rerender(
    <CodeRunsPanel {...props} measurementVersion="2026-10-22T00:00:01Z" />,
  );
  await screen.findByRole("button", { name: "已在材料架" });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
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
        screen.getByRole("checkbox", {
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

it("defaults to the primary view but leaves replacement navigation to the workspace", () => {
  const viewArtifact = {
    ...run.artifacts![0],
    name: "overview.view.json",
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
      replaces: null,
    },
  };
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
          ...viewArtifact.view,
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
    <CodeRunsPanel {...props} runs={[current, run, unrelated, replacement]} />,
  );
  expect(onOpen).toHaveBeenCalledWith("new", "overview.view.json");
});

it("navigates successful figures by title while keeping failed attempts and files in details", async () => {
  const figure = {
    ...run.artifacts![0],
    name: "main_comparison.svg",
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

it("opens an existing static figure before a failed attempt or a result file", () => {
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
  expect(onOpen).toHaveBeenCalledWith(run.id, "comparison.png");
  expect(screen.getByRole("img")).toBeTruthy();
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
