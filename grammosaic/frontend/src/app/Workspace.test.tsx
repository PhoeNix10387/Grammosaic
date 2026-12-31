import { material } from "../test/materials";
// @vitest-environment jsdom
import { useContext, useState, type ReactNode } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import type { Study } from "../shared/study";
import { useProcessingEdits } from "../shared/processingEdits";
import { reportApi, type ProgressReport } from "../shared/api/report";
import type { Research, ViewState } from "../shared/api/client";
import { ApiError } from "../shared/api/client";
import type { Proposal } from "../shared/api/client";
import {
  askAboutSelection,
  readResearchElementsDrop,
  requestResearchAttachment,
  writeResearchElementDrag,
  type ResearchAttachment,
} from "../shared/ResearchElement";
import type {
  Material,
  PathNode,
  ReportDelivery,
  ResearchDelivery,
  ResearchPath,
  ResearchObjectReference,
} from "../shared/api/workspace";
import { workspaceApi } from "../shared/api/workspace";
import type { FindingOriginal } from "../features/research-history/ResearchHistoryView";
import { Workspace } from "./Workspace";
import * as tables from "./tableInputs";
import type { MaterialProcessingDraft } from "../features/analysis/MaterialProcessingWorkspace";
import {
  materialExploration,
  type ExplorationReference,
} from "./explorationPages";
import { ModalDiscussionContext } from "../shared/ModalAssistant";
import type { CodeRun } from "../shared/api/code";
import type { ResearchAnalysis } from "../shared/api/workspace";
import type { ReadingPosition } from "../features/sources/evidenceNavigation";

function selectWorkPage(title: string) {
  if (title === "研究记录") {
    openHistory();
    return;
  }
  if (title === "研究报告") {
    fireEvent.click(screen.getByRole("button", { name: "打开研究报告" }));
    return;
  }
  fireEvent.click(screen.getByRole("tab", {name:title}));
}

function historyToggle() {
  return screen.getByRole("button", { name: "研究记录" });
}

function openHistory() {
  const trigger = historyToggle();
  if (trigger.getAttribute("aria-expanded") === "false")
    fireEvent.click(trigger);
  return within(screen.getByRole("dialog", { name: "研究记录" }));
}

function closeHistory() {
  const dialog = screen.queryByRole("dialog", {
    name: /^研究(记录|判断|活动)$/,
  });
  if (dialog)
    fireEvent.click(within(dialog).getByRole("button", { name: "关闭窗口" }));
}

it("keeps view save conflicts compact while retaining the content editing decision", () => {
  const view = render(
    <View
      studyOverrides={{
        error: new ApiError(409, "view changed"),
        errorKind: "view",
      }}
    />,
  );
  expect(screen.getByText(/浏览位置有冲突。当前图形与选择已保留/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "使用当前浏览位置" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "重试" })).toBeNull();
  expect(screen.queryByRole("button", { name: "查看服务器版本" })).toBeNull();
  expect(
    screen.queryByRole("button", { name: "使用当前编辑重新提交" }),
  ).toBeNull();
  view.rerender(
    <View
      studyOverrides={{
        error: new ApiError(409, "content changed"),
        errorKind: "edit",
      }}
    />,
  );
  expect(screen.getByRole("button", { name: "查看服务器版本" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "重试保存" })).toBeNull();
  expect(
    screen.getByRole("button", { name: "使用当前编辑重新提交" }),
  ).toBeTruthy();
});
import type { Task } from "../features/assistant/taskState";
import {
  researchActionsApi,
  type ResearchQuestion,
} from "../shared/api/researchActions";
const state = vi.hoisted(() => ({
  delivery: vi.fn(async (): Promise<ResearchDelivery | null> => null),
  stop: vi.fn(),
  report: vi.fn(),
  realReports: false,
  savePlan: vi.fn(),
  lateProcessingOpen: undefined as undefined | (() => void),
  tasks: [] as Task[],
  runs: [] as CodeRun[],
  resultReaders: new Map<
    string,
    (id: string, artifact?: string | null) => void
  >(),
  resultRequests: new Map<string, ReadingPosition | undefined>(),
  selectIndependent: undefined as undefined | ((position: Extract<ResearchObjectReference, {kind: "code"}>) => void),
  resume: undefined as undefined | ((position: ReadingPosition) => void),
  openFinding: undefined as undefined | ((target: FindingOriginal) => void),
  lateExplorationRead: undefined as undefined | (() => void),
  beforeSend: undefined as
    | undefined
    | ((references: ResearchObjectReference[]) => Promise<void>),
  catalog: vi.fn(
    async (): Promise<
      Awaited<ReturnType<typeof workspaceApi.activityWork>>
    > => ({
      activities: [],
      items: [],
      runs: [],
    }),
  ),
  navigationFixture: undefined as ResearchPath | undefined,
}));
vi.mock("../shared/api/workspace", async (original) => {
  const actual = await original<typeof import("../shared/api/workspace")>();
  return {
    ...actual,
    workspaceApi: {
      ...actual.workspaceApi,
      activityWork: state.catalog,
      delivery: state.delivery,
    },
  };
});
vi.mock("../features/research-history/ResearchHistoryView", () => ({
  ResearchHistoryView: ({
    catalog,
    selection,
    replyKey,
    onSelect,
    onOpen,
    onOpenFinding,
  }: {
    catalog?: Awaited<ReturnType<typeof workspaceApi.activityWork>>;
    replyKey?: string;
    selection?: {
      activity_id?: string | null;
      source?: { kind: "message"; id: string } | null;
    };
    onSelect: (selection: {
      activity_id?: string | null;
      source?: { kind: "message"; id: string } | null;
    }) => void;
    onOpen: (node: PathNode) => void;
    onOpenFinding?: (target: FindingOriginal) => void;
  }) => {
    const path = catalog && state.navigationFixture;
    state.openFinding = onOpenFinding;
    return (
      <div aria-label="研究记录路由">
        <output aria-label="记录的回复版本">{replyKey}</output>
        <output aria-label="历程当前选择">
          {JSON.stringify(selection ?? {})}
        </output>
        {path?.nodes.map((node) => (
          <span key={node.id}>
            <button
              onClick={() =>
                onSelect({ activity_id: "saved-activity", source: null })
              }
            >
              选择{node.title}
            </button>
            <button onClick={() => onOpen(node)}>打开{node.title}</button>
          </span>
        ))}
        {path?.edges.map((edge) => (
          <button
            key={edge.id}
            onClick={() =>
              onSelect({
                activity_id: "saved-activity",
                source: { kind: "message", id: "12" },
              })
            }
          >
            选择{edge.label}
          </button>
        ))}
      </div>
    );
  },
}));
vi.mock("../shared/api/visualizations", async (original) => ({
  ...(await original<typeof import("../shared/api/visualizations")>()),
  visualizationsApi: { list: vi.fn(async () => []) },
}));
vi.mock("../shared/api/researchActions", async (original) => {
  const actual =
    await original<typeof import("../shared/api/researchActions")>();
  return {
    ...actual,
    researchActionsApi: {
      ...actual.researchActionsApi,
      questions: vi.fn(async () => []),
    },
  };
});
vi.mock("../features/assistant/AssistantActivity", async (original) => ({
  ...(await original<
    typeof import("../features/assistant/AssistantActivity")
  >()),
  useAssistantEvents: () => ({ events: [], error: "", retry: vi.fn() }),
}));
vi.mock("../features/assistant/useAssistant", () => ({
  useAssistant: (
    _study: Study,
    beforeSend: (references: ResearchObjectReference[]) => Promise<void>,
  ) => {
    state.beforeSend = beforeSend;
    return { tasks: state.tasks, stopAll: state.stop };
  },
}));
vi.mock("../features/code/useCodeRuns", () => ({
  useCodeRuns: () => ({
    runs: state.runs,
    busy: false,
    error: "",
    refresh: vi.fn(),
  }),
}));
vi.mock("../features/analysis/ResearchResults", () => ({
  ResearchResults: ({
    analysisId,
    question,
    reading,
    runs,
    onOpen,
    onSelectReading,
    requestedReading,
    onReference,
    actions,
  }: {
    onReference?: (reference: ResearchObjectReference | null) => void;
    actions?: ReactNode;
    analysisId?: string;
    question: string;
    reading?: { run_id: string };
    runs: CodeRun[];
    onOpen: (id: string, artifact?: string | null) => void;
    onSelectReading?: typeof state.selectIndependent;
    requestedReading?: ReadingPosition;
  }) => {
    state.resultReaders.set(analysisId ?? "independent", onOpen);
    state.resultRequests.set(analysisId ?? "independent", requestedReading);
    if (!analysisId) state.selectIndependent = onSelectReading;
    return (
      <div aria-label={`分析结果 ${analysisId ?? "独立"}`}>
        {actions}
        <p>{question}</p>
        <button
          onClick={() =>
            onReference?.({
              kind: "code",
              run_id: reading?.run_id ?? "code-b",
              artifact_name: "main.view.json",
              selection_ids: ["original-group"],
            })
          }
        >
          选择当前图对象
        </button>
        <output aria-label="结果运行">
          {runs.map((run) => run.id).join(",")}
        </output>
        <output aria-label="原代码引用">{reading?.run_id}</output>
        {!analysisId && <output aria-label="独立原件位置">{JSON.stringify(reading)}</output>}
      </div>
    );
  },
}));
vi.mock("../features/report/ReportPanel", async (original) => {
  const { ReportPanel } = await original<typeof import("../features/report/ReportPanel")>();
  return { ReportPanel: (props: React.ComponentProps<typeof ReportPanel>) => {
    const [generated, setGenerated] = useState(false);
    if (state.realReports) return <ReportPanel {...props} />;
    const { reportId, onReportChange } = props;
    return (
      <>
        <output aria-label="原报告引用">{reportId}</output>
        {["first", "second"].map(id =>
          <button key={id} type="button" onClick={() => onReportChange?.({
            id, title:"同名报告", created_at:"2026-10-25T07:00:00Z",
          } as ProgressReport)}>读到 {id}</button>
        )}
        <button
          onClick={() => {
            state.report();
            setGenerated(true);
          }}
        >
          {generated ? "报告已生成" : "生成报告"}
        </button>
      </>
    );
  }};
});
vi.mock("../features/measurements/VariableDefinition", async (original) => ({
  ...await original<typeof import("../features/measurements/VariableDefinition")>(),
  Card: () => <div>变量原始定义</div>,
}));
vi.mock("../features/sources/SourceReader", () => ({
  SourceReader: () => <p>当前阅读的原文</p>,
}));
vi.mock("../features/samples/LazyExploration", () => ({
  SourceExploration: ({
    study,
    active,
    openMaterials,
    reference,
    onReferenceChange,
    onScope,
  }: {
    study: Study;
    active: boolean;
    openMaterials: () => void;
    reference: ExplorationReference;
    onReferenceChange: (reference: ExplorationReference) => void;
    onScope?: () => void;
  }) => {
    const [value, setValue] = useState("");
    return (
      <>
        <p data-testid="exploration-reader" data-active={String(active)}>
          独立探索
        </p>
        <input
          aria-label="探索范围"
          value={value}
          onChange={(event) => setValue(event.target.value)}
        />
        <button onClick={openMaterials}>从探索取用材料</button>
        {onScope && <button onClick={onScope}>范围</button>}
        <button
          onClick={() =>
            onReferenceChange({
              ...reference,
              query: {
                ...reference.query,
                input_materials: reference.query.input_materials ?? study.server.materials.filter(
                  m => reference.query.variables.includes(m.id),
                ),
              },
              common_sample_ref: "sample:read",
              object_keys: ["language:abcd1234"],
              reading: { view: "missing" },
            })
          }
        >
          查看缺失
        </button>
        <button
          onClick={() => {
            state.lateExplorationRead = () =>
              onReferenceChange({
                ...reference,
                reading: { view: "map" },
              });
          }}
        >
          模拟延迟读图
        </button>
      </>
    );
  },
}));
const testTransform = {
  method: { kind: "formula", expression: "x1+x2", unit: "combined" },
  name: "保存的草稿",
  estimation_basis: "variable",
} satisfies NonNullable<MaterialProcessingDraft["transform"]>;

vi.mock("../features/analysis/MaterialProcessingWorkspace", () => ({
  MaterialProcessingWorkspace: ({
    materials,
    mode,
    draft,
    active,
    onDraftChange,
    onOpenMaterials,
  }: {
    materials: Material[];
    mode: string;
    draft: MaterialProcessingDraft;
    active: boolean;
    onDraftChange: (draft: MaterialProcessingDraft) => void;
    onOpenMaterials: (ids: string[]) => void;
  }) => (
    <>
      <output aria-label="加工页面状态">
        {JSON.stringify({
          ids: materials.map((item) => item.id),
          mode,
          draft,
          active,
        })}
      </output>
      <button onClick={() => onDraftChange({ transform: testTransform })}>
        填写加工草稿
      </button>
      <button
        onClick={() => {
          state.lateProcessingOpen = () => onOpenMaterials([materials[0].id]);
        }}
      >
        模拟延迟加工结果
      </button>
    </>
  ),
}));
vi.mock("../features/analysis/ResearchChoices", () => ({
  ResearchChoices: ({
    onAdopted,
    onInspectVariable,
    open,
  }: {
    onInspectVariable: (measurement: Material["measurement"]) => void;
    onAdopted: (proposal: Proposal) => void;
    open?: boolean;
  }) =>
    open ? (
      <>
        <button onClick={() => onInspectVariable({ id: "dplace:derived", sha256: "product-sha" })}>
          查看建议产物
        </button>
        <button onClick={() => onInspectVariable({ id: "grambank:GB001", sha256: "previous" })}>
          查看原建议
        </button>
        <button
          onClick={() =>
            onAdopted({
              kind: "measurements",
              measurements: [{ id: "grambank:GB001", sha256: "sha" }],
            } as Proposal)
          }
        >
          采用变量建议
        </button>
      </>
    ) : null,
}));
vi.mock("../features/assistant/Assistant", async (original) => ({
  ...(await original<typeof import("../features/assistant/Assistant")>()),
  Assistant: ({
    inquiryAtSend,
    onOpenDelivery,
    onOpenDirection,
    references,
    addReference,
    onResumePosition,
    requestedTask,
    onComposeEdit,
    attachmentRequest,
  }: {
    inquiryAtSend?: string;
    onOpenDelivery: (target: {kind: "report"; id: string}) => void;
    onOpenDirection: (id: string) => void;
    requestedTask?: { id: string; questionId?: string };
    attachmentRequest?: ResearchAttachment;
    onComposeEdit?: () => void;
    onResumePosition: (position: ReadingPosition) => void;
    references: unknown[];
    addReference: (value: ResearchObjectReference) => void;
  }) => {
    state.resume = onResumePosition;
    const target = useContext(ModalDiscussionContext);
    return (
      <div
        aria-label="助手输入"
        onDrop={(event) => {
          const value = readResearchElementsDrop(event.dataTransfer);
          if (value?.researchId === "r") value.references.forEach(addReference);
        }}
      >
        <output aria-label="提问所属问题">{inquiryAtSend}</output>
        {state.realReports && <button onClick={() => onOpenDelivery({ kind: "report", id: "first" })}>
          旧答复引用的初稿
        </button>}
        <button onClick={() => onOpenDirection("question-a")}>
          从回复定位第一个问题
        </button>
        <button
          onClick={() =>
            onResumePosition({
              kind: "code",
              run_id: "code-b",
              artifact_name: "old.svg",
              scroll: 0,
            })
          }
        >
          打开原代码引用
        </button>
        <button
          onClick={() =>
            onResumePosition({
              kind: "code",
              run_id: "run-a",
              artifact_name: "estimates.csv",
              row_indices: [7],
              scroll: 14,
            })
          }
        >
          打开原估计引用
        </button>
        消息引用 {references.length}
        <output aria-label="显式消息引用">{JSON.stringify(references)}</output>
        <textarea aria-label="助手草稿" onChange={onComposeEdit} />
        <output aria-label="请求讨论">{JSON.stringify(requestedTask)}</output>
        <output aria-label="待加入的引用">
          {JSON.stringify(attachmentRequest)}
        </output>
        <output aria-label="窗口讨论对象">{JSON.stringify(target)}</output>
      </div>
    );
  },
}));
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
  state.realReports = false;
  vi.mocked(researchActionsApi.questions).mockReset().mockResolvedValue([]);
  localStorage.clear();
  state.delivery.mockReset().mockResolvedValue(null);
  state.tasks = [];
  state.runs = [];
  state.resultRequests.clear();
  state.selectIndependent = undefined;
  state.openFinding = undefined;
  state.lateExplorationRead = undefined;
  state.lateProcessingOpen = undefined;
  state.catalog
    .mockReset()
    .mockResolvedValue({ activities: [], items: [], runs: [] });
  state.navigationFixture = undefined;
  vi.clearAllMocks();
});
const measurement = { id: "grambank:GB001", sha256: "sha" };
const observedMaterial = material(measurement, "变量一");
const existingExploration = {
  active_exploration_id: "existing-reader",
  explorations: [
    {
      id: "existing-reader",
      title: "变量一",
      reference: materialExploration([observedMaterial.id]),
    },
  ],
};
function pathFixture(): ResearchPath {
  const nodes: PathNode[] = [
    {
      id: "path-analysis",
      kind: "work",
      role: "analysis",
      title: "原方法",
      summary: "保存的方法",
      status: "saved",
      target: { kind: "analysis", id: "a" },
    },
    {
      id: "path-execution",
      kind: "work",
      role: "analysis",
      title: "原运行",
      summary: "保存的运行",
      status: "succeeded",
      target: { kind: "code", id: "run-a" },
    },
    {
      id: "path-code",
      kind: "work",
      role: "analysis",
      title: "原代码图",
      summary: "保存的图形",
      status: "succeeded",
      target: { kind: "code", id: "code-b", artifact_name: "main.view.json" },
    },
    {
      id: "path-report",
      kind: "work",
      role: "analysis",
      title: "原报告",
      summary: "保存的报告",
      status: "saved",
      target: { kind: "report", id: "path-report-id" },
    },
  ];
  return {
    research_id: "r",
    title: "研究",
    activities: [],
    nodes,
    edges: [
      {
        id: "path-edge",
        source: "path-analysis",
        target: "path-execution",
        kind: "uses",
        label: "采用原方法",
        reason: "原运行绑定",
      },
    ],
  };
}
it("retains the history cursor across visits without attaching the message that anchors a turn", async () => {
  state.navigationFixture = pathFixture();
  render(
    <View initialContext={{ center: "analysis", active_analysis_id: "a" }} />,
  );
  expect(historyToggle().getAttribute("aria-expanded")).toBe("false");
  expect(screen.queryByRole("region", { name: "研究记录" })).toBeNull();
  openHistory();
  expect(historyToggle().getAttribute("aria-expanded")).toBe("true");
  await screen.findByRole("button", { name: "选择原方法" });
  expect(screen.queryByRole("button", { name: "收起研究路径" })).toBeNull();
  expect(
    JSON.parse(screen.getByLabelText("窗口讨论对象").textContent!),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "选择原方法" }));
  expect(
    JSON.parse(screen.getByLabelText("窗口讨论对象").textContent!),
  ).toEqual({ kind: "activity", activity_id: "saved-activity", source: null });
  fireEvent.click(screen.getByRole("button", { name: "选择采用原方法" }));
  expect(
    JSON.parse(screen.getByLabelText("窗口讨论对象").textContent!),
  ).toBeNull();
  expect(JSON.parse(screen.getByLabelText("显式消息引用").textContent!)).toEqual([]);
  closeHistory();
  expect(historyToggle().getAttribute("aria-expanded")).toBe("false");
  expect(screen.getByRole("tabpanel", { name: "保存分析" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "研究记录" })).toBeTruthy();
  selectWorkPage("研究记录");
  expect(
    JSON.parse(screen.getByLabelText("历程当前选择").textContent!),
  ).toEqual({
    activity_id: "saved-activity",
    source: { kind: "message", id: "12" },
  });
  expect(state.stop).not.toHaveBeenCalled();
});

