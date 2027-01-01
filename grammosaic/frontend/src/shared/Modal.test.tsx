// @vitest-environment jsdom
import { StrictMode, useContext, useRef, useState } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Modal } from "./Modal";
import {
  AssistantHome,
  ModalAssistantProvider,
  ModalDiscussionContext,
} from "./ModalAssistant";

const originals = Object.fromEntries(
  ["showModal", "close"].map((key) => [
    key,
    Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, key),
  ]),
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
  vi.restoreAllMocks();
  for (const [key, descriptor] of Object.entries(originals)) {
    if (descriptor)
      Object.defineProperty(HTMLDialogElement.prototype, key, descriptor);
    else Reflect.deleteProperty(HTMLDialogElement.prototype, key);
  }
});

it("wraps Tab at the visible control boundaries and retains focus when all controls are disabled", () => {
  vi.spyOn(HTMLElement.prototype, "getClientRects").mockReturnValue([
    {},
  ] as unknown as DOMRectList);
  const view = render(
    <Modal
      title="Keyboard"
      layout="reading"
      close={() => {}}
      footer={<button>Last action</button>}
    >
      <input aria-label="Middle input" />
    </Modal>,
  );
  const dialog = screen.getByRole("dialog");
  const first = screen.getByRole("button", { name: "关闭窗口" });
  const last = screen.getByRole("button", { name: "Last action" });
  fireEvent.keyDown(screen.getByRole("heading"), {
    key: "Tab",
    shiftKey: true,
  });
  expect(document.activeElement).toBe(last);
  fireEvent.keyDown(last, { key: "Tab" });
  expect(document.activeElement).toBe(first);
  fireEvent.keyDown(first, { key: "Tab", shiftKey: true });
  expect(document.activeElement).toBe(last);
  view.rerender(
    <Modal title="Keyboard" layout="reading">
      <input disabled aria-label="Middle input" />
    </Modal>,
  );
  fireEvent.keyDown(dialog, { key: "Tab" });
  expect(document.activeElement).toBe(screen.getByRole("heading"));
});
it("returns a Tab leaving the final frame to a real control in the same dialog", () => {
  vi.spyOn(HTMLElement.prototype, "getClientRects").mockReturnValue([{}] as unknown as DOMRectList);
  render(<Modal title="Report" layout="reading" close={() => {}}>
    <iframe title="Sandboxed report" sandbox="" />
  </Modal>);
  const dialog = screen.getByRole("dialog");
  dialog.querySelector<HTMLElement>("[data-frame-return]")!.focus();
  expect(document.activeElement).toBe(screen.getByRole("button", { name: "关闭窗口" }));
});

function pressCancel(dialog: HTMLElement) {
  const event = new Event("cancel", { bubbles: true, cancelable: true });
  fireEvent(dialog, event);
  expect(event.defaultPrevented).toBe(true);
}
function focusClick(button: HTMLElement) {
  button.focus();
  fireEvent.click(button);
}

