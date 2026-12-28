// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { codeApi, type CodeArtifact } from "../../shared/api/code";
import { NativeChartEditor } from "./NativeChartEditor";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
it("places save and cancel before a long preview and dismisses on Escape outside composition", () => {
  const close = vi.fn(), saved = vi.fn();
  render(<NativeChartEditor researchId="r" runId="run" columns={["c","y"]} rows={[["A","3"]]}
    initial={{title:"甲", description:"", primary:false, chart:{kind:"bar",x:"c", y:"y",show_legend:false,source:{artifact_name:"src.csv"}}}}
    onSaved={saved} close={close} renderPreview={() => <div>长图预览</div>}/>);
  const preview = screen.getByText("长图预览");
  for (const name of ["保存图形", "取消"]) {
    const button = screen.getByRole("button", { name });
    expect(button.compareDocumentPosition(preview) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  }
  fireEvent.keyDown(preview, { key: "Escape", isComposing: true });
  expect(close).not.toHaveBeenCalled();
  fireEvent.keyDown(preview, { key: "Escape" });
  expect(close).toHaveBeenCalledOnce();
  expect(saved).not.toHaveBeenCalled();
});

it("confirms the exact failed operation, then saves the current title as a distinct revision", async () => {
  const a = {name:"a.view.json"} as CodeArtifact;
  const b = {name:"b.view.json"} as CodeArtifact;
  let resume!: (value: CodeArtifact) => void;
  const save = vi.spyOn(codeApi,"saveChart").mockRejectedValueOnce(new TypeError("disconnect"))
    .mockImplementationOnce(() => new Promise(resolve => { resume = resolve; }))
    .mockResolvedValueOnce(b);
  const show = vi.fn(), close = vi.fn(), saved = vi.fn(async () => show);
  render(<NativeChartEditor researchId="research" runId="run" columns={["c","y"]} rows={[["A","3"]]}
    initial={{title:"甲", description:"", primary:false, chart:{kind:"bar",x:"c", y:"y",show_legend:false,source:{artifact_name:"src.csv"}}}}
    onSaved={saved} close={close} renderPreview={() => null}/>);
  fireEvent.click(screen.getByText("文字标注"));
  fireEvent.click(screen.getByText("保存图形"));
  fireEvent.click(await screen.findByText("核对上次保存"));
  fireEvent.change(screen.getByLabelText("图形标题"),{target:{value:"乙"}});
  resume(a);
  await screen.findByText(/已保存「甲」，当前修改尚未保存/);
  expect((screen.getByLabelText("图形标题") as HTMLInputElement).value).toBe("乙");
  expect(close).not.toHaveBeenCalled();
  expect(show).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("保存图形"));
  await waitFor(() => expect(show).toHaveBeenCalledTimes(1));
  expect(save.mock.calls[0]).toEqual(save.mock.calls[1]);
  expect(save.mock.calls[2][2].operation_id).not.toBe(save.mock.calls[0][2].operation_id);
  expect(save.mock.calls[2][2]).toMatchObject({title:"乙",replaces:{run_id:"run",artifact_name:a.name}});
});
it.each([false, true])(
  "saves chart settings and resets category identity only for a new group column (%s)",
  async (changeGroup) => {
    const artifact = {
      name: "new.view.json",
      origin: "authored_view",
    } as CodeArtifact;
    const save = vi.spyOn(codeApi, "saveChart").mockResolvedValue(artifact);
    const saved = vi.fn();
    render(
      <NativeChartEditor
        researchId="study"
        runId="saved-run"
        columns={["category", "value", "group"]}
        rows={[
          ["B", "2", "two"],
          ["A", "3", "one"],
        ]}
        initial={{
          title: "Original",
          description: "",
          primary: false,
          chart: {
            show_legend: true,
            kind: "bar",
            source: { run_id: "saved-run", artifact_name: "data.csv" },
            x: "category",
            y: "value",
            group: "group",
            color_namespace: "catalog:variable",
            group_keys: { one: "原编码" },
          },
          selections: [],
          replaces: {
            run_id: "saved-run",
            artifact_name: "original.view.json",
          },
        }}
        onSaved={saved}
        close={vi.fn()}
        renderPreview={() => null}
      />,
    );
    if (changeGroup)
      fireEvent.change(screen.getByLabelText("分组列"), {
        target: { value: "value" },
      });
    fireEvent.click(screen.getByRole("button", { name: "顺序与图例" }));
    fireEvent.click(screen.getByRole("button", { name: "上移 A" }));
    fireEvent.change(screen.getByLabelText("A"), { target: { value: "甲" } });
    fireEvent.click(screen.getByLabelText("显示图例"));
    fireEvent.click(screen.getByRole("button", { name: "保存图形" }));
    await waitFor(() => expect(saved).toHaveBeenCalledWith(artifact));
    expect(save).toHaveBeenCalledWith(
      "study",
      "saved-run",
      expect.objectContaining({
        chart: expect.objectContaining({
          category_order: ["A", "B"],
          category_labels: { A: "甲" },
          group: changeGroup ? "value" : "group",
          color_namespace: changeGroup ? "" : "catalog:variable",
          group_keys: changeGroup ? {} : { one: "原编码" },
          show_legend: false,
          source: { run_id: "saved-run", artifact_name: "data.csv" },
        }),
        replaces: { run_id: "saved-run", artifact_name: "original.view.json" },
      }),
    );
    expect(save.mock.calls[0][2]).not.toHaveProperty("rows");
  },
);

