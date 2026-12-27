// @vitest-environment jsdom
import { useState, type ComponentProps } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { codeApi, type CodeRun } from "../shared/api/code";
import type { Study } from "../shared/study";
import { AnalysisWorkspace } from "./AnalysisWorkspace";

vi.mock("../shared/api/code", () => ({
  codeApi: { read: vi.fn(), findings: vi.fn(async () => []), text: vi.fn() },
}));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

type Results = ComponentProps<typeof AnalysisWorkspace>["results"];
const original = {
  name: "same.csv",
  origin: "execution" as const,
  media_type: "text/csv",
  url: "/earlier/same.csv",
  sha256: "old",
  size: 128,
};
const earlier = {
  id: "old",
  research_id: "r",
  title: "仅计有规则的社会",
  status: "succeeded",
  artifacts: [
    original,
    {
      ...original,
      name: "rules.png",
      media_type: "image/png",
      url: "/earlier/rules.png",
    },
  ],
} as CodeRun;
const current = {
  ...earlier,
  id: "current",
  title: "把第 1 类计入分母",
  artifacts: [
    { ...original, name: "other.csv", url: "/current/other.csv" },
    { ...original, sha256: "new", url: "/current/same.csv" },
  ],
  output_links: [
    { name: "ea", output: "other.csv" },
    {
      name: "outputs/other.csv",
      output: original.name,
      source_rows_column: "member_rows",
    },
  ],
};

it("moves between cited rows, the complete analysis, a changed denominator and the original figure", async () => {
  const open = vi.fn();
  const browse = vi.fn();
  const reference = vi.fn();
  const cited = {
    run_id: earlier.id,
    artifact_name: original.name,
    row_indices: [1],
  };
  vi.mocked(codeApi.text).mockImplementation(async (url) =>
    url === original.url ? "组,分母\n甲,41\n乙,26" : "组,分母\n甲,58\n乙,73",
  );
  function Harness() {
    const [reading, select] = useState<Results["reading"]>(cited);
    const navigate = (id: string, name?: string | null) => {
      open(id, name);
      select({ run_id: id, artifact_name: name });
    };
    return (
      <AnalysisWorkspace
        analysis={{
          id: "a",
          title: "两种分母下的土地继承",
          question: "",
          common_sample_refs: [],
          code_run_ids: [earlier.id, current.id],
          visualization_ids: [],
        }}
        active
        study={{ context: {}, updateContext: vi.fn() } as unknown as Study}
        purposes={
          <button onClick={() => select(cited)}>核对此前引用的第二行</button>
        }
        tableActions={{
          research: "r",
          refresh: "1",
          canApply: false,
          open: vi.fn(),
          apply: vi.fn(),
          inputs: { links: {}, tables: [] },
          browse: (target) => {
            browse(target);
            select(null);
          },
        }}
        onReference={reference}
        requestedPosition={
          reading ? { kind: "code", scroll: 0, ...reading } : undefined
        }
        onOpenCode={navigate}
        results={{
          reading,
          onOpen: navigate,
          runs: [earlier, current],
          research: "r",
          version: "1",
          busy: false,
          error: "",
          refresh: vi.fn(),
          onDiscussion: vi.fn(),
          visualizations: [],
        }}
      />
    );
  }
  render(<Harness />);
  const selected = async () =>
    (
      (await screen.findByRole("checkbox", {
        name: "选择第 2 条记录",
      })) as HTMLInputElement
    ).checked;
  const overview = () =>
    fireEvent.click(screen.getByRole("button", { name: "完整分析" }));
  expect(await selected()).toBe(true);
  expect(screen.queryByText("核对此前引用的第二行")).toBeNull();
  overview();
  expect(browse).toHaveBeenCalledWith({ kind: "analysis", id: "a" });
  expect(reference).toHaveBeenLastCalledWith(null);
  expect(screen.queryByRole("table")).toBeNull();
  expect(open).not.toHaveBeenCalled();
  expect(codeApi.read).not.toHaveBeenCalled();
  const index = within(screen.getByRole("region", { name: "按计算查看成果" }));
  expect(
    index.getByRole("button", { name: /other.csv.*样本明细/ }),
  ).toBeTruthy();
  expect(index.getByRole("button", { name: /same.csv.*结果表/ })).toBeTruthy();
  fireEvent.click(index.getByRole("button", { name: /把第 1 类计入分母/ }));
  expect((await screen.findByRole("table")).textContent).toContain("73");
  expect(open).toHaveBeenLastCalledWith(current.id, original.name);
  expect(codeApi.read).not.toHaveBeenCalled();
  expect(screen.queryByRole("navigation", { name: "研究图形" })).toBeNull();
  overview();
  fireEvent.click(screen.getByRole("button", { name: /rules.png/ }));
  expect(screen.getByRole("img").getAttribute("src")).toBe(
    "/earlier/rules.png",
  );
  overview();
  fireEvent.click(screen.getByRole("button", { name: "核对此前引用的第二行" }));
  expect(await selected()).toBe(true);
  expect(screen.getByRole("table").textContent).toContain("26");
  expect(codeApi.text).toHaveBeenLastCalledWith(
    original.url,
    expect.any(AbortSignal),
  );
});
