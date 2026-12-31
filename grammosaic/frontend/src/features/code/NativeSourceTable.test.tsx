// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  RESEARCH_ATTACHMENT_EVENT,
  readResearchElementsDrop,
} from "../../shared/ResearchElement";
import { codeApi } from "../../shared/api/code";
import { NativeSourceTable } from "./NativeSourceTable";

const originalScroll = Object.getOwnPropertyDescriptor(
  HTMLElement.prototype,
  "scrollIntoView",
);

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  if (originalScroll)
    Object.defineProperty(HTMLElement.prototype, "scrollIntoView", originalScroll);
  else Reflect.deleteProperty(HTMLElement.prototype, "scrollIntoView");
});

it("opens the complete saved table at the selected original records", async () => {
  const scroll = vi.fn();
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
    configurable: true,
    value: scroll,
  });
  const read = vi.spyOn(codeApi, "read").mockResolvedValue({
    artifacts: [{ name: "source.csv", url: "/api/source.csv" }],
  } as Awaited<ReturnType<typeof codeApi.read>>);
  vi.spyOn(codeApi, "text").mockResolvedValue("label,value\nfirst,1\nsecond,2\nthird,3");
  render(<NativeSourceTable researchId="study" runId="origin" name="source.csv" rowIndices={[1]} />);
  expect(read).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "查看原始数表" }));
  const selected = await screen.findByRole("checkbox", { name: "选择第 2 条记录" });
  expect((selected as HTMLInputElement).checked).toBe(true);
  expect(selected.closest("tr")?.getAttribute("aria-selected")).toBe("true");
  await waitFor(() => expect(scroll.mock.contexts).toContain(selected.closest("tr")));
  expect(screen.getAllByRole("row")).toHaveLength(4);
  expect(screen.getByRole("cell", { name: "first" })).toBeTruthy();
  expect(screen.getByRole("cell", { name: "third" })).toBeTruthy();
});

it("attaches the whole table by click or drag even with selected rows", () => {
  render(<NativeSourceTable researchId="study" runId="origin" name="source.csv" rowIndices={[1]} />);
  const button = screen.getByRole("button", { name: "引用整表" });
  const source = screen.getByRole("button", { name: "查看原始数表" });
  const clickAttachment = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, clickAttachment, { once: true });
  fireEvent.click(button);
  const values = new Map<string, string>();
  fireEvent.dragStart(source, {
    dataTransfer: { setData: (kind: string, value: string) => values.set(kind, value) },
  });
  const payload = {
    researchId: "study",
    references: [{ kind: "code", run_id: "origin", artifact_name: "source.csv" }],
  };
  expect(clickAttachment.mock.calls[0][0].detail).toEqual(payload);
  expect(readResearchElementsDrop({
    types: [...values.keys()],
    getData: (type) => values.get(type) ?? "",
  })).toEqual(payload);
});

it("does not carry checked rows or a discussion target to a replacement with the same source name", async () => {
  let version = "first";
  vi.spyOn(codeApi, "read").mockImplementation(async () => ({
    artifacts: [{ name: "members.csv", url: "/people", sha256: version }],
  }) as Awaited<ReturnType<typeof codeApi.read>>);
  vi.spyOn(codeApi, "text").mockImplementation(async () => "name\n" + version);
  const panel = {run: "figure", file:"people.view.json", sha256:"figure-version"};
  const onReference = vi.fn();
  const read = () => render(<NativeSourceTable researchId="study" runId="survey" name="members.csv"
    expanded panel={structuredClone(panel)} rowIndices={[0]} onReference={onReference} />);
  const old = render(<NativeSourceTable researchId="study" runId="survey" name="members.csv"
    expanded panel={panel} rowIndices={[0]} onReference={onReference} />);
  await screen.findByText("first");
  old.unmount();
  version = "replacement";
  read();
  expect((await screen.findByRole("alert")).textContent).toContain("版本不一致");
  expect(screen.queryByText(version)).toBeNull();
  expect(screen.queryByRole("button", {name:"引用整表"})).toBeNull();
  expect(onReference.mock.lastCall?.[0]).toBeNull();
});