it("retains the explicit graph question through records, evidence and back, and locates reply links on the home page", async () => {
  state.navigationFixture = pathFixture();
  state.catalog.mockResolvedValue({
    activities: [],
    runs: [],
    items: [],
    inquiry: {
      title: "名词的性",
      interest: { text: "原始问题" },
      measurements: [],
      items: ["question-a", "question-b"].map((id, i) => ({
        id,
        version: 1,
        updated_at: "2026-12-13T00:00:00Z",
        origin: { actor: "user" as const },
        content: {
          kind: "question" as const,
          text: i ? "语系收录是否不均？" : "哪些语言区分性别？",
          uses: [
            { analysis_id: "a", purpose: i ? "语系内比较" : "逐语言对照" },
          ],
        },
      })),
      analyses: [{ id: "a", title: "同一批语言", tables: [] }],
    },
  });
  render(<View />);
  const question = () => screen.getByLabelText("提问所属问题").textContent;
  const home = await screen.findByRole("region", { name: "研究概况" });
  expect(question()).toBe("");
  fireEvent.click(within(home).getByText("语系收录是否不均？"));
  fireEvent.click(within(home).getByText("原始提问"));
  fireEvent.click(within(home).getByText("收起发现"));
  fireEvent.click(screen.getByRole("button", { name: "专注画布" }));
  const toolbar = screen.getByRole("group", { name: "研究图工具" });
  expect(toolbar.closest(".study-bar")).toBeTruthy();
  expect(within(toolbar).getByText("展开发现")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "退出专注" }));
  expect(within(home).getByText("展开发现")).toBeTruthy();
  const canvas = within(home).getByRole("region", { name: "研究图画布" });
  canvas.scrollTop = 138;
  const records = openHistory();
  expect(
    JSON.parse(records.getByLabelText("历程当前选择").textContent!),
  ).toEqual({});
  closeHistory();
  expect(canvas.scrollTop).toBe(138);
  expect(question()).toBe("question-b");
  selectWorkPage("保存分析");
  expect(question()).toBe("");
  fireEvent.click(screen.getByRole("button", { name: "研究图" }));
  const back = screen.getByRole("region", { name: "研究概况" });
  expect(within(back).getByRole("region", { name: "研究图画布" }).scrollTop).toBe(138);
  expect(within(back).getByText("收起原话")).toBeTruthy();
  expect(within(back).getByText("展开发现")).toBeTruthy();
  expect(question()).toBe("question-b");
  fireEvent.click(within(back).getByText("同一批语言"));
  fireEvent.click(screen.getByText("打开完整分析"));
  expect(question()).toBe("");
  fireEvent.click(screen.getByRole("button", { name: "返回节点详情" }));
  expect(screen.getByRole("button", { name: "返回研究图" })).toBeTruthy();
  fireEvent.click(screen.getByText("打开完整分析"));
  expect(screen.getByRole("button", { name: "返回节点详情" })).toBeTruthy();
  const index = openHistory();
  fireEvent.click(index.getByRole("button", { name: "选择采用原方法" }));
  fireEvent.click(index.getByRole("button", { name: "打开原方法" }));
  expect(screen.queryByRole("button", { name: "返回节点详情" })).toBeNull();
  expect(screen.queryByRole("button", { name: "返回研究图" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "返回研究记录" }));
  expect(
    JSON.parse(screen.getByLabelText("历程当前选择").textContent!).source.id,
  ).toBe("12");
  closeHistory();
  fireEvent.click(screen.getByRole("button", { name: "研究图" }));
  expect(screen.getByText("打开完整分析")).toBeTruthy();
  expect(question()).toBe("question-b");
  openHistory();
  fireEvent.click(screen.getByText("从回复定位第一个问题"));
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  expect(screen.queryByText("打开完整分析")).toBeNull();
  expect(question()).toBe("question-a");
  expect(screen.getByText("逐语言对照")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "回到全图" }));
  expect(question()).toBe("");
  expect(state.catalog).toHaveBeenCalledTimes(1);
});

it("keeps explicit discussion attachments while a graph selection changes", async () => {
  state.navigationFixture = pathFixture();
  render(<View initialContext={{ center: "overview" }} />);
  openHistory();
  await screen.findByRole("button", { name: "选择原方法" });
  const explicit = { kind: "report", report_id: "explicit-report" };
  fireEvent.drop(screen.getByLabelText("助手输入"), {
    dataTransfer: {
      types: ["application/x-grammosaic-research-object"],
      getData: () =>
        JSON.stringify({ researchId: "r", references: [explicit] }),
    },
  });
  fireEvent.click(screen.getByRole("button", { name: "选择原方法" }));
  fireEvent.click(screen.getByRole("button", { name: "选择采用原方法" }));
  expect(
    JSON.parse(screen.getByLabelText("显式消息引用").textContent!),
  ).toEqual([explicit]);
  expect(
    JSON.parse(screen.getByLabelText("窗口讨论对象").textContent!),
  ).toBeNull();
  expect(JSON.parse(screen.getByLabelText("历程当前选择").textContent!)).toEqual({
    activity_id: "saved-activity",
    source: { kind: "message", id: "12" },
  });
});

it.each(["原方法", "原运行", "原代码图", "原报告"])(
  "opens %s from the graph and returns with the same selected relationship",
  async (title) => {
    localStorage.setItem("grammosaic:following:r", "paused");
    state.navigationFixture = pathFixture();
    state.runs = [savedFigure("code-b", "2026-10-24T06:00:00Z")];
    state.runs.push(savedFigure("run-a", "2026-10-23T05:00:00Z"));
    render(
      <View
        analyses={[firstAnalysis, codeAnalysis]}
        initialContext={{ center: "overview" }}
      />,
    );
    openHistory();
    await screen.findByRole("button", { name: "选择采用原方法" });
    fireEvent.click(screen.getByRole("button", { name: "选择采用原方法" }));
    fireEvent.click(screen.getByRole("button", { name: `打开${title}` }));
    if (title === "原方法") {
      const panel = await screen.findByRole("tabpanel", { name: "保存分析" });
      expect(
        within(panel).getByRole("button", { name: "查看方法" }),
      ).toBeTruthy();
      expect(screen.getByLabelText("编辑目标").textContent).toBe("a");
    } else if (title === "原运行") {
      const panel = await screen.findByRole("tabpanel", { name: "保存分析" });
      expect(within(panel).getByLabelText("原代码引用").textContent).toBe(
        "run-a",
      );
    } else if (title === "原代码图") {
      const panel = await screen.findByRole("tabpanel", {
        name: "开放代码分析",
      });
      expect(within(panel).getByLabelText("原代码引用").textContent).toBe(
        "code-b",
      );
      expect(state.resultRequests.get("b")).toMatchObject({
        kind: "code",
        run_id: "code-b",
        artifact_name: "main.view.json",
      });
    } else {
      const report = await screen.findByRole("tabpanel", { name: "研究报告" });
      expect(
        (await within(report).findByLabelText("原报告引用")).textContent,
      ).toBe("path-report-id");
      fireEvent.click(screen.getByRole("button", { name: "返回研究记录" }));
    }
    selectWorkPage("研究记录");
    expect(
      JSON.parse(screen.getByLabelText("历程当前选择").textContent!),
    ).toEqual({
      activity_id: "saved-activity",
      source: { kind: "message", id: "12" },
    });
    expect(state.stop).not.toHaveBeenCalled();
    expect(state.report).not.toHaveBeenCalled();
    expect(state.savePlan).not.toHaveBeenCalled();
  },
);

it("reads a judgment, a linked activity and original messages from the overview without losing the place on delivery", async () => {
  state.catalog.mockResolvedValue({
    activities: [
      { id: "act", title: "核对抽样" } as Awaited<
        ReturnType<typeof workspaceApi.activityWork>
      >["activities"][number],
    ],
    runs: [],
    items: [],
    inquiry: {
      title: "语序与介词",
      interest: { text: "原始问题" },
      items: [],
      measurements: [],
      analyses: [],
    },
    research_path: {
      research_id: "r",
      question: "语序与介词",
      findings: [
        {
          id: "judgment",
          title: "分组差异",
          summary: "观察值",
          question: "语序与介词",
          qualification: "只限该样本",
          activity_ids: ["act"],
          limitations: [],
          evidence: [],
        },
      ],
      pending_judgments: { saved: "仍需确认" },
    },
  });
  const working = {
    id: "late",
    research_id: "r",
    generation: 1,
    status: "running",
    references: [],
    products: [],
    created_at: "2026-10-24T06:00:00Z",
    updated_at: "2026-10-24T06:00:00Z",
  } as unknown as Task;
  state.tasks = [working];
  state.navigationFixture = pathFixture();
  const view = render(<View initialContext={{ center: "overview" }} />);
  fireEvent.click(await screen.findByRole("button", { name: "成果目录" }));
  fireEvent.click(screen.getByRole("button", { name: /其他判断/ }));
  const findings = within(screen.getByRole("region", { name: "当前研究判断" }));
  expect(findings.getByText("只限该样本")).toBeTruthy();
  expect(
    within(screen.getByRole("region", { name: "待复核判断" })).getByText(
      "仍需确认",
    ),
  ).toBeTruthy();
  const selection = () =>
    JSON.parse(screen.getByLabelText("历程当前选择").textContent!);
  fireEvent.click(findings.getByText("分组差异"));
  expect(selection()).toEqual({ source: { kind: "record", id: "judgment" } });
  closeHistory();
  fireEvent.click(findings.getByText("核对抽样"));
  expect(selection()).toEqual({ activity_id: "act" });
  expect(screen.getByRole("dialog", { name: "研究活动" })).toBeTruthy();
  closeHistory();
  expect(screen.queryByText("查看研究记录")).toBeNull();
  openHistory();
  expect(selection()).toEqual({});
  fireEvent.click(
    await screen.findByRole("button", { name: "选择采用原方法" }),
  );
  state.tasks = [
    { ...working, status: "succeeded", primary_activity_id: "later" },
  ];
  view.rerender(<View />);
  expect(selection().source).toEqual({ kind: "message", id: "12" });
  closeHistory();
  expect(screen.getByRole("button", { name: "查看新回复" })).toBeTruthy();
  openHistory();
  expect(selection().source).toEqual({ kind: "message", id: "12" });
});

it("lets someone read an existing analysis list before any judgment, even as the next turn finishes", async () => {
  state.catalog.mockResolvedValue({
    activities: [],
    runs: [],
    items: [
      {
        title: "语序分组检查",
        activity_ids: [],
        target: { kind: "analysis", id: "a" },
      },
    ],
  });
  const task = {
    id: "ongoing",
    research_id: "r",
    generation: 1,
    status: "running",
    references: [],
    products: [],
    created_at: "2026-10-24T06:00:00Z",
    updated_at: "2026-10-24T06:00:00Z",
  } as unknown as Task;
  state.tasks = [task];
  const view = render(<View initialContext={{ center: "overview" }} />);
  const entry = await screen.findByRole("button", { name: "语序分组检查" });
  fireEvent.wheel(entry);
  state.tasks = [{ ...task, status: "succeeded" }];
  view.rerender(<View />);
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  expect(screen.getByRole("button", { name: "查看新回复" })).toBeTruthy();
  fireEvent.click(entry);
  expect(
    await screen.findByRole("tabpanel", { name: "保存分析" }),
  ).toBeTruthy();
});

it("opens and reopens records from one catalog read", async () => {
  state.navigationFixture = pathFixture();
  render(<View initialContext={{ center: "overview" }} />);
  openHistory();
  await screen.findByRole("button", { name: "选择原方法" });
  closeHistory();
  openHistory();
  await screen.findByRole("button", { name: "选择原方法" });
  expect(state.catalog).toHaveBeenCalledTimes(1);
});

it("retries a failed research overview read without starting work", async () => {
  state.navigationFixture = pathFixture();
  state.catalog
    .mockRejectedValueOnce(new Error("读取连接暂不可用"))
    .mockResolvedValue({ activities: [], items: [], runs: [] });
  render(<View initialContext={{ center: "overview" }} />);
  openHistory();
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    expect.stringContaining("读取连接暂不可用"),
  );
  fireEvent.click(screen.getByRole("button", { name: "重新读取" }));
  await screen.findByRole("button", { name: "选择原方法" });
  expect(state.catalog).toHaveBeenCalledTimes(2);
  expect(screen.queryByRole("alert")).toBeNull();
  expect(state.stop).not.toHaveBeenCalled();
  expect(state.report).not.toHaveBeenCalled();
  expect(state.savePlan).not.toHaveBeenCalled();
});
it("refreshes the visible path when a record changes research updated_at without a scientific version change", async () => {
  state.navigationFixture = pathFixture();
  const view = render(
    <View initialContext={{ center: "overview" }} updatedAt="first" />,
  );
  openHistory();
  await screen.findByRole("button", { name: "选择原方法" });
  const count = state.catalog.mock.calls.length;
  view.rerender(
    <View initialContext={{ center: "overview" }} updatedAt="corrected" />,
  );
  await waitFor(() => expect(state.catalog).toHaveBeenCalledTimes(count + 1));
  expect(screen.getByRole("button", { name: "选择原方法" })).toBeTruthy();
});

function View({
  studyOverrides = {},
  delegations = [],
  literature = [],
  updatedAt,
  viewVersion = 1,
  initialContext,
  processingDrafts,
  emptyBag = false,
  materials = emptyBag ? [] : [observedMaterial],
  analyses = [
    {
      id: "a",
      title: "保存分析",
      question: "原问题",
      common_sample_refs: [],
      code_run_ids: [],
      visualization_ids: [],
    },
  ],
}: {
  studyOverrides?: Partial<Study>;
  delegations?: Research["delegations"];
  literature?: Research["literature"];
  updatedAt?: string;
  viewVersion?: number;
  analyses?: ResearchAnalysis[];
  initialContext?: Partial<ViewState>;
  processingDrafts?: Research["processing_drafts"];
  emptyBag?: boolean;
  materials?: Material[];
} = {}) {
  const [context, setContext] = useState<ViewState>({
    center: "overview",
    inspector: "assistant",
    open_analysis_ids: ["a"],
    analysis_section: "method",
    ...initialContext,
  });
  const server = {
    id: "r",
    version: 1,
    view_version: viewVersion,
    updated_at: updatedAt,
    question: "研究问题",
    delegations,
    literature,
    analyses,
    bag: emptyBag ? [] : materials.map((item) => item.id),
    materials,
    products: [
      {
        measurement: { id: "dplace:derived", sha256: "product-sha" },
        name: "对数社会人数",
        input_variable_ids: ["dplace:EA1"],
        input_materials: [material({ id: "dplace:EA1", sha256: "original" })],
        method: { kind: "numeric", function: "ln" },
        fixed_parameters: {},
        counts: { usable: 2 },
        estimation_scope: null,
      },
    ],
    exclusions: [],
    exploration: null,
    view: context,
  } as unknown as Research;
  const study = {
    processing: useProcessingEdits({...server, processing_drafts: processingDrafts}, () => {}),
    server,
    draft: { question: "研究问题", notes: "", title: "研究" },
    context,
    updateContext: (patch: Partial<ViewState>) =>
      setContext((old) => ({ ...old, ...patch })),
    status: "已保存",
    flush: vi.fn(),
    snapshot: () => server,
    refresh: vi.fn(async () => {}),
    ...studyOverrides,
  } as unknown as Study;
  return (
    <>
      <output aria-label="编辑目标">{context.active_analysis_id}</output>
      <output aria-label="保存的结果选区">{JSON.stringify(context.code_reading)}</output>
      <output aria-label="保存的阅读位置">
        {JSON.stringify(context.continuity)}
      </output>
      <Workspace
        study={study}
        data={{
          manifest: {
            schema: "source-variable-catalog-v1",
            evidence_fingerprint: "",
            lexical_sha256: "",
            files: {},
            cards: [
              {
                ...measurement,
                database: "Grambank",
                name: "变量一",
                description: "",
                path: "",
              },
            ],
          },
        }}
        choose={vi.fn()}
        logout={vi.fn()}
        username="研究者"
      />
    </>
  );
}
function openAllMaterials() {
  fireEvent.click(screen.getByRole("button", { name: "查找与导入" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "全部材料" }));
}
function openShelfExploration() {
  openAllMaterials();
  const clear = screen.queryByRole("button", { name: "清除选择" });
  if (clear) fireEvent.click(clear);
  const checkbox = screen.getByRole<HTMLInputElement>("checkbox", {
    name: "选择 变量一",
  });
  if (!checkbox.checked) fireEvent.click(checkbox);
  fireEvent.click(screen.getByRole("button", { name: "探索所选：变量一" }));
}

