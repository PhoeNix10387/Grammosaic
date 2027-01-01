// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { request } from "../../shared/api/client";
import { AssistantOperationHistory } from "./AssistantActivity";
import type { Event, Task } from "./taskState";

vi.mock("../../shared/api/client", async importOriginal => ({
  ...await importOriginal<typeof import("../../shared/api/client")>(), request: vi.fn(),
}));

const task = { id: "task one", research_id: "study", generation: 1, status: "succeeded" } as Task;
const events: Event[] = ["result:first", "result:second", "result:failed"].map((result_ref, index) => ({
  id: index + 1, generation: 1, at: "2026-12-10T10:00:00Z", kind: "tool_completed",
  data: { tool: "research.review", result_ref, status: index === 2 ? "error" : "ok" },
}));
const script = "import csv\nprint(len(list(csv.reader(open('/work/files/S1.csv')))))\n";
const finding = (text: string) => [{ text, sources: ["S2", "S1"] }];
function receipt(ref: string, question: string, research_id = task.research_id) {
  return {
    tool: "research.review", result_ref: ref, status: "ok", research_id,
    input: { argument: "全部相同", conditions: "同一抽样单位" },
    data: { value: {
      question, review_id: "private-review", sources: [
        { id: "S1", tool: "research.files", scope: { kind: "selected_rows", row_indices: [0, 3] },
          original_ref: "private-ref", file_id: "private-file", path: "private-source" },
        { id: "S2", tool: "code.read", scope: { kind: "script_lines", line_start: 3, line_end: 5 },
          truncated: true, shown_characters: 15, total_characters: 23, same_original_bytes_as: "S1" },
      ],
      assessment: { kind: "assessment", support: finding("第一组一致"), counterexamples: finding("第二组相反"),
        undetermined: finding("影响方向不明"), limitations: finding("仅有两组") },
      calculation: { script, language: "python", status: "failed", returncode: 1,
        stdout: "3\n", stderr: "error", stdout_truncated: true, stderr_truncated: true,
        inputs: [{ path: "private-input" }] },
    } },
  };
}
const mock = vi.mocked(request);
const originalClipboard = Object.getOwnPropertyDescriptor(navigator, "clipboard");
afterEach(() => {
  cleanup();
  mock.mockReset();
  if (originalClipboard) Object.defineProperty(navigator, "clipboard", originalClipboard);
  else Reflect.deleteProperty(navigator, "clipboard");
});
function history(current = task) {
  return <AssistantOperationHistory task={current} events={events} />;
}

it("opens just one receipt, keeps its dissent and copies the saved script and bounded output", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
  mock.mockResolvedValue(receipt("result:second", "第二项争点"));
  const view = render(history());
  fireEvent.click(screen.getByText("研究与复核操作"));
  const buttons = screen.getAllByRole("button", { name: /查看复核/ });
  expect(buttons).toHaveLength(2);
  expect(mock).not.toHaveBeenCalled();
  fireEvent.click(buttons[1]);
  await screen.findByText(/第二项争点/);
  expect(mock).toHaveBeenCalledExactlyOnceWith(
    "/researches/study/tasks/task%20one/artifacts/result%3Asecond", expect.objectContaining({ signal: expect.anything() }),
  );
  const text = view.container.textContent;
  expect(text).toContain("待检验的论证　全部相同");
  expect(text).toContain("反例　第二组相反（材料 2、1）");
  expect(text).toContain("尚不能判断　影响方向不明");
  expect(text).toContain("局限　仅有两组");
  expect(text).toContain("第 1、4 条数据");
  expect(text).toContain("第 3–5 行，阅读文本已截断，展示 15 / 23 字符，与材料 1 的原件内容相同");
  expect(text).toContain("单独复算失败（Python），退出码 1");
  expect(text).not.toMatch(/private|result:|code\.read|research\.files/);
  expect(screen.getAllByText(/已截断，仅保留部分内容/)).toHaveLength(2);
  for (const label of ["复算程序", "标准输出", "错误输出", "复核意见"])
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "复制" + label })));
  expect(writeText.mock.calls.map(([value]) => value)).toEqual([
    script, "3\n", "error", expect.stringContaining("不增加独立观测，也不代表已采纳"),
  ]);
});

it("keeps parallel readings separate and ignores a late response after switching study", async () => {
  let finish!: (value: unknown) => void;
  mock.mockReturnValueOnce(new Promise(resolve => { finish = resolve; }))
    .mockResolvedValueOnce(receipt("result:second", "前研究的第二项"))
    .mockResolvedValueOnce(receipt("result:first", "新研究的第一项", "new"));
  const view = render(history());
  fireEvent.click(screen.getByText("研究与复核操作"));
  for (const button of screen.getAllByRole("button", { name: /查看复核/ })) fireEvent.click(button);
  await screen.findByText(/前研究的第二项/);
  expect(screen.getByText(/正在读取复核详情/)).toBeTruthy();
  view.rerender(history({ ...task, research_id: "new" }));
  expect(view.container.textContent).not.toContain("前研究");
  expect(mock.mock.calls[0][1]?.signal?.aborted).toBe(true);
  fireEvent.click(screen.getAllByRole("button", { name: /查看复核/ })[0]);
  await screen.findByText(/新研究的第一项/);
  await act(async () => finish(receipt("result:first", "前研究的第一项")));
  expect(view.container.textContent).not.toContain("前研究");
  expect(mock.mock.calls[2][0]).toContain("/researches/new/");
});

it("rejects mismatched references and retries a saved opinion without a calculation", async () => {
  const ok = receipt("result:first", "正确记录");
  mock.mockResolvedValueOnce(receipt("result:second", "错误记录"))
    .mockResolvedValueOnce({ ...ok, data: { value: { ...ok.data.value, calculation: null } } });
  const view = render(history());
  fireEvent.click(screen.getByText("研究与复核操作"));
  fireEvent.click(screen.getAllByRole("button", { name: /查看复核/ })[0]);
  await screen.findByRole("alert");
  expect(view.container.textContent).not.toContain("错误记录");
  fireEvent.click(screen.getByRole("button", { name: "重试读取" }));
  await screen.findByText(/正确记录/);
  expect(view.container.textContent).not.toMatch(/复算程序|退出码/);
});
