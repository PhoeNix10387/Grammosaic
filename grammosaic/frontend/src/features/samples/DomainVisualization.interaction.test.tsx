// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import { DomainVisualization } from "./DomainVisualization";
import { selectedSampleReading } from "./spatialOverview";
import {
  visualizationsApi,
  type Visualization,
  type VisualizationReference,
} from "../../shared/api/visualizations";
import {
  readResearchElementsDrop,
  RESEARCH_ATTACHMENT_EVENT,
  RESEARCH_ELEMENT_MIME,
} from "../../shared/ResearchElement";

vi.mock("./FrozenRecordMap", () => ({
  worldViewport: () => ({ x: 0, y: 0, k: 1 }),
  FrozenRecordMap: ({ points }: any) => (
    <div>
      {points.map((p: any) => (
        <span key={p.key} data-testid={p.key} data-selected={p.selected}>
          {p.name}
        </span>
      ))}
    </div>
  ),
}));
beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});

it("opens the saved highlight, publishes a changed selection, and can return to the captured objects", () => {
  const value = { ...fixture(), initial_object_keys: ["S1"] };
  const onReference = vi.fn();
  const view = render(<DomainVisualization value={value} opening={{kind:"visualization", visualization_id:"v", reading:"linked"}} onReference={onReference} />);
  expect(screen.getByTestId('["L","S1"]').getAttribute("data-selected")).toBe("true");
  expect(screen.getByTestId('["L","S2"]').getAttribute("data-selected")).toBe("false");
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({ object_keys: ["S1"] }));
  fireEvent.click(screen.getByRole("button", { name: "高亮原语言 Language one" }));
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({ object_keys: ["L"] }));
  const attachment = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attachment, { once: true });
  fireEvent.click(screen.getByRole("button", { name: "就此提问" }));
  expect(attachment.mock.calls[0][0].detail.references[0].object_keys).toEqual(["L"]);
  view.rerender(<DomainVisualization value={value} opening={{kind:"visualization", visualization_id:"v", reading:"linked", object_keys:["S2"]}} onReference={onReference} />);
  expect(screen.getByTestId('["L","S1"]').getAttribute("data-selected")).toBe("false");
  expect(screen.getByTestId('["L","S2"]').getAttribute("data-selected")).toBe("true");
  view.rerender(<DomainVisualization value={value} opening={{kind:"visualization", visualization_id:"v", reading:"linked", object_keys:null}} onReference={onReference} />);
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({ object_keys: null }));
  expect(screen.getByTestId('["L","S1"]').getAttribute("data-selected")).toBe("false");
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
function fixture(): Visualization {
  const variables = ["Y", "X", "Z"].map((id) => ({
    variable_id: id,
    unit: id === "Y" ? "original_language_record" : "original_society_record",
    definition: {
      database: id === "Y" ? "grambank" : "dplace",
      meaning: { name: id, definition: "Source definition" },
      values: {
        unit: id === "X" ? "等级" : null,
        codes: [
          { ID: "a", Name: "甲类" },
          { ID: "b", Name: "乙类" },
        ],
      },
    },
  }));
  const row = (
    variable_id: string,
    object_key: string,
    name: string,
    value: string | null,
  ) => ({
    variable_id,
    object_key,
    object_id: object_key,
    name,
    value,
    raw_value: value,
    status: value === null ? "null_value" : "usable",
    unit:
      variable_id === "Y"
        ? "original_language_record"
        : "original_society_record",
    unit_usable: value !== null,
    unit_observation_count: 1,
    latitude: 1,
    longitude: 2,
    source: "source",
    family_root: "family",
    family_name: "Family",
  });
  return {
    id: "v",
    research_id: "r",
    title: "共同资料",
    view: "phylogeny",
    color_variable_id: null,
    materials: variables.map((v) => ({
      id: v.variable_id,
      name: v.variable_id,
      measurement: { id: v.variable_id, sha256: "x" },
    })),
    data: {
      query: { variables: ["Y", "X", "Z"] },
      variables,
      observations: [
        row("Y", "L", "Language one", "a"),
        row("X", "S1", "Society one", "a"),
        row("Z", "S1", "Society one", null),
        row("X", "S2", "Society two", null),
        row("Z", "S2", "Society two", "b"),
      ],
      topology: {
        nodes: [
          { id: "root", name: "Family", glottocode: "family", parent_id: null },
          {
            id: "leaf",
            name: "Language one",
            glottocode: "lang0001",
            parent_id: "root",
          },
        ],
        edges: [{ parent_id: "root", child_id: "leaf" }],
        display_root_ids: ["root"],
        missing_node_ids: [],
        languages: [
          {
            language_id: "L",
            object_key: "L",
            name: "Language one",
            glottocode: "lang0001",
            node_id: "leaf",
            state: "mapped",
            missing_node_ids: [],
          },
        ],
        language_count: 1,
        unknown_language_count: 0,
      },
      descriptive: {
        basis: "language_equal_paired",
        sample_variables: ["Y", "X", "Z"],
        candidate_unit: "fixed_link_or_unlinked_original",
        missing_pattern_unit: "fixed_link_or_unlinked_original",
        candidate_units: 2,
        common_units: 0,
        language_count: 0,
        society_count: 0,
        contribution_count: 0,
        total_weight: 0,
        common_member_keys: [],
        variables: variables.map((v) => ({
          variable_id: v.variable_id,
          kind: "nominal",
          categories: [
            { code: "a", label: "甲类" },
            { code: "b", label: "乙类" },
          ],
          valid_units: 1,
          excluded_units: 0,
        })),
        missing_patterns: [
          { reasons: { Z: "null_value" }, units: 1 },
          { reasons: { X: "null_value" }, units: 1 },
        ],
        sample_sites: [
          {
            language_key: "L",
            society_key: "S1",
            object_keys: ["L", "S1"],
            name: "Society one",
            common_usable: false,
            complete_societies: 0,
            weight: null,
            latitude: 1,
            longitude: 2,
            reasons: { Z: "null_value" },
          },
          {
            language_key: "L",
            society_key: "S2",
            object_keys: ["L", "S2"],
            name: "Society two",
            common_usable: false,
            complete_societies: 0,
            weight: null,
            latitude: 3,
            longitude: 4,
            reasons: { X: "null_value" },
          },
        ],
        conditions: [],
      },
    },
  } as unknown as Visualization;
}
it("links missing pattern to exact map connection and opens the same original correspondence for discussion", async () => {
  vi.spyOn(visualizationsApi, "observations").mockResolvedValue(
    fixture().data.observations,
  );
  const select = vi.fn();
  render(
    <DomainVisualization
      value={fixture()}
      opening={{kind:"visualization", visualization_id:"v", reading:"missing"}}
      onSelection={select}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: /^空值，Z / }));
  expect(select).toHaveBeenLastCalledWith(["L", "S1"]);
  expect(screen.queryByRole("button", { name: /在(地图|谱系)中查看/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "地图" }));
  expect(screen.getByTestId('["L","S1"]').getAttribute("data-selected")).toBe(
    "true",
  );
  expect(screen.getByTestId('["L","S2"]').getAttribute("data-selected")).toBe(
    "false",
  );
  fireEvent.click(screen.getByRole("button", { name: "查看社会对应" }));
  const dialog = screen.getByRole("dialog");
  expect(
    await within(dialog).findByRole("heading", { name: "Language one" }),
  ).toBeTruthy();
  fireEvent.click(within(dialog).getByRole("button", { name: "Society two" }));
  expect(select).toHaveBeenLastCalledWith(["L", "S2"]);
  let raw = "";
  fireEvent.dragStart(dialog.querySelector(".research-element")!, {
    dataTransfer: { setData: (_type: string, value: string) => (raw = value) },
  });
  expect(
    readResearchElementsDrop({
      types: [RESEARCH_ELEMENT_MIME],
      getData: () => raw,
    })?.references[0],
  ).toMatchObject({
    kind: "visualization",
    visualization_id: "v",
    object_keys: ["L", "S2"],
  });
});
it("clears the missing-pattern highlight when a linked view supplies another selection", () => {
  const value = fixture();
  const { rerender } = render(
    <DomainVisualization value={value} opening={{kind:"visualization", visualization_id:"v", reading:"missing", object_keys:[]}} />,
  );
  fireEvent.click(screen.getByRole("button", { name: /^空值，Z / }));
  const table = screen.getByRole("table", { name: "联合完整性组合" });
  expect(table.querySelector("tr[data-selected]")).toBeTruthy();
  rerender(
    <DomainVisualization
      value={value}
      opening={{kind:"visualization", visualization_id:"v", reading:"missing", object_keys:["L", "S2"]}}
    />,
  );
  expect(table.querySelector("tr[data-selected]")).toBeNull();
});
it("opens a real leaf correspondence from the graphical tree, without a second independent state", async () => {
  vi.spyOn(visualizationsApi, "observations").mockResolvedValue(
    fixture().data.observations,
  );
  render(<DomainVisualization value={fixture()} />);
  expect(
    document.querySelector(".classification-canvas foreignObject"),
  ).toBeNull();
  fireEvent.doubleClick(
    screen.getByRole("button", { name: "高亮原语言 Language one" }),
  );
  const correspondence = screen.getByRole("dialog", { name: "语言与社会对应" });
  expect(
    await within(correspondence).findByRole("heading", {
      name: "Language one",
    }),
  ).toBeTruthy();
  expect(correspondence.textContent).toContain("Society one");
  expect(correspondence.textContent).toContain("Society two");
  expect(correspondence.textContent).not.toContain("observation_id");
});

