// @vitest-environment jsdom
HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
HTMLDialogElement.prototype.close = function () {
  this.open = false;
};
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { Study } from "../../shared/study";
import type { CodeRunSummary } from "../../shared/api/code";
import type { TaskDetail as Task } from "./taskState";
import { workspaceApi } from "../../shared/api/workspace";
import { DiscussionContext } from "./DiscussionContext";
import { discussionPosition } from "./discussionPosition";

afterEach(cleanup);
const focus={active_analysis_id:"today",code_reading:{run_id:"today",artifact_name:"other.csv"}};
const predictive={kind:"code",request:{kind:"code",run_id:"saved",artifact_name:"checks.csv",row_indices:[7]},value:{id:"saved",research_id:"owned",title:"原预测",language:"python",code:"print(2)",status:"succeeded",artifacts:[]}};
const task = (discussion: unknown, view: unknown = focus) =>
  ({
    id: "original-task",
    research_id: "owned",
    generation: 1,
    references: [discussion],
    input: { view },
  }) as unknown as Task;
it("returns to the exact saved group instead of borrowing a newer analysis focus",()=>{
 expect(discussionPosition(task(predictive))).toEqual({...predictive.request,scroll:0,selection_ids:null});
});
it("keeps a saved table row list in its original order independently of visible row filters",()=>{
 const snapshot={...predictive,request:{...predictive.request,row_indices:[68,12,5]}};
 expect(discussionPosition(task(snapshot))).toMatchObject({run_id:"saved",row_indices:[68,12,5]});
});
it("does not substitute today's chart when there is no original calculation or visualization",()=>{
 expect(discussionPosition(task({kind:"variable",request:{kind:"variable",measurement:{id:"v",sha256:"s"}}}))).toBeUndefined();
});
it("offers the exact project version named by a discussion after subsequent edits", () => {
  const reference={kind:"project", project_id:"source", revision:"first"};
  const value={id:"source", revision:"first", generation:1, filename:"校对.zip", file_count:5};
  const study={server:{id:"owned",projects:[{...value,generation:2,revision:"next"}]}} as unknown as Study;
  render(<DiscussionContext task={task({kind:"project",request:reference,value})} study={study}/>);
  fireEvent.click(screen.getByRole("button", {name:/校对.zip.*第 1 版/}));
  expect(screen.getByRole("button",{name:"查看引用的项目"})).toBeTruthy();
  expect(screen.queryByText(/第 2 版/)).toBeNull();
});
it.each(["from:c:to:a","first:second","second:first","family-1"])("keeps a directed selection on the exact original file for %s",id=>{
 const original={kind:"code",run_id:"saved",artifact_name:"check.view.json",selection_ids:[id]};
 expect(discussionPosition(task({kind:"code",request:original}))).toEqual({...original,row_indices:null,scroll:0});
});
it.each(["snapshot", "summary", "viewing"])("opens the attached variable using its own fingerprint from %s", async kind => {
  const lookup = vi.spyOn(workspaceApi, "variableDefinition").mockResolvedValue({
    status: "unverified", original: null, current: null, current_measurement: null,
  });
  const snapshot = {
    kind: "variable",
    request: {
      kind: "variable",
      measurement: { id: "dplace:derived_saved", sha256: "original-sha" },
      concept: "生计",
    },
    value: { id: "dplace:derived_saved", sha256: "new-sha" },
  };
  const full = task(snapshot);
  const {input: _input, ...base} = full;
  const summary = {...base, references:[{kind:"variable", request:snapshot.request, label:"现库名"}]};
  const viewing = {...full, references:[], viewing:snapshot.request};
  const selected = kind === "snapshot" ? full : kind === "summary" ? summary : viewing;
  try {
    render(<DiscussionContext task={selected as Task} variableNames={{ "dplace:derived_saved": "现库名" }} />);
    expect(screen.queryByText(/现库名/)).toBeNull();
    expect(lookup).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", {name:/查看变量定义/}));
    await screen.findByText(/无法核实引用时的定义/);
    expect(lookup).toHaveBeenCalledExactlyOnceWith("owned", {measurement:snapshot.request.measurement}, expect.any(AbortSignal));
  } finally {
    lookup.mockRestore();
  }
});

