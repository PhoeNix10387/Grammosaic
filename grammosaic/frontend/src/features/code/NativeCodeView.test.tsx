import { MemberLists } from "../../shared/MemberLists";
import { ChartOverlapProvider } from "./ChartOverlap";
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
import { afterEach, expect, it, vi } from "vitest";
import { NativeCodeView } from "./NativeCodeView";
import { FigureComparison } from "./figureComparison";
import { ReaderPlaceProvider, VisitTableProvider, type ReaderPlaces } from "../../shared/readerPlace";
import { RESEARCH_ATTACHMENT_EVENT, RESEARCH_ELEMENT_MIME } from "../../shared/ResearchElement";
import { categoryColor } from "../../shared/scientificVisuals";
import * as client from "../../shared/api/client";
import {
  codeApi,
  type CodeRun,
  type CodeArtifact,
  type NativeView,
} from "../../shared/api/code";
vi.mock("../../shared/api/code", () => ({ codeApi: { view: vi.fn(), saveChart: vi.fn(), read: vi.fn(), text: vi.fn() } }));
afterEach(cleanup);
const artifact = {
  name: "figure.view.json",
  sha256: "a",
  origin: "execution",
} as CodeArtifact;
const run = { id: "run", research_id: "study" } as CodeRun;
const value: NativeView = {
  title: "原比例",
  primary: false,
  description: "真实表",
  chart: {
    show_legend: true,
    kind: "bar",
    source: { run_id: "run", artifact_name: "data.csv" },
    x: "category",
    y: "ratio",
    group: "group",
  },
  columns: ["category", "ratio", "group"],
  rows: [
    ["A", "0.25", "one"],
    ["A", "0.75", "two"],
  ],
  row_indices: [4, 7],
  selections: [
    {
      id: "original",
      label: "原群组",
      unit: "群组",
      sources: [{ run_id: "run", artifact_name: "data.csv", row_indices: [7] }],
      members: [{ visualization_id: "domain", keys: ["society:2"] }],
    },
  ],
};
it("shows the author's summary columns without deriving fractions or members from the percentage", async () => {
  const columns = ["family", "numerator", "n", "rate", "observed", "other"];
  const rows = [["甲", "15", "11", "27.3", "3", "A"], ["乙", "20", "13", "30.8", "4", "B"]];
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value, columns, rows, row_indices: [0, 1],
    chart: { ...value.chart, x: "family", x_label: "语系", y: "rate", group: null,
      measure: { unit: "percent", decimals: 1 }, numerator_columns: ["observed"], denominator_columns: ["n"] },
    selections: rows.map(([family], i) => ({ id: family, label: family, unit: "语系",
      sources: [{ artifact_name: "data.csv", row_indices: [i] }] })),
  });
  vi.mocked(codeApi.read).mockResolvedValue({
    ...run, artifacts: [{ name: "data.csv", url: "/table", media_type: "text/csv" } as CodeArtifact],
  });
  vi.mocked(codeApi.text).mockResolvedValue([columns, ...rows].map(row => row.join(",")).join("\n"));
  const { container } = render(<NativeCodeView run={run} artifact={artifact} />);
  fireEvent.click(await screen.findByRole("button", { name: /甲.*27.3%/ }));
  expect(container.querySelector('[data-role="group-count"]')).toBeNull();
  expect(screen.queryByRole("button", { name: "核对计算" })).toBeNull();
  expect(screen.getByText(/图中未记录逐项成员/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "查看原始数表" }));
  const table = await screen.findByRole("table", { name: "数表：data.csv" });
  const headers = () => within(table).getAllByRole("columnheader").slice(1, -1).map(th => th.textContent);
  expect(headers()).toEqual(["语系", "比例（%）", "分子（observed）", "分母（n）"]);
  expect(table.querySelector("caption")?.textContent).toContain("制图时将 observed 标为分子，将 n 标为分母");
  expect(within(table).getByRole("cell", { name: "3" })).toBeTruthy();
  expect(within(table).getByRole("cell", { name: "11" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "全部列" }));
  expect(headers()).toEqual(columns);
  expect(table.querySelector("caption")).toBeNull();
});

it("reads a bound comparison once per bar without appending it to the source label", async () => {
  const group = (label: string, row_index: number, count: number, total: number) => {
    const at = { run_id: run.id, artifact_name: "data.csv", row_index };
    return {
      label, rate: count / total, numerator_count: count, denominator_count: total,
      numerator: [{...at, column: "n"}], denominator: [{...at, column: "total"}],
    };
  };
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value,
    chart: {
      ...value.chart, group: null, category_labels: {A: "甲（8 种）", B: "乙"},
      y_label: "比例（%）", denominator_columns: ["total"], measure: {unit: "percent", decimals: 1},
    },
    columns: ["category", "ratio", "n", "total"],
    rows: [["A", "25", "2", "8"], ["B", "0", "0", "7"]],
    group_rates: {partition: false, scale: 100, unit: "语言",
      cells: [{count: 2, total: 8}, {count: 0, total: 7}]},
    resolved_key_comparisons: [{
      kind: "group_contrast", outcome: "出现", scope: "共同记录", caption: "本次比较",
      focal: group("甲", 4, 2, 8), reference: group("乙", 7, 0, 7), difference: .25,
    }],
  });
  const {container} = render(<NativeCodeView run={run} artifact={artifact} />);
  await waitFor(() => expect(container.querySelectorAll('[data-role="group-count"]')).toHaveLength(2));
  expect([...container.querySelectorAll('[data-role="category"] tspan')].map(t => t.textContent))
    .toEqual(["甲（8 种）", "乙"]);
  expect(screen.getByLabelText("甲（8 种）: 25.0%（2/8）")).toBeTruthy();
  expect(screen.getByLabelText("乙: 0.0%（0/7）")).toBeTruthy();
});

it("avoids repeating an author's exact fraction without dropping a distinct one", async () => {
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value,
    chart: { ...value.chart, group:null, category_labels:{A:"甲（2/8）",B:"乙（2/8）"},
      y_label:"占比", measure:{unit:"percent",decimals:1} },
    columns:["category","ratio","n","total"],
    rows:[["A","25","2","8"],["B","50","4","8"]],
    group_rates:{partition:false,scale:100,unit:"语言",cells:[{count:2,total:8},{count:4,total:8}]},
  });
  render(<NativeCodeView run={run} artifact={artifact}/>);
  expect(await screen.findByLabelText("甲（2/8）: 25.0%")).toBeTruthy();
  expect(screen.getByLabelText("乙（2/8）: 50.0%（4/8）")).toBeTruthy();
});

it("keeps independent fractions aligned with their own bars after legend reordering", async () => {
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value,
    chart: {
      ...value.chart,
      group_order: ["two", "one"],
      y_label: "比例（样本，%）",
      measure: { unit: "percent", decimals: 1 },
    },
    rows: [["A", "25", "one"], ["A", "75", "two"]],
    group_rates: {
      partition: false, scale: 100, unit: "语言",
      cells: [{ count: 2, total: 8 }, { count: 3, total: 4 }],
    },
  });
  const { container } = render(<NativeCodeView run={run} artifact={artifact} />);
  const first = await screen.findByLabelText("A，one: 25.0%（2/8）");
  const second = screen.getByLabelText("A，two: 75.0%（3/4）");
  expect(first.querySelector('[data-role="group-count"]')?.textContent).toBe("2/8");
  expect(second.querySelector('[data-role="group-count"]')?.textContent).toBe("3/4");
  expect(container.textContent).not.toContain("比例（样本，%）（%）");
  expect(container.querySelector('[data-role="composition"]')).toBeNull();
});

it("preserves the author's scope and footnote across composition, aligned and original views", async () => {
  const description = "仅含能定位的村镇。¹ 还要求没有超过5,000人的本土城镇。";
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value, description,
    chart: { ...value.chart, measure: { unit: "percent" } },
    rows: [["第六档¹", "25", "one"], ["第六档¹", "75", "two"]],
    group_rates: {
      partition: true, scale: 100, unit: "社会",
      cells: [{ count: 1, total: 4 }, { count: 3, total: 4 }],
    },
  });
  render(<NativeCodeView run={run} artifact={artifact} />);
  const svg = await screen.findByRole("group", { name: value.title });
  const check = () => {
    const caption = svg.closest("figure")!.querySelector("figcaption")!;
    expect(caption.compareDocumentPosition(svg) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(caption.textContent?.split(description)).toHaveLength(2);
    expect(svg.querySelector("desc")?.textContent).toContain(description);
    return caption.textContent;
  };
  expect(check()).toContain("段长表示组内比例");
  fireEvent.click(screen.getByRole("button", { name: "one" }));
  expect(check()).toContain("各条从零开始");
  expect(svg.querySelector("desc")?.textContent).not.toContain("段长表示组内比例");
  fireEvent.click(screen.getByRole("button", { name: "查看原图" }));
  expect(check()).toBe(description);
});

it("keeps the numerator and denominator under their own percentage beside a report", async () => {
  const width = vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(352);
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  try {
    vi.mocked(codeApi.view).mockResolvedValue({
      ...value,
      chart: { ...value.chart, measure: { unit: "percent", decimals: 1 } },
      rows: [["A", "62.5", "one"], ["A", "37.5", "two"]],
      group_rates: {
        partition: false, scale: 100, unit: "语言",
        cells: [{ count: 125, total: 200 }, { count: 30, total: 80 }],
      },
    });
    const { container } = render(<NativeCodeView run={run} artifact={artifact} />);
    await waitFor(() => expect(container.querySelector("svg[data-categorical]")?.getAttribute("viewBox")).toMatch(/^0 0 352 /));
    const values = Array.from(container.querySelectorAll('[data-role="bar-value"]'));
    const counts = Array.from(container.querySelectorAll('[data-role="group-count"]'));
    expect(counts.map(c => c.textContent)).toEqual(["125/200", "30/80"]);
    for (const [i, count] of counts.entries()) {
      expect(count.parentElement).toBe(values[i].parentElement);
      expect(count.getAttribute("x")).toBe(values[i].getAttribute("x"));
      expect(Number(count.getAttribute("y")) - Number(values[i].getAttribute("y"))).toBeGreaterThan(13);
    }
    expect(Number(values[1].getAttribute("y")) - Number(counts[0].getAttribute("y"))).toBeGreaterThan(16);
  } finally {
    width.mockRestore();
    vi.unstubAllGlobals();
  }
});

it("saves direct selections and explicit clearing, without a write when restoring or following another view", async () => {
  vi.mocked(codeApi.view).mockResolvedValue(value);
  const save = vi.fn();
  const view = render(<NativeCodeView run={run} artifact={artifact} onSelectReading={save} activeReader />);
  const mark = await screen.findByRole("button", {name:"A，two: 0.75"});
  expect(save).not.toHaveBeenCalled();
  fireEvent.click(mark);
  expect(save).toHaveBeenLastCalledWith(expect.objectContaining({selection_ids:["original"]}));
  view.rerender(<NativeCodeView run={run} artifact={artifact} activeReader selectionIds={["original"]} onSelectReading={save} />);
  expect(mark.getAttribute("aria-pressed")).toBe("true");
  expect(save).toHaveBeenCalledTimes(1);
  for (const modifier of [{ctrlKey:true}, {metaKey:true}, {shiftKey:true}])
    fireEvent.click(mark.closest("svg")!, modifier);
  expect(save).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", {name:"清除选择"}));
  expect(save).toHaveBeenLastCalledWith(expect.objectContaining({selection_ids:null}));
  await waitFor(() => expect(document.activeElement === mark).toBe(true));
  view.rerender(<NativeCodeView run={run} artifact={artifact} onSelectReading={save} activeReader
    linkedSelection={{visualization_id:"domain",keys:["society:2"]}}/>);
  expect(save).toHaveBeenCalledTimes(2);
});

it("plots actual table rows and selects only explicitly bound source rows", async () => {
  vi.mocked(codeApi.view).mockResolvedValue(value);
  const onObjects = vi.fn();
  render(
    <NativeCodeView run={run} artifact={artifact} onObjects={onObjects} />,
  );
  const mark = await screen.findByRole("button", { name: "A，two: 0.75" });
  const bar = mark.querySelector("rect")!;
  const plot = mark.closest("svg")!;
  expect(plot.getAttribute("height")).toBe(plot.getAttribute("viewBox")!.split(" ")[3]);
  const caption = plot.closest("figure")!.querySelector("figcaption")!;
  expect(caption.textContent).toContain("真实表");
  expect(caption.compareDocumentPosition(plot) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  const dataColor = bar.getAttribute("fill");
  expect(mark.querySelector("[data-row-wash]")?.getAttribute("pointer-events")).toBe("all");
  expect(screen.queryByRole("button", { name: "A，one: 0.25" })).toBeNull();
  fireEvent.click(mark);
  expect(bar.getAttribute("fill")).toBe(dataColor);
  expect(mark.querySelector('[data-selection-outline="true"]')?.getAttribute("fill")).toBe("none");
  expect(onObjects).toHaveBeenCalledWith([
    { visualization_id: "domain", keys: ["society:2"] },
  ]);
  expect(screen.getByText(/A，two\s+0.75/)).toBeTruthy();
  const ask = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, ask, { once: true });
  fireEvent.click(screen.getByRole("button", {name: "就此提问"}));
  expect(ask.mock.calls[0][0].detail).toEqual({
    researchId: "study", intent: "ask", selectionLabel: "A，two　0.75",
    references: [{kind: "code", run_id: "run", artifact_name: artifact.name, selection_ids: ["original"]}],
  });
  expect(document.querySelector("iframe")).toBeNull();
});

it("selects the only bound series directly from a shared category", async () => {
  vi.mocked(codeApi.view).mockResolvedValue(value);
  render(<NativeCodeView run={run} artifact={artifact} />);
  const label = await screen.findByRole("button", {name: "选择 A，two　0.75"});
  fireEvent.click(label);
  expect(screen.queryByRole("group", {name:"选择系列"})).toBeNull();
  const mark = screen.getByRole("button", {name: "A，two: 0.75"});
  expect(mark.getAttribute("aria-pressed")).toBe("true");
  fireEvent.keyDown(label, {key:"Enter", shiftKey:true});
  expect(mark.getAttribute("aria-pressed")).toBe("false");
});

