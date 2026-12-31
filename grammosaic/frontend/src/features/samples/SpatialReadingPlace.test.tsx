// @vitest-environment jsdom
import { StrictMode } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  ReaderPlaceProvider,
  type ReaderPlaces,
} from "../../shared/readerPlace";
import {
  workspaceApi,
  type ExplorationResult,
} from "../../shared/api/workspace";
import type { Study } from "../../shared/study";
import type { VisualizationDrawing } from "../../shared/api/visualizations";
import { DomainVisualization } from "./DomainVisualization";
import { ExplorationTopology } from "./ExplorationTopology";
import { FrozenRecordMap, recordMapProjection } from "./FrozenRecordMap";
import { SavedSampleDistribution } from "./SavedSampleDistribution";
import { SourceExploration } from "./SourceExploration";
import { classificationFixture } from "./__fixtures__/classification";
import basemap from "./__fixtures__/reference-basemap.json";

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify(basemap)));
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const camera = (selector = ".member-map") =>
  document.querySelector(selector + " svg > g")!.getAttribute("transform");
const button = (name: string) => screen.getByRole("button", { name });
const world = "translate(0,0) scale(1)";

const material = (id: string, code = "a") => ({
  id,
  name: id,
  measurement: { id, sha256: "identity" },
  included_codes: [code],
  scope: { kind: "language" },
});
function sample() {
  const ids = ["Y", "X"];
  const rows = ids.map((id) => ({
    variable_id: id,
    object_key: "original:L0",
    object_id: "L0",
    name: "Language",
    unit: "original_language_record",
    unit_usable: true,
    unit_observation_count: 1,
    latitude: 15,
    longitude: 22,
    value: "a",
    raw_value: "a",
    status: "usable",
  }));
  return {
    query: { variables: ids },
    offset: 0,
    has_more: false,
    total: 2,
    observations: rows,
    variables: ids.map((id) => ({
      variable_id: id,
      unit: "original_language_record",
    })),
    topology: classificationFixture(),
    descriptive: {
      sample_ref: "same-source",
      basis: "language_equal",
      sample_variables: ids,
      variables: ids.map((id) => ({
        variable_id: id,
        kind: "nominal",
        categories: [{ code: "a", label: "A" }],
      })),
      missing_patterns: [],
      conditions: [],
      sample_sites: [
        {
          name: "Language",
          latitude: 15,
          longitude: 22,
          common_usable: true,
          object_keys: ["original:L0"],
          language_key: "original:L0",
          society_key: null,
          weight: 1,
          reasons: {},
        },
      ],
    },
  };
}

it("restores an exploration layout and filtering only for its original material scope", async () => {
  const places: ReaderPlaces = {};
  const publish = vi.fn();
  vi.spyOn(workspaceApi, "exploreMap").mockResolvedValue(
    sample() as unknown as ExplorationResult,
  );
  const source = (code: string) => {
    const study = {
      server: {
        id: "study",
        materials: [material("Y", code), material("X")],
        bag: [],
      },
    } as unknown as Study;
    return (
      <ReaderPlaceProvider value={places}>
        <SourceExploration
          study={study}
          cards={[]}
          openMaterials={vi.fn()}
          onReferenceChange={publish}
          reference={{
            kind: "exploration",
            query: { variables: ["Y", "X"], offset: 0, limit: 100 },
            reading: { view: "map", variable_id: "Y" },
            object_keys: ["original:L0"],
          }}
        />
      </ReaderPlaceProvider>
    );
  };
  const first = render(source("a"));
  fireEvent.click(await screen.findByRole("button", { name: "地图" }));
  fireEvent.click(button("取值"));
  fireEvent.click(screen.getByLabelText("隐藏缺失值"));
  fireEvent.click(button("地图放大"));
  const view = camera();
  expect(view).toContain("scale(1.5)");
  first.unmount();
  const second = render(source("a"));
  expect(await screen.findByRole("button", { name: "地图" })).toHaveProperty(
    "ariaPressed",
    "true",
  );
  expect(button("取值").getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByLabelText("隐藏缺失值")).toHaveProperty("checked", true);
  // D3 applies the viewport in an effect after the map controls mount.
  await waitFor(() => expect(camera()).toBe(view));
  second.rerender(source("b"));
  await waitFor(() =>
    expect(button("并列").getAttribute("aria-pressed")).toBe("true"),
  );
  expect(screen.getByLabelText("隐藏缺失值")).toHaveProperty("checked", false);
  await waitFor(() => expect(camera()).toBe(world));
  expect(publish).not.toHaveBeenCalled();
  expect(JSON.stringify(places)).not.toContain("original:L0");
});

