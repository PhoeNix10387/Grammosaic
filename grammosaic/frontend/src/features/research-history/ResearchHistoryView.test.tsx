// @vitest-environment jsdom
import { useState } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import {
  afterEach,
  beforeEach,
  expect,
  it,
  vi,
  type MockInstance,
} from "vitest";
import { workspaceApi, type ResearchPath } from "../../shared/api/workspace";
import type { MemoryEntry } from "../../shared/api/memory";
import { ResearchHistoryView as HistoryView } from "./ResearchHistoryView";
import { useHistoryCatalog } from "./useResearchPath";

function ResearchHistoryView(props: Omit<React.ComponentProps<typeof HistoryView>, "catalog">) {
  const catalog = useHistoryCatalog(props.research, props.version, props.active);
  return <HistoryView {...props} catalog={catalog.value} />;
}
import { pluralityActivities } from "./researchHistoryLayout.fixtures";
import type {
  Activity,
  HistoryReading,
  HistorySelection,
  HistorySource,
} from "./researchHistoryProjection";

const records = vi.hoisted(() => new Map<string, MemoryEntry>());
vi.mock("./ResearchRecordDetail", () => ({
  ResearchRecordDetail: ({
    id,
    onReadingChange,
    renderOriginals,
  }: {
    id: string;
    onReadingChange?: (id: string) => void;
    renderOriginals?: (entry: MemoryEntry) => React.ReactNode;
  }) => (
    <>
      <p>当前记录全文：{id}</p>
      {records.has(id) && renderOriginals?.(records.get(id)!)}
      <button onClick={() => onReadingChange?.("revised-record")}>
        读取后续修订
      </button>
    </>
  ),
}));
const activity = (id: string, title: string, parent_id?: string): Activity => ({
  id,
  title,
  parent_id,
  question: "保存的实际研究问题",
  created_at: "2026-11-01T10:00:00Z",
  updated_at: "2026-11-01T10:00:00Z",
  relations: [],
});
const activities = [
  activity("definitions", "核对测量"),
  activity("reading", "落实专业读法", "definitions"),
];
const source = (
  id: string,
  kind: HistorySource["ref"]["kind"],
  title: string,
  extra: Partial<HistorySource> = {},
): HistorySource => ({
  ref: { id, kind },
  title,
  created_at: "2026-11-01T10:10:00Z",
  activity_ids: ["reading"],
  primary_activity_id: "reading",
  task_id: "original-task",
  read: "/saved",
  excerpt: "原消息中的fricatives意见",
  details:
    kind === "message" ? { event_kind: "message", source: "user_request" } : {},
  ...extra,
});
const user = source("42", "message", "只研究fricatives");
const later = source("60", "message", "农业主导仍保持农业主导");
const chart = source("chart", "visualization", "加工前后测量");
const currentRecord = source(
  "current-record",
  "record",
  "共同样本不能证明关联",
  {
    excerpt: "当前解释已修正，原样本与准备保持。",
    status: "active",
    details: { record_type: "finding" },
  },
);
const path: ResearchPath = {
  research_id: "research",
  title: "真实研究",
  activities: [],
  nodes: [
    {
      id: "chart-node",
      title: chart.title,
      summary: "实际图表",
      kind: "work",
      role: "analysis",
      status: "saved",
      target: { kind: "visualization", id: "chart" },
    },
  ],
  edges: [],
};
const response = (
  sources: HistorySource[],
  extra: Partial<HistoryReading> = {},
): HistoryReading => ({
  research_id: "research",
  activities,
  sources,
  total: sources.length,
  ungrouped_count: 0,
  next_offset: null,
  ...extra,
});
let history: MockInstance<typeof workspaceApi.history>;
let original: MockInstance<typeof workspaceApi.historySource>;
beforeEach(() => {
  history = vi
    .spyOn(workspaceApi, "history")
    .mockImplementation(async (_research, options) =>
      response(options?.limit === 1 ? [] : [user, chart, currentRecord]),
    );
  vi.spyOn(workspaceApi, "activityWork").mockImplementation(async (research, signal) => {
    const fixture = await workspaceApi.history(research, { limit: 1 }, signal);
    return { activities: fixture.activities, analyses: [], items: [] };
  });
  original = vi.spyOn(workspaceApi, "historySource").mockResolvedValue({
    event_id: 42,
    task_id: "original-task",
    kind: "message",
    at: "2026-11-01T10:10:00Z",
    data: {
      role: "user",
      source: "user_request",
      text: "请只关注 **fricatives** 的有无，不重做已有计算。",
      references: [{ kind: "material", material_id: "original-material" }],
    },
  });
});
afterEach(() => {
  cleanup();
  records.clear();
  vi.restoreAllMocks();
});
const onOpen = vi.fn();
const onDiscuss = vi.fn();
function Harness({
  version = "1",
  initial,
  researchPath = path,
  onOpenFinding,
  reader,
  onOpenSource,
}: {
  version?: string;
  initial?: HistorySelection;
  reader?: React.ComponentProps<typeof ResearchHistoryView>["reader"];
  researchPath?: ResearchPath;
  onOpenFinding?: React.ComponentProps<typeof ResearchHistoryView>["onOpenFinding"];
  onOpenSource?: React.ComponentProps<typeof ResearchHistoryView>["onOpenSource"];
}) {
  const [selection, onSelect] = useState<HistorySelection>(initial ?? {});
  return (
    <ResearchHistoryView
      research="research"
      version={version}
      active
      reader={reader}
      path={researchPath}
      selection={selection}
      onSelect={onSelect}
      onOpen={onOpen}
      onOpenFinding={onOpenFinding}
      onOpenSource={onOpenSource}
      onDiscuss={onDiscuss}
    />
  );
}

