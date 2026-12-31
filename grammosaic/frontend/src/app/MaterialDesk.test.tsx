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
import * as client from "../shared/api/client";
import type { components } from "../shared/api/generated";
import { workspaceApi } from "../shared/api/workspace";
import { filesApi } from "../shared/api/files";
import { MaterialUpload, useFileUpload } from "../features/files/FileUpload";
import type { Study } from "../shared/study";
import {
  readResearchElementsDrop,
  RESEARCH_ATTACHMENT_EVENT,
} from "../shared/ResearchElement";
import { material } from "../test/materials";
import {
  useMaterialDesk,
  useMaterialReadings,
  type MaterialQuestion,
} from "./useMaterialDesk";
import { MaterialDesk } from "./MaterialDesk";
import type { DeskEvidenceProps } from "./DeskEvidence";
import type { SavedSample } from "./tableInputs";
import type { TableActions } from "./TableBrowser";
import { WorkspaceNavigation } from "./WorkspaceNavigation";

function dragPayload(element: Element) {
  const values = new Map<string, string>();
  const setData = vi.fn((type: string, value: string) => values.set(type, value));
  fireEvent.dragStart(element, { dataTransfer: { setData } });
  expect(setData).toHaveBeenCalledTimes(1);
  return readResearchElementsDrop({
    types: [...values.keys()], getData: type => values.get(type) ?? "",
  });
}
afterEach(() => {
  cleanup();
  explore.mockClear();
  vi.restoreAllMocks();
});

const a = material({ id: "grambank:GB043", sha256: "v1" }, "名词双数");
const b = material({ id: "dplace:EA076", sha256: "v1" }, "动产继承");
const original = { ...a, adoption: { id: a.id, digest: "then" } };
const edited = { ...a, adoption: { id: a.id, digest: "now" } };
const society = { ...b, adoption: { id: b.id, digest: "other" } };
const questions: MaterialQuestion[] = [
  {
    id: "q1",
    text: "语言与社会",
    uses: [
      { adoption: original.adoption, purpose: "语言侧", role: "adopted" },
      { adoption: society.adoption, purpose: "社会侧", role: "adopted" },
    ],
  },
  {
    id: "q2",
    text: "另一题",
    uses: [
      { adoption: original.adoption, purpose: "另一用途", role: "alternative" },
    ],
  },
];

