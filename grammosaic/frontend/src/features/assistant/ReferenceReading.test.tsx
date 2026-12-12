// @vitest-environment jsdom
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
import { relationshipApi } from "../../shared/api/relationships";
import { workspaceApi } from "../../shared/api/workspace";
vi.mock("../samples/DomainVisualization", () => ({
  DomainVisualizationReading: ({
    id,
    initialView,
    objectKeys,
  }: {
    id: string;
    initialView: string;
    objectKeys: string[];
  }) => (
    <div>
      原图 {id} · {initialView} · {objectKeys.join(",")}
    </div>
  ),
}));
vi.mock("../../shared/api/workspace", () => ({
  workspaceApi: { readReference: vi.fn() },
}));
vi.mock("../results/RelationshipResult", () => ({
  RelationshipInputSummary: () => null,
  RelationshipResult: ({
    requestedPosition,
  }: {
    requestedPosition?: unknown;
  }) => (
    <div data-testid="result-position">{JSON.stringify(requestedPosition)}</div>
  ),
}));
vi.mock("../results/PredictiveChecks", () => ({
  SavedPrediction: ({ label }: { label: string }) => <span>{label}</span>,
}));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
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
const exploration = (variables = ["Y", "X"]): ReferenceSnapshot => ({
  kind: "exploration",
  read_query: {
    variables: variables.map((id) => `material-${id}`),
    offset: 0,
    limit: 20,
  },
  request: { kind: "exploration", query: { variables, offset: 0, limit: 20 } },
  value: { variables, family_roots: ["语系甲"], offset: 0, limit: 20 },
});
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
  expect(screen.getByText("语系：语系甲")).toBeTruthy();
});
it("keeps submitted variable content from its snapshot and opens the original definition", () => {
  const openCard = vi.fn();
  render(
    <ReferenceReading
      research="r"
      snapshot={exploration(["old"])}
      variableNames={{ old: "原变量", new: "今天变量" }}
      openCard={openCard}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "原变量" }));
  expect(openCard).toHaveBeenCalledWith("old");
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
  if (snapshot.kind !== "exploration") throw new Error("Unexpected fixture");
  snapshot.value.family_roots = [];
  snapshot.value.excluded_family_roots = [];
  render(<ReferenceReading research="r" snapshot={snapshot} />);
  expect(screen.getByText("语系：空范围")).toBeTruthy();
  expect(screen.queryByText("未限定额外范围")).toBeNull();
  expect(screen.queryByText("排除语系：空范围")).toBeNull();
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
      openCard={openCard}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "查看变量定义" }));
  expect(openCard).toHaveBeenCalledWith("original");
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
  expect(screen.getByText(/变量覆盖统计对应完整查询/)).toBeTruthy();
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

it("reads actual flat wide measurements and missingness without raw JSON", () => {
  const snapshot = {
    kind: "wide",
    request: { kind: "wide", read: {} },
    members: {
      value: {
        total: 1,
        rows: [
          {
            language_name: "原语言乙",
            row_id: "technical-row-id",
            Y: "1",
            Y__status: "usable",
            X: null,
            X__status: "transform_undefined",
            X__transform_reason: "原值超出定义域",
          },
        ],
      },
    },
  } as unknown as ReferenceSnapshot;
  const { container } = render(
    <ReferenceReading
      research="r"
      snapshot={snapshot}
      variableNames={{ Y: "语言测量", X: "社会测量" }}
    />,
  );
  fireEvent.click(screen.getByText("原语言乙"));
  expect(screen.getByText("语言测量")).toBeTruthy();
  expect(screen.getByText("社会测量")).toBeTruthy();
  expect(screen.getByText("原值超出定义域")).toBeTruthy();
  expect(screen.getByText(/加工后无法定义/)).toBeTruthy();
  expect(screen.queryByText("technical-row-id")).toBeNull();
  expect(container.querySelector("pre")).toBeNull();
});

