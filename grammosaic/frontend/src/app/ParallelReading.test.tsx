// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { RESEARCH_ATTACHMENT_EVENT } from "../shared/ResearchElement";
import { codeApi, type CodeRunSummary } from "../shared/api/code";
import type { ResearchObjectReference } from "../shared/api/workspace";
import type { Study } from "../shared/study";
import {
  ReadingStage,
  readingPin,
  sameReading,
  useParallelReading,
} from "./ParallelReading";

const subset = {
  kind: "code" as const,
  run_id: "run",
  artifact_name: "sample.csv",
  row_indices: [1, 3],
};
const result = { ...subset, run_id: "another", row_indices: null };
const runs = ["run", "another"].map((id) => ({
  id,
  research_id: "r",
  artifacts: [
    {
      name: "sample.csv",
      url: "/data/" + id,
      media_type: "text/csv",
      sha256: id,
    },
    { name: "result.view.json", view: true, sha256: "graph" },
  ],
})) as unknown as CodeRunSummary[];

function Reader({
  target,
  research = "r",
  available = runs,
  wide = true,
  citation,
  page,
}: {
  target: ResearchObjectReference | null;
  research?: string;
  available?: CodeRunSummary[];
  wide?: boolean;
  citation?: Parameters<typeof useParallelReading>[3];
  page?: string;
}) {
  const state = useParallelReading(target, {
    study: { server: { id: research } } as Study,
    runs: available,
    cards: [],
    openMaterials: vi.fn(),
  }, wide, citation, page);
  return (
    <>
      {state.action && (
        <button onClick={state.action.run}>{state.action.label}</button>
      )}
      {state.pending}
      <ReadingStage comparison={state}>
        <p>当前页</p>
      </ReadingStage>
    </>
  );
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("defers the second reader, keeps original row numbers for references, and discards it between studies", async () => {
  const text = vi
    .spyOn(codeApi, "text")
    .mockResolvedValue("language\nzero\none\ntwo\nthree");
  const view = render(<Reader target={subset} />);
  fireEvent.click(screen.getByRole("button", { name: "固定表中 2 行" }));
  view.rerender(<Reader target={null} />);
  expect(text).not.toHaveBeenCalled();
  view.rerender(<Reader target={result} />);
  const pane = within(screen.getByRole("complementary", { name: "固定对照" }));
  expect(await pane.findByText("one")).toBeTruthy();
  expect(pane.getByText("three")).toBeTruthy();
  expect(pane.queryByText("zero")).toBeNull();
  expect(pane.queryByText("two")).toBeNull();
  expect(pane.getByText(/下载完整原表/)).toBeTruthy();
  const attachment = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attachment, {
    once: true,
  });
  fireEvent.click(pane.getByText("引用这些记录"));
  expect(attachment.mock.calls[0][0].detail.references).toEqual([subset]);
  view.rerender(<Reader target={null} />);
  expect(screen.queryByRole("complementary")).toBeNull();
  view.rerender(<Reader target={result} />);
  expect(screen.getByRole("complementary")).toBeTruthy();
  expect(text).toHaveBeenCalledTimes(1);
  view.rerender(<Reader target={result} research="elsewhere" />);
  expect(screen.queryByText("three")).toBeNull();
  view.rerender(<Reader target={result} />);
  expect(screen.queryByRole("complementary")).toBeNull();
  expect(screen.getByRole("button", { name: "固定数表" })).toBeTruthy();
});

it("switches to one intact reader when space is tight and keeps its selection after resizing", async () => {
  const text = vi.spyOn(codeApi, "text").mockResolvedValue("language\nzero\none\ntwo\nthree");
  const view = render(<Reader target={subset} />);
  fireEvent.click(screen.getByRole("button", { name: "固定表中 2 行" }));
  view.rerender(<Reader target={result} wide={false} page="A" />);
  expect(screen.queryByRole("complementary")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "已固定表中 2 行" }));
  const pane = screen.getByRole("complementary");
  expect(pane.querySelector("header")?.hidden).toBe(true);
  expect(within(screen.getByRole("group", { name: "切换对照内容" })).getByRole("button", { name: "取消固定" })).toBeTruthy();
  const box = (await within(pane).findAllByRole("checkbox"))[1];
  fireEvent.click(box);
  expect(screen.queryByRole("region", { name: "研究工作页" })).toBeNull();
  view.rerender(<Reader target={result} wide={false} page="B" />);
  expect(screen.getByRole("region", { name: "研究工作页" })).toBeTruthy();
  expect(screen.queryByRole("complementary")).toBeNull();
  view.rerender(<Reader target={result} page="B" />);
  expect(screen.getByRole("complementary")).toBe(pane);
  expect(pane.querySelector("header")?.hidden).toBe(false);
  expect(box).toHaveProperty("checked", true);
  expect(text).toHaveBeenCalledTimes(1);
});

