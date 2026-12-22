// @vitest-environment jsdom
import referenceBasemap from "./__fixtures__/reference-basemap.json";
import { StrictMode } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { areaPortraits } from "./areaPortraits";
import {
  FrozenRecordMap,
  recordMapProjection,
  worldViewport,
  type RecordMapPoint,
} from "./FrozenRecordMap";
const point: RecordMapPoint = {
  key: "original-object",
  name: "原语言",
  role: "language",
  longitude: 12,
  latitude: 30,
  state: "unknown",
  stateLabel: "未知",
  selected: false,
  muted: false,
};
beforeEach(() =>
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue({
      ok: true,
      json: async () => referenceBasemap,
    }),
  ),
);
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
it("projects original longitude/latitude without modifying them and uses the space remaining beside the dock", () => {
  const small = recordMapProjection(1100, 650, 332);
  const large = recordMapProjection(1100, 650);
  expect(large([0, 0])![0]).toBeGreaterThan(small([0, 0])![0]);
  for (const position of [
    [-180, 0],
    [180, 0],
    [0, 90],
    [0, -90],
  ])
    expect(small(position as [number, number])!.every(Number.isFinite)).toBe(
      true,
    );
  expect(point.longitude).toBe(12);
});

const pairedPoints: RecordMapPoint[] = [
  {
    ...point,
    key: "pair-a",
    role: "society",
    area: "Maritime Southeast Asia",
    areaRecordKey: "language-a",
    areaWeight: 0.25,
    longitude: 179,
    sector: 0.25,
    color: "#123456",
  },
  {
    ...point,
    key: "pair-b",
    role: "society",
    area: "Maritime Southeast Asia",
    areaRecordKey: "language-a",
    areaWeight: 0.25,
    longitude: -179,
    sector: 0.25,
    color: "#123456",
  },
  {
    ...point,
    key: "pair-c",
    role: "society",
    area: "Maritime Southeast Asia",
    areaRecordKey: "language-b",
    areaWeight: 1,
    longitude: -179,
    sector: 1,
    color: "#654321",
  },
  {
    ...point,
    key: "pair-d",
    role: "society",
    area: "Another Area",
    areaRecordKey: "language-a",
    areaWeight: 0.5,
    longitude: 179,
    sector: 0.5,
    color: "#123456",
  },
];

it("uses a spherical Area anchor, counts original identities once and keeps explicit composition shares", () => {
  const projection = recordMapProjection(1000, 640);
  const compute = (points: RecordMapPoint[]) =>
    areaPortraits(points, projection, 1000, 640);
  const portraits = compute([...pairedPoints, point]);
  expect(portraits).toHaveLength(2);
  const [neighbor, area] = portraits;
  expect(area.records).toBe(2);
  expect(area.points.map(({ key }) => key)).toEqual([
    "pair-a",
    "pair-b",
    "pair-c",
  ]);
  expect(area.anchor[0]).toBeCloseTo(projection([180, 30])![0], 0);
  expect(area.segments).toEqual([
    { color: "#123456", value: 0.5 },
    { color: "#654321", value: 1 },
  ]);
  expect(
    Math.hypot(
      area.position[0] - neighbor.position[0],
      area.position[1] - neighbor.position[1],
    ),
  ).toBeGreaterThan(area.radius + neighbor.radius);

  const unweighted = compute(
    pairedPoints.map((item) =>
      item.key === "pair-d" ? { ...item, areaWeight: undefined } : item,
    ),
  );
  expect(unweighted.every((item) => !item.weighted)).toBe(true);
  expect(unweighted[1].segments).toEqual([
    { color: "#123456", value: 1 },
    { color: "#654321", value: 1 },
  ]);
});