function discussionDock() {
  return {
    attach: () => () => {},
    reveal: () => {},
    collapsedOnOpen: () => false,
    preserveReading: () => () => {},
    setReference: vi.fn(),
  };
}

it("renders the saved material snapshot and binds its frozen adoption to continued discussion", async () => {
  const { ModalAssistantContext } = await import("../../shared/ModalAssistant");
  const reference = { kind: "material", material_id: "saved-material" };
  const dock = discussionDock();
  const snapshot = {
    kind: "material",
    request: reference,
    value: {
      id: "saved-material",
      name: "北方范围材料",
      measurement: { id: "X", sha256: "source" },
      adoption: { id: "saved-material", digest: "a".repeat(64) },
      scope: { kind: "language", family_roots: ["north"] },
    },
  };
  const onExplore = vi.fn();
  render(
    <ModalAssistantContext.Provider value={dock}>
      <DiscussionContext task={task(snapshot)} onExplore={onExplore} />
    </ModalAssistantContext.Provider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "北方范围材料" }));
  expect(
    screen.getByRole("heading", { name: "北方范围材料", level: 3 }),
  ).toBeTruthy();
  expect(screen.getByRole("button", { name: "查看变量定义" })).toBeTruthy();
  const frozenReference = {
    kind: "exploration",
    query: {
      variables: ["saved-material"],
      input_materials: [snapshot.value],
      offset: 0,
      limit: 100,
    },
  };
  expect(dock.setReference).toHaveBeenCalledWith(
    expect.any(HTMLElement),
    frozenReference,
  );
  fireEvent.click(screen.getByRole("button", { name: "在工作区查看" }));
  expect(onExplore).toHaveBeenCalledWith(frozenReference);
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("reuses the saved inputs and selection for both follow-up and opening the workspace", async () => {
  const { ModalAssistantContext } = await import("../../shared/ModalAssistant");
  const dock = discussionDock();
  const reference = {
    kind: "exploration",
    query: {
      variables: ["scoped-material"],
      sample_variables: ["sample-material"],
      society_collection_id: "original-collection",
      offset: 12,
      limit: 20,
    },
    reading: { view: "map", variable_id: "measurement" },
    selection_label: "Austronesian · 1 种语言",
    object_keys: ["language:abcd1234"],
    coverage: {
      dimension: "family",
      group_key: "original-family",
      status: "usable",
    },
  };
  const snapshot = {
    kind: "exploration",
    request: reference,
    read_query: {
      ...reference.query,
      input_materials: ["scoped-material", "sample-material"].map(id => ({
        id, name: id, measurement: { id: "measurement", sha256: "source" },
        adoption: { id, digest: "a".repeat(64) },
        scope: { kind: "language", family_roots: ["north"] },
      })),
    },
    value: { variables: ["measurement"], offset: 12, limit: 20 },
  };
  const onExplore = vi.fn();
  render(
    <ModalAssistantContext.Provider value={dock}>
      <DiscussionContext task={task(snapshot)} onExplore={onExplore} />
    </ModalAssistantContext.Provider>,
  );
  fireEvent.click(
    screen.getByRole("button", { name: "地图，Austronesian · 1 种语言" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "在工作区查看" }));
  const saved = { ...reference, query: snapshot.read_query };
  expect(dock.setReference).toHaveBeenCalledWith(expect.any(HTMLElement), saved);
  expect(onExplore).toHaveBeenCalledExactlyOnceWith(saved);
  expect(screen.queryByRole("dialog")).toBeNull();
});
it("offers one entry for a whole exploration and opens the submitted version", () => {
  const material = {
    id: "GB059", name: "发送时的范围",
    measurement: { id: "grambank:GB059", sha256: "source" },
    adoption: { id: "GB059", digest: "a".repeat(64) },
    scope: { kind: "language" },
  };
  const query = { variables: [material.id], offset: 0, limit: 100 };
  const request = { kind: "exploration", query };
  const snapshot = {
    kind: "exploration", request, value: query,
    read_query: { ...query, input_materials: [material] },
  };
  const onExplore = vi.fn();
  render(<DiscussionContext task={task(snapshot)} onExplore={onExplore}
    variableNames={{ GB059: "已修改的范围" }} />);
  fireEvent.click(screen.getByRole("button", { name: "探索变量与范围" }));
  expect(screen.getByRole("button", { name: "发送时的范围" })).toBeTruthy();
  expect(screen.queryByText("已修改的范围")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "在工作区查看" }));
  expect(onExplore).toHaveBeenCalledExactlyOnceWith({ ...request, query: snapshot.read_query });
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("returns from the frozen code discussion to the same original artifact", async () => {
  const snapshot = {
    kind: "code",
    request: {
      kind: "code",
      run_id: "original-code",
      artifact_name: "table.csv",
      row_indices: [0, 2],
    },
    value: {
      id: "original-code",
      research_id: "owned",
      title: "原数表",
      language: "python",
      status: "succeeded",
      code: "print(2)",
      artifacts: [],
    },
  };
  const onResume = vi.fn();
  const study = {
    server: { id: "owned" },
    context: { continuity: { version: "research-continuity-v1" } },
    saveContinuity: vi.fn(async () => ({})),
    updateContext: vi.fn(),
  } as unknown as Study;
  render(
    <DiscussionContext
      task={task(snapshot, {})}
      study={study}
      onResume={onResume}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: /table.csv/ }));
  fireEvent.click(
    screen.getByRole("button", { name: "回到讨论时的图表与数表" }),
  );
  await waitFor(() =>
    expect(onResume).toHaveBeenCalledWith({
      kind: "code",
      run_id: "original-code",
      artifact_name: "table.csv",
      row_indices: [0, 2],
      selection_ids: null,
      scroll: 0,
    }),
  );
});
it("restores the code display identity without changing the current analysis focus", async () => {
  const { applyReadingPosition } = await import(
    "../sources/evidenceNavigation"
  );
  const updateContext = vi.fn();
  applyReadingPosition(
    {
      updateContext,
      server: { analyses: [] },
      context: {},
    } as unknown as Study,
    {
      kind: "code",
      run_id: "code-1",
      artifact_name: "figure.svg",
      scroll: 0,
    },
  );
  expect(updateContext).toHaveBeenCalledWith({
    center: "analysis",

    code_reading: {
      run_id: "code-1",
      artifact_name: "figure.svg",
      row_indices: null,
      selection_ids: null,
    },
  });
});