it("opens the selected members from their source table and preserves their original row numbers", async () => {
  const scroll = vi.fn();
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {configurable: true, value: scroll});
  vi.spyOn(codeApi, "read").mockImplementation(async (_study, id) => ({
    artifacts: [{name: id === "original" ? "languages.csv" : "counts.csv", url: "/api/" + id}],
  }) as Awaited<ReturnType<typeof codeApi.read>>);
  vi.spyOn(codeApi, "text").mockImplementation(async (url) => url === "/api/original"
    ? "language,code\nFirst,A\nSecond,B\nThird,C" : "category,n\nBoth,2");
  render(<NativeSourceTable researchId="r" runId="plot" name="counts.csv" rowIndices={[0]}
    member={{key:"members",runId:"original", name:"languages.csv", rows:[0, 2]}} />);
  fireEvent.click(screen.getByRole("button", {name:"查看所选成员（2 条）"}));
  await screen.findByRole("cell", {name:"Third"});
  await waitFor(() => expect(scroll.mock.contexts).toContain(screen.getByText("First").closest("tr")));
  expect(screen.queryByText("Second")).toBeNull();
  expect(screen.getAllByRole("row")).toHaveLength(3);
  expect(screen.getByRole("columnheader", { name: "原行" })).toBeTruthy();
  expect(screen.getByRole("checkbox", {name:"选择第 3 条记录"}).closest("label")?.textContent).toBe("3");
  expect(screen.queryByRole("checkbox", {name:"选择第 2 条记录"})).toBeNull();
  const attach = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attach, {once:true});
  fireEvent.click(screen.getByRole("button",{name:"引用全部 2 条"}));
  expect(attach.mock.calls[0][0].detail.references[0]).toEqual({
    kind:"code", run_id:"original", artifact_name:"languages.csv", row_indices:[0,2],
  });
  fireEvent.change(screen.getByLabelText("核对的数表"), {target:{value:"plot"}});
  await screen.findByRole("cell", {name:"Both"});
  expect(screen.getAllByRole("row")).toHaveLength(2);
});

it("keeps the group's comparison columns while only showing and citing the requested part", async () => {
  vi.spyOn(codeApi, "read").mockResolvedValue({
    artifacts: [{ name: "members.csv", url: "/members.csv" }],
  } as Awaited<ReturnType<typeof codeApi.read>>);
  vi.spyOn(codeApi, "text").mockResolvedValue([
    "language,region,order,marking",
    "Alpha,west,SVO,optional", "Beta,west,SOV,required",
    "Gamma,west,SOV,absent", "Delta,east,SVO,required",
  ].join("\n"));
  const scopes = [
    {key:"numerator", label:"这一档", rows:[0,1]},
    {key:"remainder", label:"组内其余", rows:[2]},
    {key:"denominator", label:"整组", rows:[0,1,2]},
  ];
  const onReference = vi.fn();
  const chooseScope = vi.fn();
  const table = (scope: typeof scopes[number]) => (
    <NativeSourceTable researchId="study" runId="chart" name="plot.csv" rowIndices={[0]} expanded
      member={{runId:"survey", name:"members.csv", key:scope.key, rows:scope.rows, activeScope:scope.key, scopes, chooseScope}}
      onReference={onReference} />
  );
  const { rerender } = render(table(scopes[0]));
  await screen.findByText("Alpha");
  fireEvent.click(screen.getByRole("button", {name:"这一档 2"}));
  expect(chooseScope).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", {name:"整组 3"}));
  expect(chooseScope).toHaveBeenCalledWith("denominator");
  for (const scope of scopes) {
    rerender(table(scope));
    expect(screen.getAllByRole("columnheader").slice(1,4).map(col => col.textContent))
      .toEqual(["语言","order","marking"]);
    expect(screen.getAllByRole("row")).toHaveLength(scope.rows.length + 1);
    expect(onReference.mock.lastCall?.[0]).toMatchObject({artifact_name:"members.csv",row_indices:scope.rows});
    expect(screen.queryByText("Delta")).toBeNull();
  }
});