it("selects actual Area point identities, zooms to their original sites and returns to Area overview", async () => {
  const onSelection = vi.fn();
  const onViewport = vi.fn();
  const props = {
    label: "地区地图",
    viewport: worldViewport(),
    onViewport,
    onChoose: vi.fn(),
    onSelection,
    areaUnitLabel: "语言记录",
    areaWeightLabel: "按语言等分固定配对",
  };
  const unpaired = { ...point, name: "未分区语言" };
  const unassigned = {
    ...point,
    key: "unassigned-society",
    role: "society",
    name: "未分区社会",
  };
  const root = render(
    <FrozenRecordMap
      {...props}
      points={[...pairedPoints, unpaired, unassigned]}
    />,
  );
  const area = await screen.findByRole("button", {
    name: /Maritime Southeast Asia/,
  });
  expect(area.querySelector(".member-area-count")?.textContent).toBe("2");
  expect(area.querySelectorAll(".member-area-segment")).toHaveLength(2);
  expect(
    screen.queryByRole("button", { name: "语言 · 未分区语言 · 未知" }),
  ).toBeNull();
  expect(
    screen.queryByRole("button", { name: "社会 · 未分区社会 · 未知" }),
  ).toBeNull();
  expect(screen.queryByText(/另有 2 个未入环点位/)).toBeNull();
  expect(root.container.querySelector('[data-object-key="pair-b"]')).toBeNull();
  expect(area.getAttribute("tabindex")).toBe("-1");
  expect(area.closest("svg")?.getAttribute("tabindex")).toBe("0");
  fireEvent.click(area);
  expect(onSelection).toHaveBeenLastCalledWith(
    ["pair-a", "pair-b", "pair-c"],
    "replace",
    "Maritime Southeast Asia",
  );
  fireEvent.keyDown(area, { key: "Enter", shiftKey: true });
  expect(onSelection).toHaveBeenLastCalledWith(
    ["pair-a", "pair-b", "pair-c"],
    "toggle",
    "Maritime Southeast Asia",
  );
  root.rerender(
    <FrozenRecordMap
      {...props}
      points={[
        ...pairedPoints.map((item, i) => ({ ...item, selected: i < 2 })),
        unpaired,
        unassigned,
      ]}
    />,
  );
  expect(area.getAttribute("aria-pressed")).toBe("mixed");
  expect(area.querySelector(".member-area-count")?.textContent).toBe("1/2");
  expect(screen.getByText(/圈内为选中数/).textContent).toContain("色环按语言等分固定配对");
  expect(area.getAttribute("aria-description")).toContain("选中语言记录 1/2");
  expect(area.hasAttribute("data-dimmed")).toBe(false);
  const neighbor = screen.getByRole("button", { name: /Another Area/ });
  expect(neighbor.getAttribute("data-dimmed")).toBe("true");
  expect(neighbor.querySelector(".member-area-count")?.textContent).toBe("0/1");
  expect(area.querySelector(".member-area-segment")?.getAttribute("fill")).toBe(
    "#123456",
  );
  const highlight = screen.getByRole("button", { name: "高亮 2 个地图点" });
  const navigation = [...highlight.parentElement!.querySelectorAll("button")];
  expect(navigation.slice(0, 3)).toEqual(["地图放大", "地图缩小", "全球"].map(name =>
    screen.getByRole("button", { name })));
  fireEvent.click(highlight);
  expect(screen.getAllByRole("checkbox", { name: "选择 原语言" })).toHaveLength(
    2,
  );
  fireEvent.click(screen.getByRole("button", { name: "关闭重合对象" }));

  fireEvent.doubleClick(area);
  expect(onViewport.mock.lastCall?.[0].k).toBe(3);
  expect(
    screen.queryByRole("button", { name: /Maritime Southeast Asia/ }),
  ).toBeNull();
  const marker = root.container.querySelector('[data-object-key="pair-b"]')!;
  expect(screen.queryByText(/圈内为选中数/)).toBeNull();
  expect(marker.hasAttribute("aria-hidden")).toBe(false);
  expect(
    screen.getByRole("button", { name: "语言 · 未分区语言 · 未知" }),
  ).toBeTruthy();
  expect(
    screen.getByRole("button", { name: "社会 · 未分区社会 · 未知" }),
  ).toBeTruthy();
  fireEvent.click(marker);
  expect(onSelection).toHaveBeenLastCalledWith(["pair-b"], "replace");
  expect(screen.getByRole("group", { name: "重合位置对象" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "全球" }));
  expect(
    screen.getByRole("button", { name: /Maritime Southeast Asia/ }),
  ).toBeTruthy();
  expect(marker.isConnected).toBe(false);
});
it("shows supplied joint availability through opacity without inventing sectors for original objects", () => {
  const root = render(
    <FrozenRecordMap
      label="共同样本"
      viewport={worldViewport()}
      onViewport={vi.fn()}
      onChoose={vi.fn()}
      points={[
        { ...point, key: "yes", eligible: "yes" },
        { ...point, key: "no", eligible: "no" },
        { ...point, key: "unknown", eligible: "unknown" },
        { ...point, key: "single" },
      ]}
    />,
  );
  for (const [key, opacity] of [
    ["yes", "1"],
    ["no", "0.22"],
    ["unknown", "0.65"],
    ["single", ""],
  ]) {
    const marker = root.container.querySelector<SVGGElement>(
      `[data-object-key="${key}"]`,
    )!;
    expect(marker.style.opacity).toBe(opacity);
    expect(
      marker.querySelector<SVGCircleElement>("circle.member-sector-outline")
        ?.style.display,
    ).toBe("none");
  }
});
it("binds by original object key, updates the same focused element and removes exiting objects under StrictMode", async () => {
  const choose = vi.fn(),
    onViewport = vi.fn();
  const props = {
    label: "资料地图",
    viewport: worldViewport(),
    onViewport,
    onChoose: choose,
  };
  const root = render(
    <StrictMode>
      <FrozenRecordMap {...props} points={[point]} />
    </StrictMode>,
  );
  const marker = await screen.findByRole("button", {
    name: "语言 · 原语言 · 未知",
  });
  marker.focus();
  root.rerender(
    <StrictMode>
      <FrozenRecordMap
        {...props}
        points={[
          { ...point, state: "usable", stateLabel: "源有效", selected: true },
        ]}
      />
    </StrictMode>,
  );
  expect(
    screen.getByRole("button", { name: "语言 · 原语言 · 源有效" }) === marker,
  ).toBe(true);
  expect(marker.getAttribute("aria-pressed")).toBe("true");
  // jsdom does not implement SVG <g> focus; desktop Chromium checks this.
  expect(marker.isConnected).toBe(true);
  fireEvent.keyDown(marker, { key: "Enter" });
  expect(choose.mock.lastCall?.[0]).toBe("original-object");
  expect(choose.mock.lastCall?.[1] === marker).toBe(true);
  root.rerender(
    <StrictMode>
      <FrozenRecordMap {...props} points={[]} />
    </StrictMode>,
  );
  expect(root.container.querySelectorAll("[data-object-key]")).toHaveLength(0);
  await waitFor(() =>
    expect(root.container.querySelectorAll("g.member-map-object")).toHaveLength(
      0,
    ),
  );
});
it("lets each coincident object be read by its own identity and stores zoom only as view state", async () => {
  const choose = vi.fn(),
    onViewport = vi.fn();
  render(
    <FrozenRecordMap
      label="资料地图"
      viewport={worldViewport()}
      onViewport={onViewport}
      onChoose={choose}
      points={[
        point,
        { ...point, key: "society", name: "原社会", role: "society" },
      ]}
    />,
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "语言 · 原语言 · 未知" }),
  );
  expect(choose).not.toHaveBeenCalled();
  expect(screen.getByRole("group", { name: "重合位置对象" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "原社会 · 未知" }));
  expect(choose.mock.lastCall![0]).toBe("society");
  fireEvent.click(screen.getByRole("button", { name: "地图放大" }));
  expect(onViewport.mock.lastCall![0].k).toBe(1.5);
  fireEvent.click(screen.getByRole("button", { name: "全球" }));
  expect(onViewport.mock.lastCall![0]).toEqual(worldViewport());
});