it("opens linked literature at its retained page or exact library reader position", async () => {
  const web = source("web:saved", "literature", "Subject/non-subject movement asymmetries");
  const library = source("library-work", "literature", "语法原书");
  history.mockImplementation(async (_research, options) =>
    response(options?.limit === 1 ? [] : [web, library]),
  );
  original.mockImplementation(async (_research, _kind, id) =>
    id === web.ref.id
      ? {
          origin: "web",
          reading_scope: "page_read",
          url: "https://www.glossa-journal.org/article/id/5222/",
          saved_reading: { passages: ["The original saved passage."] },
        }
      : { readable: true, document_id: "original-document", release: "original-release" },
  );
  const openSource = vi.fn();
  render(<Harness initial={{ activity_id: "reading" }} onOpenSource={openSource} />);
  fireEvent.click(await screen.findByRole("button", { name: /Subject\/non-subject movement/ }));
  expect((await screen.findByRole("link", { name: "打开网页" })).getAttribute("href"))
    .toBe("https://www.glossa-journal.org/article/id/5222/");
  fireEvent.click(screen.getByText("查看保存的原文"));
  expect(screen.getByText("The original saved passage.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /语法原书/ }));
  fireEvent.click(await screen.findByRole("button", { name: "阅读全文" }));
  expect(openSource).toHaveBeenCalledWith({ document_id: "original-document", release: "original-release" });
});

it("opens each named artifact and the exact result referenced by a finding", async () => {
  records.set(currentRecord.ref.id, {
    id: currentRecord.ref.id,
    kind: "evidence",
    text: "保存判断",
    status: "active",
    applicability: "not_checked",
    record_type: "finding",
    targets: [
      { kind: "code", id: "original-run" },
      { kind: "code", id: "original-run", artifact_name: "residual_split_by_level.csv" },
      { kind: "code", id: "original-run", artifact_name: "residual_vs_rest_slopes.csv" },
      { kind: "result", id: "original-result" },
      { kind: "task", id: "source-task" },
    ],
    evidence_objects: [
      {kind: "code", id: "original-run", artifact_name: "residual_split_by_level.csv", row_indices: [3, 7]},
      {kind: "code", id: "original-run", artifact_name: "estimates.view.json", selection_ids: ["estimate:B"]},
      {kind: "common_sample", id: "sample/exact_glottocode"},
    ],
  });
  const openFinding = vi.fn();
  render(<Harness initial={{ activity_id: "reading", source: currentRecord.ref }} onOpenFinding={openFinding} />);
  fireEvent.click(await screen.findByRole("button", { name: "打开 residual_vs_rest_slopes.csv" }));
  expect(openFinding).toHaveBeenCalledWith({
    kind: "code", id: "original-run", artifact_name: "residual_vs_rest_slopes.csv",
  });
  fireEvent.click(screen.getByRole("button", { name: "打开原分析结果" }));
  expect(openFinding).toHaveBeenLastCalledWith({ kind: "result", id: "original-result" });
  expect(screen.queryByRole("button", { name: "打开原代码运行" })).toBeNull();
  expect(screen.queryByRole("button", {name: "打开 residual_split_by_level.csv"})).toBeNull();
  fireEvent.click(screen.getByRole("button", {name: "查看原图选区（1 项）"}));
  expect(openFinding).toHaveBeenLastCalledWith({kind: "code", id: "original-run", artifact_name: "estimates.view.json", selection_ids: ["estimate:B"]});
  fireEvent.click(screen.getByRole("button", {name: "查看原表选区（2 行）"}));
  expect(openFinding).toHaveBeenLastCalledWith({kind: "code", id: "original-run", artifact_name: "residual_split_by_level.csv", row_indices: [3, 7]});
  fireEvent.click(screen.getByRole("button", {name: "查看精确匹配的共同样本"}));
  expect(openFinding).toHaveBeenLastCalledWith({kind: "common_sample", id: "sample/exact_glottocode"});
});

it("opens with the immediate semantic groups, then reads judgments, discussion and real products locally", async () => {
  vi.mocked(workspaceApi.activityWork).mockResolvedValue({ activities, analyses: [], items: [{activity_ids: ["reading"], title: chart.title, target: path.nodes[0].target!}] });
  render(<Harness />);
  const toggle = await screen.findByRole("button", {name: "展开落实专业读法的分析与成果"});
  fireEvent.click(toggle);
  fireEvent.click(screen.getByRole("button", { name: chart.title }));
  expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({target: path.nodes[0].target}));
  fireEvent.click(toggle);
  expect(screen.queryByRole("button", { name: chart.title })).toBeNull();
  await screen.findByRole("button", { name: /^核对测量/ });
  expect(screen.queryByRole("region", { name: "活动内容" })).toBeNull();
  expect(screen.queryByText(user.title)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /^落实专业读法/ }));
  const local = await screen.findByRole("region", { name: "活动内容" });
  await within(local).findByText("共同样本不能证明关联");
  expect(history).toHaveBeenCalledWith(
    "research",
    expect.objectContaining({ activity_id: "reading", limit: 50 }),
    expect.any(AbortSignal),
  );
  expect(within(local).queryByRole("button", { name: chart.title })).toBeNull();
  fireEvent.click(
    within(local).getByRole("button", { name: /共同样本不能证明关联/ }),
  );
  expect(await screen.findByText("当前记录全文：current-record")).toBeTruthy();
});

