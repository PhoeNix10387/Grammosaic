// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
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