it("writes an explicit category scatter from original codes and key columns", async () => {
  const saved = vi.fn();
  const save = vi.spyOn(codeApi, "saveChart").mockResolvedValue({name: "new.view.json"} as CodeArtifact);
  render(
    <NativeChartEditor
      researchId="study"
      runId="run"
      columns={["code", "value", "key"]}
      rows={[["49A-9", "1", "wals:one"], ["49A-6", "2", "wals:two"]]}
      initial={{
        title: "原图",
        description: "",
        primary: false,
        chart: {kind: "scatter", source: {artifact_name: "table.csv"}, x: "value", y: "value", show_legend: false},
      }}
      onSaved={saved}
      close={vi.fn()}
      renderPreview={() => null}
    />,
  );
  fireEvent.change(screen.getByLabelText("横轴类型"), {target: {value: "category"}});
  fireEvent.change(screen.getByLabelText("横轴列"), {target: {value: "code"}});
  fireEvent.change(screen.getByLabelText("原始对象键"), {target: {value: "key"}});
  fireEvent.change(screen.getByLabelText("类别内抖动"), {target: {value: "0.16"}});
  fireEvent.click(screen.getByRole("button", {name: "顺序与图例"}));
  fireEvent.click(screen.getByRole("button", {name: "上移 49A-6"}));
  fireEvent.change(screen.getByLabelText("49A-6"), {target: {value: "6–7 格"}});
  fireEvent.click(screen.getByRole("button", {name: "保存图形"}));
  await waitFor(() => expect(saved).toHaveBeenCalledOnce());
  expect(save.mock.calls[0][2].chart).toMatchObject({
    x: "code", x_scale: "category", category_order: ["49A-6", "49A-9"],
    category_labels: {"49A-6": "6–7 格"}, point_key: "key", x_jitter: 0.16,
  });
});

it("keeps record anchors but drops the old rate and comparisons when changing the y column", async () => {
  const save = vi.spyOn(codeApi, "saveChart").mockResolvedValue({name:"new.view.json"} as CodeArtifact);
  const plot = {artifact_name:"plot.csv",row_indices:[1]};
  const members = {artifact_name:"people.csv",member_unit:"语言",sample_members:true,row_indices:[1,2]};
  const link = {source_rows_column:"positions",member_unit:"语言"};
  const domain = [{visualization_id:"v",keys:["wals:abc"]}];
  render(<NativeChartEditor researchId="study" runId="run" columns={["group","rate","total","cases"]}
    rows={[["A","0.75","4","3"],["B","0.25","8","2"]]} initial={{
      title:"比例",description:"",primary:false,
      chart:{kind:"bar",show_legend:false,source:{artifact_name:"plot.csv"},x:"group",y:"rate",
        measure:{unit:"fraction",decimals:2},y_label:"前置比例",row_unit:"组",
        category_labels:{A:"A（3/4）"},group_labels:{A:"3/4"},numerator_columns:["cases"],denominator_columns:["total"],
        member_links:[link,{...link,source_rows_column:"eligible",member_role:"denominator"}]},
      selections:[{id:"B",label:"B",unit:"组",members:domain,sources:[
        plot,members,{...members,member_role:"numerator",row_indices:[1]},
        {...members,member_role:"denominator"},{...members,member_role:"excluded",row_indices:[9]},
      ]}],
      comparison_refs:[{record_id:"old",comparison_index:0}],
    }} onSaved={vi.fn()} close={vi.fn()} renderPreview={()=>null}/>);
  fireEvent.change(screen.getByLabelText("纵轴列"), {target:{value:"total"}});
  expect(screen.getByRole("status").textContent).toContain("分子和分母不会沿用");
  fireEvent.click(screen.getByText("保存图形"));
  await waitFor(()=>expect(save).toHaveBeenCalledTimes(1));
  expect(save.mock.calls[0][2]).toMatchObject({
    chart:{x:"group",y:"total",measure:null,y_label:null,contributions:null,member_links:[link],
      category_labels:{},group_labels:{},numerator_columns:[],denominator_columns:[],row_unit:"组"},
    selections:[{id:"B",members:domain,sources:[plot,members]}],key_comparisons:[],comparison_refs:[],
  });
});
