// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { StrictMode } from "react";
import { ReaderPlaceProvider, type ReaderPlaces } from "../../shared/readerPlace";
import { RESEARCH_ATTACHMENT_EVENT } from "../../shared/ResearchElement";
import { CodeArtifactPreview, csvRows } from "./CodeArtifactPreview";
afterEach(cleanup);

it("reveals incoming rows again when the findings shrink the table, until local input", () => {
  const disconnect = vi.fn();
  let measure = () => {};
  vi.stubGlobal("ResizeObserver", class {
    constructor(callback: () => void) { measure = callback; }
    observe() {}
    disconnect = disconnect;
  });
  try {
    const props = {
      researchId: "study", runId: "run", name: "choices.csv", mediaType: "text/csv",
      text: "feature\na\nb\nc", url: "/csv", onSelectReading: vi.fn(),
    };
    const page = render(<CodeArtifactPreview {...props} rowIndices={[2]} />);
    const rows = screen.getAllByRole("checkbox");
    const target = rows[2].closest("tr")!;
    const reveal = vi.fn();
    target.scrollIntoView = reveal;
    target.getBoundingClientRect = () => new DOMRect(0, 90, 100, 30);
    measure();
    expect(reveal).toHaveBeenCalledOnce();
    fireEvent.pointerDown(rows[0]);
    expect(disconnect).toHaveBeenCalled();
    fireEvent.click(rows[0]);
    expect(props.onSelectReading).toHaveBeenCalledWith(expect.objectContaining({row_indices:[0, 2]}));
    const manual = vi.fn();
    rows[0].closest("tr")!.scrollIntoView = manual;
    page.rerender(<CodeArtifactPreview {...props} rowIndices={[0, 2]} />);
    expect(manual).not.toHaveBeenCalled();
    page.rerender(<CodeArtifactPreview {...props} rowIndices={[0]} />);
    expect(manual).toHaveBeenCalledOnce();
    page.unmount();
  } finally {
    vi.unstubAllGlobals();
  }
});

it("resumes the filtered, sorted page and both scroll positions only for the same page and exact artifact", () => {
  const places: ReaderPlaces = {};
  const props = {
    researchId: "study", runId: "r", name: "sample.csv", mediaType: "text/csv", url: "/csv", sha256: "first",
    pairingCounts: { usable: 512, pending: 1 },
    text: "score,pairing_status\n" + Array.from({length: 512}, (_, i) => i + ",usable").join("\n") + "\n-1,pending",
  };
  const mount = (page: ReaderPlaces, hash = props.sha256) => render(
    <StrictMode><ReaderPlaceProvider value={page}>
      <CodeArtifactPreview {...props} sha256={hash} />
    </ReaderPlaceProvider></StrictMode>,
  );
  const frame = () => screen.getByRole("table").parentElement!;
  const first = () => screen.getByRole("table").querySelector("tbody tr")?.getAttribute("data-row-index");
  const ui = mount(places);
  fireEvent.click(screen.getByRole("button", { name: "已取值 512" }));
  fireEvent.click(screen.getByRole("button", { name: "score" }));
  fireEvent.click(screen.getByRole("button", { name: "score" }));
  fireEvent.click(screen.getByText("下一页"));
  expect(first()).toBe("261");
  fireEvent.scroll(frame(), { target: { scrollTop: 376, scrollLeft: 153 } });
  ui.unmount();
  expect(JSON.stringify(places)).not.toContain("usable\\n");
  const another = mount({});
  expect(first()).toBe("0");
  another.unmount();
  const changed = mount(places, "revised");
  expect(first()).toBe("0");
  changed.unmount();
  const restored = mount(places);
  fireEvent.click(screen.getByText("已取值 512"));
  expect(first()).toBe("261");
  expect(screen.getByText("已取值 512").getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByText("score").closest("th")?.getAttribute("aria-sort")).toBe("descending");
  expect(frame().scrollTop).toBe(376);
  expect(frame().scrollLeft).toBe(153);
  restored.rerender(<StrictMode><ReaderPlaceProvider value={places}>
    <CodeArtifactPreview {...props} rowIndices={[512]} />
  </ReaderPlaceProvider></StrictMode>);
  expect((screen.getByLabelText("选择第 513 条记录") as HTMLInputElement).checked).toBe(true);
  expect(screen.queryByText(/条在筛选外/)).toBeNull();
  expect(screen.getByText("全部 513").getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByText("score").closest("th")?.hasAttribute("aria-sort")).toBe(false);
});

