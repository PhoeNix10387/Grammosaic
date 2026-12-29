// @vitest-environment jsdom
import { useState } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ResearchPicker } from "./ResearchPicker";
import { ApiError } from "../shared/api/client";
import type { ResearchSummary } from "../shared/api/client";

const originalShowModal = Object.getOwnPropertyDescriptor(
  HTMLDialogElement.prototype,
  "showModal",
);
const originalClose = Object.getOwnPropertyDescriptor(
  HTMLDialogElement.prototype,
  "close",
);
beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.setAttribute("open", "");
      this.querySelector<HTMLElement>("button,input,textarea")?.focus();
    },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.removeAttribute("open");
    },
  });
});
afterEach(() => {
  cleanup();
  if (originalShowModal)
    Object.defineProperty(
      HTMLDialogElement.prototype,
      "showModal",
      originalShowModal,
    );
  else Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal");
  if (originalClose)
    Object.defineProperty(HTMLDialogElement.prototype, "close", originalClose);
  else Reflect.deleteProperty(HTMLDialogElement.prototype, "close");
});
const studies = Array.from(
  { length: 6 },
  (_, index) =>
    ({
      id: `synthetic-${index}`,
      title: `Relationship question ${index}`,
      updated_at: "2026-10-08",
      version: index + 1,
      available: true,
      unavailable_reason: null,
    }) as ResearchSummary,
);
const defaults = () => ({
  items: studies,
  select: vi.fn().mockResolvedValue(undefined),
  create: vi.fn().mockResolvedValue(undefined),
  close: vi.fn(),
  busy: false,
});
function cancelDialog(dialog: HTMLElement) {
  const cancel = new Event("cancel", { cancelable: true, bubbles: true });
  fireEvent(dialog, cancel);
  return cancel;
}
it("lets a writer return to the current study without reloading or copying an unsent question", () => {
  const props = defaults();
  const view = render(<ResearchPicker {...props} currentId={studies[0].id} unsentMessage />);
  fireEvent.click(screen.getByRole("button", { name: "返回继续写" }));
  fireEvent.click(screen.getByRole("button", { name: /Relationship question 0/ }));
  expect(props.close).toHaveBeenCalledTimes(2);
  expect(props.select).not.toHaveBeenCalled();
  view.rerender(<ResearchPicker {...props} currentId={studies[0].id} />);
  expect(screen.queryByText("返回继续写")).toBeNull();
});
function held() {
  let resolve!: () => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<void>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

it("starts from one question, focuses it after native dialog opening and submits its trimmed value", async () => {
  const props = { ...defaults(), items: [] };
  render(<ResearchPicker {...props} />);
  const input = screen.getByLabelText(
    "你想研究什么问题？",
  ) as HTMLTextAreaElement;
  expect(document.activeElement).toBe(input);
  expect(input.maxLength).toBe(20000);
  expect(screen.queryByLabelText("研究标题")).toBeNull();
  expect(screen.queryByText(/模板/)).toBeNull();
  fireEvent.change(input, { target: { value: "  " } });
  fireEvent.submit(input.closest("form")!);
  expect(props.create).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: "开始研究" })).toBeNull();
  fireEvent.change(input, {
    target: { value: "  How does possession relate to hierarchy?  " },
  });
  fireEvent.click(screen.getByRole("button", { name: "开始研究" }));
  await waitFor(() =>
    expect(props.create).toHaveBeenCalledWith(
      "How does possession relate to hierarchy?",
      true,
    ),
  );
});

it("keeps server order, uses the summary title as label and focuses the search or first research", () => {
  const view = render(<ResearchPicker {...defaults()} />);
  expect(document.activeElement).toBe(screen.getByLabelText("查找研究"));
  expect(
    screen
      .getAllByRole("button", { name: /^Relationship question/ })
      .map((button) => button.textContent?.startsWith("Relationship question")),
  ).toEqual(Array(6).fill(true));
  expect(
    Array.from(document.querySelectorAll(".picker-question")).map(
      (element) => element.textContent,
    ),
  ).toEqual(studies.map((study) => study.title));
  expect(screen.queryByText("Unused title 0")).toBeNull();
  view.unmount();
  render(<ResearchPicker {...defaults()} items={studies.slice(0, 1)} />);
  expect(screen.queryByLabelText("查找研究")).toBeNull();
  expect(document.activeElement).toBe(
    screen.getByRole("button", { name: /^Relationship question 0/ }),
  );
});