it("shares the selected original measurement across the map, forest, legend and discussion", () => {
  const onReference = vi.fn();
  const onSelection = vi.fn();
  render(
    <DomainVisualization
      value={fixture()}
      opening={{kind:"visualization", visualization_id:"v", reading:"linked", observation_material_id:"Y"}}
      onReference={onReference}
      onSelection={onSelection}
    />,
  );
  const measure = screen.getByRole("combobox", { name: "地图与谱系观察测量" });
  expect(screen.getByTestId('["L","S1"]')).toBeTruthy();
  expect(
    screen.getByRole("button", { name: "高亮原语言 Language one" }),
  ).toBeTruthy();
  fireEvent.click(screen.getByLabelText("其他分类操作"));
  fireEvent.click(screen.getByRole("button", { name: "原分类边" }));
  expect(
    screen.getByRole("button", { name: /Family · Y · 原语言 1/ }),
  ).toBeTruthy();
  fireEvent.change(measure, { target: { value: "X" } });
  expect(screen.queryByTestId("L")).toBeNull();
  expect(screen.getByTestId('["L","S2"]')).toBeTruthy();
  const glyph = screen.getByRole("button", {
    name: /Family · X · 配对原社会 2/,
  });
  fireEvent.click(glyph);
  expect(onSelection).toHaveBeenLastCalledWith(["S1", "S2"]);
  expect(onReference).toHaveBeenLastCalledWith(
    expect.objectContaining({
      observation_material_id: "X",
      object_keys: ["S1", "S2"],
    }),
  );
  const key = screen.getByRole("group", { name: "当前图形的颜色图例" });
  expect(key.closest(".domain-linked")).toBeTruthy();
  expect(within(key).getByRole("list", { name: "当前取值颜色" })).toBeTruthy();
  expect(within(key).queryByRole("button")).toBeNull();
  fireEvent.change(measure, { target: { value: "__common__" } });
  expect(screen.getByTestId('["L","S1"]').getAttribute("data-selected")).toBe(
    "true",
  );
  expect(
    screen.queryByRole("button", { name: /Family · X · 配对原社会/ }),
  ).toBeNull();
  expect(onReference).toHaveBeenLastCalledWith(
    expect.objectContaining({
      observation_material_id: "__common__",
      object_keys: ["S1", "S2"],
    }),
  );
});