it("makes the activity graph available before the judgment index when both are present", async () => {
  vi.mocked(workspaceApi.activityWork).mockResolvedValue({
    activities, analyses: [], items: [], finding_titles: { reading: "只有部分样本可比" },
    research_path: {
      research_id: "research", question: "如何比较？",
      findings: [{ id: "a", title: "只有部分样本可比", summary: "原材料的范围有限。",
        activity_ids: ["reading"], limitations: [], evidence: [], question: "" }],
    },
  });
  render(<Harness />);
  const index = await screen.findByText("研究问题与判断");
  expect(index.closest("details")?.open).toBe(false);
  const node = await screen.findByRole("button", { name: /^落实专业读法/ });
  expect(within(node).getByText("判断")).toBeTruthy();
  fireEvent.click(index);
  const findings = screen.getByRole("region", { name: "当前研究判断" });
  fireEvent.click(within(findings).getByRole("button", { name: "只有部分样本可比" }));
  expect(await screen.findByText("当前记录全文：a")).toBeTruthy();
});

it("keeps the time index and the source separate when returning to a search", async () => {
  const message = source("42", "message", "助手交付", {
    primary_activity_id: null, activity_ids: [],
    details: { event_kind: "result" }, excerpt: "相差 **26.7** 个百分点。",
  });
  history.mockResolvedValue(response([message]));
  const reader: NonNullable<React.ComponentProps<typeof ResearchHistoryView>["reader"]> = {};
  const page = render(<Harness reader={reader} />);
  fireEvent.click(screen.getByRole("button", { name: "查找研究原话" }));
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "26.7" } });
  fireEvent.submit(screen.getByRole("search"));
  const row = await screen.findByRole("button", { name: /助手交付.*26\.7/ });
  expect(row.textContent).not.toContain("**");
  expect(row.textContent).not.toContain("未归组内容");
  fireEvent.click(row);
  await screen.findByText(/的有无，不重做已有计算/);
  expect(row.getAttribute("aria-current")).toBe("true");
  row.parentElement!.scrollTop = 125;
  reader.place = reader.capture?.();
  page.unmount();
  render(<Harness reader={reader} initial={{ chronological: true, source: message.ref }} />);
  const restored = await screen.findByRole("button", { name: /助手交付.*26\.7/ });
  expect(screen.getByRole("searchbox")).toHaveProperty("value", "26.7");
  expect(restored.parentElement!.scrollTop).toBe(125);
  fireEvent.click(screen.getByRole("button", { name: "返回原内容列表" }));
  expect(screen.queryByRole("region", { name: "原内容阅读" })).toBeNull();
  expect(document.activeElement).toBe(restored);
  expect(restored.hasAttribute("aria-current")).toBe(false);
});

it("searches all original text and dates once, highlights the exact source and focuses its Markdown original", async () => {
  render(<Harness />);
  await screen.findByRole("button", { name: /^核对测量/ });
  fireEvent.click(screen.getByRole("button", { name: "查找研究原话" }));
  fireEvent.change(screen.getByRole("searchbox"), {
    target: { value: "fricatives" },
  });
  fireEvent.change(screen.getByLabelText("开始日期"), {
    target: { value: "2026-11-01" },
  });
  fireEvent.change(screen.getByLabelText("结束日期"), {
    target: { value: "2026-11-02" },
  });
  fireEvent.submit(screen.getByRole("search"));
  const row = await screen.findByRole("button", { name: /只研究fricatives/ });
  expect(history).toHaveBeenCalledWith(
    "research",
    expect.objectContaining({
      query: "fricatives",
      after: new Date(
        new Date("2026-11-01T00:00:00").getTime() - 1,
      ).toISOString(),
      before: new Date("2026-11-03T00:00:00").toISOString(),
    }),
    expect.any(AbortSignal),
  );
  const count = history.mock.calls.length;
  fireEvent.click(row);
  await screen.findByText(/的有无，不重做已有计算/);
  expect(original).toHaveBeenCalledWith(
    "research",
    "message",
    "42",
    expect.any(AbortSignal),
  );
  expect(row.classList.contains("is-selected")).toBe(true);
  expect(document.activeElement).toBe(
    screen.getByRole("heading", { name: user.title }),
  );
  expect(
    within(screen.getByRole("region", { name: "原内容阅读" })).getByRole(
      "strong",
    ).textContent,
  ).toBe("fricatives");
  expect(history.mock.calls).toHaveLength(count);
  expect(screen.getByRole("searchbox").getAttribute("value")).toBe(
    "fricatives",
  );
});

it("paginates complete local discussion and preserves original reading, focus and loaded scope after background updates", async () => {
  history.mockImplementation(async (_research, options) =>
    options?.limit === 1
      ? response([])
      : options?.offset
        ? response([later], { total: 2 })
        : response([user], { total: 2, next_offset: 1 }),
  );
  const view = render(<Harness initial={{ activity_id: "reading" }} />);
  fireEvent.click(
    await screen.findByRole("button", { name: /只研究fricatives/ }),
  );
  await screen.findByText(/的有无，不重做已有计算/);
  fireEvent.click(screen.getByRole("button", { name: "继续读取较晚内容" }));
  await screen.findByRole("button", { name: /农业主导仍保持农业主导/ });
  act(() => screen.getByRole("button", { name: "关闭活动阅读" }).focus());
  const focus = document.activeElement;
  history.mockImplementation(async (_research, options) =>
    response(options?.limit === 1 ? [] : [user, later], { total: 2 }),
  );
  view.rerender(<Harness version="2" initial={{ activity_id: "reading" }} />);
  await waitFor(() => expect(history).toHaveBeenCalledTimes(5));
  expect(
    await screen.findByRole("button", { name: /农业主导仍保持农业主导/ }),
  ).toBeTruthy();
  expect(screen.getByText(/的有无，不重做已有计算/)).toBeTruthy();
  expect(document.activeElement).toBe(focus);
  expect(screen.getByRole("heading", { name: user.title })).toBeTruthy();
});