it("restores each real opener across StrictMode close and reopen", () => {
  function Harness() {
    const [open, setOpen] = useState(false);
    return (
      <>
        <button onClick={() => setOpen(true)}>First opener</button>
        <button onClick={() => setOpen(true)}>Second opener</button>
        {open && (
          <Modal title="Reading" layout="reading" close={() => setOpen(false)}>
            <p>Content</p>
          </Modal>
        )}
      </>
    );
  }
  render(
    <StrictMode>
      <Harness />
    </StrictMode>,
  );
  for (const name of ["First opener", "Second opener"]) {
    const opener = screen.getByRole("button", { name });
    focusClick(opener);
    expect(document.activeElement).toBe(
      screen.getByRole("heading", { name: "Reading" }),
    );
    pressCancel(screen.getByRole("dialog", { name: "Reading" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(opener);
  }
});

it("opens a reading with the home preference and keeps the draft when the reader chooses to discuss", () => {
  function Harness() {
    const [open, setOpen] = useState(false);
    return (
      <ModalAssistantProvider assistant={<textarea aria-label="Draft" />} homeCollapsed>
        <AssistantHome />
        <button onClick={() => setOpen(true)}>Read definition</button>
        <Modal open={open} title="Definition" close={() => setOpen(false)}>
          Source definition
        </Modal>
      </ModalAssistantProvider>
    );
  }
  render(<Harness />);
  const launch = screen.getByText("Read definition");
  for (const draft of ["", "保留原定义的这个区别"]) {
    fireEvent.click(launch);
    const dialog = within(screen.getByRole("dialog", { name: "Definition" }));
    expect(dialog.queryByRole("textbox")).toBeNull();
    fireEvent.click(dialog.getByRole("button", { name: "展开助手" }));
    const input = dialog.getByRole("textbox") as HTMLTextAreaElement;
    expect(input.value).toBe(draft);
    fireEvent.change(input, { target: { value: "保留原定义的这个区别" } });
    fireEvent.click(dialog.getByRole("button", { name: "关闭窗口" }));
  }
});

it("indicates a new reply on the closed dock and opens it without replacing the document", () => {
  const reply = vi.fn();
  const window = (onReply?: () => void) => (
    <ModalAssistantProvider assistant={<textarea aria-label="Draft" />} homeCollapsed onReply={onReply}>
      <AssistantHome />
      <Modal title="样本核查" layout="reading"><div>原图选区</div></Modal>
    </ModalAssistantProvider>
  );
  const { rerender } = render(window());
  const doc = screen.getByText("原图选区");
  const toggle = screen.getByRole("button", { name: "展开助手" });
  rerender(window(reply));
  expect(screen.getByRole("button", { name: "查看新回复" })).toBe(toggle);
  expect(screen.queryByRole("textbox")).toBeNull();
  fireEvent.click(toggle);
  expect(reply).toHaveBeenCalledTimes(1);
  expect(screen.getByRole("textbox")).toBeTruthy();
  expect(screen.getByText("原图选区")).toBe(doc);
});

it("gives a short reading window to one pane at a time and restores the wide dock without remounting", () => {
  const width = window.innerWidth, height = window.innerHeight;
  const resize = (innerWidth: number, innerHeight: number) => {
    Object.assign(window, { innerWidth, innerHeight });
    fireEvent.resize(window);
  };
  try {
    render(<ModalAssistantProvider assistant={<textarea aria-label="Draft" />}>
      <AssistantHome />
      <Modal title="研究报告" layout="reading"><iframe title="Report" /></Modal>
    </ModalAssistantProvider>);
    const frame = screen.getByTitle("Report");
    const input = screen.getByRole("textbox");
    fireEvent.change(input, { target: { value: "保留草稿" } });
    resize(640, 400);
    expect(screen.queryByRole("textbox")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "展开助手" }));
    expect(screen.getByRole("dialog").classList.contains("modal-compact-assistant")).toBe(true);
    expect(screen.getByRole("textbox")).toBe(input);
    fireEvent.click(screen.getByRole("button", { name: "收起助手" }));
    resize(1280, 800);
    expect(screen.getByDisplayValue("保留草稿")).toBe(input);
    expect(screen.getByTitle("Report")).toBe(frame);
    input.focus();
    resize(640, 400);
    expect(screen.getByRole("textbox")).toBe(input);
  } finally {
    resize(width, height);
  }
});

it("retains a closed window while returning the same assistant and its original discussion target", () => {
  function Assistant() {
    const target = useContext(ModalDiscussionContext);
    return (
      <>
        <textarea aria-label="Conversation draft" />
        <output aria-label="Discussion target">{JSON.stringify(target)}</output>
      </>
    );
  }
  function Harness() {
    const [open, setOpen] = useState(false);
    return (
      <ModalAssistantProvider assistant={<Assistant />}>
        <AssistantHome />
        <button onClick={() => setOpen(true)}>Open report</button>
        <button onClick={() => setOpen(true)}>Reopen report</button>
        <Modal
          title="Saved report"
          layout="reading"
          open={open}
          close={() => setOpen(false)}
          discussionReference={{ kind: "report", report_id: "original-report" }}
        >
          <input aria-label="Report selection" />
          <iframe title="Report document" srcDoc="<h1>Saved original</h1>" />
        </Modal>
      </ModalAssistantProvider>
    );
  }
  render(
    <StrictMode>
      <Harness />
    </StrictMode>,
  );
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByLabelText("Discussion target").textContent).toBe("null");
  const assistant = screen.getByLabelText("Conversation draft");
  fireEvent.change(assistant, { target: { value: "Expert question" } });
  focusClick(screen.getByRole("button", { name: "Open report" }));
  const selection = screen.getByLabelText("Report selection");
  const report = screen.getByTitle<HTMLIFrameElement>("Report document");
  const documentWindow = report.contentWindow;
  fireEvent.click(screen.getByRole("button", { name: "收起助手" }));
  expect(screen.getByTitle("Report document")).toBe(report);
  expect(report.contentWindow).toBe(documentWindow);
  fireEvent.click(screen.getByRole("button", { name: "展开助手" }));
  expect(screen.getByTitle("Report document")).toBe(report);
  expect(report.contentWindow).toBe(documentWindow);
  expect(report.srcdoc).toContain("Saved original");
  fireEvent.change(selection, { target: { value: "Saved original" } });
  expect(screen.getByLabelText("Discussion target").textContent).toContain(
    "original-report",
  );
  pressCancel(screen.getByRole("dialog"));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByLabelText("Discussion target").textContent).toBe("null");
  const second = screen.getByRole("button", { name: "Reopen report" });
  focusClick(second);
  expect(screen.getByLabelText("Report selection")).toBe(selection);
  expect(selection).toHaveProperty("value", "Saved original");
  expect(screen.getByLabelText("Conversation draft")).toBe(assistant);
  expect(assistant).toHaveProperty("value", "Expert question");
  expect(screen.getAllByLabelText("Conversation draft")).toHaveLength(1);
  pressCancel(screen.getByRole("dialog"));
  expect(document.activeElement).toBe(second);
});

