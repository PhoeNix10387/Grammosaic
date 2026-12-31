// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import { useState, type ComponentProps } from "react";
import { SourceExploration, readExplorationMap } from "./SourceExploration";
import * as projection from "./spatialOverview";
import { ReaderPlaceProvider } from "../../shared/readerPlace";
import type { Study } from "../../shared/study";
import { workspaceApi } from "../../shared/api/workspace";
import { readExplorationSelection } from "../../shared/explorationSelection";
import { RESEARCH_ATTACHMENT_EVENT } from "../../shared/ResearchElement";
const modalRenderer = vi.hoisted(() => vi.fn());
vi.mock("../../shared/Modal", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../shared/Modal")>();
  return {
    Modal: (props: React.ComponentProps<typeof actual.Modal>) => {
      modalRenderer(props);
      return <actual.Modal {...props} />;
    },
  };
});
const reader = vi.hoisted(() => vi.fn());
const mapRenderer = vi.hoisted(() =>
  vi.fn(() => <svg data-testid="shared-map" />),
);
const treeRenderer = vi.hoisted(() => vi.fn(() => null));
vi.mock("../../shared/useObjectRead", () => ({
  useObjectRead: reader,
}));
vi.mock("../../shared/explorationSelection", () => ({ readExplorationSelection: vi.fn() }));
vi.mock("../../shared/api/workspace", () => ({
  workspaceApi: {
    materialScopeOptions: vi.fn(),
    explore: vi.fn(),
    exploreMap: vi.fn(),
    scopeMaterials: vi.fn(),
  },
}));
vi.mock("./FrozenRecordMap", () => ({
  FrozenRecordMap: mapRenderer,
  worldViewport: () => ({ x: 0, y: 0, k: 1 }),
}));
vi.mock("./ExplorationTopology", () => ({ ExplorationTopology: treeRenderer }));
beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});
const language = {
  id: "material:y",
  name: "Language measure",
  measurement: { id: "grambank:Y", sha256: "y" },
  scope: { kind: "language", family_roots: null, excluded_family_roots: [] },
  role: null,
  representation: null,
};
const society = {
  id: "material:x",
  name: "Society measure",
  measurement: { id: "dplace:X", sha256: "x" },
  scope: { kind: "society", society_areas: ["A"], excluded_society_areas: [] },
  role: null,
  representation: null,
};
function study() {
  return {
    server: {
      id: "research",
      bag: [],
      products: [],
      materials: [language, society],
    },
    flush: vi.fn(),
    refresh: vi.fn().mockResolvedValue(undefined),
  } as unknown as Study;
}
type Reference = ComponentProps<typeof SourceExploration>["reference"];
const materialReference = {
  kind: "exploration",
  query: {
    variables: [language.id, society.id],
    sample_variables: null,
    offset: 0,
    limit: 100,
  },
} satisfies Reference;
const emptyReference = {
  ...materialReference,
  query: { ...materialReference.query, variables: [] },
};
function Reader({
  onReferenceChange,
  initialReference = materialReference,
  ...props
}: Omit<
  ComponentProps<typeof SourceExploration>,
  "reference" | "onReferenceChange"
> & {
  onReferenceChange?: (reference: Reference) => void;
  initialReference?: Reference;
}) {
  const [reference, setReference] = useState(initialReference);
  return (
    <SourceExploration
      {...props}
      reference={reference}
      onReferenceChange={(next) => {
        setReference(next);
        onReferenceChange?.(next);
      }}
    />
  );
}
const result = {
  query: {
    variables: ["grambank:Y", "dplace:X"],
    sample_variables: null,
    offset: 0,
    limit: 100,
    family_roots: null,
    society_areas: ["A"],
  },
  total: 0,
  offset: 0,
  has_more: false,
  observations: [],
  variables: [],
  conditions: [],
  descriptive: {
    basis: "language_equal_paired",
    common_units: 0, language_count: 0, society_count: 0,
    variables: [],
    sample_variables: [],
    sample_sites: [],
    missing_patterns: [],
    common_member_keys: [],
    conditions: [],
  },
  scope_basis: "side-local",
  topology: {
    nodes: [
      {
        id: "branch",
        glottocode: "bran0001",
        name: "Named branch",
        parent_id: null,
      },
    ],
    languages: [],
  },
};
function setup() {
  reader.mockImplementation((identity: string | null, _read, _refresh, options) => ({
    value: !identity || options?.enabled === false ? undefined : identity.includes("scope-options")
      ? { nodes: [{ id: "bran0001", name: "Named branch" }], areas: ["A"] }
      : result,
    pending: false,
    retry: vi.fn(),
  }));
}
it("keeps a conditional proportion on a map round trip, scoped to the original comparison", () => {
  const data = {
    ...result,
    descriptive: {
      ...result.descriptive,
      total_weight: 4,
      common_units: 4, language_count: 4, society_count: 4,
      sample_variables: result.query.variables,
      variables: result.query.variables.map(variable_id => ({
        variable_id, kind: "nominal", categories: [], valid_units: 4, excluded_units: 0,
      })),
      pair: {
        kind: "category_category", variables: result.query.variables, points: [],
        cells: [
          { row: "a", column: "x", weight: 1, joint_proportion: 0.25, row_proportion: 1, column_proportion: 1 },
          { row: "b", column: "y", weight: 3, joint_proportion: 0.75, row_proportion: 1, column_proportion: 1 },
        ],
      },
    },
  };
  reader.mockImplementation((key) => ({ value: key ? data : undefined, pending: false, retry: vi.fn() }));
  const props = { study: study(), cards: [], openMaterials: vi.fn() };
  const reference = { ...materialReference, reading: { view: "distribution" as const } };
  const view = render(<Reader {...props} initialReference={reference} />);
  fireEvent.change(screen.getByLabelText("比例分母"), { target: { value: "row" } });
  fireEvent.click(screen.getByRole("button", { name: "地图与谱系" }));
  expect(screen.queryByLabelText("比例分母")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "分布" }));
  expect(screen.getByText("1 / 1")).toBeTruthy();
  view.rerender(<Reader {...props} study={{ ...props.study, server: { ...props.study.server, id: "another" } }} initialReference={reference} />);
  expect(screen.getByText("1 / 4")).toBeTruthy();
});
it("highlights an exact joint cell without fetching a second full observation table", () => {
  const page = {...result, has_more: true, descriptive: {
    ...result.descriptive, total_weight: 1, common_units: 1,
    sample_ref: "sample:current", sample_variables: result.query.variables,
    variables: result.query.variables.map(variable_id => ({
      variable_id, kind: "nominal", valid_units: 1, excluded_units: 0, categories: [],
    })),
    pair: {
      kind: "category_category", variables: result.query.variables, points: [],
      cells: [{row: "a", column: "b", weight: 1, joint_proportion: 1, row_proportion: 1, column_proportion: 1}],
    },
  }};
  reader.mockImplementation((key, _read, _refresh, options) => ({
    value: key && options?.enabled !== false ? page : undefined,
    pending: false,
  }));
  render(<Reader study={study()} cards={[]} openMaterials={vi.fn()}
    initialReference={{...materialReference, matrix_base: "row", reading: {view: "distribution"},
      object_keys:["grambank:a"], common_sample_ref:"sample:current", site_indices:[0]}} />);
  const limits = () => reader.mock.calls.flatMap(([id, , , options]) =>
    id?.includes("material:y") && options?.enabled !== false ? [JSON.parse(id)[1].limit] : []);
  expect(screen.getByLabelText("比例分母")).toHaveProperty("value", "row");
  expect(new Set(limits())).toEqual(new Set([100]));
  fireEvent.click(screen.getByRole("button", { name: "核对所选原行" }));
  expect(limits()).toContain(1000);
});
it.each([
  { label: "a saved pair", selection: { common_sample_ref: "sample:old", site_indices: [0] } },
  { label: "an unanchored position", selection: { site_indices: [0] } },
  { label: "a comparison", selection: { common_sample_ref: "sample:old", selection_mode: "compare" as const } },
])("prevents reusing $label on a different sample until the reader clears the selection", ({selection}) => {
  const page = {
    ...result,
    descriptive: {
      ...result.descriptive, sample_ref: "sample:new", sample_variables: result.query.variables,
      sample_sites: [{
        language_key: "language:a", society_key: "society:new", object_keys: ["language:a", "society:new"],
        name: "New pair", longitude: 20, latitude: 10, common_usable: true,
      }],
    },
  };
  reader.mockImplementation((id, _read, _refresh, options) => ({
    value: id && options?.enabled !== false ? page : undefined, pending: false,
  }));
  const changed = vi.fn();
  const query = { ...materialReference.query, member_list_ref: "list:original" };
  const reading = { view: "map" as const };
  render(<Reader study={study()} cards={[]} openMaterials={vi.fn()} onReferenceChange={changed}
    initialReference={{ ...materialReference, query, reading, ...selection,
      object_keys: ["language:a", "society:old"], selection_label: "Old pair" }} />);
  expect(mapRenderer).not.toHaveBeenCalled();
  expect(reader.mock.calls.some(([id]) => id?.includes('"object_keys"'))).toBe(false);
  expect(screen.queryByRole("toolbar", { name: "所选对象与查看" })).toBeNull();
  expect(screen.getByRole("alert").textContent).toContain("原选区");
  expect(changed).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "清除选区并查看当前样本" }));
  expect(changed).toHaveBeenCalledExactlyOnceWith({ kind: "exploration", query, reading });
  expect(screen.getByTestId("shared-map")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});