it("keeps the exact series when the shared name or coincident points require a choice", async () => {
  const original = value.selections![0];
  const series: NativeView = {...value, selections: [original, {
    ...original, id: "first", label: "同值另一组", sources: [{...original.sources[0], row_indices: [4]}],
  }]};
  vi.mocked(codeApi.view).mockResolvedValue(series);
  const view = render(<NativeCodeView run={run} artifact={artifact} />);
  const label = await screen.findByRole("button", {name: "A，选择系列"});
  fireEvent.keyDown(label, {key: "Enter"});
  const group = screen.getByRole("group", {name: "选择系列"});
  fireEvent.click(within(group).getByText(/two/));
  expect(document.activeElement).toBe(label);
  expect(screen.getByRole("button", {name: /two: 0.75/}).getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(label);
  fireEvent.keyDown(window, {key:"Escape"});
  expect(screen.queryByRole("group", {name:"选择系列"})).toBeNull();
  view.unmount();
  vi.mocked(codeApi.view).mockResolvedValue({...series, chart:{...series.chart,kind:"scatter"},
    rows:[["2","0.4","one"],["2","0.4","two"]]});
  render(<NativeCodeView run={run} artifact={artifact} />);
  const top = await screen.findByRole("button", {name:/two: 0.4/});
  fireEvent.click(top,{detail:1});
  const overlap = screen.getByRole("group", {name:"选择重合的点"});
  fireEvent.click(within(overlap).getByText(/one/));
  expect(screen.getByRole("button", {name:/one: 0.4/}).getAttribute("aria-pressed")).toBe("true");
  expect(top.getAttribute("aria-pressed")).toBe("false");
});

it("returns to the exact table, member rows and checks while a fresh citation opens the figure", async () => {
  const mark = value.selections![0];
  const group = {run_id:"survey", artifact_name:"people.csv", row_indices:[0,2]};
  vi.mocked(codeApi.view).mockResolvedValue({...value, selections:[{
    ...mark, sources: [...mark.sources, {...group, sample_members:true}],
  }]});
  vi.mocked(codeApi.read).mockImplementation(async (_research, id) => ({
    artifacts: [{name:id === "survey" ? group.artifact_name : "data.csv", url:"/" + id, sha256:id}],
  }) as CodeRun);
  vi.mocked(codeApi.text).mockImplementation(async url => url === "/survey"
    ? "name\nAlpha\nBeta\nGamma" : "id\n0\n1\n2\n3\n4\n5\n6\n7");
  const onReference = vi.fn();
  const snapshots: (string | undefined)[] = [];
  const reader = (places: ReaderPlaces, request = {}, version = artifact.sha256) => (
    <ReaderPlaceProvider value={places}>
      <VisitTableProvider value={() => snapshots.push(places.figureTable?.file)}>
        <NativeCodeView run={run} artifact={{...artifact, sha256:version}} activeReader
          selectionIds={[mark.id]} memberFocus={{...group,role:"records"}} selectionRequest={request}
          onReference={onReference} />
      </VisitTableProvider>
    </ReaderPlaceProvider>
  );
  const places: ReaderPlaces = {};
  let ui = render(reader(places));
  fireEvent.click(await screen.findByRole("button", {name:"查看所选成员（2 条）"}));
  fireEvent.click(await screen.findByRole("checkbox", {name:"选择第 3 条记录"}));
  expect(snapshots).toEqual([undefined]);
  ui.unmount();
  const back: ReaderPlaces = structuredClone(places);
  ui = render(reader(back));
  expect((await screen.findByRole("checkbox", {name:"选择第 3 条记录"}) as HTMLInputElement).checked).toBe(true);
  expect(screen.queryByText("Beta")).toBeNull();
  expect(onReference.mock.lastCall?.[0].member_focus).toMatchObject({...group, row_indices:[2]});
  fireEvent.change(screen.getByLabelText("核对的数表"), {target:{value:"plot"}});
  await screen.findByRole("table", {name:"数表：data.csv"});
  ui.unmount();
  const plot: ReaderPlaces = structuredClone(back);
  ui = render(reader(plot));
  expect((await screen.findByRole("checkbox", {name:"选择第 8 条记录"}) as HTMLInputElement).checked).toBe(true);
  expect(snapshots).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", {name:"返回图表"}));
  expect(snapshots).toEqual([undefined, artifact.name]);
  expect(plot.figureTable).toBeUndefined();
  fireEvent.click(screen.getByRole("button", {name:"查看所选成员（2 条）"}));
  expect((await screen.findByRole("checkbox", {name:"选择第 3 条记录"}) as HTMLInputElement).checked).toBe(false);
  delete plot.figureTable;
  ui.rerender(reader(plot));
  expect(await screen.findByRole("figure")).toBeTruthy();
  expect(screen.queryByRole("table")).toBeNull();
  ui.unmount();
  render(reader(places, {}, "other-version"));
  expect(await screen.findByRole("figure")).toBeTruthy();
  expect(screen.queryByRole("table")).toBeNull();
});

it("shares a plot and its table only in the active reader with the exact pinned artifact", async () => {
  vi.mocked(codeApi.view).mockClear().mockResolvedValue(value);
  vi.mocked(codeApi.read).mockResolvedValue({
    ...run, artifacts: [{ name: "data.csv", url: "/table", media_type: "text/csv" } as CodeArtifact],
  });
  vi.mocked(codeApi.text).mockResolvedValue("language\none\ntwo");
  const showTable = vi.fn();
  const reader = (activeReader: boolean, sha256 = artifact.sha256) => (
    <FigureComparison.Provider value={{
      research: run.research_id, run: run.id, artifact: artifact.name, sha256, showTable,
    }}>
      <NativeCodeView run={run} artifact={artifact} activeReader={activeReader} />
    </FigureComparison.Provider>
  );
  const view = render(reader(true));
  fireEvent.click(await screen.findByRole("button", { name: "查看原始数表" }));
  expect(await screen.findByRole("cell", { name: "one" })).toBeTruthy();
  expect(showTable).toHaveBeenLastCalledWith(true);
  const figure = screen.getByRole("figure");
  view.rerender(reader(false));
  expect(showTable).toHaveBeenLastCalledWith(false);
  expect(figure.hidden).toBe(true);
  view.rerender(reader(true, "other-version"));
  expect(figure.hidden).toBe(true);
  view.rerender(reader(true));
  expect(screen.getByRole("figure")).toBe(figure);
  fireEvent.click(screen.getByRole("button", { name: "收起数表" }));
  expect(screen.queryByRole("table")).toBeNull();
  expect(screen.getByRole("figure")).toBe(figure);
  expect(showTable).toHaveBeenLastCalledWith(false);
  expect(codeApi.view).toHaveBeenCalledTimes(1);
});

it("follows a new mark immediately unless the researcher fixes the previous basis", async () => {
  const marks = ["first", "second"].map((id, i) => ({
    id, label: id, unit: "group",
    sources: [{ artifact_name: "data.csv", row_indices: [value.row_indices[i]] },
      { artifact_name: "people.csv", row_indices: [i], sample_members: true }],
  }));
  vi.mocked(codeApi.view).mockResolvedValue({ ...value, selections: marks });
  vi.mocked(codeApi.read).mockResolvedValue({
    ...run, artifacts: [{ name: "people.csv", url: "/people", media_type: "text/csv" } as CodeArtifact],
  });
  vi.mocked(codeApi.text).mockResolvedValue("language\nAlpha\nBeta");
  const fix = vi.fn(), showTable = vi.fn(), onReference = vi.fn();
  const reader = (fixed: boolean) => (
    <FigureComparison.Provider value={fixed
      ? {research: run.research_id, run: run.id, artifact: artifact.name, sha256: artifact.sha256, ids:["first"], showTable}
      : {automatic:true, sideBySide:true, fix}}>
      <NativeCodeView run={run} artifact={artifact} activeReader onReference={onReference} />
    </FigureComparison.Provider>
  );
  const view = render(reader(false));
  fireEvent.click(await screen.findByRole("button", {name:"A，one: 0.25"}));
  fireEvent.click(screen.getByRole("button",{name:"查看所选成员（1 条）"}));
  await screen.findByText("Alpha");
  fireEvent.click(screen.getByRole("button",{name:"固定依据"}));
  expect(fix).toHaveBeenCalledWith({
    kind: "code", run_id: run.id, artifact_name: artifact.name, selection_ids: ["first"],
    member_focus: { role: "records", run_id: run.id, artifact_name: "people.csv", row_indices: [0] },
  });
  view.rerender(reader(true));
  fireEvent.click(screen.getByRole("button",{name:"A，two: 0.75"}));
  expect(screen.getByText("Alpha")).toBeTruthy();
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({
    selection_ids:["first"],member_focus:expect.objectContaining({row_indices:[0]})}));
  view.rerender(reader(false));
  expect(await screen.findByText("Beta")).toBeTruthy();
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({
    selection_ids:["second"],member_focus:expect.objectContaining({row_indices:[1]})}));
  expect(screen.queryByText("Alpha")).toBeNull();
});

it("keeps the pinned remainder and its reference group apart from another reading of the same mark", async () => {
  const mark = value.selections![0];
  const source = { run_id: run.id, artifact_name: "people.csv" };
  const reference_rows = [0, 1, 2, 3];
  const held = { ...source, role: "remainder" as const, row_indices: [3], reference_rows };
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value, selections: [{ ...mark, sources: [
      ...mark.sources,
      { ...source, sample_members: true, member_role: "numerator", row_indices: [0, 1, 2] },
      { ...source, sample_members: true, member_role: "denominator", row_indices: reference_rows },
    ] }],
  });
  vi.mocked(codeApi.read).mockResolvedValue({
    ...run, artifacts: [{ name: source.artifact_name, url: "/people", media_type: "text/csv" } as CodeArtifact],
  });
  vi.mocked(codeApi.text).mockResolvedValue("language\nA\nB\nC\nD");
  const onReference = vi.fn();
  const live: ReaderPlaces = {}, cursors: ReaderPlaces = {};
  const pin = { research: run.research_id, run: run.id, artifact: artifact.name, sha256: artifact.sha256,
    ids: [mark.id], memberFocus: held, cursors, showTable: vi.fn() };
  render(<ReaderPlaceProvider value={live}><FigureComparison.Provider value={pin}>
    <NativeCodeView run={run} artifact={artifact} activeReader onReference={onReference}
      selectionIds={[mark.id]} memberFocus={{ ...source, role: "numerator", row_indices: [0, 1, 2], reference_rows }} />
  </FigureComparison.Provider></ReaderPlaceProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "整组 4" }));
  fireEvent.click(screen.getByRole("button", { name: "查看名单" }));
  expect(await screen.findByRole("cell", { name: "D" })).toBeTruthy();
  expect(screen.queryByRole("cell", { name: "A" })).toBeNull();
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({ member_focus: held }));
  fireEvent.scroll(screen.getByRole("table").parentElement!, { target: { scrollLeft: 75, scrollTop: 19 } });
  expect(Object.values(cursors)).toContainEqual(expect.objectContaining({left: 75, top: 19}));
  expect(live).toEqual({});
  fireEvent.click(screen.getByRole("button", { name: "收起数表" }));
  expect(screen.getByRole("button", { name: "整组 4" }).getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(screen.getByRole("button", { name: "查看名单" }));
  expect((await screen.findByRole("table")).parentElement!.scrollLeft).toBe(75);
});

it("does not advertise the plotted table as the reference of an unavailable pinned mark", async () => {
  vi.mocked(codeApi.view).mockResolvedValue(value);
  vi.mocked(codeApi.read).mockResolvedValue({
    ...run, artifacts: [{ name: "data.csv", url: "/source", media_type: "text/csv" } as CodeArtifact],
  });
  vi.mocked(codeApi.text).mockResolvedValue("language\nA\nB");
  const onReference = vi.fn();
  const pin = { research: run.research_id, run: run.id, artifact: artifact.name, sha256: artifact.sha256,
    ids: ["other-mark"], showTable: vi.fn() };
  render(<FigureComparison.Provider value={pin}>
    <NativeCodeView run={run} artifact={artifact} activeReader onReference={onReference} />
  </FigureComparison.Provider>);
  fireEvent.click(await screen.findByRole("button", { name: "查看原始数表" }));
  expect(await screen.findByText(/原选择包含未知对象/)).toBeTruthy();
  await screen.findByRole("cell", {name:"A"});
  expect(onReference).toHaveBeenLastCalledWith(null);
});

it("uses the space above figure notes and responds when the notes collapse", async () => {
  const width = vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(800);
  let measure: (() => void) | undefined;
  vi.stubGlobal("ResizeObserver", class {
    callback: () => void;
    constructor(callback: () => void) { this.callback = callback; }
    observe(element: Element) {
      if (element.classList.contains("code-artifact-viewport")) measure = this.callback;
    }
    disconnect() {}
  });
  try {
    vi.mocked(codeApi.view).mockResolvedValue({
      ...value,
      chart: { kind: "line", show_legend: false, source: value.chart.source, x: "gap", y: "share" },
      columns: ["gap", "share"],
      rows: [["0", "1"], ["3", "0.005"]],
    });
    const { container } = render(
      <div className="code-runs-panel">
        <div className="code-artifact-viewport" style={{ overflowY: "auto" }}>
          <NativeCodeView run={run} artifact={artifact} />
        </div>
      </div>,
    );
    const viewport = container.querySelector(".code-artifact-viewport")!;
    const reader = container.querySelector(".code-runs-panel")!;
    Object.defineProperty(reader, "clientHeight", { value: 760 });
    let available = 450;
    Object.defineProperty(viewport, "clientHeight", { get: () => available });
    await waitFor(() => expect(measure).toBeDefined());
    const height = () => Number(container.querySelector(".native-code-chart svg")?.getAttribute("viewBox")?.split(" ")[3]);
    const expanded = height();
    expect(expanded).toBeGreaterThan(0);
    available = 550;
    await act(() => measure!());
    expect(height()).toBe(expanded + 100);
    available = 450;
    await act(() => measure!());
    expect(height()).toBe(expanded);
  } finally {
    width.mockRestore();
    vi.unstubAllGlobals();
  }
});