it("orders numeric values and blanks without changing the original reference or chart input", () => {
  const read = vi.fn(), original = vi.fn(() => null);
  render(<CodeArtifactPreview name="rows.csv" mediaType="text/csv" url="/rows" text={"score,item\n0,a\n-0.7,b\n,c\n0.25,d"}
    researchId="s" runId="r" onReference={read} renderTableActions={original}/>);
  const order = () => [...document.querySelectorAll("tbody tr")].map(row => Number(row.getAttribute("data-row-index")));
  const sort = () => fireEvent.click(screen.getByRole("button", { name: "score" }));
  sort();
  expect(order()).toEqual([1, 0, 3, 2]);
  fireEvent.click(screen.getAllByRole("checkbox")[0]);
  expect(read).toHaveBeenLastCalledWith(expect.objectContaining({ row_indices: [1] }));
  const attached = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attached, { once: true });
  fireEvent.click(screen.getByRole("button", {name:"引用整表"}));
  expect(attached.mock.calls[0][0].detail.references).toEqual([
    {kind:"code", run_id:"r", artifact_name:"rows.csv"},
  ]);
  const calls = read.mock.calls.length;
  sort();
  expect(order()).toEqual([3, 0, 1, 2]);
  sort();
  expect(order()).toEqual([0, 1, 2, 3]);
  expect(read).toHaveBeenCalledTimes(calls);
  expect(original).toHaveBeenLastCalledWith(["score", "item"], [["0", "a"], ["-0.7", "b"], ["", "c"], ["0.25", "d"]]);
});

it("pages large files without changing original record numbers or the selection across pages", () => {
  const read = vi.fn();
  const csv = "x\n" + Array.from({length: 29999}, (_, i) => `item${i}`).join("\n");
  const {container, rerender} = render(<CodeArtifactPreview researchId="s" runId="r"
    name="draws.csv" url="/csv" mediaType="text/csv" text={csv} onReference={read} />);
  const row = (i: number) => screen.getByLabelText(`选择第 ${i} 条记录`) as HTMLInputElement;
  expect(container.querySelectorAll("tbody tr").length).toBeLessThan(500);
  expect(read).toHaveBeenLastCalledWith(expect.objectContaining({row_indices:null}));
  fireEvent.click(row(1));
  const calls = read.mock.calls.length;
  for (const [from, key, to] of [[1, "End", 29999], [29999, "Home", 1],
    [250, "ArrowDown", 251], [251, "ArrowUp", 250]] as const) {
    fireEvent.keyDown(row(from), {key});
    expect(document.activeElement).toBe(row(to));
  }
  fireEvent.click(screen.getByText("下一页"));
  expect(read).toHaveBeenCalledTimes(calls);
  fireEvent.click(row(251));
  expect(read).toHaveBeenLastCalledWith(expect.objectContaining({row_indices:[0, 250]}));
  fireEvent.click(screen.getByText("上一页"));
  expect(row(1).checked).toBe(true);
  rerender(<CodeArtifactPreview researchId="s" runId="r" name="draws.csv" url="/csv"
    mediaType="text/csv" text={csv} onReference={read} rowIndices={[29998]} />);
  expect(row(29999).checked).toBe(true);
  expect(screen.getByText("item29998")).toBeTruthy();
  expect(read).toHaveBeenLastCalledWith(expect.objectContaining({row_indices:[29998]}));
});
it("keeps original order and the full filtered group on a paged member table", () => {
  const read = vi.fn();
  const indices = Array.from({length:260}, (_, i) => 2*i+1);
  render(<CodeArtifactPreview researchId="s" runId="r" name="members.csv" url="/csv"
    mediaType="text/csv" text={"id\n" + Array.from({length:520}, (_,i) => i).join("\n")}
    onReference={read} visibleRowIndices={indices} locateSelection />);
  fireEvent.change(screen.getByLabelText("数表页码"), {target:{value:"2"}});
  fireEvent.blur(screen.getByLabelText("数表页码"));
  expect(screen.getByLabelText("选择第 502 条记录")).toBeTruthy();
  expect(read).toHaveBeenLastCalledWith(expect.objectContaining({row_indices:indices}));
  fireEvent.click(screen.getByLabelText("选择第 520 条记录"));
  expect(read).toHaveBeenLastCalledWith(expect.objectContaining({row_indices:[519]}));
});
it("prefers a note populated for the selected records over an empty note from another field", () => {
  const table = {
    columns: ["name", "family_name", "first_note", "second_note", "item_id"],
    rows: [["Alpha", "A", "Optional", "", "1"], ["Beta", "B", "  ", "Uncertain", "2"]],
  };
  const view = (index: number) => (
    <CodeArtifactPreview researchId="s" runId="run" name="members.csv" url="/csv"
      mediaType="text/csv" visibleRowIndices={[index]} review={{table}} />
  );
  const ui = render(view(1));
  expect(screen.getByRole("table").textContent).toContain("Uncertain");
  expect(screen.getByRole("table").textContent).not.toContain("first note");
  ui.rerender(view(0));
  expect(screen.getByRole("table").textContent).toContain("Optional");
  expect(screen.getByRole("table").textContent).not.toContain("second note");
});
it("keeps four categories visible while their long source lists remain attached to the original row after sorting", () => {
  const read = vi.fn();
  const rows = [95, 33, 20, 19].map((n, i) => [
    ["仅被领名词", "仅领有者", "两侧均可标记", "两侧均无此类标记"][i],
    String(n), "[" + Array.from({length: n}, (_, j) => i + 4 * j).join(", ") + "]", "其他",
  ]);
  const table = {columns: ["词缀或附着词的位置", "条目数", "条目行", "附注"], rows};
  render(<CodeArtifactPreview researchId="s" runId="run" name="positions.csv" url="/csv"
    mediaType="text/csv" review={{table}} onReference={read} />);
  expect(screen.getAllByRole("button", {name: /项.*条目行/})).toHaveLength(4);
  expect(screen.getByRole("table").textContent).not.toContain(rows[0][2]);
  expect(screen.getByText("两侧均无此类标记")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: "条目数"}));
  const first = screen.getByRole("button", {name: /19 项.*条目行.*数据第 4 行/});
  expect(first.closest("tr")?.sectionRowIndex).toBe(0);
  fireEvent.click(screen.getByRole("checkbox", {name: "选择第 4 条记录"}));
  fireEvent.click(screen.getByRole("button", {name: "全部列"}));
  expect(read).toHaveBeenLastCalledWith(expect.objectContaining({row_indices: [3]}));
  expect(screen.getByRole("button", {name: /19 项.*条目行.*数据第 4 行/})).toBeTruthy();
});

