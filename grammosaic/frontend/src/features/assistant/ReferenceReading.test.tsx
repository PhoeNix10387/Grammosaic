// @vitest-environment jsdom
HTMLDialogElement.prototype.showModal = function () { this.open = true; };
HTMLDialogElement.prototype.close = function () { this.open = false; };
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  PendingReferenceReading,
  ReferenceReading,
  type ReferenceSnapshot,
} from "./ReferenceReading";
import { codeApi, type CodeRun } from "../../shared/api/code";
import type { VisualizationReference } from "../../shared/api/visualizations";
import { workspaceApi } from "../../shared/api/workspace";
import { fileTitle } from "../files/discussionFiles";
import { isResearchReference } from "../../shared/ResearchElement";
import * as client from "../../shared/api/client";
import { ReplyReading } from "./ReplyReading";
vi.mock("../samples/LazyDomainVisualization", () => ({
  DomainVisualizationReading: ({
    id,
    opening,
  }: {
    id: string;
    opening: VisualizationReference;
  }) => (
    <div data-selection={JSON.stringify(opening)}>
      原图 {id} · {opening.reading} · {opening.object_keys?.join(",")}
    </div>
  ),
}));
vi.mock("../../shared/api/workspace", () => ({
  workspaceApi: { readReference: vi.fn(), variableDefinition: vi.fn() },
}));
vi.mock("../code/CodeRunsPanel", () => ({
  CodeRunReading: ({
    run,
    artifactName,
    rowIndices,
    selectionIds,
    memberFocus,
  }: {
    run: CodeRun;
    artifactName: string;
    rowIndices?: number[];
    selectionIds?: string[];
    memberFocus?: unknown;
  }) => (
    <output aria-label="原计算定位">
      {JSON.stringify({ id: run.id, artifactName, rowIndices, selectionIds, memberFocus })}
    </output>
  ),
  CodeSelectionSource: () => null,
}));
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

it("opens the cited utterance and its original evidence only in the owning study", () => {
  const openMessage = vi.fn();
  const reader = {research:"r", tasks:[], openTable:vi.fn(), openTarget:vi.fn(), openMessage};
  const show = (research: string) => (
    <ReplyReading.Provider value={reader}>
      <ReferenceReading research={research} snapshot={{
        kind:"activity", request:{kind:"activity",source:{kind:"message",id:"104"},excerpt:"英语改为「无」"},
        value:{changes_scope:false, original_message:{event_id:104,data:{text:"按论文英语改为「无」。"}}},
      }} />
    </ReplyReading.Provider>
  );
  const {rerender} = render(show("r"));
  expect(screen.getByText("英语改为「无」")).toBeTruthy();
  fireEvent.click(screen.getByText("查看整条原话"));
  expect(screen.getByText("按论文英语改为「无」。")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name:"查看当时的讨论"}));
  expect(openMessage).toHaveBeenCalledExactlyOnceWith("104");
  rerender(show("elsewhere"));
  expect(screen.queryByRole("button", {name:"查看当时的讨论"})).toBeNull();
});

it("opens just the suggested upload cell with its original row in one read", async () => {
  const original = {
    id: "copy2", filename: "classes.csv", sha256: "3".repeat(64),
    purpose: "data" as const, media_type: "text/csv", size: 2048,
    created_at: "2026-12-22T01:02:03Z", readable: true,
  };
  const request = {
    kind: "upload" as const, file_id: original.id, sha256: original.sha256,
    row_indices: [100], column: "Note",
  };
  const copies = [{ ...original, id: "copy1" }, original];
  expect(fileTitle(original, copies, request)).toBe("classes.csv　第 2 份　第 102 行　Note");
  expect(isResearchReference(request)).toBe(true);
  expect(isResearchReference({ ...request, row_indices: null })).toBe(false);
  expect(isResearchReference({ ...request, row_indices: [100, 100] })).toBe(false);
  expect(isResearchReference({ ...request, sheet: "other" })).toBe(false);
  const read = vi.spyOn(client, "request").mockResolvedValue({
    original: { table: {columns: ["Class", "Note"], row_indices: [100], rows: [["A", "uncertain"]]} },
  });
  render(<PendingReferenceReading research="study" reference={request} />);
  expect((await screen.findByText("uncertain")).dataset.focus).toBe("true");
  expect(screen.getByRole("rowheader", { name: "102" })).toBeTruthy();
  expect(read).toHaveBeenCalledOnce();
  expect(JSON.parse(read.mock.calls[0][1]?.body as string)).toEqual({
    kind: "upload", id: "copy2", version: original.sha256, row_indices: [100], column: "Note",
  });
  expect(workspaceApi.readReference).not.toHaveBeenCalled();
});

