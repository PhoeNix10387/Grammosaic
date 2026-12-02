import { RESEARCH_ELEMENT_MIME } from "../../shared/ResearchElement";
// @vitest-environment jsdom
import {
  cleanup,
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import type { components } from "../../shared/api/generated";
import { WidePreparationOverview } from "./WidePreparationOverview";
import { classificationFixture } from "./__fixtures__/classification";

const openEdgeView = () => {
  fireEvent.click(screen.getByLabelText("其他分类操作"));
  fireEvent.click(screen.getByRole("button", { name: "原分类边" }));
};

beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
type S = components["schemas"];
// Synthetic contract fixtures, including deliberately contradictory raw values and flags.
vi.mock("./FrozenRecordMap", () => ({
  worldViewport: () => ({ x: 0, y: 0, k: 1 }),
  FrozenRecordMap: ({
    points,
    onChoose,
    onSelection,
  }: {
    points: {
      key: string;
      name: string;
      eligible: string;
      selected: boolean;
      muted: boolean;
      sector: number | null;
      color: string;
    }[];
    onChoose: (key: string, node: HTMLElement) => void;
    onSelection: (keys: string[], operation: "replace" | "toggle") => void;
  }) => (
    <div aria-label="完整地图测试替身" data-count={points.length}>
      {points.map((p) => (
        <div key={p.key}>
          <button
            type="button"
            aria-label={`选择 ${p.name}`}
            onClick={(e) =>
              onSelection(
                [p.key],
                e.shiftKey || e.ctrlKey || e.metaKey ? "toggle" : "replace",
              )
            }
          >
            选择
          </button>
          <button
            key={p.key}
            data-eligible={p.eligible}
            data-selected={p.selected}
            data-muted={p.muted}
            data-sector={p.sector ?? "unknown"}
            data-color={p.color}
            onClick={(e) => onChoose(p.key, e.currentTarget)}
          >
            {p.name}
          </button>
        </div>
      ))}
    </div>
  ),
}));
vi.mock("../../shared/EChart", () => ({
  EChart: ({ label }: { label: string }) => (
    <span role="img" aria-label={label} />
  ),
}));
const preparation = {
  id: "p-job",
  research_id: "r",
  status: "ready",
  generation: 1,
  ordinary_version: "analysis-wide-preparation-v1",
  source_preparation_id: "saved",
  preparation_id: "saved",
  input: { response_variable_id: "Y", variables: ["Y", "X"] },
} as S["PreparationOut"];
const owned = (value: unknown) => ({
  preparation_job_id: "p-job",
  generation: 1,
  read_only: true,
  execution_authorized: false,
  value,
});
const response = (value: unknown, status = 200) =>
  new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
const requests: {
  url: string;
  body: Record<string, any>;
  signal?: AbortSignal;
}[] = [];
function install(
  total = 201,
  duplicate = false,
  topologyRead?: (query: SchemaQuery) => Promise<Response> | Response,
) {
  const fetch = vi.fn(async (url: unknown, init?: RequestInit) => {
    const path = String(url),
      body = JSON.parse(String(init?.body ?? "{}"));
    requests.push({ url: path, body, signal: init?.signal as AbortSignal });
    const query = {
      variable_ids: ["Y", "X"],
      scope: { family_roots: null, society_areas: null },
      ...body.query,
    };
    const count = query.scope.family_roots ? 1 : total;
    if (path.endsWith("/wide/classification"))
      return (
        topologyRead?.(query) ?? response(owned(classificationFixture(query)))
      );
    const rows = Array.from({ length: count }, (_, i) => ({
      row_id: `row-${i}`,
      language_id: `L${i}`,
      language_name: `Language ${i}`,
      society_id: `S${i}`,
      society_name: `Society ${i}`,
      society_latitude: 10,
      society_longitude: 20,
      language_latitude: 0,
      language_longitude: 0,
      family_root: "F",
      phylogeny_reference: "tree",
      society_area: "Area",
      Y: "0",
      X: 0,
      __common_usable: true,
      __contribution_eligible: true,
    }));
    if (path.endsWith("/options"))
      return response(
        owned({
          binding: { source_preparation_id: "saved" },
          codes: [],
          groups: [
            { dimension: "family_roots", key: "F", label: "Family label" },
          ],
          conditions: [],
        }),
      );
    const schema_value = {
      preparation_id: "saved",
      response_variable_id: "Y",
      columns: [{ name: "Y" }, { name: "X" }],
    };
    const summary = {
      preparation_id: "saved",
      query,
      reference_languages: total,
      languages: count,
      societies: count,
      wide_rows: count,
      paired_languages: count,
      no_pair_languages: 0,
      variable_coverage: {
        X: {
          unit: "paired_society",
          denominator: count,
          states: { usable: count },
        },
      },
      joint_patterns: [],
      family_languages: { F: count },
      area_societies: { Area: count },
      sample_languages: null,
      sample_pairs: null,
      mixed_languages: null,
      issues: [],
    };
    const availability = {
      version: "variable-value-availability-v1",
      review_id: "original-review",
      binding: { source_preparation_id: "saved" },
      query,
      response_variable_id: "Y",
      selected_x_ids: ["X"],
      reference_languages: total,
      variables: [
        { variable_id: "Y", role: "response" },
        { variable_id: "X", role: "predictor" },
      ],
      pairs: rows.map((r, i) => ({
        language_id: r.language_id,
        society_id: r.society_id,
        common_usable: i === 0 ? null : true,
        contribution_eligible: i === 0 ? false : true,
        cells: {
          Y: { status: "usable", usable: true },
          X: {
            status: i === 0 ? "multiple_original_observations" : "usable",
            usable: i === 0 ? null : true,
          },
        },
        reasons: [],
      })),
      languages: rows.map((r, i) => ({
        language_id: r.language_id,
        eligible: i !== 0,
        common_usable: i === 0 ? null : true,
        inclusion: i === 0 ? "unknown" : "retained",
        paired_societies: 1,
        eligible_societies: i === 0 ? null : 1,
        unknown_societies: i === 0 ? 1 : 0,
      })),
      known_eligible_languages: count - 1,
      unknown_language_inclusion: 1,
      estimation_checked: false,
      conditions: [],
    };
    if (path.endsWith("/wide/overview")) {
      if (duplicate && rows.length > 1) rows[1].row_id = "row-0";
      return response(owned({ schema_value, summary, availability, rows }));
    }
    throw new Error(`Unexpected reader: ${path}`);
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  requests.length = 0;
});
type SchemaQuery = S["WideQuery-Output"];
it("reads the complete map in one owned request, and keeps detail paging local", async () => {
  install();
  render(
    <WidePreparationOverview
      researchId="r"
      preparation={preparation}
      presentation="map"
    />,
  );
  const map = await screen.findByLabelText("完整地图测试替身");
  expect(screen.queryByRole("heading", { name: "资料概览" })).toBeNull();
  expect(screen.queryByText("变量角色与原编码")).toBeNull();
  expect(map.getAttribute("data-count")).toBe("201");
  const scope = screen.getByLabelText("共同查看范围");
  expect(scope.textContent).toContain("201 个可定位记录位置");
  expect(scope.textContent).toContain("201 条资料记录");
  expect(scope.textContent).toContain("分页阅读");
  expect(scope.tagName).toBe("DETAILS");
  expect(scope.hasAttribute("open")).toBe(false);
  fireEvent.click(within(scope).getByText(/范围与计数/));
  expect(scope.hasAttribute("open")).toBe(true);
  expect(requests.filter((r) => r.url.endsWith("/wide/overview"))).toHaveLength(
    1,
  );
  expect(
    requests.some((r) =>
      /wide\/(page|schema|summary)$|\/availability$/.test(r.url),
    ),
  ).toBe(false);
  expect(requests.some((r) => /records|tables|context/.test(r.url))).toBe(
    false,
  );
  expect(
    screen.getByText(/201 种语言/, {
      selector: ".member-explorer-heading span",
    }),
  ).toBeTruthy();
  fireEvent.click(screen.getByText("成员与更多资料"));
  const details = screen
    .getByText(/成员明细 · 当前完整范围/)
    .closest("details")!;
  details.open = true;
  expect(within(details).getAllByRole("row")).toHaveLength(51);
  const before = requests.length;
  fireEvent.click(screen.getByText("下一页成员"));
  expect(within(details).getByText(/此页 51–100/)).toBeTruthy();
  expect(within(details).getAllByRole("row")).toHaveLength(51);
  expect(requests.length).toBe(before);
  expect(map.getAttribute("data-count")).toBe("201");
});
it("uses returned pair flags rather than row annotation or non-empty raw values, preserves zero, and keeps same language source", async () => {
  install(2);
  render(<WidePreparationOverview researchId="r" preparation={preparation} />);
  const map = await screen.findByLabelText("完整地图测试替身");
  const marker = within(map).getByRole("button", {
    name: "Language 0 → Society 0",
  });
  expect(marker.getAttribute("data-eligible")).toBe("no");
  fireEvent.click(marker);
  expect(screen.getByText(/共同可用：未确定/)).toBeTruthy();
  expect(screen.getByText(/X · 多个原观察，未确定/)).toBeTruthy();
  const table = screen.getByText(/成员明细 ·/).closest("details")!;
  table.open = true;
  expect(within(table).getAllByText("0").length).toBeGreaterThan(0);
  fireEvent.click(screen.getByText("返回原地图"));
  expect(document.activeElement).toBe(marker);
  fireEvent.click(screen.getByRole("switch"));
  expect(map.getAttribute("data-count")).toBe("1");
});
it("rejects duplicate rows without presenting a partial map; retry rereads original identity", async () => {
  const fetch = install(201, true);
  render(<WidePreparationOverview researchId="r" preparation={preparation} />);
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    expect.stringContaining("行身份缺失或重复"),
  );
  expect(screen.queryByLabelText("完整地图测试替身")).toBeNull();
  const before = fetch.mock.calls.length,
    retry = screen.getByText("重试读取概览");
  fireEvent.click(retry);
  fireEvent.click(retry);
  await waitFor(() => expect(fetch.mock.calls.length).toBeGreaterThan(before));
  expect(requests.filter((r) => r.url.endsWith("/wide/overview"))).toHaveLength(
    2,
  );
  expect(
    requests.every(
      (r) =>
        r.body.source_preparation_id === "saved" &&
        r.body.expected_generation === 1,
    ),
  ).toBe(true);
});
it("family filtering changes all readers together and does not adopt research scope", async () => {
  install(3);
  const discuss = vi.fn();
  render(<WidePreparationOverview researchId="r" preparation={preparation} />);
  await screen.findByLabelText("完整地图测试替身");
  fireEvent.change(screen.getByRole("combobox", { name: "查看语系" }), {
    target: { value: "F" },
  });
  await waitFor(() =>
    expect(
      screen.getByLabelText("完整地图测试替身").getAttribute("data-count"),
    ).toBe("1"),
  );
  expect(
    requests.filter((r) => r.url.endsWith("/wide/overview")).at(-1)?.body.query
      .scope.family_roots,
  ).toEqual(["F"]);
  expect(discuss).not.toHaveBeenCalled();
  expect(
    requests.every((r) =>
      r.url.startsWith("/api/researches/r/preparations/p-job/"),
    ),
  ).toBe(true);
});

it("links original-node branches, same-node records, map points and table rows, retaining expansion and source return", async () => {
  install(7);
  render(<WidePreparationOverview researchId="r" preparation={preparation} />);
  const map = await screen.findByLabelText("完整地图测试替身");
  expect(requests.some((r) => r.url.endsWith("/wide/classification"))).toBe(
    false,
  );
  fireEvent.click(screen.getByRole("button", { name: "分类树" }));
  await screen.findByRole("region", { name: "Glottolog 分类森林" });
  const treeCall = requests.find((r) =>
    r.url.endsWith("/wide/classification"),
  )!;
  expect(treeCall.body).toMatchObject({
    source_preparation_id: "saved",
    preparation_id: "saved",
    expected_generation: 1,
    language_ids: null,
    query: { variable_ids: ["Y", "X"] },
  });
  expect(
    screen.getByRole("button", { name: "高亮原语言 Original one" }),
  ).toBeTruthy();
  openEdgeView();
  fireEvent.click(
    screen.getByRole("button", { name: "聚焦分类 Source family" }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "高亮分类 Shared classification" }),
  );
  expect(
    within(map)
      .getByRole("button", { name: "Language 0 → Society 0" })
      .getAttribute("data-selected"),
  ).toBe("true");
  expect(
    within(map)
      .getByRole("button", { name: "Language 4 → Society 4" })
      .getAttribute("data-muted"),
  ).toBe("true");
  expect(
    within(map)
      .getByRole("button", { name: "Language 4 → Society 4" })
      .getAttribute("data-selected"),
  ).toBe("false");
  const details = screen.getByText(/成员明细 ·/).closest("details")!;
  details.open = true;
  const rows = within(details).getAllByRole("row").slice(1);
  expect(
    rows.filter((r) => r.getAttribute("data-highlighted") === "true"),
  ).toHaveLength(4);
  expect(
    requests.filter((r) => r.url.endsWith("/wide/classification")),
  ).toHaveLength(1);
  fireEvent.click(
    screen.getByRole("button", { name: "聚焦分类 Shared classification" }),
  );
  fireEvent.click(
    screen.getByRole("button", {
      name: "查看关联原记录 Shared classification",
    }),
  );
  const native = screen.getByRole("button", { name: "Original one" });
  fireEvent.click(native);
  expect(screen.getByText("连接社会：Society 1")).toBeTruthy();
  expect(
    within(map)
      .getByRole("button", { name: "Language 1 → Society 1" })
      .getAttribute("data-selected"),
  ).toBe("true");
  fireEvent.click(screen.getByText("返回分类树"));
  expect(
    within(screen.getByRole("navigation", { name: "分类祖先路径" })).getByRole(
      "button",
      { name: "Shared classification" },
    ),
  ).toBeTruthy();
  expect(
    screen.getByRole("button", {
      name: "查看关联原记录 Shared classification",
    }),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "关闭资料侧栏" }));
  fireEvent.click(screen.getByRole("button", { name: "分类树" }));
  expect(
    within(screen.getByRole("navigation", { name: "分类祖先路径" })).getByRole(
      "button",
      { name: "Shared classification" },
    ),
  ).toBeTruthy();
  expect(
    requests.filter((r) => r.url.endsWith("/wide/classification")),
  ).toHaveLength(1);
});