it("aborts stale original reads when another original message is selected", async () => {
  let firstResolve: (body: Record<string, unknown>) => void = () => {};
  original.mockImplementation((_research, _kind, id) =>
    id === "42"
      ? new Promise((resolve) => {
          firstResolve = resolve;
        })
      : Promise.resolve({
          kind: "message",
          data: { text: "第二条真实原话", role: "user" },
        }),
  );
  history.mockResolvedValue(response([user, later]));
  render(<Harness initial={{ activity_id: "reading" }} />);
  fireEvent.click(
    await screen.findByRole("button", { name: /只研究fricatives/ }),
  );
  await waitFor(() => expect(original).toHaveBeenCalledTimes(1));
  fireEvent.click(
    screen.getByRole("button", { name: /农业主导仍保持农业主导/ }),
  );
  await screen.findByText("第二条真实原话");
  await act(async () =>
    firstResolve({ kind: "message", data: { text: "过时请求的原话" } }),
  );
  expect(screen.queryByText("过时请求的原话")).toBeNull();
  expect((original.mock.calls[0][3] as AbortSignal).aborted).toBe(true);
});

it("reads assistant excerpts without markup or nested links and preserves literal user text", async () => {
  history.mockImplementation(async () => response([
    source("43", "message", "助手回复", {
      details: { event_kind: "result" },
      excerpt: "- **91.7%**（见[原表](table.csv)）",
    }),
    source("44", "message", "原问题", { excerpt: "保留 **91.7%**" }),
    source("45", "message", "助手回复", {
      details: { event_kind: "reply" },
      excerpt: "**原图用 408 作分母，比例为 91.7%。",
    }),
  ]));
  render(<Harness />);
  fireEvent.click(await screen.findByRole("button", { name: "查找研究原话" }));
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "91.7" } });
  fireEvent.submit(screen.getByRole("search"));
  const reply = await screen.findByRole("button", { name: /助手回复.*91\.7%.*原表/ });
  expect(reply.textContent).toContain("91.7%（见原表）");
  expect(reply.querySelector("a,button")).toBeNull();
  expect(screen.getByText("原图用 408 作分母，比例为 91.7%。")).toBeTruthy();
  expect(screen.getByText("保留 **91.7%**")).toBeTruthy();
});

it("finds and opens a saved activity even when it has no directly associated raw sources", async () => {
  history.mockImplementation(async () => response([]));
  render(<Harness />);
  await screen.findByRole("button", { name: /^核对测量/ });
  fireEvent.click(screen.getByRole("button", { name: "查找研究原话" }));
  fireEvent.change(screen.getByRole("searchbox"), {
    target: { value: "核对测量" },
  });
  fireEvent.submit(screen.getByRole("search"));
  const matches = await screen.findByRole("region", { name: "匹配的研究活动" });
  fireEvent.click(within(matches).getByRole("button", { name: /核对测量/ }));
  const local = await screen.findByRole("region", { name: "活动内容" });
  expect(within(local).getByRole("heading", { name: "核对测量" })).toBeTruthy();
  expect(
    within(local).getByRole("button", { name: "落实专业读法 →" }),
  ).toBeTruthy();
  expect(screen.queryByRole("searchbox")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "关闭活动阅读" }));
  expect(screen.queryByRole("region", { name: "活动内容" })).toBeNull();
  expect(screen.getByRole("button", { name: /^核对测量/ })).toBe(
    document.activeElement,
  );
  await waitFor(() =>
    expect(history).toHaveBeenCalledWith(
      "research",
      expect.objectContaining({ activity_id: "definitions" }),
      expect.any(AbortSignal),
    ),
  );
});

it("retains the original record comparison while continuing from the exact revision being read", async () => {
  render(<Harness initial={{ activity_id: "reading" }} />);
  fireEvent.click(
    await screen.findByRole("button", { name: /共同样本不能证明关联/ }),
  );
  fireEvent.click(screen.getByRole("button", { name: "读取后续修订" }));
  expect(screen.getByText("当前记录全文：current-record")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "从这条原内容继续讨论" }));
  expect(onDiscuss).toHaveBeenLastCalledWith({
    kind: "activity",
    activity_id: "reading",
    source: { kind: "record", id: "revised-record" },
  });
});

it("renders a real node-link canvas with visible arrows that open their exact scientific reasons", async () => {
  const initial = activity("initial", "核对定义");
  const next = {
    ...activity("next", "落实读法"),
    relations: [
      {
        target_id: "initial",
        kind: "progression" as const,
        record_id: "saved-reason",
      },
    ],
  };
  history.mockImplementation(async () =>
    response([], { activities: [initial, next] }),
  );
  render(<Harness />);
  const graph = await screen.findByRole("group", {
    name: "研究活动与推进关系",
  });
  await within(graph).findByRole("button", { name: /落实读法/ });
  expect(graph.querySelectorAll("foreignObject[data-activity]")).toHaveLength(
    2,
  );
  const edge = within(graph).getByRole("button", { name: "读取推进理由" });
  expect(edge.tagName.toLowerCase()).toBe("path");
  expect(edge.getAttribute("data-source")).toBe("initial");
  expect(edge.getAttribute("data-target")).toBe("next");
  expect(edge.getAttribute("marker-end")).toContain("url(#");
  expect(edge.getAttribute("d")).toMatch(/^M/);
  expect(within(graph).queryByText("推进")).toBeNull();
  fireEvent.focus(edge);
  expect(screen.getByText("推进")).toBeTruthy();
  fireEvent.click(edge);
  expect(await screen.findByText("当前记录全文：saved-reason")).toBeTruthy();
  expect(
    screen.getByRole("group", { name: "研究活动与推进关系" }),
  ).toBeTruthy();
  expect(screen.queryByText("其他原内容与工作详情")).toBeNull();
});

