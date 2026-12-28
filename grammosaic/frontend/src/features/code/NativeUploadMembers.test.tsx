// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as client from "../../shared/api/client";
import { codeApi, type CodeArtifact, type CodeRun, type NativeView } from "../../shared/api/code";
import { RESEARCH_ATTACHMENT_EVENT } from "../../shared/ResearchElement";
import { NativeCodeView } from "./NativeCodeView";
import { NativeSourceTable } from "./NativeSourceTable";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const run = {id: "plot", research_id: "study"} as CodeRun;
const artifact = {name:"rates.view.json", sha256:"plot-version"} as CodeArtifact;
const upload = {file_id:"original", filename:"rates.csv", sha256:"a".repeat(64)};
const source = {upload, sample_members:true, member_unit:"语言", language_key_column:"language"};
const anchor = {artifact_name:"rates.csv", row_indices:[4]};
const mark = {id:"west", label:"西部", unit:"地区", sources:[anchor]};
const view: NativeView = {
  title:"各地比例", description:"", primary:false,
  chart:{source:{artifact_name:"rates.csv"}, kind:"bar", x:"area", y:"rate", show_legend:false},
  columns:["area","rate"], rows:[["西部","50"]], row_indices:[4], selections:[mark],
};

function trace(rows: number[], version = upload.sha256) {
  return {
    sha256: version, offset: 0, count: rows.length, total_rows: 10, deferred: [],
    columns:["language","note"],row_indices:rows,rows:rows.map(i => ["gb:a","记录"+i]),
  };
}

function readOriginal() {
  return vi.spyOn(client,"request").mockImplementation(async (_, init) => {
    const {row_indices} = JSON.parse(String(init?.body));
    return trace(row_indices);
  });
}

it("takes a plotted mark back to its upload, keeps repeated keys separate and cites a subset in source coordinates", async () => {
  vi.spyOn(codeApi,"view").mockResolvedValue({...view, selections:[{...mark,sources:[
    anchor,
    {...source,member_role:"numerator",row_indices:[8],derived_from:"positive"},
    {...source,member_role:"denominator",row_indices:[8,0],derived_from:"whole"},
    {...source,member_role:"excluded",row_indices:[3],member_group:"无记录",derived_from:"missing"},
  ]}]});
  const read = readOriginal();
  const codeRead = vi.spyOn(codeApi,"read");
  const report = vi.fn(), save = vi.fn();
  render(<NativeCodeView run={run} artifact={artifact} onReference={report} onSelectReading={save}/>);
  fireEvent.click(await screen.findByRole("button",{name:/西部.*50/}));
  const focus = {upload, role:"numerator", row_indices:[8],reference_rows:[0,8]};
  const selected = {kind:"code",run_id:"plot",artifact_name:artifact.name,selection_ids:["west"],member_focus:focus};
  expect(save).toHaveBeenLastCalledWith(selected);
  expect(screen.getByRole("button",{name:"分子 1"}).getAttribute("aria-pressed")).toBe("true");
  expect(screen.queryByRole("button",{name:/探索选区分布/})).toBeNull();
  expect(read).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button",{name:"查看名单"}));
  await screen.findByText("记录8");
  expect(report).toHaveBeenLastCalledWith(selected);
  expect(screen.getByRole("checkbox",{name:"选择原表第 10 行"})).toBeTruthy();
  expect(screen.queryByText("记录0")).toBeNull();
  fireEvent.click(screen.getByRole("button",{name:"完整分母 2"}));
  await screen.findByText("记录0");
  expect(screen.getAllByText("gb:a")).toHaveLength(2);
  expect(save.mock.lastCall?.[0].member_focus).toEqual({upload,role:"denominator",row_indices:[0,8]});
  fireEvent.click(screen.getByRole("checkbox",{name:"选择原表第 2 行"}));
  const subset = {...selected,member_focus:{upload,role:"records",row_indices:[0],reference_rows:[0,8]}};
  expect(report).toHaveBeenLastCalledWith(subset);
  const attached=vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT,attached,{once:true});
  fireEvent.click(screen.getByRole("button",{name:"就此提问"}));
  expect(attached.mock.calls[0][0].detail.references).toEqual([subset]);
  fireEvent.click(screen.getByRole("button",{name:/未纳入.*无记录.*1/}));
  await screen.findByText("记录3");
  expect(screen.queryByText("记录0")).toBeNull();
  expect(report.mock.lastCall?.[0].member_focus).toEqual({upload,role:"excluded",row_indices:[3]});
  expect(read.mock.calls.map(([url,init]) => {
    expect(url).toBe("/researches/study/files/original/table");
    expect(init).toMatchObject({method:"POST", readOnly:true});
    return JSON.parse(String(init?.body));
  })).toEqual([[8],[0,8],[3]].map(row_indices => expect.objectContaining({sha256:upload.sha256,row_indices,limit:60,offset:0})));
  expect(codeRead).not.toHaveBeenCalled();
});