const explore = vi.fn();
function Desk({
  edition = edited, name = edition.name, withMenu = false, actions,
  topics = questions, onOpen = vi.fn(), evidence, more = [],
  onRead = vi.fn(), onExploreCurrent = vi.fn(),
}: {
  edition?: typeof edited;
  name?: string;
  withMenu?: boolean;
  actions?: TableActions;
  evidence?: DeskEvidenceProps;
  more?: (typeof a)[];
  topics?: MaterialQuestion[];
  onOpen?: (id: string) => void;
  onRead?: (item: typeof a) => void;
  onExploreCurrent?: (ids: string[]) => void;
}) {
  const desk = useMaterialDesk();
  const registered = [{ ...edition, name }, society, ...more];
  const readings = useMaterialReadings(
    "study",
    registered,
    topics,
    desk.mode !== "closed", [], desk.located,
  );
  const study = {
    server: { id: "study", materials: registered, products: [], exclusions: [], bag: [] },
    draft: { question: "分析双数" },
    flush: async () => {},
    refresh: async () => {},
  } as unknown as Study;
  const upload = useFileUpload(study, { onPick: () => desk.openLibrary("files") });
  const panel = (
    <MaterialDesk
      research="study"
      desk={desk}
      active={topics[0]}
      questions={topics}
      tableActions={actions}
      evidence={evidence}
      inputs={actions && topics.length ? { analysisId: "a", questionId: topics[0].id, title: "分析双数" } : undefined}
      registered={registered}
      available={registered}
      readings={readings}
      focused={false}
      onEdit={vi.fn()}
      onOpen={onOpen}
      onRead={onRead}
      onExplore={explore}
      onSearch={vi.fn()}
      onAdd={vi.fn()}
      library={{ study, cards: [], onExplore: onExploreCurrent }}
    />
  );
  if (!withMenu) return panel;
  const idle = () => {};
  return <>
    {upload.picker}
    <WorkspaceNavigation
      title="分析双数" username="Test" active="overview" pages={[]} questions={topics}
      statusRef={{ current: null }}
      focused={false} historyOpen={false} following={false} assistantOpen={false}
      onRename={idle} onFocus={idle} onChoose={idle} onLogout={idle} onSelect={idle} onReport={idle}
      onHistory={idle} onQuestion={idle} onClosePage={idle} onAssistant={idle}
      onDragOver={idle} onDrop={idle} onFollow={idle}
      uploading={upload.busy}
      onResource={kind => kind === "upload" ? upload.choose() : desk.openLibrary(kind === "all" ? "variables" : kind)}
    />
    <MaterialUpload.Provider value={upload}>{panel}</MaterialUpload.Provider>
  </>;
}
function press(name: RegExp | string) {
  fireEvent.click(screen.getByRole("button", { name }));
}
function allMaterials() {
  press("查找与导入");
  fireEvent.click(screen.getByRole("menuitem", { name: "全部材料" }));
}
function tables(): TableActions {
  return {
    research: "study", refresh: "version", canApply: false,
    browse: vi.fn(), open: vi.fn(), apply: vi.fn(),
  };
}
function savedReadings() {
  return vi
    .spyOn(workspaceApi, "materialReadings")
    .mockResolvedValue(
      [original, edited, society].map((material) => ({
        material,
        interpretation: "source",
        source_declaration: true,
      })),
    );
}
it("distinguishes a question with a linked analysis from a question with an explicit measurement", async () => {
  savedReadings();
  const topic = { ...questions[0], uses: [] };
  const view = render(<Desk topics={[{ ...topic, hasAnalyses: true }]} />);
  press(/问题材料/);
  expect(await screen.findByText(/本题未单独指定测量。打开图中的分析/)).toBeTruthy();
  view.rerender(<Desk topics={[topic]} />);
  expect(screen.queryByText(/打开图中的分析/)).toBeNull();
  expect(screen.getByText(/本题未单独指定测量/)).toBeTruthy();
});
it("resolves shared versions once, explores the retained input and restores the panel on Escape", async () => {
  const get = savedReadings();
  const { rerender } = render(<Desk />);
  expect(get).not.toHaveBeenCalled();
  press(/问题材料/);
  await screen.findByText(/保留版/);
  expect(get.mock.calls[0][1]).toHaveLength(3);
  rerender(<Desk name="新显示名" />);
  press("一起探索");
  expect(explore).toHaveBeenCalledWith([
    { ...original, name: "新显示名" },
    society,
  ]);
  expect(get).toHaveBeenCalledTimes(1);
  press("展开");
  expect(screen.getByText(/保留版/)).toBeTruthy();
  press("一起探索");
  expect(explore).toHaveBeenLastCalledWith([{ ...original, name: "新显示名" }, society]);
  expect(get).toHaveBeenCalledTimes(1);
  expect(document.activeElement).toEqual(screen.getByLabelText("返回原工作页"));
  fireEvent.keyDown(document, { key: "Escape" });
  await waitFor(() =>
    expect(document.activeElement).toEqual(
      screen.getByRole("button", { name: "展开" }),
    ),
  );
  expect(screen.getByText(/保留版/)).toBeTruthy();
});
it("does not silently fall back to a newer interpretation when the retained one cannot be opened", async () => {
  vi.spyOn(workspaceApi, "materialReadings")
    .mockRejectedValueOnce(new Error("暂时离线"))
    .mockResolvedValueOnce([]);
  render(<Desk />);
  press(/问题材料/);
  await screen.findByRole("alert");
  press("重试");
  await screen.findByText(/所选版本不可读/);
  expect(screen.queryByRole("button", { name: "一起探索" })).toBeNull();
  press("展开");
  expect(screen.getByText(/所选版本不可读/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "一起探索" })).toBeNull();
});