it("reads the frozen research relationship in words without refetching current work", () => {
  render(
    <ReferenceReading
      research="study"
      snapshot={{
        kind: "research_path",
        request: { kind: "research_path", edge_id: "edge-original" },
        value: {
          research_id: "study",
          activities: [],
          node: null,
          edge: {
            id: "edge-original",
            source: "work-original",
            target: "finding-original",
            kind: "basis",
            label: "支持判断",
            reason: "当时样本支持稀疏",
          },
          nodes: [
            {
              id: "work-original",
              kind: "work",
              role: "analysis",
              title: "类别比较",
              summary: "原分析",
              status: "ready",
            },
            {
              id: "finding-original",
              kind: "finding",
              role: "finding",
              title: "需要核对",
              summary: "原判断",
              status: "saved",
            },
          ],
          edges: [
            {
              id: "edge-original",
              source: "work-original",
              target: "finding-original",
              kind: "basis",
              label: "支持判断",
              reason: "当时样本支持稀疏",
            },
          ],
        },
      }}
    />,
  );
  expect(screen.getByText(/当时样本支持稀疏/)).toBeTruthy();
  expect(screen.getByText("类别比较")).toBeTruthy();
  expect(screen.queryByText(/work-original/)).toBeNull();
  expect(workspaceApi.readReference).not.toHaveBeenCalled();
});
const exploration = (variables = ["Y", "X"]): Extract<ReferenceSnapshot, { kind: "exploration" }> => {
  const names: Record<string, string> = { Y: "语序", X: "生计", old: "原变量" };
  const query = { variables: variables.map(id => "material-" + id), offset: 0, limit: 20 };
  return {
    kind: "exploration",
    read_query: {
      ...query,
      input_materials: variables.map((id, index) => ({
        id: query.variables[index],
        name: names[id],
        adoption: { id: query.variables[index], digest: "a".repeat(64) },
        measurement: { id, sha256: "original" },
        scope: { kind: "language", family_roots: ["语系甲"] },
      })),
    },
    request: { kind: "exploration", query },
    value: { variables, family_roots: ["语系甲"], offset: 0, limit: 20 },
  };
};
it("reads a pending original only when its reader mounts, with the exact attachment", async () => {
  vi.mocked(workspaceApi.readReference).mockResolvedValue(exploration());
  const reference = exploration().request;
  render(
    <PendingReferenceReading
      research="r"
      reference={reference}
      variableNames={{ Y: "语序", X: "生计" }}
    />,
  );
  await screen.findByRole("button", { name: "语序" });
  expect(workspaceApi.readReference).toHaveBeenCalledWith(
    "r",
    reference,
    expect.any(AbortSignal),
  );
  expect(screen.getAllByText("语系：语系甲")).toHaveLength(2);
});
it("keeps submitted variable content from its snapshot and opens the original definition", () => {
  vi.mocked(workspaceApi.variableDefinition).mockResolvedValue({
    status: "unverified", original: null, current: null, current_measurement: null,
  });
  render(
    <ReferenceReading
      research="r"
      snapshot={exploration(["old"])}
      variableNames={{ old: "原变量", new: "今天变量" }}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "原变量" }));
  expect(workspaceApi.variableDefinition).toHaveBeenCalledWith("r", {
    measurement: { id: "old", sha256: "original" }, adoption: { id: "material-old", digest: "a".repeat(64) },
  }, expect.any(AbortSignal));
  expect(screen.queryByText("今天变量")).toBeNull();
  expect(workspaceApi.readReference).not.toHaveBeenCalled();
});
it("shows read failures rather than an empty original", async () => {
  vi.mocked(workspaceApi.readReference).mockRejectedValue(
    new Error("原对象已不可读"),
  );
  render(
    <PendingReferenceReading
      research="r"
      reference={exploration().request}
      onExplore={vi.fn()}
    />,
  );
  await waitFor(() =>
    expect(screen.getByRole("alert").textContent).toContain("原对象已不可读"),
  );
  expect(screen.queryByRole("button", { name: "在工作区查看" })).toBeNull();
});
it("distinguishes an empty included scope from an unrestricted query", () => {
  const snapshot = exploration();
  snapshot.read_query.input_materials![0].scope = { kind: "language", family_roots: [] };
  render(<ReferenceReading research="r" snapshot={snapshot} />);
  expect(screen.getByText("语系：未纳入任何范围")).toBeTruthy();
  expect(screen.queryByText("语系：全部语系")).toBeNull();
});
it("uses the existing variable definition entry without resolving an attachment", () => {
  const openCard = vi.fn();
  render(
    <PendingReferenceReading
      research="r"
      reference={{
        kind: "variable",
        measurement: { id: "original", sha256: "sha" },
      }}
      variableNames={{ "original@sha": "原变量" }}
      openCard={openCard}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "查看变量定义" }));
  expect(openCard).toHaveBeenCalledWith({ id: "original", sha256: "sha" });
  expect(workspaceApi.readReference).not.toHaveBeenCalled();
});
it("opens the attached paper by its saved document and does not claim unread bibliography as text", () => {
  const openSource = vi.fn();
  const snapshot: ReferenceSnapshot = {
    kind: "literature",
    request: {
      kind: "literature",
      work_id: "paper",
      release: "original-release",
    },
    value: {
      work_id: "paper",
      origin: "library",
      release: "original-release",
      document_id: "original-document",
      title: "A saved paper",
      authors: [{ literal: "Research Group" }],
      year: 2024,
      doi: "10.example/saved",
      file_sha256: "source",
      readable: true,
    },
  };
  const view = render(
    <ReferenceReading
      research="r"
      snapshot={snapshot}
      openSource={openSource}
    />,
  );
  expect(screen.getByText("Research Group")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "阅读全文" }));
  expect(openSource).toHaveBeenCalledExactlyOnceWith({
    document_id: "original-document",
    release: "original-release",
  });
  view.rerender(
    <ReferenceReading
      research="r"
      snapshot={{
        ...snapshot,
        value: { ...snapshot.value, readable: false, document_id: null },
      }}
      openSource={openSource}
    />,
  );
  expect(screen.queryByRole("button", { name: "阅读全文" })).toBeNull();
  expect(screen.getByText("仅书目信息，未提供可读全文。")).toBeTruthy();
  expect(workspaceApi.readReference).not.toHaveBeenCalled();
});
it("reads only saved selected originals and distinguishes query coverage", () => {
  const snapshot = {
    ...exploration(),
    request: { ...exploration().request, object_keys: ["original-a"] },
    members: {
      coverage_scope: "query",
      read_assets_id: "source",
      object_keys: ["original-a"],
      variables: [],
      observations: [
        {
          name: "原语言甲",
          object_key: "original-a",
          variable_id: "Y",
          value: "事件甲",
          raw_value: "原编码甲",
          status: "no_observation",
        },
      ],
    },
  } as unknown as ReferenceSnapshot;
  render(
    <ReferenceReading
      research="r"
      snapshot={snapshot}
      variableNames={{ Y: "事件变量" }}
    />,
  );
  expect(screen.getByText(/所选原对象 1 个/)).toBeTruthy();
  expect(screen.getByText(/各变量的覆盖数按原查询范围计算/)).toBeTruthy();
  fireEvent.click(screen.getByText("原语言甲"));
  expect(screen.getByText("原取值：原编码甲")).toBeTruthy();
  expect(screen.getByText("测量取值：事件甲")).toBeTruthy();
  expect(screen.getByText("变量：事件变量")).toBeTruthy();
  expect(screen.getByText("状态：无原观察")).toBeTruthy();
  expect(workspaceApi.readReference).not.toHaveBeenCalled();
});
it("keeps source observations readable without dumping technical member envelopes", () => {
  const snapshot = {
    ...exploration(),
    members: {
      object_keys: ["original-a"],
      variables: [],
      observations: [
        {
          name: "原语言甲",
          object_key: "technical-object-key",
          variable_id: "Y",
          raw_value: ["原码甲", "原码乙"],
          raw_code: "code-A",
          status: "usable",
          source: "grambank",
          source_version: "scientific-release",
          family_name: "语系甲",
          raw_record: {
            Feature_ID: "GB001",
            Value: "1",
            Comment: "原来源说明",
          },
        },
      ],
    },
  } as unknown as ReferenceSnapshot;
  const { container } = render(
    <ReferenceReading research="r" snapshot={snapshot} />,
  );
  fireEvent.click(screen.getByText("原语言甲"));
  expect(screen.getByText("原码甲")).toBeTruthy();
  expect(screen.getByText("原码乙")).toBeTruthy();
  expect(container.querySelector("p ul, p dl")).toBeNull();
  expect(screen.getByText("原来源说明")).toBeTruthy();
  expect(screen.getByText("scientific-release")).toBeTruthy();
  expect(screen.queryByText("technical-object-key")).toBeNull();
  expect(screen.queryByText("完整原记录与来源")).toBeNull();
  expect(container.querySelector("pre")).toBeNull();
});