it.each(["ctrlKey", "metaKey"] as const)(
  "zooms on ordinary and %s wheel gestures while preserving record sectors",
  async (modifier) => {
    const onViewport = vi.fn();
    const root = render(
      <FrozenRecordMap
        label="语言记录地图"
        viewport={worldViewport()}
        onViewport={onViewport}
        onChoose={vi.fn()}
        points={[
          {
            ...point,
            key: "valid",
            sector: 1 / 3,
            eligible: "yes",
            color: "#0369a1",
          },
          {
            ...point,
            key: "invalid",
            longitude: 30,
            sector: 0,
            eligible: "no",
            color: "#0369a1",
          },
        ]}
      />,
    );
    const valid = root.container.querySelector('[data-object-key="valid"]')!;
    const invalid = root.container.querySelector(
      '[data-object-key="invalid"]',
    )!;
    expect(valid.querySelector("path")?.getAttribute("d")).toMatch(/^M0,0L0/);
    expect(invalid.querySelector("path")?.getAttribute("d")).toBe("");
    expect((invalid as SVGElement).style.opacity).toBe("0.22");
    expect(
      valid
        .querySelector("circle.member-sector-outline")
        ?.getAttribute("stroke-dasharray"),
    ).toBeNull();
    const wheel = new WheelEvent("wheel", {
      bubbles: true,
      cancelable: true,
      deltaY: -100,
      clientX: 400,
      clientY: 300,
    });
    root.container.querySelector("svg")!.dispatchEvent(wheel);
    expect(wheel.defaultPrevented).toBe(true);
    expect(onViewport).not.toHaveBeenCalled();
    const zoomWheel = new WheelEvent("wheel", {
      bubbles: true,
      cancelable: true,
      deltaY: -100,
      clientX: 400,
      clientY: 300,
      [modifier]: true,
    });
    root.container.querySelector("svg")!.dispatchEvent(zoomWheel);
    expect(zoomWheel.defaultPrevented).toBe(true);
    expect(onViewport).not.toHaveBeenCalled();
    expect(root.container.querySelector('[data-object-key="valid"]')).toBe(
      valid,
    );
  },
);