it("finds a single study by question, file and delivered title without changing its target", () => {
  const props = defaults();
  const record = { ...studies[0], questions: ["条件如何改变"], file_names: ["WALS表.csv"], report_titles: ["修订分析"] };
  render(<ResearchPicker {...props} items={[record]} />);
  const search = screen.getByLabelText("查找研究");
  expect(screen.queryByText(/修订分析/)).toBeNull();
  fireEvent.change(search, { target: { value: "ｗａｌｓ 修订 条件" } });
  fireEvent.click(screen.getByRole("button", {name: /Relationship question 0.*WALS表.csv.*修订分析.*条件如何改变/}));
  expect(props.select).toHaveBeenCalledWith(record);
});

it("distinguishes namesakes by one unique clue even when a search hides one of them", () => {
  const props = defaults();
  const first = { ...studies[0], title: "语言调查", questions: ["语言调查", "共同问题"],
    report_titles: ["主宾动是否过半"], file_names: ["order.csv"] };
  const second = { ...studies[1], title: "语言调查", questions: ["共同问题"], file_names: ["施用.csv"] };
  const remove = vi.fn();
  render(<ResearchPicker {...props} items={[first, second]} remove={remove} />);
  expect(screen.getByRole("button", { name: /语言调查\s*报告.*主宾动是否过半/ })).toBeTruthy();
  expect(screen.getByRole("button", { name: /语言调查\s*文件.*施用.csv/ })).toBeTruthy();
  expect(screen.queryByText(/共同问题|order.csv/)).toBeNull();
  fireEvent.change(screen.getByLabelText("查找研究"), { target: { value: "施用" } });
  expect(screen.getAllByText(/施用.csv/)).toHaveLength(1);
  const deletion = screen.getByRole("button", { name: "删除研究：语言调查" });
  fireEvent.click(deletion);
  const confirm = within(screen.getByRole("dialog", { name: "删除研究" }));
  expect(confirm.getByText(/施用.csv/)).toBeTruthy();
  expect(confirm.queryByText(/主宾动/)).toBeNull();
  fireEvent.click(confirm.getByRole("button", { name: "取消" }));
  expect(remove).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: /语言调查\s*文件.*施用.csv/ }));
  expect(props.select).toHaveBeenCalledWith(second);
});

it("clears an unmatched local search and keeps query and new-question draft across mode changes", () => {
  render(<ResearchPicker {...defaults()} />);
  const search = screen.getByLabelText("查找研究");
  fireEvent.change(search, { target: { value: "unmatched" } });
  expect(screen.getByText("没有匹配的研究")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "清空搜索" }));
  expect((search as HTMLInputElement).value).toBe("");
  expect(document.activeElement).toBe(search);
  fireEvent.change(search, { target: { value: "question 2" } });
  fireEvent.click(screen.getByRole("button", { name: "新建研究" }));
  fireEvent.change(screen.getByLabelText("你想研究什么问题？"), {
    target: { value: "Unsubmitted question draft" },
  });
  fireEvent.click(screen.getByRole("button", { name: "返回已有研究" }));
  expect((screen.getByLabelText("查找研究") as HTMLInputElement).value).toBe(
    "question 2",
  );
  expect(
    screen.queryByRole("button", { name: /^Relationship question 0/ }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "新建研究" }));
  expect(
    (screen.getByLabelText("你想研究什么问题？") as HTMLTextAreaElement).value,
  ).toBe("Unsubmitted question draft");
});