it("keeps the exact shared sample, filter and reader through both routes without reading the table directory twice", async () => {
  savedReadings();
  const actions = tables();
  const saved: SavedSample = {
    sample_ref: "word-order", unit: "original_language", count: 1028, counterfactual: false,
    language_count: 1028, society_count: 0, matching: null,
    columns: [
      { id: "word", measurement_id: "wals:81A", name: "基本语序", unit: "language" },
      { id: "adposition", measurement_id: "wals:85A", name: "介词位置", unit: "language" },
    ],
  };
  const read = vi.spyOn(client, "request").mockResolvedValue({ samples: [
    saved, { ...saved, sample_ref: "adposition", count: 1078, language_count: 1078, columns: saved.columns.slice(1) },
  ] });
  render(<Desk topics={[]} actions={actions} withMenu />);
  press(/研究材料/);
  press("配对与表");
  press("共同样本");
  const field = await screen.findByLabelText("查找表中测量");
  expect(screen.getByRole("button", { name: "查看测量" }).hasAttribute("aria-pressed")).toBe(false);
  fireEvent.change(field, { target: { value: "81A" } });
  const original = await screen.findByRole("button", { name: "WALS 81A × WALS 85A" });
  const sameSample = () => {
    expect(screen.getByRole("button", { name: "共同样本", pressed: true })).toBeTruthy();
    expect(screen.getByLabelText("查找表中测量")).toHaveProperty("value", "81A");
    expect(screen.getByRole("button", { name: "WALS 81A × WALS 85A" })).toBe(original);
    expect(screen.getByText("WALS 81A × WALS 85A")).toBeTruthy();
    expect(screen.getByText((1028).toLocaleString() + " 种语言")).toBeTruthy();
  };
  press("展开");
  sameSample();
  expect(screen.queryByRole("button", { name: "查看原表" })).toBeNull();
  press("WALS 81A × WALS 85A");
  expect(actions.open).toHaveBeenCalledWith(saved, false);
  allMaterials();
  expect(screen.getByRole("tab", { name: /变量/, selected: true })).toBeTruthy();
  fireEvent.click(screen.getByRole("tab", { name: "数据表" }));
  sameSample();
  press("返回材料视图");
  sameSample();
  press("返回原工作页");
  sameSample();
  expect(read).toHaveBeenCalledTimes(1);
});

it("keeps both a submitted observation page and an unsubmitted search across changes of size", async () => {
  savedReadings();
  const read = vi.spyOn(client, "request").mockImplementation(async (path, config) => {
    if (path.endsWith("/tables")) return { samples: [] };
    const body = JSON.parse(String(config?.body));
    return { items: [], next_offset: body.offset ? null : 20, total: 21 };
  });
  render(<Desk topics={[]} actions={tables()} withMenu />);
  press(/研究材料/);
  press("配对与表");
  press("多行观察");
  const search = await screen.findByLabelText("查找已保存的编码表");
  fireEvent.change(search, { target: { value: "双数" } });
  press("查找");
  fireEvent.click(await screen.findByRole("button", { name: "下一页" }));
  await screen.findByRole("button", { name: "上一页" });
  expect(JSON.parse(String(read.mock.calls.at(-1)?.[1]?.body))).toMatchObject({ query: "双数", offset: 20 });
  fireEvent.change(search, { target: { value: "名词双数" } });
  const count = read.mock.calls.length;
  press("展开");
  allMaterials();
  press("返回材料视图");
  press("返回原工作页");
  expect(screen.getByLabelText("查找已保存的编码表")).toBe(search);
  expect(search).toHaveProperty("value", "名词双数");
  expect(screen.getByRole("button", { name: "上一页" })).toBeTruthy();
  expect(read).toHaveBeenCalledTimes(count);
});

it("retains the expanded evidence list even when opened directly from the closed desk", async () => {
  savedReadings();
  const source = { title: "判断依据", target: { kind: "report" as const, id: "report1" } };
  const trace = vi.spyOn(client, "request").mockResolvedValue({
    ...source,
    inputs: Array.from({length: 6}, (_, i) => ({
      label: "判断", role: "cited", detail: "原始材料 " + i, target: { kind: "code", id: "run" + i },
    })),
  });
  render(<Desk evidence={{ source, inspect: vi.fn() }} />);
  press("展开");
  expect(await screen.findByRole("button", { name: "查看其余 2 项" })).toBeTruthy();
  press("返回原工作页");
  expect(screen.getByRole("button", {name: "判断依据", expanded: false})).toBeTruthy();
  press("判断依据");
  fireEvent.click(await screen.findByRole("button", { name: "查看其余 2 项" }));
  const last = screen.getByRole("button", { name: /原始材料 5/ });
  const count = trace.mock.calls.length;
  press("展开");
  expect(screen.getByRole("button", { name: /原始材料 5/ })).toBe(last);
  press("返回原工作页");
  expect(screen.getByRole("button", { name: /原始材料 5/ })).toBe(last);
  expect(trace).toHaveBeenCalledTimes(count);
});