it("wraps an axis explanation as a unit when the available column fits the parentheses", async () => {
  const width = vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(674);
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  try {
    const unit = "（村镇、完全游动组语言数）";
    const chart = { ...value.chart, x_label: "比较方式" + unit };
    vi.mocked(codeApi.view).mockResolvedValue({ ...value, chart });
    const { container } = render(<NativeCodeView run={run} artifact={artifact} />);
    await waitFor(() => {
      const lines = Array.from(container.querySelectorAll('[data-role="category-axis"] tspan'), el => el.textContent);
      expect(lines.join("")).toBe(chart.x_label);
      expect(lines.at(-1)).toContain(unit);
    });
  } finally {
    width.mockRestore();
    vi.unstubAllGlobals();
  }
});

it("fits both categorical axes and the cited mark in a narrow original without splitting its unit", async () => {
  const width = vi.spyOn(Element.prototype, "clientWidth", "get").mockReturnValue(288);
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  try {
    const chart = { ...value.chart, x_label: "WALS 81A 主导语序", y_label: "后置介词类占本组有记录语言的比例（%）" };
    vi.mocked(codeApi.view).mockResolvedValue({ ...value, chart });
    const { container } = render(<NativeCodeView run={run} artifact={artifact} selectionIds={["original"]} />);
    await waitFor(() => expect(container.querySelector("svg[data-categorical]")?.getAttribute("viewBox")).toMatch(/^0 0 288 /));
    const parts = (axis: string) => Array.from(container.querySelectorAll('[data-role="' + axis + '"] tspan'), el => el.textContent);
    expect(parts("category-axis")).toEqual(["WALS 81A", "主导语序"]);
    expect(parts("x-axis").join("")).toBe(chart.y_label);
    expect(parts("x-axis").at(-1)).toContain("（%）");
    expect(container.querySelector('svg [aria-pressed="true"] [data-selection-outline]')).toBeTruthy();
  } finally {
    width.mockRestore();
    vi.unstubAllGlobals();
  }
});

it("keeps a combining diacritic on its vowel when wrapping a transcription", async () => {
  const label = "a\u0303".repeat(40);
  const chart = { ...value.chart, category_labels: { A: label } };
  vi.mocked(codeApi.view).mockResolvedValue({ ...value, chart });
  render(<NativeCodeView run={run} artifact={artifact} />);
  const figure = await screen.findByRole("group", { name: value.title });
  const lines = Array.from(figure.querySelectorAll('[data-role="category"] tspan'), el => el.textContent);
  expect(lines.length).toBeGreaterThan(1);
  expect(lines.join("")).toBe(label);
  for (const line of lines) expect(line).not.toMatch(/^\p{Mark}/u);
});

it("annotates a single member-bound point with the plotted value and its declared unit", async () => {
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value,
    chart: { kind: "line", show_legend: false, source: value.chart.source, x: "gap", y: "share", y_label: "轮次占比（%）" },
    columns: ["gap", "share"],
    rows: [["0", "1"], ["3", "0.005"]],
    selections: [{
      ...value.selections![0], label: "第十轮",
      sources: [
        {...value.chart.source, row_indices: [7]},
        {run_id: "run", artifact_name: "members.csv", sample_members: true, row_indices: [0, 2]},
      ],
    }],
  });
  const {container} = render(<NativeCodeView run={run} artifact={artifact} />);
  await waitFor(() => expect(container.querySelector("[data-annotation]")?.textContent).toBe("第十轮　0.005%"));
});

it("keeps a zero-width bar mouse-selectable at the baseline without drawing a positive value", async () => {
  vi.mocked(codeApi.view).mockResolvedValue({...value, rows: [value.rows[0], ["A", "0", "two"]]});
  render(<NativeCodeView run={run} artifact={artifact} />);
  const mark = await screen.findByRole("button", {name:"A，two: 0"});
  const hitArea = mark.querySelector('rect[fill="transparent"]')!;
  expect(Number(hitArea.getAttribute("width"))).toBeGreaterThan(0);
  const line = mark.querySelector("line")!;
  expect(line.getAttribute("x1")).toBe(line.getAttribute("x2"));
  fireEvent.click(hitArea);
  expect(mark.getAttribute("aria-pressed")).toBe("true");
});

it("draws a finding outline without changing the expert's original selection", async () => {
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value, selections: [...value.selections!, {
      id: "other", label: "A", unit: "绘图记录",
      sources: [{ run_id: "run", artifact_name: "data.csv", row_indices: [4] }],
    }],
  });
  const props = { run, artifact, selectionIds: ["original"], onReference: vi.fn() };
  const { rerender } = render(<NativeCodeView {...props} emphasizedIds={["other"]} />);
  const other = await screen.findByRole("button", { name: "A，one: 0.25" });
  const original = screen.getByRole("button", { name: "A，two: 0.75" });
  expect(other.getAttribute("data-finding-emphasis")).toBe("true");
  expect(other.getAttribute("aria-pressed")).toBe("false");
  expect(original.getAttribute("aria-pressed")).toBe("true");
  fireEvent.keyDown(original, { key: "Escape" });
  expect(original.getAttribute("aria-pressed")).toBe("true");
  rerender(<NativeCodeView {...props} />);
  expect(other.hasAttribute("data-finding-emphasis")).toBe(false);
  expect(original.getAttribute("aria-pressed")).toBe("true");
  expect(props.onReference).toHaveBeenLastCalledWith(expect.objectContaining({ selection_ids: ["original"] }));
});

it("shows an outer ring on every cited point without selecting any of them", async () => {
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value, chart: { ...value.chart, kind: "scatter", x: "ratio" },
    selections: [...value.selections!, {
      id: "other", label: "A", unit: "绘图记录",
      sources: [{ run_id: "run", artifact_name: "data.csv", row_indices: [4] }],
    }],
  });
  const { container } = render(<NativeCodeView run={run} artifact={artifact}
    emphasizedIds={["other", "original"]} />);
  await waitFor(() => expect(container.querySelectorAll(
    'g[data-finding-emphasis="true"][aria-pressed="false"] > circle[stroke-dasharray]',
  )).toHaveLength(2));
});

it("brushes visible marks and attaches the same durable selection by click or drag", async () => {
  const rows = {
    ...value,
    selections: [
      ...value.selections!,
      {
        id: "row:4",
        label: "第 5 行 · A",
        unit: "绘图记录",
        sources: [{ run_id: "run", artifact_name: "data.csv", row_indices: [4] }],
      },
    ],
  };
  vi.mocked(codeApi.view).mockResolvedValue(rows);
  const attachment = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attachment);
  const onReference = vi.fn();
  render(<NativeCodeView artifact={artifact} run={run} onReference={onReference} />);
  const svg = await screen.findByRole("group", { name: "原比例" });
  const first = screen.getByRole("button", { name: "A，one: 0.25" });
  const second = screen.getByRole("button", { name: "A，two: 0.75" });
  const firstBar = first.querySelector("rect")!;
  const secondBar = second.querySelector("rect")!;
  const x = Number(firstBar.getAttribute("x")) + 2;
  const y1 = Number(firstBar.getAttribute("y"));
  const y2 = Number(secondBar.getAttribute("y"));
  const pointer = (type: string, clientX: number, clientY: number, shiftKey = false) => {
    // JSDOM does not provide PointerEvent yet.
    const event = new MouseEvent(type, { bubbles: true, clientX, clientY, shiftKey });
    Object.defineProperty(event, "pointerId", { value: 1 });
    return fireEvent(svg, event);
  };
  try {
    fireEvent.keyDown(first, { key: "Enter" });
    expect(first.getAttribute("aria-pressed")).toBe("true");
    pointer("pointerdown", x, y2 - 1, true);
    pointer("pointermove", x + 5, y2 + 12, true);
    expect(svg.querySelector(".native-code-brush")).not.toBeNull();
    expect(second.getAttribute("aria-pressed")).toBe("true");
    expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({ selection_ids: ["row:4"] }));
    pointer("pointerup", x + 5, y2 + 12, true);
    expect(second.getAttribute("aria-pressed")).toBe("true");
    expect(svg.querySelector(".native-code-brush")).toBeNull();
    const reference = {
      kind: "code", run_id: "run", artifact_name: artifact.name,
      selection_ids: ["row:4", "original"],
    };
    expect(onReference).toHaveBeenLastCalledWith(reference);
    fireEvent.click(screen.getByRole("button", { name: "就此提问" }));
    expect(attachment.mock.calls[0][0].detail).toEqual({
      researchId: "study", references: [reference], intent: "ask", selectionLabel:"已选 2 个对象",
    });
    const transfer = { setData: vi.fn() };
    fireEvent.mouseDown(firstBar, { button: 0, clientX: x, clientY: y1 + 1 });
    fireEvent.dragStart(svg.parentElement!, { dataTransfer: transfer });
    expect(transfer.setData).toHaveBeenCalledWith(RESEARCH_ELEMENT_MIME, JSON.stringify({
      researchId: "study", references: [reference], selectionLabel:"已选 2 个对象",
    }));
    fireEvent.dragEnd(window);
    fireEvent.click(second, { shiftKey: true });
    expect(first.getAttribute("aria-pressed")).toBe("true");
    expect(second.getAttribute("aria-pressed")).toBe("false");
    fireEvent.keyDown(second, { key: "Escape" });
    expect(first.getAttribute("aria-pressed")).toBe("false");
    expect(second.getAttribute("aria-pressed")).toBe("false");
  } finally {
    window.removeEventListener(RESEARCH_ATTACHMENT_EVENT, attachment);
  }
});

it("only saves declared bindings when revising a chart with automatic rows", async () => {
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value,
    generated_selection_ids: ["row:4"],
    columns: [...value.columns, "selected", "total"],
    rows: value.rows.map((row, i) => [...row, i ? "3" : "1", "4"]),
    chart: {...value.chart, member_links: [{source_rows_column:"indices",member_unit:"语言"}],
      numerator_columns: ["selected"], denominator_columns: ["total"]},
    linked_rows: {original:[{run_id:"run",artifact_name:"other.csv",source_rows_column:"all",row_indices:[0,1]}]},
    selections: [
      {...value.selections![0], sources: [
        {...value.chart.source, row_indices:[7], derived_from:null},
        {artifact_name:"members.csv", row_indices:[0], sample_members:true, derived_from:"indices", member_unit:"语言"},
        {upload:{file_id:"original",sha256:"a".repeat(64),filename:"members.csv"},
          row_indices:[0], sample_members:true, derived_from:"indices", member_unit:"语言"},
      ]},
      {
        id: "row:4", label: "第 5 行 · A", unit: "绘图记录",
        sources: [{ run_id: "run", artifact_name: "data.csv", row_indices: [4] }],
      },
    ],
  });
  vi.mocked(codeApi.saveChart).mockResolvedValue(artifact);
  const onSaved = vi.fn();
  render(<NativeCodeView run={run} artifact={artifact} onSaved={onSaved} />);
  fireEvent.click(await screen.findByRole("button", { name: "编辑图表" }));
  fireEvent.click(screen.getByRole("button", { name: "文字标注" }));
  fireEvent.change(screen.getByRole("textbox", { name: "图形标题" }), { target: { value: "草稿标题" } });
  expect(screen.getByRole("img", { name: "草稿标题" })).toBeTruthy();
  expect(codeApi.saveChart).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "取消" }));
  expect(screen.getByRole("group", { name: value.title })).toBeTruthy();
  expect(screen.queryByRole("img", { name: "草稿标题" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "编辑图表" }));
  fireEvent.click(screen.getByRole("button", { name: "文字标注" }));
  fireEvent.change(screen.getByRole("textbox", { name: "图形标题" }), { target: { value: "保存的标题" } });
  fireEvent.click(screen.getByRole("button", { name: "保存图形" }));
  await waitFor(() => expect(onSaved).toHaveBeenCalledWith(artifact));
  expect(codeApi.saveChart).toHaveBeenCalledWith("study", "run", expect.objectContaining({
    selections: value.selections,
    chart: expect.objectContaining({member_links:[{source_rows_column:"indices",member_unit:"语言"}],
      numerator_columns: ["selected"], denominator_columns: ["total"]}),
    title: "保存的标题",
    replaces: { run_id: "run", artifact_name: artifact.name },
  }));
  expect(vi.mocked(codeApi.saveChart).mock.calls.at(-1)?.[2]).not.toHaveProperty(
    "generated_selection_ids",
  );
  expect(vi.mocked(codeApi.saveChart).mock.calls.at(-1)?.[2]).not.toHaveProperty("linked_rows");
});

it("opens a mark from the research graph with selection actions only", async () => {
  vi.mocked(codeApi.view).mockResolvedValue(value);
  render(<NativeCodeView run={run} artifact={artifact} showSelectionHint selectionIds={["original"]} />);
  await screen.findByRole("button", { name: "清除选择" });
  expect(screen.queryByRole("button", { name: "关闭图形操作提示" })).toBeNull();
  expect(localStorage.getItem("grammosaic.native-chart-selection-hint")).toBeNull();
});

it("keeps a link to the whole table without offering a brush for unbound marks", async () => {
  const other = { ...value.selections![0],
    sources: [{ run_id: "different", artifact_name: "data.csv", row_indices: [4, 7] }] };
  vi.mocked(codeApi.view).mockResolvedValue({ ...value, selections: [other] });
  render(<NativeCodeView run={run} artifact={artifact} showSelectionHint />);
  const plot = await screen.findByRole("group", {name: value.title});
  expect(plot.getAttribute("aria-description")).toBe("图形未关联到具体行，可查看原表。");
  expect(screen.getByText("图形未关联到具体行，可查看原表。")).toBeTruthy();
  expect(screen.getByRole("button", {name:/查看原始数表/})).toBeTruthy();
  expect(plot.getAttribute("tabindex")).toBeNull();
  expect(plot.querySelector('[data-source-row][role="button"]')).toBeNull();
  expect(screen.queryByText(/点选或框选/)).toBeNull();
});