it("locks creation, mode and dismissal, rejects duplicate submits and focuses failure before retry", async () => {
  const work = held();
  const props = defaults();
  props.create.mockReturnValueOnce(work.promise);
  render(<ResearchPicker {...props} />);
  fireEvent.click(screen.getByRole("button", { name: "新建研究" }));
  const input = screen.getByLabelText(
    "你想研究什么问题？",
  ) as HTMLTextAreaElement;
  fireEvent.change(input, { target: { value: "Saved draft question" } });
  fireEvent.submit(input.closest("form")!);
  fireEvent.submit(input.closest("form")!);
  expect(props.create).toHaveBeenCalledTimes(1);
  expect(input.disabled).toBe(true);
  expect(
    screen
      .getByRole("button", { name: "返回已有研究" })
      .hasAttribute("disabled"),
  ).toBe(true);
  expect(screen.queryByRole("button", { name: "关闭窗口" })).toBeNull();
  cancelDialog(screen.getByRole("dialog"));
  expect(props.close).not.toHaveBeenCalled();
  work.reject(new Error("创建连接中断"));
  const error = await screen.findByRole("alert");
  expect(document.activeElement).toBe(error);
  expect(input.value).toBe("Saved draft question");
  expect(input.disabled).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "开始研究" }));
  await waitFor(() => expect(props.create).toHaveBeenCalledTimes(2));
  expect(screen.queryByRole("alert")).toBeNull();
});

it("allows an explicit empty start without sending a question", async () => {
  const props = {...defaults(), items:[]};
  render(<ResearchPicker {...props} />);
  fireEvent.click(screen.getByRole("button", {name:"先进入工作台"}));
  await waitFor(() => expect(props.create).toHaveBeenCalledWith("",expect.any(Boolean)));
});

it("waits for research selection, protects against competing selection and preserves search after failure", async () => {
  const work = held();
  const props = defaults();
  props.select.mockReturnValueOnce(work.promise);
  render(<ResearchPicker {...props} />);
  fireEvent.change(screen.getByLabelText("查找研究"), {
    target: { value: "question" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: /^Relationship question 1/ }),
  );
  fireEvent.click(
    screen.getByRole("button", { name: /^Relationship question 2/ }),
  );
  expect(props.select).toHaveBeenCalledTimes(1);
  expect(props.select).toHaveBeenCalledWith(studies[1]);
  expect(
    screen.getByRole("button", { name: "新建研究" }).hasAttribute("disabled"),
  ).toBe(true);
  expect((screen.getByLabelText("查找研究") as HTMLInputElement).disabled).toBe(
    true,
  );
  expect(screen.getByRole("status").textContent).toContain("正在打开");
  cancelDialog(screen.getByRole("dialog"));
  expect(props.close).not.toHaveBeenCalled();
  work.reject(new Error("研究读取失败"));
  const error = await screen.findByRole("alert");
  await waitFor(() => expect(document.activeElement).toBe(error));
  expect((screen.getByLabelText("查找研究") as HTMLInputElement).value).toBe(
    "question",
  );
  fireEvent.click(
    screen.getByRole("button", { name: /^Relationship question 1/ }),
  );
  await waitFor(() => expect(props.select).toHaveBeenCalledTimes(2));
});

it("honors externally busy state without starting a new request or enabling dismissal", () => {
  const props = { ...defaults(), items: [], busy: true };
  render(<ResearchPicker {...props} />);
  const input = screen.getByLabelText("你想研究什么问题？");
  fireEvent.change(input, { target: { value: "Question" } });
  fireEvent.submit(input.closest("form")!);
  expect(props.create).not.toHaveBeenCalled();
  expect(input.hasAttribute("disabled")).toBe(true);
  expect(screen.queryByRole("button", { name: "关闭窗口" })).toBeNull();
});

it("retries a file-only creation without asking for a question", async () => {
  const props = defaults();
  const file = new File(["code\nX"], "名词.csv");
  const files = [{operation:"save", name:file.name, size:file.size, purpose:"data" as const, file}];
  const plan = {create:{operation_id:"create",question:"",web_search_enabled:false,start_discussion:false}, files};
  render(<ResearchPicker {...props} plan={plan} pendingQuestion="" pendingWebSearch={false} />);
  expect(screen.queryByText(/请用原问题/)).toBeNull();
  fireEvent.click(screen.getByRole("button", {name:"核对创建结果"}));
  await waitFor(() => expect(props.create).toHaveBeenCalledWith("", false, files));
});

