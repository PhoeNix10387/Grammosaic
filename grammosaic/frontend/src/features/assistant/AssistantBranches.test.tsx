// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Assistant } from "./Assistant";
import { useAssistant } from "./useAssistant";
import { discussionBranch, messageVersions } from "./discussionBranches";
import { request } from "../../shared/api/client";
import type { Study } from "../../shared/study";
import type { Task } from "./taskState";

vi.mock("../../shared/api/client", async importOriginal => ({
  ...await importOriginal<typeof import("../../shared/api/client")>(), request: vi.fn(),
}));
vi.mock("./useResearchActions", () => ({ useResearchActions: () => ({ busy: false }) }));
afterEach(() => { cleanup(); sessionStorage.clear(); vi.resetAllMocks(); });

const study = {
  server: { id: "r", plans: [] }, context: {},
  refresh: async () => {}, flush: async () => {}, snapshot: () => ({ version: 1 }),
} as unknown as Study;

function task(id: string, time: number, fields: Partial<Task> = {}) {
  return {
    id, created_at: String(time), question: id, generation: 1, version: 1,
    research_id: "r", origin: "user", status: "succeeded", references: [],
    result: { text: "回答 " + id, fit_executed: false }, ...fields,
  } as Task;
}

it("cuts nested timelines at each original message and groups edits by source generation", () => {
  const tasks = [
    task("A", 1), task("B", 2), task("C", 3),
    task("B2", 4, { branch_id: "B2", edit_of_task_id: "B", edit_of_generation: 2, edit_of_event_id: 24 }),
    task("D", 5, { branch_id: "B2" }),
    task("B3", 6, { branch_id: "B3", edit_of_task_id: "B2", edit_of_generation: 1, edit_of_event_id: 41 }),
    task("B4", 7, { branch_id: "B4", edit_of_task_id: "B2", edit_of_generation: 2, edit_of_event_id: 44 }),
    task("A2", 8, { branch_id: "A2", edit_of_task_id: "A", edit_of_generation: 1 }),
  ];
  expect(discussionBranch(tasks, "B3").tasks.map(t => t.id)).toEqual(["A", "B", "B3"]);
  expect(discussionBranch(tasks, "B3").eventCutoffs.get("A")).toBe(24);
  expect(discussionBranch(tasks, "A2").tasks.map(t => t.id)).toEqual(["A2"]);
  expect(discussionBranch(tasks, null).tasks.map(t => t.id)).toEqual(["A", "B", "C"]);
  const versions = messageVersions(tasks);
  expect(versions("B3", 1).map(t => t.id)).toEqual(["B", "B2", "B3"]);
  expect(versions("B", 1)).toEqual([]);
  expect(versions("B2", 2).map(t => t.id)).toEqual(["B2", "B4"]);
  expect(discussionBranch(tasks, "B4").eventCutoffs.get("B")).toBe(24);
  expect(discussionBranch(tasks, "B4").eventCutoffs.get("B2")).toBe(44);
});