it("distinguishes the selected denominator, the figure population and other records on the very same source", async () => {
  const read = vi.spyOn(codeApi, "read").mockResolvedValue({
    artifacts:[{name:"sample.csv",url:"/sample.csv"}],
  } as Awaited<ReturnType<typeof codeApi.read>>);
  vi.spyOn(codeApi, "text").mockResolvedValue(
    "language_id,language_name,group,value,note\na,Alpha,x,1,\nb,Beta,x,,not observed\nc,Gamma,x,0,\nd,Delta,y,1,");
  const onReference = vi.fn();
  const props = {researchId:"study",runId:"chart",name:"plot.csv",rowIndices:[3],expanded:true,onReference};
  const member = {key:"A",runId:"survey",name:"sample.csv",rows:[0,2],figureDenominators:[0,2,3],scopeLabel:"完整分母"};
  const {rerender} = render(<NativeSourceTable {...props} member={member} />);
  const selector = screen.getByLabelText("核对的数表");
  await screen.findByText("Gamma");
  expect(screen.getByRole("columnheader",{name:"value"})).toBeTruthy();
  expect(screen.queryByText("Beta")).toBeNull();
  expect(screen.getByRole("option", {name:"各组参照记录（3 行）"})).toBeTruthy();
  expect(screen.queryByRole("button", {name:/图中参照范围外/})).toBeNull();
  expect(screen.getByText("图中参照范围外 1 行")).toBeTruthy();
  expect(screen.getByRole("option", {name:"图中参照范围外（1 行）"})).toBeTruthy();
  fireEvent.change(selector,{target:{value:"outside"}});
  expect(screen.getByText("not observed")).toBeTruthy();
  expect(screen.getAllByRole("checkbox")).toHaveLength(1);
  expect(onReference).toHaveBeenLastCalledWith({kind:"code",run_id:"survey",artifact_name:"sample.csv",row_indices:[1]});
  fireEvent.click(screen.getByRole("button",{name:"全部列"}));
  expect(screen.getByRole("columnheader",{name:"language_id"})).toBeTruthy();
  expect(screen.getByRole("button",{name:"查看第 2 条原行"})).toBeTruthy();
  fireEvent.change(selector,{target:{value:"union"}});
  expect(screen.getByText(/同一原表行只列一次/)).toBeTruthy();
  expect(screen.queryByText("Beta")).toBeNull();
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({row_indices:[0,2,3]}));
  rerender(<NativeSourceTable {...props} member={{...member,key:"B",rows:[3]}}/>);
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({row_indices:[3]}));
  rerender(<NativeSourceTable {...props} member={member}/>);
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({row_indices:[0,2]}));
  expect(read).toHaveBeenCalledTimes(1);
});

it("limits secondary sources to the mark's declared rows and does not offer them as the population", async () => {
  vi.spyOn(codeApi,"read").mockImplementation(async (_study, run) => ({
    artifacts:[{name:run==="other"?"rows.csv":"plot.csv",url:"/"+run}],
  } as Awaited<ReturnType<typeof codeApi.read>>));
  vi.spyOn(codeApi,"text").mockImplementation(async url=>url==="/other"
    ? "glottocode,name\na,Alpha\nb,Beta" : "label,value\nAll,48");
  const onReference = vi.fn();
  render(<NativeSourceTable expanded researchId="study" runId="chart" name="plot.csv" rowIndices={[0]}
    unavailable="图中未记录逐项成员。" onReference={onReference}
    related={[{runId:"other",name:"rows.csv",rows:[1]}]} />);
  await screen.findByText("All");
  fireEvent.change(screen.getByLabelText("核对的数表"),{target:{value:"related:0"}});
  await screen.findByText("Beta");
  expect(screen.queryByText("Alpha")).toBeNull();
  expect(screen.queryByRole("button",{name:/探索.*分布/})).toBeNull();
  expect(onReference).toHaveBeenLastCalledWith({kind:"code",run_id:"other",artifact_name:"rows.csv",row_indices:[1]});
});

it("shows a verified zero numerator without fetching, attaching or dragging any table records", () => {
  const read = vi.spyOn(codeApi, "read");
  const onReference = vi.fn();
  render(<NativeSourceTable researchId="study" runId="figure" name="rates.csv" rowIndices={[4]}
    onReference={onReference}
    member={{key:"empty",runId:"original",name:"people.csv",rows:[],scopeLabel:"分子"}} />);
  const button = screen.getByRole("button", {name:"查看分子（0 条）"});
  expect(button.draggable).toBe(false);
  fireEvent.click(button);
  expect(screen.getByText("该范围有 0 条成员记录。")).toBeTruthy();
  expect(read).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", {name:/^引用/})).toBeNull();
  expect(onReference).toHaveBeenLastCalledWith(null);
});