it("keeps explicitly bound denominators in the grouped chart's summary and full table", () => {
  const table = {columns: ["x", "group", "n", "y", "other"], rows: [["A","East","51","50","note"]]};
  render(<CodeArtifactPreview researchId="s" runId="run" name="counts.csv" url="/csv"
    mediaType="text/csv" text="x,group,n,y,other\nA,East,51,50,note"
    review={{table,chart: {
      kind:"bar", source:{artifact_name:"counts.csv"}, x:"x", y:"y", group:"group",
      measure:{unit:"percent"}, denominator_columns:["n"], show_legend:true
    }}} />);
  expect(screen.getByText("图例分组")).toBeTruthy();
  expect(screen.getByText("分母（n）")).toBeTruthy();
  expect(screen.getByText("51")).toBeTruthy();
  expect(screen.getByText("比例（%）")).toBeTruthy();
  expect(screen.queryByText("other")).toBeNull();
  fireEvent.click(screen.getByRole("button",{name:"全部列"}));
  expect(screen.getByText("n")).toBeTruthy();
  expect(screen.getByText("other")).toBeTruthy();
});
it("shows separate weighted groups as percentages and keeps the weight distinct from each row count", () => {
  const table = {
    columns: ["scope", "p", "group", "hits", "n"],
    rows: [["X","75","A","1","2"], ["X","50","B","1","2"]],
  };
  render(<CodeArtifactPreview name="counts.csv" url="/csv" mediaType="text/csv" review={{table,chart:{
    kind:"bar", source:{artifact_name:"counts.csv"}, x:"scope", y:"p", group:"group", show_legend:true,
    numerator_columns:["hits"], denominator_columns:["n"],
    contributions:{artifact_name:"members.csv", scenario:"scope", key:"key", label:"name", group:"group",
      groups:{A:"甲",B:"乙"}, category:"form", target:"yes", scale:"percent", weight:"w"},
  }}}/>);
  expect(screen.getByRole("columnheader", {name:"比例（%）"})).toBeTruthy();
  expect(screen.queryByText(/百分点/)).toBeNull();
  expect(screen.getByText("成员权重列为 w。").closest("caption")?.textContent)
    .toContain("制图时将 hits 标为分子，将 n 标为分母");
  expect(screen.getAllByRole("cell", {name:"2"})).toHaveLength(2);
});
it("uses only declared roles, even when an unbound column is named denominator", () => {
  const table = {columns:["组","比例","分子","denominator"], rows:[["甲","0.5","2","4"]]};
  render(<CodeArtifactPreview researchId="s" runId="run" name="rates.csv" url="/csv"
    mediaType="text/csv" review={{table, chart:{
      kind:"bar", source:{artifact_name:"rates.csv"}, x:"组", y:"比例",
      measure:{unit:"fraction"}, numerator_columns:["分子"], show_legend:false
    }}} />);
  expect(screen.getByRole("columnheader", { name: "分子" })).toBeTruthy();
  expect(screen.queryByText(/分母|denominator/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "全部列" }));
  expect(screen.getByRole("columnheader", { name: "denominator" })).toBeTruthy();
});
it("distinguishes declared denominator columns from arithmetic denominators under mixed weighting", () => {
  const weighting = "首行按语言等权，次行按语系等权。";
  const table = {columns:["scope","gap","left_n","right_n","note"],
    rows:[["语言","12","90","70","A"],["语系","5","90","70","B"]]};
  render(<CodeArtifactPreview researchId="s" runId="run" name="gaps.csv" url="/csv"
    mediaType="text/csv" review={{table, chart:{
      kind:"bar", source:{artifact_name:"gaps.csv"}, x:"scope", y:"gap",
      measure:{unit:"percentage_points", weighting}, denominator_columns:["left_n","right_n"], show_legend:false
    }}} />);
  expect(screen.getByRole("columnheader", {name:"left_n"})).toBeTruthy();
  expect(screen.getByRole("columnheader", {name:"right_n"})).toBeTruthy();
  expect(screen.getByText(weighting).closest("caption")?.textContent)
    .toContain("制图时将 left_n、right_n 标为分母，实际分母需按计权规则核对");
  fireEvent.click(screen.getByRole("button", {name:"全部列"}));
  expect(screen.queryByText(weighting)).toBeNull();
  expect(screen.getByText("note")).toBeTruthy();
});
it("shows overlapping declarations once per column and keeps weighted values separate from row counts", () => {
  const table = {
    columns: ["scope", "gap", "row_count", "total", "base", "subset"],
    rows: [["甲", "5", "120", "20", "15", "12"]],
  };
  const weighting = "语系内按语言平分权重。";
  render(<CodeArtifactPreview researchId="s" runId="run" name="weighted.csv" url="/csv"
    mediaType="text/csv" review={{table, chart:{
      kind:"bar", source:{artifact_name:"weighted.csv"}, x:"scope", y:"gap",
      measure:{unit:"percentage_points", weighting}, show_legend:false,
      numerator_columns:["subset","base"], denominator_columns:["base","total"],
    }}} />);
  expect(screen.getAllByRole("columnheader").slice(1, -1).map(th => th.textContent))
    .toEqual(["scope", "差值（百分点）", "subset", "base", "total"]);
  expect(screen.getByText(weighting).closest("caption")?.textContent)
    .toContain("制图时将 subset、base 标为分子，将 base、total 标为分母，实际分子、分母需按计权规则核对");
  expect(screen.queryByText("120")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name:"全部列" }));
  expect(screen.getByText("row_count")).toBeTruthy();
  expect(screen.getByText("120")).toBeTruthy();
});
it("does not carry the chart label onto a manual selection of different original records", () => {
  const read = vi.fn();
  render(<CodeArtifactPreview researchId="s" runId="run" name="raw.csv" url="/csv"
    mediaType="text/csv" text={"a\nA\nB\nC"} rowIndices={[1]}
    rowCaption={{ label:"共有样本", fixed:true }} onReference={read} />);
  expect(read).toHaveBeenLastCalledWith(expect.objectContaining({row_indices:[1]}), {label:"共有样本", fixed:true});
  fireEvent.click(screen.getAllByRole("checkbox").find(n => !(n as HTMLInputElement).checked &&
    (n as HTMLElement).closest("tbody"))!);
  expect(read.mock.calls.at(-1)).toHaveLength(1);
  expect(read.mock.calls.at(-1)?.[0].row_indices).toHaveLength(2);
});
it("remembers original row numbers only on manual selection", () => {
  const save = vi.fn();
  render(<CodeArtifactPreview name="original.csv" url="/csv" mediaType="text/csv"
    text={"a\nA\nB\nC\nD"} visibleRowIndices={[0,2,3]} researchId="s" runId="run" onSelectReading={save} />);
  expect(save).not.toHaveBeenCalled();
  fireEvent.click(screen.getAllByRole("checkbox")[1]);
  expect(save).toHaveBeenCalledWith({kind:"code",run_id:"run",artifact_name:"original.csv",row_indices:[2]});
  fireEvent.click(screen.getByRole("button",{name:"清除选择"}));
  expect(save).toHaveBeenLastCalledWith(expect.objectContaining({row_indices:null}));
});

