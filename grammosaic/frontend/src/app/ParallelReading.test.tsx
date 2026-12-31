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
import * as maps from "../features/samples/LazyDomainVisualization";
import * as sources from "../features/samples/LazyExploration";
import * as native from "../features/code/LazyNativeCodeView";
import {
  ReadingStage,
  pinForVisit,
  readingPin,
  sameReading,
  useParallelReading,
  type ReadingPin,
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
  analysis_id: "analysis-" + id,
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
  initialPin,
  restore,
}: {
  target: ResearchObjectReference | null;
  research?: string;
  available?: CodeRunSummary[];
  wide?: boolean;
  citation?: Parameters<typeof useParallelReading>[3];
  page?: string;
  initialPin?: ReadingPin;
  restore?: ReadingPin;
}) {
  const state = useParallelReading(target, {
    study: { server: { id: research } } as Study,
    runs: available,
    cards: [],
    openMaterials: vi.fn(),
  }, wide, citation, page, initialPin);
  return (
    <>
      {state.action && (
        <button onClick={state.action.run}>{state.action.label}</button>
      )}
      {state.pending}
      {restore && <button onClick={() => state.restorePin(restore)}>恢复对照</button>}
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

it("keeps a newly pinned origin through a trip back to the directory, and respects dismissal", () => {
  const pinned = readingPin("r", subset, runs)!;
  const different = readingPin("r", result, runs)!;
  const earlier = { ...pinned, cursors: { table: { top: 130 } } };
  expect(pinForVisit(pinned, undefined)).toBe(pinned);
  expect(pinForVisit(pinned, different)).toBe(pinned);
  expect(pinForVisit(pinned, earlier)).toBe(earlier);
  expect(pinForVisit(undefined, pinned)).toBeUndefined();
  expect(pinForVisit(undefined, pinned, true)).toBe(pinned);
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
  fireEvent.click(pane.getByText("引用这 2 条"));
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

it("resumes a pinned reader independently of a report citation to the very same file", async () => {
  vi.spyOn(codeApi, "text").mockResolvedValue("language\nzero\none\ntwo\nthree");
  const fixed = readingPin("r", subset, runs)!;
  const citation = { pin: readingPin("r", subset, runs)!, open: vi.fn(), close: vi.fn() };
  const ui = render(<Reader target={result} initialPin={fixed} />);
  const frame = async () => (await screen.findByRole("table")).parentElement!;
  fireEvent.scroll(await frame(), { target: { scrollLeft: 64, scrollTop: 135 } });
  const recorded = structuredClone(fixed);
  expect(recorded.cursors).not.toEqual({});
  ui.rerender(<Reader target={result} citation={citation} />);
  expect((await frame()).scrollLeft).toBe(0);
  fireEvent.scroll(await frame(), { target: { scrollLeft: 34, scrollTop: 85 } });
  ui.rerender(<Reader target={result} restore={recorded} />);
  expect((await frame()).scrollTop).toBe(135);
  fireEvent.scroll(await frame(), { target: { scrollLeft: 17, scrollTop: 31 } });
  fireEvent.click(screen.getByText("恢复对照"));
  expect((await frame()).scrollLeft).toBe(64);
  expect((await frame()).scrollTop).toBe(135);
  expect(fixed.reference).toEqual(subset);
  expect(JSON.stringify(recorded.cursors)).not.toContain("three");
  expect(citation.pin.cursors).not.toEqual(recorded.cursors);
});

it("restores the fixed map's selected 98 observations while preserving the cited map", () => {
  const map = { kind: "visualization" as const, visualization_id: "saved-map", reading: "map" as const };
  const keys = Array.from({length: 98}, (_, index) => "language-" + index);
  vi.spyOn(maps, "DomainVisualizationReading").mockImplementation(({opening, onReference}) =>
    <button onClick={() => onReference?.({...map, object_keys: keys})}>地图选取 {opening?.object_keys?.length ?? 0}</button>);
  const pin = readingPin("r", map, [])!;
  const ui = render(<Reader target={result} initialPin={pin}/>);
  fireEvent.click(screen.getByText("地图选取 0"));
  expect(pin.reference).toEqual(map);
  const restored = structuredClone(pin);
  ui.unmount();
  render(<Reader target={result} initialPin={restored}/>);
  expect(screen.getByText("地图选取 98")).toBeTruthy();
  expect(maps.DomainVisualizationReading).toHaveBeenLastCalledWith(expect.objectContaining({opening: {...map,object_keys:keys}}), undefined);
});

it("restores the offset and view of a pinned exploration without borrowing another sample's choices", () => {
  const original = { kind: "exploration" as const, common_sample_ref: "first",
    query: { variables: ["a", "b"], offset: 0, limit: 100 }, reading: {view: "map" as const} };
  vi.spyOn(sources, "SourceExploration").mockImplementation(({reference, onReferenceChange}) =>
    <><button onClick={() => onReferenceChange({ ...reference, reading: {view: "table"},
      query: {...reference.query, offset: 200} })}>{reference.reading?.view} {reference.query.offset}</button>
      <button onClick={() => onReferenceChange({...original, common_sample_ref:"other"})}>另一样本</button></>);
  const pin = readingPin("r", original, [])!;
  const ui = render(<Reader target={result} initialPin={pin}/>);
  fireEvent.click(screen.getByText("map 0"));
  fireEvent.click(screen.getByText("另一样本"));
  expect(pin.reference).toEqual(original);
  ui.unmount();
  render(<Reader target={result} initialPin={structuredClone(pin)}/>);
  expect(screen.getByText("table 200")).toBeTruthy();
  expect(pin.cursors?.view).toMatchObject({ common_sample_ref: "first" });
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
  // jsdom does not dispatch the browser's dialog cancel event on Escape.
  const dialog = document.createElement("dialog");
  const content = document.createElement("button");
  dialog.append(content);
  pane.append(dialog);
  dialog.open = true;
  expect(fireEvent.keyDown(content, { key: "Escape" })).toBe(true);
  expect(citation.close).not.toHaveBeenCalled();
  dialog.remove();
  fireEvent.keyDown(pane, { key: "Escape" });
  expect(citation.close).toHaveBeenCalledTimes(1);
});

it("never offers an unavailable set of rows as an attachment", async () => {
  vi.spyOn(codeApi, "text").mockResolvedValue("language\nzero\none");
  const view = render(<Reader target={subset} />);
  fireEvent.click(screen.getByRole("button", { name: "固定表中 2 行" }));
  view.rerender(<Reader target={result} />);
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.queryByText(/引用这 .* 条/)).toBeNull();
  expect(screen.queryByText("引用整表")).toBeNull();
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
  const citation = {pin: readingPin("r", subset, runs)!, open: vi.fn(), close: vi.fn()};
  view.rerender(<Reader target={null} available={changed} citation={citation} />);
  const pane = within(screen.getByRole("complementary", {name:"报告引用的原件"}));
  expect(pane.getByText(/无法读取对应版本的原件/)).toBeTruthy();
  const enter = pane.getByRole("button", {name:"进入分析"});
  expect(enter.hasAttribute("disabled")).toBe(true);
  fireEvent.click(enter);
  expect(citation.open).not.toHaveBeenCalled();
  expect(text).not.toHaveBeenCalled();
});

it("offers the selected upload rows when the reader moves from a report chart to its source", () => {
  const pin = readingPin("r", {kind:"code", run_id:"run", artifact_name:"result.view.json"}, runs)!;
  const upload = {kind:"upload" as const, file_id:"file", sha256:"original", row_indices:[4,7]};
  vi.spyOn(native, "NativeCodeView").mockImplementation(({onReference}) =>
    <button onClick={() => onReference?.(upload)}>选择两条上传记录</button>);
  const open = vi.fn();
  render(<Reader target={null} citation={{pin, open, close:vi.fn()}}/>);
  fireEvent.click(screen.getByText("选择两条上传记录"));
  fireEvent.click(screen.getByRole("button", {name:"查看上传原行"}));
  expect(open).toHaveBeenCalledWith(upload);
});

it("compares the selected marks, not just their parent chart, and excludes empty tables", () => {
  const chart = {
    kind: "code" as const,
    run_id: "run",
    artifact_name: "result.view.json",
  };
  const left = readingPin("r", { ...chart, selection_ids: ["a"] }, runs)!;
  const right = readingPin("r", { ...chart, selection_ids: ["b"] }, runs)!;
  expect(sameReading(left, right)).toBe(false);
  expect(sameReading(left, readingPin("r", chart, runs)!)).toBe(false);
  const marks = (ids: string[]) => readingPin("r", { ...chart, selection_ids: ids }, runs)!;
  expect(sameReading(marks(["b","a"]), marks(["a","b"]))).toBe(true);
  expect(sameReading(left, readingPin("r", subset, runs)!)).toBe(false);
  expect(readingPin("r", { ...subset, row_indices: [] }, runs)).toBeUndefined();
  expect(readingPin("other", chart, runs)).toBeUndefined();
});

it("distinguishes the objects, coverage and missingness frame of the same map", () => {
  const map = { kind: "visualization" as const, visualization_id: "v", reading: "map" as const };
  const pin = (reference: ResearchObjectReference) => readingPin("r", reference, [])!;
  const chosen = pin({ ...map, object_keys: ["a", "b"], selection_label: "第一种称呼" });
  expect(sameReading(chosen, pin({ ...map, object_keys: ["b", "a"], selection_label: "同一组选区" }))).toBe(true);
  expect(sameReading(chosen, pin({ ...map, object_keys: ["a", "c"] }))).toBe(false);
  const coverage = { dimension: "family", group_key: "g", status: "usable" } as const;
  expect(sameReading(
    pin({ ...map, coverage: { ...coverage, column_id: "a" } }),
    pin({ ...map, coverage: { ...coverage, column_id: "b" } }),
  )).toBe(false);
  const frame = { ...map, reading: "missing" as const, missing_pattern: { a: "present" } };
  expect(sameReading(
    pin({ ...frame, missing_scope: { base: "all" } }),
    pin({ ...frame, missing_scope: { base: "column", column_id: "b" } }),
  )).toBe(false);
  const exploration = {
    kind: "exploration" as const, common_sample_ref: "sample:1",
    query: { variables: ["a", "b"], offset: 0, limit: 20 },
    reading: { view: "distribution" as const, column_id: "a" },
  };
  expect(sameReading(
    pin({ ...exploration, object_keys: ["a"] }), pin({ ...exploration, object_keys: ["b"] }),
  )).toBe(false);
  expect(sameReading(pin(exploration), pin({
    ...exploration, reading: { view: "distribution", column_id: "b" },
  }))).toBe(false);
});

it("does not borrow a different sample weighting, cell, denominator or estimate", () => {
  const base = { kind: "common_sample" as const, sample_ref: "sample:1" };
  type Reference = Extract<ResearchObjectReference, {kind:"common_sample"}>;
  type Sample = NonNullable<Reference["sample_reading"]>;
  const location = (sample_reading: Sample, display?: ReadingPin["sample"]) =>
    readingPin("r", { ...base, sample_reading }, [], display)!;
  const rate: Sample = { weighting: "members", axes: ["a","b"], cell: ["1","2"], metric: "row_proportion" };
  expect(sameReading(location(rate), location({ ...rate, weighting: "equal_language" }))).toBe(false);
  expect(sameReading(location(rate), location({ ...rate, axes: ["b","a"] }))).toBe(false);
  expect(sameReading(location(rate), location({ ...rate, cell: ["2","1"] }))).toBe(false);
  expect(sameReading(location(rate), location({ ...rate, metric: "column_proportion" }))).toBe(false);
  expect(sameReading(location(rate, { members: "numerator" }), location(rate, { members: "denominator" }))).toBe(false);
  expect(sameReading(
    location(rate, { members: "denominator", offset: 20 }),
    location(rate, { members: "denominator", offset: 0 }),
  )).toBe(true);
  const estimate: NonNullable<Sample["estimate"]> = {
    outcome_id: "a", category: "3", contrast: { column:"b", reference:"0", comparison:"1" },
    allocation_scope: "sample",
    retain_parent_weights: false, part: "reference",
  };
  const split: Sample = { weighting: "equal_language", estimate };
  expect(sameReading(location(split), location({
    ...split, estimate: { ...estimate, allocation_scope: "compared" },
  }))).toBe(false);
  const selected: Sample = { weighting: "equal_language_within_group", estimate };
  expect(sameReading(location(selected), location({ ...selected, estimate: { ...estimate, part: "reference_event" } }))).toBe(false);
  expect(sameReading(location(selected), location({ ...selected, estimate: { ...estimate, retain_parent_weights: true } }))).toBe(false);
  expect(sameReading(location(selected), location({ ...selected, estimate: { ...estimate, search: null } }))).toBe(true);
});

it("keeps the role and exact reference population when comparing members of one chart", () => {
  const pin = (reference_rows: number[], role: "numerator" | "remainder" = "numerator") =>
    readingPin("r", {
      kind: "code", run_id: "run", artifact_name: "result.view.json", selection_ids: ["x"],
      member_focus: {
        run_id: "another", artifact_name: "sample.csv", role, row_indices: [3], reference_rows,
      },
    }, runs)!;
  expect(sameReading(pin([1, 3]), pin([1, 3]))).toBe(true);
  expect(sameReading(pin([1, 3]), pin([3, 1]))).toBe(true);
  expect(sameReading(pin([1, 3]), pin([2, 3]))).toBe(false);
  expect(sameReading(pin([1, 3]), pin([1, 3], "remainder"))).toBe(false);
});

it("keeps the pinned marks across two analyses, even with the same chart name and bytes", () => {
  vi.spyOn(native, "NativeCodeView").mockImplementation(({ run, selectionIds }) =>
    <p>固定位置 {run.id}　{selectionIds?.join(" + ")}</p>);
  const chart = { kind: "code" as const, run_id: "run", artifact_name: "result.view.json" };
  const left = { ...chart, selection_ids: ["first", "second"] };
  const ui = render(<Reader target={left} page="analysis-run" />);
  fireEvent.click(screen.getByRole("button", { name: "固定图表" }));
  ui.rerender(<Reader target={{ ...left, selection_ids: ["second", "first"] }} page="analysis-run" />);
  expect(screen.queryByRole("complementary")).toBeNull();
  ui.rerender(<Reader target={{ ...left, selection_ids: ["another"] }} page="analysis-run" />);
  const fixed = screen.getByRole("complementary", { name: "固定对照" });
  expect(within(fixed).getByText(/固定位置 run\s+first \+ second/)).toBeTruthy();
  ui.rerender(<Reader target={{ ...left, run_id: "another" }} page="analysis-another" />);
  expect(screen.getByRole("complementary")).toBe(fixed);
  expect(within(fixed).getByText(/固定位置 run\s+first \+ second/)).toBeTruthy();
  ui.rerender(<Reader target={left} page="analysis-run" />);
  expect(screen.queryByRole("complementary")).toBeNull();
});

it("resumes a reader's changed chart selection separately from the original citation and checked rows", () => {
  const cited = {kind:"code" as const, run_id:"run", artifact_name:"result.view.json", selection_ids:["cited"]};
  const changed = {...cited, selection_ids:["reader"]};
  const pin = readingPin("r", cited, runs)!;
  const open = vi.fn();
  vi.spyOn(native, "NativeCodeView").mockImplementation(({onSelectReading, onReference, selectionIds}) =>
    <button onClick={() => {
      onSelectReading?.(changed);
      onReference?.(subset);
    }}>查阅 {selectionIds?.join(" ")}</button>);
  const session = render(<Reader target={null} citation={{pin, open, close:vi.fn()}}/>);
  fireEvent.click(screen.getByText("查阅 cited"));
  expect(pin.cursors?.view).toEqual(changed);
  expect(pin.reference).toEqual(cited);
  fireEvent.click(screen.getByRole("button", {name:"打开原表"}));
  expect(open).toHaveBeenCalledWith(subset);
  session.unmount();
  render(<Reader target={null} citation={{pin:structuredClone(pin), open, close:vi.fn()}}/>);
  expect(screen.getByText("查阅 reader")).toBeTruthy();
});

it("identifies a cited source row by version, file and column", () => {
  const reference = { kind: "upload" as const, file_id: "u", sha256: "source-v1",
    row_indices: [4, 8], column: "annotation" };
  const fixed = readingPin("r", reference, [])!;
  expect(sameReading(fixed, readingPin("r", { ...reference, row_indices: [8, 4] }, [])!)).toBe(true);
  for (const change of [
    { file_id: "other" }, { sha256: "source-v2" }, { row_indices: [4, 9] }, { column: "form" },
  ]) {
    expect(sameReading(fixed, readingPin("r", { ...reference, ...change }, [])!)).toBe(false);
  }
});

it("compares two subsets of the same table by original rows, even if they have equal counts", () => {
  const pin = readingPin("r", subset, runs)!;
  expect(sameReading(pin, readingPin("r", {...subset, row_indices:[3, 1]}, runs)!)).toBe(true);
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

it("records the citation's chart title without adding a duplicate reader heading", () => {
  const title = "形容词和基数词在名词的哪一边？";
  const name = "chart-f4084921082e479d9b5c0387bc280022.view.json";
  const available = [{ ...runs[0], artifacts: [{ name, view: { title }, sha256: "chart" }] }] as CodeRunSummary[];
  const pin = readingPin("r", { kind: "code", run_id: "run", artifact_name: name }, available)!;
  expect(pin.artifactTitle).toBe(title);
  expect(sameReading(pin, { ...pin, artifactTitle: undefined })).toBe(true);
  vi.spyOn(native, "NativeCodeView").mockImplementation(() => <h3>{title}</h3>);
  render(<Reader target={null} available={available} citation={{ pin, open: vi.fn(), close: vi.fn() }} />);
  expect(screen.getAllByText(title)).toHaveLength(1);
});