it("keeps real branches and their convergence on the canvas while opening an expert correction by keyboard", async () => {
  const values: Activity[] = [
    activity("question", "比较语序与格标记"),
    {
      ...activity("order", "语序方向"),
      relations: [
        {
          target_id: "question",
          kind: "progression",
          record_id: "order-reason",
        },
      ],
    },
    {
      ...activity("case", "格标记方向"),
      relations: [
        {
          target_id: "question",
          kind: "progression",
          record_id: "case-reason",
        },
      ],
    },
    {
      ...activity("merge", "综合两条研究方向"),
      relations: [
        {
          target_id: "order",
          kind: "correction",
          record_id: "expert-correction",
        },
        { target_id: "case", kind: "progression", record_id: "merge-reason" },
      ],
    },
    activity("independent", "独立声韵问题"),
  ];
  history.mockImplementation(async () => response([], { activities: values }));
  render(<Harness />);
  const graph = await screen.findByRole("group", {
    name: "研究活动与推进关系",
  });
  await within(graph).findByRole("button", { name: /综合两条研究方向/ });
  const routes = [...graph.querySelectorAll("path[data-source]")];
  expect(
    routes.map((edge) => [
      edge.getAttribute("data-source"),
      edge.getAttribute("data-target"),
    ]),
  ).toEqual([
    ["question", "order"],
    ["question", "case"],
    ["order", "merge"],
    ["case", "merge"],
  ]);
  const position = (id: string) => {
    const node = graph.querySelector(`foreignObject[data-activity="${id}"]`)!;
    return {
      x: Number(node.getAttribute("x")),
      y: Number(node.getAttribute("y")),
    };
  };
  expect(position("order").x).toBe(position("case").x);
  expect(position("order").y).not.toBe(position("case").y);
  expect(position("merge").x).toBeGreaterThan(position("order").x);
  fireEvent.click(
    within(graph).getByRole("button", { name: /^综合两条研究方向/ }),
  );
  expect(routes.map((edge) => edge.classList.contains("is-muted"))).toEqual([
    true,
    true,
    false,
    false,
  ]);
  expect(within(graph).queryByText("修正")).toBeNull();
  const correction = within(graph).getByRole("button", {
    name: "读取修正理由",
  });
  expect(correction.getAttribute("marker-end")).toContain("url(#");
  fireEvent.keyDown(correction, { key: "Enter" });
  expect(
    await screen.findByText("当前记录全文：expert-correction"),
  ).toBeTruthy();
  expect(screen.getByRole("group", { name: "研究活动与推进关系" })).toBe(graph);
  expect(graph.querySelectorAll("foreignObject[data-activity]")).toHaveLength(
    5,
  );
});

it("reveals the real hierarchy for a selected descendant without inventing parent-child progression arrows", async () => {
  const values = [
    activity("root", "研究问题"),
    activity("child", "核对定义", "root"),
    activity("grandchild", "核对原测量", "child"),
  ];
  history.mockImplementation(async () => response([], { activities: values }));
  render(<Harness initial={{ activity_id: "grandchild" }} />);
  const graph = await screen.findByRole("group", {
    name: "研究活动与推进关系",
  });
  const selected = await within(graph).findByRole("button", {
    name: /核对原测量/,
  });
  expect(selected.getAttribute("aria-pressed")).toBe("true");
  expect(graph.querySelectorAll("foreignObject[data-activity]")).toHaveLength(
    3,
  );
  expect(graph.querySelectorAll("path[data-source]")).toHaveLength(0);
  expect(graph.querySelectorAll(".history-evidence-stems path")).toHaveLength(2);
  fireEvent.click(within(graph).getByRole("button", { name: /^研究问题/ }));
  fireEvent.click(
    within(graph).getByRole("button", { name: "收起研究问题的子活动" }),
  );
  expect(graph.querySelectorAll("foreignObject[data-activity]")).toHaveLength(
    1,
  );
});

it("retains the viewport scale and expansion anchor as branches and refreshed activities arrive", async () => {
  let values = [
    activity("root", "原研究"),
    activity("branch", "原研究分支", "root"),
    activity("sibling", "另一项工作", "root"),
    activity("check", "深入核对", "branch"),
    activity("hidden", "更深层核对", "check"),
  ];
  history.mockImplementation(async () => response([], { activities: values }));
  const { rerender } = render(<Harness />);
  const graph = await screen.findByRole("group", {
    name: "研究活动与推进关系",
  });
  const toggle = await within(graph).findByRole("button", {
    name: "展开原研究分支的子活动",
  });
  const viewport = graph.querySelector("g[transform]")!;
  const camera = () => {
    const card = graph.querySelector('foreignObject[data-activity="branch"]')!;
    const [x, y, scale] = viewport
      .getAttribute("transform")!
      .match(/-?\d+(?:\.\d+)?/g)!
      .map(Number);
    return {
      x: x + Number(card.getAttribute("x")) * scale,
      y: y + Number(card.getAttribute("y")) * scale,
      scale,
    };
  };

  expect(within(graph).queryByRole("button", { name: /^深入核对/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "放大历程图" }));
  const before = camera();
  fireEvent.click(toggle);
  expect(camera()).toEqual(before);
  expect(within(graph).getByRole("button", { name: /^深入核对/ })).toBeTruthy();
  expect(
    within(graph).queryByRole("button", { name: /^更深层核对/ }),
  ).toBeNull();

  values = [...values, activity("new", "新加入的工作", "root")];
  rerender(<Harness version="2" />);
  expect(
    await within(graph).findByRole("button", { name: /^新加入的工作/ }),
  ).toBeTruthy();
  expect(camera()).toEqual(before);
  fireEvent.click(screen.getByRole("button", { name: "适应画布" }));
  expect(camera().scale).toBeLessThan(before.scale);
});