it("restores a domain view with its exact saved original selection", () => {
  const snapshot = {
    kind: "visualization",
    request: {
      kind: "visualization",
      visualization_id: "v-original",
      reading: "phylogeny",
      object_keys: ["source:A"],
    },
    value: {},
    members: null,
  } as unknown as Task["references"][number];
  expect(discussionPosition({ references: [snapshot] } as Task)).toEqual({
    kind: "visualization",
    visualization_id: "v-original",
    reading: "phylogeny",
    object_keys: ["source:A"],
    scroll: 0,
  });
});

it("keeps a visualization's original candidates, comparison and matrix denominator", () => {
  const request = {
    kind: "visualization", visualization_id: "first-map", reading: "map",
    object_keys: ["language:a", "society:b"], site_indices: [7, 3],
    selection_label: "第一组", selection_mode: "compare", matrix_base: "column",
    observation_material_id: "order",
  };
  expect(discussionPosition(task({ kind: request.kind, request }))).toEqual({ ...request, scroll: 0 });
});

it.each(["summary", "viewing", "snapshot"])("opens a confirmed table selection from %s without refetching its contents", source => {
  const row = predictive.request;
  const original = { ...task(predictive), status: "succeeded", result: {text:"已核查"} };
  const {input: _input, ...summary} = original;
  const saved = source === "summary"
    ? {...summary, references:[{request:row, label:"原表"}]}
    : source === "viewing" ? {...summary, references:[], viewing:row} : original;
  const run = { id:"saved", research_id:"owned", artifacts:[{name:"checks.csv", media_type:"text/csv"}] } as CodeRunSummary;
  const onResume = vi.fn();
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  try {
    const view = render(<DiscussionContext task={saved as Task} onResume={onResume} runsById={new Map([
      ["new", {...run, id:"new"}], [run.id, run],
    ])} />);
    fireEvent.click(screen.getByRole("button", { name:/原表.*第 8 条/ }));
    expect(onResume).toHaveBeenCalledExactlyOnceWith({...row, selection_ids:null, scroll:0});
    expect(fetch).not.toHaveBeenCalled();
    view.rerender(<DiscussionContext task={saved as Task} onResume={onResume} runsById={new Map([
      ["new", {...run, id:"new"}],
    ])} />);
    // A newer calculation with the same filename cannot replace a saved snapshot.
    expect(screen.queryByRole("button", { name:/原表.*第 8 条/ })).toBeNull();
    expect(screen.getByRole("button")).toBeTruthy();
  } finally {
    vi.unstubAllGlobals();
  }
});