it("retries a classification failure independently and ignores an old scope reply", async () => {
  let fail = true,
    finish!: () => void;
  install(7, false, (query) => {
    if (query.scope?.family_roots?.length)
      return response(owned(classificationFixture(query)));
    if (fail) return response({ detail: "分类读取失败" }, 503);
    return new Promise<Response>((resolve) => {
      finish = () => resolve(response(owned(classificationFixture(query))));
    });
  });
  render(<WidePreparationOverview researchId="r" preparation={preparation} />);
  const map = await screen.findByLabelText("完整地图测试替身");
  fireEvent.click(screen.getByRole("button", { name: "分类树" }));
  await screen.findByText("分类读取失败");
  expect(map.getAttribute("data-count")).toBe("7");
  fail = false;
  const retry = screen.getByText("重试读取分类树");
  fireEvent.click(retry);
  fireEvent.click(retry);
  await waitFor(() =>
    expect(
      requests.filter((r) => r.url.endsWith("/wide/classification")),
    ).toHaveLength(2),
  );
  fireEvent.change(screen.getByRole("combobox", { name: "查看语系" }), {
    target: { value: "F" },
  });
  await screen.findByRole("region", { name: "Glottolog 分类森林" });
  expect(
    screen.queryByRole("button", { name: "高亮分类 Detached classification" }),
  ).toBeNull();
  expect(
    requests.find((r) => r.url.endsWith("/wide/classification"))!.signal!
      .aborted,
  ).toBe(true);
  await act(async () => finish());
  expect(
    screen.queryByRole("button", { name: "高亮分类 Detached classification" }),
  ).toBeNull();
});

