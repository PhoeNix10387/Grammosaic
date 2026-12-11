// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { AssistantMessageActions } from "./AssistantMessageActions";

const originalClipboard = Object.getOwnPropertyDescriptor(navigator, "clipboard");
const originalCommand = Object.getOwnPropertyDescriptor(document, "execCommand");

afterEach(() => {
  cleanup();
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
      onDiscuss={vi.fn()}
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

it("copies the exact message through the browser clipboard", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText },
  });
  const text = "第一行 **含 Markdown**\n  空格";
  render(<AssistantMessageActions text={text} onDiscuss={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "复制" }));
  expect(await screen.findByText("已复制")).toBeTruthy();
  expect(writeText).toHaveBeenCalledExactlyOnceWith(text);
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
      <AssistantMessageActions text="历史原话" onDiscuss={vi.fn()} />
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

it("continues from selected words in this message and ignores selections in other messages", () => {
  const discuss = vi.fn();
  render(<>
    <div className="assistant-message">
      <p>Some findings have wide intervals.</p>
      <AssistantMessageActions text="Some findings have wide intervals." onDiscuss={discuss} />
    </div>
    <p>Another finding</p>
  </>);
  const button = screen.getByRole("button", { name: "从这里继续讨论" });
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
  expect(discuss).toHaveBeenLastCalledWith("wide intervals");
  select(screen.getByText("Another finding").firstChild!, 0, 7);
  fireEvent.click(button);
  expect(discuss).toHaveBeenLastCalledWith("Some findings have wide intervals.");
});