it("edits an earlier user message in place, retries safely, switches branches and restores selection on reload", async () => {
  const reference = { kind: "literature", work_id: "original" } as const;
  const first = task("原问题", 1, { references: [{ kind: "literature", request: reference, label: "原文献" }] } as Partial<Task>);
  const tasks = [task("开场", 0), first, task("旧追问", 2)];
  const sent: Record<string, unknown>[] = [];
  vi.mocked(request).mockImplementation(async (path, init) => {
    if (path === "/researches/r/tasks") {
      if (init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        sent.push(body);
        if (sent.length === 1) throw Error("请求超时");
        const created = task(body.question, tasks.length + 1, {
          branch_id: body.edit_of_task_id ? body.question : body.branch_id,
          edit_of_task_id: body.edit_of_task_id,
          edit_of_event_id: body.edit_of_task_id ? 12 : undefined,
          edit_of_generation: body.edit_of_task_id ? 1 : undefined,
        });
        tasks.push(created);
        return created;
      }
      return [...tasks];
    }
    if (decodeURIComponent(path).includes("/开场/events"))
      return [{ id: 1, generation: 1, kind: "message", data: { role: "user", source: "user_request", text: "开场", references: [] } }];
    return [];
  });
  function View() {
    const assistance = useAssistant(study);
    return <Assistant study={study} assistance={assistance} openCard={() => {}}
      prompt="普通草稿" setPrompt={() => {}} />;
  }
  let view = render(<View />);
  await screen.findByText("旧追问");
  fireEvent.click(screen.getByText("查看上一轮"));
  fireEvent.click(screen.getByText("查看上一轮"));
  const original = screen.getByText("原问题").closest(".assistant-message") as HTMLElement;
  fireEvent.click(within(original).getByLabelText("编辑消息"));
  expect((screen.getByLabelText("编辑消息内容") as HTMLTextAreaElement).value).toBe("原问题");
  fireEvent.click(screen.getByRole("button", { name: "取消" }));
  expect(sent).toHaveLength(0);
  expect(screen.getByText("回答 旧追问")).toBeTruthy();
  fireEvent.click(within(original).getByLabelText("编辑消息"));
  fireEvent.change(screen.getByLabelText("编辑消息内容"), { target: { value: "新问题" } });
  fireEvent.click(screen.getByRole("button", { name: "重新发送" }));
  await screen.findByText("请求超时");
  expect(screen.getByText("旧追问")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "重新发送" }));
  await screen.findByText("回答 新问题");
  expect(sent[1]).toEqual(sent[0]);
  expect(sent[1]).toMatchObject({ question: "新问题", references: [reference], edit_of_task_id: "原问题" });
  expect(sent[1]).not.toHaveProperty("parent_id");
  expect(screen.queryByText("旧追问")).toBeNull();
  await screen.findByText("开场");
  expect(screen.queryByText("查看上一轮")).toBeNull();
  expect((screen.getByLabelText("助手消息") as HTMLTextAreaElement).value).toBe("普通草稿");
  view.unmount();
  view = render(<View />);
  await screen.findByText("新问题");
  fireEvent.click(screen.getByLabelText("上一个版本"));
  await screen.findByText("旧追问");
  fireEvent.click(screen.getByText("查看上一轮"));
  fireEvent.click(screen.getByLabelText("下一个版本"));
  await screen.findByText("新问题");
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(sent.at(-1)).toMatchObject({ parent_id: "新问题", branch_id: "新问题" }));
  view.unmount();
});

it("renders earlier clarification generations and freezes inherited answers at the edited event", async () => {
  const tasks = [
    task("prefix", 1, { result: { text: "分支后的后台回答", fit_executed: false } }),
    task("original", 2, { generation: 2, first_message_event_id: 21 }),
    task("overlapping", 3, { first_message_event_id: 23 }),
    task("discarded", 4, { first_message_event_id: 27 }),
    task("edited", 5, { branch_id: "edited", edit_of_task_id: "original", edit_of_generation: 2, edit_of_event_id: 24 }),
  ];
  sessionStorage.setItem("grammosaic:discussion-branch:r", "edited");
  const message = (id: number, generation: number, text: string) => ({
    id, generation, kind: "message", data: { role: "user", source: "user_request", text, references: [] },
  });
  const result = (id: number, generation: number, text: string) => ({ id, generation, kind: "result", data: { text } });
  vi.mocked(request).mockImplementation(async path => {
    if (path === "/researches/r/tasks") return tasks;
    if (path.includes("/original/events")) return [
      message(21, 1, "原始问题"), result(22, 1, "需要澄清"),
      message(24, 2, "旧澄清"), result(25, 2, "按旧澄清的回答"),
    ];
    if (path.includes("/prefix/events")) return [
      message(11, 1, "共同问题"), result(12, 1, "共同回答"), result(30, 1, "分支后的后台回答"),
    ];
    if (path.includes("/overlapping/events")) return [
      message(23, 1, "澄清前另开的讨论"), result(26, 1, "编辑点之后才返回的回答"),
    ];
    return [];
  });
  function View() {
    const assistance = useAssistant(study);
    return <Assistant study={study} assistance={assistance} openCard={() => {}} prompt="" setPrompt={() => {}} />;
  }
  render(<View />);
  await screen.findByText("需要澄清");
  expect(screen.getByText("原始问题")).toBeTruthy();
  expect(screen.getByText("澄清前另开的讨论")).toBeTruthy();
  expect(screen.queryByText("编辑点之后才返回的回答")).toBeNull();
  expect(screen.queryByText("discarded")).toBeNull();
  expect(screen.queryByText("旧澄清")).toBeNull();
  expect(screen.queryByText("按旧澄清的回答")).toBeNull();
  expect(screen.getByText("回答 edited")).toBeTruthy();
  fireEvent.click(screen.getByText("查看上一轮"));
  await screen.findByText("共同回答");
  expect(screen.queryByText("分支后的后台回答")).toBeNull();
  fireEvent.click(screen.getByLabelText("上一个版本"));
  await screen.findByText("回答 discarded");
  fireEvent.click(screen.getByText("查看上一轮"));
  fireEvent.click(screen.getByText("查看上一轮"));
  await screen.findByText("旧澄清");
  expect(screen.queryByText("回答 edited")).toBeNull();
  expect(screen.getByLabelText("下一个版本")).toBeTruthy();
});