it("allows confirmation after reloading during creation before reselecting a file", async () => {
  const props=defaults();
  const files=[{operation:"save",name:"名词.csv",size:200,purpose:"data" as const}];
  const plan={create:{operation_id:"create",question:"再看一下",web_search_enabled:false,start_discussion:false},files};
  render(<ResearchPicker {...props} plan={plan} pendingQuestion={plan.create.question} pendingWebSearch={false} />);
  expect(screen.getByRole("button",{name:"重新选择"})).toHaveProperty("disabled",true);
  const confirm=screen.getByRole("button",{name:"核对创建结果"});
  expect(confirm).toHaveProperty("disabled",false);
  fireEvent.click(confirm);
  await waitFor(()=>expect(props.create).toHaveBeenCalledWith(plan.create.question,false,files));
});

it("reopens an uncertain creation with the original question and allows only that retry", async () => {
  const props = defaults();
  render(
    <ResearchPicker
      {...props}
      pendingQuestion="Original uncertain question"
      pendingWebSearch={false}
      error="创建连接中断"
    />,
  );
  const input = screen.getByLabelText(
    "你想研究什么问题？",
  ) as HTMLTextAreaElement;
  expect(input.value).toBe("Original uncertain question");
  expect(input.readOnly).toBe(true);
  expect(screen.getByRole("switch").getAttribute("aria-checked")).toBe("false");
  expect(screen.getByRole("switch").hasAttribute("disabled")).toBe(true);
  fireEvent.change(input, { target: { value: "Different question" } });
  expect(input.value).toBe("Original uncertain question");
  fireEvent.click(screen.getByRole("button", { name: "重试创建" }));
  await waitFor(() =>
    expect(props.create).toHaveBeenCalledWith("Original uncertain question", false),
  );
  fireEvent.click(screen.getByRole("button", { name: "返回已有研究" }));
  fireEvent.click(screen.getByRole("button", { name: "新建研究" }));
  expect(
    (screen.getByLabelText("你想研究什么问题？") as HTMLTextAreaElement).value,
  ).toBe("Original uncertain question");
});

it("requires a second delete action, focuses cancel and returns focus to its trigger on cancellation", () => {
  const remove = vi.fn().mockResolvedValue(undefined);
  render(<ResearchPicker {...defaults()} remove={remove} />);
  const trigger = screen.getByRole("button", {
    name: "删除研究：Relationship question 0",
  });
  trigger.focus();
  fireEvent.click(trigger);
  expect(remove).not.toHaveBeenCalled();
  expect(screen.getByText(/无法在工作台中恢复/)).toBeTruthy();
  const details = screen.getByText("哪些副本会保留？").closest("details")!;
  expect(details.open).toBe(false);
  expect(details.textContent).toMatch(/本地助手记录.*草稿/);
  expect(details.textContent).toMatch(/已下载.*其他设备.*模型或外部服务.*备份.*排除这项研究/);
  expect(document.activeElement).toBe(
    screen.getByRole("button", { name: "取消" }),
  );
  cancelDialog(screen.getByRole("dialog", { name: "删除研究" }));
  expect(screen.queryByRole("dialog", { name: "删除研究" })).toBeNull();
  expect(document.activeElement).toBe(trigger);
});

it("locks deletion, retains failed confirmation and retries the same versioned research", async () => {
  const work = held();
  const remove = vi
    .fn()
    .mockReturnValueOnce(work.promise)
    .mockResolvedValueOnce(undefined);
  const props = defaults();
  render(<ResearchPicker {...props} remove={remove} />);
  const trigger = screen.getByRole("button", {
    name: "删除研究：Relationship question 0",
  });
  trigger.focus();
  fireEvent.click(trigger);
  fireEvent.click(screen.getByRole("button", { name: "确认删除" }));
  fireEvent.click(screen.getByRole("button", { name: "正在删除…" }));
  expect(remove).toHaveBeenCalledTimes(1);
  expect(
    screen.getByRole("button", { name: "取消" }).hasAttribute("disabled"),
  ).toBe(true);
  expect(screen.queryByRole("button", { name: "关闭窗口" })).toBeNull();
  cancelDialog(screen.getByRole("dialog", { name: "删除研究" }));
  expect(screen.getByRole("dialog", { name: "删除研究" })).toBeTruthy();
  expect(props.close).not.toHaveBeenCalled();
  work.reject(new Error("删除连接中断"));
  const error = await screen.findByRole("alert");
  expect(document.activeElement).toBe(error);
  expect(
    within(screen.getByRole("dialog", { name: "我的研究" })).queryByRole(
      "alert",
    ),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "确认删除" }));
  await waitFor(() =>
    expect(screen.queryByRole("dialog", { name: "删除研究" })).toBeNull(),
  );
  expect(remove.mock.calls.map((call) => call[0])).toEqual([
    studies[0],
    studies[0],
  ]);
  expect(document.activeElement).toBe(trigger);
});

