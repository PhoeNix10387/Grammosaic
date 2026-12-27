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
import { material } from "../test/materials";
import {
  useMaterialDesk,
  useMaterialReadings,
  type MaterialQuestion,
} from "./useMaterialDesk";
import { MaterialDesk } from "./MaterialDesk";
import type { TableActions } from "./TableBrowser";
import { WorkspaceNavigation } from "./WorkspaceNavigation";

vi.mock("../shared/ResearchElement", () => ({
  CiteSelection: () => null,
  writeResearchElementsDrag: vi.fn(),
}));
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
  topics = questions, onOpen = vi.fn(),
}: {
  edition?: typeof edited;
  name?: string;
  withMenu?: boolean;
  actions?: TableActions;
  topics?: MaterialQuestion[];
  onOpen?: (id: string) => void;
}) {
  const desk = useMaterialDesk();
  const registered = [{ ...edition, name }, society];
  const readings = useMaterialReadings(
    "study",
    registered,
    topics,
    desk.mode !== "closed",
  );
  const panel = (
    <MaterialDesk
      research="study"
      desk={desk}
      active={topics[0]}
      questions={topics}
      tableActions={actions}
      inputs={actions && { analysisId: "a", questionId: topics[0].id, title: "分析双数" }}
      registered={registered}
      available={registered}
      readings={readings}
      focused={false}
      onEdit={vi.fn()}
      onOpen={onOpen}
      onRead={vi.fn()}
      onExplore={explore}
      onSearch={vi.fn()}
      onAdd={vi.fn()}
    >
      <div>完整目录</div>
    </MaterialDesk>
  );
  if (!withMenu) return panel;
  const idle = () => {};
  return <>
    <WorkspaceNavigation
      title="分析双数" username="Test" active="overview" pages={[]} questions={topics}
      recentPages={{ current: [] }} statusRef={{ current: null }}
      focused={false} historyOpen={false} following={false} assistantOpen={false}
      onFocus={idle} onChoose={idle} onLogout={idle} onSelect={idle} onReport={idle}
      onHistory={idle} onQuestion={idle} onClosePage={idle} onAssistant={idle}
      onDragOver={idle} onDrop={idle} onFollow={idle}
      onResource={kind => desk.full(kind === "all" ? "variables" : kind)}
    />
    {panel}
  </>;
}
function press(name: RegExp | string) {
  fireEvent.click(screen.getByRole("button", { name }));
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
  press("全部材料");
  expect(document.activeElement).toEqual(screen.getByLabelText("返回原工作页"));
  fireEvent.keyDown(document, { key: "Escape" });
  await waitFor(() =>
    expect(document.activeElement).toEqual(
      screen.getByRole("button", { name: /问题材料/ }),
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
});

it("returns focus to the resource menu trigger on Escape and restores the folded panel", async () => {
  savedReadings();
  render(<Desk withMenu />);
  const trigger = screen.getByRole("button", { name: "查找与导入" });
  fireEvent.keyDown(trigger, { key: "ArrowUp" });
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

it("restores the manually opened run and its file actions after viewing the full library", async () => {
  savedReadings();
  const actions: TableActions = {
    research: "study", refresh: "version", canApply: false,
    browse: vi.fn(), open: vi.fn(), apply: vi.fn(),
  };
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
  press("全部材料");
  expect(screen.queryByRole("button", { name: "检查地区分布" })).toBeNull();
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
  press("探索");
  expect(explore).toHaveBeenCalledWith([{ ...edited, name: "重新命名的双数" }]);
  press(/限定范围.*候选.*核对双数/);
  expect(onOpen).toHaveBeenCalledWith("q3");
});