it("navigates the visible rows without changing the original selection or reference", () => {
  const onReference = vi.fn();
  render(<CodeArtifactPreview name="original.csv" url="/csv" mediaType="text/csv"
    text={"a\nA\nB\nC\nD"} visibleRowIndices={[0, 2, 3]}
    researchId="study" runId="run" onReference={onReference} />);
  const [first, middle, last] = screen.getAllByRole("checkbox");
  fireEvent.click(first);
  const calls = onReference.mock.calls.length;
  for (const [from, key, to] of [
    [first, "ArrowDown", middle], [middle, "End", last], [last, "Home", first],
    [first, "PageDown", middle], [middle, "PageUp", first],
  ] as const) {
    fireEvent.keyDown(from, {key});
    expect(document.activeElement).toBe(to);
  }
  expect(onReference).toHaveBeenCalledTimes(calls);
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({row_indices: [0]}));
});
it("uses the filtered pairing rows until explicitly checked, including when a check moves out of view", () => {
  const onReference = vi.fn();
  render(<CodeArtifactPreview name="pairs.csv" url="/pairs" mediaType="text/csv"
    text={"source_id,pairing_status\nA,usable\nB,pending\nC,usable"}
    researchId="study" runId="run" pairingCounts={{ usable: 2, pending: 1 }} onReference={onReference} />);
  fireEvent.click(screen.getByRole("button", { name: "已取值 2" }));
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({ row_indices: [0, 2] }));
  fireEvent.click(screen.getByRole("checkbox", { name: "选择第 3 条记录" }));
  fireEvent.click(screen.getByRole("button", { name: "待判对应 1" }));
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({ row_indices: [2] }));
  expect(screen.getByText("已勾选 1 条，1 条在筛选外")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "清除选择" }));
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({ row_indices: [1] }));
});
it("explores all matching original rows or the explicit checks, never a stale comparison or an empty scope", () => {
  const explore = vi.fn(), cite = vi.fn();
  render(<CodeArtifactPreview name="pairs.csv" url="/pairs" mediaType="text/csv"
    text={"glottocode,pairing_status\naaaa1000,usable\nbbbb1000,pending\naaaa1001,usable"}
    researchId="study" runId="run" pairingCounts={{ usable: 2, pending: 1 }}
    glottocodeColumn="glottocode" compare={{numerator:[0],denominator:[0,1,2]}}
    groups={[{ label:"总体", rows:[0,1,2] }]} onReference={cite} onExplore={explore} />);
  fireEvent.click(screen.getByRole("button", { name: "已取值 2" }));
  fireEvent.click(screen.getByRole("button", { name: "探索筛选结果" }));
  expect(explore.mock.lastCall?.[0]).toMatchObject({rows:[0,2], compare:undefined, groups:undefined});
  fireEvent.click(screen.getByLabelText("选择第 3 条记录"));
  fireEvent.click(screen.getByRole("button", { name: "待判对应 1" }));
  expect(screen.getByText("引用筛选的 1 条")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "探索所选分布" }));
  expect(explore.mock.lastCall?.[0].rows).toEqual([2]);
  fireEvent.click(screen.getByText("清除选择"));
  fireEvent.click(screen.getByText("全部 3"));
  fireEvent.click(screen.getByText("探索整表分布"));
  expect(explore.mock.lastCall?.[0].compare).toEqual({numerator:[0],denominator:[0,1,2]});
  expect(cite.mock.lastCall?.[0].row_indices).toBeNull();
});