it("restores a transposed denominator and cites only the visible matrix in original axis order", () => {
  const data = {...result, descriptive: {
    ...result.descriptive, total_weight: 5, common_units: 5,
    sample_variables: result.query.variables,
    variables: result.query.variables.map(variable_id => ({
      variable_id, kind: "nominal", valid_units: 5, excluded_units: 0, categories: [],
    })),
    pair: {
      kind: "category_category", variables: result.query.variables, points: [],
      cells: Array.from({length: 5}, (_, i) => ({
        row: "a", column: String(i), weight: 1, joint_proportion: 0.2, row_proportion: 0.2, column_proportion: 1,
      })),
    },
  }};
  reader.mockImplementation(key => ({value: key ? data : undefined, pending: false}));
  const changed = vi.fn();
  render(<Reader study={study()} cards={[]} openMaterials={vi.fn()} onReferenceChange={changed}
    initialReference={{...materialReference, matrix_base: "column", reading: {view: "distribution"}}} />);
  expect(screen.getByLabelText("比例分母")).toHaveProperty("value", "row");
  expect(screen.getAllByText("1 / 1")).toHaveLength(5);
  fireEvent.change(screen.getByLabelText("比例分母"), {target: {value: "column"}});
  expect(changed.mock.lastCall?.[0].matrix_base).toBe("row");
  fireEvent.change(screen.getByLabelText("分布读法"), {target: {value: "variable:grambank:Y"}});
  expect(changed.mock.lastCall?.[0]).not.toHaveProperty("matrix_base");
  fireEvent.change(screen.getByLabelText("分布读法"), {target: {value: "main"}});
  expect(changed.mock.lastCall?.[0].matrix_base).toBe("row");
  expect(screen.getAllByText("1 / 5")).toHaveLength(5);
  fireEvent.click(screen.getByRole("button", {name: "地图与谱系"}));
  expect(changed.mock.lastCall?.[0]).not.toHaveProperty("matrix_base");
});

it("offers only the returned society collections and keeps the chosen collection in the exploration", () => {
  reader.mockReturnValue({
    pending: false,
    error: "Technical message",
    collections: [
      { id: "ea", name: "Ethnographic Atlas" },
      { id: "sccs", name: "SCCS" },
    ],
    retry: vi.fn(),
  });
  render(<Reader study={study()} cards={[]} openMaterials={vi.fn()} />);
  const collection = screen.getByRole<HTMLSelectElement>("combobox", {
    name: "社会集合",
  });
  expect(collection.value).toBe("");
  expect(screen.queryByText(/Technical message/)).toBeNull();
  fireEvent.change(collection, { target: { value: "ea" } });
  expect(collection.value).toBe("ea");
  expect(
    reader.mock.calls.some(([identity]) =>
      identity?.includes('"society_collection_id":"ea"'),
    ),
  ).toBe(true);
});

it("reads the exact registered versions and accepts returned measurement IDs", async () => {
  setup();
  const value = study();
  render(<Reader study={value} cards={[]} openMaterials={vi.fn()} />);
  await waitFor(() =>
    expect(
      screen.getByRole("heading", {
        name: "Language measure × Society measure",
      }),
    ).toBeTruthy(),
  );
  const call = reader.mock.calls.find(([identity, , , options]) => identity && options?.enabled !== false);
  expect(JSON.parse(call![0])[1]).toEqual({
    variables: ["material:y", "material:x"],
    input_materials: value.server.materials,
    sample_variables: null,
    offset: 0,
    limit: 100,
  });
  expect(screen.queryByRole("button", { name: "采用范围" })).toBeNull();
  expect(screen.queryByRole("button", { name: "原观察" })).toBeNull();
});
it("keeps one read identity when a saved list comes back with empty options", () => {
  setup();
  const props = {study:study(), cards:[], openMaterials:vi.fn(), onReferenceChange:vi.fn()};
  const initial = {...materialReference, query:{
    variables: ["material:y"], offset:0, limit:100, member_list_ref:"list:first",
  }};
  const view = render(<SourceExploration {...props} reference={initial}/>);
  const keys = () => reader.mock.calls.map(([id]) => id);
  const original = keys();
  reader.mockClear();
  view.rerender(<SourceExploration {...props} reference={{...initial, query:{
    ...initial.query, input_materials:null, sample_variables:null, pairing_from:null,
    society_collection_id:null, matching_language_source:null,
  }}}/>);
  expect(keys()).toEqual(original);
  reader.mockClear();
  view.rerender(<SourceExploration {...props} reference={{...initial, query:{
    ...initial.query, member_list_ref:"list:other",
  }}}/>);
  expect(keys()).not.toEqual(original);
});

