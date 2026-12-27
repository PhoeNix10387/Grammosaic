// @vitest-environment jsdom
import { useState } from "react";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi, type MockInstance } from "vitest";
import { workspaceApi, type ResearchPath } from "../../shared/api/workspace";
import type { MemoryEntry } from "../../shared/api/memory";
import { ResearchHistoryView as HistoryView } from "./ResearchHistoryView";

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
      <button onClick={() => onReadingChange?.("revised-record")}>读取后续修订</button>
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
  details: kind === "message" ? { event_kind: "message", source: "user_request" } : {},
  ...extra,
});
const user = source("42", "message", "只研究fricatives");
const later = source("60", "message", "农业主导仍保持农业主导");
const chart = source("chart", "visualization", "加工前后测量");
const currentRecord = source("current-record", "record", "共同样本不能证明关联", {
  excerpt: "当前解释已修正，原样本与准备保持。",
  status: "active",
  details: { record_type: "finding" },
});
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
const response = (sources: HistorySource[], extra: Partial<HistoryReading> = {}): HistoryReading => ({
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
  items = [],
  onOpenFinding,
  reader,
  onOpenSource,
}: {
  version?: string;
  initial?: HistorySelection;
  reader?: React.ComponentProps<typeof HistoryView>["reader"];
  items?: NonNullable<React.ComponentProps<typeof HistoryView>["catalog"]>["items"];
  onOpenFinding?: React.ComponentProps<typeof HistoryView>["onOpenFinding"];
  onOpenSource?: React.ComponentProps<typeof HistoryView>["onOpenSource"];
}) {
  const [selection, onSelect] = useState<HistorySelection>(initial ?? {});
  return (
    <HistoryView
      research="research"
      version={version}
      reader={reader}
      activityMode
      catalog={{ activities, runs: [], items }}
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
  expect((await screen.findByRole("link", { name: "打开网页" })).getAttribute("href")).toBe(
    "https://www.glossa-journal.org/article/id/5222/",
  );
  fireEvent.click(screen.getByText("查看保存的原文"));
  expect(screen.getByText("The original saved passage.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /语法原书/ }));
  fireEvent.click(await screen.findByRole("button", { name: "阅读全文" }));
  expect(openSource).toHaveBeenCalledWith({
    document_id: "original-document",
    release: "original-release",
  });
});

it("opens each named artifact and the exact result referenced by a finding", async () => {
  const cited = {
    kind: "code" as const, id: "original-run", artifact_name: "estimates.view.json",
    selection_ids: ["estimate:B"], member_focus: {
      run_id: "earlier", artifact_name: "rows.csv", row_indices: [3, 7],
      role: "numerator" as const, reference_rows: [3, 7, 9],
    },
  };
  const earlier = { kind: "code" as const, id: "original-run", artifact_name: "prior.csv", version: "v1" };
  records.set(currentRecord.ref.id, {
    id: currentRecord.ref.id,
    kind: "evidence",
    scope_basis: "unspecified",
    text: "保存判断",
    status: "active",
    record_type: "finding",
    targets: [
      { kind: "code", id: "original-run" },
      { kind: "code", id: "original-run", artifact_name: "residual_split_by_level.csv" },
      { kind: "code", id: "original-run", artifact_name: "residual_vs_rest_slopes.csv" },
      {kind:"code",id:"original-result",artifact_name:"coefficient.science.json"},
      { kind: "task", id: "source-task" },
    ],
    evidence_objects: [
      {
        kind: "code",
        id: "original-run",
        artifact_name: "residual_split_by_level.csv",
        row_indices: [3, 7],
      },
      {
        kind: "code",
        id: "original-run",
        artifact_name: "estimates.view.json",
        selection_ids: ["estimate:B"],
      },
      { kind: "common_sample", id: "sample/exact_glottocode" },
      cited,
      earlier,
    ],
  });
  const openFinding = vi.fn();
  render(
    <Harness initial={{ activity_id: "reading", source: currentRecord.ref }} onOpenFinding={openFinding} />,
  );
  fireEvent.click(await screen.findByRole("button", { name: "打开 residual_vs_rest_slopes.csv" }));
  expect(openFinding).toHaveBeenCalledWith({
    kind: "code",
    id: "original-run",
    artifact_name: "residual_vs_rest_slopes.csv",
  });
  fireEvent.click(screen.getByRole("button", { name: "打开 coefficient.science.json" }));
  expect(openFinding).toHaveBeenLastCalledWith({kind:"code",id:"original-result",artifact_name:"coefficient.science.json"});
  expect(screen.queryByRole("button", { name: "打开原代码运行" })).toBeNull();
  expect(screen.queryByRole("button", { name: "打开 residual_split_by_level.csv" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "查看原图选区（1 项）" }));
  expect(openFinding).toHaveBeenLastCalledWith({
    kind: "code",
    id: "original-run",
    artifact_name: "estimates.view.json",
    selection_ids: ["estimate:B"],
  });
  fireEvent.click(screen.getByRole("button", { name: "查看原表选区（2 行）" }));
  expect(openFinding).toHaveBeenLastCalledWith({
    kind: "code",
    id: "original-run",
    artifact_name: "residual_split_by_level.csv",
    row_indices: [3, 7],
  });
  fireEvent.click(screen.getByRole("button", { name: "查看精确匹配的共同样本" }));
  expect(openFinding).toHaveBeenLastCalledWith({ kind: "common_sample", id: "sample/exact_glottocode" });
  fireEvent.click(screen.getByRole("button", { name: /这一档 2 行，参照 3 行/ }));
  expect(openFinding).toHaveBeenLastCalledWith(cited);
  fireEvent.click(screen.getByRole("button", { name: "查看原始依据" }));
  expect(openFinding).toHaveBeenLastCalledWith({ kind: "evidence", target: earlier });
});

it("reads the chosen activity without a second graph and opens each saved product only once", async () => {
  const items = [{ activity_ids: ["reading"], title: chart.title, target: path.nodes[0].target! }];
  render(<Harness initial={{ activity_id: "reading" }} items={items} />);
  const detail = screen.getByRole("region", { name: "活动内容" });
  await within(detail).findByText(currentRecord.title);
  expect(history).toHaveBeenCalledWith(
    "research",
    { activity_id: "reading", limit: 50 },
    expect.any(AbortSignal),
  );
  expect(screen.queryByRole("search")).toBeNull();
  expect(screen.queryByLabelText("活动与成果索引")).toBeNull();
  fireEvent.click(within(detail).getByRole("button", { name: chart.title }));
  expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ target: path.nodes[0].target }));
  fireEvent.click(screen.getByText(currentRecord.title));
  expect(screen.getByText("当前记录全文：current-record")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "关闭原内容" }));
  expect(screen.queryByLabelText("原内容阅读")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "核对测量" }));
  await waitFor(() =>
    expect(history).toHaveBeenLastCalledWith(
      "research",
      { activity_id: "definitions", limit: 50 },
      expect.any(AbortSignal),
    ),
  );
  expect(screen.getByRole("button", { name: /落实专业读法/ })).toBeTruthy();
});

