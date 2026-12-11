// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { codeApi } from "../../shared/api/code";
import { RunScripts } from "./RunScripts";

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it("reads a helper from the displayed execution on expansion and changes scope with the run", async () => {
  const read = vi.spyOn(codeApi, "script").mockResolvedValueOnce("def old(): pass").mockResolvedValueOnce("def new(): pass");
  const run = { id: "first", research_id: "study", code: "from helper import old",
    workspace_snapshot: { entry: "main.py", files: { "main.py": "rev1", "helper.py": "helper1" } },
  };
  const { rerender } = render(<RunScripts run={run} />);
  expect(screen.getByText(run.code)).toBeTruthy();
  expect(read).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText(/^helper\.py/));
  await screen.findByText("def old(): pass");
  expect(read).toHaveBeenCalledWith("study", "first", "helper.py", expect.any(AbortSignal));
  rerender(<RunScripts run={{ ...run, id: "second", code: "from helper import new" }} />);
  expect(screen.queryByText("def old(): pass")).toBeNull();
  fireEvent.click(screen.getByText(/^helper\.py/));
  await waitFor(() => expect(screen.getByText("def new(): pass")).toBeTruthy());
  expect(read).toHaveBeenCalledWith("study", "second", "helper.py", expect.any(AbortSignal));
});