it("opens the selected original row in the analysis without modifying the report's row set", async () => {
  vi.spyOn(codeApi, "text").mockResolvedValue("language\nzero\none\ntwo\nthree");
  const citation = { pin: readingPin("r", subset, runs)!, open: vi.fn(), close: vi.fn() };
  const view = render(<Reader target={null} wide={false} citation={citation} />);
  const pane = screen.getByRole("complementary", { name: "报告引用的原件" });
  const row = await within(pane).findByRole("row", { name: /three/ });
  fireEvent.click(within(row).getByRole("checkbox"));
  view.rerender(<Reader target={null} citation={citation} />);
  fireEvent.click(within(pane).getByRole("button", { name: "进入分析" }));
  expect(citation.open).toHaveBeenCalledWith(expect.objectContaining({ ...subset, row_indices: [3] }));
  expect(citation.pin.reference).toMatchObject({ row_indices: [1, 3] });
  fireEvent.keyDown(pane, { key: "Escape" });
  expect(citation.close).toHaveBeenCalledTimes(1);
});

it("never offers an unavailable set of rows as an attachment", async () => {
  vi.spyOn(codeApi, "text").mockResolvedValue("language\nzero\none");
  const view = render(<Reader target={subset} />);
  fireEvent.click(screen.getByRole("button", { name: "固定表中 2 行" }));
  view.rerender(<Reader target={result} />);
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.queryByText("引用这些记录")).toBeNull();
  expect(screen.queryByText("整表加入讨论")).toBeNull();
});

it("does not replace a pinned artifact with a different version under the same name", () => {
  const text = vi.spyOn(codeApi, "text");
  const view = render(<Reader target={subset} />);
  fireEvent.click(screen.getByRole("button", { name: "固定表中 2 行" }));
  const changed = runs.map((r) => ({
    ...r,
    artifacts: r.artifacts?.map((a) => ({ ...a, sha256: "revised" })),
  }));
  view.rerender(<Reader target={result} available={changed} />);
  expect(screen.getByText(/无法读取对应版本的原件/)).toBeTruthy();
  expect(text).not.toHaveBeenCalled();
});

it("keeps a chart in place when its selected marks change, and excludes empty tables", () => {
  const chart = {
    kind: "code" as const,
    run_id: "run",
    artifact_name: "result.view.json",
  };
  const left = readingPin("r", { ...chart, selection_ids: ["a"] }, runs)!;
  const right = readingPin("r", { ...chart, selection_ids: ["b"] }, runs)!;
  expect(sameReading(left, right)).toBe(true);
  expect(sameReading(left, readingPin("r", subset, runs)!)).toBe(false);
  expect(readingPin("r", { ...subset, row_indices: [] }, runs)).toBeUndefined();
  expect(readingPin("other", chart, runs)).toBeUndefined();
});

it("compares two subsets of the same table by original rows, even if they have equal counts", () => {
  const pin = readingPin("r", subset, runs)!;
  expect(
    sameReading(
      pin,
      readingPin("r", { ...subset, row_indices: [1, 3] }, runs)!,
    ),
  ).toBe(true);
  expect(
    sameReading(
      pin,
      readingPin("r", { ...subset, row_indices: [1, 2] }, runs)!,
    ),
  ).toBe(false);
});

it("compares views and samples without splitting a reader on pagination", () => {
  const base = {
    kind: "exploration" as const,
    query: { variables: ["a", "b"], offset: 0, limit: 100 },
    reading: { view: "distribution" as const },
  };
  const a = readingPin("r", base, [])!;
  expect(
    sameReading(
      a,
      readingPin("r", { ...base, query: { ...base.query, offset: 100 } }, [])!,
    ),
  ).toBe(true);
  expect(
    sameReading(a, readingPin("r", { ...base, reading: { view: "map" } }, [])!),
  ).toBe(false);
  expect(
    sameReading(
      a,
      readingPin("r", { ...base, common_sample_ref: "another-sample" }, [])!,
    ),
  ).toBe(false);
});