it("names the exact frozen visual objects directly in the discussion entry", () => {
  const snapshot = {
    kind: "code",
    request: {
      kind: "code",
      run_id: "original",
      artifact_name: "scatter.csv",
      selection_ids: ["outlier"],
    },
    value: {
      id: "original",
      research_id: "owned",
      title: "原图",
      status: "succeeded",
      artifacts: [],
    },
    visual_selection: {
      title: "异常点",
      items: [
        {
          id: "outlier",
          label: "北方语系 · 异常语言",
          unit: "language",
          sources: [],
        },
      ],
    },
  };
  render(<DiscussionContext task={task(snapshot)} />);
  expect(
    screen.getByRole("button", { name: /异常点 · 北方语系 · 异常语言/ }),
  ).toBeTruthy();
});

it("reopens the saved web literature title, link and reading scope", () => {
  const openSource = vi.fn();
  render(
    <DiscussionContext
      openSource={openSource}
      task={task({
        kind: "literature",
        request: {
          kind: "literature",
          source_ref: "web:native-web-20261115:result:1",
        },
        value: {
          work_id: "web-receipt",
          origin: "web",
          release: null,
          title: "The World Atlas of Language Structures",
          authors: [],
          url: "https://wals.info/",
          reading_scope: "page_read",
          readable: false,
        },
      })}
    />,
  );
  fireEvent.click(
    screen.getByRole("button", {
      name: "The World Atlas of Language Structures",
    }),
  );
  expect(screen.getByText("已读取网页")).toBeTruthy();
  expect(
    screen.getByRole("link", { name: "打开网页" }).getAttribute("href"),
  ).toBe("https://wals.info/");
  expect(openSource).not.toHaveBeenCalled();
});

it("loads a task snapshot only when its summary reference is opened, retaining the original focus", async () => {
  const saved = task(predictive);
  const { input: _input, ...presentation } = saved;
  const summary = {
    ...presentation,
    input_question: "Original research",
    references: [
      { kind: "code", request: predictive.request, label: "预测检查" },
    ],
  } as unknown as import("./taskState").Task;
  const fetch = vi.fn(
    async (_url: string, _init?: RequestInit) =>
      new Response(JSON.stringify(saved), { status: 200 }),
  );
  vi.stubGlobal("fetch", fetch);
  try {
    render(<DiscussionContext task={summary} />);
    expect(fetch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "预测检查" }));
    await waitFor(() =>
      expect(document.querySelector("dialog[open]")).not.toBeNull(),
    );
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(fetch.mock.calls[0]?.[0]).toBe(
      "/api/researches/owned/tasks/original-task",
    );
    expect(discussionPosition(saved)).toMatchObject({kind:"code",run_id:"saved",row_indices:[7]});
  } finally {
    vi.unstubAllGlobals();
  }
});