it("clears visible data when the observation is emptied", () => {
  setup();
  const props = {
    study: study(),
    cards: [],
    openMaterials: vi.fn(),
    onReferenceChange: vi.fn(),
  };
  const view = render(
    <SourceExploration {...props} reference={materialReference} />,
  );
  view.rerender(<SourceExploration {...props} reference={emptyReference} />);
  expect(screen.getByRole("heading", { name: "选择研究材料" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "定义与来源" })).toBeNull();
  expect(props.onReferenceChange).not.toHaveBeenCalled();
});

it("opens the material shelf from an empty observation instead of starting a separate discovery route", () => {
  setup();
  const value = study();
  const openMaterials = vi.fn();
  render(
    <Reader
      study={value}
      initialReference={emptyReference}
      cards={[]}
      openMaterials={openMaterials}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "打开全部材料" }));
  expect(openMaterials).toHaveBeenCalledOnce();
  expect(screen.queryByRole("button", { name: "寻找变量" })).toBeNull();
});
it("opens explicit scope work without mutating the exploration or saving materials", () => {
  setup();
  const onScope = vi.fn();
  const onReferenceChange = vi.fn();
  render(
    <Reader
      study={study()}
      cards={[]}
      openMaterials={vi.fn()}
      onScope={onScope}
      onReferenceChange={onReferenceChange}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "范围" }));
  expect(onScope).toHaveBeenCalledOnce();
  expect(workspaceApi.scopeMaterials).not.toHaveBeenCalled();
  expect(onReferenceChange).not.toHaveBeenCalled();
});
it("full-map reads accept server-resolved query identities and reject partial results", async () => {
  vi.mocked(workspaceApi.exploreMap).mockResolvedValue(result as never);
  await expect(
    readExplorationMap(
      "research",
      { variables: ["material:y"], offset: 0, limit: 100 },
      new AbortController().signal,
    ),
  ).resolves.toEqual(result);
  vi.mocked(workspaceApi.exploreMap).mockResolvedValue({
    ...result,
    has_more: true,
  } as never);
  await expect(
    readExplorationMap(
      "research",
      { variables: ["material:y"], offset: 0, limit: 100 },
      new AbortController().signal,
    ),
  ).rejects.toThrow("完整范围");
});

it("defaults multi-variable map and tree to server-labelled common members", () => {
  const grouped = {
    ...result,
    descriptive: {
      basis: "language_equal_paired",
      sample_variables: ["grambank:Y", "dplace:X"],
      common_member_keys: ["language:ok", "society:ok", "society:two"],
      common_units: 2, language_count: 1, society_count: 2,
      variables: [],
      sample_sites: [
        {
          language_key: "language:ok",
          society_key: "society:ok",
          object_keys: ["language:ok", "society:ok"],
          common_usable: true,
          complete_societies: 2,
          weight: 0.5,
          longitude: 22,
          latitude: 12,
          name: "语言 → 社会一",
        },
        {
          language_key: "language:ok",
          society_key: "society:two",
          object_keys: ["language:ok", "society:two"],
          common_usable: true,
          complete_societies: 2,
          weight: 0.5,
          longitude: 23,
          latitude: 13,
          name: "语言 → 社会二",
        },
        {
          language_key: "language:no-link",
          society_key: null,
          object_keys: ["language:no-link"],
          common_usable: false,
          complete_societies: 0,
          weight: null,
          longitude: 21,
          latitude: 11,
          name: "无固定连接语言",
        },
        {
          language_key: "language:unknown",
          society_key: "society:unknown",
          object_keys: ["language:unknown", "society:unknown"],
          common_usable: null,
          complete_societies: null,
          weight: null,
          longitude: 24,
          latitude: 14,
          name: "未知候选",
        },
        {
          language_key: "language:unlocated",
          society_key: "society:unlocated",
          object_keys: ["language:unlocated", "society:unlocated"],
          common_usable: false,
          complete_societies: 0,
          weight: null,
          longitude: null,
          latitude: null,
          name: "未知社会位置",
        },
      ],
    },
    topology: {
      ...result.topology,
      languages: [
        { language_id: "language:ok", object_key: "language:ok" },
        { language_id: "language:no-link", object_key: "language:no-link" },
      ],
    },
    observations: [
      {
        variable_id: "grambank:Y",
        object_key: "language:ok",
        object_id: "one",
        unit: "original_language_record",
        latitude: 10,
        longitude: 20,
        unit_usable: true,
        status: "usable",
      },
      {
        variable_id: "grambank:Y",
        object_key: "language:no-link",
        object_id: "two",
        unit: "original_language_record",
        latitude: 11,
        longitude: 21,
        unit_usable: true,
        status: "usable",
      },
      {
        variable_id: "dplace:X",
        object_key: "society:ok",
        object_id: "society",
        unit: "original_society_record",
        latitude: 12,
        longitude: 22,
        unit_usable: true,
        status: "usable",
      },
    ],
  };
  reader.mockReturnValue({ value: grouped, pending: false, retry: vi.fn() });
  const onReferenceChange = vi.fn();
  render(
    <Reader
      study={study()}
      cards={[]}
      initialMode="map"
      openMaterials={vi.fn()}
      onReferenceChange={onReferenceChange}
    />,
  );
  expect(
    (screen.getByLabelText("地图着色变量") as HTMLSelectElement).value,
  ).toBe("__common__");
  const { points, onSelection } = (
    mapRenderer.mock.calls.at(-1) as unknown as [
      {
        points: {
          key: string;
          state: string;
          eligible: string;
          sector: number | null;
          longitude: number;
          latitude: number;
        }[];
        onSelection: (keys: string[], operation: "replace", area?: string) => void;
      },
    ]
  )[0];
  expect(points).toHaveLength(4);
  expect(points.filter((point) => point.state === "usable")).toHaveLength(2);
  expect(points[0]).toMatchObject({
    sector: 0.5,
    eligible: "yes",
    longitude: 22,
    latitude: 12,
  });
  expect(points[1]).toMatchObject({ sector: 0.5, eligible: "yes" });
  expect(points[2]).toMatchObject({ sector: 0, eligible: "no" });
  expect(points[3]).toMatchObject({ sector: null, eligible: "unknown" });
  expect(
    points.find((point) => point.key.includes("language:no-link"))!.state,
  ).toBe("unavailable");
  const coverage = (
    treeRenderer.mock.calls.at(-1) as unknown as [
      { coverage: { byLanguage: Map<string, string> } },
    ]
  )[0].coverage;
  expect(coverage.byLanguage.get("language:ok")).toBe("usable");
  expect(coverage.byLanguage.get("language:no-link")).toBe("unavailable");
  expect(
    screen
      .getByRole("group", { name: "当前图形的颜色图例" })
      .closest(".spatial-workbench"),
  ).toBeTruthy();
  expect(screen.queryByRole("button", { name: "图例与样本条件" })).toBeNull();
  expect(treeRenderer).toHaveBeenLastCalledWith(
    expect.objectContaining({ measurementId: null }),
    undefined,
  );
  act(() => onSelection([points[0].key], "replace"));
  expect(onReferenceChange).toHaveBeenLastCalledWith(
    expect.objectContaining({
      object_keys: ["language:ok", "society:ok"],
      selection_label: "1 条语言记录 · 1 条社会记录",
    }),
  );
  act(() => onSelection([points[0].key], "replace", "Inner Asia"));
  expect(onReferenceChange.mock.lastCall?.[0].selection_label).toContain("Inner Asia");
  fireEvent.change(screen.getByLabelText("地图着色变量"), {
    target: { value: "dplace:X" },
  });
  expect(treeRenderer).toHaveBeenLastCalledWith(
    expect.objectContaining({
      measurementId: "dplace:X",
      measurementMode: "availability",
    }),
    undefined,
  );
  fireEvent.click(screen.getByRole("button", { name: "取值" }));
  expect(treeRenderer).toHaveBeenLastCalledWith(
    expect.objectContaining({
      measurementId: "dplace:X",
      measurementMode: "value",
    }),
    undefined,
  );
  fireEvent.change(screen.getByLabelText("地图着色变量"), {
    target: { value: "__common__" },
  });
  expect(treeRenderer).toHaveBeenLastCalledWith(
    expect.objectContaining({
      measurementId: null,
      measurementMode: "availability",
    }),
    undefined,
  );
});