it("opens exact scoped materials from the shelf, restores reading, and ignores a late update after closing", () => {
  const second: Material = {
    ...observedMaterial,
    id: "scoped-second",
    name: "另一范围",
    scope: {
      kind: "language",
      family_roots: ["fami1234"],
      excluded_family_roots: [],
    },
  };
  render(<View analyses={[]} materials={[observedMaterial, second]} />);
  openShelfExploration();
  const discussion = () =>
    JSON.parse(screen.getByLabelText("窗口讨论对象").textContent!);
  expect(discussion()).toEqual(materialExploration([observedMaterial.id]));
  fireEvent.click(screen.getByRole("button", { name: "查看缺失" }));
  expect(discussion()).toMatchObject({
    object_keys: ["language:abcd1234"],
    reading: { view: "missing" },
  });
  selectWorkPage("研究记录");
  expect(discussion()).toBeNull();
  closeHistory();
  expect(discussion()).toMatchObject({
    kind: "exploration",
    object_keys: ["language:abcd1234"],
  });

  openAllMaterials();
  const shelf = within(screen.getByRole("region", { name: "全部材料" }));
  expect(shelf.getByRole("checkbox", { name: "选择 变量一" })).toHaveProperty(
    "checked",
    true,
  );
  fireEvent.click(shelf.getByRole("checkbox", { name: "选择 另一范围" }));
  fireEvent.click(shelf.getByRole("button", { name: "探索所选" }));
  expect(discussion()).toEqual(
    materialExploration([observedMaterial.id, second.id]),
  );
  fireEvent.click(screen.getByRole("button", { name: "模拟延迟读图" }));
  fireEvent.click(screen.getByRole("button", { name: "关闭工作页 探索 变量一、另一范围" }));
  act(() => state.lateExplorationRead!());
  expect(screen.queryByRole("tab", { name: "探索 变量一、另一范围" })).toBeNull();
  expect(discussion()).toMatchObject({ kind: "exploration" });
  openShelfExploration();
  expect(screen.getAllByRole("tab", { name: "探索 变量一" })).toHaveLength(1);
  expect(discussion()).toMatchObject({
    query: { variables: [observedMaterial.id], input_materials: [observedMaterial] },
    object_keys: ["language:abcd1234"],
    common_sample_ref: "sample:read",
    reading: { view: "missing" },
  });
  expect(state.savePlan).not.toHaveBeenCalled();
});

function dropOnExploration(reference: ResearchObjectReference, table?: string) {
  const values = new Map<string, string>();
  const dataTransfer = {
    setData: (type: string, data: string) => values.set(type, data),
    getData: (type: string) => values.get(type) ?? "",
    get types() { return [...values.keys()]; },
  } as unknown as DataTransfer;
  writeResearchElementDrag(dataTransfer, "r", reference);
  if (table) dataTransfer.setData(tables.pairingMime, table);
  fireEvent.drop(within(screen.getByRole("tabpanel")).getByLabelText("当前观察材料"), {dataTransfer});
}

it("resumes a joint reading when joining the same inputs, without replacing the source page", () => {
  const second = material({id:"grambank:GB002",sha256:"second"}, "变量二");
  const both = [observedMaterial, second];
  const joint = materialExploration(both.map(m => m.id));
  const reference = {
    ...joint, query: {...joint.query, input_materials:both},
    reading: {view:"table" as const}, object_keys:["language:x"], common_sample_ref:"pair",
  };
  render(<View materials={both} initialContext={{
    ...existingExploration, center:"exploration", explorations:[
      ...existingExploration.explorations,
      {id:"both", title:"联合", reference, selection_snapshot:true},
    ],
  }} />);
  dropOnExploration({kind:"material", material_id:second.id});
  const reading = () => JSON.parse(screen.getByLabelText("窗口讨论对象").textContent!);
  expect(reading()).toEqual(reference);
  expect(screen.getAllByRole("tab", {name:/^探索 /})).toHaveLength(2);
  selectWorkPage("探索 变量一");
  expect(reading()).toEqual(materialExploration([observedMaterial.id]));
});

it("ignores a late pairing read after the reader chooses another page", async () => {
  let resolve!: (tables: tables.TableDirectory) => void;
  const response = new Promise<tables.TableDirectory>(done => { resolve = done; });
  const request = vi.spyOn(tables, "loadTables").mockReturnValue(response);
  try {
    render(<View initialContext={{ ...existingExploration, center:"exploration" }} />);
    dropOnExploration({kind:"common_sample",sample_ref:"pairs"}, "pairs");
    expect(request).toHaveBeenCalledTimes(1);
    selectWorkPage("保存分析");
    await act(async () => { resolve({samples:[]} as tables.TableDirectory); await response; });
    expect(screen.queryByText(/没有找到原配对表/)).toBeNull();
    expect(screen.getByRole("tabpanel", {name:"保存分析"})).toBeTruthy();
  } finally {
    request.mockRestore();
  }
});

it("keeps the saved analysis and exploration in separate work pages", () => {
  render(<View />);
  openShelfExploration();
  fireEvent.change(screen.getByLabelText("探索范围"), {
    target: { value: "语系一" },
  });
  selectWorkPage("保存分析");
  fireEvent.click(screen.getByRole("button", { name: "查看方法" }));
  expect(
    screen.getByRole("button", { name: "查看方法", pressed: true }),
  ).toBeTruthy();
  selectWorkPage("探索 变量一");
  expect(screen.getByLabelText("探索范围")).toHaveProperty("value", "语系一");
  selectWorkPage("保存分析");
  expect(
    screen.getByRole("button", { name: "查看方法", pressed: true }),
  ).toBeTruthy();
  expect(screen.queryByRole("button", { name: "准备并查看样本" })).toBeNull();
});
it("keeps the bag reachable and adds explicit variable references to the message", () => {
  render(<View />);
  openAllMaterials();
  fireEvent.click(screen.getByRole("button", { name: "收起助手" }));
  const values = new Map<string, string>();
  const dataTransfer = {
    setData: (type: string, data: string) => values.set(type, data),
    getData: (type: string) => values.get(type) ?? "",
    get types() {
      return [...values.keys()];
    },
  };
  fireEvent.dragStart(document.querySelector(".variable-bag .bag-item")!, {
    dataTransfer,
  });
  expect(screen.queryByRole("complementary", { name: "研究助手" })).toBeNull();
  fireEvent.dragEnter(screen.getByRole("button", { name: "打开助手" }), {
    dataTransfer,
  });
  expect(screen.getByRole("complementary", { name: "研究助手" })).toBeTruthy();
  expect(screen.getByText("消息引用 0")).toBeTruthy();
  fireEvent.drop(screen.getByLabelText("助手输入"), { dataTransfer });
  expect(screen.getByText("消息引用 1")).toBeTruthy();
  fireEvent.click(
    within(screen.getByRole("region", { name: "全部材料" })).getByRole(
      "button",
      { name: "返回原工作页" },
    ),
  );
  expect(screen.getByRole("button", { name: "查找与导入" })).toBeTruthy();
  expect(state.stop).not.toHaveBeenCalled();
});
it("opens the closed assistant for a clicked or launcher-dropped reference", () => {
  render(<View initialContext={{ inspector_collapsed: true }} />);
  const reference = {
    kind: "code",
    run_id: "run",
    artifact_name: "source.csv",
  } as const;
  act(() => requestResearchAttachment("r", reference));
  expect(screen.getByRole("complementary", { name: "研究助手" })).toBeTruthy();
  const request = screen.getByLabelText("待加入的引用");
  expect(JSON.parse(request.textContent!)).toEqual({
    researchId: "r",
    references: [reference],
  });
  fireEvent.click(screen.getByRole("button", { name: "收起助手" }));
  const values = new Map<string, string>();
  const dataTransfer = {
    setData: (type: string, data: string) => values.set(type, data),
    getData: (type: string) => values.get(type) ?? "",
    get types() {
      return [...values.keys()];
    },
  } as unknown as DataTransfer;
  const selected = { ...reference, row_indices: [1] };
  writeResearchElementDrag(dataTransfer, "r", selected);
  fireEvent.drop(screen.getByRole("button", { name: "打开助手" }), {
    dataTransfer,
  });
  expect(screen.getByRole("complementary", { name: "研究助手" })).toBeTruthy();
  expect(JSON.parse(request.textContent!)).toEqual({
    researchId: "r",
    references: [selected],
  });
});
it("returns from the rail's research graph to the same analysis section and draft", () => {
  render(<View />);
  selectWorkPage("保存分析");
  fireEvent.click(screen.getByRole("button", { name: "查看方法" }));
  fireEvent.change(screen.getByLabelText("助手草稿"), {
    target: { value: "这个比较包括哪些语言？" },
  });
  fireEvent.click(screen.getByRole("button", { name: "研究图" }));
  fireEvent.click(screen.getByRole("button", { name: "返回分析方法" }));
  expect(screen.getByRole("button", { name: "查看方法", pressed: true })).toBeTruthy();
  expect(screen.getByLabelText("助手草稿")).toHaveProperty("value", "这个比较包括哪些语言？");
  fireEvent.click(screen.getByRole("button", { name: "专注画布" }));
  expect(screen.getByRole("tabpanel", { name: "保存分析" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "退出专注" }));
  expect(screen.getByRole("tab", { name: "保存分析", selected: true })).toBeTruthy();
});
it("keeps the source during delivery but reveals the requested report on an explicit click", async () => {
  const task = {
    id:"writing", research_id:"r", generation:1, status:"running", products:[], references:[],
    created_at:"2026-10-25T06:00:00Z", updated_at:"2026-10-25T06:00:00Z",
  } as unknown as Task;
  state.tasks = [task];
  const desk = () => <View initialContext={{
    center: "source", reader_return: "analysis", active_analysis_id: "a",
    reader: { document_id: "text", release: "edition", identity: "paragraph",
      offset: 0, scroll: 0, page: 1, mode: "text", zoom: 1 },
  }} />;
  const view = render(desk());
  await screen.findByText("当前阅读的原文");
  state.tasks = [{ ...task, status:"succeeded", products:[
    {label:"本次报告", target:{kind:"report", id:"edition"}},
  ] }];
  view.rerender(desk());
  const reminder = await screen.findByRole("button", { name:"查看新结果" });
  expect(screen.getByText("当前阅读的原文")).toBeTruthy();
  fireEvent.click(reminder);
  const report = await screen.findByRole("tabpanel", {name:"研究报告"});
  expect((await within(report).findByLabelText("原报告引用")).textContent).toBe("edition");
  expect(screen.queryByText("当前阅读的原文")).toBeNull();
  selectWorkPage("保存分析");
  expect(screen.getByRole("tabpanel", {name:"保存分析"})).toBeTruthy();
});
it("opens the primary edition from the directory and records each successful change of report exactly once", async () => {
  state.realReports = true;
  const editions = ["first", "second"].map((id, i) => ({
    id, research_id: "r", title: "语序", html: "<p>" + id + "</p>",
    created_at: "2026-10-25T07:00:00Z", publication: "published",
    edition: { work_id: "word-order", number: i + 1, editor: "assistant" },
  } as ProgressReport));
  const list = vi.spyOn(reportApi, "list").mockResolvedValue([editions[1], editions[0]]);
  const read = vi.spyOn(reportApi, "read").mockImplementation(async (_, id) => editions.find(r => r.id === id)!);
  const see = async (id: string) => {
    await waitFor(() => expect(screen.getByTitle("研究报告预览").getAttribute("srcdoc")).toBe("<p>" + id + "</p>"));
  };
  const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
  try {
    render(<View />);
    click("打开研究报告");
    await see("second");
    let finish!: (value: ProgressReport) => void;
    read.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    click("旧答复引用的初稿");
    await see("second");
    expect(screen.getByRole("button", { name: "返回研究图" })).toBeTruthy();
    await act(async () => finish(editions[0]));
    await see("first");
    click("返回《语序》第 2 版");
    await see("second");
    click("前进到《语序》第 1 版");
    await see("first");
    click("打开研究报告");
    await see("second");
    read.mockRejectedValueOnce(Error("unavailable"));
    click("旧答复引用的初稿");
    await screen.findByText("unavailable");
    await see("second");
    click("返回《语序》第 1 版");
    await see("first");
    selectWorkPage("保存分析");
    click("关闭工作页 保存分析");
    await see("first");
    expect(screen.getByRole("button", { name: "返回《语序》第 2 版" })).toBeTruthy();
    click("打开研究报告");
    await see("second");
  } finally {
    read.mockRestore();
    list.mockRestore();
  }
});
it("opens the report in the workspace and preserves the same editor, assistant and report across tabs", async () => {
  render(<View />);
  selectWorkPage("保存分析");
  fireEvent.click(screen.getByRole("button", { name: "查看方法" }));
  fireEvent.change(screen.getByLabelText("助手草稿"), {
    target: { value: "请解释这个区别" },
  });
  const assistantDraft = screen.getByLabelText("助手草稿");
  const opener = screen.getByRole("button", { name: "打开研究报告" });
  opener.focus();
  fireEvent.click(opener);
  const report = screen.getByRole("tabpanel", { name: "研究报告" });
  expect(opener.getAttribute("aria-current")).toBe("page");
  expect(screen.queryByRole("dialog", { name: "研究报告" })).toBeNull();
  expect(report.closest(".central-stage")).toBeTruthy();
  expect(screen.getByLabelText("助手草稿")).toBe(assistantDraft);
  expect(screen.getByRole("button", { name: "打开研究报告", current:"page" })).toBeTruthy();
  fireEvent.click(await within(report).findByRole("button", { name: "生成报告" }));
  selectWorkPage("保存分析");
  expect(screen.getByRole("button", { name: "查看方法", pressed: true })).toBeTruthy();
  selectWorkPage("研究报告");
  expect(screen.getByRole("tabpanel", { name: "研究报告" })).toBe(report);
  expect(within(report).getByRole("button", { name: "报告已生成" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "返回分析方法" }));
  expect(screen.queryByRole("tabpanel", { name: "研究报告" })).toBeNull();
  expect(
    screen.getByRole("button", { name: "查看方法", pressed: true }),
  ).toBeTruthy();
  expect(screen.getByLabelText("助手草稿")).toHaveProperty(
    "value",
    "请解释这个区别",
  );
  expect(screen.queryByRole("button", { name: "关闭工作页 研究报告" })).toBeNull();
  fireEvent.click(opener);
  expect(screen.getByRole("button", { name: "报告已生成" })).toBeTruthy();
});

it.each(["研究图", "保存分析"])("closes only temporary readers and keeps report and %s reachable", async (destination) => {
  render(<View />);
  const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
  if (destination === "保存分析") {
    selectWorkPage(destination);
    click("查看方法");
  }
  click("查找与导入");
  fireEvent.click(screen.getByRole("menuitem", { name: "查找变量" }));
  expect(screen.getByRole("tab", { name: "查找变量", selected: true })).toBeTruthy();
  selectWorkPage("研究报告");
  const report = await screen.findByRole("tabpanel", { name: "研究报告" });
  click("关闭工作页 查找变量");
  expect(screen.getByRole("tabpanel", { name: "研究报告" })).toBe(report);
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "打开研究报告" }));
  expect(screen.queryByRole("button", { name: "关闭工作页 研究报告" })).toBeNull();
  expect(screen.queryByRole("tab", { name: "查找变量" })).toBeNull();
  click("撤销关闭");
  expect(screen.getByRole("tab", { name: "查找变量", selected: true })).toBeTruthy();
  click("关闭工作页 查找变量");
  expect(screen.getByRole("tabpanel", { name: "研究报告" })).toBe(report);
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "打开研究报告" }));
  if (destination === "保存分析") {
    selectWorkPage(destination);
    expect(screen.getByRole("button", { name: "查看方法", pressed: true })).toBeTruthy();
  } else {
    click("研究图");
    expect(screen.getByRole("button", { name: destination, current: "page" })).toBeTruthy();
  }
  expect(document.querySelector("#workspace-panel-candidates:not([hidden])")).toBeNull();
});

it("marks the variable as added without redirecting a researcher who left the lookup", async () => {
  let finish!: (saved: Research) => void;
  const add = vi.spyOn(workspaceApi, "add").mockReturnValueOnce(
    new Promise(resolve => { finish = resolve; }),
  );
  try {
    render(<View emptyBag literature={[{
      work_id: "work", origin: "library", release: "r", document_id: null,
      title: "Kinship", authors: [], year: 2025, doi: null, file_sha256: null, readable: false,
    }]} />);
    const menu = (name: string) => {
      fireEvent.click(screen.getByRole("button", { name: "查找与导入" }));
      fireEvent.click(screen.getByRole("menuitem", { name }));
    };
    menu("查找变量");
    fireEvent.click(screen.getByRole("button", { name: "按名称或编号" }));
    const lookup = within(screen.getByRole("region", { name: "按名称或编号查找" }));
    fireEvent.change(lookup.getByLabelText("变量名或编号"), { target: { value: "GB001" } });
    fireEvent.click(lookup.getByRole("checkbox", { name: /选择 变量一/ }));
    fireEvent.click(lookup.getByRole("button", { name: "加入研究（1）" }));
    await waitFor(() => expect(add).toHaveBeenCalledTimes(1));
    menu("已收藏文献");
    const search = screen.getByLabelText("查找本研究文献");
    fireEvent.change(search, { target: { value: "kinship" } });
    await act(async () => finish({ materials: [observedMaterial], bag: [observedMaterial.id] } as Research));
    expect(screen.getByRole("tab", { name: /文献/, selected: true })).toBeTruthy();
    expect(search).toHaveProperty("value", "kinship");
    fireEvent.click(screen.getByRole("button", { name: "返回原工作页" }));
    expect(lookup.getByLabelText("变量名或编号")).toHaveProperty("value", "GB001");
    expect(lookup.getByText("已加入研究")).toBeTruthy();
  } finally {
    add.mockRestore();
  }
});