it("keeps observation points usable through a failed basemap read and manual retry, then reveals labels as the view zooms", async () => {
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce({ ok: false })
    .mockResolvedValue({ ok: true, json: async () => referenceBasemap });
  vi.stubGlobal("fetch", fetcher);
  const root = render(
    <FrozenRecordMap
      points={[point]}
      label="资料地图"
      viewport={worldViewport()}
      onViewport={vi.fn()}
      onChoose={vi.fn()}
    />,
  );
  expect(
    await screen.findByRole("button", { name: "语言 · 原语言 · 未知" }),
  ).toBeTruthy();
  expect(await screen.findByRole("alert")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "重试底图" }));
  await waitFor(() =>
    expect(
      root.container.querySelector(".basemap-land")?.getAttribute("d"),
    ).toContain("M"),
  );
  expect(fetcher.mock.calls[0][0]).toBe("/world-reference.topo.json");
  const small = await screen.findByText("局部地名", { selector: ".basemap-label" });
  expect(small.style.display).toBe("none");
  for (let n = 0; n < 4; n++)
    fireEvent.click(screen.getByRole("button", { name: "地图放大" }));
  expect(small.style.display).toBe("");
  expect(screen.queryByRole("alert")).toBeNull();
});

it("keeps pointer dragging available for map panning", () => {
  const onViewport = vi.fn();
  const root = render(
    <FrozenRecordMap
      points={[point]}
      label="可平移地图"
      viewport={worldViewport()}
      onViewport={onViewport}
      onChoose={vi.fn()}
    />,
  );
  const svg = root.container.querySelector("svg")!;
  // Supply the view after construction: jsdom rejects Vitest's window proxy in UIEventInit.
  const mouse = (type: string, x: number, y: number) => {
    const event = new MouseEvent(type, {
      bubbles: true,
      button: 0,
      buttons: type === "mouseup" ? 0 : 1,
      clientX: x,
      clientY: y,
    });
    Object.defineProperty(event, "view", { value: window });
    return event;
  };
  fireEvent(svg, mouse("mousedown", 100, 100));
  fireEvent(window, mouse("mousemove", 145, 125));
  fireEvent(window, mouse("mouseup", 145, 125));
  expect(onViewport.mock.lastCall?.[0]).toEqual({ x: 45, y: 25, k: 1 });
});

