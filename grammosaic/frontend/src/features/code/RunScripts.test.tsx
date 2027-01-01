// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { codeApi } from "../../shared/api/code";
import { projectsApi } from "../../shared/api/projects";
import { ExecutionRecordPanel } from "./ExecutionRecordPanel";
import { RunScripts } from "./RunScripts";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("opens the run's exact project snapshot and distinguishes allowed paths from reads", async () => {
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true, value() { this.setAttribute("open", ""); },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true, value() { this.removeAttribute("open"); },
  });
  const run = {
    id: "first",
    research_id: "study",
    code: "python 'analysis 1.py'",
    project: {
      project_id: "archive", revision: "earlier", cwd: "程序",
      argv: ["python", "analysis 1.py"], paths: ["程序", "data.csv"],
    },
    project_members: { "程序": null, "程序/analysis 1.py": "hash1", "data.csv": "hash2" },
  };
  const tree = vi.spyOn(projectsApi, "tree").mockResolvedValue({
    project: {
      id: "archive", revision: "earlier", generation: 2, filename: "原项目.zip",
      archive_id: null, size: null, sha256: null, file_count: 8, created_at: "2026-12-01",
    },
    members: [],
    versions: [
      { revision: "latest", generation: 3, action: "edit", created_at: "2026-12-02" },
      { revision: "earlier", generation: 2, action: "rename", created_at: "2026-12-01" },
    ],
  });
  const view = render(<RunScripts run={run} />);
  expect(screen.getByText(run.code)).toBeTruthy();
  expect(screen.getByText("程序", { selector: "code" })).toBeTruthy();
  expect(screen.getByText(/允许访问 2 个项目文件，实际读取情况需核对程序/)).toBeTruthy();
  fireEvent.click(screen.getByText(/指定的访问范围/));
  expect(screen.getByText(/data\.csv/).textContent).toBe("程序\ndata.csv");
  expect(tree).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "查看当时的项目" }));
  expect(await screen.findByText(/项目快照.*第 2 版/)).toBeTruthy();
  expect(tree).toHaveBeenCalledWith("study", "archive", "earlier", expect.any(AbortSignal));
  expect(screen.queryByRole("combobox", { name: "项目版本" })).toBeNull();
  view.rerender(<RunScripts run={{
    ...run, id: "second", project: { ...run.project, paths: null, revision: "latest" },
  }} />);
  expect(screen.queryByText(/项目快照/)).toBeNull();
  expect(screen.getByText("访问范围为整个项目版本")).toBeTruthy();
  expect(tree).toHaveBeenCalledTimes(1);
});

it("reads a helper from the displayed execution on expansion and changes scope with the run", async () => {
  const read = vi
    .spyOn(codeApi, "script")
    .mockResolvedValueOnce("def old(): pass")
    .mockResolvedValueOnce("def new(): pass");
  const run = {
    id: "first",
    research_id: "study",
    code: "from helper import old",
    workspace_snapshot: {
      entry: "main.py",
      files: { "main.py": "rev1", "helper.py": "helper1" },
    },
  };
  const { rerender } = render(<RunScripts run={run} />);
  expect(screen.getByText(run.code)).toBeTruthy();
  expect(read).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText(/^helper\.py/));
  await screen.findByText("def old(): pass");
  expect(read).toHaveBeenCalledWith(
    "study",
    "first",
    "helper.py",
    expect.any(AbortSignal),
  );
  rerender(
    <RunScripts
      run={{ ...run, id: "second", code: "from helper import new" }}
    />,
  );
  expect(screen.queryByText("def old(): pass")).toBeNull();
  fireEvent.click(screen.getByText(/^helper\.py/));
  await waitFor(() => expect(screen.getByText("def new(): pass")).toBeTruthy());
  expect(read).toHaveBeenCalledWith(
    "study",
    "second",
    "helper.py",
    expect.any(AbortSignal),
  );
});

