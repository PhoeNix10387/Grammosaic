// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ReferenceReading, type ReferenceSnapshot } from "./ReferenceReading";
import { reportApi } from "../../shared/api/report";
vi.mock("../../shared/api/report", () => ({
  reportApi: { read: vi.fn() },
}));
vi.mock("../results/ModelComparison", () => ({
  ModelComparisonValue: ({ value }: { value: { marker: string } }) => (
    <p>{value.marker}</p>
  ),
}));
vi.mock("../analysis/ReductionResult", () => ({
  ReductionResult: ({
    fit,
    initialComponent,
    take,
  }: {
    fit: { id: string };
    initialComponent: number;
    take?: unknown;
  }) => (
    <p>
      {fit.id} · axis {initialComponent} · {take ? "editable" : "saved"}
    </p>
  ),
}));
afterEach(() => {
  cleanup();
  vi.mocked(reportApi.read).mockReset();
});
const reportSnapshot: Extract<ReferenceSnapshot, { kind: "report" }> = {
  kind: "report",
  request: { kind: "report", report_id: "saved" },
  value: {
    id: "saved",
    research_id: "study",
    plan_id: null,
    title: "Original report",
    created_at: "2026-11-03T00:00:00Z",
    narrative: null,
    results: [],
    records: [],
  },
};
const savedReport = {
  id: "saved",
  research_id: "study",
  plan_id: null,
  title: "Original report",
  created_at: "2026-11-03T00:00:00Z",
  html: "<html><head></head><body>Saved text</body></html>",
};
it("reads original report HTML by its attached identity in a sandbox with local anchors", async () => {
  vi.mocked(reportApi.read).mockResolvedValue(savedReport);
  render(<ReferenceReading research="study" snapshot={reportSnapshot} />);
  expect(screen.getByRole("heading", { name: "Original report" })).toBeTruthy();
  expect(screen.getByRole("status").textContent).toContain(
    "正在读取原研究报告",
  );
  const frame = await screen.findByTitle("研究报告预览");
  expect(reportApi.read).toHaveBeenCalledWith(
    "study",
    "saved",
    expect.any(AbortSignal),
  );
  expect(frame.getAttribute("sandbox")).toBe("allow-downloads");
  expect(frame.getAttribute("srcdoc")).toContain('<base href="about:srcdoc">');
});
it("rejects a different report identity and retries the same original report", async () => {
  vi.mocked(reportApi.read)
    .mockResolvedValueOnce({ ...savedReport, id: "other-report" })
    .mockResolvedValueOnce(savedReport);
  render(<ReferenceReading research="study" snapshot={reportSnapshot} />);
  expect((await screen.findByRole("alert")).textContent).toContain(
    "不属于原报告",
  );
  expect(screen.queryByTitle("研究报告预览")).toBeNull();
  expect(screen.getByRole("heading", { name: "Original report" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "重试读取" }));
  await screen.findByTitle("研究报告预览");
  expect(reportApi.read).toHaveBeenCalledTimes(2);
  expect(reportApi.read).toHaveBeenLastCalledWith(
    "study",
    "saved",
    expect.any(AbortSignal),
  );
});
it("presents the frozen comparison and explicit reduction axis", () => {
  const { rerender } = render(
    <ReferenceReading
      research="study"
      snapshot={
        {
          kind: "comparison",
          value: { marker: "Original comparison" },
        } as unknown as ReferenceSnapshot
      }
    />,
  );
  expect(screen.getByText("Original comparison")).toBeTruthy();
  rerender(
    <ReferenceReading
      research="study"
      snapshot={
        {
          kind: "reduction",
          request: {
            kind: "reduction",
            calculation_id: "saved-fit",
            component_index: 3,
          },
          value: {
            id: "saved-fit",
            request: { method: { kind: "reduction", algorithm: "pca" } },
          },
        } as ReferenceSnapshot
      }
    />,
  );
  expect(screen.getByText("saved-fit · axis 3 · saved")).toBeTruthy();
});

it("reads a frozen code execution and its explicitly referenced original artifact", () => {
  render(
    <ReferenceReading
      research="study"
      snapshot={{
        kind: "code",
        request: {
          kind: "code",
          run_id: "original-run",
          artifact_name: "figure.png",
        },
        value: {
          id: "original-run",
          research_id: "study",
          operation_id: "operation",
          title: "原分析",
          language: "python",
          code: "print(2)",
          timeout_seconds: 30,
          background: false,
          status: "succeeded",
          created_at: "2026-10-22T00:00:00Z",
          stdout: "2",
          stderr: "",
          artifacts: [
            {
              name: "figure.png",
              origin: "execution",
              media_type: "image/png",
              size: 10,
              sha256: "original-digest",
              url: "/api/original/figure.png",
            },
          ],
        },
      }}
    />,
  );
  expect(
    screen.getByRole("img", { name: "figure.png" }).getAttribute("src"),
  ).toBe("/api/original/figure.png");
  expect(screen.queryByText("print(2)")).toBeNull();
  expect(screen.queryByText("文件、代码与运行记录")).toBeNull();
  expect(
    screen.getByRole("link", { name: "下载 figure.png" }).getAttribute("href"),
  ).toBe("/api/original/figure.png");
});