it("keeps the search field usable and distinguishes zero matches from previously checked rows", () => {
  const cite = vi.fn();
  render(<CodeArtifactPreview name="rows.csv" url="/rows" mediaType="text/csv"
    text={"glottocode\n"+Array.from({length:30},(_,i)=>"xxxx"+(1000+i)).join("\n")}
    researchId="study" runId="run" glottocodeColumn="glottocode" onReference={cite} />);
  fireEvent.click(screen.getByLabelText("选择第 3 条记录"));
  const q = screen.getByRole("searchbox");
  q.focus();
  fireEvent.change(q, {target:{value:"other"}});
  fireEvent.submit(q.closest("form")!);
  expect(document.activeElement).toBe(screen.getByRole("searchbox"));
  expect(screen.getByText("没有匹配的记录")).toBeTruthy();
  expect(cite.mock.lastCall?.[0].row_indices).toEqual([2]);
  expect(screen.getByText("探索所选分布")).toBeTruthy();
  fireEvent.click(screen.getByText("清除选择"));
  expect(cite.mock.lastCall?.[0]).toBeNull();
  expect(screen.queryByText(/探索|引用筛选/)).toBeNull();
});

it("keeps intermediate HTML available as a file without embedding a page", () => {
  render(
    <CodeArtifactPreview
      name="figure.html"
      mediaType="text/html"
      text="<script>bad()</script>"
      url="/original"
    />,
  );
  expect(document.querySelector("iframe")).toBeNull();
  expect(screen.getByText("HTML 文件可从原文件入口下载。")).toBeTruthy();
});
it("requests the SVG display copy through an isolated image element", () => {
  render(
    <CodeArtifactPreview
      name="figure.svg"
      mediaType="image/svg+xml"
      text="<svg/>"
      url="/original.svg"
    />,
  );
  expect(screen.getByRole("img").getAttribute("src")).toBe("/original.svg?preview=true");
  expect(document.querySelector("svg")).toBeNull();
  expect(document.querySelector("iframe")).toBeNull();
});
it("renders CSV and JSON as literal text rather than markup", () => {
  render(
    <CodeArtifactPreview
      name="table.csv"
      mediaType="text/csv"
      text="<img src=x onerror=bad()>"
      url="/original"
    />,
  );
  expect(screen.getByText("<img src=x onerror=bad()>")).toBeTruthy();
  expect(document.querySelector("img")).toBeNull();
});
it("uses the original file URL for raster figures", () => {
  render(
    <CodeArtifactPreview
      name="figure.png"
      mediaType="image/png"
      url="/api/original/figure.png"
    />,
  );
  expect(screen.getByRole("img").getAttribute("src")).toBe(
    "/api/original/figure.png",
  );
});
it("renders CSV quoted commas, escaped quotes and multiline fields as cells", () => {
  render(
    <CodeArtifactPreview
      name="values.csv"
      mediaType="text/csv"
      url="/original"
      text={'label,value\r\n"a,b","say ""yes"""\r\n"two\nlines",3\r\n'}
    />,
  );
  expect(screen.getByRole("table", { name: "数表：values.csv" })).toBeTruthy();
  expect(screen.getByRole("cell", { name: "a,b" })).toBeTruthy();
  expect(screen.getByRole("cell", { name: 'say "yes"' })).toBeTruthy();
  expect(screen.getByRole("cell", { name: /two\s+lines/ }).textContent).toBe(
    "two\nlines",
  );
  expect(screen.getAllByRole("row")).toHaveLength(3);
});
it("reports malformed CSV while keeping its original text readable", () => {
  render(
    <CodeArtifactPreview
      name="broken.csv"
      mediaType="text/csv"
      url="/original"
      text={'"unclosed'}
    />,
  );
  expect(screen.getByRole("alert").textContent).toContain("引号未闭合");
  expect(screen.getByText('"unclosed')).toBeTruthy();
});