it("keeps the missing combination exact while restoring joint coverage in spatial views", () => {
  const onReference = vi.fn();
  render(
    <DomainVisualization
      value={fixture()}
      opening={{kind:"visualization", visualization_id:"v", reading:"missing", observation_material_id:"Y"}}
      onReference={onReference}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: /^空值，Z / }));
  fireEvent.click(screen.getByRole("button", { name: "地图" }));
  expect(
    screen.getByRole("combobox", { name: "地图与谱系观察测量" }),
  ).toHaveProperty("value", "__common__");
  expect(onReference).toHaveBeenLastCalledWith(
    expect.objectContaining({
      reading: "map",
      observation_material_id: "__common__",
      object_keys: ["L", "S1"],
    }),
  );
  expect(screen.getByTestId('["L","S2"]').getAttribute("data-selected")).toBe(
    "false",
  );
  const attachment = vi.fn();
  window.addEventListener(RESEARCH_ATTACHMENT_EVENT, attachment, { once: true });
  fireEvent.click(screen.getByRole("button", { name: "就此提问" }));
  expect(attachment.mock.calls[0][0].detail.references).toEqual([
    expect.objectContaining({
      kind: "visualization",
      reading: "map",
      missing_pattern: { Z: "null_value" },
      object_keys: ["L", "S1"],
    }),
  ]);
  fireEvent.click(screen.getByRole("button", { name: "查看所选成员" }));
  const members = screen.getByRole("dialog", { name: "所选成员" });
  expect(members.textContent).toContain("Society one");
  expect(members.textContent).toContain("同一对象可对应多条来源记录");
  expect(within(members).getByText("来源记录标识")).toBeTruthy();
  expect(within(members).getByText("S1")).toBeTruthy();
  expect(members.textContent).not.toContain("Society two");
  fireEvent.click(within(members).getByRole("button", { name: "关闭窗口" }));
  expect(onReference.mock.calls.at(-1)?.[0].object_keys).toEqual(["L", "S1"]);
  fireEvent.click(screen.getByRole("button", { name: "清除选择" }));
  expect(onReference).toHaveBeenLastCalledWith(
    expect.objectContaining({ object_keys: null }),
  );
});