it("centers the selected branch between its connections when the reader narrows the canvas", async () => {
  let width = 1200;
  let resize = () => {};
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(private callback: () => void) {}
      observe(element: Element) {
        if (element.classList.contains("history-activity-canvas")) resize = this.callback;
      }
      disconnect() {}
    },
  );
  const readRect = HTMLElement.prototype.getBoundingClientRect;
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    function (this: HTMLElement) {
      return this.classList.contains("history-activity-canvas")
        ? new DOMRect(0, 0, width, 600)
        : readRect.call(this);
    },
  );
  history.mockImplementation(async () =>
    response([], {
      activities: [
        activity("root", "原研究"),
        activity("branch", "研究分支", "root"),
        activity("check", "深入核对", "branch"),
      ],
    }),
  );
  try {
    render(<Harness />);
    const graph = await screen.findByRole("group", {
      name: "研究活动与推进关系",
    });
    fireEvent.click(
      await within(graph).findByRole("button", {
        name: "展开研究分支的子活动",
      }),
    );
    fireEvent.click(within(graph).getByRole("button", { name: /^深入核对/ }));
    const viewport = graph.querySelector("g[transform]")!;
    const selected = graph.querySelector(
      'foreignObject[data-activity="check"]',
    )!;
    const camera = () => {
      const [x, y, scale] = viewport
        .getAttribute("transform")!
        .match(/-?\d+(?:\.\d+)?/g)!
        .map(Number);
      return {
        right:
          x +
          (Number(selected.getAttribute("x")) +
            Number(selected.getAttribute("width"))) *
            scale,
        y,
        scale,
      };
    };

    const before = camera();
    width = 680;
    act(resize);
    expect(before.right).toBeGreaterThan(width);
    const after = camera();
    const nodeWidth = Number(selected.getAttribute("width")) * after.scale;
    expect(after.right - nodeWidth / 2).toBeCloseTo(width / 2);
    expect(after.scale).toBe(before.scale);
    expect(after.y).toBe(before.y);
  } finally {
    vi.unstubAllGlobals();
  }
});

it("selects an old saved work locally and opens its exact object and full scientific judgment while preserving the graph", async () => {
  history.mockImplementation(async () => response([], { activities: [] }));
  const oldWork = {
    ...path.nodes[0],
    summary: "原图表仍使用保存时的共同样本。",
  };
  const oldPath: ResearchPath = {
    ...path,
    nodes: [
      oldWork,
      {
        id: "finding:original-record",
        kind: "finding",
        role: "finding",
        title: "共同样本的原判断",
        summary: "该判断保留原计算与适用范围。",
        status: "active",
        record_id: "original-record",
      },
    ],
    edges: [
      {
        id: "basis",
        source: oldWork.id,
        target: "finding:original-record",
        kind: "basis",
        label: "依据",
        reason: "原图表支持的判断",
      },
    ],
  };
  render(<Harness researchPath={oldPath} />);
  const graph = await screen.findByRole("group", {
    name: "已保存工作的科学关系",
  });
  fireEvent.click(within(graph).getByRole("button", { name: /加工前后测量/ }));
  const local = screen.getByRole("region", { name: "已保存工作" });
  expect(within(local).getByText("该判断保留原计算与适用范围。")).toBeTruthy();
  fireEvent.click(within(local).getByRole("button", { name: "打开原成果" }));
  expect(onOpen).toHaveBeenLastCalledWith(oldWork);
  fireEvent.click(within(local).getByRole("button", { name: "读取完整判断" }));
  expect(await screen.findByText("当前记录全文：original-record")).toBeTruthy();
  expect(screen.getByRole("group", { name: "已保存工作的科学关系" })).toBe(
    graph,
  );
  expect(
    within(graph)
      .getByRole("button", { name: /加工前后测量/ })
      .getAttribute("aria-pressed"),
  ).toBe("true");
});