it("selects original CSV records, drags exact indices and clears on file changes", () => {
  const props = {
    name: "values.csv",
    mediaType: "text/csv",
    url: "/original",
    text: 'name,value\n"two\nlines",1\nb,2',
    researchId: "study",
    runId: "run",
  };
  const view = render(<CodeArtifactPreview {...props} />);
  expect(screen.getByRole("columnheader", { name: "name" })).toBeTruthy();
  fireEvent.click(screen.getByRole("checkbox", { name: "选择第 2 条记录" }));
  const element = screen
    .getByRole("button", { name: "就此提问" })
    .closest("[draggable]")!;
  const saved: Record<string, string> = {};
  fireEvent.dragStart(element, {
    dataTransfer: {
      setData: (kind: string, value: string) => {
        saved[kind] = value;
      },
    },
  });
  expect(JSON.parse(Object.values(saved)[0]).references[0]).toEqual({
    kind: "code",
    run_id: "run",
    artifact_name: "values.csv",
    row_indices: [1],
  });
  expect(
    screen
      .getByRole("checkbox", { name: "选择第 2 条记录" })
      .closest("tr")
      ?.getAttribute("aria-selected"),
  ).toBe("true");
  view.rerender(<CodeArtifactPreview {...props} runId="other" />);
  expect(screen.queryByText("已勾选 1 条")).toBeNull();
});
it("reopens the selected records from a discussion without selecting the header", () => {
  render(
    <CodeArtifactPreview
      name="values.csv"
      mediaType="text/csv"
      url="/original"
      text={"name,value\na,1\nb,2"}
      researchId="study"
      runId="run"
      rowIndices={[0]}
    />,
  );
  expect(
    (
      screen.getByRole("checkbox", {
        name: "选择第 1 条记录",
      }) as HTMLInputElement
    ).checked,
  ).toBe(true);
  expect(screen.getAllByRole("checkbox")).toHaveLength(2);
});