it("preserves the one traceable mark without implying every bar is selectable", async () => {
  vi.mocked(codeApi.view).mockResolvedValue(value);
  render(<NativeCodeView run={run} artifact={artifact} showSelectionHint />);
  const plot = await screen.findByRole("group", {name: value.title});
  expect(plot.getAttribute("aria-description")).toBe("仅关联到原表行的图形可选。");
  expect(screen.queryByRole("button", {name: "A，one: 0.25"})).toBeNull();
  const table = screen.getByRole("button", {name: "查看原始数表"});
  const cite = screen.getByRole("button", {name: "引用整表"});
  fireEvent.click(screen.getByRole("button", {name: "A，two: 0.75"}));
  expect(screen.getByRole("button", {name: "清除选择"})).toBeTruthy();
  expect(screen.getByRole("button", {name: "就此提问"})).toBeTruthy();
  expect(screen.getByRole("button", {name: "查看原始数表"})).toBe(table);
  expect(screen.getByRole("button", {name: "引用整表"})).toBe(cite);
});

it("shows the native selection tip once when the figure becomes active", async () => {
  const both = { ...value.selections![0],
    sources: [{ run_id: "run", artifact_name: "data.csv", row_indices: [4, 7] }] };
  vi.mocked(codeApi.view).mockResolvedValue({ ...value, selections: [both] });
  const view = render(<NativeCodeView run={run} artifact={artifact} showSelectionHint={false} />);
  await screen.findByRole("group", { name: value.title });
  expect(screen.queryByText("点选或框选图中对象，直接就此提问。")).toBeNull();
  view.rerender(<NativeCodeView run={run} artifact={artifact} showSelectionHint />);
  await screen.findByText("点选或框选图中对象，直接就此提问。");
  fireEvent.click(screen.getByRole("button", { name: "关闭图形操作提示" }));
  view.unmount();
  render(<NativeCodeView run={run} artifact={artifact} showSelectionHint />);
  await screen.findByRole("group", { name: value.title });
  expect(screen.queryByText("点选或框选图中对象，直接就此提问。")).toBeNull();
});

it("brushes scatter points by their centers", async () => {
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value,
    chart: { ...value.chart, kind: "scatter", x: "ratio" },
  });
  render(<NativeCodeView run={run} artifact={artifact} />);
  const svg = await screen.findByRole("group", { name: "原比例" });
  const mark = screen.getByRole("button", { name: "0.75，two: 0.75" });
  const circle = mark.querySelector("circle")!;
  const cx = Number(circle.getAttribute("cx"));
  const cy = Number(circle.getAttribute("cy"));
  const pointer = (type: string, x: number, y: number) => {
    const event = new MouseEvent(type, { bubbles: true, clientX: x, clientY: y });
    return fireEvent(svg, event);
  };
  pointer("pointerdown", cx - 1, cy);
  pointer("pointermove", cx - 6, cy + 2);
  expect(mark.getAttribute("aria-pressed")).toBe("false");
  pointer("pointermove", cx + 1, cy + 5);
  expect(mark.getAttribute("aria-pressed")).toBe("true");
  pointer("pointerup", cx + 1, cy + 5);
  expect(mark.getAttribute("aria-pressed")).toBe("true");
});
it("keeps the material category color through group ordering, filtering and relabeling", async () => {
  const colorNamespace = "catalog:variable";
  const groupCode = "原编码";
  const chart = {
    ...value.chart,
    color_namespace: colorNamespace,
    group_keys: { two: groupCode },
  };
  vi.mocked(codeApi.view).mockResolvedValue({ ...value, chart });
  const { rerender } = render(<NativeCodeView run={run} artifact={artifact} />);
  const color = categoryColor(groupCode, colorNamespace);
  const checkMark = async (group = "two") => {
    const mark = await screen.findByRole("button", { name: `A，${group}: 0.75` });
    expect(mark.querySelector("rect")?.getAttribute("fill")).toBe(color);
  };
  await checkMark();

  vi.mocked(codeApi.view).mockResolvedValue({
    ...value,
    chart: {
      ...chart,
      group_order: ["two", "one"],
      group_labels: { two: "Renamed" },
    },
    rows: [value.rows[1], value.rows[0]],
    row_indices: [7, 4],
  });
  rerender(
    <NativeCodeView
      run={run}
      artifact={{ ...artifact, sha256: "reordered" }}
    />,
  );
  const renamed = await screen.findByText("Renamed");
  expect(
    renamed.closest("g")?.querySelector("rect")?.getAttribute("fill"),
  ).toBe(color);
  await checkMark("Renamed");

  vi.mocked(codeApi.view).mockResolvedValue({
    ...value,
    chart: {
      ...chart,
      group_order: ["two"],
      group_labels: { two: "Filtered" },
    },
    rows: [value.rows[1]],
    row_indices: [7],
  });
  rerender(
    <NativeCodeView run={run} artifact={{ ...artifact, sha256: "filtered" }} />,
  );
  await screen.findByText("Filtered");
  await checkMark("Filtered");
});
it("restores original selection and follows only explicit domain members", async () => {
  vi.mocked(codeApi.view).mockResolvedValue(value);
  const { rerender } = render(
    <NativeCodeView
      run={run}
      artifact={artifact}
      selectionIds={["original"]}
    />,
  );
  const mark = await screen.findByRole("button", { name: "A，two: 0.75" });
  expect(mark.getAttribute("aria-pressed")).toBe("true");
  rerender(
    <NativeCodeView
      run={run}
      artifact={artifact}
      linkedSelection={{ visualization_id: "other", keys: ["society:2"] }}
    />,
  );
  await waitFor(() => expect(mark.getAttribute("aria-pressed")).toBe("false"));
  rerender(
    <NativeCodeView
      run={run}
      artifact={artifact}
      linkedSelection={{ visualization_id: "domain", keys: ["society:2"] }}
    />,
  );
  await waitFor(() => expect(mark.getAttribute("data-overlap")).toBe("true"));
  expect(mark.getAttribute("aria-pressed")).toBe("false");
  expect(screen.queryByRole("button",{name:"就此提问"})).toBeNull();
});
it.each(["point_interval", "scatter", "line"] as const)(
  "renders %s as native marks",
  async (kind) => {
    vi.mocked(codeApi.view).mockResolvedValue({
      ...value,
      chart: { ...value.chart, kind, x: "ratio" },
    });
    render(<NativeCodeView run={run} artifact={artifact} />);
    const chart = await screen.findByRole("group", { name: "原比例" });
    expect(chart.querySelectorAll("[data-chart-plot] circle").length).toBe(2);
    const mark = screen.getByRole("button", { name: "0.75，two: 0.75" });
    const point = mark.querySelector("circle")!;
    const dataColor = point.getAttribute("fill");
    const radius = point.getAttribute("r");
    fireEvent.click(mark);
    expect(mark.querySelectorAll("circle").length).toBe(2);
    expect(point.getAttribute("fill")).toBe(dataColor);
    expect(point.getAttribute("r")).toBe(radius);
  },
);
it("reveals a cited mark and the return from its table without scrolling on local selection or stealing input focus", async () => {
  vi.mocked(codeApi.view).mockResolvedValue(value);
  vi.mocked(codeApi.read).mockResolvedValue({
    artifacts: [{ name: "data.csv", url: "/table" }],
  } as CodeRun);
  vi.mocked(codeApi.text).mockResolvedValue("id\n0\n1\n2\n3\n4\n5\n6\n7");
  const page = (request?: object) => <div data-testid="outer">
    <textarea aria-label="未发送的问题"/>
    <div className="pinned-content" style={{overflowY:"auto"}}>
      <NativeCodeView run={run} artifact={artifact} selectionIds={request ? ["original"] : undefined}
        selectionRequest={request}/>
    </div>
  </div>;
  const ui = render(page());
  const mark = await screen.findByRole("button", {name:"A，two: 0.75"});
  const frame = mark.closest<HTMLElement>(".pinned-content")!;
  Object.defineProperties(frame, {scrollHeight:{value:2200}, clientHeight:{value:600}});
  vi.spyOn(frame, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 800, 600));
  vi.spyOn(mark, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 1000, 600, 40));
  fireEvent.click(mark);
  await new Promise(requestAnimationFrame);
  expect(frame.scrollTop).toBe(0);
  const input = screen.getByRole("textbox");
  input.focus();
  ui.rerender(page({kind:"code"}));
  await waitFor(() => expect(frame.scrollTop).toBeGreaterThan(0));
  expect(document.activeElement).toBe(input);
  frame.scrollTop = 0;
  fireEvent.click(screen.getByRole("button", {name:"查看原始数表"}));
  await screen.findByRole("table");
  expect(document.activeElement).toBe(input);
  fireEvent.click(screen.getByRole("button", {name:"返回图表"}));
  await waitFor(() => expect(frame.scrollTop).toBeGreaterThan(0));
  expect(document.activeElement).toBe(input);
  expect(screen.getByTestId("outer").scrollTop).toBe(0);
});

it("keeps one interactive legend visible on long categorical plots without moving its export", async () => {
  vi.mocked(codeApi.view).mockResolvedValue(value);
  const view = render(
    <div className="code-artifact-viewport">
      <NativeCodeView run={run} artifact={artifact} />
    </div>,
  );
  const legend = await screen.findByRole("group", { name: "图例" });
  const plot = legend.closest("svg")!;
  const canvas = plot.parentElement!;
  const frame = plot.closest(".code-artifact-viewport")!;
  const controls = view.container.querySelector(".native-code-source")!;
  const height = Number(plot.getAttribute("height"));
  const rect = (top: number, h: number) => new DOMRect(0, top, 800, h);
  vi.spyOn(controls, "getBoundingClientRect").mockReturnValue(rect(50, 50));
  vi.spyOn(frame, "getBoundingClientRect").mockReturnValue(rect(50, 600));
  const position = vi.spyOn(plot, "getBoundingClientRect").mockReturnValue(rect(-20, height));
  fireEvent.scroll(frame);
  expect(canvas.style.getPropertyValue("--key-offset")).toBe("120px");
  expect(plot.outerHTML).not.toContain("--key-offset");
  expect(within(legend).getByRole("group", { name: "two" })).toBeTruthy();
  position.mockReturnValue(rect(125, height));
  fireEvent.scroll(frame);
  expect(canvas.hasAttribute("data-pinned-key")).toBe(false);
  position.mockReturnValue(rect(-20, height));
  vi.mocked(frame.getBoundingClientRect).mockReturnValue(rect(50, 95));
  fireEvent.scroll(frame);
  expect(canvas.hasAttribute("data-pinned-key")).toBe(false);
});

it("previews legend groups without clearing selected marks or changing their colors", async () => {
  vi.mocked(codeApi.view).mockResolvedValue(value);
  const reference = vi.fn();
  render(<NativeCodeView run={run} artifact={artifact} onReference={reference} />);
  const chart = await screen.findByRole("group", { name: "原比例" });
  const legend = within(screen.getByRole("group", { name: "图例" }));
  const group = legend.getByRole("group", { name: "two" });
  const other = chart.querySelector('[data-source-row="4"]')!;
  const color = other.querySelector("rect")!.getAttribute("fill");
  const selected = screen.getByRole("button", { name: "A，two: 0.75" });
  fireEvent.click(within(selected).getByText("0.75"));
  expect(selected.getAttribute("aria-pressed")).toBe("true");
  const count = reference.mock.calls.length;
  fireEvent.pointerEnter(legend.getByRole("group", { name: "one" }));
  expect(selected.hasAttribute("data-legend-muted")).toBe(false);
  fireEvent.pointerEnter(group);
  expect(other.getAttribute("data-legend-muted")).toBe("true");
  expect(other.querySelector("rect")!.getAttribute("fill")).toBe(color);
  fireEvent.pointerLeave(group);
  expect(other.hasAttribute("data-legend-muted")).toBe(false);
  fireEvent.focus(group);
  fireEvent.click(group);
  expect(other.hasAttribute("data-legend-muted")).toBe(true);
  expect(selected.getAttribute("aria-pressed")).toBe("true");
  fireEvent.blur(group);
  expect(other.hasAttribute("data-legend-muted")).toBe(false);
  expect(reference).toHaveBeenCalledTimes(count);
});

it("carries the plotted series color and row IDs to geography and returns to the legend", async () => {
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value, columns: [...value.columns, "glottocode"],
    rows: value.rows.map((row, i) => [...row, "lang" + i]),
  });
  const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
    new Response(JSON.stringify({ records: 1, unidentified_records: 0, points: [],
      topology: { languages: [], language_count: 1 }, source_rows_by_language: {} })),
  );
  try {
    render(<NativeCodeView run={run} artifact={artifact} />);
    const group = await screen.findByRole("button", {name: "查看two的地理与谱系分布"});
    const color = group.querySelector("rect")!.getAttribute("fill");
    fireEvent.keyDown(group, {key: "Enter"});
    const picker = await screen.findByRole("group", {name: "分布范围"});
    const option = within(picker).getByRole("button", { name: "two 1" });
    expect(option.getAttribute("aria-pressed")).toBe("true");
    const style = document.createElement("i").style;
    style.background = color!;
    expect(option.querySelector("i")!.style.background).toBe(style.background);
    expect(JSON.parse(String(fetch.mock.calls[0][1]?.body))).toEqual([7]);
    fireEvent.click(screen.getByRole("button", {name: "← 返回图表"}));
    await waitFor(() => expect(document.activeElement === group).toBe(true));
  } finally {
    fetch.mockRestore();
  }
});