it("expands the same graph without remounting it and attaches the material-ID reading", () => {
  reader.mockReturnValue({ value: {
    ...result, descriptive: { ...result.descriptive, sample_sites: [{
      language_key: "language:one", object_keys: ["language:one"], latitude: 10, longitude: 20,
    }] },
  }, pending: false, retry: vi.fn() });
  render(
    <Reader
      study={study()}
      cards={[]}
      initialMode="map"
      openMaterials={vi.fn()}
    />,
  );
  const graph = screen.getByTestId("shared-map");
  fireEvent.click(screen.getByRole("button", { name: "放大当前图形并讨论" }));
  expect(screen.getByRole("dialog").contains(graph)).toBe(true);
  expect(modalRenderer.mock.calls.at(-1)![0].discussionReference).toEqual({
    kind: "exploration",
    reading: { view: "map", variable_id: "grambank:Y" },
    query: {
      variables: ["material:y", "material:x"],
      sample_variables: null,
      offset: 0,
      limit: 100,
    },
  });
  fireEvent.click(screen.getByRole("button", { name: "关闭窗口" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByTestId("shared-map")).toBe(graph);
});

it("restores externally supplied selections and publishes distribution selection by original object key", () => {
  setup();
  const measurementIds = [language.measurement.id, society.measurement.id];
  const descriptive = {
    basis: "language_equal_paired",
    variables: measurementIds.map((variable_id) => ({
      variable_id,
      kind: "nominal",
      categories: [],
      valid_units: 1,
      excluded_units: 0,
    })),
    common_units: 1,
    language_count: 1, society_count: 1,
    candidate_unit: "fixed_link_or_unlinked_original",
    sample_variables: measurementIds,
    missing_patterns: [],
    sample_sites: [
      {
        language_key: "language:a",
        society_key: "society:b",
        object_keys: ["language:a", "society:b"],
        common_usable: true,
      },
    ],
  };
  reader.mockImplementation((identity: string | null) => ({
    value: identity ? { ...result, descriptive } : undefined,
    pending: false,
    retry: vi.fn(),
  }));
  const onReferenceChange = vi.fn();
  const props = {
    study: study(),
    cards: [],
    openMaterials: vi.fn(),
    onReferenceChange,
  };
  const initial = {
    ...materialReference,
    reading: { view: "distribution", variable_id: society.measurement.id },
    object_keys: ["society:b"],
  } satisfies Reference;
  const view = render(<SourceExploration {...props} reference={initial} />);
  expect(
    (screen.getByRole("combobox", { name: "分布读法" }) as HTMLSelectElement)
      .value,
  ).toBe("variable:dplace:X");
  expect(screen.getByRole("toolbar", { name: "所选对象与查看" })).toBeTruthy();
  expect(onReferenceChange).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: "高亮共同样本" })).toBeNull();
  const missingReference = {
    ...initial,
    reading: { ...initial.reading, view: "missing" as const },
  };
  view.rerender(<SourceExploration {...props} reference={missingReference} />);
  fireEvent.click(screen.getByRole("button", { name: "全部有效" }));
  expect(onReferenceChange).toHaveBeenLastCalledWith({
    ...missingReference,
    query: { ...missingReference.query, input_materials: props.study.server.materials },
    object_keys: ["language:a", "society:b"],
    coverage: null,
    missing_pattern: {},
    selection_label: "共同有效样本 · 1 条候选记录",
  });
  view.rerender(<SourceExploration {...props} reference={initial} />);
  fireEvent.change(screen.getByLabelText("分布读法"), {
    target: { value: "variable:grambank:Y" },
  });
  expect(onReferenceChange).toHaveBeenLastCalledWith({
    ...initial,
    reading: { view: "distribution", variable_id: language.measurement.id },
  });
  reader.mockClear();
  onReferenceChange.mockClear();
  view.rerender(
    <SourceExploration {...props} reference={initial} active={false} />,
  );
  expect(reader.mock.calls.every(([identity]) => identity === null)).toBe(true);
  expect(screen.queryByRole("toolbar", { name: "所选对象与查看" })).toBeNull();
  expect(onReferenceChange).not.toHaveBeenCalled();
});