it("returns focus to the resource menu trigger on Escape and restores the folded panel", async () => {
  savedReadings();
  render(<Desk withMenu />);
  const trigger = screen.getByRole("button", { name: "查找与导入" });
  fireEvent.keyDown(trigger, { key: "ArrowUp" });
  const last = screen.getByRole("menuitem", { name: "研究笔记" });
  expect(document.activeElement).toBe(last);
  fireEvent.keyDown(last, { key: "ArrowUp" });
  fireEvent.keyDown(document.activeElement!, { key: "ArrowUp" });
  const item = screen.getByRole("menuitem", { name: "全部材料" });
  expect(document.activeElement).toBe(item);
  fireEvent.click(item);
  const back = await screen.findByRole("button", { name: "返回原工作页" });
  expect(document.activeElement).toBe(back);
  fireEvent.keyDown(back, { key: "Escape" });
  expect(screen.queryByRole("region", { name: "全部材料" })).toBeNull();
  expect(document.activeElement).toBe(trigger);
  expect(screen.getByRole("button", { name: /问题材料/, expanded: false })).toBeTruthy();
});

it("uses one study picker and only navigates on selection, preserving pending work across cancellations", async () => {
  savedReadings();
  render(<Desk withMenu />);
  const picker = screen.getByLabelText("选择研究文件") as HTMLInputElement;
  const choose = vi.spyOn(picker, "click");
  const requestFile = () => {
    press("查找与导入");
    fireEvent.click(screen.getByRole("menuitem", { name: "上传文件" }));
  };
  const select = (...files: File[]) => fireEvent.change(picker, { target: { files } });
  const post = vi.spyOn(filesApi, "uploadArchive").mockRejectedValue(new Error("传输中断"));
  requestFile();
  expect(choose).toHaveBeenCalledTimes(1);
  expect(picker.accept).toContain(".zip");
  select();
  expect(screen.queryByRole("region", { name: "全部材料" })).toBeNull();
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "查找与导入" }));

  requestFile();
  const file = new File(["archive"], "复核资料.zip");
  select(file);
  expect(screen.getByRole("tab", { name: /文件/, selected: true })).toBeTruthy();
  expect(screen.getByLabelText("文件用途")).toHaveProperty("value", "auto");
  fireEvent.change(screen.getByLabelText("文件用途"), { target: { value: "data" } });
  press("更换文件");
  select();
  expect(choose).toHaveBeenCalledTimes(3);
  expect(screen.getByLabelText("文件用途")).toHaveProperty("value", "data");
  expect(post).not.toHaveBeenCalled();
  press("导入压缩包");
  await screen.findByText("传输中断");
  select();
  expect(screen.getByText("传输中断")).toBeTruthy();
  press("返回原工作页");
  allMaterials();
  fireEvent.click(screen.getByRole("tab", { name: /文件/ }));
  expect(screen.getByLabelText("文件用途")).toHaveProperty("value", "data");
  press("导入压缩包");
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1]).toEqual(["study", file, "data", post.mock.calls[0][3]]);
  await screen.findByText("传输中断");
  press("取消");
  requestFile();
  select(file);
  expect(screen.getByLabelText("文件用途")).toHaveProperty("value", "auto");
  expect(screen.queryByText("传输中断")).toBeNull();
  expect(post).toHaveBeenCalledTimes(2);
});