it("keeps a scoped member reference identical for discussion clicks and drags across scope changes", async () => {
  const props = {researchId:"study",runId:"chart",name:"rates.csv",rowIndices:[0]};
  const member = {key:"numerator",runId:"subjects",name:"raw.csv",rows:[1],scopeLabel:"分子"};
  const {rerender} = render(<NativeSourceTable {...props} member={member} />);
  for (const scope of [member,{...member,key:"denominator",rows:[1,4],scopeLabel:"完整分母"}]) {
    rerender(<NativeSourceTable {...props} member={scope} />);
    const received = vi.fn();
    window.addEventListener(RESEARCH_ATTACHMENT_EVENT,received,{once:true});
    fireEvent.click(screen.getByRole("button",{name:`引用全部 ${scope.rows.length} 条`}));
    const transfer = new Map<string,string>();
    fireEvent.dragStart(screen.getByRole("button",{name:`查看${scope.scopeLabel}（${scope.rows.length} 条）`}), {
      dataTransfer:{setData:(type:string, data:string)=>transfer.set(type,data)},
    });
    const expected = {researchId:"study",references:[{kind:"code",run_id:"subjects",artifact_name:"raw.csv",row_indices:scope.rows}]};
    expect(received.mock.calls[0][0].detail).toEqual(expected);
    expect(readResearchElementsDrop({types:[...transfer.keys()],getData:type=>transfer.get(type) ?? ""})).toEqual(expected);
  }
});

it("keeps an empty calculation input distinct from the plotted records and the same file in another run", async () => {
  const read = vi.spyOn(codeApi, "read").mockResolvedValue({
    artifacts: [{name:"rates.csv", url:"/rates"}],
  } as Awaited<ReturnType<typeof codeApi.read>>);
  vi.spyOn(codeApi, "text").mockResolvedValue("category,count\nA,0");
  const onReference = vi.fn();
  render(<NativeSourceTable expanded researchId="study" runId="run" name="rates.csv" rowIndices={[0]}
    onReference={onReference} related={[
      {calculation:true,runId:"first",name:"rows.csv",rows:[]},
      {calculation:true,runId:"second",name:"rows.csv",rows:[1]},
    ]} />);
  await screen.findByText("A");
  const choice = screen.getByRole("option", {name:/计算原行.*rows.csv（0 条）.*first/}) as HTMLOptionElement;
  fireEvent.change(screen.getByLabelText("核对的数表"), {target:{value:choice.value}});
  expect(screen.getByText("该范围有 0 条原行。")).toBeTruthy();
  expect(screen.queryByRole("button", {name:/^引用/})).toBeNull();
  expect(onReference).toHaveBeenLastCalledWith(null);
  expect(read).toHaveBeenCalledTimes(1);
});

it("switches linked columns in the same file without borrowing rows or reordering the linked positions", async () => {
  vi.spyOn(codeApi, "read").mockResolvedValue({
    artifacts:[{name:"plot.csv",url:"/plot"},{name:"people.csv",url:"/people"}],
  } as Awaited<ReturnType<typeof codeApi.read>>);
  vi.spyOn(codeApi, "text").mockImplementation(async url => url === "/plot" ? "group,count\nA,2" : "name\nAlpha\nBeta\nGamma");
  const onReference = vi.fn();
  const file = {name:"people.csv",runId:"run",calculation:true};
  const {container} = render(<NativeSourceTable researchId="study" runId="run" name="plot.csv"
    rowIndices={[0]} expanded onReference={onReference} related={[
      {...file,sourceRowsColumn:"left",rows:[2,0]}, {...file,sourceRowsColumn:"right",rows:[1,2]},
    ]}/>);
  await screen.findByText("A");
  for (const [column,rows] of [["left",[2,0]],["right",[1,2]]] as const) {
    const option = screen.getByRole("option",{name:new RegExp(column)}) as HTMLOptionElement;
    fireEvent.change(screen.getByLabelText("核对的数表"),{target:{value:option.value}});
    await waitFor(()=>expect([...container.querySelectorAll("tbody tr")].map(row=>Number(row.getAttribute("data-row-index")))).toEqual(rows));
    expect(onReference.mock.lastCall?.[0]).toMatchObject({artifact_name:"people.csv",row_indices:rows});
  }
});