it("shows declared groups in order even when a group has no rows", async () => {
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value,
    chart: { ...value.chart, kind: "line", x: "ratio", group_order: ["empty"] },
  });
  render(<NativeCodeView run={run} artifact={artifact} />);
  const empty = await screen.findByText("empty");
  const legend = screen.getByRole("group", { name: "图例" });
  expect([...legend.children].map((item) => item.textContent)).toEqual([
    "empty",
    "one",
    "two",
  ]);
  expect(empty.closest("g")!.querySelector("path")).toBeTruthy();
});
it("prioritizes original discussion selection over an earlier domain interaction on reopen", async () => {
  vi.mocked(codeApi.view).mockResolvedValue(value);
  render(
    <NativeCodeView
      run={run}
      artifact={artifact}
      selectionIds={["original"]}
      linkedSelection={{ visualization_id: "domain", keys: [] }}
    />,
  );
  expect(
    (await screen.findByRole("button", { name: "A，two: 0.75" })).getAttribute(
      "aria-pressed",
    ),
  ).toBe("true");
});
it.each([false, true])("attaches the bar's own denominator once (plotted counts %s)", async (withCounts) => {
  const mark = value.selections![0];
  const member = {run_id:"upstream",artifact_name:"members.csv",sample_members:true};
  const base = [1, 3, 5, 7];
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value,
    ...(withCounts && {group_rates: {
      partition: false, scale: 1 as const, unit: "语言",
      cells: [{count: 2, total: 8}, {count: 3, total: 4}],
    }}),
    selections: [{...mark, sources: [
      ...mark.sources,
      {...member,member_role:"numerator",row_indices:[1,3,5]},
      {...member,member_role:"denominator",row_indices:base},
    ]}],
  });
  render(<NativeCodeView run={run} artifact={artifact} activeReader />);
  fireEvent.click(await screen.findByRole("button", {name:withCounts ? "A，two: 0.75（3/4）" : "A，two: 0.75"}));
  const ask = () => {
    const listener = vi.fn();
    window.addEventListener(RESEARCH_ATTACHMENT_EVENT, listener, {once:true});
    fireEvent.click(screen.getByRole("button", {name:"就此提问"}));
    return listener.mock.calls[0][0].detail;
  };
  expect(ask()).toMatchObject({
    references:[{selection_ids:[mark.id],member_focus:{
      role:"numerator",run_id:"upstream",artifact_name:"members.csv",row_indices:[1,3,5],reference_rows:base,
    }}], selectionLabel:withCounts ? "A，two　0.75（3/4），已选分子" : "A，two　0.75，这一档 3 行，参照 4 行",
  });
  fireEvent.click(screen.getByRole("button", {name:"组内其余 1"}));
  const rest = ask();
  expect(rest.references[0].member_focus).toMatchObject({role:"remainder",row_indices:[7],reference_rows:base});
  expect(rest.selectionLabel).toContain(withCounts ? "组内其余 1 条记录" : "组内其余 1 行，参照 4 行");
  fireEvent.click(screen.getByRole("button", {name:"整组 4"}));
  fireEvent.click(screen.getByRole("button", {name:/^A，two: 0.75/}));
  const entire = ask().references[0].member_focus;
  expect(entire).toMatchObject({role:"denominator", row_indices:base});
  expect(entire).not.toHaveProperty("reference_rows");
});

it.each([false, true])("keeps the original rows and per-group weights when switching from a union to one bar (empty %s)", async empty => {
  const source = {run_id:"other", artifact_name:"members.csv"};
  const marks = [
    {id:"one", plot:4, base:[3,7], hits:empty ? [] : [7], weight:empty ? 0 : 0.5, total:2},
    {id:"two", plot:7, base:[1,9,21], hits:[1,9], weight:3, total:4},
  ];
  const weighted: NativeView = {
    ...value,
    rows: marks.map(m => ["A", String(m.weight/m.total), m.id]),
    chart:{ ...value.chart, contributions:{
      ...source, key:"language", label:"name", group:"group", scenario:"scenario", weight:"weight",
      target:"yes", category:"category", groups:{one:"第一类", two:"第二类"}, scale:"fraction",
    }},
    selections:marks.map(m => ({id:m.id, label:m.id, unit:"语言", sources:[
      {...value.chart.source, row_indices:[m.plot]},
      {...source, sample_members:true, member_role:"denominator", row_indices:m.base},
      ...(m.hits.length ? [{...source, sample_members:true, member_role:"numerator" as const, row_indices:m.hits}] : []),
    ]})),
    contribution_readings:marks.map(m => ({plot_row:m.plot, distinct:m.base.length, groups:[{
      group:m.id, row_indices:m.base, positive:m.hits.length, positive_weight:m.weight,
      weight_sum:m.total, rate:m.weight/m.total,
    }]})),
  };
  vi.mocked(codeApi.view).mockResolvedValue(weighted);
  const onReference = vi.fn();
  const rendered = render(<NativeCodeView run={run} artifact={artifact} activeReader selectionIds={["two","one"]}
    onReference={onReference}/>);
  const picker = await screen.findByRole("combobox", {name:"查看成员"}) as HTMLSelectElement;
  const ask = () => {
    const listener = vi.fn();
    window.addEventListener(RESEARCH_ATTACHMENT_EVENT, listener, {once:true});
    fireEvent.click(screen.getByRole("button", {name:"就此提问"}));
    return listener.mock.calls[0][0].detail;
  };
  const both = ask();
  expect(both.references[0]).toMatchObject({selection_ids:["two","one"],member_focus:{
    ...source,role:"numerator",row_indices:empty ? [1,9] : [1,7,9],reference_rows:[1,3,7,9,21],
  }});
  expect(both.selectionLabel).toContain(`所选档位 ${empty ? 2 : 3} 行，参照 5 行`);
  expect(screen.getByText(/同一种语言可能重复/)).toBeTruthy();
  expect(screen.getByText("3 / 4")).toBeTruthy();
  const first = empty ? "0 / 2" : "0.5 / 2";
  expect(screen.getByText(first)).toBeTruthy();
  const change = (index: number) => fireEvent.change(picker,{target:{value:picker.options[index].value}});
  change(2);
  const single = ask();
  expect(single.references[0]).toMatchObject({selection_ids:["one"],member_focus:{
    ...source,role:"numerator",row_indices:marks[0].hits,reference_rows:marks[0].base,
  }});
  expect(screen.queryByText("3 / 4")).toBeNull();
  expect(screen.getByText(first)).toBeTruthy();
  expect(onReference.mock.lastCall?.[0]).toEqual(single.references[0]);
  change(0);
  expect(ask().references[0]).toEqual(both.references[0]);
  change(1);
  fireEvent.click(screen.getByRole("button",{name:"组内其余 1"}));
  const rest = ask().references[0];
  expect(rest).toMatchObject({selection_ids:["two"],member_focus:{
    ...source,role:"remainder",row_indices:[21],reference_rows:[1,9,21],
  }});
  rendered.unmount();
  render(<NativeCodeView run={run} artifact={artifact} activeReader selectionIds={rest.selection_ids}
    memberFocus={rest.member_focus} onReference={onReference}/>);
  expect((await screen.findByRole("button",{name:"组内其余 1"})).getAttribute("aria-pressed")).toBe("true");
  expect(ask().references[0]).toEqual(rest);
});

it.each([
  ["numerator", [1, 3, 5], "这一档 3"],
  ["remainder", [7], "组内其余 1"],
  ["denominator", [1, 3, 5, 7], "整组 4"],
] as const)("reopens a cited %s only after its member table loads", async (role, rows, label) => {
  const original = value.selections![0];
  const source = { run_id: "upstream", artifact_name: "members.csv" };
  const memberFocus = { ...source, role, row_indices: [...rows] };
  const onReference = vi.fn();
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value,
    selections: [{ ...original, sources: [
      ...original.sources,
      { ...source, sample_members: true, member_role: "numerator", row_indices: [1, 3, 5] },
      { ...source, sample_members: true, member_role: "denominator", row_indices: [1, 3, 5, 7] },
    ] }],
  });
  render(<NativeCodeView run={run} artifact={artifact} activeReader
    selectionIds={[original.id]} memberFocus={memberFocus} onReference={onReference} />);
  expect(screen.getByText("正在读取原生图形…")).toBeTruthy();
  expect(onReference).toHaveBeenLastCalledWith(null);
  expect((await screen.findByRole("button", { name: label })).getAttribute("aria-pressed")).toBe("true");
  expect(onReference).toHaveBeenLastCalledWith(
    expect.objectContaining({ selection_ids: [original.id], member_focus: memberFocus }),
    { label: "A，two　0.75，" + label + " 条记录" },
  );
});

it("preserves the numerator of a 100% group and opens its exact evidence, never a different population", async () => {
  const source = { run_id: "upstream", artifact_name: "members.csv" };
  const mark = value.selections![0];
  const memberFocus = { ...source, role: "numerator" as const, row_indices: [1, 3], reference_rows: [1, 3] };
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value,
    selections: [{ ...mark, sources: [
      ...mark.sources,
      { ...source, sample_members: true, member_role: "numerator", row_indices: [1, 3] },
      { ...source, sample_members: true, member_role: "denominator", row_indices: [1, 3] },
    ] }],
  });
  const onReference = vi.fn();
  const props = { run, artifact, activeReader: true, selectionIds: [mark.id], onReference };
  const ui = render(<NativeCodeView {...props} memberFocus={memberFocus} />);
  expect((await screen.findByRole("button", { name: "这一档 2" })).getAttribute("aria-pressed")).toBe("true");
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({ member_focus: memberFocus }), expect.anything());
  const request = vi.spyOn(client, "request").mockImplementation(() => new Promise(() => {}));
  const { showModal, close } = HTMLDialogElement.prototype;
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  try {
    fireEvent.click(screen.getByRole("button", { name: "依据与引用" }));
    await waitFor(() => expect(request).toHaveBeenCalled());
    expect(JSON.parse(request.mock.calls[0][1]!.body as string)).toEqual({
      kind: "code", id: run.id, artifact_name: artifact.name, selection_ids: [mark.id], member_focus: memberFocus,
    });
    ui.rerender(<NativeCodeView {...props} memberFocus={{ ...memberFocus, reference_rows: [1, 3, 9] }} />);
    expect(await screen.findByText(/无法核对这处引用/)).toBeTruthy();
  } finally {
    Object.assign(HTMLDialogElement.prototype, { showModal, close });
    request.mockRestore();
  }
  expect(onReference).toHaveBeenLastCalledWith(null);
  expect(screen.queryByRole("button", { name: "整组 2" })).toBeNull();
});

it("passes every explicit saved-view membership and clears each together", async () => {
  const members = [
    { visualization_id: "one", keys: ["same"] },
    { visualization_id: "two", keys: ["same"] },
  ];
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value,
    selections: [{ ...value.selections![0], members }],
  });
  const onObjects = vi.fn();
  render(
    <NativeCodeView run={run} artifact={artifact} onObjects={onObjects} />,
  );
  fireEvent.click(await screen.findByRole("button", { name: "A，two: 0.75" }));
  expect(onObjects).toHaveBeenLastCalledWith(members);
  fireEvent.click(screen.getByRole("button", { name: "清除选择" }));
  expect(onObjects).toHaveBeenLastCalledWith([
    { visualization_id: "one", keys: [] },
    { visualization_id: "two", keys: [] },
  ]);
});
it("reapplies a repeated explicit original reference while background renders preserve local selection", async () => {
  vi.mocked(codeApi.view).mockResolvedValue(value);
  const request = { kind: "code" };
  const props = {
    run,
    artifact,
    selectionIds: ["original"],
    selectionRequest: request,
  };
  const { rerender } = render(<NativeCodeView {...props} />);
  const mark = await screen.findByRole("button", { name: "A，two: 0.75" });
  fireEvent.click(screen.getByRole("button", { name: "清除选择" }));
  rerender(<NativeCodeView {...props} />);
  expect(mark.getAttribute("aria-pressed")).toBe("false");
  rerender(<NativeCodeView {...props} selectionRequest={undefined} />);
  expect(mark.getAttribute("aria-pressed")).toBe("false");
  rerender(<NativeCodeView {...props} selectionRequest={{ ...request }} />);
  await waitFor(() => expect(mark.getAttribute("aria-pressed")).toBe("true"));
});

it("keeps the local selection when the persisted reading returns null for an omitted selection", async () => {
  vi.mocked(codeApi.view).mockResolvedValue(value);
  const {rerender} = render(<NativeCodeView run={run} artifact={artifact} selectionRequest={{kind:"code"}}/>);
  const mark = await screen.findByRole("button", {name: "A，two: 0.75"});
  fireEvent.click(mark);
  rerender(<NativeCodeView run={run} artifact={artifact} selectionIds={null}/>);
  expect(mark.getAttribute("aria-pressed")).toBe("true");
  rerender(<NativeCodeView run={run} artifact={artifact} selectionIds={undefined}/>);
  expect(mark.getAttribute("aria-pressed")).toBe("true");
});

it("highlights the aggregate without returning additional members to a domain selection", async () => {
  const members = [
    { visualization_id: "domain", keys: ["society:2", "society:3"] },
  ];
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value,
    selections: [{ ...value.selections![0], members }],
  });
  const onObjects = vi.fn();
  render(
    <NativeCodeView
      run={run}
      artifact={artifact}
      onObjects={onObjects}
      linkedSelection={{ visualization_id: "domain", keys: ["society:2"] }}
    />,
  );
  const mark = await screen.findByRole("button", { name: "A，two: 0.75" });
  await waitFor(() => expect(mark.getAttribute("data-overlap")).toBe("true"));
  expect(mark.getAttribute("aria-pressed")).toBe("false");
  expect(screen.queryByRole("button",{name:"就此提问"})).toBeNull();
  expect(onObjects).not.toHaveBeenCalled();
  fireEvent.click(mark);
  expect(onObjects).toHaveBeenLastCalledWith(members);
});