it("returns focus after the list unlocks later than the deletion dialog", async () => {
  const work = held();
  const props = { ...defaults(), remove: () => work.promise };
  const view = render(<ResearchPicker {...props} />);
  const trigger = screen.getByRole("button", {
    name: "删除研究：Relationship question 0",
  });
  trigger.focus();
  fireEvent.click(trigger);
  fireEvent.click(screen.getByRole("button", { name: "确认删除" }));
  view.rerender(<ResearchPicker {...props} busy />);
  work.resolve();
  await waitFor(() =>
    expect(screen.queryByRole("dialog", { name: "删除研究" })).toBeNull(),
  );
  expect(trigger.hasAttribute("disabled")).toBe(true);
  view.rerender(<ResearchPicker {...props} />);
  expect(document.activeElement).toBe(trigger);
});

it("shows a version-conflict error and restores cancellation focus without deleting the refreshed research", async () => {
  function Harness() {
    const [error, setError] = useState("");
    return (
      <ResearchPicker
        {...defaults()}
        error={error}
        clearError={() => setError("")}
        remove={async () => {
          setError("研究已被修改。请取消删除、检查刷新后的研究，再重新确认。");
          throw new ApiError(409, "expected_version_conflict");
        }}
      />
    );
  }
  render(<Harness />);
  const trigger = screen.getByRole("button", {
    name: "删除研究：Relationship question 0",
  });
  trigger.focus();
  fireEvent.click(trigger);
  fireEvent.click(screen.getByRole("button", { name: "确认删除" }));
  expect((await screen.findByRole("alert")).textContent).toContain(
    "检查刷新后的研究",
  );
  expect(screen.queryByText("expected_version_conflict")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "取消" }));
  expect(screen.queryByRole("dialog", { name: "删除研究" })).toBeNull();
  expect(
    screen.getByRole("button", { name: /^Relationship question 0/ }),
  ).toBeTruthy();
  expect(document.activeElement).toBe(trigger);
});

it("focuses a remaining research after successful deletion removes the original trigger", async () => {
  function Harness() {
    const [items, setItems] = useState(studies.slice(0, 2));
    return (
      <ResearchPicker
        {...defaults()}
        items={items}
        remove={async (research) => {
          setItems((current) =>
            current.filter((item) => item.id !== research.id),
          );
        }}
      />
    );
  }
  render(<Harness />);
  fireEvent.click(
    screen.getByRole("button", { name: "删除研究：Relationship question 0" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "确认删除" }));
  await waitFor(() =>
    expect(screen.queryByRole("dialog", { name: "删除研究" })).toBeNull(),
  );
  expect(
    screen.queryByRole("button", { name: /^Relationship question 0/ }),
  ).toBeNull();
  expect(document.activeElement).toBe(
    screen.getByRole("button", { name: /^Relationship question 1/ }),
  );
});

it("keeps an active search editable after deletion reduces the list to four studies", async () => {
  function Harness() {
    const [items, setItems] = useState(studies.slice(0, 5));
    return (
      <ResearchPicker
        {...defaults()}
        items={items}
        remove={async (research) =>
          setItems((current) =>
            current.filter((item) => item.id !== research.id),
          )
        }
      />
    );
  }
  render(<Harness />);
  fireEvent.change(screen.getByLabelText("查找研究"), {
    target: { value: "question" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: "删除研究：Relationship question 0" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "确认删除" }));
  await waitFor(() =>
    expect(screen.queryByRole("dialog", { name: "删除研究" })).toBeNull(),
  );
  const search = screen.getByLabelText("查找研究") as HTMLInputElement;
  expect(search.value).toBe("question");
  search.focus();
  fireEvent.change(search, { target: { value: "" } });
  expect(screen.getByLabelText("查找研究")).toBe(search);
  expect(document.activeElement).toBe(search);
  expect(
    screen.getAllByRole("button", { name: /^Relationship question/ }),
  ).toHaveLength(4);
});

