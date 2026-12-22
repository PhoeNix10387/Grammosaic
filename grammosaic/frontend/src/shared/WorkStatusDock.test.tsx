// @vitest-environment jsdom
import { useState } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Modal } from "./Modal";
import { AssistantHome, ModalAssistantProvider } from "./ModalAssistant";

beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.setAttribute("open", "");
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
  vi.restoreAllMocks();
  Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal");
  Reflect.deleteProperty(HTMLDialogElement.prototype, "close");
});

function Harness() {
  const [dialog, setDialog] = useState(false);
  const [nested, setNested] = useState(false);
  const [discussion, setDiscussion] = useState<{
    id: string;
    questionId?: string;
  }>();
  return (
    <ModalAssistantProvider
      assistant={
        <textarea aria-label="讨论输入" defaultValue="尚未发送的专业意见" />
      }
      discussionRequest={discussion}
      workStatus={
        <div role="status">
          正在检查共同样本
          <button
            onClick={() =>
              setDiscussion({ id: "task", questionId: "question" })
            }
          >
            回答专业问题
          </button>
        </div>
      }
    >
      <AssistantHome />
      <button onClick={() => setDialog(true)}>打开结果</button>
      {dialog && (
        <Modal title="结果" close={() => setDialog(false)}>
          <button onClick={() => setNested(true)}>查看详情</button>
        </Modal>
      )}
      {nested && (
        <Modal title="详情" close={() => setNested(false)}>
          原结果
        </Modal>
      )}
    </ModalAssistantProvider>
  );
}

it("moves one live HUD through nested dialogs and restores it without losing the conversation", () => {
  render(<Harness />);
  const hud = screen.getByRole("status");
  expect(hud.closest(".research-work-dock-content")?.parentElement).toBe(
    document.body,
  );
  const input = screen.getByRole("textbox");
  fireEvent.change(input, { target: { value: "保留我的修正" } });
  fireEvent.click(screen.getByRole("button", { name: "打开结果" }));
  expect(
    within(screen.getByRole("dialog", { name: "结果" })).getByRole("status"),
  ).toBe(hud);
  fireEvent.click(screen.getByRole("button", { name: "查看详情" }));
  const detail = screen.getByRole("dialog", { name: "详情" });
  expect(within(detail).getByRole("status")).toBe(hud);
  expect(hud.closest(".modal-heading")).toBe(detail.querySelector(".modal-heading"));
  expect(screen.getAllByRole("status")).toHaveLength(1);
  fireEvent.click(within(detail).getByRole("button", { name: "关闭窗口" }));
  const result = screen.getByRole("dialog", { name: "结果" });
  expect(within(result).getByRole("status")).toBe(hud);
  expect(hud.closest(".modal-heading")).toBe(result.querySelector(".modal-heading"));
  fireEvent.click(within(result).getByRole("button", { name: "关闭窗口" }));
  expect(hud.closest(".research-work-dock-content")?.parentElement).toBe(
    document.body,
  );
  expect(
    document.querySelector(".research-work-home, .modal-work-status"),
  ).toBeNull();
  expect(screen.getByRole("textbox")).toBe(input);
  expect((input as HTMLTextAreaElement).value).toBe("保留我的修正");
});

it("keeps HUD visible with collapsed assistant and reveals it for an exact question", () => {
  render(<Harness />);
  fireEvent.click(screen.getByRole("button", { name: "打开结果" }));
  const dialog = screen.getByRole("dialog");
  fireEvent.click(within(dialog).getByRole("button", { name: "收起助手" }));
  expect(dialog.classList.contains("modal-assistant-collapsed")).toBe(true);
  expect(within(dialog).getByRole("status").textContent).toContain(
    "正在检查共同样本",
  );
  fireEvent.click(within(dialog).getByRole("button", { name: "回答专业问题" }));
  expect(dialog.classList.contains("modal-assistant-collapsed")).toBe(false);
});

it("removes the floating host when leaving the research with a dialog open", () => {
  const view = render(<Harness />);
  fireEvent.click(screen.getByRole("button", { name: "打开结果" }));
  view.unmount();
  expect(document.querySelector(".research-work-dock-content")).toBeNull();
});