it("separates map cameras by observation and lets an explicit incoming reference select its own reading", () => {
  const value = {
    id: "chart",
    research_id: "study",
    title: "测量",
    view: "linked",
    data: sample(),
    materials: [material("Y"), material("X")],
    color_variable_id: "Y",
  } as unknown as VisualizationDrawing;
  const places: ReaderPlaces = {};
  const onReference = vi.fn();
  const page = (explicit = false) => (
    <ReaderPlaceProvider value={places}>
      <DomainVisualization
        value={value}
        onReference={onReference}
        opening={explicit ? {kind:"visualization",visualization_id:value.id,
          reading:"phylogeny",observation_material_id:"X",object_keys:["original:L1"]} : undefined}
      />
    </ReaderPlaceProvider>
  );
  const first = render(page());
  fireEvent.click(button("地图"));
  fireEvent.click(button("地图放大"));
  const original = camera();
  fireEvent.change(screen.getByLabelText("地图与谱系观察测量"), {
    target: { value: "X" },
  });
  expect(camera()).toBe(world);
  fireEvent.change(screen.getByLabelText("地图与谱系观察测量"), {
    target: { value: "Y" },
  });
  expect(camera()).toBe(original);
  first.unmount();
  const restored = render(page());
  expect(camera()).toBe(original);
  expect(button("地图").getAttribute("aria-pressed")).toBe("true");
  restored.unmount();
  render(page(true));
  expect(button("谱系").getAttribute("aria-pressed")).toBe("true");
  expect(onReference).toHaveBeenLastCalledWith(
    expect.objectContaining({
      object_keys: ["original:L1"],
      observation_material_id: "X",
      reading: "phylogeny",
    }),
  );
});

it("reveals the joint population when arriving from another column to examine a gap", () => {
  const data = sample();
  data.descriptive.sample_sites[0].common_usable = false;
  const value = {
    id: "chart",
    research_id: "study",
    title: "测量",
    view: "map",
    data,
    materials: [material("Y"), material("X")],
    color_variable_id: null,
  } as unknown as VisualizationDrawing;
  render(
    <ReaderPlaceProvider value={{}}>
      <DomainVisualization value={value} />
    </ReaderPlaceProvider>,
  );
  fireEvent.click(screen.getByLabelText("隐藏缺失值"));
  fireEvent.change(screen.getByLabelText("地图与谱系观察测量"), {
    target: { value: "X" },
  });
  fireEvent.click(button("共同样本"));
  fireEvent.click(button("地图"));
  expect(screen.getByLabelText("地图与谱系观察测量")).toHaveProperty(
    "value",
    "__common__",
  );
  expect(screen.getByLabelText("隐藏缺失值")).toHaveProperty("checked", false);
  expect(document.querySelector("g.member-map-object")).toBeTruthy();
});

it("restores the actual geographic centre and a nearby search without serializing its objects", () => {
  const places: ReaderPlaces = {};
  const points = Array.from({ length: 20 }, (_, i) => ({
    key: "source-object-" + i,
    name: "Language " + i,
    role: "language",
    longitude: 30,
    latitude: 15,
    state: "usable",
    stateLabel: "有观察",
    selected: false,
    muted: false,
  }));
  let width = 835;
  const height = 574;
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    () => ({ width, height }) as DOMRect,
  );
  const choose = vi.fn();
  const content = (cursor: ReaderPlaces) => (
    <StrictMode>
      <ReaderPlaceProvider value={cursor}>
        <FrozenRecordMap
          placeKey="map-a"
          points={points}
          label="原位置"
          onChoose={choose}
        />
      </ReaderPlaceProvider>
    </StrictMode>
  );
  const geoCentre = () => {
    const [x, y, k] = camera()!
      .match(/-?[\d.]+/g)!
      .map(Number);
    return recordMapProjection(width, height).invert!([
      (width / 2 - x) / k,
      (height / 2 - y) / k,
    ])!;
  };
  const first = render(content(places));
  fireEvent.click(button("地图放大"));
  fireEvent.keyDown(screen.getByRole("group", { name: "原位置" }), {
    key: "ArrowRight",
  });
  const centre = geoCentre();
  expect(camera()).toContain("scale(1.5)");
  fireEvent.click(first.container.querySelector("g.member-map-object")!);
  fireEvent.change(screen.getByLabelText("查找附近对象"), {
    target: { value: "Language 1" },
  });
  fireEvent.click(button("下一页附近对象"));
  expect(screen.getByText(/2 \/ 2.*11 项/)).toBeTruthy();
  first.unmount();
  const serialized = JSON.stringify(places);
  expect(serialized).not.toContain("source-object-19");
  expect(serialized).not.toContain("longitude");
  width = 1195;
  render(content(JSON.parse(serialized)));
  expect(geoCentre()[0]).toBeCloseTo(centre[0], 5);
  expect(geoCentre()[1]).toBeCloseTo(centre[1], 5);
  expect(screen.getByLabelText("查找附近对象")).toHaveProperty(
    "value",
    "Language 1",
  );
  expect(screen.getByText(/2 \/ 2.*11 项/)).toBeTruthy();
  expect(choose).not.toHaveBeenCalled();
});

