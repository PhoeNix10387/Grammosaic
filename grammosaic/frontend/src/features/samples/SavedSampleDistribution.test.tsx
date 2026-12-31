// @vitest-environment jsdom
import { cleanup, render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { afterEach, it, expect, vi } from "vitest";
import { codeApi, type CodeRun } from "../../shared/api/code";
import { RESEARCH_ATTACHMENT_EVENT } from "../../shared/ResearchElement";
import { SavedSampleDistribution } from "./SavedSampleDistribution";
import { RecordReading } from "./SampleReading";
import { verifiedPairs, type SampleTable } from "./sampleRecords";
import { classificationFixture } from "./__fixtures__/classification";
import referenceBasemap from "./__fixtures__/reference-basemap.json";

const records: SampleTable = {
  columns: ["language_id", "word_order", "language", "family", "round", "pair_direction"],
  rows: [
    ["b", "SVO", "Beta", "Family", "1", "反向"],
    ["excluded"],
    ["a", "SOV", "Alpha", "Family", "1", "反向"],
  ],
};
const pairs: SampleTable = {
  columns: [
    "family",
    "sov_wals_id",
    "sov_language",
    "svo_wals_id",
    "svo_language",
    "round",
    "pair_direction",
  ],
  rows: [["unbound"], ["Family", "a", "Alpha", "b", "Beta", "1", "反向"]],
};
const companion = { runId: "audit", name: "bound.csv", rows: [1] };
const source = { researchId: "r", runId: "original", name: "members.csv" };
const csv = ({ columns, rows }: SampleTable) => [columns, ...rows].map((row) => row.join(",")).join("\n");

it("requires two unique original identifiers on a bound row, independent of table order", () => {
  const match = verifiedPairs(records, [0, 2], pairs, companion);
  expect(match?.[0].sides.map((s) => s.row)).toEqual([2, 0]);
  expect(verifiedPairs(records, [0, 2], pairs, { ...companion, rows: [0] })).toBeUndefined();
  expect(verifiedPairs(records, [0], pairs, companion)).toBeUndefined();
  for (const [column, text] of [
    [0, "other"],
    [1, "b"],
    [2, "Beta"],
    [3, ""],
    [5, "2"],
    [6, "持平"],
  ] as const) {
    const altered = structuredClone(pairs);
    altered.rows[1][column] = text;
    expect(verifiedPairs(records, [0, 2], altered, companion)).toBeUndefined();
  }
  const duplicate = structuredClone(records);
  duplicate.rows[2][0] = "b";
  expect(verifiedPairs(duplicate, [0, 2], pairs, companion)).toBeUndefined();
  expect(
    verifiedPairs(records, [0, 2], { columns: ["family"], rows: [[], ["Family"]] }, companion),
  ).toBeUndefined();
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function serve(mapping: Record<string, number[]>, withPoints = true, unidentified = 0) {
  const distribution = {
    records: Object.values(mapping).flat().length + unidentified,
    unidentified_records: unidentified,
    topology: classificationFixture(),
    source_rows_by_language: mapping,
    points: withPoints ? [
      { key: "map-0", language_id: "L0", name: "Alpha", longitude: 12, latitude: 16, society: false },
    ] : [],
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(
      async (url: string) =>
        new Response(JSON.stringify(url.includes("distribution") ? distribution : referenceBasemap)),
    ),
  );
}

it("distinguishes missing identifiers from shared identifiers without dropping selected records", async () => {
  serve({ L0: [0, 2] }, true, 2);
  const onReference = vi.fn();
  render(
    <SavedSampleDistribution
      origin="数表" source={source} path="/distribution" title="Read"
      tableText={"glottocode,name\nL0,Alpha\n,Beta\nL0,Gamma\n,Delta"}
      onReference={onReference} back={vi.fn()}
    />,
  );
  fireEvent.click(await screen.findByRole("button", { name: "成员" }));
  const table = await screen.findByRole("table");
  const choose = (row: number) =>
    fireEvent.click(within(table).getByRole("checkbox", { name: `选择第 ${row} 条记录` }));
  choose(2);
  choose(4);
  expect(screen.getByText("已选 2 条，均缺少语言标识")).toBeTruthy();
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({ row_indices: [1, 3] }));
  choose(1);
  choose(3);
  expect(screen.getByText("已选 4 条，1 个不同的语言标识，2 条缺少标识")).toBeTruthy();
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({ row_indices: [0, 1, 2, 3] }));
});

it("preserves the current page when clicking the active member filter again", () => {
  const indices = Array.from({length:101}, (_,i) => i);
  render(<RecordReading placeKey="sample" source={source} selected={new Set()} selectRows={vi.fn()}
    initialFilter="all" indices={indices} missing={new Set()} incomplete={new Set()} classification={() => ""}
    data={{columns:["language"], rows:indices.map(i => [String(i)])}} />);
  fireEvent.click(screen.getByLabelText("下一页记录"));
  fireEvent.click(screen.getByRole("button", {name:"全部 101"}));
  expect(screen.getByLabelText("选择第 101 条记录")).toBeTruthy();
});

it("distinguishes no location from incomplete classification and references only visible original rows", async () => {
  serve({L0:[1], L4:[3], L6:[4], L1:[5]});
  const onReference = vi.fn();
  render(<SavedSampleDistribution origin="图表" source={source} title="Read" path="/distribution"
    rows={[1,3,4,5]} tableText={"id,name,value,note\nx,Out,1,\na,One,1,\ny,Other,2,\nb,Two,2,\nc,Three,3,\nd,Four,4,"}
    onReference={onReference} back={vi.fn()}/>);
  fireEvent.click(await screen.findByRole("button",{name:"分类不全 2 条"}));
  const table = await screen.findByRole("table");
  expect(screen.getAllByRole("button",{name:/^未定位/})).toHaveLength(1);
  expect(screen.getAllByRole("button",{name:/^分类不全/})).toHaveLength(1);
  expect(within(table).getAllByRole("checkbox")).toHaveLength(2);
  expect(within(table).getByText("祖先路径不完整")).toBeTruthy();
  expect(within(table).getByText("分类节点未找到")).toBeTruthy();
  expect(within(table).queryByText("Four")).toBeNull();
  fireEvent.click(screen.getByRole("button",{name:"选取筛选结果（2 条）"}));
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({row_indices:[3,4]}));
  fireEvent.click(screen.getByRole("button",{name:"未定位 3"}));
  fireEvent.click(screen.getByRole("button",{name:"成员"}));
  expect(within(table).getAllByRole("checkbox")).toHaveLength(3);
  expect(within(table).getByText("Four")).toBeTruthy();
  fireEvent.click(screen.getByRole("button",{name:"全部列"}));
  expect(within(table).getByRole("columnheader",{name:"id"})).toBeTruthy();
  expect(within(table).queryByText("Other")).toBeNull();
});

