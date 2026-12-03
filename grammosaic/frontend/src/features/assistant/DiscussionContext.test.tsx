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
import type { TaskDetail as Task } from "./taskState";
import { DiscussionContext } from "./DiscussionContext";
import { discussionPosition } from "./discussionPosition";

afterEach(cleanup);
const focus = {
  analysis_contract: "wide-additive-binary-relationship-v3",
  analysis_plan: "original-plan",
  analysis_revision: 3,
  analysis_input_job: "original-job",
  analysis_input_id: "original-input",
  analysis_result: "original-result",
  analysis_content_result_id: "original-content",
};
const predictive = {
  kind: "predictive",
  request: {
    kind: "predictive",
    input_job_id: "original-job",
    input_id: "original-input",
    prediction_kind: "posterior",
    result_handle: "original-result",
    content_result_id: "original-content",
    group: { dimension: "family", variable_id: null, value: "original-family" },
  },
  value: { status: "not_performed" },
};
const task = (discussion: unknown, view: unknown = focus) =>
  ({
    id: "original-task",
    research_id: "owned",
    generation: 1,
    references: [discussion],
    input: { view },
  }) as unknown as Task;
it("reopens the saved predictive group and focus while today's result differs", async () => {
  const updateContext = vi.fn(),
    saveContinuity = vi.fn(async (_value: { reading?: unknown }) => ({}));
  const study = {
    server: { id: "owned" },
    context: {
      ...focus,
      analysis_plan: "today-plan",
      continuity: { version: "research-continuity-v1" },
    },
    saveContinuity,
    updateContext,
  } as unknown as Study;
  render(<DiscussionContext study={study} task={task(predictive)} />);
  fireEvent.click(screen.getByRole("button", { name: /讨论时所看资料/ }));
  expect(screen.queryByRole("button", { name: "原查询与来源身份" })).toBeNull();
  expect(document.querySelector("dialog pre")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "回到讨论时的预测" }));
  await waitFor(() =>
    expect(updateContext).toHaveBeenCalledWith(
      expect.objectContaining({
        analysis_plan: "original-plan",
        analysis_result: "original-result",
      }),
    ),
  );
  expect(saveContinuity.mock.calls[0][0].reading).toEqual({
    kind: "diagnostic",
    request: predictive.request,
    focus,
    scroll: 0,
  });
});
it("retains current wide query, pagination and scroll without borrowing a model focus", () => {
  const request = {
    kind: "wide",
    preparation_job_id: "original-preparation",
    read: {
      source_preparation_id: "original",
      preparation_id: "original",
      expected_generation: 4,
      query: {
        variable_ids: ["Y", "X"],
        scope: { family_roots: ["family"], society_areas: null },
      },
      offset: 50,
      limit: 20,
    },
  };
  const expected = { kind: "data", request, scroll: 420 };
  expect(
    discussionPosition(
      task({ kind: "wide", request }, { continuity: { reading: expected } }),
    ),
  ).toEqual(expected);
});
it("does not substitute today's model when the original predictive focus is absent or mismatched", () => {
  expect(discussionPosition(task(predictive, {}))).toBeUndefined();
  expect(
    discussionPosition(
      task(predictive, { ...focus, analysis_input_id: "different-input" }),
    ),
  ).toBeUndefined();
});
it("reopens the original result contrast using the saved owned result", () => {
  const request = {
    kind: "result",
    result_handle: "original-result",
    input_id: "original-input",
    content_result_id: "original-content",
    contrast_index: 1,
  };
  const value = {
    id: "original-result",
    input_job_id: "original-job",
    plan: { id: "original-plan", revision: 3 },
    value: {
      input: { input_id: "original-input", contract: focus.analysis_contract },
      result_id: "original-content",
      contrasts: [{}, {}],
    },
  };
  expect(
    discussionPosition(task({ kind: "result", request, value }, {})),
  ).toEqual({
    kind: "relationship",
    mode: "result",
    offset: 0,
    limit: 20,
    scroll: 0,
    contrast_index: 1,
    family_comparison: undefined,
    focus,
  });
  expect(
    discussionPosition(
      task(
        { kind: "result", request: { ...request, contrast_index: 20 }, value },
        {},
      ),
    ),
  ).toBeUndefined();
});

it("returns the selected family direction on its original result, not today's context", () => {
  const selection = {
    family_root: "a",
    comparison_family_root: "b",
    contrast_id: "x→y",
  };
  const snapshot = {
    kind: "result",
    request: {
      kind: "result",
      result_handle: "original-result",
      input_id: "original-input",
      content_result_id: "original-content",
      family_comparison: selection,
    },
    value: {
      id: "original-result",
      input_job_id: "original-job",
      plan: { id: "original-plan", revision: 3 },
      value: {
        input: {
          input_id: "original-input",
          contract: focus.analysis_contract,
        },
        result_id: "original-content",
        contrasts: [],
      },
    },
  };
  expect(discussionPosition(task(snapshot, {}))).toMatchObject({
    mode: "result",
    family_comparison: selection,
    focus,
  });
});