it("opens the row version by name and keeps selection and exploration scope independent", async () => {
  savedReadings();
  const onRead = vi.fn(), onExploreCurrent = vi.fn();
  render(<Desk withMenu onRead={onRead} onExploreCurrent={onExploreCurrent} />);
  press(/问题材料/);
  await screen.findByText(/保留版/);
  press(edited.name);
  expect(onRead).toHaveBeenLastCalledWith(original);
  const row = () => within(screen.getByRole("button", { name: edited.name }).closest("article")!);
  fireEvent.click(row().getByRole("button", { name: "探索这个版本" }));
  expect(explore).toHaveBeenCalledWith([original]);
  press("查看全研究");
  const box = () => screen.getByRole("checkbox", { name: "选择 " + edited.name });
  expect(document.getElementById(box().getAttribute("aria-describedby")!)?.textContent).toContain("全部语系");
  press(edited.name);
  expect(onRead).toHaveBeenLastCalledWith(edited);
  expect(box()).toHaveProperty("checked", false);
  fireEvent.click(box());
  fireEvent.click(row().getByRole("button", { name: "探索" }));
  expect(onExploreCurrent).toHaveBeenCalledWith([edited.id]);
  press("展开");
  press(society.name);
  expect(onRead).toHaveBeenLastCalledWith(society);
  expect(box()).toHaveProperty("checked", true);
  fireEvent.keyDown(box(), { key: "Escape" });
  expect(screen.getByRole("button", { name: "展开" })).toBeTruthy();
  allMaterials();
  press(edited.name);
  expect(onRead).toHaveBeenLastCalledWith(edited);
  expect(box()).toHaveProperty("checked", true);
  expect(screen.getByRole("checkbox", { name: "选择 " + society.name })).toHaveProperty("checked", false);
  press("探索所选：" + edited.name);
  expect(onExploreCurrent.mock.calls).toEqual([[[edited.id]], [[edited.id]]]);
  expect(explore).toHaveBeenCalledTimes(1);
});

it("shares group, multi-selection and the exact drag payload without changing the question scope", async () => {
  savedReadings();
  render(<Desk withMenu />);
  press(/问题材料/);
  await screen.findByText(/保留版/);
  press("查看全研究");
  const select = (name: string) => screen.getByRole("checkbox", { name: "选择 " + name });
  const drag = () => {
    const row = select(edited.name).closest("article, li")!;
    expect(dragPayload(row)?.references).toMatchObject([
      { material_id: edited.id, adoption_digest: "now" },
      { material_id: society.id, adoption_digest: "other" },
    ]);
  };
  fireEvent.click(select(edited.name));
  fireEvent.click(select(society.name));
  drag();
  press("展开");
  expect(screen.getByRole("button", { name: "回到当前问题" })).toBeTruthy();
  drag();
  allMaterials();
  drag();
  const input = screen.getByLabelText("查找本研究变量");
  fireEvent.change(input, { target: { value: "GB043" } });
  press("返回材料视图");
  press("返回原工作页");
  expect(screen.getByLabelText("查找本研究变量")).toHaveProperty("value", "GB043");
  expect(select(edited.name)).toHaveProperty("checked", true);
  expect(screen.getByText(/含 1 项未显示/)).toBeTruthy();
  drag();
  const row = select(edited.name).closest("article")!;
  const singleAsk = within(row).getByRole("button", { name: "就此提问" });
  const single = dragPayload(singleAsk);
  expect(single?.selectionLabel).toBe(edited.name);
  expect(single?.references).toEqual(dragPayload(row)?.references.slice(0, 1));
  const attach = vi.fn();
  singleAsk.addEventListener(RESEARCH_ATTACHMENT_EVENT, attach);
  fireEvent.click(singleAsk);
  expect(attach.mock.calls[0][0].detail).toEqual({ ...single, intent: "ask" });
  const footer = within(screen.getByRole("contentinfo", { name: "所选材料操作" }));
  expect(dragPayload(footer.getByRole("button", { name: "就所选提问" }))).toEqual(dragPayload(row));
  press("回到当前问题");
  expect(screen.getByText(/保留版/)).toBeTruthy();
  press("一起探索");
  expect(explore).toHaveBeenLastCalledWith([original, society]);
});