it("opens candidates from the shelf on request, retains selection and returns to the original work", () => {
  const original = (
    <View
      emptyBag
      materials={[observedMaterial]}
      initialContext={{
        center: "exploration",
        ...existingExploration,
      }}
    />
  );
  const view = render(original);
  fireEvent.change(screen.getByLabelText("探索范围"), {
    target: { value: "正在查看的语系" },
  });
  state.tasks = [
    {
      id: "candidate-task",
      origin: "initial_question",
      status: "succeeded",
      references: [],
      input: { question: "研究问题" },
      result: {
        candidate_groups: [
          {
            branch: {
              id: "concept",
              concept: "原研究概念",
              queries: [],
              rationale: "",
            },
            status: "available",
            gaps: [],
            candidates: [
              {
                measurement,
                name: "变量一",
                database: "Grambank",
                unit: "language",
                definition: "原始定义",
                source_summary: "原始定义",
                read_status: "read",
              },
              {
                measurement: { id: "grambank:GB002", sha256: "second" },
                name: "变量二",
                database: "Grambank",
                unit: "language",
                definition: "另一项定义",
                source_summary: "另一项定义",
                read_status: "read",
              },
            ],
          },
        ],
      },
    },
  ] as unknown as Task[];
  view.rerender(<View emptyBag materials={[observedMaterial]} />);
  expect(screen.queryByRole("dialog", { name: "查找变量" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "从探索取用材料" }));
  expect(screen.getByRole("region", { name: "全部材料" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "查找变量" }));
  const dialog = screen.getByRole("tabpanel", { name: "查找变量" });
  fireEvent.click(within(dialog).getByRole("button", { name: "预览 变量一" }));
  expect(screen.getByLabelText("助手草稿")).toBeTruthy();
  expect(
    JSON.parse(screen.getByLabelText("窗口讨论对象").textContent!),
  ).toMatchObject({ kind: "variable", measurement });
  const saved = within(dialog).getByRole("checkbox", { name: "选择 变量一" });
  expect(saved).toHaveProperty("disabled", true);
  expect(saved).toHaveProperty("checked", false);
  const pending = within(dialog).getByRole("checkbox", { name: "选择 变量二" });
  expect(pending).toHaveProperty("disabled", false);
  fireEvent.click(pending);
  selectWorkPage("探索 变量一");
  expect(screen.getByRole("tabpanel", { name: "探索 变量一" })).toBeTruthy();
  expect(screen.getByLabelText("探索范围")).toHaveProperty(
    "value",
    "正在查看的语系",
  );
  selectWorkPage("查找变量");
  expect(screen.getByRole("checkbox", { name: "选择 变量二" })).toHaveProperty(
    "checked",
    true,
  );
  expect(within(dialog).queryByRole("searchbox")).toBeNull();
});
it("marks adopted bag objects without changing the edit target", () => {
  render(<View />);
  openAllMaterials();
  selectWorkPage("保存分析");
  fireEvent.click(screen.getByRole("button", { name: "查看方法" }));
  fireEvent.click(screen.getByRole("button", { name: "研究目标、指导与建议" }));
  fireEvent.click(screen.getByText("采用变量建议"));
  const item = document.querySelector(".variable-bag li")!;
  expect(item.getAttribute("data-selected")).toBe("true");
  expect(screen.getByLabelText("编辑目标").textContent).toBe("a");
  expect(screen.queryByText("清除标记")).toBeNull();
});
it("keeps the visible question separate from the directory and records", async () => {
  state.catalog.mockResolvedValue({
    activities: [],
    runs: [],
    items: [],
    inquiry: {
      interest: { text: "新的问题" },
      analyses: [{ id: "a", title: "第一组分析", tables: [] }],
      measurements: [],
      items: [
        {
          id: "q",
          version: 1,
          updated_at: "2026-12-14",
          origin: { actor: "user" },
          content: {
            kind: "question",
            text: "语系分布如何？",
            uses: [{ analysis_id: "a", purpose: "对照" }],
          },
        },
      ],
    },
  });
  render(<View />);
  const questions = await screen.findByRole("navigation",{name:"研究问题"});
  fireEvent.click(within(questions).getByRole("button",{name:"语系分布如何？"}));
  const target = () => screen.getByLabelText("提问所属问题").textContent;
  expect(target()).toBe("q");
  openHistory();
  expect(target()).toBe("");
  closeHistory();
  expect(target()).toBe("q");
  fireEvent.click(screen.getByRole("button", { name: "成果目录" }));
  expect(target()).toBe("");
  fireEvent.click(within(screen.getByRole("region",{name:"研究概况"})).getByRole("button", { name: "返回研究图" }));
  expect(target()).toBe("q");
});

async function openDrafts() {
  fireEvent.click(screen.getByRole("button", { name: "研究图" }));
  const entry = await screen.findByRole("button", {
    name: /^(成果目录|加工草稿)/,
  });
  fireEvent.click(entry);
  if (entry.textContent?.includes("成果目录"))
    fireEvent.click(screen.getByRole("button", { name: /^加工草稿/ }));
}

it("does not treat an empty saved analysis as a readable outcome when following", () => {
  state.tasks = [
    {
      id: "design-discussion",
      research_id: "r",
      kind: "assistant",
      status: "running",
      generation: 1,
      created_at: "2026-11-18T01:00:00Z",
      updated_at: "2026-11-18T01:00:00Z",
      question: "请提出分析方案",
    } as Task,
  ];
  const view = render(<View />);
  const next = {
    ...firstAnalysis,
    id: "new-analysis",
    title: "助手提出的分析",
    code_run_ids: [],
  };
  view.rerender(<View analyses={[firstAnalysis, next]} />);
  expect(screen.queryByRole("tabpanel", { name: next.title })).toBeNull();
  expect(state.resultRequests.get(next.id)).toBeUndefined();
  expect(state.stop).not.toHaveBeenCalled();
});

it("keeps distinct subject titles after an earlier page with the same name closes", () => {
  render(
    <View
      initialContext={{
        ...existingExploration,
        center: "exploration",
        explorations: [
          ...existingExploration.explorations,
          {
            id: "second",
            title: "探索 变量一",
            reference: materialExploration([observedMaterial.id]),
          },
        ],
      }}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "关闭工作页 探索 变量一" }));
  expect(screen.getByRole("tabpanel", { name: "探索 变量一（2）" })).toBeTruthy();
  expect(screen.queryByRole("tab", { name: "探索 变量一" })).toBeNull();
});

it("shows one recovery action for a lost discard receipt and removes the page on confirmed retry", async () => {
  const page = {
    id: "pending", title: "语序范围", revision: 5, mode:"scope" as const,
    material_ids:[observedMaterial.id], draft:{editor:"保留编码"},
  };
  render(<View materials={[observedMaterial]} processingDrafts={[page]}
    initialContext={{center:"processing",active_processing_id:page.id,open_processing_ids:[page.id]}}/>);
  await openDrafts();
  const sent: string[] = [];
  const fetch = vi.spyOn(globalThis,"fetch").mockImplementation(async (path,init) => {
    if (!String(path).endsWith("/processing-drafts")) return Response.json([]);
    sent.push(String(init?.body));
    if (sent.length===1) throw new TypeError("lost response");
    return Response.json({research_id:"r",discarded:true,page:{...page,revision:6}});
  });
  try {
    fireEvent.click(screen.getByRole("button",{name:"放弃草稿 语序范围"}));
    fireEvent.click(screen.getByRole("button",{name:"放弃草稿"}));
    const retry=await screen.findByRole("button",{name:"重试"});
    expect(screen.getAllByText(/网络连接中断/)).toHaveLength(1);
    expect(screen.getByRole("button",{name:"放弃草稿 语序范围"})).toHaveProperty("disabled",true);
    fireEvent.click(retry);
    await waitFor(()=>expect(screen.queryByRole("tab",{name:"语序范围"})).toBeNull());
    expect(sent).toHaveLength(2);
    expect(sent[0]).toEqual(sent[1]);
    expect(screen.queryByRole("button",{name:"返回语序范围"})).toBeNull();
    expect(screen.queryByText(/网络连接中断/)).toBeNull();
  } finally {
    fetch.mockRestore();
  }
});

it("opens distinct processing pages for exact observed inputs and restores a closed draft", async () => {
  const second = material({ id: "grambank:GB002", sha256: "second" }, "变量二");
  const ids = [second.id, observedMaterial.id];
  render(
    <View
      materials={[observedMaterial, second]}
      initialContext={{
        center: "exploration",
        active_exploration_id: "joint",
        explorations: [
          ...existingExploration.explorations,
          {
            id: "joint",
            title: "探索所选",
            reference: materialExploration(ids),
          },
        ],
      }}
    />,
  );
  const panel = (title: string) =>
    screen.getByRole("tabpanel", { name: title });
  const processingState = (title: string) =>
    JSON.parse(
      within(panel(title)).getByLabelText("加工页面状态").textContent!,
    );
  const joint = "加工 变量二、变量一";
  const jointExploration = within(panel("探索 变量二、变量一"));
  expect(jointExploration.queryByRole("button", { name: "降维" })).toBeNull();
  fireEvent.click(jointExploration.getByRole("button", { name: "加工" }));
  expect(processingState(joint)).toMatchObject({
    ids,
    mode: "transform",
    active: true,
  });
  fireEvent.click(
    within(panel(joint)).getByRole("button", { name: "填写加工草稿" }),
  );
  expect(
    JSON.parse(screen.getByLabelText("窗口讨论对象").textContent!),
  ).toMatchObject({
    kind: "processing_draft",
    draft: {
      variables: [second, observedMaterial],
      focus: { variable_ids: ids },
      transform_draft: { ...testTransform, input_variable_ids: ids },
    },
  });
  fireEvent.click(
    within(panel("加工 保存的草稿")).getByRole("button", { name: "模拟延迟加工结果" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "关闭工作页 加工 保存的草稿" }));
  act(() => state.lateProcessingOpen!());
  expect(panel("探索 变量二、变量一")).toBeTruthy();
  expect(screen.queryByRole("tab", { name: "加工 保存的草稿" })).toBeNull();

  fireEvent.click(jointExploration.getByRole("button", { name: "设置范围" }));
  expect(processingState("加工 保存的草稿")).toMatchObject({
    ids,
    mode: "scope",
  });
  expect(screen.queryByRole("button", { name: "切换加工页面" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "返回观察" }));
  selectWorkPage("探索 变量一");
  fireEvent.click(
    within(panel("探索 变量一")).getByRole("button", { name: "加工" }),
  );
  expect(processingState("加工 变量一")).toMatchObject({
    ids: [observedMaterial.id],
    draft: {},
  });

  await openDrafts();
  const directory = screen.getByRole("region", { name: "材料加工草稿" });
  fireEvent.click(within(directory).getByRole("button", { name: /^保存的草稿/ }));
  expect(processingState("加工 保存的草稿")).toMatchObject({
    ids,
    draft: { transform: testTransform },
  });
  fireEvent.click(screen.getByRole("button", { name: "返回观察" }));
  expect(panel("探索 变量二、变量一")).toBeTruthy();
});

it("restores analysis activity and supports keyboard activity navigation", () => {
  render(
    <View initialContext={{ center: "analysis", active_analysis_id: "a" }} />,
  );
  const tab = screen.getByRole("tab", { name: "保存分析" });
  expect(tab.getAttribute("aria-selected")).toBe("true");
  fireEvent.keyDown(tab, { key: "ArrowLeft" });
  expect(document.activeElement).toBe(tab);
  selectWorkPage("研究记录");
  expect(screen.getByRole("region", { name: "研究记录" })).toBeTruthy();
  expect(tab.tabIndex).toBe(0);
  closeHistory();
  expect(tab.getAttribute("aria-selected")).toBe("true");
  expect(screen.getByRole("tabpanel", { name: "保存分析" })).toBeTruthy();
});
it("keeps history in its own window and only actual analysis pages among the tabs", () => {
  render(<View />);
  expect(screen.getByRole("button", { name: "研究记录" })).toBeTruthy();
  expect(screen.queryByRole("tab", { name: "试验" })).toBeNull();
  expect(screen.queryByRole("tab", { name: "材料加工" })).toBeNull();
  expect(screen.queryByRole("tab", { name: "方案" })).toBeNull();
  expect(screen.queryByRole("tab", { name: "结果" })).toBeNull();
  expect(screen.getByRole("tab", { name: "保存分析" })).toBeTruthy();
  expect(screen.queryByRole("region", { name: "研究记录" })).toBeNull();
  const history = within(
    openHistory().getByRole("region", { name: "研究记录" }),
  );
  expect(history.queryByRole("region", { name: "成果目录" })).toBeNull();
  closeHistory();
  expect(screen.queryByRole("button", { name: "打开工作目录" })).toBeNull();
});
it("opens a saved product from a recommendation without changing the selected analysis", () => {
  const entry = "查看建议产物";
  render(<View />);
  selectWorkPage("保存分析");
  fireEvent.click(screen.getByRole("button", { name: "查看方法" }));
  fireEvent.click(screen.getByRole("button", { name: "研究目标、指导与建议" }));
  fireEvent.click(screen.getByRole("button", { name: entry }));
  expect(screen.getByRole("dialog", { name: "对数社会人数" })).toBeTruthy();
  const provenance = screen.getByRole("region", { name: "固定参数与来源" });
  expect(within(provenance).getByText("dplace:EA1")).toBeTruthy();
  expect(within(provenance).getByText("对数尺度")).toBeTruthy();
  expect(
    within(provenance).getByText("底数 e；只对有限正值取自然对数。"),
  ).toBeTruthy();
  expect(within(provenance).getByText("对数社会人数")).toBeTruthy();
  expect(screen.queryByText("保存的来源卡片版本不可用")).toBeNull();
  expect(screen.queryByText("变量原始定义")).toBeNull();
  expect(
    screen.getByRole("button", { name: "查看方法", pressed: true }),
  ).toBeTruthy();
  expect(screen.getByLabelText("编辑目标").textContent).toBe("a");
  fireEvent.click(screen.getByRole("button", { name: "关闭窗口" }));
  expect(screen.queryByRole("region", { name: "固定参数与来源" })).toBeNull();
});
it("reopens a saved analysis at its exact method and keeps reading out of a dialog", () => {
  render(
    <View
      initialContext={{
        center: "analysis",
        active_analysis_id: "a",
        analysis_section: "method",
      }}
    />,
  );
  expect(
    screen
      .getByRole("button", { name: "查看方法" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
  expect(screen.queryByRole("dialog")).toBeNull();
});
it("keeps the study controls above the work pages and docks the assistant by default", () => {
  render(<View />);
  const sidebar = screen.getByRole("complementary", { name: "工作台导航" });
  expect(
    within(screen.getByRole("banner", { name: "当前研究" })).getByRole(
      "button",
      { name: "我的研究／新研究" },
    ),
  ).toBeTruthy();
  expect(
    within(sidebar).getByRole("button", { name: "研究图" }),
  ).toBeTruthy();
  expect(screen.getByRole("tablist", { name: "研究工作区" })).toBeTruthy();
  expect(screen.getByText("Grammosaic")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "问题与笔记" })).toBeNull();
  expect(screen.queryByLabelText("研究笔记")).toBeNull();
  expect(document.querySelector(".app-header")).toBeNull();
  expect(document.querySelector(".save-state")).toBeNull();
  expect(screen.queryByText("重开原阅读")).toBeNull();
  expect(document.querySelector(".workspace-panel-launcher")).toBeNull();
  expect(
    screen
      .getByRole("complementary", { name: "研究助手" })
      .classList.contains("docked"),
  ).toBe(true);
  expect(document.querySelector("#workspace-assistant.expanded")).toBeNull();
  selectWorkPage("保存分析");
  expect(screen.getByRole("tabpanel", { name: "保存分析" })).toBeTruthy();
});

const firstAnalysis: ResearchAnalysis = {
  id: "a",
  title: "保存分析",
  question: "原问题",
  common_sample_refs: [],
  code_run_ids: ["run-a"],
  visualization_ids: [],
};

it("closes the last active analysis and reopens it through the graph directory", async () => {
  render(
    <View
      analyses={[firstAnalysis]}
      initialContext={{
        center: "analysis",
        active_analysis_id: firstAnalysis.id,
        open_analysis_ids: [firstAnalysis.id],
      }}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "关闭工作页 保存分析" }));
  expect(screen.queryByRole("tab", { name: "保存分析" })).toBeNull();
  expect(screen.queryByRole("region", { name: "研究记录" })).toBeNull();
  expect(screen.queryByRole("button", { name: "开始模型分析" })).toBeNull();
  const directory = await screen.findByRole("region", { name: "成果目录" });
  fireEvent.click(within(directory).getByRole("button", { name: /保存分析/ }));
  expect(screen.getByRole("tabpanel", { name: "保存分析" })).toBeTruthy();
});

