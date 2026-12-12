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