it("links its title and keeps the default content structure and native focus", () => {
  render(
    <Modal title="Form" close={() => {}}>
      <input aria-label="Input" />
    </Modal>,
  );
  const dialog = screen.getByRole("dialog", { name: "Form" });
  const title = within(dialog).getByRole("heading", { name: "Form" });
  expect(dialog.getAttribute("aria-labelledby")).toBe(title.id);
  expect(title.getAttribute("tabindex")).toBeNull();
  expect(screen.getByLabelText("Input").parentElement).toBe(dialog);
  expect(document.activeElement).toBe(
    within(dialog).getByRole("button", { name: "关闭窗口" }),
  );
});

it("focuses a supplied form input once without taking focus on rerender", () => {
  function Harness({ title }: { title: string }) {
    const input = useRef<HTMLInputElement>(null);
    return (
      <Modal title={title} initialFocusRef={input}>
        <input ref={input} aria-label="Password" />
        <button>Retry</button>
      </Modal>
    );
  }
  const view = render(
    <StrictMode>
      <Harness title="Reauthentication" />
    </StrictMode>,
  );
  expect(document.activeElement).toBe(screen.getByLabelText("Password"));
  screen.getByRole("button", { name: "Retry" }).focus();
  view.rerender(
    <StrictMode>
      <Harness title="Updated title" />
    </StrictMode>,
  );
  expect(document.activeElement).toBe(
    screen.getByRole("button", { name: "Retry" }),
  );
  expect(screen.getByRole("dialog", { name: "Updated title" })).toBeTruthy();
});

it("places reading content and actions in separate regions", () => {
  render(
    <Modal
      title="Long record"
      layout="reading"
      footer={<button>Existing action</button>}
    >
      <p>Unmodified source text</p>
    </Modal>,
  );
  const dialog = screen.getByRole("dialog", { name: "Long record" });
  expect(dialog.classList.contains("modal-reading")).toBe(true);
  expect(
    screen.getByText("Unmodified source text").parentElement?.className,
  ).toBe("modal-body");
  expect(
    screen.getByRole("button", { name: "Existing action" }).parentElement
      ?.className,
  ).toBe("modal-footer");
  expect(document.activeElement).toBe(
    screen.getByRole("heading", { name: "Long record" }),
  );
});

function Nested({
  removeTrigger = false,
  parentLayout = "reading",
}: {
  removeTrigger?: boolean;
  parentLayout?: "default" | "reading";
}) {
  const [child, setChild] = useState(false);
  const [parent, setParent] = useState(false);
  return (
    <>
      <button onClick={() => setParent(true)}>Page opener</button>
      {parent && (
        <Modal
          title="Parent"
          layout={parentLayout}
          close={() => setParent(false)}
        >
          {(!removeTrigger || !child) && (
            <button onClick={() => setChild(true)}>Nested opener</button>
          )}
          {child && (
            <Modal title="Child" layout="reading" close={() => setChild(false)}>
              <p>Nested reading</p>
            </Modal>
          )}
        </Modal>
      )}
    </>
  );
}
it("only cancels the top dialog, then restores its nested trigger and page opener", () => {
  render(
    <StrictMode>
      <Nested />
    </StrictMode>,
  );
  const page = screen.getByRole("button", { name: "Page opener" });
  focusClick(page);
  const nested = screen.getByRole("button", { name: "Nested opener" });
  focusClick(nested);
  pressCancel(screen.getByRole("dialog", { name: "Parent" }));
  expect(screen.getByRole("dialog", { name: "Child" })).toBeTruthy();
  pressCancel(screen.getByRole("dialog", { name: "Child" }));
  expect(screen.queryByRole("dialog", { name: "Child" })).toBeNull();
  expect(screen.getByRole("dialog", { name: "Parent" })).toBeTruthy();
  expect(document.activeElement).toBe(nested);
  pressCancel(screen.getByRole("dialog", { name: "Parent" }));
  expect(document.activeElement).toBe(page);
});

