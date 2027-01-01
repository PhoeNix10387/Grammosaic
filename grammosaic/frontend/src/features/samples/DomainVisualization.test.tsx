// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { DomainVisualization } from "./DomainVisualization";
import * as projection from "./spatialOverview";
import type { Visualization } from "../../shared/api/visualizations";
import {
  readResearchElementsDrop,
  RESEARCH_ELEMENT_MIME,
} from "../../shared/ResearchElement";
vi.mock("./CommonSampleDialog", () => ({
  CommonSampleDialog: ({ sampleRef, startWithFormation, focus, close }: {
    sampleRef: string;
    startWithFormation: boolean;
    focus?: { audit: { site_indices?: number[] } };
    close: () => void;
  }) => (
    <button onClick={close}>
      {sampleRef} {startWithFormation ? "formation" : "audit"} {JSON.stringify(focus?.audit.site_indices ?? [])}
    </button>
  ),
}));
vi.mock("./FrozenRecordMap", () => ({
  worldViewport: () => ({ x: 0, y: 0, k: 1 }),
  FrozenRecordMap: ({
    points,
    onSelection,
    onChoose,
  }: {
    points: { key: string; selected: boolean }[];
    onSelection: (keys: string[], op: string) => void;
    onChoose: (key: string) => void;
  }) => (
    <div>
      {points.map((p) => (
        <button key={`choose:${p.key}`} onClick={() => onChoose(p.key)}>
          查看 {p.key}
        </button>
      ))}
      {points.map((p) => (
        <button
          key={p.key}
          aria-pressed={p.selected}
          onClick={() => onSelection([p.key], "replace")}
        >
          map {p.key}
        </button>
      ))}
    </div>
  ),
}));
vi.mock("./ExplorationTopology", () => ({
  ExplorationTopology: ({
    onSelection,
    highlightedLanguageIds,
  }: {
    onSelection: (v: { languageIds: string[] }, op: string) => void;
    highlightedLanguageIds: string[];
  }) => (
    <button
      onClick={() => onSelection({ languageIds: ["node:L1"] }, "replace")}
    >
      tree {highlightedLanguageIds.join(",")}
    </button>
  ),
}));
vi.mock("./ExplorationDescription", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./ExplorationDescription")>()),
  ExplorationDescription: ({
    onPatternSelection,
  }: {
    onPatternSelection: (r: Record<string, string>) => void;
  }) => (
    <button onClick={() => onPatternSelection({ X: "unknown" })}>
      unknown pattern
    </button>
  ),
}));
afterEach(cleanup);
const value = {
  id: "v",
  research_id: "r",
  title: "原范围",
  view: "linked",
  color_variable_id: null,
  materials: [],
  data: {
    variables: [],
    observations: [],
    topology: {
      languages: [
        { language_id: "node:L1", object_key: "L1" },
        { language_id: "node:L2", object_key: "L2" },
      ],
      nodes: [],
    },
    descriptive: {
      basis: "language_equal_paired",
      variables: [],
      missing_pattern_unit: "fixed_link_or_unlinked_original",
      missing_patterns: [{ reasons: { X: "unknown" }, units: 1 }],
      sample_sites: [
        {
          language_key: "L1",
          society_key: "S1",
          object_keys: ["L1", "S1"],
          name: "First",
          longitude: 1,
          latitude: 2,
          common_usable: true,
          weight: 1,
          complete_societies: 1,
          reasons: {},
        },
        {
          language_key: "L2",
          society_key: "S2",
          object_keys: ["L2", "S2"],
          name: "Second",
          longitude: 2,
          latitude: 3,
          common_usable: false,
          weight: 0,
          complete_societies: 0,
          reasons: { X: "unknown" },
        },
      ],
    },
  },
} as unknown as Visualization;
function dragged(label: string) {
  let raw = "";
  const text = screen.getByText(label);
  fireEvent.dragStart(text.closest(".cite-selection")?.querySelector("[draggable]") ?? text.closest("[draggable]")!, {
    dataTransfer: {
      setData: (_type: string, data: string) => {
        raw = data;
      },
    },
  });
  return readResearchElementsDrop({
    types: [RESEARCH_ELEMENT_MIME],
    getData: () => raw,
  });
}
it("links map and forest by original keys and drags the exact selection", () => {
  render(<DomainVisualization value={value} />);
  fireEvent.click(screen.getByText('map ["L1","S1"]'));
  expect(screen.getByText("tree node:L1")).toBeTruthy();
  expect(dragged("1 条语言记录 · 1 条社会记录")?.references).toEqual([
    {
      kind: "visualization",
      visualization_id: "v",
      reading: "linked",
      selection_label: "1 条语言记录 · 1 条社会记录",
      object_keys: ["L1", "S1"],
    },
  ]);
  fireEvent.click(screen.getByText("tree node:L1"));
  expect(dragged("原语言 · node:L1")?.references[0]).toMatchObject({
    object_keys: ["L1"],
  });
});
it("uses authoritative missing reasons and restores original reading and members", () => {
  render(
    <DomainVisualization
      value={value}
      opening={{kind:"visualization",visualization_id:value.id,reading:"missing",object_keys:["S1"]}}
    />,
  );
  expect(screen.getByText("1 条社会记录")).toBeTruthy();
  fireEvent.click(screen.getByText("unknown pattern"));
  expect(dragged("所选缺失组合 · 1 条候选记录")?.references[0]).toMatchObject({
    reading: "missing",
    object_keys: ["L2", "S2"],
    missing_pattern: { X: "unknown" },
  });
  fireEvent.click(screen.getByText("地图与谱系"));
  expect(screen.getByText("tree node:L2")).toBeTruthy();
  fireEvent.click(screen.getByText("清除选择"));
  expect(screen.queryByText("所选缺失组合 · 1 条候选记录")).toBeNull();
  expect(dragged("原范围")?.references[0]).toEqual({
    kind: "visualization",
    visualization_id: "v",
    reading: "linked",
    observation_material_id: "__common__",
  });
});