it("pairs domain measurement axes using exact material IDs while retaining the group sample", () => {
  setup();
  const third = {
    ...language,
    id: "material:z",
    measurement: { id: "grambank:Z", sha256: "z" },
  };
  const alternate = {
    ...language,
    id: "material:y-alternate",
    scope: { ...language.scope, family_roots: ["bran0001"] },
  };
  const materials = [alternate, language, society, third];
  const current = study();
  const studyValue = {
    ...current,
    server: { ...current.server, materials },
  } as Study;
  const group = [language, society, third];
  const descriptive = {
    basis: "language_equal_paired",
    common_units: 0, language_count: 0, society_count: 0,
    variables: group.map(({ measurement }) => ({
      variable_id: measurement.id,
      kind: "nominal",
      categories: [],
    })),
    sample_variables: group.map(({ measurement }) => measurement.id),
    missing_patterns: [],
  };
  reader.mockImplementation((identity: string | null) => ({
    value: identity ? { ...result, descriptive } : undefined,
    pending: false,
    retry: vi.fn(),
  }));
  const onReferenceChange = vi.fn();
  const reference = {
    ...materialReference,
    query: { ...materialReference.query, variables: group.map(({ id }) => id) },
  };
  render(
    <SourceExploration
      study={studyValue}
      cards={[]}
      openMaterials={vi.fn()}
      reference={reference}
      onReferenceChange={onReferenceChange}
    />,
  );
  fireEvent.click(screen.getAllByRole("button", { name: "选作第一轴" })[0]);
  fireEvent.click(screen.getAllByRole("button", { name: "与此变量联看" })[0]);
  expect(onReferenceChange).toHaveBeenCalledExactlyOnceWith({
    kind: "exploration",
    reading: { view: "distribution", variable_id: null },
    query: {
      ...reference.query,
      variables: [language.id, society.id],
      sample_variables: reference.query.variables,
    },
  });
});

it("keeps a tree reading when its map and tree tab is already active", () => {
  reader.mockReturnValue({value: { ...result, topology: { ...result.topology, languages: [{language_id: "language:a", object_key: "language:a"}] } }, pending: false});
  const onReferenceChange = vi.fn();
  render(<SourceExploration study={study()} cards={[]} openMaterials={vi.fn()}
    reference={{...materialReference, reading: {view:"phylogeny", variable_id:null}}}
    onReferenceChange={onReferenceChange} />);
  fireEvent.click(screen.getByRole("button", {name:"地图与谱系"}));
  expect(onReferenceChange).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", {name:"分布"}));
  expect(onReferenceChange).toHaveBeenLastCalledWith(expect.objectContaining({
    reading: expect.objectContaining({view:"distribution"}),
  }));
});

it("opens missing selections as joint coverage without changing material scope", () => {
  const project = vi.spyOn(projection, "spatialOverview");
  reader.mockReturnValue({value: { ...result, topology: { ...result.topology, languages: [{language_id: "language:a", object_key: "language:a"}] } }, pending: false});
  const onReferenceChange = vi.fn();
  const initial = {
    ...materialReference,
    reading: { view: "missing", variable_id: society.measurement.id },
    object_keys: ["language:a", "society:b"],
  } satisfies Reference;
  render(
    <SourceExploration
      study={study()}
      cards={[]}
      openMaterials={vi.fn()}
      reference={initial}
      onReferenceChange={onReferenceChange}
    />,
  );
  expect(screen.queryByRole("button", { name: "查看空间分布" })).toBeNull();
  expect(project).not.toHaveBeenCalled();
  project.mockRestore();
  fireEvent.click(screen.getByRole("button", { name: "地图与谱系" }));
  expect(onReferenceChange).toHaveBeenLastCalledWith({
    ...initial,
    reading: { view: "map", variable_id: null },
  });
  expect(screen.queryByRole("button", { name: "在谱系中查看" })).toBeNull();
  expect(workspaceApi.scopeMaterials).not.toHaveBeenCalled();
});

it.each([
  { scope: { kind: "language" as const, family_roots: ["changed"] } },
  { included_codes: ["1"] },
  { adoption: { id: language.id, digest: "b".repeat(64) } },
])("refreshes current exploration when the same material changes %o", (change) => {
  reader.mockReturnValue({});
  const current = study();
  const view = render(
    <Reader study={current} cards={[]} openMaterials={vi.fn()} />,
  );
  const initialKeys = reader.mock.calls.map(([key]) => key);
  reader.mockClear();
  current.server.materials = current.server.materials.map((item) =>
    item.id === language.id
      ? { ...item, ...change }
      : item,
  );
  view.rerender(<Reader study={current} cards={[]} openMaterials={vi.fn()} />);
  const changedKeys = reader.mock.calls.map(([key]) => key);
  expect(changedKeys).not.toEqual(initialKeys);
});