it("keeps paired matrix rows against actual pairs without discarding unpaired endpoints", () => {
  const { data } = fixture();
  expect(selectedSampleReading(data, {missing_pattern: {Z: "null_value"}}).audit.base).toBe("corresponding");
  expect(selectedSampleReading(data, {missing_pattern: {}}).audit.base).toBe("corresponding");
  expect(selectedSampleReading(data, {missing_pattern: {__link__: "unpaired"}}).audit.base).toBe("candidates");
  expect(selectedSampleReading(data, {object_keys: ["L"]}).audit.base).toBe("candidates");
});

it("restores members and joint coloring from a missing-pattern selector alone", () => {
  const onReference = vi.fn();
  render(
    <DomainVisualization
      value={{ ...fixture(), color_variable_id: "Y", initial_object_keys: ["S2"] }}
      opening={{kind:"visualization", visualization_id:"v", reading:"linked", missing_pattern:{ Z: "null_value" }}}
      onReference={onReference}
    />,
  );
  expect(screen.getByRole("combobox", { name: "地图与谱系观察测量" }))
    .toHaveProperty("value", "__common__");
  expect(screen.getByTestId('["L","S1"]').getAttribute("data-selected")).toBe("true");
  expect(screen.getByTestId('["L","S2"]').getAttribute("data-selected")).toBe("false");
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({
    object_keys: ["L", "S1"],
    missing_pattern: { Z: "null_value" },
  }));
});

it("keeps a cited pair within one language until an explicit new selection", () => {
  const value = fixture();
  const onReference = vi.fn();
  const opening: VisualizationReference = {
    kind: "visualization", visualization_id: "v", reading: "linked",
    object_keys: ["L"], site_indices: [1], selection_mode: "compare",
    matrix_base: "row", selection_label: "原分析的第二组对应",
  };
  render(<DomainVisualization value={value} opening={opening} onReference={onReference} />);
  expect(screen.getByTestId('["L","S1"]').getAttribute("data-selected")).toBe("false");
  expect(screen.getByTestId('["L","S2"]').getAttribute("data-selected")).toBe("true");
  const cited = onReference.mock.calls.at(-1)?.[0];
  expect(cited).toMatchObject(opening);
  expect(selectedSampleReading(value.data, cited).audit.site_indices).toEqual([1]);
  expect(selectedSampleReading(value.data, {object_keys:["L","S2"]}).audit.site_indices).toEqual([1]);
  fireEvent.click(screen.getByRole("button", { name: "高亮原语言 Language one" }));
  const next = onReference.mock.calls.at(-1)?.[0];
  expect(next.site_indices).toBeUndefined();
  expect(next.selection_mode).toBeUndefined();
  expect(next.matrix_base).toBeUndefined();
  expect(next.selection_label).not.toBe(opening.selection_label);
  expect(selectedSampleReading(value.data, next).audit.site_indices).toEqual([0,1]);
});