it("retains saved inclusion probabilities and scientific counts", () => {
  const snapshot = {
    kind: "inclusion",
    request: { kind: "inclusion" },
    value: { value: { inclusion_rate: 0.5 } },
    members: {
      value: {
        filtered_languages: 1,
        members: [
          {
            language_name: "原语言丙",
            language_key: "technical-language-key",
            included: true,
            paired_societies: 2,
            usable_societies: 1,
            probability: { mean: 0.4, median: 0.45, q025: 0.1, q975: 0.9 },
          },
        ],
      },
    },
  } as unknown as ReferenceSnapshot;
  render(<ReferenceReading research="r" snapshot={snapshot} />);
  fireEvent.click(screen.getByText(/原语言丙/));
  expect(screen.getByRole("region", { name: "纳入概率" })).toBeTruthy();
  expect(screen.getByText("0.45")).toBeTruthy();
  expect(screen.getByText("0.1")).toBeTruthy();
  expect(screen.getByText("配对社会")).toBeTruthy();
  expect(screen.queryByText("technical-language-key")).toBeNull();
});

it("reads the submitted trial materials and processing draft from the frozen draft", () => {
  const snapshot: ReferenceSnapshot = {
    kind: "trial",
    request: {
      kind: "trial",
      draft: {
        variables: [],
        focus: { variable_ids: [], sample_variables: null },
        transform_draft: null,
      },
    },
    value: {
      variables: [
        {
          id: "draft-old",
          included_codes: null,
          source_material_id: "material-old",
          adoption: null,
          name: "发送时的名字",
          measurement: { id: "X", sha256: "original" },
          scope: {
            kind: "society",
            society_areas: ["原范围"],
            excluded_society_areas: [],
          },
        },
      ],
      focus: { variable_ids: ["draft-old"], sample_variables: null },
      transform_draft: null,
    },
    materials: [
      {
        id: "material-old",
        name: "发送时的名字",
        measurement: { id: "X", sha256: "original" },
        scope: {
          kind: "society",
          society_areas: ["原范围"],
          excluded_society_areas: [],
        },
      },
    ],
    read_query: { variables: ["draft-old"], offset: 0, limit: 100 },
  };
  render(<ReferenceReading research="r" snapshot={snapshot} />);
  expect(screen.getAllByText(/发送时的名字/).length).toBeGreaterThan(0);
  expect(screen.getByText("社会 Area：原范围")).toBeTruthy();
  expect(screen.getByText(/发送时的草稿/)).toBeTruthy();
  expect(workspaceApi.readReference).not.toHaveBeenCalled();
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
  expect(
    screen.getByText("原图 old · missing · source:A,source:B"),
  ).toBeTruthy();
});

it.each([
  { family_comparison: { family_root: "a", comparison_family_root: "b", contrast_id: "x→y" } },
  { category_difference_selection: { variable_id: "x", cells: [
    { from_code_id: "a", to_code_id: "b" },
    { from_code_id: "b", to_code_id: "a" },
  ] } },
])("passes the exact selection into its original result view (%j)", (selection) => {
  render(
    <ReferenceReading
      research="r"
      snapshot={
        {
          kind: "result",
          request: {
            kind: "result",
            result_handle: "handle",
            input_id: "input",
            content_result_id: "content",
            ...selection,
          },
          value: {
            id: "handle",
            input_job_id: "input-job",
            plan: { id: "plan", revision: 1 },
            value: {
              input: {
                input_id: "input",
                contract: "wide-additive-binary-relationship-v3",
              },
              result_id: "content",
            },
          },
        } as ReferenceSnapshot
      }
    />,
  );
  expect(
    JSON.parse(screen.getByTestId("result-position").textContent!),
  ).toMatchObject({
    mode: "result",
    ...selection,
    focus: { analysis_result: "handle", analysis_input_id: "input" },
  });
});

it("restores a prediction group with its saved family name, without reading a current catalog", () => {
  render(
    <ReferenceReading
      research="r"
      snapshot={
        {
          kind: "predictive",
          request: { kind: "predictive", prediction_kind: "posterior" },
          selected_group_index: 1,
          value: {
            status: "complete",
            value: {
              groups: [
                { dimension: "overall", value: null },
                { dimension: "family", value: "atla1278" },
              ],
              contributions: [
                {
                  family_root: "atla1278",
                  language_classification: {
                    language_classification_root_name: "Atlantic-Congo",
                  },
                },
              ],
            },
          },
        } as unknown as ReferenceSnapshot
      }
    />,
  );
  expect(screen.getByText("Atlantic-Congo")).toBeTruthy();
  expect(screen.queryByText("atla1278")).toBeNull();
  expect(screen.queryByText("总体")).toBeNull();
  expect(workspaceApi.readReference).not.toHaveBeenCalled();
});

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
      variables: ["retained:A", "retained:B"],
      sample_variables: ["retained:A", "retained:B"],
      offset: 0,
      limit: 20,
    },
    column_bindings: { "original:A": "retained:A", "original:B": "retained:B" },
    materials: [
      {
        id: "retained:A",
        name: "原范围解释",
        measurement: { id: "source:Y", sha256: "measurement" },
        scope: {
          kind: "language",
          family_roots: ["family:A"],
          excluded_family_roots: [],
        },
      },
      {
        id: "retained:B",
        name: "另一个范围解释",
        measurement: { id: "source:Y", sha256: "measurement" },
        scope: {
          kind: "language",
          family_roots: ["family:B"],
          excluded_family_roots: [],
        },
      },
    ],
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