it.each(["bar", "point_interval"] as const)(
  "keeps full %s labels and original row selections in separate lanes",
  async (kind) => {
    const labels = Array.from(
      { length: 14 },
      (_, i) => `用于跨材料比较的较长完整社会继嗣类别名称和操作定义${i}`,
    );
    const target = labels[7];
    const source = { run_id: "original-run", artifact_name: "data.csv" };
    vi.mocked(codeApi.view).mockResolvedValue({
      ...value,
      chart: {
        ...value.chart,
        kind,
        source,
        x_label: "社会类别",
        y_label: "Difference (percentage points)",
        lower: "lower",
        upper: "upper",
        category_order: [target],
        group_order: ["two", "one"],
      },
      columns: [...value.columns, "lower", "upper"],
      rows: [
        ...labels.map((label) => [label, "0.25", "one", "0.2", "0.3"]),
        [target, "0.26", "two", "0.22", "0.31"],
        [target, "", "one", "-1000", "1000"],
      ],
      row_indices: [...labels.map((_, i) => 100 + i * 2), 42, 7],
      selections: [
        {
          ...value.selections![0],
          sources: [{ ...source, row_indices: [42] }],
        },
        {
          ...value.selections![0],
          id: "other-table",
          sources: [{ ...source, run_id: run.id, row_indices: [42] }],
        },
      ],
    });
    const onReference = vi.fn();
    render(
      <NativeCodeView
        run={run}
        artifact={artifact}
        onReference={onReference}
      />,
    );
    const chart = await screen.findByRole("group", { name: "原比例" });
    const categories = [...chart.querySelectorAll('[data-role="category"]')];
    const categoryOrder = [
      target,
      ...labels.filter((label) => label !== target),
    ];
    expect(
      categories.map((el) => el.querySelector("title")?.textContent),
    ).toEqual(categoryOrder);
    for (const [i, category] of categories.entries()) {
      const lines = category.querySelectorAll("tspan");
      expect(lines.length).toBeGreaterThan(1);
      expect([...lines].map((line) => line.textContent).join("")).toBe(
        categoryOrder[i],
      );
      if (i + 1 < categories.length) {
        expect(
          Number(category.getAttribute("y")) + 16 * (lines.length - 1),
        ).toBeLessThan(Number(categories[i + 1].getAttribute("y")));
      }
    }
    expect(
      chart.querySelector('[data-role="category-axis"]')?.textContent,
    ).toBe("社会类别");
    expect(chart.querySelector('[data-role="x-axis"]')?.textContent).toBe(
      "Difference (percentage points)",
    );
    const firstLabelY = Number(categories[0].getAttribute("y"));
    expect(
      Number(chart.querySelector('[data-role="x-axis"]')?.getAttribute("y")),
    ).toBeLessThan(firstLabelY);
    expect(
      Number(chart.querySelector('[data-role="x-tick"]')?.getAttribute("y")),
    ).toBeLessThan(firstLabelY);
    expect(
      screen
        .getByRole("group", { name: "图例" })
        .querySelector("g")?.getAttribute("transform"),
    ).toBe("translate(24,22)");
    const marks = [...chart.querySelectorAll("[data-source-row]")];
    expect(marks).toHaveLength(15);
    expect(
      marks.slice(0, 2).map((mark) => mark.getAttribute("data-source-row")),
    ).toEqual(["42", "114"]);
    const lanes = marks.map((mark) =>
      Number(
        mark
          .querySelector(kind === "bar" ? "rect" : "circle")
          ?.getAttribute(kind === "bar" ? "y" : "cy"),
      ),
    );
    expect(new Set(lanes).size).toBe(marks.length);
    expect(lanes[1] - lanes[0]).toBeGreaterThanOrEqual(24);
    expect(chart.querySelector('[data-role="zero-reference"]') !== null).toBe(
      kind === "bar",
    );
    const ticks = [...chart.querySelectorAll('[data-role="x-tick"]')].map(
      (el) => Number(el.textContent),
    );
    if (kind === "bar") expect(ticks).toEqual([0, 0.05, 0.1, 0.15, 0.2, 0.25]);
    fireEvent.keyDown(
      screen.getByRole("button", { name: `${target}，two: 0.26` }),
      { key: "Enter" },
    );
    expect(onReference).toHaveBeenLastCalledWith(
      expect.objectContaining({ selection_ids: ["original"] }),
    );
  },
);

it.each(["scatter", "line"] as const)(
  "uses the observed %s range and displays its span when rounded ticks coincide",
  async (kind) => {
    vi.mocked(codeApi.view).mockResolvedValue({
      ...value,
      chart: {
        ...value.chart,
        kind,
        x: "x",
        y: "y",
        group: null,
        x_label: "Elevation (m)",
        y_label: "Temperature (°C)",
      },
      columns: ["x", "y"],
      rows: [
        ["1000.000001", "20.0000001"],
        ["", "99999"],
        ["1000.000004", "20.0000004"],
      ],
      row_indices: [4, 9, 7],
    });
    render(<NativeCodeView run={run} artifact={artifact} />);
    const chart = await screen.findByRole("group", { name: "原比例" });
    const [first, second] = [...chart.querySelectorAll("[data-source-row]")];
    expect(
      [first, second].map((mark) => mark.getAttribute("data-source-row")),
    ).toEqual(["4", "7"]);
    const a = first.querySelector("circle")!;
    const b = second.querySelector("circle")!;
    expect(
      Number(b.getAttribute("cx")) - Number(a.getAttribute("cx")),
    ).toBeGreaterThan(400);
    expect(
      Number(a.getAttribute("cy")) - Number(b.getAttribute("cy")),
    ).toBeGreaterThan(220);
    for (const [axis, label, span] of [
      ["x", "1000", "3.3e-6"],
      ["y", "20", "3.3e-7"],
    ] as const) {
      const ticks = [
        ...chart.querySelectorAll(`[data-role="${axis}-tick"]`),
      ].map((el) => el.textContent);
      expect(ticks).toEqual([label]);
      expect(
        chart.querySelector(`[data-role="${axis}-axis"]`)?.textContent,
      ).toContain(`坐标轴跨度 ${span}`);
    }
    expect(screen.getByText("Elevation (m)")).toBeTruthy();
    expect(screen.getByText("Temperature (°C)")).toBeTruthy();
  },
);

it("keeps line segments separate across missing X and known X with missing Y", async () => {
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value,
    chart: { ...value.chart, kind: "line", x: "x", y: "y" },
    columns: ["x", "y", "group"],
    rows: [
      ["2", "3", "one"],
      ["4", "5", "one"],
      ["3", "", "one"],
      ["1", "2", "one"],
      ["5", "6", "one"],
      ["", "7", "one"],
      ["7", "8", "one"],
      ["6", "7", "one"],
      ["2", "5", "two"],
      ["6", "5", "two"],
    ],
    row_indices: [42, 9, 7, 15, 8, 22, 32, 5, 25, 21],
  });
  render(<NativeCodeView run={run} artifact={artifact} />);
  const chart = await screen.findByRole("group", { name: "原比例" });
  const pointAt = (sourceRow: number) => {
    const point = chart.querySelector(
      `[data-source-row="${sourceRow}"] circle`,
    )!;
    return `${point.getAttribute("cx")},${point.getAttribute("cy")}`;
  };
  expect(
    [...chart.querySelectorAll("polyline")].map((line) =>
      line.getAttribute("points"),
    ),
  ).toEqual(
    [
      [15, 42],
      [9, 8],
      [5, 32],
      [25, 21],
    ].map((pair) => pair.map(pointAt).join(" ")),
  );
  expect(
    chart.querySelector('[data-source-row="7"], [data-source-row="22"]'),
  ).toBeNull();
});

it("publishes the visible artifact and exact selection for ordinary discussion", async () => {
  vi.mocked(codeApi.view).mockResolvedValue(value);
  const onReference = vi.fn();
  render(
    <NativeCodeView run={run} artifact={artifact} onReference={onReference} />,
  );
  const mark = await screen.findByRole("button", { name: "A，two: 0.75" });
  await waitFor(() =>
    expect(onReference).toHaveBeenLastCalledWith({
      kind: "code",
      run_id: "run",
      artifact_name: artifact.name,
      selection_ids: null,
    }),
  );
  fireEvent.click(mark);
  expect(onReference).toHaveBeenLastCalledWith({
    kind: "code",
    run_id: "run",
    artifact_name: artifact.name,
    selection_ids: ["original"],
  });
  fireEvent.click(screen.getByRole("button", { name: "清除选择" }));
  expect(onReference).toHaveBeenLastCalledWith({
    kind: "code",
    run_id: "run",
    artifact_name: artifact.name,
    selection_ids: null,
  });
});

it.each([true, false])(
  "exports the displayed plot and legend preference (%s) in a standalone SVG",
  async (showLegend) => {
    const description = "原始条件与例外见相应地区。".repeat(8) + "¹ 仅计有记录的语言。";
    vi.mocked(codeApi.view).mockResolvedValue({
      ...value, description,
      chart: {
        ...value.chart,
        show_legend: showLegend,
        group_labels: {
          one: "First research group with a long descriptive name",
        },
      },
    });
    let exported: Blob | undefined;
    const OriginalURL = URL;
    vi.stubGlobal(
      "URL",
      class extends OriginalURL {
        static createObjectURL(blob: Blob) {
          exported = blob;
          return "blob:figure";
        }
        static revokeObjectURL() {}
      },
    );
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});
    try {
      render(<NativeCodeView run={run} artifact={artifact} />);
      await screen.findByRole("group", { name: "原比例" });
      if (showLegend) fireEvent.focus(screen.getByRole("group", { name: "two" }));
      fireEvent.click(screen.getByRole("button", { name: "下载静态 SVG" }));
      expect(exported).toBeTruthy();
      const text = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result));
        reader.onerror = reject;
        reader.readAsText(exported!);
      });
      const svg = new DOMParser().parseFromString(text, "image/svg+xml");
      expect(svg.querySelector("parsererror")).toBeNull();
      expect(svg.documentElement.getAttribute("width")).toBe("800");
      const notes = [...svg.querySelectorAll("svg > text")];
      expect(notes.length).toBeGreaterThan(1);
      expect(notes.map(note => note.textContent).join("").replace(/\s/g, ""))
        .toContain(description.replace(/\s/g, ""));
      const height = Number(svg.documentElement.getAttribute("viewBox")!.split(" ")[3]);
      expect(Number(notes.at(-1)?.getAttribute("y"))).toBeLessThan(height);
      expect(svg.querySelector("[data-legend-muted]")).toBeNull();
      expect(svg.querySelector("[data-row-wash]")).toBeNull();
      expect([...svg.querySelectorAll('[data-role="bar-value"]')].map(n => n.textContent))
        .toEqual(["0.25", "0.75"]);
      expect(Number(svg.querySelector('[data-role="bar-value"]')?.getAttribute("font-size"))).toBeGreaterThanOrEqual(15);
      const legend = svg.querySelector('[aria-label="图例"]');
      expect(!!legend).toBe(showLegend);
      if (legend) {
        expect(legend.textContent).toContain("First research group");
        expect(legend.querySelectorAll("rect")).toHaveLength(2);
      }
      expect(svg.querySelectorAll("[data-chart-plot] rect")).toHaveLength(2);
    } finally {
      click.mockRestore();
      vi.unstubAllGlobals();
    }
  },
);

it("wraps crowded categories without losing the original keys or brushing in later strips", async () => {
  const names = Array.from({ length: 35 }, (_, i) => "分类组" + String(i).padStart(2, "0"));
  const rows = [...names].reverse().map((key, i) => [key, "2", "id-" + i, "1", "3"]);
  const data: NativeView = {
    ...value,
    chart: {
      kind: "scatter", source: value.chart.source, x: "code", y: "value", lower: "lo", upper: "hi",
      x_scale: "category", category_order: names, point_key: "id", x_jitter: 0.2, show_legend: false,
    },
    columns: ["code", "value", "id", "lo", "hi"], rows,
    row_indices: rows.map((_, i) => i + 7), x_offsets: rows.map(() => 0.1),
    derived_selections: true,
    selections: rows.map(([, , id], i) => ({
      id, label: "语言" + i + "（2 条）", unit: "语言",
      sources: [{ ...value.chart.source, row_indices: [i + 7] }],
    })),
  };
  vi.mocked(codeApi.view).mockResolvedValue(data);
  const onReference = vi.fn();
  render(<NativeCodeView run={run} artifact={artifact} onReference={onReference}/>);
  const svg = await screen.findByRole("group", { name: data.title });
  const panels = [...svg.querySelectorAll('[data-role="category-panel"]')];
  expect(panels.length).toBeGreaterThan(1);
  const ticks = [...svg.querySelectorAll('[data-role="x-tick"]')];
  expect(ticks.map(t => t.textContent)).toEqual(names);
  const marks = [...svg.querySelectorAll("[data-source-row]")];
  expect(marks).toHaveLength(names.length);
  const cy = (node: Element) => Number(node.querySelector("circle")!.getAttribute("cy"));
  const last = svg.querySelector('[data-object-key="id-0"]')!;
  expect(last.getAttribute("data-source-row")).toBe("7");
  const step = Number(panels.at(-1)!.getAttribute("transform")!.split(" ")[1].replace(")", ""));
  expect(cy(last) - cy(marks.at(-1)!)).toBeCloseTo(step);
  const x = Number(last.querySelector("circle")!.getAttribute("cx"));
  expect(x).toBeGreaterThan(Number(ticks.at(-1)!.getAttribute("x")));
  vi.spyOn(svg, "getBoundingClientRect").mockReturnValue(
    new DOMRect(0, 0, ...svg.getAttribute("viewBox")!.split(" ").slice(2).map(Number)),
  );
  for (const type of ["pointerdown", "pointermove", "pointerup"]) {
    const offset = type === "pointerdown" ? -10 : 10;
    const event = new MouseEvent(type, {bubbles:true, clientX:x+offset, clientY:cy(last)+offset});
    Object.defineProperty(event, "pointerId", { value: 1 });
    fireEvent(svg, event);
  }
  await waitFor(() => expect(onReference).toHaveBeenLastCalledWith({
    kind: "code", run_id: run.id, artifact_name: artifact.name, selection_ids: ["id-0"],
  }));
  expect(screen.getByText("语言0（2 条），分类组34")).toBeTruthy();
});

it("uses original category order, stable intra-category offsets and exact point keys", async () => {
  const scatter: NativeView = {
    ...value,
    chart: {
      kind: "scatter", source: value.chart.source, x: "code", y: "value",
      x_scale: "category", category_order: ["49A-9", "49A-6"],
      category_labels: {"49A-9": "仅边缘格标记", "49A-6": "6–7 格"},
      point_key: "wals_key", x_jitter: 0.2,
      show_legend: false,
    },
    columns: ["code", "value", "wals_key"],
    rows: [["49A-6","1","wals:a"], ["49A-6","2","wals:b"], ["49A-9","3","wals:c"]],
    row_indices: [4, 7, 9],
    x_offsets: [-0.15, 0.12, 0],
    derived_selections: true,
    selections: ["wals:a", "wals:b", "wals:c"].map((id, index) => ({
      id, label: id, unit: "原记录",
      sources: [{...value.chart.source, row_indices: [[4, 7, 9][index]]}],
    })),
  };
  vi.mocked(codeApi.view).mockResolvedValue(scatter);
  const onReference = vi.fn();
  render(<NativeCodeView run={run} artifact={artifact} onReference={onReference}/>);
  const first = await screen.findByRole("button", {name: "wals:a，6–7 格: 1"});
  const second = screen.getByRole("button", {name: "wals:b，6–7 格: 2"});
  const other = screen.getByRole("button", {name: "wals:c，仅边缘格标记: 3"});
  const x = (point: HTMLElement) => Number(point.querySelector("circle")?.getAttribute("cx"));
  expect(x(other)).toBeLessThan(x(first));
  expect(x(first)).toBeLessThan(x(second));
  expect(first.getAttribute("data-source-row")).toBe("4");
  expect(first.getAttribute("data-object-key")).toBe("wals:a");
  expect([...document.querySelectorAll('[data-role="x-tick"]')].map((label) => label.textContent))
    .toEqual(["仅边缘格标记", "6–7 格"]);
  fireEvent.click(second);
  await waitFor(() => expect(onReference).toHaveBeenLastCalledWith({
    kind: "code", run_id: run.id, artifact_name: artifact.name, selection_ids: ["wals:b"],
  }));
});