it("only offers expansion on the floating assistant", () => {
  render(<View />);
  fireEvent.click(screen.getByRole("button", { name: "悬浮研究助手" }));
  expect(
    screen.getByRole("button", { name: /^(缩小|放大)阅读$/ }),
  ).toBeTruthy();
  expect(
    within(screen.getByRole("complementary", { name: "研究助手" })).queryByRole(
      "button",
      { name: "研究记录" },
    ),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "右侧固定研究助手" }));
  expect(
    screen.queryByRole("button", { name: /^(缩小|放大)阅读$/ }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "悬浮研究助手" }));
  expect(screen.getByRole("button", { name: "放大阅读" })).toBeTruthy();
});
it("preserves both panels, the active reader and the draft across focus mode", () => {
  render(<View />);
  selectWorkPage("保存分析");
  const original = screen.getByRole("tabpanel", { name: "保存分析" });
  const draft = screen.getByLabelText("助手草稿") as HTMLTextAreaElement;
  fireEvent.change(draft, { target: { value: "对照原始语言记录" } });
  fireEvent.click(screen.getByRole("button", { name: /^分析用表/ }));
  fireEvent.click(screen.getByRole("button", { name: "专注画布" }));
  expect(screen.queryByRole("complementary")).toBeNull();
  const exit = screen.getByRole("button", { name: "退出专注" });
  fireEvent.keyDown(exit, { key: "Escape", isComposing: true });
  expect(exit.getAttribute("aria-pressed")).toBe("true");
  fireEvent.keyDown(exit, { key: "Escape" });
  expect(screen.getByRole("button", { name: "专注画布" })).toBe(
    document.activeElement,
  );
  expect(screen.getByRole("button",{name:/^分析用表/, expanded:true})).toBeTruthy();
  expect(screen.getByRole("tabpanel", { name: "保存分析" })).toBe(original);
  expect(screen.getByLabelText("助手草稿")).toBe(draft);
  expect(draft.value).toBe("对照原始语言记录");
});
it("opens a non-modal question even with the assistant docked, without switching work pages", () => {
  render(<View />);
  selectWorkPage("保存分析");
  const page = screen.getByRole("tabpanel", { name: "保存分析" });
  expect(screen.getByRole("complementary", { name: "研究助手" })).toBeTruthy();
  act(() => askAboutSelection("r", {
    kind: "code", run_id: "code-b", artifact_name: "pairs.csv", row_indices: [2],
  }));
  const floating = screen.getByRole("dialog", { name: "原位提问" });
  expect(floating.closest("#workspace-assistant")).toBeNull();
  fireEvent.click(within(floating).getByRole("button", { name: "收起提问" }));
  expect(screen.getByRole("tabpanel", { name: "保存分析" })).toBe(page);
  expect(screen.getByRole("complementary", { name: "研究助手" })).toBeTruthy();
});
it("keeps the same draft when expanding a selection question, and dismisses it before focus mode", () => {
  render(<View />);
  selectWorkPage("保存分析");
  const draft = screen.getByLabelText("助手草稿") as HTMLTextAreaElement;
  fireEvent.change(draft, { target: { value: "只比较两条原行" } });
  fireEvent.click(screen.getByRole("button", { name: "专注画布" }));
  act(() =>
    askAboutSelection("r", {
      kind: "code",
      run_id: "code-b",
      artifact_name: "pairs.csv",
      row_indices: [0, 2],
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "展开讨论" }));
  expect(screen.getByLabelText("助手草稿")).toBe(draft);
  fireEvent.click(screen.getByRole("button", { name: "返回提问" }));
  expect(draft.value).toBe("只比较两条原行");
  fireEvent.keyDown(draft, { key: "Escape", isComposing: true });
  expect(screen.getByRole("button", { name: "展开讨论" })).toBeTruthy();
  fireEvent.keyDown(draft, { key: "Escape" });
  expect(screen.queryByRole("button", { name: "展开讨论" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "退出专注" }));
  expect(screen.getByLabelText("助手草稿")).toBe(draft);
  expect(draft.value).toBe("只比较两条原行");
});
const codeAnalysis: ResearchAnalysis = {
  id: "b",
  title: "开放代码分析",
  question: "另一问题",
  common_sample_refs: [],
  code_run_ids: ["code-b"],
  visualization_ids: [],
};
const secondAnalysis: ResearchAnalysis = {
  ...firstAnalysis,
  id: "c",
  title: "第二模型分析",
  question: "另一问题",
  code_run_ids: ["run-c"],
};

it("keeps the actual calculations distinct while switching and reopening each analysis", () => {
  state.runs = [
    { ...savedFigure("run-a", "2026-10-24T05:00:00Z"), title: "原计算" },
    { ...savedFigure("run-c", "2026-10-24T06:00:00Z"), title: "另一计算" },
  ];
  render(
    <View
      analyses={[firstAnalysis, secondAnalysis]}
      initialContext={{ open_analysis_ids: ["a", "c"] }}
    />,
  );
  selectWorkPage("保存分析");
  fireEvent.click(screen.getByRole("button", { name: "查看方法" }));
  expect(screen.getByText("原计算", { selector: "summary" })).toBeTruthy();
  selectWorkPage("第二模型分析");
  fireEvent.click(screen.getByRole("button", { name: "查看方法" }));
  expect(
    within(screen.getByRole("tabpanel", { name: "第二模型分析" })).getByText(
      "另一计算",
      { selector: "summary" },
    ),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "关闭工作页 第二模型分析" }));
  expect(
    within(screen.getByRole("tabpanel", { name: "保存分析" })).getByText(
      "原计算",
      { selector: "summary" },
    ),
  ).toBeTruthy();
  expect(state.stop).not.toHaveBeenCalled();
});
it("does not select a newly saved agent analysis while the user reads or edits an existing analysis", () => {
  const view = render(<View analyses={[firstAnalysis]} />);
  selectWorkPage("保存分析");
  fireEvent.click(screen.getByRole("button", { name: "查看方法" }));
  view.rerender(<View analyses={[firstAnalysis, codeAnalysis]} />);
  expect(screen.getByRole("tabpanel", { name: "保存分析" })).toBeTruthy();
  expect(
    screen.getByRole("button", { name: "查看方法", pressed: true }),
  ).toBeTruthy();
  expect(screen.queryByRole("tab", { name: "开放代码分析" })).toBeNull();
  selectWorkPage("研究记录");
  view.rerender(
    <View analyses={[firstAnalysis, codeAnalysis, secondAnalysis]} />,
  );
  expect(screen.getByRole("region", { name: "研究记录" })).toBeTruthy();
});

it("opens an exact code reference in its owning analysis and restores the separate original model reference", () => {
  state.runs = [
    savedFigure("run-a", "2026-10-20T05:00:00Z"),
    {
      id: "code-b",
      title: "已保存代码运行",
      status: "succeeded",
      code: "print(1)",
      resolved_files: [],
    } as unknown as CodeRun,
  ];
  const view = render(<View analyses={[firstAnalysis, codeAnalysis]} />);
  fireEvent.click(screen.getByRole("button", { name: "打开原代码引用" }));
  const codePanel = screen.getByRole("tabpanel", { name: "开放代码分析" });
  expect(within(codePanel).getByLabelText("原代码引用").textContent).toBe(
    "code-b",
  );
  expect(within(codePanel).getByLabelText("结果运行").textContent).toBe(
    "code-b",
  );
  state.runs = [
    ...state.runs,
    { ...state.runs[1], id: "code-new", title: "后台刚完成的同分析计算" },
  ];
  view.rerender(
    <View
      analyses={[
        firstAnalysis,
        { ...codeAnalysis, code_run_ids: ["code-b", "code-new"] },
      ]}
    />,
  );
  expect(
    within(
      screen.getByRole("tabpanel", { name: "开放代码分析" }),
    ).getByLabelText("原代码引用").textContent,
  ).toBe("code-b");
  expect(
    within(codePanel).queryByRole("textbox", { name: "方案内容" }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "打开原估计引用" }));
  const firstPanel = screen.getByRole("tabpanel", { name: "保存分析" });
  expect(within(firstPanel).getByLabelText("原代码引用").textContent).toBe(
    "run-a",
  );
  expect(state.resultRequests.get("a")).toMatchObject({
    run_id: "run-a",
    artifact_name: "estimates.csv",
    row_indices: [7],
  });
  expect(within(firstPanel).getByLabelText("结果运行").textContent).toBe(
    "run-a",
  );
  selectWorkPage("开放代码分析");
  expect(
    within(
      screen.getByRole("tabpanel", { name: "开放代码分析" }),
    ).getByLabelText("原代码引用").textContent,
  ).toBe("code-b");
});

it("routes a finding to the exact saved estimate row and to its named figure separately", async () => {
  state.runs = [savedFigure("code-b", "2026-10-23T06:00:00Z")];
  render(<View analyses={[firstAnalysis, codeAnalysis]} />);
  openHistory();
  act(() =>
    state.openFinding!({
      kind: "code",
      id: "run-a",
      artifact_name: "estimates.csv",
      row_indices: [4],
    }),
  );
  await waitFor(() =>
    expect(state.resultRequests.get(firstAnalysis.id)).toMatchObject({
      kind: "code",
      run_id: "run-a",
      artifact_name: "estimates.csv",
      row_indices: [4],
    }),
  );
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  openHistory();
  act(() =>
    state.openFinding!({
      kind: "code",
      id: "code-b",
      artifact_name: "residual_split_by_level.view.json",
      selection_ids: ["saved-row"],
    }),
  );
  await waitFor(() =>
    expect(state.resultRequests.get(codeAnalysis.id)).toMatchObject({
      kind: "code",
      run_id: "code-b",
      artifact_name: "residual_split_by_level.view.json",
      selection_ids: ["saved-row"],
    }),
  );
});

it("keeps the selected history relationship when opening a saved question in the assistant", async () => {
  const path = pathFixture();
  path.nodes.push({
    id: "question:saved-question",
    kind: "finding",
    role: "finding",
    title: "保存的问题",
    summary: "已记录的追问",
    status: "saved",
    target: { kind: "task", id: "saved-task" },
  });
  state.navigationFixture = path;
  render(
    <View initialContext={{ center: "overview", inspector_collapsed: true }} />,
  );
  const history = openHistory();
  fireEvent.click(
    await history.findByRole("button", { name: "选择采用原方法" }),
  );
  fireEvent.click(history.getByRole("button", { name: "打开保存的问题" }));
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  expect(JSON.parse(screen.getByLabelText("请求讨论").textContent!)).toEqual({
    id: "saved-task",
    questionId: "saved-question",
  });
  expect(
    JSON.parse(openHistory().getByLabelText("历程当前选择").textContent!),
  ).toEqual({
    activity_id: "saved-activity",
    source: { kind: "message", id: "12" },
  });
});

it("restores repeated original references without rewriting dedicated reading state", async () => {
  const position: ReadingPosition = {
    kind: "code",
    run_id: "code-b",
    artifact_name: "original.view.json",
    selection_ids: ["original-point"],
    scroll: 0,
  };
  const continuity = {
    version: "research-continuity-v1" as const,
    reading: position,
    return_to: null,
  };
  state.runs = [
    {
      id: "code-b",
      status: "succeeded",
      code: "",
      resolved_files: [],
    } as unknown as CodeRun,
  ];
  render(
    <View
      analyses={[firstAnalysis, codeAnalysis]}
      initialContext={{ continuity }}
    />,
  );
  await act(async () => state.resume?.(position));
  const first = state.resultRequests.get(codeAnalysis.id);
  expect(first).toEqual(position);
  expect(screen.getByLabelText("保存的阅读位置").textContent).toBe(
    JSON.stringify(continuity),
  );
  selectWorkPage("保存分析");
  expect(screen.getByLabelText("保存的阅读位置").textContent).toBe(
    JSON.stringify(continuity),
  );
  await act(async () => state.resume?.(position));
  expect(state.resultRequests.get(codeAnalysis.id)).toEqual(position);
  expect(state.resultRequests.get(codeAnalysis.id)).not.toBe(first);
  expect(screen.getByLabelText("保存的阅读位置").textContent).toBe(
    JSON.stringify(continuity),
  );
});

it("keeps the exact independent product on the main page during background figure updates", async () => {
  state.runs = ["code-b", "code-new", "independent-run"].map(
    (id) =>
      ({
        id,
        title: id,
        status: "succeeded",
        code: "print(1)",
        resolved_files: [],
        artifacts: [
          {
            name: id === "independent-run" ? "old.svg" : "new.svg",
            media_type: "image/svg+xml",
          },
        ],
      }) as unknown as CodeRun,
  );
  render(
    <View
      analyses={[{ ...codeAnalysis, code_run_ids: ["code-b", "code-new"] }]}
      initialContext={{
        center: "analysis",
        active_analysis_id: codeAnalysis.id,
        open_analysis_ids: [codeAnalysis.id],
        analysis_section: "results",
      }}
    />,
  );
  await act(async () =>
    state.resume?.({
      kind: "code",
      run_id: "independent-run",
      artifact_name: "old.svg",
      scroll: 0,
    }),
  );
  expect(screen.getByRole("tabpanel", { name: "old.svg" })).toBeTruthy();
  act(() => state.resultReaders.get(codeAnalysis.id)?.("code-new", "new.svg"));
  expect(screen.getByRole("tabpanel", { name: "old.svg" })).toBeTruthy();
  expect(
    within(screen.getByRole("tabpanel", { name: "old.svg" })).getByLabelText(
      "原代码引用",
    ).textContent,
  ).toBe("independent-run");
});

it("keeps the most recently requested citation when a standalone lookup finishes late", async () => {
  let finish!: () => void;
  const refresh = new Promise<void>(resolve => { finish = resolve; });
  state.runs = [savedFigure("extra", "2026-10-22T02:00:00Z"), savedFigure("code-b", "2026-10-22T03:00:00Z")];
  render(<View analyses={[{ ...codeAnalysis, code_run_ids: ["code-b"] }]}
    studyOverrides={{ refresh: () => refresh }} />);
  const citation = { kind: "code" as const, artifact_name: "same.csv", scroll: 0 };
  await act(async () => state.resume?.({ ...citation, run_id: "extra", row_indices: [3] }));
  const next = { ...citation, run_id: "code-b", row_indices: [5] };
  await act(async () => state.resume?.(next));
  expect(state.resultRequests.get(codeAnalysis.id)).toEqual(next);
  await act(async () => finish());
  expect(screen.getByLabelText("编辑目标").textContent).toBe(codeAnalysis.id);
  expect(state.resultRequests.get(codeAnalysis.id)).toEqual(next);
  expect(state.resultRequests.has("independent")).toBe(false);
});

it("keeps standalone runs and their selected rows independent when switching citations", async () => {
  state.runs = [
    savedFigure("r1", "2026-10-22T02:00:00Z"),
    savedFigure("r2", "2026-10-22T03:00:00Z"),
  ];
  render(<View analyses={[]} />);
  for (const [id, row] of [
    ["r2", 1],
    ["r1", 9],
  ] as const) {
    await act(async () =>
      state.resume?.({
        kind: "code",
        run_id: id,
        artifact_name: "same.csv",
        row_indices: [row],
        scroll: 0,
      }),
    );
    const reader = screen.getByRole("tabpanel", { name: "same.csv" });
    expect(within(reader).getByLabelText("结果运行").textContent).toBe(id);
    expect(state.resultRequests.get("independent")).toMatchObject({
      run_id: id,
      artifact_name: "same.csv",
      row_indices: [row],
    });
  }
});

it("reopens the same independent citation after a file change and goes back to the intervening selection", async () => {
  const run = savedFigure("r1", "2026-10-22T02:00:00Z");
  run.artifacts!.push({ name: "first.csv", media_type: "text/csv" } as NonNullable<CodeRun["artifacts"]>[number]);
  state.runs = [run];
  render(<View analyses={[firstAnalysis]} />);
  const original = { kind: "code" as const, run_id: run.id, artifact_name: "first.csv", row_indices: [8], scroll: 0 };
  const openCitation = () => act(async () => state.resume?.(original));
  const place = (name: string) => JSON.parse(within(screen.getByRole("tabpanel", { name }))
    .getByLabelText("独立原件位置").textContent!);
  await openCitation();
  expect(place("first.csv")).toEqual({ run_id: run.id, artifact_name: "first.csv", row_indices: [8] });
  act(() => state.resultReaders.get("independent")!(run.id, "other.view.json"));
  expect(place("补充图")).toEqual({ run_id: run.id, artifact_name: "other.view.json" });
  expect(state.resultRequests.get("independent")).toBeUndefined();

  const local = { run_id: run.id, artifact_name: "other.view.json", selection_ids: ["local"] };
  act(() => state.selectIndependent!({ kind: "code", ...local }));
  selectWorkPage("保存分析");
  selectWorkPage("补充图");
  expect(place("补充图")).toEqual(local);
  expect(state.resultRequests.get("independent")).toBeUndefined();
  selectWorkPage("保存分析");
  fireEvent.click(screen.getByRole("button", { name: /^返回补充图/ }));
  expect(place("补充图")).toEqual(local);
  expect(state.resultRequests.get("independent")).toBeUndefined();
  await openCitation();
  expect(place("first.csv")).toEqual({ run_id: run.id, artifact_name: "first.csv", row_indices: [8] });
  expect(state.resultRequests.get("independent")).toEqual(original);
  fireEvent.click(screen.getByRole("button", { name: /^返回补充图/ }));
  expect(place("补充图")).toEqual(local);
  fireEvent.click(screen.getByRole("button", { name: /^前进到first.csv/ }));
  expect(place("first.csv").row_indices).toEqual([8]);
});

it("retires a standalone chart request on a local selection or file change, then replays an explicit citation", async () => {
  const run = savedFigure("r1", "2026-10-22T02:00:00Z");
  state.runs = [run];
  render(<View analyses={[]} />);
  const file = { run_id: run.id, artifact_name: "main.view.json" };
  const citation = { kind: "code" as const, ...file, selection_ids: ["original"], scroll: 0 };
  const openCitation = () => act(async () => state.resume?.(citation));
  const place = () => JSON.parse(screen.getByLabelText("独立原件位置").textContent!);
  await openCitation();
  const request = state.resultRequests.get("independent");
  act(() => state.selectIndependent!({ kind: "code", ...file, selection_ids: ["local"] }));
  expect(place().selection_ids).toEqual(["local"]);
  expect(state.resultRequests.get("independent")).toBeUndefined();
  await openCitation();
  expect(place().selection_ids).toEqual(["original"]);
  expect(state.resultRequests.get("independent")).not.toBe(request);
  act(() => state.resultReaders.get("independent")!(run.id, "other.view.json"));
  expect(place()).toEqual({ run_id: run.id, artifact_name: "other.view.json" });
  act(() => state.resultReaders.get("independent")!(run.id, file.artifact_name));
  expect(place()).toEqual(file);
  expect(state.resultRequests.get("independent")).toBeUndefined();
});

function savedFigure(id: string, at: string): CodeRun {
  return {
    id,
    research_id: "r",
    title: "已保存的研究图",
    status: "succeeded",
    created_at: at,
    finished_at: at,
    artifacts: [
      { name: "README.md", media_type: "text/markdown" },
      {
        name: "other.view.json",
        media_type: "application/json",
        view: { title: "补充图", primary: false },
      },
      {
        name: "main.view.json",
        media_type: "application/json",
        view: { title: "主要发现", primary: true },
      },
    ],
  } as unknown as CodeRun;
}