it("restores the formal member window and discusses the original query with its actual offset and limit", async () => {
  install(101);
  const discuss = vi.fn();
  render(
    <WidePreparationOverview
      researchId="r"
      preparation={preparation}
      initialWideRead={{
        source_preparation_id: "saved",
        preparation_id: "saved",
        expected_generation: 1,
        query: {
          variable_ids: ["Y", "X"],
          scope: { family_roots: null, society_areas: null },
        },
        offset: 50,
        limit: 20,
      }}
    />,
  );
  await screen.findByLabelText("完整地图测试替身");
  const details = screen.getByText(/成员明细 ·/).closest("details")!;
  expect(details.open).toBe(true);
  expect(within(details).getAllByRole("row")).toHaveLength(21);
  expect(within(details).getByText("Language 50")).toBeTruthy();
  const dragged = drag("当前资料范围");
  expect(dragged).toEqual({
    kind: "wide",
    preparation_job_id: "p-job",
    read: {
      source_preparation_id: "saved",
      preparation_id: "saved",
      expected_generation: 1,
      query: {
        variable_ids: ["Y", "X"],
        scope: { family_roots: null, society_areas: null },
      },
      offset: 50,
      limit: 20,
    },
  });
});

function drag(label: string) {
  const setData = vi.fn();
  fireEvent.dragStart(screen.getByText(label), { dataTransfer: { setData } });
  expect(setData).toHaveBeenCalledWith(
    RESEARCH_ELEMENT_MIME,
    expect.any(String),
  );
  return JSON.parse(setData.mock.calls[0][1]).references[0];
}