it("opens an aggregate's saved population and carries only the requested subset to discussion", async () => {
  const original = value.selections![0];
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value, selections: [{ ...original, sources: [...original.sources,
      { run_id: "upstream", artifact_name: "members.csv", sample_members: true, glottocode_column: "member_code", member_group: "同侧", row_indices: [3] },
      { run_id: "upstream", artifact_name: "members.csv", sample_members: true, glottocode_column: "member_code", member_group: "异侧", row_indices: [1, 5] },
    ] }],
  });
  const fetch = vi.spyOn(globalThis, "fetch").mockImplementation(async (_url, init) => {
    const records = JSON.parse(String(init?.body)).length;
    return new Response(JSON.stringify({ records, unidentified_records: 0, points: [],
      topology: { languages: [], language_count: records }, source_rows_by_language: {} }));
  });
  const onReference = vi.fn();
  try {
    render(<NativeCodeView run={run} artifact={artifact} onReference={onReference} />);
    fireEvent.click(await screen.findByRole("button", {name: "A，two: 0.75"}));
    fireEvent.click(screen.getByRole("button", {name: "探索选区分布"}));
    await screen.findByText(/^3 条原表记录中，.*条可定位/);
    const scope = within(screen.getByRole("group", {name: "分布范围"}));
    const subset = scope.getByRole("button", {name: "异侧 2"});
    expect(scope.getByRole("button", {name: "全部 3"}).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(subset);
    expect(subset.getAttribute("aria-pressed")).toBe("true");
    await screen.findByText(/^2 条原表记录中，.*条可定位/);
    expect(fetch.mock.lastCall?.[0]).toContain("/upstream/distribution/members.csv?glottocode_column=member_code");
    expect(JSON.parse(String(fetch.mock.lastCall?.[1]?.body))).toEqual([1, 5]);
    await waitFor(() => expect(onReference).toHaveBeenLastCalledWith({
      kind:"code",run_id:"run",artifact_name:"figure.view.json",selection_ids:["original"],
      member_focus:{role:"records", run_id:"upstream", artifact_name:"members.csv", row_indices:[1,5]},
    }));
    fireEvent.click(screen.getByRole("button", {name:"← 返回图表"}));
    expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({selection_ids:["original"]}));
  } finally { fetch.mockRestore(); }
});

it("accounts for both absent identifiers and multiple rows sharing an identifier without changing the source selection", async () => {
  const original = value.selections![0];
  const rows = [0, 1, 2, 3, 4, 5];
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value, selections: [{...original, sources: [...original.sources,
      {run_id: "upstream", artifact_name: "members.csv", sample_members: true, glottocode_column: "glottocode", row_indices: rows},
    ]}],
  });
  const fetch = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({
    records: 6, unidentified_records: 1, points: [], topology: {languages: [], language_count: 3},
    source_rows_by_language: {lang1234: [0, 1], lang2345: [3, 5], lang3456: [2]},
  })));
  const onReference = vi.fn();
  try {
    render(<NativeCodeView run={run} artifact={artifact} onReference={onReference}/>);
    fireEvent.click(await screen.findByRole("button", {name: "A，two: 0.75"}));
    fireEvent.click(screen.getByRole("button", {name: "探索选区分布"}));
    await screen.findByText(/^6 条原表记录中，.*条可定位/);
    await waitFor(() => expect(onReference).toHaveBeenLastCalledWith({
      kind:"code",run_id:"run",artifact_name:"figure.view.json",selection_ids:["original"],
      member_focus:{role:"records",run_id: "upstream", artifact_name: "members.csv", row_indices: rows},
    }));
  } finally { fetch.mockRestore(); }
});

it("opens each selected bar's own member rows for reading, discussion and geography", async () => {
  const marks = [
    {id: "language", title: "按语言", table: "languages.csv", runId: "earlier", row: 4,
      unit: "语言", members: [0, 2]},
    {id: "pair", title: "按配对", table: "pairs.csv", runId: "recent", row: 7,
      unit: "语言—社会配对", members: [0, 1]},
  ];
  const selections = marks.map(mark => ({
    id: mark.id, label: mark.title, unit: "汇总柱",
    sources: [
      {...value.chart.source, row_indices: [mark.row]},
      {run_id: mark.runId, artifact_name: mark.table, row_indices: mark.members,
        glottocode_column: "glottocode", member_unit: mark.unit, sample_members: true},
    ],
  }));
  vi.mocked(codeApi.view).mockResolvedValue({...value, selections});
  vi.mocked(codeApi.read).mockImplementation(async (_study, runId) => {
    const mark = marks.find(mark => mark.runId === runId)!;
    return {artifacts: [{name: mark.table, url: "/api/" + mark.table}]} as CodeRun;
  });
  vi.mocked(codeApi.text).mockImplementation(async url => url.endsWith("pairs.csv")
    ? "glottocode,society\nlang1234,village A\nlang1234,village B" // Two records, one language.
    : "glottocode,language\nlang1234,first\nlang2345,omitted\nlang3456,third");
  const geography = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({
    records: 2, unidentified_records: 0, points: [], topology: {languages: [], language_count: 1},
  })));
  const attach = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attach);
  try {
    render(<NativeCodeView run={run} artifact={artifact} />);
    fireEvent.click(await screen.findByRole("button", {name: "A，one: 0.25"}));
    fireEvent.click(screen.getByRole("button", {name: "A，two: 0.75"}), {shiftKey: true});
    const picker = screen.getByRole("combobox", {name: "查看成员"});
    const options = [...(picker as HTMLSelectElement).options];
    expect(options.map(o => o.textContent)).toEqual([
      "按语言（languages.csv，2 条记录，单位：语言）",
      "按配对（pairs.csv，2 条记录，单位：语言—社会配对）",
    ]);
    fireEvent.click(screen.getByRole("button", {name: "查看所选成员（2 条）"}));
    expect(await screen.findByRole("cell", {name: "third"})).toBeTruthy();
    expect(screen.queryByRole("cell", {name: "omitted"})).toBeNull();
    fireEvent.click(screen.getByRole("checkbox", {name: "选择第 3 条记录"}));
    const explore = screen.getByRole("button", {name: "探索所选分布"});
    geography.mockResolvedValueOnce(new Response(JSON.stringify({
      records: 1, unidentified_records: 0, points: [], topology: {languages: [], language_count: 1},
    })));
    fireEvent.click(explore);
    await screen.findByText("1 条原表记录（语言）中，涉及 1 种语言");
    expect(screen.getByRole("region", { name: "样本分布" }).closest(".native-code-view")).toBeNull();
    expect(screen.queryByRole("region", { name: "原始数表" })).toBeNull();
    expect(JSON.parse(String(geography.mock.lastCall?.[1]?.body))).toEqual([2]);
    fireEvent.click(screen.getByRole("button", { name: "← 返回数表" }));
    await waitFor(() => expect(document.activeElement).toBe(explore));
    expect((screen.getByRole("checkbox", {name: "选择第 3 条记录"}) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(screen.getByRole("button", {name: "就此提问"}));
    fireEvent.click(screen.getByRole("checkbox", {name: "选择第 1 条记录"}));
    expect(attach.mock.lastCall?.[0].detail).toEqual({
      researchId: "study", intent: "ask", selectionLabel: "languages.csv 第 3 行",
      references: [{kind: "code", run_id:"run",artifact_name:"figure.view.json",selection_ids:["language","pair"],
        member_focus:{role:"records", run_id: "earlier", artifact_name: "languages.csv", row_indices: [2]}}],
    });
    fireEvent.change(picker, {target: {value: options[1].value}});
    expect(await screen.findByRole("cell", {name: "village B"})).toBeTruthy();
    expect(screen.queryByRole("cell", {name: "third"})).toBeNull();
    fireEvent.click(screen.getByRole("button", {name: "引用全部 2 条"}));
    expect(attach.mock.lastCall?.[0].detail.references).toEqual([{
      kind:"code",run_id:"run",artifact_name:"figure.view.json",selection_ids:["language","pair"],
      member_focus:{role:"records", run_id: "recent", artifact_name: "pairs.csv", row_indices: [0, 1]},
    }]);
    expect(screen.getAllByRole("button", {name: /^探索/})).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", {name: "探索成员分布"}));
    expect(await screen.findByText("2 条原表记录（语言—社会配对）中，涉及 1 种语言")).toBeTruthy();
    expect(geography.mock.lastCall?.[0]).toContain("/recent/distribution/pairs.csv");
    expect(JSON.parse(String(geography.mock.lastCall?.[1]?.body))).toEqual([0, 1]);
  } finally {
    geography.mockRestore();
    window.removeEventListener(RESEARCH_ATTACHMENT_EVENT, attach);
  }
});

it("reads saved members with no mapped language column and offers only the available operations", async () => {
  const original = value.selections![0];
  vi.mocked(codeApi.view).mockResolvedValue({...value, selections: [{
    ...original, sources: [...original.sources, {
      artifact_name: "societies.csv", row_indices: [1], sample_members: true, member_unit: "社会",
    }],
  }]});
  vi.mocked(codeApi.read).mockResolvedValue({artifacts: [{name: "societies.csv", url: "/api/societies.csv"}]} as CodeRun);
  vi.mocked(codeApi.text).mockResolvedValue("society,period\nA,1700\nB,1800");
  render(<NativeCodeView run={run} artifact={artifact} />);
  fireEvent.click(await screen.findByRole("button", {name: "A，two: 0.75"}));
  expect(screen.queryByRole("button", {name: /探索.*分布/})).toBeNull();
  fireEvent.click(screen.getByRole("button", {name: "查看所选成员（1 条）"}));
  expect(await screen.findByRole("cell", {name: "B"})).toBeTruthy();
  expect(screen.queryByRole("cell", {name: "A"})).toBeNull();
  expect(screen.queryByRole("button", {name: /探索.*分布/})).toBeNull();
});

it("compares exact original rows between charts without selecting highlighted marks, and cites either direction", async () => {
  const rows = (n: number, offset = 0) => Array.from({length:n}, (_,i)=>i+offset);
  const mark = value.selections![0];
  const members = {run_id:"origin", artifact_name:"observations.csv", sample_members:true, member_unit:"条目", language_key_column:"name"};
  const family = {...artifact, name:"family.view.json", sha256:"second"};
  const view = (first: boolean): NativeView => ({
    ...value,
    chart: {...value.chart, group:null, category_labels:{B:first ? "都在名词后" : "汉藏语系（93）"}},
    rows: [value.rows[0], ["B", first ? "510" : "29.5", "two"]],
    selections: [{...mark, sources: [...mark.sources, ...(first ?
      [{...members, row_indices:rows(510)}] :
      [{...members, member_role:"numerator" as const, row_indices:rows(80,452)},
       {...members, member_role:"denominator" as const, row_indices:rows(93,452)},
       {...members, member_role:"excluded" as const, member_group:"缺少编码", row_indices:[13,20]}])]}],
  });
  vi.mocked(codeApi.view).mockResolvedValueOnce(view(true)).mockResolvedValueOnce(view(false));
  vi.mocked(codeApi.read).mockClear().mockResolvedValue({
    ...run, artifacts: [{name:members.artifact_name, url:"/sample", media_type:"text/csv"} as CodeArtifact],
  });
  vi.mocked(codeApi.text).mockResolvedValue(["name",...rows(545).map(i=>"row-"+i)].join("\n"));
  const onReference = vi.fn();
  const keep = vi.fn();
  const charts = (first: boolean, reopen = false) => <MemberLists.Provider value={{keep,browse:vi.fn()}}><ChartOverlapProvider>
    <NativeCodeView key={first ? "a" : reopen ? "restored" : "b"} artifact={first ? artifact : family} run={run}
      selectionIds={first || reopen ? [mark.id] : undefined}
      memberFocus={first ? {run_id:members.run_id, artifact_name:members.artifact_name,
        role:"records", row_indices:rows(510)} : reopen ? keep.mock.lastCall?.[0].source.member_focus : undefined}
      activeReader onReference={onReference}/>
  </ChartOverlapProvider></MemberLists.Provider>;
  const ui = render(charts(true));
  await screen.findByRole("button",{name:"跨图核对 510 条"});
  expect(screen.queryByRole("button",{name:/所选记录 510|全部成员 510|提问所选/})).toBeNull();
  fireEvent.click(screen.getByRole("button",{name:"保存名单"}));
  expect(keep.mock.lastCall?.[0]).toMatchObject({count:510,source:{member_focus:{role:"records",row_indices:rows(510)}}});
  fireEvent.click(screen.getByRole("button",{name:"跨图核对 510 条"}));
  ui.rerender(charts(false));
  const bar = await screen.findByRole("button",{name:"汉藏语系（93）: 29.5"});
  expect(bar.getAttribute("data-overlap")).toBe("true");
  expect(bar.getAttribute("aria-pressed")).toBe("false");
  expect(onReference.mock.lastCall?.[0].selection_ids).toBeNull();
  fireEvent.click(bar);
  expect(screen.getByRole("button",{name:"引用 58/80"})).toBeTruthy();
  expect(screen.getByText("以「汉藏语系（93）」这一档为分母")).toBeTruthy();
  expect(screen.getByRole("button",{name:"绘图原表第 8 行"})).toBeTruthy();
  fireEvent.click(screen.getByRole("button",{name:"未纳入 · 缺少编码 2"}));
  expect(onReference.mock.lastCall?.[0].member_focus).toMatchObject({role:"excluded",row_indices:[13,20]});
  expect(screen.queryByText("引用 2/510")).toBeNull();
  fireEvent.click(screen.getByRole("button",{name:"整组 93"}));
  expect(screen.getByText("以「汉藏语系（93）」整组为分母")).toBeTruthy();
  expect(screen.getByText("原图 29.5，原行 80/93")).toBeTruthy();
  expect(screen.getByText("以「都在名词后」为分母")).toBeTruthy();
  fireEvent.click(screen.getByRole("button",{name:"保存名单"}));
  expect(keep.mock.lastCall?.[0]).toMatchObject({
    count:58,
    source:{artifact_name:family.name,member_focus:{role:"records",row_indices:rows(58,452),reference_rows:rows(93,452)}},
    alongside:{artifact_name:artifact.name,member_focus:{role:"records",row_indices:rows(510)}},
  });
  for (const [n, base, other] of [[93,family,artifact],[510,artifact,family]] as const) {
    const listener = vi.fn();
    window.addEventListener(RESEARCH_ATTACHMENT_EVENT,listener,{once:true});
    fireEvent.click(screen.getByRole("button",{name:"引用 58/"+n}));
    expect(listener.mock.calls[0][0].detail.selectionLabel).toBe(n===93
      ? "「汉藏语系（93）」整组中有 58/93 同属「都在名词后」"
      : "「都在名词后」中有 58/510 同属「汉藏语系（93）」整组");
    expect(listener.mock.calls[0][0].detail.references).toMatchObject([
      {artifact_name:base.name, member_focus:{role:"records",row_indices:rows(58,452),
        reference_rows:n===93 ? rows(93,452) : rows(510)}},
      {artifact_name:other.name},
    ]);
  }
  expect(codeApi.read).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button",{name:"查看共同记录 58 条"}));
  expect(await screen.findByRole("cell",{name:"row-452"})).toBeTruthy();
  expect(screen.queryByRole("cell",{name:"row-451"})).toBeNull();
  expect(onReference.mock.lastCall?.[0].member_focus.reference_rows).toHaveLength(93);
  vi.mocked(codeApi.view).mockResolvedValueOnce(view(false));
  ui.rerender(charts(false, true));
  expect(await screen.findByRole("button",{name:"引用 58/93"})).toBeTruthy();
  expect(screen.queryByRole("button",{name:"引用 58/58"})).toBeNull();
  const restoredCitation = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, restoredCitation, {once:true});
  fireEvent.click(screen.getByRole("button",{name:"引用 58/510"}));
  expect(restoredCitation.mock.calls[0][0].detail.references).toMatchObject([
    {member_focus:{row_indices:rows(58,452),reference_rows:rows(510)}},
    {member_focus:{row_indices:rows(93,452)}},
  ]);
});