it("opens the chosen view from a compact discussion when a repeated caption was hidden", async () => {
  const query = { variables: ["p"], offset: 0, limit: 100 };
  const selection = {
    kind: "exploration", query, selection_label: "同一语系",
    object_keys: ["a", "b"], reading: {view: "missing"},
  };
  const map = { ...selection, reading: { view: "map" } };
  const requests = [
    selection, { ...selection, selection_label: "重复", object_keys: ["b", "a"] },
    map, { ...map, selection_mode: "compare" },
  ];
  const saved = {
    ...task({}),
    references: requests.map(request => ({kind: "exploration", request, read_query: query, value: query})),
  };
  const { input: _input, ...summary } = saved;
  const fetch = vi.fn(async () => new Response(JSON.stringify(saved)));
  vi.stubGlobal("fetch", fetch);
  try {
    const onExplore = vi.fn();
    render(<DiscussionContext task={{
      ...summary, references: requests.map(request => ({kind: "exploration", request, label: ""})),
    } as unknown as import("./taskState").Task} onExplore={onExplore} />);
    expect(screen.queryByText(/重复/)).toBeNull();
    expect(screen.getByRole("button", { name: "缺失，同一语系" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "地图，与其余比较，同一语系" })).toBeTruthy();
    expect(fetch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "地图，同一语系" }));
    fireEvent.click(await screen.findByRole("button", { name: "在工作区查看" }));
    expect(onExplore).toHaveBeenCalledExactlyOnceWith(map);
    expect(fetch).toHaveBeenCalledTimes(1);
  } finally {
    vi.unstubAllGlobals();
  }
});

function chartReference(file: string, title: string, id: string, label: string) {
  return {
    kind: "code",
    request: { kind: "code", run_id: "saved", artifact_name: file, selection_ids: [id] },
    value: { ...predictive.value, title: "运行名称" },
    visual_selection: { title, items: [{ id, label, unit: "record", sources: [] }] },
  };
}

it("labels links with their saved chart and selection and reopens each exact file", () => {
  const first = chartReference("old.view.json", "按语系", "row:1", "甲组");
  const second = chartReference("new.view.json", "按语系修订", "row-0", "乙组");
  const saved = { ...task(first), references: [first, second], result: { text: "回复" } };
  const resume = vi.fn();
  render(<DiscussionContext task={saved as unknown as Task} onResume={resume} />);
  for (const [caption, item] of [["按语系，甲组", first], ["按语系修订，乙组", second]] as const) {
    fireEvent.click(screen.getByRole("button", { name: "提问时的选区，" + caption }));
    expect(resume).toHaveBeenLastCalledWith(expect.objectContaining(item.request));
  }
  expect(resume).toHaveBeenCalledTimes(2);
});

it("uses summary captions without fetching old charts and numbers only ambiguous references", () => {
  const a = chartReference("old.view.json", "图", "x", "南岛");
  const b = chartReference("new.view.json", "图", "x", "南岛");
  const other = { ...b.request, selection_ids: ["y", "z"] };
  const summary = {
    research_id: "owned", id: "t", result: { text: "完成" },
    references: [
      { request: a.request, label: "图，南岛" },
      { request: a.request, label: "重复" },
      { request: b.request, label: "图，南岛" },
      { request: other, label: "另外两组" },
    ],
  };
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  try {
    const resume = vi.fn();
    render(<DiscussionContext task={summary as unknown as Task} onResume={resume} />);
    expect(screen.getByRole("button", { name: "引用 1，提问时的选区，图，南岛" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "引用 2，提问时的选区，图，南岛" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "提问时的选区，另外两组，所选 2 个对象" })).toBeTruthy();
    expect(screen.queryByText(/重复/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "引用 2，提问时的选区，图，南岛" }));
    expect(resume).toHaveBeenCalledExactlyOnceWith({ ...b.request, row_indices: null, scroll: 0 });
    expect(fetch).not.toHaveBeenCalled();
  } finally {
    vi.unstubAllGlobals();
  }
});