it.each([
  ["区域", "已观察", "未记录"],
  ["纳入概率", "0.731", "0.57"],
])(
  "keeps the original %s values and row numbers readable when calculation details are unavailable",
  async (column, first, second) => {
    vi.spyOn(codeApi, "read").mockRejectedValue(
      new Error("原计算暂时无法访问"),
    );
    const snapshot: Extract<ReferenceSnapshot, { kind: "code" }> = {
      kind: "code",
      request: {
        kind: "code",
        run_id: "saved",
        artifact_name: "scope.csv",
        row_indices: [6, 0],
      },
      value: {
        scope: "selection",
        id: "saved",
        title: "样本核查",
        status: "succeeded",
        artifacts: [],
      },
      selection: {
        columns: ["语言", column],
        row_indices: [6, 0],
        rows: [
          ["甲", first],
          ["乙", second],
        ],
      },
    };
    render(<ReferenceReading research="r" snapshot={snapshot} />);
    expect(await screen.findByText(/原计算暂时无法访问/)).toBeTruthy();
    const table = within(
      screen.getByRole("table", { name: "讨论时保存的记录" }),
    );
    expect(table.getAllByRole("rowheader").map((th) => th.textContent)).toEqual(
      ["7", "1"],
    );
    expect(table.getByRole("columnheader", { name: column })).toBeTruthy();
    expect(table.getByText(first).closest("tr")?.textContent).toContain("甲");
    expect(table.getByText(second).closest("tr")?.textContent).toContain("乙");
  },
);
it("reads the submitted processing draft both as an attachment and as the original viewing", async () => {
  const material = {
    id: "material-old",
    name: "发送时的名字",
    measurement: { id: "X", sha256: "original" },
    adoption: { id: "material-old", digest: "a".repeat(64) },
    scope: { kind: "society" as const, society_areas: ["原范围"] },
  };
  const draft = {
    variables: [material],
    focus: { variable_ids: [material.id], sample_variables: null },
    transform_draft: null,
  };
  const snapshot: ReferenceSnapshot = {
    kind: "processing_draft",
    request: { kind: "processing_draft", draft },
    read_query: {
      variables: [material.id],
      input_materials: [material],
      offset: 0,
      limit: 100,
    },
  };
  const onExplore = vi.fn();
  const view = render(
    <ReferenceReading research="r" snapshot={snapshot} onExplore={onExplore} />,
  );
  expect(screen.getByText("描述材料：发送时的名字")).toBeTruthy();
  expect(screen.getByText("共同样本：发送时的名字")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /查看发送时的数据/ }));
  expect(onExplore).toHaveBeenCalledExactlyOnceWith({
    kind: "exploration",
    query: snapshot.read_query,
  });
  view.rerender(
    <ReferenceReading
      research="r"
      snapshot={{ ...snapshot, read_query: null }}
      onExplore={onExplore}
    />,
  );
  expect(screen.queryByRole("button", { name: /查看发送时的数据/ })).toBeNull();
  expect(screen.getByText("社会地区：原范围")).toBeTruthy();
  expect(screen.getByText(/发送时的草稿/)).toBeTruthy();
  expect(workspaceApi.readReference).not.toHaveBeenCalled();
  onExplore.mockClear();
  vi.mocked(workspaceApi.readReference).mockResolvedValue(snapshot);
  view.rerender(
    <PendingReferenceReading retained research="r" reference={snapshot.request} onExplore={onExplore} />,
  );
  fireEvent.click(await screen.findByRole("button", { name: /查看发送时的数据/ }));
  expect(onExplore).toHaveBeenLastCalledWith({
    kind: "exploration", query: snapshot.read_query,
  });
});