it("clears parent feedback when moving from an unrelated failed action to a new form", () => {
  function Harness() {
    const [error, setError] = useState("之前的研究读取失败");
    return (
      <ResearchPicker
        {...defaults()}
        error={error}
        clearError={() => setError("")}
      />
    );
  }
  render(<Harness />);
  expect(screen.getByRole("alert").textContent).toBe("之前的研究读取失败");
  fireEvent.click(screen.getByRole("button", { name: "新建研究" }));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(document.activeElement).toBe(
    screen.getByLabelText("你想研究什么问题？"),
  );
});

it("explains an unavailable collection once and focuses the new study action", async () => {
  const note = "保存的原资料仍保留。";
  const items = studies.map((item) => ({
    ...item, available: false, unavailable_reason: note,
  }));
  render(<ResearchPicker {...defaults()} items={items} remove={vi.fn()} />);
  expect(screen.getAllByText(note)).toHaveLength(1);
  expect(screen.getAllByRole("article")).toHaveLength(items.length);
  expect(screen.getByRole("textbox", { name: "查找研究" })).toBeTruthy();
  await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: "新建研究" })));
});

it("puts readable and retryable results first and describes a shared limitation only once", () => {
  const note = "在当前版本中无法打开，原资料仍保留。";
  const items = studies.map((item, index) => {
    if (index === 4) return item;
    if (index === 2) return { ...item, available: null, unavailable_reason: "可以重试" };
    return { ...item, available: false, unavailable_reason: note };
  });
  render(<ResearchPicker {...defaults()} items={items} />);
  const summaries = screen.getAllByRole("article").map((row) =>
    within(row).getByRole("button", { name: /^Relationship question/ }),
  );
  expect(summaries.map((button) => button.getAttribute("title")))
    .toEqual([2, 4, 0, 1, 3, 5].map((i) => items[i].title));
  const shared = screen.getByText(note).closest("p")!;
  expect(shared.textContent).toBe("以下 4 项研究" + note);
  for (const button of summaries.slice(2)) {
    expect(button.getAttribute("aria-describedby")).toBe(shared.id);
  }
  expect(screen.getByText("可以重试")).toBeTruthy();
  fireEvent.change(screen.getByRole("textbox", { name: "查找研究" }), { target: { value: "question 3" } });
  expect(screen.getAllByRole("article")).toHaveLength(1);
  expect(screen.getByRole("note").textContent).toBe(note);
});

it("shows unavailable research without opening it and preserves delete and creation actions", async () => {
  const remove = vi.fn().mockResolvedValue(undefined);
  const props = defaults();
  const unavailable = {
    ...studies[0],
    available: false,
    unavailable_reason: "研究内容格式已停用，原始内容仍保留。",
  };
  render(<ResearchPicker {...props} items={[unavailable]} remove={remove} />);
  const open = screen.getByRole("button", { name: /^Relationship question 0/ });
  expect((open as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getByText(unavailable.unavailable_reason)).toBeTruthy();
  fireEvent.click(open);
  expect(props.select).not.toHaveBeenCalled();
  fireEvent.click(
    screen.getByRole("button", { name: "删除研究：Relationship question 0" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "确认删除" }));
  await waitFor(() => expect(remove).toHaveBeenCalledWith(unavailable));
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "确认删除" })).toBeNull(),
  );
  fireEvent.click(screen.getByRole("button", { name: "新建研究" }));
  expect(screen.getByLabelText("你想研究什么问题？")).toBeTruthy();
});

it("identifies the open study by its identity after filtering the library", () => {
  render(<ResearchPicker {...defaults()} currentId={studies[3].id} />);
  const current = screen.getByRole("button", {name: /^Relationship question 3/});
  expect(current.getAttribute("aria-current")).toBe("true");
  fireEvent.change(screen.getByRole("textbox", {name: "查找研究"}), {target: {value: "question 4"}});
  expect(screen.queryByText("当前研究")).toBeNull();
  expect(screen.getByRole("button", {name: /^Relationship question 4/}).hasAttribute("aria-current")).toBe(false);
});