it("restores and attaches the exact parallel material column while retaining measurement provenance", () => {
  const alternative = {
    ...language,
    id: "material:y-alternative",
    name: "Alternative language reading",
  };
  const currentStudy = study();
  currentStudy.server.materials = [
    language,
    alternative,
  ] as typeof currentStudy.server.materials;
  const columns = [language.id, alternative.id];
  const reasons = { [alternative.id]: "source_missing" };
  const data = {
    ...result,
    query: {
      ...result.query,
      variables: [language.measurement.id, language.measurement.id],
      column_ids: columns,
    },
    variables: columns.map((column_id) => ({
      variable_id: language.measurement.id,
      column_id,
      unit: "original_language_record",
    })),
    descriptive: {
      ...result.descriptive,
      basis: "language_equal",
      sample_variables: [language.measurement.id, language.measurement.id],
      sample_column_ids: columns,
      candidate_unit: "original_language",
      missing_pattern_unit: "original_language",
      candidate_units: 1,
      common_units: 0,
      missing_patterns: [{ reasons, units: 1 }],
      sample_sites: [{
        language_key: "language:one",
        society_key: null,
        object_keys: ["language:one"],
        common_usable: false,
        name: "Language one",
        latitude: 10,
        longitude: 20,
        reasons,
      }],
      variables: columns.map((column_id) => ({
        variable_id: language.measurement.id,
        column_id,
        kind: "nominal",
        categories: [],
        valid_units: 1,
        excluded_units: 0,
      })),
    },
  };
  reader.mockImplementation((identity: string | null) => ({
    value: identity ? data : undefined,
    pending: false,
    retry: vi.fn(),
  }));
  const onReferenceChange = vi.fn();
  render(
    <Reader
      study={currentStudy}
      cards={[]}
      openMaterials={vi.fn()}
      onReferenceChange={onReferenceChange}
      initialReference={{
        ...materialReference,
        query: { ...materialReference.query, variables: columns },
        reading: {
          view: "distribution",
          variable_id: language.measurement.id,
          column_id: alternative.id,
        },
      }}
    />,
  );
  const selector = screen.getByRole("combobox", {
    name: "分布读法",
  }) as HTMLSelectElement;
  expect(selector.value).toBe(`variable:${alternative.id}`);
  expect(
    screen.getByRole("option", {
      name: "Alternative language reading（单变量）",
    }),
  ).toBeTruthy();
  fireEvent.change(selector, { target: { value: `variable:${language.id}` } });
  expect(onReferenceChange.mock.calls.at(-1)![0].reading).toEqual({
    view: "distribution",
    variable_id: language.measurement.id,
    column_id: language.id,
  });
  fireEvent.click(screen.getByRole("button", { name: "地图与谱系" }));
  const mapSelector = screen.getByRole("combobox", { name: "地图着色变量" });
  fireEvent.change(mapSelector, { target: { value: alternative.id } });
  expect(onReferenceChange.mock.calls.at(-1)![0].reading).toEqual({
    view: "map",
    variable_id: language.measurement.id,
    column_id: alternative.id,
  });
  fireEvent.click(screen.getByRole("button", { name: "放大当前图形并讨论" }));
  expect(
    modalRenderer.mock.calls.at(-1)![0].discussionReference.reading.column_id,
  ).toBe(alternative.id);
  fireEvent.click(screen.getByRole("button", { name: "关闭窗口" }));
  fireEvent.click(screen.getByRole("button", { name: "覆盖与缺失" }));
  fireEvent.click(screen.getByRole("button", { name: /^Alternative language reading 来源缺失/ }));
  const attachment = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attachment, { once: true });
  fireEvent.click(screen.getByRole("button", { name: "就此提问" }));
  expect(attachment.mock.calls[0][0].detail.references).toEqual([
    expect.objectContaining({
      query: expect.objectContaining({ variables: columns }),
      reading: { view: "missing", variable_id: language.measurement.id, column_id: alternative.id },
      missing_pattern: reasons,
      object_keys: ["language:one"],
    }),
  ]);
});

it("keeps explicit material names and read keys after current copies change or disappear", () => {
  reader.mockReturnValue({});
  const current = study();
  const reference: Reference = {
    ...materialReference,
    query: {
      ...materialReference.query,
      input_materials: current.server.materials,
    },
  };
  const props = {
    study: current,
    cards: [],
    openMaterials: vi.fn(),
    reference,
    onReferenceChange: vi.fn(),
  };
  const view = render(<SourceExploration {...props} />);
  const initialKeys = reader.mock.calls.map(([key]) => key);
  reader.mockClear();
  current.server.materials = current.server.materials.map(item => ({
    ...item,
    name: "New name",
    adoption: { id: item.id, digest: "c".repeat(64) },
    included_codes: ["1"],
  }));
  view.rerender(<SourceExploration {...props} />);
  expect(reader.mock.calls.map(([key]) => key)).toEqual(initialKeys);
  reader.mockClear();
  current.server.materials = [];
  view.rerender(<SourceExploration {...props} />);
  expect(reader.mock.calls.map(([key]) => key)).toEqual(initialKeys);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toContain(
    language.name,
  );
});

it("discusses a selected missing pattern with its exact material and keeps joint coloring on the map", () => {
  const reasons = { [language.id]: "source_missing" };
  const data = {
    ...result,
    query: { ...result.query, variables: [language.measurement.id], column_ids: [language.id] },
    descriptive: {
      ...result.descriptive,
      basis: "language_equal",
      sample_variables: [language.measurement.id],
      sample_column_ids: [language.id],
      candidate_unit: "original_language",
      missing_pattern_unit: "original_language",
      candidate_units: 1,
      common_units: 0,
      missing_patterns: [{ reasons, units: 1 }],
      sample_sites: [{
        language_key: "language:one",
        society_key: null,
        object_keys: ["language:one"],
        common_usable: false,
        name: "Language one",
        latitude: 10,
        longitude: 20,
        reasons,
      }],
    },
    topology: {
      ...result.topology,
      languages: [{ language_id: "language:one", object_key: "language:one" }],
    },
  };
  reader.mockReturnValue({ value: data, pending: false });
  const query = { ...materialReference.query, variables: [language.id] };
  render(
    <Reader
      study={study()}
      cards={[]}
      openMaterials={vi.fn()}
      initialReference={{
        ...materialReference,
        query,
        reading: {
          view: "missing",
          variable_id: language.measurement.id,
          column_id: language.id,
        },
      }}
    />,
  );
  fireEvent.change(screen.getByLabelText("完整性读法"), { target: { value: "joint" } });
  fireEvent.click(screen.getByRole("button", { name: /^来源缺失，/ }));
  fireEvent.click(screen.getByRole("button", { name: "地图与谱系" }));
  expect(screen.getByLabelText("地图着色变量")).toHaveProperty("value", "__common__");
  expect(treeRenderer).toHaveBeenLastCalledWith(expect.objectContaining({
    measurementId: null,
    highlightedLanguageIds: ["language:one"],
  }), undefined);
  const attachment = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attachment, { once: true });
  fireEvent.click(screen.getByRole("button", { name: "就此提问" }));
  expect(attachment.mock.calls[0][0].detail.references).toEqual([
    expect.objectContaining({
      kind: "exploration",
      query: { ...query, input_materials: [language] },
      reading: { view: "map", variable_id: null },
      missing_pattern: reasons,
      object_keys: ["language:one"],
    }),
  ]);
});