it("restores the saved domain reading and exact original keys", () => {
  render(
    <ReferenceReading
      research="r"
      snapshot={{
        kind: "visualization",
        request: {
          kind: "visualization",
          visualization_id: "old",
          selection_label: "Austronesian · 2 种语言",
          reading: "missing",
          selection_mode: "compare",
          site_indices: [5, 3],
          object_keys: ["source:A", "source:B"],
        },
        value: {
          id: "old",
          research_id: "r",
          created_at: "now",
          title: "原缺失图",
          material_ids: [],
          view: "map",
          color_variable_id: null,
          replaces: null,
        },
        materials: [],
        sample: {},
        members: null,
      }}
    />,
  );
  expect(
    screen.getByRole("heading", { name: "Austronesian · 2 种语言" }),
  ).toBeTruthy();
  const figure = screen.getByText("原图 old · missing · source:A,source:B");
  expect(JSON.parse(figure.dataset.selection!)).toMatchObject({
    selection_mode: "compare", site_indices: [5, 3], selection_label: "Austronesian · 2 种语言",
  });
});

it("restores the cited member scope and keeps repeated languages on separate original rows", async () => {
  const source = {run_id:"members",artifact_name:"contributions.csv"};
  const member_focus = {...source, role:"remainder" as const, row_indices:[8,11], reference_rows:[3,8,11]};
  const snapshot: Extract<ReferenceSnapshot,{kind:"code"}> = {
    kind:"code",
    request:{kind:"code", run_id:"first",artifact_name:"check.view.json",selection_ids:["a","b"],member_focus},
    value:{scope:"selection",id:"first",title:"分组比例",status:"succeeded",artifacts:[]},
    visual_selection:{title:"分组比例",items:["a","b"].map((id,i) => {
      const row_indices = i ? [11] : [3,8];
      return {id,label:id,unit:"语言",sources:[{
        sample_members:true, member_role:"denominator", reference:{...source,kind:"code",row_indices},
        selection:{columns:["语言","组别"], row_indices, rows:i ? [["L","B"]] : [["M","A"],["L","A"]]},
      }]};
    })},
  };
  vi.spyOn(codeApi,"read").mockResolvedValue({id:"first"} as CodeRun);
  render(<ReferenceReading research="study" snapshot={snapshot} />);
  expect(screen.getByRole("heading", {name:"其余记录 2 行，参照 3 行"})).toBeTruthy();
  fireEvent.click(screen.getByText("查看参照范围的原始记录"));
  const focused = within(screen.getByRole("region",{name:"随问题带入的名单"}));
  const saved = focused.getAllByRole("table",{name:"讨论时保存的记录"});
  expect(within(saved[0]).getAllByRole("cell",{name:"L"})).toHaveLength(2);
  expect(within(saved[1]).getByRole("cell",{name:"M"})).toBeTruthy();
  expect(within(saved[0]).queryByRole("cell",{name:"M"})).toBeNull();
  expect(JSON.parse((await screen.findByLabelText("原计算定位")).textContent!)).toMatchObject({
    selectionIds:["a","b"], memberFocus:member_focus,
  });
});