it("only fills the draft when choosing an example and protects a custom question", async () => {
  const props = { ...defaults(), items: [] };
  render(<ResearchPicker {...props} />);
  const input = screen.getByLabelText("你想研究什么问题？") as HTMLTextAreaElement;
  fireEvent.click(screen.getByRole("button", { name: "语序与介词" }));
  expect(input.value).toContain("按语系");
  expect(document.activeElement).toBe(input);
  expect(props.create).not.toHaveBeenCalled();
  fireEvent.change(input, { target: { value: "我的问题" } });
  expect(screen.queryByRole("group", { name: "填入研究问题示例" })).toBeNull();
  fireEvent.click(screen.getByRole("switch", { name: "允许本研究搜索公开网页" }));
  fireEvent.click(screen.getByRole("button", { name: "开始研究" }));
  await waitFor(() => expect(props.create).toHaveBeenCalledWith("我的问题", false));
});

it("skips an unreadable first row and keeps a pending check selectable", async () => {
  const props = defaults();
  const pending = {...studies[1], available: null, unavailable_reason: "点击研究重试"};
  render(<ResearchPicker {...props} items={[{...studies[0], available:false}, pending]} />);
  const retry = screen.getByRole("button", {name:/^Relationship question 1/});
  expect(document.activeElement).toBe(retry);
  expect(screen.getByText("点击研究重试")).toBeTruthy();
  fireEvent.click(retry);
  await waitFor(() => expect(props.select).toHaveBeenCalledWith(pending));
});

it("locks an uncertain first question and allows editing or opening the study once rejected", async () => {
  const props = defaults();
  const create = {
    operation_id: "create", question: "问题", start_discussion: false, web_search_enabled: true,
  };
  const plan = {
    id: "study", create, files: [{
      name: "kin.csv", size: 24, operation: "upload", purpose: "data" as const,
      saved: [{ kind: "upload" as const, file_id: "original", sha256: "a".repeat(64) }],
    }],
  };
  const submission = {
    kind: "assistant" as const, origin: "initial_question" as const,
    operation_id: "first", question: create.question, expected_version: 2, reading_cleared: false,
  };
  const update = vi.fn(), open = vi.fn();
  const shared = { ...props, pendingQuestion: create.question, onUpdatePlan: update, openStarted: open };
  const view = render(<ResearchPicker {...shared} plan={{ ...plan, submission }} />);
  const input = screen.getByLabelText("你想研究什么问题？") as HTMLTextAreaElement;
  expect(input.readOnly).toBe(true);
  expect(screen.queryByText("只打开研究")).toBeNull();
  const retry = { question: create.question, web: false, version: 3 };
  view.rerender(<ResearchPicker {...shared} plan={{ ...plan, retry }} />);
  expect(input.readOnly).toBe(false);
  expect(screen.getByRole("switch").getAttribute("aria-checked")).toBe("false");
  fireEvent.change(input, { target: { value: "修改后的提问" } });
  expect(update).toHaveBeenCalledWith({ ...plan, retry: { ...retry, question: "修改后的提问" } });
  fireEvent.click(screen.getByText("只打开研究"));
  await waitFor(() => expect(open).toHaveBeenCalledOnce());
  expect(props.create).not.toHaveBeenCalled();
});

it("uses seconds then a stable distinguishing suffix for namesakes without clues", () => {
  const items = ["a123456", "b123456", "c123456"].map((id, index) => ({
    ...studies[index], id, title: "调查", updated_at: "2026-10-08T01:02:0" + (index === 2 ? 5 : 4) + "Z",
  }));
  const remove = vi.fn();
  render(<ResearchPicker {...defaults()} items={items} remove={remove} />);
  expect(screen.getByRole("button", {name: /调查.*a123456.*:02:04/})).toBeTruthy();
  expect(screen.getByRole("button", {name: /调查.*b123456.*:02:04/})).toBeTruthy();
  expect(screen.getByRole("button", {name: /调查更新于 .*:02:05/})).toBeTruthy();
  fireEvent.click(screen.getAllByRole("button", {name: "删除研究：调查"})[1]);
  expect(within(screen.getByRole("dialog", {name: "删除研究"})).getByText(/b123456/)).toBeTruthy();
  expect(remove).not.toHaveBeenCalled();
});