it("separates the full sample formation from the same view's selected records", () => {
  const chart = { ...value, data: { ...value.data,
    descriptive: { ...value.data.descriptive, sample_ref: "frozen" },
  }};
  render(
    <DomainVisualization value={chart}
      opening={{kind:"visualization",visualization_id:value.id,reading:"missing",object_keys:["S1"]}} />,
  );
  fireEvent.click(screen.getByText("查看样本形成"));
  fireEvent.click(screen.getByText("frozen formation []"));
  fireEvent.click(screen.getByText("核查所选记录"));
  expect(screen.getByText("frozen audit [0]")).toBeTruthy();
});

it("resolves overlap-list viewing to original objects before discussion", () => {
  render(<DomainVisualization value={value} />);
  fireEvent.click(screen.getByText('查看 ["L1","S1"]'));
  expect(dragged("1 条语言记录 · 1 条社会记录")?.references[0]).toMatchObject({
    object_keys: ["L1", "S1"],
  });
  expect(screen.getByText("tree node:L1")).toBeTruthy();
});
it("selects common members and carries their coverage context from the paired sample bars", () => {
  const project = vi.spyOn(projection, "spatialOverview");
  const composed = {
    ...value,
    data: {
      ...value.data,
      descriptive: {
        ...value.data.descriptive,
        sample_sites: value.data.descriptive.sample_sites!.map((site) => ({
          ...site,
          common_usable: true,
        })),
        sample_variables: [],
        grouped_coverage: [
          {
            dimension: "family",
            unit: "language",
            rows: [
              {
                key: "root",
                label: "Family One",
                candidate_count: 1,
                common_count: 1,
                candidate_site_indices: [0],
                cells: [
                  {
                    variable_id: null,
                    usable_count: 1,
                    unavailable_count: 0,
                    unresolved_count: 0,
                    excluded_by_selection_count: 0,
                    usable_site_indices: [0],
                    unavailable_site_indices: [],
                    unresolved_site_indices: [],
                  },
                ],
              },
            ],
          },
        ],
      },
    },
  } as Visualization;
  render(<DomainVisualization value={composed} opening={{kind:"visualization",visualization_id:composed.id,reading:"sample"}} />);
  fireEvent.click(screen.getByRole("button", { name: "候选 1" }));
  expect(dragged("候选 1 个语言侧对象（Family One）")?.references[0]).toMatchObject({
    object_keys: ["L1", "S1"],
    coverage: { status: "candidate" },
  });
  fireEvent.click(screen.getByRole("button", { name: "共同 1" }));
  expect(project).not.toHaveBeenCalled();
  project.mockRestore();
  expect(dragged("共同样本 1 个语言侧对象（Family One）")?.references[0]).toMatchObject({
    object_keys: ["L1", "S1"],
    coverage: {
      dimension: "family",
      group_key: "root",
      variable_id: null,
      status: "usable",
    },
    reading: "sample",
  });
});

it("publishes the current domain reading and exact original selection", () => {
  const onReference = vi.fn();
  render(<DomainVisualization value={value} onReference={onReference} />);
  expect(onReference).toHaveBeenLastCalledWith({
    kind: "visualization",
    visualization_id: "v",
    reading: "linked",
    object_keys: null,
    coverage: null,
  });
  fireEvent.click(screen.getByText(/tree/));
  expect(onReference).toHaveBeenLastCalledWith(
    expect.objectContaining({
      visualization_id: "v",
      object_keys: ["L1"],
      reading: "linked",
    }),
  );
});

it.each(["linked", "phylogeny"] as const)("keeps the cited %s reading but omits empty tree controls without languages", (reading) => {
  const onReference = vi.fn();
  const data = {...value.data, topology: {...value.data.topology, languages: []}};
  const opening = {kind:"visualization" as const, visualization_id:value.id, reading, object_keys:["S1"]};
  render(<DomainVisualization value={{...value, data}} opening={opening} onReference={onReference} />);
  expect(screen.queryByRole("button", {name:/谱系/})).toBeNull();
  expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining(opening));
  if (reading === "phylogeny") {
    expect(screen.getByRole("status").textContent).toContain("没有可绘制谱系的语言条目");
    expect(screen.queryByRole("combobox", {name:"地图与谱系观察测量"})).toBeNull();
    fireEvent.click(screen.getByRole("button", {name:"地图"}));
    expect(onReference).toHaveBeenLastCalledWith(expect.objectContaining({...opening, reading:"map"}));
  }
  const map = screen.getByRole("button", {name:"地图", pressed:true});
  fireEvent.click(map);
  expect(onReference).toHaveBeenCalledTimes(reading === "linked" ? 1 : 2);
  expect(screen.getByText('map ["L1","S1"]').getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(screen.getByRole("button", {name:"共同样本"}));
  expect(screen.queryByText(/原观察与状态/)).toBeNull();
});