it("resets quoted parents and inline editors when opening a product's source conversation", async () => {
  const original = task("original", 1, { generation: 2, first_message_event_id: 8 });
  const edited = task("edited", 2, {
    branch_id: "edited", edit_of_task_id: original.id, edit_of_generation: 2, edit_of_event_id: 12,
    first_message_event_id: 19,
  });
  const sent: Record<string, unknown>[] = [];
  sessionStorage.setItem("grammosaic:discussion-branch:r", edited.id);
  vi.mocked(request).mockImplementation(async (path, init) => {
    if (init?.method === "POST") {
      sent.push(JSON.parse(String(init.body)));
      return task("follow-up", 3);
    }
    return path === "/researches/r/tasks" ? [original, edited] : [];
  });
  function View({ target }: { target?: { id: string } }) {
    const assistance = useAssistant(study);
    return <Assistant study={study} assistance={assistance} openCard={() => {}} requestedTask={target}
      prompt="我的追问" setPrompt={() => {}} />;
  }
  const ui = render(<View />);
  await screen.findByText("回答 edited");
  // The source task is already present with an event cutoff on the edited branch.
  // Opening its product must take us to the complete source, including its own branch.
  fireEvent.click(screen.getByLabelText("编辑消息"));
  fireEvent.change(screen.getByLabelText("编辑消息内容"), { target: { value: "修改草稿" } });
  ui.rerender(<View target={{ id: original.id }} />);
  await screen.findByText("回答 original");
  expect(sessionStorage.getItem("grammosaic:discussion-branch:r")).toBeNull();
  ui.rerender(<View target={{ id: edited.id }} />);
  await screen.findByText("回答 edited");
  expect(screen.queryByLabelText("编辑消息内容")).toBeNull();
  fireEvent.click(screen.getByLabelText("从这里继续讨论"));
  expect(screen.getByText("接续所选消息")).toBeTruthy();
  ui.rerender(<View target={{ id: original.id }} />);
  await screen.findByText("回答 original");
  expect(screen.queryByText("接续所选消息")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "发送" }));
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toMatchObject({ parent_id: original.id });
  expect(sent[0].branch_id).toBeUndefined();
});

it("recovers an accepted edit after a lost response using its operation ID", async () => {
  const original = task("old", 1);
  const other = task("other", 2, { edit_of_task_id: "old", branch_id: "other" });
  const mine = task("mine", 3, { edit_of_task_id: "old", branch_id: "mine" });
  let operation: string | undefined;
  vi.mocked(request).mockImplementation(async (path, init) => {
    if (init?.method === "POST") {
      operation = JSON.parse(String(init.body)).operation_id;
      throw Error("连接中断");
    }
    if (path === "/researches/r/tasks") return operation ? [original, other, mine] : [original, other];
    const received = path.includes("/mine/") ? operation : "different";
    return [{ kind: "message", data: { role: "user", source: "user_request", text: "同一措辞", operation_id: received } }];
  });
  const { result } = renderHook(() => useAssistant(study));
  await waitFor(() => expect(result.current.tasks).toHaveLength(1));
  await act(async () => { await expect(result.current.send("同一措辞", { editOfTaskId: "old" })).rejects.toThrow(); });
  await waitFor(() => expect(result.current.branchId).toBe("mine"));
  expect(result.current.acceptedMessage).toMatchObject({ editOfTaskId: "old", taskId: "mine" });
  expect(result.current.error).toBe("");
});