const executionFacts = {
  same_outputs: ["fit.rds"], changed_outputs: ["table.csv"], previous_only: [], current_only: [],
  rebuild: {
    state: "succeeded", started: true, program: "workspace", project_files: 0, mounted_files: 2,
    supplied_values: 0, declared_uses: 1, case_seeds: {}, assessment_seed: 0,
    stated_randomness: null, outputs: {}, indexed_results: [], recovery_inputs: [],
  },
};

it("distinguishes supplied data from actual inclusion and lets a reader check the environment", async () => {
  vi.spyOn(codeApi, "execution").mockResolvedValue({
    ...executionFacts,
    interpreter: "r",
    version: "4.5.0",
    packages: { survival: "3.8.11", stats: "4.5.0" },
    runtime_sha256: "runtime",
    invocation_sha256: "invocation",
    previous_title: "原计算",
    entry_changed: true,
    runtime_changed: false,
    changed_inputs: [],
    changed_helpers: ["stats.R"],
  });
  const run = {
    research_id: "r",
    id: "a",
    environment: { runtime_sha256: "runtime" },
  };
  render(<ExecutionRecordPanel run={run} />);
  expect(await screen.findByText("交给程序的数据未变")).toBeTruthy();
  fireEvent.click(screen.getByText("复算资料与核对范围"));
  expect(screen.getByText(/实际纳入的记录和权重/).textContent).toContain("2 个文件");
  expect(screen.getByText(/1 个文件内容相同、1 个不同/)).toBeTruthy();
  expect(screen.getByText(/随机种子为 0/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "下载本次复算包" })).toBeTruthy();
  expect(screen.getByText("主脚本有修改")).toBeTruthy();
  fireEvent.click(screen.getByText(/4.5.0 的运行环境/));
  fireEvent.change(screen.getByLabelText("查找软件包"), {
    target: { value: "SURV" },
  });
  expect(screen.getByText("survival 3.8.11")).toBeTruthy();
});

it("identifies a failed software preparation before execution and keeps source digests on demand", async () => {
  const digest = "f".repeat(64);
  const read = vi.spyOn(codeApi, "execution").mockResolvedValue({
    ...executionFacts,
    rebuild: { ...executionFacts.rebuild, started: false, state: "failed", program: "project" },
    interpreter: "r", version: "4.5.0", packages: {}, runtime_sha256: "env",
    invocation_sha256: "run", changed_inputs: [], changed_helpers: [],
    software: {
      runtimes: { python: "3.12.4", r: "4.5.0" },
      packages: [
        { language: "python", name: "pycountry", version: "24.6.1", source: "PyPI",
          sha256: digest, url: "https://untrusted.invalid/pkg" },
        { language: "r", name: "bit", version: "4.6.0", source: "CRAN" },
      ],
      package_count: 2, differences: [], difference_count: 0, issue_count: 0,
      failure: { stage: "build", message: "缺少编译工具。" },
    },
  });
  render(<ExecutionRecordPanel run={{ research_id: "r", id: "a", environment: { runtime_sha256: "env" } }} />);
  const summary = await screen.findByText(/软件环境.*Python/);
  expect(summary.textContent).toContain("离线安装时中断");
  fireEvent.click(summary);
  expect(await screen.findByText("项目命令未运行。缺少编译工具。")).toBeTruthy();
  expect(screen.queryByText("下载本次复算包")).toBeNull();
  expect(screen.getByText(/bit 4.6.0（CRAN）/)).toBeTruthy();
  const source = screen.getByText(/pycountry 24.6.1（PyPI）/);
  expect(source.closest("details")?.open).toBe(false);
  fireEvent.click(source);
  expect(screen.getByText("SHA-256 " + digest).closest("details")?.open).toBe(true);
  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.queryByText(/untrusted/)).toBeNull();
  expect(read).toHaveBeenCalledTimes(1);
});