it("returns to the parent title when the nested trigger has been removed", () => {
  render(<Nested removeTrigger parentLayout="default" />);
  focusClick(screen.getByRole("button", { name: "Page opener" }));
  const nested = screen.getByRole("button", { name: "Nested opener" });
  focusClick(nested);
  expect(nested.isConnected).toBe(false);
  pressCancel(screen.getByRole("dialog", { name: "Child" }));
  expect(document.activeElement).toBe(
    screen.getByRole("heading", { name: "Parent" }),
  );
});

it("uses the current close callback and keeps dynamically locked dialogs open", () => {
  const first = vi.fn(),
    second = vi.fn();
  const view = render(
    <Modal title="Action" close={first}>
      <button>Content action</button>
    </Modal>,
  );
  const dialog = screen.getByRole("dialog");
  pressCancel(dialog);
  expect(first).toHaveBeenCalledTimes(1);
  view.rerender(
    <Modal title="Action">
      <button>Content action</button>
    </Modal>,
  );
  pressCancel(dialog);
  expect(first).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole("button", { name: "关闭窗口" })).toBeNull();
  fireEvent.click(dialog);
  expect(dialog.hasAttribute("open")).toBe(true);
  view.rerender(
    <Modal title="Action" close={second}>
      <button>Content action</button>
    </Modal>,
  );
  pressCancel(dialog);
  expect(second).toHaveBeenCalledTimes(1);
});

it("does not focus a detached page trigger or an arbitrary remaining button", () => {
  const page = document.createElement("button");
  document.body.append(page);
  page.focus();
  const spy = vi.spyOn(page, "focus");
  const view = render(
    <Modal title="Detached trigger" layout="reading">
      <p>Content</p>
    </Modal>,
  );
  page.remove();
  expect(() => view.unmount()).not.toThrow();
  expect(spy).not.toHaveBeenCalled();
});

it("moves the same assistant into nested dialogs and back without losing a draft", async () => {
  const { AssistantHome, ModalAssistantProvider, ModalDiscussionContext } =
    await import("./ModalAssistant");
  function Conversation() {
    const [draft, setDraft] = useState("");
    return (
      <input
        aria-label="Assistant draft"
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
      />
    );
  }
  function Harness() {
    const [open, setOpen] = useState(false);
    const [nested, setNested] = useState(false);
    return (
      <ModalAssistantProvider assistant={<Conversation />}>
        <AssistantHome />
        <button onClick={() => setOpen(true)}>Open candidates</button>
        {open && (
          <Modal title="Candidates" close={() => setOpen(false)}>
            <button onClick={() => setNested(true)}>Open definition</button>
            {nested && (
              <Modal title="Definition" close={() => setNested(false)}>
                Definition text
              </Modal>
            )}
          </Modal>
        )}
      </ModalAssistantProvider>
    );
  }
  render(
    <StrictMode>
      <Harness />
    </StrictMode>,
  );
  const input = screen.getByRole("textbox", { name: "Assistant draft" });
  fireEvent.change(input, { target: { value: "My next question" } });
  fireEvent.click(screen.getByText("Open candidates"));
  const candidates = screen.getByRole("dialog", { name: "Candidates" });
  expect(input.closest("dialog")).toBe(candidates);
  fireEvent.click(screen.getByText("Open definition"));
  const definition = screen.getByRole("dialog", { name: "Definition" });
  expect(input.closest("dialog")).toBe(definition);
  fireEvent.click(within(definition).getByRole("button", { name: "关闭窗口" }));
  expect(input.closest("dialog")).toBe(candidates);
  fireEvent.click(within(candidates).getByRole("button", { name: "关闭窗口" }));
  expect(input.closest("dialog")).toBeNull();
  expect(screen.getByRole("textbox", { name: "Assistant draft" })).toBe(input);
  expect((input as HTMLInputElement).value).toBe("My next question");
});