it("links controlled site selection to original languages without changing saved reads or sector semantics", async () => {
  install(7);
  render(<WidePreparationOverview researchId="r" preparation={preparation} />);
  const map = await screen.findByLabelText("完整地图测试替身");
  const marker = (i: number) =>
    within(map).getByRole("button", { name: `Language ${i} → Society ${i}` });
  const original = [0, 1, 2].map((i) => [
    marker(i).getAttribute("data-sector"),
    marker(i).getAttribute("data-eligible"),
    marker(i).getAttribute("data-color"),
  ]);
  const reads = requests.length;
  fireEvent.click(
    within(map).getByRole("button", { name: "选择 Language 0 → Society 0" }),
  );
  fireEvent.click(
    within(map).getByRole("button", { name: "选择 Language 4 → Society 4" }),
    { ctrlKey: true },
  );
  expect(marker(0).getAttribute("data-selected")).toBe("true");
  expect(marker(4).getAttribute("data-selected")).toBe("true");
  expect(drag("2 语言 · 2 行")).toMatchObject({
    kind: "wide",
    preparation_job_id: "p-job",
    row_ids: ["row-0", "row-4"],
    read: { source_preparation_id: "saved", expected_generation: 1, offset: 0 },
  });
  fireEvent.click(marker(2));
  expect(screen.getByText("连接社会：Society 2")).toBeTruthy();
  expect(marker(2).getAttribute("data-selected")).toBe("false");
  expect(requests).toHaveLength(reads);
  expect(
    [0, 1, 2].map((i) => [
      marker(i).getAttribute("data-sector"),
      marker(i).getAttribute("data-eligible"),
      marker(i).getAttribute("data-color"),
    ]),
  ).toEqual(original);
  fireEvent.click(screen.getByRole("button", { name: "返回原地图" }));
  fireEvent.click(screen.getByRole("button", { name: "分类树" }));
  await screen.findByRole("region", { name: "Glottolog 分类森林" });
  openEdgeView();
  fireEvent.click(screen.getByRole("button", { name: "返回森林" }));
  expect(
    screen
      .getByRole("button", { name: /Source family · 共同可用（语言）/ })
      .getAttribute("aria-label"),
  ).toMatch(/可用 3.*未确定 1/);
  fireEvent.click(
    screen.getByRole("button", { name: "聚焦分类 Source family" }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: "高亮分类 Shared classification" }),
    { shiftKey: true },
  );
  for (const i of [0, 1, 2, 3, 4])
    expect(marker(i).getAttribute("data-selected")).toBe("true");
  fireEvent.click(
    screen.getByRole("button", { name: "高亮分类 Shared classification" }),
    { shiftKey: true },
  );
  for (const i of [0, 1, 2, 3])
    expect(marker(i).getAttribute("data-selected")).toBe("false");
  expect(marker(4).getAttribute("data-selected")).toBe("true");
  expect(
    requests.filter((request) => request.url.endsWith("/wide/overview")),
  ).toHaveLength(1);
});