it.each(
  [false, true].flatMap((expanded) => [
    {
      expanded,
      record: "expert-a",
      owner: "followup-a",
      title: "核对样本",
      reason: 1,
    },
    {
      expanded,
      record: "expert-a-later",
      owner: "followup-a",
      title: "核对样本",
      reason: 2,
    },
    {
      expanded,
      record: "expert-b",
      owner: "followup-b",
      title: "修正解读",
      reason: 3,
    },
  ]),
)(
  "reads the exact $record source with expanded=$expanded, including multiple reasons for one route",
  async ({ expanded, record, owner, title, reason }) => {
    const values: Activity[] = [
      activity("initial", "原研究方向"),
      activity("initial-a", "起始测量", "initial"),
      activity("initial-b", "起始解释", "initial"),
      activity("followup", "后续核查"),
      {
        ...activity("followup-a", "核对样本", "followup"),
        relations: [
          { target_id: "initial-a", kind: "correction", record_id: "expert-a" },
          {
            target_id: "initial-a",
            kind: "correction",
            record_id: "expert-a-later",
          },
        ],
      },
      {
        ...activity("followup-b", "修正解读", "followup"),
        relations: [
          { target_id: "initial-b", kind: "correction", record_id: "expert-b" },
        ],
      },
    ];
    history.mockImplementation(async () =>
      response([], { activities: values }),
    );
    render(<Harness />);
    const graph = await screen.findByRole("group", {
      name: "研究活动与推进关系",
    });
    await within(graph).findByRole("button", { name: /^后续核查/ });
    expect(screen.queryByRole("dialog")).toBeNull();
    if (!expanded) {
      fireEvent.click(
        within(graph).getByRole("button", { name: "收起原研究方向的子活动" }),
      );
      fireEvent.click(
        within(graph).getByRole("button", { name: "收起后续核查的子活动" }),
      );
    }
    const edge = graph.querySelector<SVGPathElement>(
      `path[data-target="${expanded ? owner : "followup"}"]`,
    )!;
    fireEvent.keyDown(edge, { key: "Enter" });
    if (!expanded || owner === "followup-a") {
      const picker = screen.getByRole("dialog", { name: "选择修正理由" });
      expect(
        within(picker).getAllByRole("button", { name: /原理由/ }),
      ).toHaveLength(expanded ? 2 : 3);
      expect(document.activeElement).toBe(
        within(picker).getAllByRole("button", { name: /原理由/ })[0],
      );
      fireEvent.click(
        within(picker).getByRole("button", {
          name: new RegExp(`原理由 ${reason}$`),
        }),
      );
    }
    expect(await screen.findByText(`当前记录全文：${record}`)).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(
      within(screen.getByRole("region", { name: "活动内容" })).getByRole(
        "heading",
        { name: title },
      ),
    ).toBeTruthy();
    expect(history).toHaveBeenCalledWith(
      "research",
      expect.objectContaining({ activity_id: owner }),
      expect.any(AbortSignal),
    );
    fireEvent.click(
      screen.getByRole("button", { name: "从这条原内容继续讨论" }),
    );
    expect(onDiscuss).toHaveBeenLastCalledWith({
      kind: "activity",
      activity_id: owner,
      source: { kind: "record", id: record },
    });
    expect(screen.getByRole("group", { name: "研究活动与推进关系" })).toBe(
      graph,
    );
  },
);

it("dismisses a merged reason chooser with Escape and returns keyboard focus to the original edge", async () => {
  const values: Activity[] = [
    activity("initial", "原研究"),
    {
      ...activity("followup", "后续核查"),
      relations: [
        { target_id: "initial", kind: "correction", record_id: "first" },
        { target_id: "initial", kind: "correction", record_id: "second" },
      ],
    },
  ];
  history.mockImplementation(async () => response([], { activities: values }));
  render(<Harness />);
  const edge = await screen.findByRole("button", { name: "选择2条修正理由" });
  fireEvent.keyDown(edge, { key: " " });
  const picker = screen.getByRole("dialog", { name: "选择修正理由" });
  fireEvent.keyDown(picker, { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.activeElement).toBe(edge);
  expect(screen.queryByText(/当前记录全文/)).toBeNull();
});

it("hides an internal route when its endpoints fold into the same node and restores its reason on reveal", async () => {
  const values: Activity[] = [
    activity("root", "样本核查"),
    activity("original", "原样本定义", "root"),
    {
      ...activity("revised", "修正样本解读", "root"),
      relations: [
        {
          target_id: "original",
          kind: "correction",
          record_id: "internal-expert",
        },
      ],
    },
  ];
  history.mockImplementation(async () => response([], { activities: values }));
  render(<Harness />);
  const expandedEdge = await screen.findByRole("button", {
    name: "读取修正理由",
  });
  expect(expandedEdge.getAttribute("data-source")).toBe("original");
  expect(expandedEdge.getAttribute("data-target")).toBe("revised");
  fireEvent.click(screen.getByRole("button", { name: "收起样本核查的子活动" }));
  expect(screen.queryByRole("button", { name: /读取.*修正理由/ })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "展开样本核查的子活动" }));
  const edge = screen.getByRole("button", { name: "读取修正理由" });
  fireEvent.click(edge);
  expect(await screen.findByText("当前记录全文：internal-expert")).toBeTruthy();
  expect(
    within(screen.getByRole("region", { name: "活动内容" })).getByRole(
      "heading",
      { name: "修正样本解读" },
    ),
  ).toBeTruthy();
  expect(
    screen.getByRole("group", { name: "研究活动与推进关系" }),
  ).toBeTruthy();
});

it("renders the saved seven-activity study as readable horizontal branches inside its real hierarchy container", async () => {
  history.mockImplementation(async () =>
    response([], { activities: pluralityActivities }),
  );
  render(<Harness />);
  const graph = await screen.findByRole("group", {
    name: "研究活动与推进关系",
  });
  await within(graph).findByRole("button", {
    name: `收起${pluralityActivities[0].title}的子活动`,
  });
  const cards = [...graph.querySelectorAll("foreignObject[data-activity]")];
  expect(cards).toHaveLength(7);
  const root = cards.find(
    (node) => node.getAttribute("data-activity") === "question",
  )!;
  const rootX = Number(root.getAttribute("x"));
  expect(
    cards
      .filter((node) => node !== root)
      .every((node) => Number(node.getAttribute("x")) > rootX),
  ).toBe(true);
  expect(cards.every((node) => Number(node.getAttribute("height")) >= 78)).toBe(
    true,
  );
  expect(cards.some((node) => Number(node.getAttribute("height")) < 120)).toBe(
    true,
  );
  for (const activity of pluralityActivities) {
    expect(within(graph).getByText(activity.title)).toBeTruthy();
    expect(within(graph).getByText(activity.question)).toBeTruthy();
  }
  expect(graph.querySelectorAll(".history-evidence-stems path")).toHaveLength(0);
  const edges = [...graph.querySelectorAll("path[data-source]")];
  expect(edges).toHaveLength(6);
  expect(
    edges.every((edge) => edge.getAttribute("data-source") === "question"),
  ).toBe(true);
  expect(edges.filter((edge) => edge.hasAttribute("marker-end"))).toHaveLength(
    3,
  );
  fireEvent.click(
    within(graph).getByRole("button", {
      name: `收起${pluralityActivities[0].title}的子活动`,
    }),
  );
  expect(graph.querySelectorAll("foreignObject[data-activity]")).toHaveLength(
    1,
  );
});