it("keeps the desk offset across page-size changes, but never restores it for a different filter", async () => {
  savedReadings();
  const more = Array.from({ length: 34 }, (_, i) =>
    material({ id: "wals:" + (i + 1) + "A", sha256: "v" + i }, "材料 " + i)
  );
  render(<Desk topics={[]} withMenu more={more} />);
  press(/研究材料/);
  press("变量下一页");
  const first = screen.getAllByRole("checkbox")[0];
  press("全部");
  expect(screen.getAllByRole("checkbox")[0]).toBe(first);
  const list = screen.getByLabelText("查找本研究变量").closest<HTMLElement>(".bag-tab-content")!;
  list.scrollTop = 235;
  fireEvent.scroll(list);
  allMaterials();
  list.scrollTop = 0;
  press("返回原工作页");
  expect(list.scrollTop).toBe(235);
  press("展开");
  press("语言");
  expect(list.scrollTop).toBe(0);
  press("返回原工作页");
  expect(list.scrollTop).toBe(0);
  expect(screen.getByRole("button", { name: "语言", pressed: true })).toBeTruthy();
});

it("restores the manually opened run and its file actions when enlarging the current reader", async () => {
  savedReadings();
  const actions = tables();
  const links: components["schemas"]["SampleLinks"] = {
    analyses: [{
      analysis_id: "a", title: "分析双数", attached_refs: [],
      questions: [{
        question_id: "q1", text: questions[0].text, purpose: "检查地区分布",
        table: { run_id: "base", artifact_name: "counts.csv" },
      }],
    }],
    runs: ["base", "check"].map(run_id => ({
      run_id, analysis_id: "a", title: run_id === "base" ? "初算" : "重分权重",
      status: "succeeded", inputs: [],
      materials: [{
        title: original.name, name: "dual", adoption: original.adoption,
        outputs: [{ name: "counts.csv" }],
      }],
    })),
  };
  const read = vi.spyOn(client, "request").mockImplementation(async path =>
    path.endsWith("/materials/uses") ? links : { samples: [] },
  );
  render(<Desk actions={actions} />);
  press("分析用表");
  const check = await screen.findByText("重分权重");
  expect(check.closest("details")?.open).toBe(false);
  fireEvent.click(check);
  press("展开");
  expect(screen.getByRole("button", { name: "检查地区分布" })).toBeTruthy();
  expect(screen.getByText("重分权重")).toBe(check);
  expect(check.closest("details")?.open).toBe(true);
  press("返回原工作页");
  expect(screen.getByRole("button", { name: "分析用表", expanded: true })).toBeTruthy();
  expect(screen.getByRole("button", { name: "检查地区分布" })).toBeTruthy();
  const reopened = screen.getByText("重分权重").closest("details")!;
  expect(reopened.open).toBe(true);
  fireEvent.click(within(reopened).getByRole("button", { name: /counts\.csv/ }));
  expect(actions.browse).toHaveBeenCalledWith({ kind: "run", id: "check", artifact: "counts.csv" });
  expect(read).toHaveBeenCalledTimes(2);
  expect(actions.apply).not.toHaveBeenCalled();
});

it("updates the located name without replacing the selected adoption or mixing up question roles", async () => {
  const read = savedReadings();
  const onOpen = vi.fn();
  const topics: MaterialQuestion[] = [...questions, {
    id: "q3", text: "限定范围",
    uses: [{ adoption: edited.adoption, role: "candidate", purpose: "核对双数" }],
  }];
  const view = render(<Desk topics={topics} onOpen={onOpen} />);
  press(/问题材料/);
  await screen.findByText(/保留版/);
  press("查看全研究");
  const row = screen.getByRole("button", { name: edited.name }).closest("article")!;
  fireEvent.click(within(row).getByRole("button", { name: "查看用途" }));
  view.rerender(<Desk topics={topics} name="重新命名的双数" onOpen={onOpen} />);
  expect(screen.getByRole("button", { name: "重新命名的双数" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: edited.name })).toBeNull();
  expect(read).toHaveBeenCalledTimes(1);
  view.rerender(<Desk topics={topics} edition={original} name="重新命名的双数" onOpen={onOpen} />);
  await screen.findByText(/保留版/);
  expect(screen.getByRole("button", { name: /语言与社会/ }).textContent).toMatch(/版本不同.*语言侧/);
  expect(screen.getByRole("button", { name: /另一题/ }).textContent).toMatch(/版本不同.*另一用途/);
  press("探索这个版本");
  expect(explore).toHaveBeenCalledWith([{ ...edited, name: "重新命名的双数" }]);
  press(/限定范围.*候选.*核对双数/);
  expect(onOpen).toHaveBeenCalledWith("q3");
});