it("links a verified pair to original rows, preserves spatial readers and attaches just those rows", async () => {
  serve({ L0: [2], L1: [0] });
  const read = vi.spyOn(codeApi, "read").mockResolvedValue({
    artifacts: [{ name: companion.name, url: "/api/bound.csv" }],
  } as CodeRun);
  vi.spyOn(codeApi, "text").mockResolvedValue(csv(pairs));
  const onReference = vi.fn();
  render(
    <SavedSampleDistribution
      origin="图表"
      source={source}
      path="/distribution"
      title="Selected"
      rows={[0, 2]}
      tableText={csv(records)}
      companion={companion}
      onReference={onReference}
      back={vi.fn()}
    />,
  );
  const tab = await screen.findByRole("button", { name: "配对 1" });
  expect(read).toHaveBeenCalledWith("r", "audit", expect.anything());
  const canvas = screen.getByRole("group", { name: "样本地理分布" });
  const point = await within(canvas).findByRole("button", { name: /语言 · Alpha/ });
  const original = screen.getByRole("button", { name: "高亮原语言 Original zero" });
  fireEvent.pointerOver(point);
  expect(original.hasAttribute("data-linked")).toBe(true);
  expect(original.getAttribute("aria-pressed")).toBe("false");
  fireEvent.pointerOut(point);
  expect(original.hasAttribute("data-linked")).toBe(false);
  fireEvent.focus(original);
  expect(point.hasAttribute("data-linked")).toBe(true);
  fireEvent.blur(original);
  expect(point.hasAttribute("data-linked")).toBe(false);
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({ row_indices: [0, 2] }));
  fireEvent.click(tab);
  fireEvent.click(screen.getByRole("button", { name: /Family.*Alpha.*Beta/ }));
  const ref = { kind: "code", run_id: "original", artifact_name: "members.csv", row_indices: [0, 2] };
  expect(onReference).toHaveBeenLastCalledWith(ref);
  fireEvent.click(screen.getByRole("button", { name: "核对原行 3、1" }));
  const table = await screen.findByRole("table");
  expect(within(table).getAllByRole("checkbox")).toHaveLength(2);
  expect(screen.queryByText("excluded")).toBeNull();
  const search = screen.getByRole("searchbox", { name: "查找原行" });
  fireEvent.change(search, { target: { value: "Alpha" } });
  expect(screen.getByText("匹配 1 条")).toBeTruthy();
  expect(within(table).getByRole("checkbox", { name: "选择第 3 条记录" })).toBeTruthy();
  fireEvent.change(search, { target: { value: "" } });
  const event = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, event, { once: true });
  fireEvent.click(screen.getByRole("button", { name: "就此提问" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "选择第 1 条记录" }));
  expect(event.mock.calls[0][0].detail).toEqual({
    researchId: "r", intent: "ask", references: [ref], selectionLabel: "Family",
  });
  expect(onReference).toHaveBeenLastCalledWith({ ...ref, row_indices: [2] });
  fireEvent.click(screen.getByRole("button", { name: "并列" }));
  expect(screen.getByRole("group", { name: "样本地理分布" })).toBe(canvas);
  expect(
    screen.getByRole("button", { name: "高亮原语言 Original zero" }).getAttribute("aria-pressed"),
  ).toBe("true");
});