it("keeps repeated row numbers in different frozen runs apart even when both name the same Glottocode column", async () => {
  const mark = value.selections![0];
  const charts = (origin: string): NativeView => ({
    ...value, selections:[{...mark,sources:[...mark.sources,{
      run_id:origin, artifact_name:"observations.csv", glottocode_column:"language",
      sample_members:true, member_unit:"语言", row_indices:[1,2],
    }]}],
  });
  vi.mocked(codeApi.view).mockResolvedValueOnce(charts("one")).mockResolvedValueOnce(charts("two"));
  render(<ChartOverlapProvider>
    <NativeCodeView artifact={artifact} run={run}/>
    <NativeCodeView artifact={{...artifact,name:"other.view.json"}} run={run}/>
  </ChartOverlapProvider>);
  const bars = await screen.findAllByRole("button",{name:"A，two: 0.75"});
  fireEvent.click(bars[0]);
  fireEvent.click(screen.getByRole("button",{name:"跨图核对 2 条"}));
  expect(bars[1].hasAttribute("data-overlap")).toBe(false);
  fireEvent.click(bars[1]);
  expect(screen.getByText(/无法按原行核对/)).toBeTruthy();
  expect(screen.queryByRole("button",{name:"引用 2/2"})).toBeNull();
});

it("shows the actual excluded population when it comes from a separate table", async () => {
  const mark = value.selections![0];
  const member = {sample_members: true, member_unit: "语言"};
  const omitted = {...member, artifact_name: "members.csv", member_role: "excluded" as const};
  const onReference = vi.fn();
  vi.mocked(codeApi.view).mockResolvedValue({...value, selections: [{...mark, sources: [
    ...mark.sources,
    {...member, artifact_name: "weights.csv", row_indices: [0, 1, 2]},
    {...omitted, member_group: "编码不确定", row_indices: [4, 5]},
    {...omitted, member_group: "缺少参照", row_indices: [5, 8]},
    {...member, artifact_name: "mixed.csv", row_indices: [0, 2]},
    {...omitted, artifact_name: "mixed.csv", row_indices: [1]},
  ]}]});
  render(<NativeCodeView artifact={artifact} run={run} selectionIds={[mark.id]}
    onReference={onReference} activeReader />);
  const picker = await screen.findByRole<HTMLSelectElement>("combobox", {name: "查看成员"});
  const options = [...picker.options];
  expect(options.map(o => o.textContent)).toEqual([
    "计入 3 条（语言，weights.csv）",
    "未纳入 3 条（语言，members.csv）",
    "计入 2 条，未纳入 1 条（语言，mixed.csv）",
  ]);
  fireEvent.change(picker, {target: {value: options[1].value}});
  await waitFor(() => expect(onReference.mock.lastCall?.[0].member_focus).toMatchObject({
    role: "excluded", artifact_name: "members.csv", row_indices: [4, 5, 8],
  }));
});

it("restores an excluded subset without folding it into the denominator or assigning the whole exclusion list", async () => {
  const mark = value.selections![0];
  const source = {run_id:"origin", artifact_name:"observations.csv"};
  const member = {...source, sample_members:true};
  const memberFocus = {...source, role:"excluded" as const, row_indices:[11]};
  const onReference = vi.fn();
  vi.mocked(codeApi.view).mockResolvedValue({...value,selections:[{...mark,sources:[
    ...mark.sources,
    {...member,member_role:"denominator",row_indices:[0,1,3]},
    {...member,member_role:"excluded",row_indices:[9,11],member_group:"缺测"},
  ]}]});
  render(<NativeCodeView artifact={artifact} run={run} selectionIds={[mark.id]}
    memberFocus={memberFocus} onReference={onReference}/>);
  await screen.findByRole("combobox",{name:"未纳入原因"});
  expect(onReference.mock.lastCall?.[0].member_focus).toEqual(memberFocus);
  fireEvent.click(screen.getByRole("button",{name:"未纳入 · 缺测 2"}));
  expect(onReference.mock.lastCall?.[0].member_focus).toEqual({...memberFocus,row_indices:[9,11]});
  fireEvent.click(screen.getByRole("button",{name:"整组 3"}));
  expect(onReference.mock.lastCall?.[0].member_focus).toEqual({...source,role:"denominator",row_indices:[0,1,3]});
});

it("opens the 510 linked input rows of the selected word-order bar without inferring a member list", async () => {
  const link = {run_id:"inputs",artifact_name:"observations.csv",source_rows_column:"positions"};
  const indices = Array.from({length:510}, (_, i) => i+1);
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value, chart:{...value.chart,group:null}, columns:["category","ratio"],
    rows:[["均前","251"],["均后","510"]], row_indices:[0,1],
    selections:["均前","均后"].map((id, i) => ({
      id, label:id, unit:"类别", sources:[{artifact_name:"data.csv",row_indices:[i]}],
    })),
    linked_rows: {均后:[{...link,row_indices:indices}], 均前:[]},
  });
  vi.mocked(codeApi.read).mockImplementation(async (_, id) => ({
    ...run, id, artifacts:[{name:id === "inputs" ? "observations.csv" : "data.csv",url:"/"+id} as CodeArtifact],
  }));
  vi.mocked(codeApi.text).mockImplementation(async url => url === "/inputs"
    ? ["glottocode,language_name","abcd1234,Outside",...indices.map(i => "test1234,Inside"+i)].join("\n")
    : "category,ratio\n均前,251\n均后,510");
  const onReference = vi.fn();
  const chart = (ids:string[]) => <NativeCodeView run={run} artifact={artifact} onReference={onReference} selectionIds={ids}/>;
  const {rerender} = render(chart([]));
  fireEvent.click(await screen.findByRole("button", {name:/均后.*510/}));
  expect(screen.getByText(/计算原行（510 条）/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name:"查看原始数表"}));
  const option = screen.getByRole("option", {name:/计算原行.*observations.csv（510 条）/}) as HTMLOptionElement;
  expect(option.title).toBe("positions");
  expect(option.textContent).not.toContain("positions");
  fireEvent.change(screen.getByLabelText("核对的数表"), {target:{value:option.value}});
  await screen.findByText("Inside1");
  expect(screen.queryByText("Outside")).toBeNull();
  expect(screen.queryByRole("button",{name:/探索.*分布/})).toBeNull();
  expect(screen.queryByRole("option",{name:/成员名单/})).toBeNull();
  expect(onReference.mock.lastCall?.[0]).toEqual({kind:"code",run_id:"inputs",artifact_name:"observations.csv",row_indices:indices});
  rerender(chart(["均前"]));
  await waitFor(() => expect(screen.queryByText("Inside1")).toBeNull());
  expect(screen.queryByRole("option",{name:/计算原行/})).toBeNull();
  expect(onReference.mock.lastCall?.[0]?.artifact_name).not.toBe("observations.csv");
});

it("selects a verified empty numerator with its denominator instead of selecting the whole group", async () => {
  const table = {run_id:"run",artifact_name:"people.csv",member_unit:"语言",language_key_column:"key"};
  const mark = value.selections![0];
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value, rows:[["A","0.25","one"],["A","0","two"]],
    selections:[{...mark,sources:[...mark.sources,
      {...table,sample_members:true,member_role:"denominator",row_indices:[3,5],derived_from:"eligible"},
    ]}],
    empty_members:{original:[{records:0,...table,source_rows_column:"positive",member_role:"numerator"}]},
  });
  const onReference = vi.fn();
  const read = vi.mocked(codeApi.read).mockClear();
  render(<NativeCodeView run={run} artifact={artifact} onReference={onReference} selectionIds={["original"]}/>);
  const zero = await screen.findByRole("button",{name:"这一档 0"});
  expect(zero.getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByRole("button",{name:"整组 2"}).getAttribute("aria-pressed")).toBe("false");
  expect(onReference.mock.lastCall?.[0].member_focus).toMatchObject({
    role:"numerator",artifact_name:"people.csv",row_indices:[],reference_rows:[3,5],
  });
  expect(screen.queryByRole("button",{name:/引用整表|探索选区分布/})).toBeNull();
  fireEvent.click(screen.getByRole("button",{name:"查看名单"}));
  expect(screen.getByText("该范围有 0 条成员记录。")).toBeTruthy();
  expect(read).not.toHaveBeenCalled();
});

it("shows an empty group without requesting or referencing the full table", async () => {
  vi.mocked(codeApi.view).mockResolvedValue({
    ...value, empty_members:{original:[{records:0,run_id:"run",artifact_name:"members.csv",
      source_rows_column:"ids",member_unit:"语言"}]},
  });
  const read = vi.mocked(codeApi.read).mockClear();
  const onReference = vi.fn();
  render(<NativeCodeView run={run} artifact={artifact} onReference={onReference} selectionIds={["original"]}/>);
  const open = await screen.findByRole("button",{name:"查看所选成员（0 条）"});
  expect(onReference.mock.lastCall?.[0]).toEqual({kind:"code", run_id:"run", artifact_name:artifact.name, selection_ids:["original"]});
  expect(screen.queryByRole("button",{name:"引用整表"})).toBeNull();
  fireEvent.click(open);
  expect(screen.getByText("该范围有 0 条成员记录。")).toBeTruthy();
  expect(onReference.mock.lastCall?.[0]).toBeNull();
  expect(read).not.toHaveBeenCalled();
});

it.each(["numerator","remainder"] as const)("does not restore %s from the known operand of a mixed selection", async role => {
  const source = {run_id:"run",artifact_name:"people.csv",sample_members:true};
  const selections = ["known","unknown"].map((id,i) => ({
    id,label:id,unit:"组",sources:[
      {...value.chart.source,row_indices:[value.row_indices[i]]},
      {...source,row_indices:[1,2],member_role:"denominator" as const},
      ...(i ? [] : [{...source,row_indices:[1],member_role:"numerator" as const}]),
    ],
  }));
  vi.mocked(codeApi.view).mockResolvedValue({...value,selections});
  const onReference = vi.fn();
  render(<NativeCodeView run={run} artifact={artifact} selectionIds={["known","unknown"]} onReference={onReference}
    memberFocus={{run_id:"run",artifact_name:"people.csv",role,row_indices:[role==="numerator"?1:2],reference_rows:[1,2]}}/>);
  await screen.findByText(/无法核对这处引用/);
  expect(onReference.mock.lastCall?.[0]).toBeNull();
  expect(screen.queryByRole("button",{name:"就此提问"})).toBeNull();
});

it("keeps a denominator-only table inspectable without highlighting it as a shared outcome", async () => {
  const source = {run_id:"run",artifact_name:"people.csv",sample_members:true,row_indices:[1,2]};
  const mark = value.selections![0];
  vi.mocked(codeApi.view)
    .mockResolvedValueOnce({...value,selections:[{...mark,sources:[...mark.sources,source]}]})
    .mockResolvedValueOnce({...value,selections:[{...mark,sources:[...mark.sources,{...source,member_role:"denominator"}]}]});
  const onReference = vi.fn();
  render(<ChartOverlapProvider>
    <NativeCodeView artifact={artifact} run={run}/>
    <NativeCodeView artifact={{...artifact,name:"other.view.json"}} run={run} onReference={onReference}/>
  </ChartOverlapProvider>);
  const bars = await screen.findAllByRole("button",{name:"A，two: 0.75"});
  fireEvent.click(bars[0]);
  fireEvent.click(screen.getByRole("button",{name:"跨图核对 2 条"}));
  expect(bars[1].hasAttribute("data-overlap")).toBe(false);
  fireEvent.click(bars[1]);
  expect(onReference.mock.lastCall?.[0].member_focus).toMatchObject({role:"denominator",row_indices:[1,2]});
  expect(screen.queryByRole("button",{name:/组内其余|这一档/})).toBeNull();
});