it("resizes the modal assistant with keyboard and pointer within available bounds", () => {
  render(
    <ModalAssistantProvider assistant={<p>Assistant</p>}>
      <AssistantHome />
      <Modal title="Resizable">Reading</Modal>
    </ModalAssistantProvider>,
  );
  const divider = screen.getByRole("separator", { name: "调整窗口内助手宽度" });
  const initial = Number(divider.getAttribute("aria-valuenow"));
  fireEvent.keyDown(divider, { key: "ArrowLeft" });
  expect(Number(divider.getAttribute("aria-valuenow"))).toBe(initial + 24);
  fireEvent.keyDown(divider, { key: "Home" });
  expect(divider.getAttribute("aria-valuenow")).toBe("280");
  fireEvent.keyDown(divider, { key: "End" });
  expect(divider.getAttribute("aria-valuenow")).toBe(
    divider.getAttribute("aria-valuemax"),
  );
  Object.assign(divider, {
    setPointerCapture: vi.fn(),
    releasePointerCapture: vi.fn(),
  });
  // jsdom does not provide PointerEvent coordinates by default.
  const pointer = (name: string, x: number) =>
    fireEvent(
      divider,
      new MouseEvent(name, { bubbles: true, button: 0, clientX: x }),
    );
  pointer("pointerdown", 500);
  pointer("pointermove", 600);
  expect(Number(divider.getAttribute("aria-valuenow"))).toBe(
    Number(divider.getAttribute("aria-valuemax")) - 100,
  );
  pointer("pointerup", 600);
});

it("keeps the visible paragraph across nested modal geometry and a hidden assistant home", () => {
  vi.spyOn(HTMLElement.prototype, "getClientRects").mockImplementation(
    function (this: HTMLElement) {
      return (this.closest("dialog") ? [{}] : []) as unknown as DOMRectList;
    },
  );
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    function (this: HTMLElement) {
      const output = this.closest(".assistant-output") as HTMLElement | null;
      const nested =
        this.closest("dialog")?.querySelector("h2")?.textContent === "Nested";
      const top =
        this.tagName === "P"
          ? (nested ? 700 : 500) - (output?.scrollTop || 0)
          : 0;
      return {
        top,
        bottom: top + 40,
        width: 1000,
        height: 40,
        left: 0,
        right: 1000,
        x: 0,
        y: top,
        toJSON() {},
      };
    },
  );
  function Harness() {
    const [open, setOpen] = useState(false);
    const [nested, setNested] = useState(false);
    return (
      <ModalAssistantProvider
        assistant={
          <div className="assistant-output">
            <p>Currently reading</p>
          </div>
        }
      >
        <AssistantHome />
        <button onClick={() => setOpen(true)}>Open reading</button>
        {open && (
          <Modal title="Reading" close={() => setOpen(false)}>
            <button onClick={() => setNested(true)}>Nested reading</button>
            {nested && (
              <Modal title="Nested" close={() => setNested(false)}>
                Details
              </Modal>
            )}
          </Modal>
        )}
      </ModalAssistantProvider>
    );
  }
  render(<Harness />);
  fireEvent.click(screen.getByText("Open reading"));
  const output = screen.getByText("Currently reading").parentElement!;
  output.scrollTop = 480;
  fireEvent.scroll(output);
  const collapse = screen.getByRole("button", { name: "收起助手" });
  fireEvent.click(collapse);
  expect(collapse.getAttribute("aria-expanded")).toBe("false");
  expect(output.closest("aside")?.hidden).toBe(true);
  expect(screen.queryByRole("separator")).toBeNull();
  output.scrollTop = 0;
  fireEvent.scroll(output);
  // Simulate the paragraph reflowing lower in the narrower nested assistant.
  const nestedTitle = screen.getByText("Nested reading");
  fireEvent.click(nestedTitle);
  const nested = within(screen.getByRole("dialog", { name: "Nested" }));
  expect(nested.getByRole("button", { name: "展开助手" })).toBeTruthy();
  fireEvent.click(nested.getByRole("button", { name: "展开助手" }));
  expect(output.scrollTop).toBe(680);
  fireEvent.click(
    within(screen.getByRole("dialog", { name: "Nested" })).getByRole("button", {
      name: "关闭窗口",
    }),
  );
  expect(output.closest("aside")?.hidden).toBe(true);
  output.scrollTop = 0;
  fireEvent.scroll(output);
  fireEvent.click(screen.getByRole("button", { name: "展开助手" }));
  expect(collapse.getAttribute("aria-expanded")).toBe("true");
  expect(screen.getByText("Currently reading").parentElement).toBe(output);
  expect(output.scrollTop).toBe(480);
  fireEvent.click(
    within(screen.getByRole("dialog", { name: "Reading" })).getByRole(
      "button",
      { name: "关闭窗口" },
    ),
  );
  // A hidden home can clamp browser scroll; reopening restores the last reading.
  output.scrollTop = 0;
  fireEvent.scroll(output);
  fireEvent.click(screen.getByText("Open reading"));
  expect(output.scrollTop).toBe(480);
});