it("compares the selected object's rows across variables without changing the sample or dropping zeros", () => {
  const row = { variable_id: "grambank:Y", object_key: "language:one", object_id: "one",
    name: "First", glottocode: "firs1000", raw_value: 0, observation_id: "r1", status: "usable" };
  const observations = [
    row,
    ...Array.from({length: 100}, (_, i) => ({
      ...row, object_key: "other" + i, name: "Other", glottocode: "othe1000",
    })),
    { ...row, variable_id: "dplace:X", observation_id: null, raw_value: null, status: "no_observation" },
  ];
  const group = { dimension:"family", group_key:"family-a", status:"candidate" } as const;
  const descriptive = { ...result.descriptive, sample_sites:[{
    object_keys:["language:one"], language_key:"language:one", society_key:null,
    common_usable:false, reasons:{"dplace:X":"no_observation"},
  }], grouped_coverage: [{
    dimension: group.dimension, unit:"language", rows:[{
      label:"Family A", key:group.group_key, candidate_count:1, common_count:0, candidate_site_indices:[0],
      cells:[{
        variable_id:null, usable_count:0, unavailable_count:1, unresolved_count:0,
        usable_site_indices:[], unavailable_site_indices:[0], unresolved_site_indices:[],
      }],
    }],
  }] };
  reader.mockReturnValue({ value: { ...result, descriptive, observations, total: observations.length }, pending: false });
  const changed = vi.fn();
  render(<Reader study={study()} cards={[]} openMaterials={vi.fn()} onReferenceChange={changed}
    initialReference={{ ...materialReference, coverage:group, object_keys: ["language:one"], reading: {view: "missing"} }} />);
  fireEvent.click(screen.getByRole("button", { name: "核对所选原行" }));
  expect(changed.mock.lastCall?.[0]).toMatchObject({
    query: materialReference.query, object_keys: ["language:one"], reading: { view: "table" },
  });
  const table = within(screen.getByRole("region", { name: "原观察表" }));
  expect(table.getAllByRole("row")).toHaveLength(3);
  expect(table.getByText("0")).toBeTruthy();
  expect(table.getByText("无原观察")).toBeTruthy();
  expect(table.getByText(/已选 1 个语言侧对象.*无原观察/)).toBeTruthy();
  fireEvent.click(table.getByRole("checkbox", { name: /仅所选对象/ }));
  expect(table.queryByText(/已选 1 个语言侧对象.*无原观察/)).toBeNull();
  fireEvent.click(table.getByRole("button", { name: "下一页" }));
  expect(table.getByText("101–102")).toBeTruthy();
  fireEvent.change(table.getByRole("searchbox"), {target: {value: "FIRS1000"}});
  expect(table.getByText("1–2")).toBeTruthy();
  expect(table.getAllByText("First")).toHaveLength(2);
  expect(changed).toHaveBeenCalledTimes(1);
});

it("restores the original observation search, row page and scroll without filtering a different set of measurements", () => {
  const observations=Array.from({length:116},(_,i)=>({
    variable_id:"grambank:Y",object_key:"lang"+i,object_id:"lang"+i,name:"Lang "+(i+1),
    raw_value:1,observation_id:"obs"+i,status:"usable",
  }));
  reader.mockReturnValue({value:{...result,observations,total:observations.length},pending:false});
  const places={};
  const open=(query=materialReference.query)=>
    render(<ReaderPlaceProvider value={places}>
      <Reader study={study()} cards={[]} openMaterials={vi.fn()} onReferenceChange={vi.fn()}
        initialReference={{...materialReference,query,reading:{view:"table"}}}/>
    </ReaderPlaceProvider>);
  const table=()=>within(screen.getByRole("region",{name:"原观察表"}));
  const frame=()=>document.querySelector(".observation-table-scroll")!;
  const first=open();
  fireEvent.change(table().getByRole("searchbox"),{target:{value:"LANG"}});
  fireEvent.click(table().getByRole("button",{name:"下一页"}));
  fireEvent.scroll(frame(),{target:{scrollTop:227,scrollLeft:95}});
  first.unmount();
  const returned=open();
  expect(table().getByRole("searchbox")).toHaveProperty("value","LANG");
  expect(table().getByText("101–116")).toBeTruthy();
  expect([frame().scrollTop,frame().scrollLeft]).toEqual([227,95]);
  expect(JSON.stringify(places)).not.toContain("obs101");
  returned.unmount();
  open({...materialReference.query,variables:["grambank:Y"]});
  expect(table().getByRole("searchbox")).toHaveProperty("value","");
  expect(table().getByText("1–100")).toBeTruthy();
  expect(frame().scrollTop).toBe(0);
});

it("keeps the original denominator until explicitly comparing and audits one side without replacing the selection", () => {
  const column = language.id;
  const observations = ["a", "b", "c", "d"].map((id, index) => ({
    variable_id: language.measurement.id, column_id: column,
    object_id: id, object_key: "wals:" + id, name: "Entry " + id,
    unit: "original_language_record", observation_id: index === 1 ? null : id,
    glottocode: "same1234", value: index === 1 ? null : index === 3 ? "2" : "1",
    unit_usable: index !== 1, status: index === 1 ? "no_observation" : "usable",
  }));
  function summary(valid: number, missing: number, first: number) {
    return {
      ...result.descriptive,
      candidate_units: valid + missing, common_units: valid, basis: "language_equal",
      candidate_unit: "original_language", sample_variables: [column], sample_column_ids: [column],
      variables: [{
        column_id: column, variable_id: language.measurement.id, kind: "nominal",
        valid_units: valid, excluded_units: missing, exclusion_reasons: {no_observation: missing},
        categories: [
          {code: "1", label: "First order", weight: first, proportion: first / valid},
          {code: "2", label: "Second order", weight: valid - first, proportion: (valid - first) / valid},
        ],
      }],
    };
  }
  const data = {
    ...result, observations, total: observations.length,
    query: {...result.query, variables: [language.measurement.id], column_ids: [column]},
    descriptive: {...summary(3, 1, 2), sample_ref: "sample-v1"},
  };
  const keys = ["wals:a", "wals:b"];
  const query = {...materialReference.query, variables: [column]};
  const changed = vi.fn();
  reader.mockImplementation(identity => ({pending: false, value: !identity ? undefined :
    identity.includes('"object_keys"') ? {
      selected: summary(1, 1, 1), remainder: summary(2, 0, 1),
      selected_objects: keys, remainder_objects: ["wals:c", "wals:d"], shared_objects: [],
    } : data}));
  render(<Reader study={study()} cards={[]} openMaterials={vi.fn()} onReferenceChange={changed}
    initialReference={{...materialReference, query, object_keys: keys}} />);
  expect(screen.getByRole("button", {name: "统计全体"}).getAttribute("aria-pressed")).toBe("true");
  expect(screen.getAllByText("统计全体")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", {name: "统计全体"}));
  expect(screen.getByText("2 / 3")).toBeTruthy();
  expect(screen.getByText("高亮 1")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: "与其余比较"}));
  fireEvent.click(screen.getByRole("button", {name: "与其余比较"}));
  const left = within(screen.getByRole("region", {name: "选区统计"}));
  const right = within(screen.getByRole("region", {name: "其余统计"}));
  expect(left.getByText("1 / 1")).toBeTruthy();
  expect(right.getAllByText("1 / 2")).toHaveLength(2);
  fireEvent.click(left.getByRole("button", {name: "无原观察 1"}));
  expect(screen.getByText("Entry b")).toBeTruthy();
  expect(screen.queryByText("Entry c")).toBeNull();
  expect(changed).toHaveBeenCalledTimes(1);
  expect(changed.mock.lastCall?.[0]).toMatchObject({
    query, object_keys: keys, selection_mode: "compare", common_sample_ref: "sample-v1",
  });
});