it("restores uploaded members from the saved version and requests exact original rows only on demand", async () => {
  const upload={file_id:"survey",filename:"sample.tsv",sha256:"a".repeat(64)};
  const other={...upload,sha256:"b".repeat(64)};
  const member_focus={upload,role:"records" as const,row_indices:[0],reference_rows:[0,9]};
  const snapshot: Extract<ReferenceSnapshot,{kind:"code"}> = {
    kind:"code",
    request:{kind:"code",run_id:"figure",artifact_name:"rates.view.json",selection_ids:["x"],member_focus},
    value:{scope:"selection",id:"figure",title:"比例",status:"succeeded",artifacts:[]},
    visual_selection:{title:"比例",items:[{id:"x",label:"一组",unit:"语言",sources:[upload,other].map((file,i)=>({
      sample_members:true,member_role:"denominator",reference:{kind:"upload",upload:file,row_indices:[0,9]},
      selection:{columns:["语言"],row_indices:[0,9],rows:[[i ? "同名异版" : "当时所选"],["参照"]]},
    }))}]},
  };
  vi.spyOn(codeApi,"read").mockResolvedValue({id:"figure"} as CodeRun);
  const read=vi.spyOn(client,"request").mockResolvedValue({
    original:{table:{columns:["语言"],row_indices:[0,9],rows:[["原件读回"],["参照"]]}},
  });
  render(<ReferenceReading research="study" snapshot={snapshot}/>);
  const saved=within(screen.getByRole("region",{name:"随问题带入的名单"}));
  expect(saved.getByRole("heading",{name:"原表第 2 行，参照 2 行"})).toBeTruthy();
  expect(saved.queryByText("同名异版")).toBeNull();
  fireEvent.click(saved.getByText("查看参照范围的原始记录"));
  expect(saved.getAllByRole("cell",{name:"当时所选"})).toHaveLength(2);
  expect(saved.getByRole("rowheader",{name:"11"})).toBeTruthy();
  expect(JSON.parse((await screen.findByLabelText("原计算定位")).textContent!).memberFocus).toEqual(member_focus);
  expect(read).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("所选对象与原始记录来源"));
  fireEvent.click(screen.getAllByText(/组内全部 2 条/)[0]);
  fireEvent.click(screen.getByText(/打开上传原件.*aaaaaaaa/));
  await screen.findByText("原件读回");
  expect(read).toHaveBeenCalledOnce();
  expect(JSON.parse(String(read.mock.calls[0][1]?.body))).toEqual({
    kind:"upload",id:"survey",version:upload.sha256,row_indices:[0,9],
  });
});