it("keeps an arriving node clickable when the workspace pauses following on pointer down", async () => {
  const onSelect = vi.fn();
  function Arrival() {
    const [following, setFollowing] = useState(true);
    return (
      <div onPointerDownCapture={() => setFollowing(false)}>
        <ResearchHistoryView research="research" version="1" active path={path}
          arrival={following ? {key: "completed", activity: "reading"} : undefined}
          onSelect={onSelect} onOpen={onOpen} />
      </div>
    );
  }
  render(<Arrival />);
  const button = await screen.findByRole("button", {name: /^落实专业读法/});
  expect(button.closest(".history-arrival")).toBeTruthy();
  fireEvent.pointerDown(button);
  expect(button.isConnected).toBe(true);
  fireEvent.pointerUp(button);
  fireEvent.click(button);
  expect(onSelect).toHaveBeenCalledWith({activity_id: "reading", source: null});
});

it("distinguishes the turn's primary activity and other recorded memberships from ordinary graph neighbors", async () => {
  const others = [...activities, activity("older", "较早的背景活动", "definitions")];
  history.mockResolvedValue({...response([]), activities: others});
  render(<ResearchHistoryView research="research" version="1" active path={{...path, activities: others}}
    arrival={{key: "turn", activity: "reading", related: ["definitions", "reading"]}}
    onSelect={vi.fn()} onOpen={onOpen} />);
  const root = await screen.findByRole("button", {name: /^核对测量/});
  expect(root.closest(".history-related-arrival")).toBeTruthy();
  expect((await screen.findByRole("button", {name: /^落实专业读法/})).closest(".history-arrival")).toBeTruthy();
  expect((await screen.findByRole("button", {name: /^较早的背景活动/})).closest(".history-related-arrival, .history-arrival")).toBeNull();
});

it("opens the overview for an ungrouped delivery without highlighting an unrelated activity", async () => {
  render(<ResearchHistoryView research="research" version="1" active path={path}
    arrival={{key: "first:1"}} onSelect={vi.fn()} onOpen={onOpen} />);
  await waitFor(() => expect(screen.getByRole("button", {name: "研究脉络"}).getAttribute("aria-pressed")).toBe("true"));
  expect(document.querySelector(".history-arrival")).toBeNull();
});

it("shows ungrouped methods before organization and updates the same method when its result arrives", async () => {
  const method = { id: "one", title: "婚后居住", status: "样本已准备" };
  vi.mocked(workspaceApi.activityWork).mockResolvedValue({
    activities: [], items: [], analyses: [method],
  });
  const page = render(<Harness version="before" />);
  await screen.findByText("样本已准备");
  const node = document.querySelector('[data-method="history:method:one"]');
  expect(node).toBeTruthy();
  const target = { kind: "job" as const, id: "original-run" };
  vi.mocked(workspaceApi.activityWork).mockResolvedValue({
    activities: [], items: [{ title: "分析结果", activity_ids: [], target }],
    analyses: [{ ...method, status: "结果可读", target }],
  });
  page.rerender(<Harness version="after" />);
  fireEvent.click(await screen.findByRole("button", {name: /结果可读.*婚后居住/}));
  expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({target}));
  expect(document.querySelector('[data-method="history:method:one"]')).toBe(node);
  expect(screen.queryByText("样本已准备")).toBeNull();
});

it("opens original evidence and its selected rows directly from an ungrouped research finding", async () => {
  const figure = { kind: "code", id: "run", artifact_name: "comparison.view.json" } as const;
  const selected = { ...figure, selection_ids: ["selected-bar"] };
  vi.mocked(workspaceApi.activityWork).mockResolvedValue({
    activities: [], analyses: [], items: [{ title: "观测比例", activity_ids: [], target: figure }],
    research_path: { research_id: "research", question: "两组的分布是否不同？", findings: [{
      id: "finding", title: "共同样本中两组比例不同", summary: "第一组有 374/408 个条目。", question: "", limitations: [],
      activity_ids: [], evidence: [
        {kind: "figure", title: "观测比例", target: figure},
        {kind: "figure", title: "第一组的观测比例", target: selected},
      ],
    }] },
  });
  render(<Harness />);
  const overview = await screen.findByRole("region", { name: "研究问题与判断" });
  expect(within(overview).getByRole("heading", {name: "两组的分布是否不同？"})).toBeTruthy();
  expect(within(overview).getByText("第一组有 374/408 个条目。")).toBeTruthy();
  expect(screen.queryByText("研究中的分析与成果")).toBeNull();
  fireEvent.click(within(overview).getByRole("button", {name: "观测比例"}));
  expect(onOpen).toHaveBeenLastCalledWith(expect.objectContaining({ target: figure }));
  fireEvent.click(within(overview).getByText("其他引用（1）"));
  fireEvent.click(within(overview).getByRole("button", {name: /第一组的观测比例/}));
  expect(onOpen).toHaveBeenLastCalledWith(expect.objectContaining({ target: selected }));
  fireEvent.click(within(overview).getByRole("button",{name:"共同样本中两组比例不同"}));
  expect(await screen.findByText("当前记录全文：finding")).toBeTruthy();
});