it("restores the enclosing logical discussion target when a nested reading closes", () => {
  const outer = { kind: "material" as const, material_id: "material:outer" };
  const inner = { kind: "material" as const, material_id: "material:inner" };
  function Reader() {
    const reference = useContext(ModalDiscussionContext);
    return (
      <output>
        {reference?.kind === "material" ? reference.material_id : "no target"}
      </output>
    );
  }
  function View() {
    const [nested, setNested] = useState(false);
    return (
      <ModalAssistantProvider assistant={<Reader />}>
        <AssistantHome />
        <Modal title="Outer" discussionReference={outer}>
          <button onClick={() => setNested(true)}>Open nested</button>
          {nested && (
            <Modal
              title="Inner"
              discussionReference={inner}
              close={() => setNested(false)}
            >
              <button onClick={() => setNested(false)}>Return outer</button>
            </Modal>
          )}
        </Modal>
      </ModalAssistantProvider>
    );
  }
  render(<View />);
  expect(screen.getByText("material:outer")).toBeTruthy();
  fireEvent.click(screen.getByText("Open nested"));
  expect(screen.getByText("material:inner")).toBeTruthy();
  fireEvent.click(screen.getByText("Return outer"));
  expect(screen.getByText("material:outer")).toBeTruthy();
});

it.each([undefined, null, "inherit"] as const)(
  "uses an explicit nested discussion policy: %s",
  (policy) => {
    const outer = { kind: "material" as const, material_id: "outer-material" };
    function Target() {
      const reference = useContext(ModalDiscussionContext);
      return (
        <output>
          {reference?.kind === "material" ? reference.material_id : "cleared"}
        </output>
      );
    }
    function View() {
      const [nested, setNested] = useState(false);
      return (
        <ModalAssistantProvider assistant={<Target />}>
          <AssistantHome />
          <Modal title="Outer target" discussionReference={outer}>
            <button onClick={() => setNested(true)}>Open policy window</button>
            {nested && (
              <Modal
                title="Policy window"
                discussionReference={policy}
                close={() => setNested(false)}
              >
                <button onClick={() => setNested(false)}>Return target</button>
              </Modal>
            )}
          </Modal>
        </ModalAssistantProvider>
      );
    }
    render(<View />);
    expect(screen.getByText("outer-material")).toBeTruthy();
    fireEvent.click(screen.getByText("Open policy window"));
    expect(
      screen.getByText(policy === "inherit" ? "outer-material" : "cleared"),
    ).toBeTruthy();
    fireEvent.click(screen.getByText("Return target"));
    expect(screen.getByText("outer-material")).toBeTruthy();
  },
);

it("returns from a source to the same reading width without changing other windows", () => {
  const place = {};
  const view = (key: string, dockPlace?: typeof place) => (
    <ModalAssistantProvider assistant={<p>Assistant</p>}>
      <AssistantHome />
      <Modal key={key} title={key} layout="reading" dockPlace={dockPlace}>
        Reading
      </Modal>
    </ModalAssistantProvider>
  );
  const ui = render(view("history", place));
  fireEvent.keyDown(screen.getByRole("separator"), { key: "ArrowLeft" });
  const width = screen.getByRole("separator").getAttribute("aria-valuenow");
  expect(width).toBe("366");
  fireEvent.click(screen.getByRole("button", { name: "收起助手" }));
  ui.rerender(view("source"));
  expect(screen.getByRole("separator").getAttribute("aria-valuenow")).toBe("342");
  ui.rerender(view("history again", place));
  fireEvent.click(screen.getByRole("button", { name: "展开助手" }));
  expect(screen.getByRole("separator").getAttribute("aria-valuenow")).toBe(width);
});