it("reopens a current wide discussion through its owned data reader after saving the original position", async () => {
  const request = {
    kind: "wide",
    preparation_job_id: "original-preparation",
    read: {
      source_preparation_id: "source",
      preparation_id: "source",
      expected_generation: 3,
      query: { variable_ids: ["Y", "X"] },
      offset: 50,
      limit: 20,
    },
  };
  const saved = { kind: "data", request, scroll: 420 };
  const onResume = vi.fn(),
    saveContinuity = vi.fn(async () => ({}));
  const study = {
    server: { id: "owned" },
    context: { continuity: { version: "research-continuity-v1" } },
    saveContinuity,
  } as unknown as Study;
  render(
    <DiscussionContext
      task={task(
        { kind: "wide", request, members: { value: { rows: [], total: 20 } } },
        { continuity: { reading: saved } },
      )}
      study={study}
      onResume={onResume}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: /讨论时所看资料/ }));
  fireEvent.click(screen.getByRole("button", { name: "回到讨论时的资料" }));
  await waitFor(() => expect(onResume).toHaveBeenCalledWith(saved));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(saveContinuity).toHaveBeenCalledWith(
    expect.objectContaining({ reading: saved }),
  );
});
it("keeps an input discussion attached to the actual compiled input when the workspace plan changes", () => {
  const request = {
    kind: "input",
    input_job_id: "original-job",
    input_id: "original-input",
  };
  const value = {
    job: { id: "original-job" },
    plan: { id: "original-plan", revision: 3 },
    value: { input_id: "original-input", contract: focus.analysis_contract },
  };
  expect(discussionPosition(task({ kind: "input", request, value }))).toEqual({
    kind: "relationship",
    mode: "input",
    offset: 0,
    limit: 20,
    scroll: 0,
    focus: {
      ...focus,
      analysis_result: null,
      analysis_content_result_id: null,
    },
  });
  expect(
    discussionPosition(
      task({
        kind: "input",
        request: { ...request, input_id: "different" },
        value,
      }),
    ),
  ).toBeUndefined();
});
it("does not append a redundant variable title after the answer", () => {
  const openCard = vi.fn();
  const snapshot = {
    kind: "variable",
    request: {
      kind: "variable",
      measurement: { id: "dplace:derived_saved", sha256: "original-sha" },
      concept: "生计",
    },
    value: { id: "dplace:derived_saved", sha256: "original-sha" },
  };
  render(
    <DiscussionContext
      task={task(snapshot)}
      variableNames={{ "dplace:derived_saved": "合并后的生计方式" }}
      openCard={openCard}
    />,
  );
  expect(screen.queryByText("合并后的生计方式")).toBeNull();
  expect(openCard).not.toHaveBeenCalled();
  expect(snapshot.value.sha256).toBe("original-sha");
});

it("renders the saved material snapshot and binds its frozen adoption to continued discussion", async () => {
  const { ModalAssistantContext } = await import("../../shared/ModalAssistant");
  const reference = { kind: "material", material_id: "saved-material" };
  const setReference = vi.fn();
  const dock = {
    attach: () => () => {},
    reveal: () => {},
    collapsedOnOpen: () => false,
    preserveReading: () => () => {},
    setReference,
  };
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
  expect(setReference).toHaveBeenCalledWith(
    expect.any(HTMLElement),
    frozenReference,
  );
  fireEvent.click(screen.getByRole("button", { name: "在工作区查看" }));
  expect(onExplore).toHaveBeenCalledWith(frozenReference);
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("opens the exact saved exploration query and selection in the workspace", () => {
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
    read_query: { variables: ["later-material"], offset: 0, limit: 100 },
    value: { variables: ["measurement"], offset: 12, limit: 20 },
  };
  const onExplore = vi.fn();
  render(<DiscussionContext task={task(snapshot)} onExplore={onExplore} />);
  fireEvent.click(
    screen.getByRole("button", { name: "Austronesian · 1 种语言" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "在工作区查看" }));
  expect(onExplore).toHaveBeenCalledExactlyOnceWith(reference);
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
it("restores the code display identity without changing the current model focus", async () => {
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
    results_view: "code",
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
      { kind: "predictive", request: predictive.request, label: "预测检查" },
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
    expect(discussionPosition(saved)?.kind).toBe("diagnostic");
  } finally {
    vi.unstubAllGlobals();
  }
});
