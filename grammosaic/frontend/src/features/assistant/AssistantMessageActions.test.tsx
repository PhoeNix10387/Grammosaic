// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { AssistantMessageActions } from "./AssistantMessageActions";

const originalClipboard = Object.getOwnPropertyDescriptor(navigator, "clipboard");
const originalCommand = Object.getOwnPropertyDescriptor(document, "execCommand");

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  if (originalClipboard) Object.defineProperty(navigator, "clipboard", originalClipboard);
  else Reflect.deleteProperty(navigator, "clipboard");
  if (originalCommand) Object.defineProperty(document, "execCommand", originalCommand);
  else Reflect.deleteProperty(document, "execCommand");
});

it("exposes the edit trigger for restoring keyboard focus", () => {
  const editButtonRef = createRef<HTMLButtonElement>();
  const onEdit = vi.fn();
  render(
    <AssistantMessageActions
      text="最近一条消息"
      commands={{}}
      onEdit={onEdit}
      editButtonRef={editButtonRef}
    />,
  );
  const button = screen.getByRole("button", { name: "修改最近一条消息" });
  expect(editButtonRef.current).toBe(button);
  editButtonRef.current?.focus();
  expect(document.activeElement).toBe(button);
  fireEvent.click(button);
  expect(onEdit).toHaveBeenCalledTimes(1);
});

it("does not show message actions for an empty utterance", () => {
  render(<AssistantMessageActions text="  " taskId="empty" commands={{ onContinue: vi.fn() }} />);
  expect(screen.queryByRole("group", { name: "消息操作" })).toBeNull();
});

it("copies the exact message through the browser clipboard", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText },
  });
  const text = "第一行 **含 Markdown**\n  空格";
  render(<AssistantMessageActions text={text} commands={{}} />);
  fireEvent.click(screen.getByRole("button", { name: "复制" }));
  expect(await screen.findByText("已复制")).toBeTruthy();
  expect(writeText).toHaveBeenCalledExactlyOnceWith(text);
});

it("clears copy feedback without moving focus or marking a later message as copied", async () => {
  vi.useFakeTimers();
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText: vi.fn().mockResolvedValue(undefined) },
  });
  const view = render(<AssistantMessageActions text="原消息" commands={{}} />);
  const button = screen.getByRole("button", { name: "复制" });
  button.focus();
  await act(async () => { fireEvent.click(button); });
  expect(button.title).toBe("已复制");
  act(() => { vi.advanceTimersByTime(3000); });
  expect(button.title).toBe("复制");
  expect(document.activeElement).toBe(button);
  await act(async () => { fireEvent.click(button); });
  view.rerender(<AssistantMessageActions text="下一条消息" commands={{}} />);
  expect(button.title).toBe("复制");
  expect(screen.queryByText("已复制")).toBeNull();
});

it("copies on an HTTP origin and restores the draft focus and selection", async () => {
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined });
  const execCommand = vi.fn(() => {
    const field = document.activeElement as HTMLTextAreaElement;
    expect(field.value.slice(field.selectionStart, field.selectionEnd)).toBe("历史原话");
    return true;
  });
  Object.defineProperty(document, "execCommand", { configurable: true, value: execCommand });
  render(
    <dialog open>
      <textarea aria-label="草稿" defaultValue="仍在写的草稿" />
      <AssistantMessageActions text="历史原话" commands={{}} />
    </dialog>,
  );
  const draft = screen.getByRole("textbox", { name: "草稿" }) as HTMLTextAreaElement;
  draft.focus();
  draft.setSelectionRange(1, 4, "backward");
  fireEvent.click(screen.getByRole("button", { name: "复制" }));
  expect(await screen.findByText("已复制")).toBeTruthy();
  expect(execCommand).toHaveBeenCalledExactlyOnceWith("copy");
  expect(document.activeElement).toBe(draft);
  expect(draft.value).toBe("仍在写的草稿");
  expect([draft.selectionStart, draft.selectionEnd, draft.selectionDirection]).toEqual([1, 4, "backward"]);
  expect(document.querySelectorAll("textarea")).toHaveLength(1);
});

it("cites selected words from this message only, separately from choosing the discussion", () => {
  const discuss = vi.fn();
  const resume = vi.fn();
  render(<>
    <div className="assistant-message">
      <div className="research-markdown"><p>Some findings have wide intervals.</p></div>
      <p>他处的附加说明</p>
      <AssistantMessageActions text="Some findings have wide intervals." eventId={75} taskId="old" commands={{ onQuote: discuss, onContinue: resume }} />
    </div>
    <p>Another finding</p>
  </>);
  const button = screen.getByRole("button", { name: "引用这句话" });
  const select = (node: Node, start: number, end: number) => {
    const range = document.createRange();
    range.setStart(node, start);
    range.setEnd(node, end);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
  };
  select(screen.getByText("Some findings have wide intervals.").firstChild!, 19, 33);
  fireEvent.click(button);
  const source = { kind: "message", id: "75" };
  expect(discuss).toHaveBeenLastCalledWith({ kind: "activity", source, excerpt: "wide intervals" }, "助手原话　wide intervals");
  expect(resume).not.toHaveBeenCalled();
  select(screen.getByText("Another finding").firstChild!, 0, 7);
  fireEvent.click(button);
  expect(discuss).toHaveBeenLastCalledWith({ kind: "activity", source }, "助手原话　Some findings have wide intervals.");
  select(screen.getByText("他处的附加说明").firstChild!, 0, 3);
  fireEvent.click(button);
  expect(discuss).toHaveBeenLastCalledWith({ kind: "activity", source }, "助手原话　Some findings have wide intervals.");
  fireEvent.click(screen.getByRole("button", { name: "接着这轮问" }));
  expect(resume).toHaveBeenCalledExactlyOnceWith("old", 75);
  expect(discuss).toHaveBeenCalledTimes(3);
});
