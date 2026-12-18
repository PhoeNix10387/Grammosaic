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
import { ExecutionRecordPanel } from "./ExecutionRecordPanel";
import { RunScripts } from "./RunScripts";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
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

it("distinguishes supplied data from actual inclusion and lets a reader check the environment", async () => {
  vi.spyOn(codeApi, "execution").mockResolvedValue({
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
  expect(screen.getByText(/还要看程序/)).toBeTruthy();
  expect(screen.getByText("主脚本有修改")).toBeTruthy();
  fireEvent.click(screen.getByText(/4.5.0 的运行环境/));
  fireEvent.change(screen.getByLabelText("查找软件包"), {
    target: { value: "SURV" },
  });
  expect(screen.getByText("survival 3.8.11")).toBeTruthy();
});