it("opens a finding outside an activity without loading a list of unrelated sources", () => {
  render(<Harness initial={{ source: currentRecord.ref }} />);
  expect(screen.getByText("当前记录全文：current-record")).toBeTruthy();
  expect(history).not.toHaveBeenCalled();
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
  fireEvent.click(await screen.findByRole("button", { name: /只研究fricatives/ }));
  await screen.findByText(/的有无，不重做已有计算/);
  fireEvent.click(screen.getByRole("button", { name: "继续读取较晚内容" }));
  await screen.findByRole("button", { name: /农业主导仍保持农业主导/ });
  act(() => screen.getByRole("button", { name: "关闭原内容" }).focus());
  const focus = document.activeElement;
  history.mockImplementation(async (_research, options) =>
    response(options?.limit === 1 ? [] : [user, later], { total: 2 }),
  );
  view.rerender(<Harness version="2" initial={{ activity_id: "reading" }} />);
  await waitFor(() => expect(history).toHaveBeenCalledTimes(3));
  expect(await screen.findByRole("button", { name: /农业主导仍保持农业主导/ })).toBeTruthy();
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
  fireEvent.click(await screen.findByRole("button", { name: /只研究fricatives/ }));
  await waitFor(() => expect(original).toHaveBeenCalledTimes(1));
  fireEvent.click(screen.getByRole("button", { name: /农业主导仍保持农业主导/ }));
  await screen.findByText("第二条真实原话");
  await act(async () => firstResolve({ kind: "message", data: { text: "过时请求的原话" } }));
  expect(screen.queryByText("过时请求的原话")).toBeNull();
  expect((original.mock.calls[0][3] as AbortSignal).aborted).toBe(true);
});

it("reads assistant excerpts without markup or nested links and preserves literal user text", async () => {
  history.mockImplementation(async () =>
    response([
      source("43", "message", "助手回复", {
        details: { event_kind: "result" },
        excerpt: "- **91.7%**（见[原表](table.csv)）",
      }),
      source("44", "message", "原问题", { excerpt: "保留 **91.7%**" }),
      source("45", "message", "助手回复", {
        details: { event_kind: "reply" },
        excerpt: "**原图用 408 作分母，比例为 91.7%。",
      }),
    ]),
  );
  render(<Harness initial={{ activity_id: "reading" }} />);
  const reply = await screen.findByRole("button", { name: /助手回复.*91\.7%.*原表/ });
  expect(reply.textContent).toContain("91.7%（见原表）");
  expect(reply.querySelector("a,button")).toBeNull();
  expect(screen.getByText("原图用 408 作分母，比例为 91.7%。")).toBeTruthy();
  expect(screen.getByText("保留 **91.7%**")).toBeTruthy();
});

it("retains the original record comparison while continuing from the exact revision being read", async () => {
  render(<Harness initial={{ activity_id: "reading" }} />);
  fireEvent.click(await screen.findByRole("button", { name: /共同样本不能证明关联/ }));
  fireEvent.click(screen.getByRole("button", { name: "读取后续修订" }));
  expect(screen.getByText("当前记录全文：current-record")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "引用这条记录" }));
  expect(onDiscuss).toHaveBeenLastCalledWith({
    kind: "activity",
    activity_id: "reading",
    source: { kind: "record", id: "revised-record" },
  });
});