it("matches original CSV record indices through a BOM, empty and quoted empty records", () => {
  expect(csvRows('\uFEFF"name",value\n\na,1\n""')).toEqual([
    ["name", "value"],
    [""],
    ["a", "1"],
    [""],
  ]);
});
it("reports unavailable original selections without silently dragging a reduced subset", () => {
  const onReference = vi.fn();
  render(
    <CodeArtifactPreview
      name="values.csv"
      mediaType="text/csv"
      url="/original"
      text={"name\na"}
      researchId="study"
      runId="run"
      rowIndices={[0, 4]}
      onReference={onReference}
    />,
  );
  expect(screen.getByRole("alert").textContent).toContain(
    "原选择中的记录不在这份数表中",
  );
  expect(screen.queryByText(/已勾选/)).toBeNull();
  expect(screen.queryByRole("button", { name: "就此提问" })).toBeNull();
  expect(onReference).toHaveBeenLastCalledWith(null);
  fireEvent.click(screen.getByRole("button", { name: "清除选择" }));
  expect(onReference).toHaveBeenLastCalledWith({
    kind: "code", run_id: "run", artifact_name: "values.csv", row_indices: null,
  });
  expect(screen.queryByRole("alert")).toBeNull();
});

it("preserves full long CSV values in hover text while exposing bounded cell content", () => {
  const key = "x".repeat(64);
  render(
    <CodeArtifactPreview
      name="objects.csv"
      mediaType="text/csv"
      url="/original"
      text={`object_key,language\n${key},Language name`}
    />,
  );
  expect(screen.getByText(key).getAttribute("title")).toBe(key);
  expect(screen.getByText(key).className).toBe("code-table-cell-value");
  expect(screen.getByText("object_key").getAttribute("title")).toBe(
    "object_key",
  );
  expect(screen.getByRole("cell", { name: "Language name" })).toBeTruthy();
});

it("keeps exact values accessible and preserves the side of a reference value in a rounded table", () => {
  const text = "id,estimate\n1.234567,0.0000123456\n001,1.234567\n002,1.00000145\n003,0.9999";
  render(
    <CodeArtifactPreview
      name="values.csv"
      mediaType="text/csv"
      text={text}
      url="/original"
    />,
  );
  expect(screen.getByRole("cell", { name: "1.235e-5" })).toBeTruthy();
  expect(screen.getByRole("cell", { name: "1.235" })).toBeTruthy();
  expect(screen.getByRole("cell", { name: "1.234567" })).toBeTruthy();
  expect(screen.getByTitle("原值 0.0000123456")).toBeTruthy();
  expect(screen.getByTitle("原值 1.234567")).toBeTruthy();
  expect(screen.getByRole("cell", { name: "1.000001" })).toBeTruthy();
  expect(screen.getByTitle("原值 1.00000145")).toBeTruthy();
  expect(screen.getByRole("cell", { name: "0.9999" })).toBeTruthy();
  expect(csvRows(text)[1][1]).toBe("0.0000123456");
});
