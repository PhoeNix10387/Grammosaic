// @vitest-environment jsdom
import { useState } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { ResearchObjectReference } from "../../shared/api/workspace";
import { RESEARCH_ELEMENT_MIME } from "../../shared/ResearchElement";
import { AssistantMessageEditor } from "./AssistantMessageEditor";

afterEach(cleanup);

const material: ResearchObjectReference = { kind: "variable", measurement: { id: "81A", sha256: "original" }, concept: null };
const original: { text: string; references: ResearchObjectReference[] } = {
  text: "检查语序变量。",
  references: [material],
};
const field = () => screen.getByRole<HTMLTextAreaElement>("textbox", { name: "修改消息" });
const submit = () => screen.getByRole<HTMLButtonElement>("button", { name: "替换并重新发送" });
const editor = () => screen.getByRole("form", { name: "修改最近一条消息" });

function TestEditor({
  onSubmit = vi.fn(async () => {}),
  onCancel = vi.fn(),
  busy,
}: {
  onSubmit?: () => Promise<void>;
  onCancel?: () => void;
  busy?: boolean;
}) {
  const [draft, setDraft] = useState(original);
  return (
    <AssistantMessageEditor
      original={original}
      draft={draft}
      busy={busy}
      onChange={setDraft}
      onSubmit={onSubmit}
      onCancel={onCancel}
      referenceLabel={(reference) => reference.kind === "variable" ? reference.measurement.id : reference.kind}
      onDropAttachment={(attachment) => setDraft({ ...draft, references: [...draft.references, ...attachment.references] })}
    />
  );
}

it("opens the original message and its reference for editing and enables submission only for changes", () => {
  render(<TestEditor />);
  expect(screen.getByRole("heading", { name: "修改最近一条消息" })).toBeTruthy();
  expect(field().value).toBe(original.text);
  expect(screen.queryByRole("blockquote")).toBeNull();
  expect(document.activeElement).toBe(field());
  expect(submit().disabled).toBe(true);
  fireEvent.change(field(), { target: { value: "  " } });
  expect(submit().disabled).toBe(true);
  fireEvent.change(field(), { target: { value: original.text } });
  expect(submit().disabled).toBe(true);
  const remove = screen.getByRole("button", { name: "移除「81A」" });
  remove.focus();
  fireEvent.click(remove);
  expect(document.activeElement).toBe(field());
  expect(submit().disabled).toBe(false);
  expect(screen.queryByRole("button", { name: "移除「81A」" })).toBeNull();
  const descriptionId = submit().getAttribute("aria-describedby")!;
  expect(document.getElementById(descriptionId)?.textContent).toContain("本轮回复及依赖这条消息的工作将撤回");
  const attachment = { researchId: "research", references: [material] };
  fireEvent.drop(field(), {
    dataTransfer: {
      types: [RESEARCH_ELEMENT_MIME],
      getData: () => JSON.stringify(attachment),
    },
  });
  expect(submit().disabled).toBe(true);
});

it("supports button and keyboard cancellation and keeps Escape inside the assistant dialog", () => {
  const cancel = vi.fn();
  const parentKeyDown = vi.fn();
  render(<div onKeyDown={parentKeyDown}><TestEditor onCancel={cancel} /></div>);
  fireEvent.keyDown(field(), { key: "Escape", isComposing: true });
  expect(cancel).not.toHaveBeenCalled();
  parentKeyDown.mockClear();
  fireEvent.keyDown(field(), { key: "Escape" });
  expect(cancel).toHaveBeenCalledTimes(1);
  expect(parentKeyDown).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "取消" }));
  expect(cancel).toHaveBeenCalledTimes(2);
});

it("blocks concurrent replacement requests and leaves the draft ready for retry after failure", async () => {
  let rejectSubmission!: (error: Error) => void;
  const onSubmit = vi.fn(() => new Promise<void>((_, reject) => {
    rejectSubmission = reject;
  }));
  const cancel = vi.fn();
  render(<TestEditor onSubmit={onSubmit} onCancel={cancel} />);
  fireEvent.change(field(), { target: { value: "比较语序和从属关系。" } });
  submit().focus();
  act(() => {
    fireEvent.submit(editor());
    fireEvent.submit(editor());
  });
  expect(onSubmit).toHaveBeenCalledTimes(1);
  expect(editor().getAttribute("aria-busy")).toBe("true");
  expect(field().readOnly).toBe(true);
  expect(document.activeElement).toBe(field());
  fireEvent.keyDown(field(), { key: "Escape" });
  expect(cancel).not.toHaveBeenCalled();
  await act(async () => rejectSubmission(new Error("Connection interrupted")));
  expect(screen.getByRole("alert").textContent).toContain("修改已保留");
  expect(field().value).toBe("比较语序和从属关系。");
  expect(document.activeElement).toBe(field());
  expect(submit().disabled).toBe(false);
});

it("prevents replacement while the assistant is busy", () => {
  const onSubmit = vi.fn(async () => {});
  render(<TestEditor busy onSubmit={onSubmit} />);
  fireEvent.change(field(), { target: { value: "修改后的消息" } });
  expect(submit().disabled).toBe(true);
  fireEvent.submit(editor());
  expect(onSubmit).not.toHaveBeenCalled();
});