it("reopens the selected denominator with the versions used to read both pages after a category edit", async () => {
  const { useObjectRead } = await vi.importActual<typeof import("../../shared/useObjectRead")>(
    "../../shared/useObjectRead",
  );
  reader.mockImplementation(useObjectRead);
  const source = { ...language, adoption: { id: language.id, digest: "a".repeat(64) } };
  const current = study();
  current.server.materials = [source] as typeof current.server.materials;
  const query = {
    variables: [source.id], member_list_ref: "list:one", offset: 0, limit: 1,
  };
  const observations = ["1", "2"].map(value => ({
    variable_id: source.measurement.id, column_id: source.id, object_key: "language:" + value,
    object_id: value, unit: "original_language_record", unit_usable: true, status: "usable", value,
  }));
  const data = {
    ...result, query: { ...result.query, variables: [source.measurement.id], column_ids: [source.id] },
    observations, total: 2,
    descriptive: {
      ...result.descriptive, sample_ref: "sample:before", basis: "language_equal",
      candidate_unit: "original_language", candidate_units: 2, common_units: 2,
      sample_variables: [source.measurement.id], sample_column_ids: [source.id],
      variables: [{
        column_id: source.id, variable_id: source.measurement.id, kind: "nominal",
        valid_units: 2, excluded_units: 0, categories: ["1", "2"].map(code => ({
          code, label: code, weight: 1, proportion: 0.5,
        })),
      }],
    },
  };
  vi.mocked(workspaceApi.explore).mockResolvedValueOnce({
    ...data, has_more: true, observations: observations.slice(0, 1),
  } as never);
  vi.mocked(workspaceApi.exploreMap).mockResolvedValue(data as never);
  const changed = vi.fn();
  const props = { study: current, cards: [], openMaterials: vi.fn(), onReferenceChange: changed };
  const view = render(<Reader {...props} initialReference={{ kind: "exploration", query }} />);
  fireEvent.click(await screen.findByTitle("选择完整有效分母"));
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  const selected = changed.mock.calls[0][0];
  expect(selected).toMatchObject({
    object_keys: ["language:1", "language:2"], common_sample_ref: "sample:before",
    query: { ...query, input_materials: [source] },
  });
  expect(vi.mocked(workspaceApi.explore).mock.calls[0][1].input_materials).toEqual([source]);
  view.unmount();
  current.server.materials = [{
    ...source, included_codes: ["1"], adoption: { id: source.id, digest: "b".repeat(64) },
  }] as typeof current.server.materials;
  render(<Reader {...props} initialReference={JSON.parse(JSON.stringify(selected))} />);
  await screen.findByRole("toolbar", { name: "所选对象与查看" });
  expect(vi.mocked(workspaceApi.exploreMap).mock.lastCall?.[1]).toMatchObject({
    variables: query.variables, member_list_ref: query.member_list_ref, input_materials: [source],
  });
  const attachment = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attachment, { once: true });
  fireEvent.click(screen.getByRole("button", { name: "就此提问" }));
  expect(attachment.mock.calls[0][0].detail.references[0]).toMatchObject(selected);
  expect(current.server.materials[0].included_codes).toEqual(["1"]);
});

it("fetches hidden sample columns only on inspection and keeps each society with its own side", async () => {
  const {useObjectRead} = await vi.importActual<typeof import("../../shared/useObjectRead")>(
    "../../shared/useObjectRead",
  );
  reader.mockImplementation(useObjectRead);
  const query = {...materialReference.query, variables: [language.id],
    input_materials: study().server.materials.map(item => ({ ...item, included_codes: ["original"] })),
    sample_variables: [language.id, society.id], member_list_ref: "list:frozen"};
  const sample_ref = "sample:paired";
  const summary = {
    ...result.descriptive, sample_ref, sample_column_ids: query.sample_variables,
    candidate_units: 1, common_units: 1, language_count: 1, society_count: 1,
    variables: [{column_id: language.id, variable_id: language.measurement.id,
      kind: "nominal", valid_units: 1, excluded_units: 0, categories: []}],
  };
  const row = {column_id: language.id, variable_id: language.measurement.id,
    object_key: "grambank:a", name: "Shared language", status: "usable",
    unit: "original_language_record", value: "a", unit_usable: true};
  const societies = ["one", "two"].map(id => ({...row, column_id: society.id,
    variable_id: society.measurement.id, unit: "original_society_record",
    object_key: "dplace:" + id, name: "Society " + id}));
  const data = {...result, total: 1, observations: [row], descriptive: summary,
    query: {...result.query, column_ids: query.variables}};
  const hidden = {...data, observations: societies, total: 2};
  vi.mocked(workspaceApi.exploreMap)
    .mockResolvedValueOnce(data as never)
    .mockResolvedValueOnce({...hidden, descriptive: {...summary, sample_ref: "changed"}} as never)
    .mockResolvedValueOnce(hidden as never);
  vi.mocked(readExplorationSelection).mockResolvedValue({
    selected: summary, remainder: summary, shared_objects: [row.object_key],
    selected_objects: [row.object_key, societies[0].object_key],
    remainder_objects: [row.object_key, societies[1].object_key],
  } as never);
  render(<Reader study={study()} cards={[]} openMaterials={vi.fn()}
    initialReference={{...materialReference, query, object_keys: [societies[0].object_key],
      selection_mode: "compare", common_sample_ref: sample_ref}} />);
  const [left, right] = await screen.findAllByRole("button", {name: "核对原对象"});
  expect(workspaceApi.exploreMap).toHaveBeenCalledOnce();
  expect(vi.mocked(workspaceApi.exploreMap).mock.lastCall?.[1]).toMatchObject({
    ...query, limit: 1000,
  });
  fireEvent.click(left);
  expect((await screen.findByRole("alert")).textContent).toContain("样本版本");
  expect(screen.queryByText("Society one")).toBeNull();
  fireEvent.click(screen.getByRole("button", {name: "重试读取"}));
  expect(await screen.findByText("Society one")).toBeTruthy();
  expect(screen.getByText("Shared language")).toBeTruthy();
  expect(screen.queryByText("Society two")).toBeNull();
  expect(vi.mocked(workspaceApi.exploreMap).mock.lastCall?.[1]).toMatchObject({
    ...query, variables: [society.id], limit: 1000,
  });
  fireEvent.click(screen.getByRole("button", {name: "关闭窗口"}));
  fireEvent.click(right);
  expect(await screen.findByText("Society two")).toBeTruthy();
  expect(screen.queryByText("Society one")).toBeNull();
  expect(workspaceApi.exploreMap).toHaveBeenCalledTimes(3);
});