it("reads only the chosen object's frozen observations on demand without changing the discussion", async () => {
  const value = fixture();
  const [language, other] = value.data.observations;
  const read = vi.spyOn(visualizationsApi, "observations").mockResolvedValue([
    {...language, ordinal: 11, raw_code: "original-1"},
    {...other, ordinal: 12, raw_code: "related-only"},
    {...language, ordinal: 13, raw_code: "original-2"},
  ]);
  const onReference = vi.fn();
  render(<DomainVisualization value={value}
    opening={{kind:"visualization", visualization_id:"v", reading:"map", object_keys:["L"]}}
    onReference={onReference} />);
  fireEvent.click(screen.getByRole("button", {name:"查看所选成员"}));
  const members = within(screen.getByRole("dialog", {name:"所选成员"}));
  expect(read).not.toHaveBeenCalled();
  const expand = members.getByRole("button", {name:"Language one"});
  fireEvent.click(expand);
  expect(await members.findByText("original-1")).toBeTruthy();
  expect(read).toHaveBeenCalledWith("r", "v", "L", expect.any(AbortSignal));
  expect(members.getByText("original-2")).toBeTruthy();
  expect(members.queryByText("related-only")).toBeNull();
  expect(members.getAllByRole("button", {name:"查看变量定义"})).toHaveLength(2);
  fireEvent.click(expand);
  expect(members.queryByText("original-1")).toBeNull();
  expect(onReference).toHaveBeenCalledTimes(1);
});

it("retains a human readable tree selection label in the discussion reference", () => {
  const onReference = vi.fn();
  render(<DomainVisualization value={fixture()} onReference={onReference} />);
  fireEvent.click(screen.getByRole("button", { name: "高亮原语言 Language one" }));
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({
    selection_label: "Language one · 1 条语言记录",
    object_keys: ["L"],
  }));
});

it("filters only the saved observation table and keeps the exact highlighted society", () => {
  const value = { ...fixture(), initial_object_keys: ["S1"] };
  const changed = vi.fn();
  render(<DomainVisualization value={value} opening={{kind:"visualization", visualization_id:"v", reading:"sample"}} onSelection={changed} />);
  expect(screen.getByText(/统计范围沿用保存时/)).toBeTruthy();
  const disclosure = screen.getByText(/原观察与状态/);
  fireEvent.click(disclosure);
  const observations = within(disclosure.closest("details")!);
  expect(observations.getAllByRole("row")).toHaveLength(6);
  fireEvent.click(observations.getByRole("checkbox", {name: /仅所选对象/}));
  expect(observations.getAllByRole("row")).toHaveLength(3);
  expect(observations.getAllByText("Society one")).toHaveLength(2);
  expect(observations.queryByText("Society two")).toBeNull();
  expect(changed).not.toHaveBeenCalled();
});

it("leaves zero candidate counts readable without turning them into clear-selection actions", () => {
  const onSelection = vi.fn();
  render(<DomainVisualization value={fixture()} onSelection={onSelection}
    opening={{kind:"visualization", visualization_id:"v", reading:"sample", object_keys:["S1"]}} />);
  const sample = within(screen.getByRole("region", {name:"样本对象"}));
  expect(sample.getByText("共同可用 · 0 候选项").closest("button")).toBeNull();
  expect(sample.queryByRole("button", {name:/· 0 候选项/})).toBeNull();
  expect(screen.getByText("原社会 · Society one")).toBeTruthy();
  expect(onSelection).not.toHaveBeenCalled();
  fireEvent.click(sample.getByRole("button", {name:"未共同可用 · 2 候选项"}));
  expect(onSelection).toHaveBeenCalledWith(["L", "S1", "S2"]);
  fireEvent.click(screen.getByRole("button", {name:"谱系"}));
  expect(screen.getByRole("button", {name:"高亮原语言 Language one"})).toBeTruthy();
  expect(onSelection).toHaveBeenCalledOnce();
});