it("leaves double click to the browser without changing the map viewport", () => {
  const onViewport = vi.fn();
  const root = render(
    <FrozenRecordMap
      points={[point]}
      label="地图"
      viewport={worldViewport()}
      onViewport={onViewport}
      onChoose={vi.fn()}
    />,
  );
  const event = new MouseEvent("dblclick", { bubbles: true, cancelable: true });
  root.container.querySelector("svg")!.dispatchEvent(event);
  expect(event.defaultPrevented).toBe(false);
  expect(onViewport).not.toHaveBeenCalled();
});

it("selects nearby original objects with modifiers and keeps viewing separate from selection", async () => {
  const onSelection = vi.fn(),
    onChoose = vi.fn();
  render(
    <FrozenRecordMap
      label="地图"
      viewport={worldViewport()}
      onViewport={vi.fn()}
      onSelection={onSelection}
      onChoose={onChoose}
      points={[
        point,
        {
          ...point,
          key: "nearby",
          name: "近邻社会",
          role: "society",
          longitude: 12.5,
          selected: true,
        },
      ]}
    />,
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "语言 · 原语言 · 未知" }),
  );
  expect(onSelection).toHaveBeenLastCalledWith([point.key], "replace");
  expect(onChoose).not.toHaveBeenCalled();
  expect(
    screen.getByRole("checkbox", { name: "选择 近邻社会" }),
  ).toHaveProperty("checked", true);
  fireEvent.click(screen.getByRole("checkbox", { name: "选择 近邻社会" }));
  expect(onSelection).toHaveBeenLastCalledWith(["nearby"], "toggle");
  fireEvent.click(screen.getAllByRole("button", { name: "查看" })[1]);
  expect(onChoose.mock.lastCall?.[0]).toBe("nearby");
  fireEvent.click(
    screen.getByRole("button", { name: "语言 · 原语言 · 未知" }),
    { shiftKey: true },
  );
  expect(onSelection).toHaveBeenLastCalledWith([point.key], "toggle");
});

it("paginates a dense list without dropping original roles or selection semantics", async () => {
  const points = Array.from({ length: 20 }, (_, i) => ({
    ...point,
    key: `object-${i}`,
    name: `对象${i}`,
    role: i % 2 ? "society" : "language",
  }));
  render(
    <FrozenRecordMap
      label="地图"
      viewport={worldViewport()}
      onViewport={vi.fn()}
      onChoose={vi.fn()}
      onSelection={vi.fn()}
      points={points}
    />,
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "语言 · 对象0 · 未知" }),
  );
  expect(screen.getAllByRole("checkbox")).toHaveLength(8);
  fireEvent.click(screen.getByRole("button", { name: "下一页附近对象" }));
  expect(screen.getByRole("checkbox", { name: "选择 对象8" })).toBeTruthy();
  fireEvent.change(screen.getByRole("textbox", { name: "查找附近对象" }), {
    target: { value: "对象19" },
  });
  expect(screen.getAllByRole("checkbox")).toHaveLength(1);
  expect(
    screen
      .getByRole("checkbox", { name: "选择 对象19" })
      .closest("[data-role]")
      ?.getAttribute("data-role"),
  ).toBe("society");
});

it("retains point selection without box mode and preserves sector eligibility and colors", async () => {
  vi.stubGlobal("PointerEvent", MouseEvent);
  const onSelection = vi.fn(),
    onViewport = vi.fn();
  const points = [
    {
      ...point,
      sector: 1 / 5,
      color: "#0369a1",
      eligible: "yes" as const,
      selected: true,
    },
    {
      ...point,
      key: "other-site",
      longitude: 12.5,
      sector: 1 / 5,
      color: "#0369a1",
      eligible: "unknown" as const,
    },
    {
      ...point,
      key: "excluded",
      longitude: 80,
      sector: 0,
      color: "#0369a1",
      eligible: "no" as const,
    },
  ];
  const root = render(
    <FrozenRecordMap
      label="地图"
      viewport={worldViewport()}
      onViewport={onViewport}
      onSelection={onSelection}
      onChoose={vi.fn()}
      points={points}
    />,
  );
  const marker = await screen.findByRole("button", {
    name: "语言 · 原语言 · 未知",
    pressed: true,
  });
  expect(marker.querySelector("path")?.style.fill).toBe("#0369a1");
  expect(
    root.container.querySelector(".member-selection-halo-outer"),
  ).toBeNull();
  expect(
    root.container.querySelector(".member-selection-halo-inner"),
  ).toBeNull();
  expect(
    marker
      .querySelector("circle.member-sector-outline")
      ?.getAttribute("stroke-width"),
  ).toBe("1.3");
  expect(
    (
      root.container.querySelector(
        '[data-object-key="other-site"]',
      ) as SVGElement
    ).style.opacity,
  ).toBe(String(0.65 * 0.15));
  expect(
    (root.container.querySelector('[data-object-key="excluded"]') as SVGElement)
      .style.opacity,
  ).toBe(String(0.22 * 0.15));
  expect(screen.queryByRole("button", { name: "框选对象" })).toBeNull();
  expect(onSelection).not.toHaveBeenCalled();
});