it.each(["family:Atlantic-Congo", "contrast:c:a", "pca:3", "region:asia"])(
  "keeps the selected mark %s and its original saved reading when a calculation is inspected",
  async (key) => {
    const snapshot: Extract<ReferenceSnapshot, { kind: "code" }> = {
      kind: "code",
      request: {
        kind: "code",
        run_id: "first",
        artifact_name: "check.view.json",
        selection_ids: [key],
      },
      value: {
        scope: "selection",
        id: "first",
        title: "预测检查",
        status: "succeeded",
        artifacts: [],
      },
    };
    const original = vi
      .spyOn(codeApi, "read")
      .mockResolvedValue({ id: "first" } as CodeRun);
    render(<ReferenceReading research="study" snapshot={snapshot} />);
    const position = await screen.findByLabelText("原计算定位");
    expect(JSON.parse(position.textContent!)).toEqual({
      id: "first",
      artifactName: "check.view.json",
      selectionIds: [key],
    });
    expect(original).toHaveBeenCalledWith(
      "study",
      "first",
      expect.any(AbortSignal),
    );
    expect(workspaceApi.readReference).not.toHaveBeenCalled();
  },
);
const parallelSnapshot = (): Extract<
  ReferenceSnapshot,
  { kind: "exploration" }
> =>
  ({
    kind: "exploration",
    request: {
      kind: "exploration",
      query: { variables: ["original:A", "original:B"], offset: 0, limit: 20 },
      reading: {
        view: "map",
        variable_id: "source:Y",
        column_id: "original:B",
      },
      coverage: {
        dimension: "family",
        group_key: "family",
        variable_id: "source:Y",
        column_id: "original:B",
        status: "usable",
      },
      object_keys: ["language:original"],
    },
    read_query: {
      variables: ["original:A", "original:B"],
      sample_variables: ["original:A", "original:B"],
      offset: 0,
      limit: 20,
      input_materials: [
        {
          id: "original:A",
          adoption: { id: "original:A", digest: "a".repeat(64) },
          name: "原范围解释",
          measurement: { id: "source:Y", sha256: "measurement" },
          scope: {
            kind: "language",
            family_roots: ["family:A"],
            excluded_family_roots: [],
          },
        },
        {
          id: "original:B",
          adoption: { id: "original:B", digest: "b".repeat(64) },
          name: "另一个范围解释",
          included_codes: ["GB059-1"],
          measurement: { id: "source:Y", sha256: "measurement" },
          scope: {
            kind: "language",
            family_roots: ["family:B"],
            excluded_family_roots: [],
          },
        },
      ],
    },
    value: {
      variables: ["source:Y", "source:Y"],
      family_roots: ["combined-union"],
      offset: 0,
      limit: 20,
    },
    members: {
      variables: [],
      object_keys: ["language:original"],
      observations: [
        {
          variable_id: "source:Y",
          column_id: "original:A",
          name: "原语言",
          object_key: "language:original",
          status: "usable",
        },
        {
          variable_id: "source:Y",
          column_id: "original:B",
          name: "原语言",
          object_key: "language:original",
          status: "null_value",
        },
      ],
      coverage: {
        group_label: "原语系",
        selection: {
          dimension: "family",
          group_key: "family",
          variable_id: "source:Y",
          column_id: "original:B",
          status: "usable",
        },
        count: 1,
        unit: "language",
      },
    },
  }) as unknown as Extract<ReferenceSnapshot, { kind: "exploration" }>;