it("preserves a verified zero numerator and opens only the explicit reference population", async () => {
  const empty = {upload, records:0 as const,member_role:"numerator" as const, member_unit:"语言",
    source_rows_column:"positive",language_key_column:"language"};
  vi.spyOn(codeApi,"view").mockResolvedValue({...view, rows:[["西部","0"]],
    selections:[{...mark,sources:[anchor,{...source,member_role:"denominator",row_indices:[0,9],derived_from:"total"}]}],
    empty_members:{west:[empty]}});
  const read=readOriginal();
  const report=vi.fn();
  const focus = {upload,role:"numerator" as const,row_indices:[],reference_rows:[0,9]};
  const props = {run,artifact,selectionIds:["west"],onReference:report};
  const ui = render(<NativeCodeView {...props} memberFocus={focus}/>);
  await screen.findByRole("button",{name:"分子 0"});
  expect(report.mock.lastCall?.[0].member_focus).toEqual(focus);
  fireEvent.click(screen.getByRole("button",{name:"查看名单"}));
  expect(screen.getByText("该范围有 0 条成员记录。")).toBeTruthy();
  expect(read).not.toHaveBeenCalled();
  expect(screen.queryByRole("button",{name:/^引用/})).toBeNull();
  fireEvent.click(screen.getByRole("button",{name:"完整分母 2"}));
  await screen.findByText("记录9");
  expect(read).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button",{name:"返回图表"}));
  ui.rerender(<NativeCodeView {...props} memberFocus={{...focus,upload:{...upload,sha256:"b".repeat(64)}}}/>);
  await screen.findByText(/无法核对这处引用/);
  expect(report).toHaveBeenLastCalledWith(null);
});

it("distinguishes calculation inputs from participants and cites only the selected upload rows in link order", async () => {
  const read=readOriginal(), report=vi.fn();
  const props = {researchId:"study",runId:"plot",name:"summary.csv",rowIndices:[0],expanded:true,onReference:report};
  vi.spyOn(codeApi,"read").mockResolvedValue({...run,artifacts:[{name:props.name,url:"/plot"} as CodeArtifact]});
  vi.spyOn(codeApi,"text").mockResolvedValue("area,n\nWest,42");
  render(<NativeSourceTable {...props} unavailable="图中未记录逐项成员。" related={[
    {upload,name:upload.filename,rows:[8,0],calculation:true,sourceRowsColumn:"inputs"},
    {upload,name:upload.filename,rows:[],calculation:true,sourceRowsColumn:"unused"},
  ]}/>);
  await screen.findByText("West");
  expect(screen.queryByRole("option",{name:/成员名单/})).toBeNull();
  const select = screen.getByLabelText("核对的数表");
  fireEvent.change(select,{target:{value:"related:0"}});
  await screen.findByText("记录8");
  expect(screen.getByText(/不能据此确定样本成员/)).toBeTruthy();
  expect(screen.getAllByRole("checkbox").map(item=>item.getAttribute("aria-label")))
    .toEqual(["选择原表第 10 行","选择原表第 2 行"]);
  expect(report).toHaveBeenLastCalledWith({kind:"upload",file_id:upload.file_id,sha256:upload.sha256,row_indices:[8,0]});
  fireEvent.change(select,{target:{value:"related:1"}});
  expect(screen.getByText("该范围有 0 条原行。")).toBeTruthy();
  expect(read).toHaveBeenCalledOnce();
  expect(report).toHaveBeenLastCalledWith(null);
});

it("never shows a late upload response in another scope, or rows from a different file version", async () => {
  let resolve!: (value: unknown) => void;
  const read=vi.spyOn(client,"request").mockImplementationOnce(()=>new Promise(done=>{resolve=done;}))
    .mockResolvedValueOnce(trace([3],"d".repeat(64)));
  const report=vi.fn();
  const show=(row:number)=><NativeSourceTable name="summary.csv" researchId="study" runId="plot"
    rowIndices={[0]} expanded onReference={report} member={{key:"same",upload,name:upload.filename,rows:[row]}}/>;
  const ui=render(show(1));
  await waitFor(()=>expect(read).toHaveBeenCalledOnce());
  ui.rerender(show(3));
  await screen.findByRole("alert");
  resolve(trace([1]));
  await waitFor(()=>expect(read.mock.calls[0][1]?.signal?.aborted).toBe(true));
  expect(screen.queryByText(/记录[13]/)).toBeNull();
  expect(screen.queryByRole("button",{name:/^引用/})).toBeNull();
  expect(report).toHaveBeenLastCalledWith(null);
});