it("records a wheel zoom even when leaving before the delayed end of the gesture", () => {
  const places: ReaderPlaces = {};
  const open = () =>
    render(
      <ReaderPlaceProvider value={places}>
        <FrozenRecordMap
          placeKey="wheel"
          points={[]}
          label="原位置"
          onChoose={vi.fn()}
        />
      </ReaderPlaceProvider>,
    );
  const first = open();
  fireEvent.wheel(screen.getByRole("group", { name: "原位置" }), {
    deltaY: -150,
    clientX: 230,
    clientY: 200,
  });
  const moved = camera();
  expect(moved).not.toBe(world);
  first.unmount();
  open();
  expect(camera()).toBe(moved);
});

it("keeps classification branches, camera and search when revisiting a population, independently of selection", () => {
  const places: ReaderPlaces = {};
  const select = vi.fn();
  const tree = (
    population = "first",
    measurement = "Y",
    keys: string[] = [],
  ) => (
    <ReaderPlaceProvider value={places}>
      <ExplorationTopology
        topology={classificationFixture()}
        layoutKey={population}
        placeKey={population + measurement}
        onSelection={select}
        selectedObjects={keys}
      />
    </ReaderPlaceProvider>
  );
  const first = render(tree());
  fireEvent.click(button("原分类边"));
  fireEvent.change(screen.getByLabelText("查找分类名称或 Glottocode"), {
    target: { value: "internal" },
  });
  fireEvent.change(screen.getByLabelText("直达分类"), {
    target: { value: "internal" },
  });
  fireEvent.keyDown(screen.getByRole("group", { name: /分类树画布/ }), {
    key: "+",
  });
  fireEvent.keyDown(screen.getByRole("group", { name: /分类树画布/ }), {
    key: "ArrowDown",
  });
  const position = camera(".classification-forest");
  first.rerender(tree("first", "Y", ["original:L1"]));
  expect(camera(".classification-forest")).toBe(position);
  first.rerender(tree("first", "X"));
  expect(button("聚焦分类 Original dialect")).toBeTruthy();
  expect(camera(".classification-forest")).not.toBe(position);
  first.rerender(tree());
  expect(camera(".classification-forest")).toBe(position);
  fireEvent.click(button("查找语言"));
  fireEvent.change(screen.getByLabelText("查找原语言"), {
    target: { value: "L" },
  });
  fireEvent.click(button("下一组语言"));
  expect(screen.getByText("7–7 / 7")).toBeTruthy();
  first.unmount();
  const second = render(tree());
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(button("聚焦分类 Original dialect")).toBeTruthy();
  expect(camera(".classification-forest")).toBe(position);
  fireEvent.click(button("查找语言"));
  expect(screen.getByLabelText("查找原语言")).toHaveProperty("value", "L");
  expect(screen.getByText("7–7 / 7")).toBeTruthy();
  second.rerender(tree("second"));
  expect(screen.getByRole("group", { name: /分类冠图画布/ })).toBeTruthy();
  expect(camera(".classification-forest")).toBe(world);
  expect(select).not.toHaveBeenCalled();
});

it("isolates same-size table subsets and restores their split ratio, map and member search", async () => {
  const places: ReaderPlaces = {};
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    if (!url.includes("distribution"))
      return new Response(JSON.stringify(basemap));
    const rows: number[] = JSON.parse(String(init?.body));
    return new Response(
      JSON.stringify({
        records: rows.length,
        unidentified_records: 0,
        topology: classificationFixture(),
        source_rows_by_language: { L0: rows },
        points: [
          {
            key: "map-0",
            language_id: "L0",
            name: "Language",
            longitude: 12,
            latitude: 16,
          },
        ],
      }),
    );
  });
  const table = (rows: number[]) => (
    <ReaderPlaceProvider value={places}>
      <SavedSampleDistribution
        path="/distribution"
        title="研究样本"
        back={vi.fn()}
        origin="数表"
        rows={rows}
        source={{ researchId: "r", runId: "run", name: "records.csv" }}
        tableText={"glottocode,name\nL0,Alpha\nL0,Beta\nL0,Gamma\nL0,Delta"}
      />
    </ReaderPlaceProvider>
  );
  const page = render(table([0, 2]));
  const divider = await screen.findByRole("separator");
  fireEvent.keyDown(divider, { key: "ArrowRight" });
  const share = divider.getAttribute("aria-valuenow");
  expect(share).not.toBe("50");
  fireEvent.click(button("地图放大"));
  const before = camera();
  fireEvent.click(button("成员"));
  const search = await screen.findByLabelText("查找原行");
  fireEvent.change(search, { target: { value: "Alpha" } });
  expect(screen.getByText("匹配 1 条")).toBeTruthy();
  page.rerender(table([1, 3]));
  expect(
    (await screen.findByRole("separator")).getAttribute("aria-valuenow"),
  ).toBe("50");
  await waitFor(() => expect(camera()).toBe(world));
  page.unmount();
  render(table([0, 2]));
  expect(await screen.findByLabelText("查找原行")).toHaveProperty(
    "value",
    "Alpha",
  );
  expect(screen.getByText("匹配 1 条")).toBeTruthy();
  fireEvent.click(button("并列"));
  expect(screen.getByRole("separator").getAttribute("aria-valuenow")).toBe(
    share,
  );
  expect(camera()).toBe(before);
  expect(JSON.stringify(places)).not.toContain("Gamma");
});