it("keeps a restored member within the selected mark as the current chart arrives", async () => {
  const saved = {
    run_id: "code-b",
    artifact_name: "main.view.json",
    selection_ids: ["group"],
    member_focus: {
      run_id: "code-b",
      artifact_name: "languages.csv",
      row_indices: [17],
      role: "records" as const,
    },
  };
  const scene = () => (
    <View
      analyses={[codeAnalysis]}
      initialContext={{
        center: "analysis",
        active_analysis_id: codeAnalysis.id,
        open_analysis_ids: [codeAnalysis.id],
        analysis_section: "results",
        code_reading: saved,
      }}
    />
  );
  const view = render(scene());
  state.runs = [savedFigure("code-b", "2026-10-24T06:00:00Z")];
  view.rerender(scene());
  await screen.findByRole("tabpanel", { name: "开放代码分析" });
  expect(JSON.parse(screen.getByLabelText("保存的结果选区").textContent!)).toEqual(saved);
  expect(state.resultRequests.get(codeAnalysis.id)).toBeUndefined();
  expect(screen.getByRole("button", { name: "跟随助手" }).getAttribute("aria-pressed")).toBe("true");
});

it.each([
  { run_id: "code-b", artifact_name: "other.view.json" },
  { run_id: "code-b", artifact_name: "members.csv", row_indices: [17] },
])("restores $artifact_name before following a newly saved figure", async (saved) => {
  const scene = () => (
    <View
      analyses={[{ ...codeAnalysis, code_run_ids: ["code-b", "new-result"] }]}
      initialContext={{
        center: "analysis",
        active_analysis_id: codeAnalysis.id,
        open_analysis_ids: [codeAnalysis.id],
        analysis_section: "results",
        code_reading: saved,
      }}
    />
  );
  const view = render(scene());
  const old = savedFigure("code-b", "2026-10-24T06:00:00Z");
  state.runs = [{
    ...old,
    artifacts: [...(old.artifacts ?? []), { name: "members.csv", media_type: "text/csv" }],
  } as CodeRun];
  view.rerender(scene());
  await screen.findByRole("tabpanel", { name: "开放代码分析" });
  expect(JSON.parse(screen.getByLabelText("保存的结果选区").textContent!)).toEqual(saved);
  expect(state.resultRequests.get(codeAnalysis.id)).toBeUndefined();

  state.runs.push(savedFigure("new-result", new Date().toISOString()));
  view.rerender(scene());
  await waitFor(() =>
    expect(state.resultRequests.get(codeAnalysis.id)).toMatchObject({
      run_id: "new-result",
      artifact_name: "main.view.json",
    }),
  );
});

it("keeps a saved graph on return, then follows a new figure in the same study", async () => {
  const scene = () => (
    <View
      viewVersion={12}
      analyses={[{ ...codeAnalysis, code_run_ids: ["code-b", "new-result"] }]}
      initialContext={{
        center: "overview",
        active_analysis_id: codeAnalysis.id,
        open_analysis_ids: [codeAnalysis.id],
        code_reading: { run_id: "code-b", artifact_name: "main.view.json" },
      }}
    />
  );
  const view = render(scene());
  state.runs = [savedFigure("code-b", "2026-10-24T06:00:00Z")];
  view.rerender(scene());
  expect(screen.queryByRole("tabpanel", { name: "开放代码分析" })).toBeNull();
  expect(state.resultRequests.get(codeAnalysis.id)).toBeUndefined();
  expect(screen.getByRole("button", { name: "跟随助手" }).getAttribute("aria-pressed")).toBe("true");

  state.runs.push(savedFigure("new-result", new Date().toISOString()));
  view.rerender(scene());
  await waitFor(() =>
    expect(state.resultRequests.get(codeAnalysis.id)).toMatchObject({
      run_id: "new-result",
      artifact_name: "main.view.json",
    }),
  );
});

it("follows the declared primary saved figure into its real analysis without opening a dialog", async () => {
  state.runs = [savedFigure("code-b", "2026-10-24T06:00:00Z")];
  render(
    <View
      analyses={[codeAnalysis]}
      initialContext={{ open_analysis_ids: [] }}
    />,
  );
  const panel = await screen.findByRole("tabpanel", { name: "开放代码分析" });
  expect(within(panel).getByLabelText("原代码引用").textContent).toBe("code-b");
  expect(state.resultRequests.get(codeAnalysis.id)).toMatchObject({
    kind: "code",
    run_id: "code-b",
    artifact_name: "main.view.json",
  });
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(
    screen
      .getByRole("button", { name: "跟随助手" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
});

it("allows a real pointer gesture on the follow control to pause and resume", () => {
  render(<View />);
  const follow = screen.getByRole("button", { name: "跟随助手" });
  fireEvent.pointerDown(follow);
  fireEvent.click(follow);
  expect(follow.getAttribute("aria-pressed")).toBe("false");
  expect(localStorage.getItem("grammosaic:following:r")).toBe("paused");
  fireEvent.pointerDown(follow);
  fireEvent.click(follow);
  expect(follow.getAttribute("aria-pressed")).toBe("true");
  expect(localStorage.getItem("grammosaic:following:r")).toBeNull();
});

it("pauses on a deliberate edit, preserves the draft through background work and returns to the latest figure on request", async () => {
  state.runs = [savedFigure("code-b", "2026-10-24T06:00:00Z")];
  const view = render(<View analyses={[codeAnalysis]} />);
  await screen.findByRole("tabpanel", { name: "开放代码分析" });
  openShelfExploration();
  fireEvent.change(screen.getByLabelText("探索范围"), {
    target: { value: "保留的阅读和条件" },
  });
  state.runs.push(savedFigure("code-new", "2026-10-24T07:00:00Z"));
  view.rerender(
    <View
      analyses={[{ ...codeAnalysis, code_run_ids: ["code-b", "code-new"] }]}
    />,
  );
  expect(screen.getByRole("tabpanel", { name: "探索 变量一" })).toBeTruthy();
  expect(screen.getByLabelText("探索范围")).toHaveProperty(
    "value",
    "保留的阅读和条件",
  );
  fireEvent.click(screen.getByRole("button", { name: "跟随助手" }));
  await screen.findByRole("tabpanel", { name: "开放代码分析" });
  expect(state.resultRequests.get(codeAnalysis.id)).toMatchObject({
    run_id: "code-new",
    artifact_name: "main.view.json",
  });
  selectWorkPage("探索 变量一");
  expect(screen.getByLabelText("探索范围")).toHaveProperty(
    "value",
    "保留的阅读和条件",
  );
});

it("keeps the useful figure visible while newer code fails, rather than replacing it with files or an empty execution", async () => {
  state.runs = [savedFigure("code-b", "2026-10-24T06:00:00Z")];
  const view = render(<View analyses={[codeAnalysis]} />);
  await screen.findByRole("tabpanel", { name: "开放代码分析" });
  state.runs.push({
    ...savedFigure("failed", "2026-10-24T07:00:00Z"),
    status: "failed",
  });
  state.tasks = [
    {
      id: "failure",
      research_id: "r",
      generation: 1,
      status: "failed",
      references: [],
      created_at: "2026-10-24T07:00:00Z",
      error: "保存研究工作失败",
      result: null,
    } as unknown as Task,
  ];
  view.rerender(
    <View
      analyses={[{ ...codeAnalysis, code_run_ids: ["code-b", "failed"] }]}
    />,
  );
  expect(screen.getByRole("tabpanel", { name: "开放代码分析" })).toBeTruthy();
  expect(state.resultRequests.get(codeAnalysis.id)).toMatchObject({
    run_id: "code-b",
  });
  fireEvent.click(
    within(screen.getByRole("region", { name: "当前研究工作" })).getByRole(
      "button",
      { name: "工作详情" },
    ),
  );
  expect(
    within(screen.getByRole("region", { name: "工作状态" })).getByText(
      "保存研究工作失败",
    ),
  ).toBeTruthy();
});

it("brings discovered candidates and independent figures into the main workspace", async () => {
  const view = render(
    <View analyses={[]} initialContext={{ open_analysis_ids: [] }} />,
  );
  state.tasks = [
    {
      id: "discovery",
      research_id: "r",
      generation: 1,
      status: "running",
      references: [],
      created_at: "2026-10-24T06:00:00Z",
      partial_candidate_groups: [
        {
          branch: {
            id: "concept",
            concept: "原研究概念",
            rationale: "",
            queries: [],
          },
          status: "available",
          gaps: [],
          candidates: [
            {
              measurement,
              name: "变量一",
              database: "Grambank",
              unit: "language",
              definition: "原定义",
              source_summary: "原定义",
              read_status: "read",
            },
          ],
        },
      ],
    } as unknown as Task,
  ];
  view.rerender(
    <View analyses={[]} initialContext={{ open_analysis_ids: [] }} />,
  );
  const candidates = await screen.findByRole("tabpanel", { name: "查找变量" });
  expect(
    within(candidates).getByRole("checkbox", { name: "选择 变量一" }),
  ).toBeTruthy();
  expect(screen.queryByRole("dialog")).toBeNull();
  state.runs = [savedFigure("independent", "2026-10-24T07:00:00Z")];
  view.rerender(
    <View analyses={[]} initialContext={{ open_analysis_ids: [] }} />,
  );
  const figure = await screen.findByRole("tabpanel", { name: "主要发现" });
  expect(within(figure).getByLabelText("原代码引用").textContent).toBe(
    "independent",
  );
  expect(screen.queryByRole("dialog")).toBeNull();
});

it.each([false, true])(
  "attaches the visible chart selection after navigation (from processing=%s)",
  async (fromProcessing) => {
    state.runs = [savedFigure("code-b", "2026-10-24T06:00:00Z")];
    if (fromProcessing)
      localStorage.setItem("grammosaic:following:r", "paused");
    render(
      <View
        analyses={[codeAnalysis]}
        initialContext={
          fromProcessing
            ? {
                center: "exploration",
                open_analysis_ids: [codeAnalysis.id],
                ...existingExploration,
              }
            : undefined
        }
      />,
    );
    if (fromProcessing) {
      fireEvent.click(screen.getByRole("button", { name: "加工" }));
      expect(
        screen.getByRole("tab", { name: "加工 变量一", selected: true }),
      ).toBeTruthy();
      selectWorkPage(codeAnalysis.title);
    }
    const page = await screen.findByRole("tabpanel", { name: "开放代码分析" });
    fireEvent.click(
      within(page).getByRole("button", { name: "选择当前图对象" }),
    );
    expect(
      JSON.parse(screen.getByLabelText("窗口讨论对象").textContent!),
    ).toEqual({
      kind: "code",
      run_id: "code-b",
      artifact_name: "main.view.json",
      selection_ids: ["original-group"],
    });
    selectWorkPage("研究记录");
    expect(
      JSON.parse(screen.getByLabelText("窗口讨论对象").textContent!),
    ).toBeNull();
    closeHistory();
    expect(screen.getByRole("tabpanel", { name: "开放代码分析" })).toBeTruthy();
    expect(
      JSON.parse(screen.getByLabelText("窗口讨论对象").textContent!),
    ).toEqual({
      kind: "code",
      run_id: "code-b",
      artifact_name: "main.view.json",
      selection_ids: ["original-group"],
    });
  },
);

it("keeps following while opening and resizing auxiliary panels, then pauses for a message draft", () => {
  render(<View />);
  const follow = screen.getByRole("button", { name: "跟随助手" });
  const toggle = screen.getByRole("button", { name: "收起助手" });
  fireEvent.pointerDown(toggle);
  fireEvent.click(toggle);
  fireEvent.pointerDown(screen.getByRole("button", { name: "打开助手" }));
  fireEvent.click(screen.getByRole("button", { name: "打开助手" }));
  const materials = screen.getByRole("button", { name:/^研究材料/ });
  fireEvent.pointerDown(materials);
  fireEvent.click(materials);
  const materialsDivider = screen.getByRole("separator", {
    name: "调整材料视图高度",
  });
  const materialsHeight = materialsDivider.getAttribute("aria-valuenow");
  fireEvent.keyDown(materialsDivider, { key: "ArrowUp" });
  expect(materialsDivider.getAttribute("aria-valuenow")).not.toBe(
    materialsHeight,
  );
  fireEvent.click(screen.getByRole("button", { name: "右侧固定研究助手" }));
  const assistantDivider = screen.getByRole("separator", {
    name: "调整研究助手宽度",
  });
  const assistantWidth = assistantDivider.getAttribute("aria-valuenow");
  fireEvent.keyDown(assistantDivider, { key: "ArrowRight" });
  expect(assistantDivider.getAttribute("aria-valuenow")).not.toBe(
    assistantWidth,
  );
  expect(follow.getAttribute("aria-pressed")).toBe("true");
  fireEvent.change(screen.getByLabelText("助手草稿"), {
    target: { value: "这一组怎么看？" },
  });
  expect(follow.getAttribute("aria-pressed")).toBe("false");
  expect(localStorage.getItem("grammosaic:following:r")).toBeNull();
});

it("keeps following on the empty work surface and forwards the current reply key on manual open", async () => {
  const task = {
    id: "screen",
    research_id: "r",
    generation: 1,
    status: "running",
    references: [],
    created_at: "2026-10-24T06:00:00Z",
    updated_at: "2026-10-24T06:00:00Z",
    primary_activity_id: "availability",
    result: null,
  } as unknown as Task;
  state.tasks = [task];
  const view = render(<View analyses={[]} />);
  const entry = screen.getByRole("heading", { name: "研究问题" });
  fireEvent.pointerDown(entry);
  fireEvent.click(entry);
  expect(
    screen
      .getByRole("button", { name: "跟随助手" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
  fireEvent.click(screen.getByRole("button", { name: "跟随助手" }));
  state.tasks = [{ ...task, status: "succeeded" }];
  view.rerender(<View analyses={[]} />);
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  expect(openHistory().getByLabelText("记录的回复版本").textContent).toBe(
    "screen:1",
  );
});

it("keeps following through work details, its assistant resize and the original discussion", async () => {
  state.runs = [savedFigure("code-b", "2026-10-24T06:00:00Z")];
  state.tasks = [
    {
      id: "original-discussion",
      research_id: "r",
      generation: 1,
      status: "waiting_for_input",
      references: [],
      created_at: "2026-10-24T06:00:00Z",
    } as unknown as Task,
  ];
  const view = render(
    <View
      analyses={[codeAnalysis]}
      initialContext={{ inspector_collapsed: true }}
    />,
  );
  await screen.findByRole("tabpanel", { name: "开放代码分析" });
  const follow = screen.getByRole("button", { name: "跟随助手" });
  const details = screen.getByRole("button", { name: "工作详情" });
  fireEvent.pointerDown(details);
  fireEvent.keyDown(details, { key: "Enter" });
  fireEvent.click(details);
  const dialog = screen.getByRole("region", { name: "工作状态" });
  fireEvent.wheel(dialog);
  const discussion = screen.getByRole("button", {
    name: "打开对应讨论",
  });
  fireEvent.pointerDown(discussion);
  fireEvent.click(discussion);
  expect(follow.getAttribute("aria-pressed")).toBe("true");

  state.runs.push(savedFigure("next", "2026-10-24T07:00:00Z"));
  view.rerender(
    <View analyses={[{ ...codeAnalysis, code_run_ids: ["code-b", "next"] }]} />,
  );
  await waitFor(() =>
    expect(state.resultRequests.get(codeAnalysis.id)).toMatchObject({
      run_id: "next",
    }),
  );
});

it("keeps a pending question, its original discussion, draft and figure when a new report arrives", async () => {
  vi.mocked(researchActionsApi.questions).mockResolvedValue([
    {
      id: "original-question",
      research_id: "r",
      origin: { task_id: "original-discussion", generation: 2 },
      question: "这两种构式是否符合研究中的领属概念？",
      blocking: false,
    } as ResearchQuestion,
  ]);
  state.runs = [savedFigure("code-b", "2026-10-24T06:00:00Z")];
  state.tasks = [
    {
      id: "current-discussion",
      research_id: "r",
      generation: 1,
      status: "running",
      references: [],
      created_at: "2026-10-24T07:00:00Z",
    } as unknown as Task,
  ];
  const view = render(
    <View
      analyses={[codeAnalysis]}
      initialContext={{ inspector_collapsed: false }}
    />,
  );
  await screen.findByRole("tabpanel", { name: "开放代码分析" });
  const composer = screen.getByLabelText("助手草稿") as HTMLTextAreaElement;
  fireEvent.change(composer, {
    target: { value: "保留这段尚未发送的专业意见" },
  });
  const before = state.resultRequests.get(codeAnalysis.id);
  fireEvent.click(await screen.findByRole("button", { name: "工作详情" }));
  fireEvent.click(screen.getByRole("button", { name: "补充意见（可稍后）" }));
  expect(JSON.parse(screen.getByLabelText("请求讨论").textContent!)).toEqual({
    id: "original-discussion",
    questionId: "original-question",
  });
  expect(composer.value).toBe("保留这段尚未发送的专业意见");
  expect(
    screen
      .getByRole("button", { name: "跟随助手" })
      .getAttribute("aria-pressed"),
  ).toBe("false");
  expect(state.resultRequests.get(codeAnalysis.id)).toEqual(before);
  state.tasks = [
    {
      ...state.tasks[0],
      status: "succeeded",
      updated_at: "2026-10-24T07:02:00Z",
      products: [
        { label: "报告", target: { kind: "report", id: "second-version" } },
      ],
    },
  ];
  view.rerender(<View analyses={[codeAnalysis]} />);
  expect(
    await screen.findByText("有 1 项待回答"),
  ).toBeTruthy();
  expect(screen.getByRole("tabpanel", { name: "开放代码分析" })).toBeTruthy();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(JSON.parse(screen.getByLabelText("请求讨论").textContent!)).toEqual({
    id: "original-discussion",
    questionId: "original-question",
  });
  expect(composer.value).toBe("保留这段尚未发送的专业意见");
  fireEvent.click(screen.getByRole("button", { name: "查看新结果" }));
  const report = within(
    await screen.findByRole("tabpanel", { name: "研究报告" }),
  );
  expect((await report.findByLabelText("原报告引用")).textContent).toBe(
    "second-version",
  );
  expect(composer.value).toBe("保留这段尚未发送的专业意见");
});

const deliveredMandate = {
  id: "mandate",
  request: "当前研究",
  origin: "user_message",
  message_event_id: null,
  source_task_id: null,
  targets: [],
  requested_outputs: ["report"],
  shelf_delivery: [],
  task_id: "parent",
  feedback: null,
  status: "completed",
  created_at: "2026-11-04T10:00:00Z",
  updated_at: "2026-11-04T11:00:00Z",
} as NonNullable<Research["delegations"]>[number];
const deliveredReport: ReportDelivery = {
  research_id: "r",
  delegation_id: "mandate",
  report_id: "exact-final",
  edition: { work_id: "paper", number: 1 },
  title: "研究报告",
  created_at: "2026-11-04T11:00:00Z",
  closure_record_id: "closure",
  closure_status: "active",
  replacement_record_id: null,
  latest_report: null,
  closure: {
    outcome: "evidence_limited",
    answer: "只能回答当前样本中的关联",
    stop_reason: "组内对照不足",
    remaining_uncertainties: ["未识别组内关联"],
  },
  artifacts: [],
};
it("reopens the delivered discussion without a placeholder report", async () => {
  const reply = { task_id: "follow-up", generation: 1 };
  state.delivery.mockResolvedValue({
    ...reply, research_id: "r", delegation_id: deliveredMandate.id,
    created_at: deliveredMandate.updated_at, artifacts: [],
  });
  render(<View delegations={[{ ...deliveredMandate, requested_outputs: [], delivered_reply: reply }]}
    initialContext={{ center: "overview" }} />);
  const open = await screen.findByRole("button", { name: "阅读委托答复" });
  expect(screen.queryByRole("button", { name: /^报告版本\s*1$/ })).toBeNull();
  expect(screen.queryByRole("button", { name: "阅读研究报告" })).toBeNull();
  fireEvent.click(open);
  expect(screen.queryByRole("tabpanel", { name: "研究报告" })).toBeNull();
});
it("opens the saved report from the graph directory without replacing it with records", async () => {
  state.delivery.mockResolvedValue(deliveredReport);
  render(
    <View
      delegations={[deliveredMandate]}
      initialContext={{ center: "overview" }}
    />,
  );
  fireEvent.click(await screen.findByRole("button", { name: /^报告版本\s*1$/ }));
  fireEvent.click(await screen.findByRole("button", { name: "阅读研究报告" }));
  const dialog = await screen.findByRole("tabpanel", { name: "研究报告" });
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  expect((await within(dialog).findByLabelText("原报告引用")).textContent).toBe(
    "exact-final",
  );
  fireEvent.click(screen.getByRole("button", { name: "返回成果目录" }));
  expect(screen.getByRole("region", { name: "成果目录" })).toBeTruthy();
});
it("keeps an old report reachable through history after a new research mandate starts", async () => {
  localStorage.setItem("grammosaic:following:r", "paused");
  state.delivery.mockResolvedValue(deliveredReport);
  state.navigationFixture = pathFixture();
  const view = render(<View delegations={[deliveredMandate]} />);
  await waitFor(() => expect(state.delivery).toHaveBeenCalled());
  expect(historyToggle().getAttribute("aria-expanded")).toBe("false");
  const history = openHistory();
  await history.findByRole("button", { name: "打开原报告" });
  view.rerender(
    <View
      delegations={[
        deliveredMandate,
        {
          ...deliveredMandate,
          id: "new",
          status: "active",
          created_at: "2026-11-04T12:00:00Z",
        },
      ]}
    />,
  );
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "阅读研究报告" })).toBeNull(),
  );
  fireEvent.click(await history.findByRole("button", { name: "打开原报告" }));
  const dialog = await screen.findByRole("tabpanel", { name: "研究报告" });
  expect((await within(dialog).findByLabelText("原报告引用")).textContent).toBe(
    "path-report-id",
  );
});
it("does not present a completed calculation as a completed research delivery", () => {
  state.runs = [savedFigure("code-b", "2026-10-23T06:00:00Z")];
  render(<View analyses={[codeAnalysis]} />);
  expect(state.delivery).not.toHaveBeenCalled();
  expect(screen.queryByRole("region", { name: "研究报告" })).toBeNull();
});

it.each(["history", "desk", "bag", "proposal"])("checks a retained %s before opening a current card", async entry => {
  const previous = { ...measurement, sha256: "previous" };
  const adoption = { id: observedMaterial.id, digest: "a".repeat(64) };
  const saved = { ...observedMaterial, measurement: previous, adoption };
  const path = pathFixture();
  path.nodes.push({
    ...path.nodes[0], id: "saved-material", title: "保存的范围",
    target: { kind: "material", id: saved.id, version: adoption.digest },
  });
  state.navigationFixture = path;
  const lookup = vi.spyOn(workspaceApi, "variableDefinition").mockResolvedValue({
    status: "unverified", original: null, current_measurement: measurement,
    current: {
      measurement_ref: {id: measurement.id, digest: "b".repeat(64)},
      measurement: {id: measurement.id, name:"现库的变量", value_domain:{}, observation_unit:"language", object_kind:"language"},
      interpretations: [], interpretation_refs: [],
    },
  });
  try {
    render(<View materials={[saved]} />);
    if (entry === "history") {
      fireEvent.click(await openHistory().findByRole("button", { name: "打开保存的范围" }));
    } else if (entry === "desk") {
      fireEvent.click(screen.getByRole("button", { name: /^研究材料/ }));
      fireEvent.click(within(screen.getByRole("region", { name: "材料视图" })).getByRole("button", { name: "变量一" }));
    } else if (entry === "bag") {
      openAllMaterials();
      fireEvent.click(screen.getByRole("button", { name: "变量一" }));
    } else {
      selectWorkPage("保存分析");
      fireEvent.click(screen.getByRole("button", { name: "查看方法" }));
      fireEvent.click(screen.getByRole("button", { name: "研究目标、指导与建议" }));
      fireEvent.click(screen.getByRole("button", { name: "查看原建议" }));
    }
    await screen.findByText(/无法核实引用时的定义/);
    expect(lookup).toHaveBeenCalledExactlyOnceWith("r", {
      measurement: previous, ...(entry === "proposal" ? {} : {adoption}),
    }, expect.any(AbortSignal));
    expect(screen.queryByText("变量原始定义")).toBeNull();
    expect(screen.getByText("现库的变量")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "打开现库变量卡" }));
    await screen.findByText("变量原始定义");
    expect(JSON.parse(screen.getByLabelText("窗口讨论对象").textContent!)).toMatchObject({
      kind: "variable", measurement,
    });
  } finally {
    lookup.mockRestore();
  }
});