it("reads parallel frozen materials with their own names and scopes and reopens the original column B", () => {
  const snapshot = parallelSnapshot();
  const onExplore = vi.fn();
  vi.mocked(workspaceApi.variableDefinition).mockResolvedValue({
    status: "unverified", original: null, current: null, current_measurement: null,
  });
  render(
    <ReferenceReading
      research="r"
      snapshot={snapshot}
      variableNames={{ "source:Y": "同一来源变量" }}
      onExplore={onExplore}
    />,
  );
  const materials = screen.getByLabelText("讨论时的材料与范围");
  expect(within(materials).getByLabelText("原范围解释").textContent).toContain(
    "语系：family:A",
  );
  expect(
    within(materials).getByLabelText("另一个范围解释").textContent,
  ).toContain("语系：family:B，仅取 GB059-1");
  expect(screen.queryByText(/combined-union/)).toBeNull();
  const members = screen.getByRole("region", { name: "原成员" });
  expect(members.querySelectorAll("details")).toHaveLength(2);
  expect(within(members).getByText("原范围解释")).toBeTruthy();
  expect(within(members).getByText("另一个范围解释")).toBeTruthy();
  expect(screen.getByRole("heading", {
    name: "可用 1 个语言侧对象（原语系，另一个范围解释）",
  })).toBeTruthy();
  // One definition link in the reading and one in the list of original materials.
  expect(screen.getAllByRole("button", { name: "另一个范围解释" })).toHaveLength(2);
  fireEvent.click(
    within(materials).getByRole("button", { name: "另一个范围解释" }),
  );
  expect(workspaceApi.variableDefinition).toHaveBeenCalledExactlyOnceWith("r", {
    measurement: { id: "source:Y", sha256: "measurement" },
    adoption: { id: "original:B", digest: "b".repeat(64) },
  }, expect.any(AbortSignal));
  fireEvent.click(screen.getByRole("button", {name: "关闭窗口"}));
  fireEvent.click(screen.getByRole("button", { name: "在工作区查看" }));
  expect(onExplore).toHaveBeenCalledExactlyOnceWith({
    ...snapshot.request,
    query: snapshot.read_query,
  });
});

it("keeps an unsent material snapshot attached to its current exact source request", async () => {
  const snapshot = parallelSnapshot();
  const onExplore = vi.fn();
  vi.mocked(workspaceApi.readReference).mockResolvedValue(snapshot);
  render(
    <PendingReferenceReading
      research="r"
      reference={snapshot.request}
      onExplore={onExplore}
    />,
  );
  await screen.findByLabelText("讨论时的材料与范围");
  fireEvent.click(screen.getByRole("button", { name: "在工作区查看" }));
  expect(onExplore).toHaveBeenCalledExactlyOnceWith(snapshot.request);
});

it("reopens a material attachment with its saved adoption and scope", () => {
  const onExplore = vi.fn();
  const snapshot: ReferenceSnapshot = {
    kind: "material",
    request: { kind: "material", material_id: "material:original" },
    value: {
      id: "material:original",
      name: "发送时的解释",
      measurement: { id: "source:Y", sha256: "source" },
      adoption: { id: "material:original", digest: "a".repeat(64) },
      scope: { kind: "language", family_roots: ["family:old"] },
    },
    measurement_reading: {},
  };
  render(
    <ReferenceReading research="r" snapshot={snapshot} onExplore={onExplore} />,
  );
  fireEvent.click(screen.getByRole("button", { name: "在工作区查看" }));
  expect(onExplore).toHaveBeenCalledWith({
    kind: "exploration",
    query: {
      variables: ["material:original"],
      input_materials: [snapshot.value],
      offset: 0,
      limit: 100,
    },
  });
});