it("shows a selected point outside its Area without removing the rest of the overview", async () => {
  const props = {
    label: "缺失样本地图",
    viewport: worldViewport(),
    onViewport: vi.fn(),
    onChoose: vi.fn(),
    onSelection: vi.fn(),
  };
  const { container, rerender } = render(
    <FrozenRecordMap {...props} points={[...pairedPoints, point]} />,
  );
  await waitFor(() =>
    expect(container.querySelector("[data-area-overview]")).toBeTruthy(),
  );
  rerender(
    <FrozenRecordMap
      {...props}
      points={[...pairedPoints, { ...point, selected: true }]}
    />,
  );
  expect(container.querySelector("[data-area-overview]")).toBeTruthy();
  const original = container.querySelector(
    '[data-object-key="original-object"]',
  );
  expect(original?.getAttribute("aria-hidden")).not.toBe("true");
  expect(original?.getAttribute("aria-pressed")).toBe("true");
  expect(props.onSelection).not.toHaveBeenCalled();
  rerender(<FrozenRecordMap {...props} points={[...pairedPoints, point]} />);
  expect(container.querySelector("[data-area-overview]")).toBeTruthy();
});

it("keeps coincident sample points separately selectable and opens a cluster without picking a winner", () => {
  const onSelection = vi.fn();
  const props = {
    label: "分布", groupNearby: true, viewport: worldViewport(), onChoose: vi.fn(),
    onViewport: vi.fn(), onSelection,
  };
  const nearby = {...point, key: "near", name: "邻近语言", longitude: point.longitude + 2};
  const {rerender} = render(<FrozenRecordMap {...props} points={[point, nearby]} />);
  const cluster = screen.getByRole("button", {name:"展开附近 2 个地图点"});
  fireEvent.keyDown(cluster, {key:"Enter"});
  expect(onSelection).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("checkbox", {name:"选择 邻近语言"}));
  expect(onSelection).toHaveBeenCalledExactlyOnceWith(["near"], "toggle");
  fireEvent.keyDown(screen.getByRole("button", {name:"关闭重合对象"}), {key:"Escape"});
  expect(document.activeElement).toBe(cluster);
  rerender(<FrozenRecordMap {...props} viewport={{x:0,y:0,k:10}} points={[point, nearby]} />);
  expect(screen.queryByRole("button", {name:"展开附近 2 个地图点"})).toBeNull();
  expect(screen.getByRole("button", {name:/语言 · 邻近语言/})).toBeTruthy();
  rerender(<FrozenRecordMap {...props} viewport={{x:0,y:0,k:16}}
    points={[point, {...nearby, longitude:point.longitude, selected:true}]} />);
  expect(screen.getByRole("button", {name:"展开附近 2 个地图点"}).getAttribute("aria-pressed")).toBe("mixed");
  expect(onSelection).toHaveBeenCalledTimes(1);
});

it("fits selected points only on explicit request and leaves geographic coordinates intact", () => {
  const onViewport = vi.fn();
  const points = [{...point, selected:true}, {...point, key:"second", selected:true, longitude:26}];
  const original = structuredClone(points);
  render(<FrozenRecordMap label="分布" groupNearby viewport={worldViewport()} onChoose={vi.fn()}
    onSelection={vi.fn()} onViewport={onViewport} points={points} />);
  expect(onViewport).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", {name:"定位选区"}));
  expect(onViewport.mock.calls[0][0].k).toBeGreaterThan(1);
  expect(points).toEqual(original);
});