it("keeps the forest and original rows accessible when no point is located or pairing is ambiguous", async () => {
  serve({ L0: [0], L1: [2] }, false);
  vi.spyOn(codeApi, "read").mockResolvedValue({
    artifacts: [{ name: companion.name, url: "/api/bound.csv" }],
  } as CodeRun);
  vi.spyOn(codeApi, "text").mockResolvedValue("family,language\nFamily,Alpha\nFamily,Beta");
  const context = { kind: "code" as const, run_id: "chart", artifact_name: "plot.view.json" };
  render(
    <SavedSampleDistribution
      origin="图表" source={source} path="/distribution" title="No coordinates" rows={[0, 2]}
      tableText={csv(records)} companion={companion} contextReference={context} back={vi.fn()}
    />,
  );
  await screen.findByText("无法逐对确认");
  expect(screen.queryByRole("button", { name: /^配对/ })).toBeNull();
  expect(screen.queryByRole("group", { name: "样本地理分布" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "未定位 2 条" }));
  expect(within(await screen.findByRole("table")).getAllByRole("checkbox")).toHaveLength(2);
  fireEvent.click(screen.getByRole("checkbox", { name: "选择第 3 条记录" }));
  fireEvent.click(screen.getByRole("button", { name: "谱系" }));
  expect(screen.getByRole("button", { name: "高亮原语言 Original one" }).getAttribute("aria-pressed")).toBe("true");
  const event = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, event, { once: true });
  fireEvent.click(screen.getByRole("button", { name: "就此提问" }));
  expect(event.mock.calls[0][0].detail.references).toEqual([
    { kind: "code", run_id: "original", artifact_name: "members.csv", row_indices: [2] },
    context,
  ]);
});

it("keeps a single row narrow even if its language has two records; lists unmapped rows separately", async () => {
  serve({ L0: [0, 2], L6: [3] });
  const onReference = vi.fn();
  render(
    <SavedSampleDistribution
      origin="数表"
      source={source}
      path="/distribution"
      title="Read"
      rows={[0, 2, 3]}
      tableText={csv(records) + "\nc,SVO,Other,Family,1,持平"}
      onReference={onReference}
      back={vi.fn()}
    />,
  );
  fireEvent.click(await screen.findByRole("button", { name: "高亮原语言 Original zero" }));
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({ row_indices: [0, 2] }));
  expect(screen.queryByRole("button", { name: /^配对/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "成员" }));
  fireEvent.click(await screen.findByRole("checkbox", { name: "选择第 3 条记录" }));
  await waitFor(() =>
    expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({ row_indices: [0] })),
  );
  fireEvent.click(screen.getByRole("button", { name: "未定位 1" }));
  expect(screen.getByRole("cell", { name: "Other" })).toBeTruthy();
  expect(screen.queryByRole("cell", { name: "Alpha" })).toBeNull();
});

it("keeps row choices across coordinate changes and distinguishes a point from a shared identifier", async () => {
  const onReference = vi.fn();
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  const point = { key: "a", language_id: "L0", name: "Alpha", longitude: 12, latitude: 16, society: false };
  vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(
    url.includes("distribution") ? {
      records: 2, unidentified_records: 0, topology: classificationFixture(),
      source_rows_by_language: {L0: [0, 2]}, table_coordinate_rows: [0],
      points: url.includes("glottolog_only=true")
        ? [{...point,row_indices:[2,0]}] : [{...point,row_indices:[0]}],
    } : referenceBasemap,
  ))));
  render(<SavedSampleDistribution origin="数表" source={source} path="/distribution?glottocode_column=iso"
    title="Rows" back={vi.fn()} rows={[0,2]} tableText={csv(records)} onReference={onReference}/>);
  fireEvent.click(await screen.findByRole("button", { name: "未定位 1 条" }));
  expect(await screen.findByText("有标识，无坐标")).toBeTruthy();
  expect(screen.queryByRole("checkbox",{ name: "选择第 1 条记录" })).toBeNull();
  fireEvent.click(screen.getByRole("button",{name:/选取筛选结果/}));
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({row_indices:[2]}));
  fireEvent.click(screen.getByRole("button",{name:"核查位置"}));
  fireEvent.change(screen.getByLabelText("坐标来源"), {target:{value:"catalog"}});
  expect(await screen.findByText("仅用 Glottolog 坐标")).toBeTruthy();
  expect(screen.getByText(/2 条可定位，显示为 1 个地图点/)).toBeTruthy();
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({row_indices:[2]}));
});