it("reads a saved web snapshot with its source link and reading scope", () => {
  const openSource = vi.fn();
  const snapshot: ReferenceSnapshot = {
    kind: "literature",
    request: {
      kind: "literature",
      source_ref: "web:native-web-20261115:result:1",
    },
    value: {
      work_id: "web-receipt",
      origin: "web",
      release: null,
      source_ref: "web:native-web-20261115:result:1",
      title: "The World Atlas of Language Structures",
      authors: [],
      url: "https://wals.info/",
      reading_scope: "search_snippet",
      readable: false,
    },
  };
  render(
    <ReferenceReading
      research="r"
      snapshot={snapshot}
      openSource={openSource}
    />,
  );
  expect(screen.getByText("已读取搜索摘要")).toBeTruthy();
  expect(
    screen.getByRole("link", { name: "打开网页" }).getAttribute("href"),
  ).toBe("https://wals.info/");
  expect(screen.queryByText(/仅书目信息/)).toBeNull();
  expect(screen.queryByRole("button", { name: "阅读全文" })).toBeNull();
  expect(openSource).not.toHaveBeenCalled();
});

it("shows a saved exploration selection name while preserving its object keys", () => {
  const snapshot = exploration();
  snapshot.request.selection_label = "Austronesian · 323 种语言";
  snapshot.request.object_keys = ["language:original"];
  render(<ReferenceReading research="r" snapshot={snapshot} />);
  expect(
    screen.getByRole("heading", { name: "Austronesian · 323 种语言" }),
  ).toBeTruthy();
  expect(snapshot.request.object_keys).toEqual(["language:original"]);
});

it("reads the original table and preserves ordered row indices while a newer version exists", async () => {
  const snapshot: Extract<ReferenceSnapshot, { kind: "code" }> = {
    kind: "code",
    request: {
      kind: "code",
      run_id: "saved",
      artifact_name: "intervals.csv",
      row_indices: [4, 1],
    },
    value: {
      id: "saved",
      title: "估计",
      scope: "selection",
      status: "succeeded",
      artifacts: [],
    },
    selection: {
      columns: ["参数"],
      row_indices: [4, 1],
      rows: [["先"], ["后"]],
    },
  };
  const original = vi
    .spyOn(codeApi, "read")
    .mockResolvedValue({ id: "saved" } as CodeRun);
  render(<ReferenceReading research="r" snapshot={snapshot} />);
  expect(screen.getByText("先")).toBeTruthy();
  const full = await screen.findByLabelText("原计算定位");
  expect(JSON.parse(full.textContent!)).toEqual({
    id: "saved",
    artifactName: "intervals.csv",
    rowIndices: [4, 1],
  });
  expect(original).toHaveBeenCalledWith("r", "saved", expect.any(AbortSignal));
  expect(screen.queryByRole("table")).toBeNull();
});

it("keeps the frozen coverage unit, source count and observation rows distinct across pages", () => {
  const saved = exploration();
  const snapshot = {
    ...saved,
    request: { ...saved.request, reading: {view: "missing"}, selection_label: "自定义标题" },
    members: {
      coverage_scope: "query", variables: [], object_keys: ["a", "b"],
      coverage: {
        selection: { dimension: "family", group_key: "g", status: "not_common" },
        group_label: "同一语系", unit: "language", count: 1,
      },
      observations: Array.from({length: 21}, (_, n) => ({
        name: "来源 " + n, status: n === 0 ? "no_observation" : "usable",
      })),
    },
  } as unknown as ReferenceSnapshot;
  render(<ReferenceReading research="r" snapshot={snapshot} />);
  expect(screen.getByRole("heading", {name: "1 个语言侧对象未进入共同样本（同一语系）"})).toBeTruthy();
  expect(screen.getByText(/所选原对象 2 个，原观察表 21 行，其中 1 行无原观察/)).toBeTruthy();
  expect(screen.queryByText(/种语言|匹配 21/)).toBeNull();
  const rows = screen.getByRole("region", {name: "原成员"});
  fireEvent.click(rows.querySelector("summary")!);
  expect(rows.querySelector("details[open]")).toBeTruthy();
  fireEvent.click(within(rows).getByRole("button", {name: "下一页"}));
  expect(rows.textContent).toContain("来源 20");
  expect(rows.querySelector("details[open]")).toBeNull();
});