it("pins a history link even if that saved material is still current when opened", async () => {
  const version = "a".repeat(64);
  const saved = { ...observedMaterial, adoption: {id: observedMaterial.id, digest: version} };
  const path = pathFixture();
  path.nodes.push({
    ...path.nodes[0], id: "saved-material", title: "保存的范围",
    target: {kind: "material", id: saved.id, version},
  });
  state.navigationFixture = path;
  const view = render(<View materials={[saved]} />);
  fireEvent.click(await openHistory().findByRole("button", { name: "打开保存的范围" }));
  await screen.findByText("变量原始定义");
  view.rerender(<View materials={[{...saved, adoption: {...saved.adoption, digest: "b".repeat(64)}}]} />);
  expect(JSON.parse(screen.getByLabelText("窗口讨论对象").textContent!)).toMatchObject({
    kind: "material", material_id: saved.id, adoption_digest: version,
  });
});

it("opens a research-path question with its original question identity", async () => {
  const path = pathFixture();
  path.nodes.push({
    id: "question:original-question",
    kind: "finding",
    title: "测量含义",
    status: "waiting_for_input",
    target: { kind: "task", id: "original-task" },
    summary: "请核对测量",
    created_at: null,
  } as PathNode);
  state.navigationFixture = path;
  render(<View initialContext={{ center: "overview" }} />);
  fireEvent.click(
    await openHistory().findByRole("button", { name: "打开测量含义" }),
  );
  expect(JSON.parse(screen.getByLabelText("请求讨论").textContent!)).toEqual({
    id: "original-task",
    questionId: "original-question",
  });
});

it.each([false, true])(
  "keeps catalogue and exact material discussion pointers distinct (material=%s)",
  (materialReading) => {
    const second = { ...observedMaterial, id: "second-scoped-material" };
    render(
      <View
        materials={[observedMaterial, second]}
        initialContext={{
          card: measurement,
          card_material_id: materialReading ? second.id : null,
        }}
      />,
    );
    const pointer = JSON.parse(
      screen.getByLabelText("窗口讨论对象").textContent!,
    );
    expect(pointer).toMatchObject(
      materialReading
        ? { kind: "material", material_id: second.id }
        : { kind: "variable", measurement },
    );
  },
);

it.each([true, false])("keeps historical inputs distinct from a processing page with pinned inputs %s", (pinnedPage) => {
  const pinned = {
    ...observedMaterial,
    name: "历史材料",
    measurement: { ...observedMaterial.measurement, sha256: "historical" },
  };
  const hidden = material(
    { id: "grambank:hidden", sha256: "hidden" },
    "隐藏样本条件",
  );
  const reference: ExplorationReference = {
    ...materialExploration([pinned.id]),
    query: {
      variables: [pinned.id],
      sample_variables: [pinned.id, hidden.id],
      input_materials: [hidden, pinned],
      offset: 0,
      limit: 100,
    },
  };
  render(
    <View
      materials={[observedMaterial]}
      initialContext={{
        center: "exploration",
        active_exploration_id: "saved",
        explorations: [{ id: "saved", title: "历史观察", reference }],
        open_processing_ids: ["current-processing"],
      }}
      processingDrafts={[
          {
            id: "current-processing",
            title: "当前加工",
            material_ids: [pinned.id],
            mode: "transform",
            draft: pinnedPage ? { input_materials: [observedMaterial] } : {},
            revision: 1,
          },
        ]}
    />,
  );
  const panel = () => screen.getByRole("tabpanel", { name: "固定 历史材料" });
  fireEvent.click(within(panel()).getByRole("button", { name: "加工" }));
  const saved = screen.getByRole("tabpanel", { name: "加工 历史材料" });
  expect(
    JSON.parse(within(saved).getByLabelText("加工页面状态").textContent!).draft
      .input_materials,
  ).toEqual([pinned]);
  selectWorkPage("固定 历史材料");
  fireEvent.click(within(panel()).getByRole("button", { name: "设置范围" }));
  const scoped = screen.getByRole("tabpanel", { name: "加工 历史材料" });
  expect(
    JSON.parse(within(scoped).getByLabelText("加工页面状态").textContent!).draft
      .input_materials,
  ).toEqual([pinned]);
});

it("locates each completed discussion on manual open and keeps paused reading in place", async () => {
  const task = {
    id: "read-result",
    research_id: "r",
    generation: 1,
    status: "running",
    references: [],
    created_at: "2026-10-24T06:00:00Z",
    updated_at: "2026-10-24T06:00:00Z",
    result: null,
    primary_activity_id: "case-model",
    products: [],
  } as unknown as Task;
  state.tasks = [task];
  const view = render(
    <View initialContext={{ center: "analysis", active_analysis_id: "a" }} />,
  );
  expect(screen.getByRole("tabpanel", { name: "保存分析" })).toBeTruthy();
  state.tasks = [{ ...task, status: "succeeded" }];
  view.rerender(<View />);
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  expect(openHistory().getByLabelText("记录的回复版本").textContent).toBe(
    "read-result:1",
  );
  expect(
    screen.getByRole("tab", { name: "保存分析", selected: true }),
  ).toBeTruthy();
  closeHistory();
  view.rerender(<View />);
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  const follow = screen.getByRole("button", { name: "跟随助手" });
  fireEvent.click(follow);
  fireEvent.click(follow);
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  fireEvent.click(follow);
  state.tasks = [
    { ...task, id: "follow-up", status: "running" },
    ...state.tasks,
  ];
  view.rerender(<View />);
  state.tasks = [
    {
      ...state.tasks[0],
      status: "succeeded",
      primary_activity_id: "follow-up-activity",
    },
    state.tasks[1],
  ];
  view.rerender(<View />);
  expect(screen.getByRole("tabpanel", { name: "保存分析" })).toBeTruthy();
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "查看新回复" }));
  expect(JSON.parse(screen.getByLabelText("请求讨论").textContent!)).toEqual({
    id: "follow-up",
  });
  expect(screen.queryByRole("button", { name: "查看新回复" })).toBeNull();
  expect(openHistory().getByLabelText("记录的回复版本").textContent).toBe(
    "follow-up:1",
  );
});

it("keeps the current figure readable through an explanation and subsequent correction", async () => {
  const task = {
    id: "explain",
    research_id: "r",
    generation: 1,
    status: "running",
    created_at: "2026-10-24T06:00:00Z",
    updated_at: "2026-10-24T06:00:00Z",
    primary_activity_id: "case-model",
    references: [],
    products: [],
  } as unknown as Task;
  state.tasks = [task];
  const view = render(
    <View initialContext={{ center: "analysis", active_analysis_id: "a" }} />,
  );
  state.tasks = [
    {
      ...task,
      status: "succeeded",
      result: { discussion_only: true, disposition: "answer" },
    },
  ];
  view.rerender(<View />);
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  expect(screen.getByRole("tabpanel", { name: "保存分析" })).toBeTruthy();
  state.tasks = [{ ...task, id: "correction" }, ...state.tasks];
  view.rerender(<View />);
  state.tasks[0] = {
    ...state.tasks[0],
    status: "succeeded",
    result: { discussion_only: false, disposition: "answer" },
  };
  view.rerender(<View />);
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  expect(screen.getByRole("tabpanel", { name: "保存分析" })).toBeTruthy();
  expect(openHistory().getByLabelText("记录的回复版本").textContent).toBe(
    "correction:1",
  );
});

it("does not announce an old completed turn when the research is reopened", () => {
  state.tasks = [
    {
      id: "saved",
      research_id: "r",
      generation: 1,
      status: "succeeded",
      references: [],
      created_at: "2026-10-24T06:00:00Z",
      updated_at: "2026-10-24T06:00:00Z",
      result: null,
      primary_activity_id: "prior",
      products: [],
    } as unknown as Task,
  ];
  render(
    <View initialContext={{ center: "analysis", active_analysis_id: "a" }} />,
  );
  expect(screen.getByRole("tabpanel", { name: "保存分析" })).toBeTruthy();
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  expect(historyToggle().getAttribute("aria-expanded")).toBe("false");
});

it("notifies an ungrouped first reply even with following off and keeps its original discussion reachable", async () => {
  localStorage.setItem("grammosaic:following:r", "paused");
  state.tasks = [
    {
      id: "first",
      research_id: "r",
      generation: 1,
      status: "running",
      created_at: "2026-10-24T06:00:00Z",
      updated_at: "2026-10-24T06:00:00Z",
      references: [],
      products: [],
      primary_activity_id: null,
    } as unknown as Task,
  ];
  const view = render(<View initialContext={{ inspector_collapsed: true }} />);
  state.tasks = [{ ...state.tasks[0], status: "succeeded" }];
  view.rerender(<View />);
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  fireEvent.click(await screen.findByRole("button", { name: "查看新回复" }));
  expect(JSON.parse(screen.getByLabelText("请求讨论").textContent!)).toEqual({
    id: "first",
  });
  expect(
    screen
      .getByRole("button", { name: "跟随助手" })
      .getAttribute("aria-pressed"),
  ).toBe("false");
});

it("keeps an open report readable when its writing turn finishes and updates records", async () => {
  state.tasks = [
    {
      id: "writing",
      research_id: "r",
      generation: 1,
      status: "running",
      created_at: "2026-11-19T11:00:00Z",
      updated_at: "2026-11-19T11:00:00Z",
      references: [],
      products: [],
      primary_activity_id: "report-activity",
    } as unknown as Task,
  ];
  const view = render(<View />);
  fireEvent.click(screen.getByRole("button", { name: "打开研究报告" }));
  const report = await screen.findByRole("tabpanel", { name: "研究报告" });
  state.tasks = [{ ...state.tasks[0], status: "succeeded" }];
  view.rerender(<View />);
  expect(screen.getByRole("tabpanel", { name: "研究报告" })).toBe(report);
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "研究图" }));
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  expect(openHistory().getByLabelText("记录的回复版本").textContent).toBe(
    "writing:1",
  );
});

it("follows the current turn's exact report without a detour through records", async () => {
  const writing = {
    id: "report-turn",
    research_id: "r",
    generation: 1,
    status: "running",
    references: [],
    created_at: "2026-11-19T11:00:00Z",
    updated_at: "2026-11-19T11:00:00Z",
    result: null,
    primary_activity_id: "report-activity",
    products: [],
  } as unknown as Task;
  state.tasks = [writing];
  const view = render(
    <View
      initialContext={{
        center: "analysis",
        active_analysis_id: "a",
      }}
    />,
  );
  state.tasks = [
    {
      ...writing,
      status: "succeeded",
      products: [
        {
          label: "本轮正式报告",
          target: { kind: "report", id: "this-turn-report" },
        },
      ],
    },
  ];
  view.rerender(<View />);
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  const report = within(
    await screen.findByRole("tabpanel", { name: "研究报告" }),
  );
  expect((await report.findByLabelText("原报告引用")).textContent).toBe(
    "this-turn-report",
  );
});

it("takes an explanation-only arrival to its discussion without reopening the earlier figure", async () => {
  state.runs = [savedFigure("code-b", "2026-10-23T06:00:00Z")];
  const explained = {
    id: "explanation",
    research_id: "r",
    generation: 1,
    status: "running",
    references: [],
    created_at: "2026-11-19T11:00:00Z",
    updated_at: "2026-11-19T11:00:00Z",
    result: null,
    primary_activity_id: "same-activity",
    products: [],
  } as unknown as Task;
  state.tasks = [explained];
  const props = { analyses: [firstAnalysis, codeAnalysis] };
  const view = render(
    <View
      {...props}
      initialContext={{
        center: "analysis",
        active_analysis_id: codeAnalysis.id,
      }}
    />,
  );
  await screen.findByRole("tabpanel", { name: "开放代码分析" });
  fireEvent.click(screen.getByRole("button", { name: "跟随助手" }));
  const earlierReading = state.resultRequests.get(codeAnalysis.id);
  state.tasks = [
    {
      ...explained,
      status: "succeeded",
      result: { text: "原图比较的是共同覆盖样本。", discussion_only: true },
    },
  ];
  view.rerender(<View {...props} />);
  fireEvent.click(await screen.findByRole("button", { name: "查看新回复" }));
  expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
  expect(JSON.parse(screen.getByLabelText("请求讨论").textContent!)).toEqual({
    id: "explanation",
  });
  expect(screen.getByRole("tabpanel", { name: "开放代码分析" })).toBeTruthy();
  expect(state.resultRequests.get(codeAnalysis.id)).toEqual(earlierReading);
});