it("reads parallel frozen materials with their own names and scopes and reopens exact retained B", () => {
  const snapshot = parallelSnapshot();
  const onExplore = vi.fn();
  const openCard = vi.fn();
  render(
    <ReferenceReading
      research="r"
      snapshot={snapshot}
      variableNames={{ "source:Y": "同一来源变量" }}
      onExplore={onExplore}
      openCard={openCard}
    />,
  );
  const materials = screen.getByLabelText("讨论时的材料与范围");
  expect(within(materials).getByLabelText("原范围解释").textContent).toContain(
    "语系：family:A",
  );
  expect(
    within(materials).getByLabelText("另一个范围解释").textContent,
  ).toContain("语系：family:B");
  expect(screen.queryByText(/combined-union/)).toBeNull();
  const members = screen.getByRole("region", { name: "原成员" });
  expect(members.querySelectorAll("details")).toHaveLength(2);
  expect(within(members).getByText("原范围解释")).toBeTruthy();
  expect(within(members).getByText("另一个范围解释")).toBeTruthy();
  expect(
    screen.getAllByRole("button", { name: "另一个范围解释" }),
  ).toHaveLength(3);
  fireEvent.click(
    within(materials).getByRole("button", { name: "另一个范围解释" }),
  );
  expect(openCard).toHaveBeenCalledExactlyOnceWith("source:Y");
  fireEvent.click(screen.getByRole("button", { name: "在工作区查看" }));
  expect(onExplore).toHaveBeenCalledExactlyOnceWith({
    ...snapshot.request,
    query: snapshot.read_query,
    reading: { ...snapshot.request.reading, column_id: "retained:B" },
    coverage: { ...snapshot.request.coverage, column_id: "retained:B" },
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
  if (snapshot.kind !== "exploration") throw new Error("Unexpected fixture");
  snapshot.request.selection_label = "Austronesian · 323 种语言";
  snapshot.request.object_keys = ["language:original"];
  render(<ReferenceReading research="r" snapshot={snapshot} />);
  expect(
    screen.getByRole("heading", { name: "Austronesian · 323 种语言" }),
  ).toBeTruthy();
  expect(snapshot.request.object_keys).toEqual(["language:original"]);
});

it("opens the original fit on demand and restores the directed cell from a compact attachment", async () => {
  const selection = {
    variable_id: "x",
    cells: [{ from_code_id: "c", to_code_id: "a" }],
  };
  const snapshot: Extract<ReferenceSnapshot, { kind: "result" }> = {
    kind: "result",
    changes_scope: false,
    request: {
      kind: "result",
      result_handle: "saved",
      input_id: "input",
      content_result_id: "content",
      category_difference_selection: selection,
    },
    value: {
      scope: "selection",
      id: "saved",
      binding: {
        analysis_contract: "wide-additive-binary-relationship-v3",
        analysis_plan: "plan",
        analysis_revision: 1,
        analysis_input_id: "input",
        analysis_input_job: "job",
        analysis_result: "saved",
        analysis_content_result_id: "content",
      },
      value: {},
    },
  };
  const original = vi
    .spyOn(relationshipApi, "result")
    .mockResolvedValue({ id: "saved" } as Awaited<
      ReturnType<typeof relationshipApi.result>
    >);
  try {
    render(<ReferenceReading research="r" snapshot={snapshot} />);
    await waitFor(() =>
      expect(screen.getByTestId("result-position").textContent).toContain(
        "category_difference_selection",
      ),
    );
    expect(original).toHaveBeenCalledWith(
      "r",
      "saved",
      "input",
      "content",
      expect.any(AbortSignal),
    );
    expect(
      JSON.parse(screen.getByTestId("result-position").textContent!)
        .category_difference_selection,
    ).toEqual(selection);
  } finally {
    original.mockRestore();
  }
});