function separateAssistant() {
  const frame = document.createElement("iframe");
  document.body.append(frame);
  const child = frame.contentWindow!;
  const close = vi.spyOn(child, "close").mockImplementation(() => {});
  const focus = vi.spyOn(child, "focus").mockImplementation(() => {});
  const open = vi.spyOn(window, "open").mockReturnValue(child);
  return {
    child,
    close,
    focus,
    open,
    dismiss() {
      cleanup();
      open.mockRestore();
      frame.remove();
    },
  };
}

it("dismisses both toolbar menus even if the target handles the pointer inside its panel", () => {
  render(<View />);
  const control = (name: string) => screen.getByRole("button", { name });
  const history = "最近关闭的工作页";
  expect(screen.queryByRole("button", { name: history })).toBeNull();
  fireEvent.click(control("关闭工作页 保存分析"));
  const outside = screen.getByLabelText("助手草稿");
  outside.addEventListener("pointerdown", event => event.stopPropagation());
  for (const name of [history, "工作台布局"]) {
    const button = control(name);
    fireEvent.click(button);
    expect(button.getAttribute("aria-expanded")).toBe("true");
    fireEvent.pointerDown(outside);
    expect(button.getAttribute("aria-expanded")).toBe("false");
  }
});

it("cancels a pending assistant window when the user resets docking before its styles load", () => {
  const popup = separateAssistant();
  const sheet = document.createElement("link");
  sheet.rel = "stylesheet";
  sheet.href = "/pending.css";
  document.head.append(sheet);
  try {
    render(<View />);
    const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
    const input = screen.getByLabelText("助手草稿");
    click("工作台布局");
    click("助手独立窗口");
    const pending = popup.child.document.querySelector('link[rel="stylesheet"]')!;
    expect(pending).toBeTruthy();
    click("工作台布局");
    click("恢复默认停靠");
    expect(popup.close).toHaveBeenCalledOnce();
    fireEvent.load(pending);
    expect(screen.getByLabelText("助手草稿")).toBe(input);
  } finally {
    sheet.remove();
    popup.dismiss();
  }
});

it("shares one unread reply across windows without interrupting the separate draft", async () => {
  const popup = separateAssistant();
  try {
    const running = {
      id: "reply-in-progress", research_id: "r", generation: 1, status: "running",
      created_at: "2026-11-19T11:00:00Z", updated_at: "2026-11-19T11:00:00Z",
      references: [], products: [], result: null,
    } as unknown as Task;
    state.tasks = [running];
    const view = render(<View initialContext={{ inspector_collapsed: false }} />);
    fireEvent.click(screen.getByRole("button", {name: "跟随助手"}));
    const input = screen.getByLabelText("助手草稿") as HTMLTextAreaElement;
    fireEvent.change(input, {target: {value: "只讨论这两个地点"}});
    fireEvent.click(screen.getByRole("button", { name: "在独立窗口打开助手" }));
    const other = within(popup.child.document.body);
    state.tasks = [{ ...running, status: "succeeded",
      result: {text: "九个地点已有调查。", discussion_only: true} }];
    view.rerender(<View />);
    const action = await other.findByRole("button", {name: "查看新回复"});
    expect(screen.getByRole("button", {name: "查看新回复"})).toBeTruthy();
    expect(input.value).toBe("只讨论这两个地点");
    fireEvent.click(action);
    expect(screen.queryByRole("button", {name: "查看新回复"})).toBeNull();
    expect(other.queryByRole("button", {name: "查看新回复"})).toBeNull();
    expect(other.getByLabelText("请求讨论").textContent).toContain(running.id);
    expect(input.value).toBe("只讨论这两个地点");
  } finally {
    popup.dismiss();
  }
});

it("keeps one assistant in the other window as the main window switches readings and only accepts this study's selections", () => {
  const popup = separateAssistant();
  try {
    render(<View initialContext={{ inspector_collapsed: false }} />);
    const input = screen.getByLabelText("助手草稿") as HTMLTextAreaElement;
    fireEvent.change(input, { target: { value: "先核对缺失的两行" } });
    const button = (name: string) => screen.getByRole("button", { name });
    fireEvent.click(button("工作台布局"));
    fireEvent.click(button("助手独立窗口"));
    expect(screen.queryByLabelText("助手草稿")).toBeNull();
    expect(
      screen.queryByRole("separator", { name: "调整研究助手宽度" }),
    ).toBeNull();
    const other = within(popup.child.document.body);
    expect(other.getByLabelText("助手草稿")).toBe(input);
    expect(input.value).toBe("先核对缺失的两行");
    fireEvent.click(button("前往独立助手"));
    expect(popup.focus).toHaveBeenCalledOnce();
    expect(popup.open).toHaveBeenCalledOnce();
    const selection = {
      kind: "code" as const,
      run_id: "old",
      artifact_name: "rows.csv",
      row_indices: [0, 5],
    };
    act(() => askAboutSelection("other", selection));
    expect(other.getByLabelText("待加入的引用").textContent).toBe("");
    act(() => askAboutSelection("r", selection));
    expect(
      JSON.parse(other.getByLabelText("待加入的引用").textContent!),
    ).toMatchObject({ researchId: "r", references: [selection] });
    const history = openHistory();
    expect(history.queryByLabelText("助手草稿")).toBeNull();
    expect(
      JSON.parse(other.getByLabelText("窗口讨论对象").textContent!),
    ).toBeNull();
    fireEvent.change(input, { target: { value: "副屏上的续写" } });
    fireEvent.click(history.getByRole("button", { name: "收回独立助手" }));
    expect(history.getByLabelText("助手草稿")).toBe(input);
    expect(popup.close).toHaveBeenCalledOnce();
    closeHistory();
    expect(screen.getByLabelText("助手草稿")).toBe(input);
    expect(input.value).toBe("副屏上的续写");
  } finally {
    popup.dismiss();
  }
});

it("keeps the draft available when the browser blocks the requested window", () => {
  const open = vi.spyOn(window, "open").mockReturnValue(null);
  try {
    render(<View initialContext={{ inspector_collapsed: true }} />);
    const draft = screen.getByLabelText("助手草稿");
    fireEvent.click(screen.getByRole("button", { name: "工作台布局" }));
    fireEvent.click(screen.getByRole("button", { name: "助手独立窗口" }));
    expect(screen.getByRole("alert").textContent).toContain(
      "浏览器未能打开独立窗口",
    );
    expect(screen.getByRole("textbox", { name: "助手草稿" })).toBe(draft);
    expect(screen.queryByRole("button", { name: "收回助手" })).toBeNull();
  } finally {
    open.mockRestore();
  }
});

it.each(["load", "error"])(
  "keeps the form in the main document until the separate stylesheet reports %s",
  (event) => {
    const popup = separateAssistant();
    const sheet = document.createElement("link");
    sheet.rel = "stylesheet";
    sheet.href = "/test-workspace.css";
    document.head.append(sheet);
    try {
      render(<View initialContext={{ inspector_collapsed: false }} />);
      const input = screen.getByLabelText("助手草稿");
      fireEvent.click(
        screen.getByRole("button", { name: "在独立窗口打开助手" }),
      );
      expect(input.ownerDocument).toBe(document);
      expect(popup.close).not.toHaveBeenCalled();
      const link = popup.child.document.querySelector(
        'link[rel="stylesheet"]',
      )!;
      fireEvent(link, new Event(event));
      if (event === "load") {
        expect(input.ownerDocument).toBe(popup.child.document);
        expect(screen.queryByLabelText("助手草稿")).toBeNull();
      } else {
        expect(popup.close).toHaveBeenCalledOnce();
        expect(screen.getByLabelText("助手草稿")).toBe(input);
      }
    } finally {
      sheet.remove();
      popup.dismiss();
    }
  },
);

it.each(["pagehide", "disconnected", "session-expired", "switch", "unmount"])(
  "reclaims the composer on %s",
  async (reason) => {
    const popup = separateAssistant();
    try {
      const view = render(
        <View initialContext={{ inspector_collapsed: false }} />,
      );
      const input = screen.getByLabelText("助手草稿");
      fireEvent.click(
        screen.getByRole("button", { name: "在独立窗口打开助手" }),
      );
      expect(input.ownerDocument).toBe(popup.child.document);
      if (reason === "disconnected")
        popup.child.document.querySelector("main")!.remove();
      else if (reason === "switch")
        fireEvent.click(
          screen.getByRole("button", { name: "我的研究／新研究" }),
        );
      else if (reason === "unmount") view.unmount();
      else if (reason === "session-expired")
        fireEvent(window, new Event(reason));
      else fireEvent(popup.child, new Event(reason));
      await waitFor(() => expect(popup.close).toHaveBeenCalledOnce(), {
        timeout: 2000,
      });
      expect(popup.child.document.querySelector("textarea")).toBeNull();
      if (reason !== "unmount")
        expect(screen.getByLabelText("助手草稿")).toBe(input);
    } finally {
      popup.dismiss();
    }
  },
);

it("remembers the assistant dock by page kind and briefly hides floating windows", () => {
  render(<View />);
  selectWorkPage("保存分析");
  const button = (name: string) => screen.getByRole("button", { name });
  fireEvent.click(button("工作台布局"));
  fireEvent.click(button("助手在底部"));
  expect(
    screen.getByRole("separator", { name: "调整研究助手高度" }),
  ).toBeTruthy();
  fireEvent.click(button("研究图"));
  expect(
    screen.getByRole("separator", { name: "调整研究助手宽度" }),
  ).toBeTruthy();
  selectWorkPage("保存分析");
  expect(
    screen.getByRole("separator", { name: "调整研究助手高度" }),
  ).toBeTruthy();
  fireEvent.click(button("悬浮研究助手"));
  fireEvent.click(button("暂隐浮窗"));
  expect(screen.queryByRole("complementary", { name: "研究助手" })).toBeNull();
  fireEvent.click(button("恢复浮窗"));
  expect(
    screen
      .getByRole("complementary", { name: "研究助手" })
      .classList.contains("floating"),
  ).toBe(true);
});

it("switches to a single panel on narrow screens without changing the wide dock", () => {
  const width = window.innerWidth;
  render(<View />);
  const draft = screen.getByLabelText("助手草稿");
  fireEvent.click(screen.getByRole("button", { name: "底部固定研究助手" }));
  try {
    window.innerWidth = 390;
    fireEvent(window, new Event("resize"));
    fireEvent.click(screen.getByRole("button", { name: "打开助手" }));
    expect(screen.getByLabelText("助手草稿")).toBe(draft);
    expect(
      screen.getByRole("complementary", { name: "研究助手" }).parentElement
        ?.dataset.placement,
    ).toBe("page");
    fireEvent.click(screen.getByRole("button", { name: "收起助手" }));
  } finally {
    window.innerWidth = width;
    fireEvent(window, new Event("resize"));
  }
  expect(
    screen.getByRole("separator", { name: "调整研究助手高度" }),
  ).toBeTruthy();
});

it.each(["result", "receipt"])(
  "follows one chart once, even if the %s reaches the workbench first",
  async (first) => {
    const task = {
      id: "compare",
      research_id: "r",
      generation: 1,
      status: "running",
      products: [],
      references: [],
      created_at: "2026-10-24T06:00:00Z",
      updated_at: "2026-10-24T06:00:00Z",
    } as unknown as Task;
    state.tasks = [task];
    const scene = () => <View analyses={[codeAnalysis]} />;
    const view = render(scene());
    const publish = () => {
      state.runs = [savedFigure("code-b", "2026-10-24T06:10:00Z")];
    };
    const finish = () => {
      state.tasks = [
        {
          ...task,
          status: "succeeded",
          products: [
            {
              label: "本轮比较",
              target: {
                kind: "code",
                id: "code-b",
                artifact_name: "main.view.json",
              },
            },
          ],
        },
      ];
    };
    if (first === "receipt") finish();
    else publish();
    view.rerender(scene());
    if (first === "result")
      await screen.findByRole("tabpanel", { name: "开放代码分析" });
    const prior = state.resultRequests.get(codeAnalysis.id);
    if (first === "receipt") publish();
    else finish();
    view.rerender(scene());
    await screen.findByRole("tabpanel", { name: "开放代码分析" });
    expect(state.resultRequests.get(codeAnalysis.id)).toMatchObject({
      run_id: "code-b",
      artifact_name: "main.view.json",
    });
    if (first === "result")
      expect(state.resultRequests.get(codeAnalysis.id)).toBe(prior);
    expect(screen.queryByRole("dialog", { name: "研究记录" })).toBeNull();
    expect(screen.queryByRole("button", { name: "查看新结果" })).toBeNull();
  },
);

it("clears a report reminder when the delivered edition is opened by another route", async () => {
  localStorage.setItem("grammosaic:following:r", "paused");
  const task = {
    id:"publishing",research_id:"r",generation:1,status:"running",products:[],references:[],
    created_at:"2026-10-25T06:00:00Z",updated_at:"2026-10-25T06:00:00Z",
  } as unknown as Task;
  state.tasks = [task];
  const view=render(<View/>);
  state.tasks = [{ ...task, status:"succeeded", products:[
    { label:"同名报告", target:{ kind:"report", id:"second" } },
  ]}];
  view.rerender(<View/>);
  const reminder = () => screen.queryByRole("button", {name:"查看新结果"});
  expect(reminder()).toBeTruthy();
  fireEvent.click(screen.getByRole("button",{name:"打开研究报告"}));
  fireEvent.click(await screen.findByRole("button",{name:"读到 first"}));
  expect(reminder()).toBeTruthy();
  fireEvent.click(screen.getByRole("button",{name:"读到 second"}));
  expect(reminder()).toBeNull();
  fireEvent.click(screen.getByRole("button",{name:"读到 first"}));
  expect(reminder()).toBeNull();
});

it("announces an interim figure during independent reading and does not announce it again with the reply", async () => {
  localStorage.setItem("grammosaic:following:r", "paused");
  const task = {
    id: "working",
    research_id: "r",
    generation: 1,
    status: "running",
    products: [],
    references: [],
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
  } as unknown as Task;
  state.tasks = [task];
  const scene = () => (
    <View
      analyses={[firstAnalysis, codeAnalysis]}
      initialContext={{ center: "analysis", active_analysis_id: "a" }}
    />
  );
  const view = render(scene());
  expect(screen.queryByRole("button", { name: "查看新结果" })).toBeNull();
  state.runs = [savedFigure("code-b", new Date().toISOString())];
  view.rerender(scene());
  expect(screen.getByRole("tabpanel", { name: "保存分析" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "查看新结果" }));
  await screen.findByRole("tabpanel", { name: "开放代码分析" });
  state.tasks = [
    {
      ...task,
      status: "succeeded",
      products: [{ label: "比较", target: { kind: "code", id: "code-b" } }],
    },
  ];
  view.rerender(scene());
  expect(screen.queryByRole("button", { name: "查看新结果" })).toBeNull();
  expect(
    screen
      .getByRole("button", { name: "跟随助手" })
      .getAttribute("aria-pressed"),
  ).toBe("false");
});

it("returns from graph changes to the chart and the selected record that opened it", async () => {
  localStorage.setItem("grammosaic:following:r", "paused");
  state.navigationFixture = pathFixture();
  state.runs = [savedFigure("code-b", "2026-10-24T06:00:00Z")];
  const initial = {
    interest: { text: "当时的研究问题" },
    items: [],
    measurements: [],
    analyses: [],
  };
  const catalog = { activities: [], items: [], runs: [], inquiry: initial };
  state.catalog.mockResolvedValue(catalog);
  const task = {
    id: "work",
    research_id: "r",
    generation: 1,
    status: "running",
    products: [],
    references: [],
    created_at: "2026-10-24T06:01:00Z",
    updated_at: "2026-10-24T06:01:00Z",
  } as unknown as Task;
  state.tasks = [task];
  const scene = () => (
    <View
      analyses={[firstAnalysis, codeAnalysis]}
      initialContext={{ center: "overview" }}
    />
  );
  const view = render(scene());
  await screen.findByText("当时的研究问题");
  const reader = openHistory();
  fireEvent.click(reader.getByRole("button", { name: "选择采用原方法" }));
  fireEvent.click(reader.getByRole("button", { name: "打开原代码图" }));
  const chart = await screen.findByRole("tabpanel", { name: "开放代码分析" });
  state.catalog.mockResolvedValue({
    ...catalog,
    inquiry: {
      ...initial,
      analyses: [{ id: "b", title: "新增的比较", tables: [] }],
    },
  });
  state.tasks = [{ ...task, status: "succeeded" }];
  view.rerender(scene());
  fireEvent.click(await screen.findByRole("button", { name: /研究图有更新/ }));
  fireEvent.click(
    within(screen.getByRole("region", { name: "研究图变化" })).getByText(
      "新增的比较",
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "返回主要发现" }));
  expect(screen.getByRole("tabpanel", { name: "开放代码分析" })).toBe(chart);
  fireEvent.click(screen.getByRole("button", { name: "返回研究记录" }));
  expect(
    JSON.parse(screen.getByLabelText("历程当前选择").textContent!).source.id,
  ).toBe("12");
});

it("does not announce an already followed chart when the reader pauses before the final reply", async () => {
  const task = {
    id: "active",
    research_id: "r",
    generation: 1,
    status: "running",
    products: [],
    references: [],
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
  } as unknown as Task;
  state.tasks = [task];
  const scene = () => <View analyses={[codeAnalysis]} />;
  const view = render(scene());
  state.runs = [savedFigure("code-b", new Date().toISOString())];
  view.rerender(scene());
  await screen.findByRole("tabpanel", { name: "开放代码分析" });
  fireEvent.click(screen.getByRole("button", { name: "跟随助手" }));
  expect(screen.queryByRole("button", { name: "查看新结果" })).toBeNull();
  state.tasks = [
    {
      ...task,
      status: "succeeded",
      products: [{ label: "比较", target: { kind: "code", id: "code-b" } }],
    },
  ];
  view.rerender(scene());
  expect(screen.queryByRole("button", { name: "查看新结果" })).toBeNull();
});
