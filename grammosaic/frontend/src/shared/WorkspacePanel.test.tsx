// @vitest-environment jsdom
import { useEffect, useState } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeAll, expect, it, vi } from "vitest";
import { useWorkbenchLayout } from "../app/useWorkbenchLayout";
import { WorkspacePanel } from "./WorkspacePanel";
import { AssistantHome, ModalAssistantProvider } from "./ModalAssistant";
import { Modal } from "./Modal";
import { RESEARCH_ELEMENT_MIME } from "./ResearchElement";

beforeAll(() => {
  Object.defineProperty(window, "innerWidth", { value: 1440, writable: true });
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

function Draft({ mounted }: { mounted: () => void }) {
  const [draft, setDraft] = useState("");
  useEffect(mounted, []);
  return (
    <textarea
      aria-label="讨论草稿"
      value={draft}
      onChange={(event) => setDraft(event.target.value)}
    />
  );
}
function Panel({
  mounted,
  initiallyOpen = true,
  assistant = false,
  draft,
}: {
  mounted: () => void;
  initiallyOpen?: boolean;
  assistant?: boolean;
  draft?: string;
}) {
  const [open, setOpen] = useState(initiallyOpen);
  const [modal, setModal] = useState(false);
  const layout = useWorkbenchLayout("overview", !open, false, { current: null });
  const panel = (
    <>
      <button
        id="assistant-launcher"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {open ? "收起研究助手入口" : "打开研究助手"}
      </button>
      <WorkspacePanel
        id="discussion-panel"
        launcherId="assistant-launcher"
        title="研究助手"
        icon="chat"
        placement={layout.assistant}
        onPlacementChange={layout.place}
        draft={draft}
        open={open}
        onOpenChange={setOpen}
      >
        {assistant ? <AssistantHome /> : <Draft mounted={mounted} />}
      </WorkspacePanel>
      <button onClick={() => setModal(true)}>阅读资料</button>
      {modal && (
        <Modal title="原资料" close={() => setModal(false)}>
          <p>保存的原资料</p>
        </Modal>
      )}
    </>
  );
  return assistant ? (
    <ModalAssistantProvider assistant={<Draft mounted={mounted} />}>
      {panel}
    </ModalAssistantProvider>
  ) : (
    panel
  );
}
const write = (value: string) =>
  fireEvent.change(screen.getByLabelText("讨论草稿"), { target: { value } });
const draftValue = () =>
  (screen.getByLabelText("讨论草稿") as HTMLTextAreaElement).value;
const collapse = () =>
  fireEvent.click(
    within(screen.getByRole("complementary", { name: "研究助手" })).getByRole(
      "button",
      { name: "收起研究助手" },
    ),
  );

it("keeps the same child draft mounted while collapsed and reopened", () => {
  const mounted = vi.fn();
  render(<Panel mounted={mounted} />);
  const draft = screen.getByLabelText("讨论草稿");
  write("继续比较 present 与 absent");
  collapse();
  expect(screen.queryByRole("textbox", { name: "讨论草稿" })).toBeNull();
  expect(
    screen
      .getByRole("button", { name: "打开研究助手" })
      .getAttribute("aria-expanded"),
  ).toBe("false");
  fireEvent.click(screen.getByRole("button", { name: "打开研究助手" }));
  expect(screen.getByRole("textbox", { name: "讨论草稿" })).toBe(draft);
  expect(draftValue()).toBe("继续比较 present 与 absent");
  expect(mounted).toHaveBeenCalledOnce();
});

it("keeps the assistant available inside a modal while its home panel is collapsed and returns its draft", () => {
  const mounted = vi.fn();
  render(<Panel mounted={mounted} assistant />);
  const draft = screen.getByLabelText("讨论草稿");
  write("原问题草稿");
  collapse();
  fireEvent.click(screen.getByRole("button", { name: "阅读资料" }));
  const modal = screen.getByRole("dialog", { name: "原资料" });
  expect(within(modal).getByRole("textbox", { name: "讨论草稿" })).toBe(draft);
  write("读完资料后的追问");
  fireEvent.click(within(modal).getByRole("button", { name: "关闭窗口" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(
    screen
      .getByRole("button", { name: "打开研究助手" })
      .getAttribute("aria-expanded"),
  ).toBe("false");
  fireEvent.click(screen.getByRole("button", { name: "打开研究助手" }));
  expect(screen.getByRole("textbox", { name: "讨论草稿" })).toBe(draft);
  expect(draftValue()).toBe("读完资料后的追问");
  expect(mounted).toHaveBeenCalledOnce();
});

it("switches between floating and docked placement without remounting the contents", () => {
  const mounted = vi.fn();
  render(<Panel mounted={mounted} />);
  const draft = screen.getByLabelText("讨论草稿");
  write("不丢失的草稿");
  fireEvent.click(screen.getByRole("button", { name: "右侧固定研究助手" }));
  expect(
    screen
      .getByRole("complementary", { name: "研究助手" })
      .classList.contains("docked"),
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "悬浮研究助手" }));
  expect(
    screen
      .getByRole("complementary", { name: "研究助手" })
      .classList.contains("floating"),
  ).toBe(true);
  expect(screen.getByLabelText("讨论草稿")).toBe(draft);
  expect(draftValue()).toBe("不丢失的草稿");
  expect(mounted).toHaveBeenCalledOnce();
});

it("exposes underlying drop targets during a material drag and restores the window afterward", () => {
  render(<Panel mounted={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "悬浮研究助手" }));
  const panel = screen.getByRole("complementary", { name: "研究助手" });
  fireEvent.drag(screen.getByLabelText("讨论草稿"), {
    dataTransfer: { types: [RESEARCH_ELEMENT_MIME] },
  });
  expect(panel.getAttribute("data-dragging-object")).toBe("true");
  fireEvent.dragEnd(screen.getByLabelText("讨论草稿"));
  expect(panel.hasAttribute("data-dragging-object")).toBe(false);
  expect(panel.hidden).toBe(false);
});

it("lets a user dock the expanded assistant without remounting its draft", () => {
  const mounted = vi.fn();
  function ExpandedPanel() {
    const [expanded, setExpanded] = useState(true);
    return (
      <WorkspacePanel
        id="expanded-discussion"
        title="研究助手"
        icon="chat"
        open
        expanded={expanded}
        placement={expanded ? "floating" : "right"}
        onPlacementChange={next => setExpanded(next === "floating")}
        onOpenChange={() => {}}
      >
        <Draft mounted={mounted} />
      </WorkspacePanel>
    );
  }
  render(<ExpandedPanel />);
  write("放大阅读中的草稿");
  fireEvent.click(screen.getByRole("button", { name: "右侧固定研究助手" }));
  expect(screen.getByRole("complementary").classList.contains("docked")).toBe(
    true,
  );
  expect(draftValue()).toBe("放大阅读中的草稿");
  expect(mounted).toHaveBeenCalledOnce();
});

it("persists dock side and divider width, without adding a collapsed handle", () => {
  const mounted = vi.fn();
  const view = render(<Panel mounted={mounted} />);
  expect(screen.getByRole("complementary").parentElement?.dataset.placement).toBe("right");
  fireEvent.click(screen.getByRole("button", { name: "左侧固定研究助手" }));
  const divider = screen.getByRole("separator", { name: "调整研究助手宽度" });
  fireEvent.keyDown(divider, { key: "ArrowRight" });
  expect(divider.getAttribute("aria-valuenow")).toBe("364");
  collapse();
  expect(document.querySelector(".workspace-panel-launcher")).toBeNull();
  expect(screen.queryByRole("separator")).toBeNull();
  view.unmount();
  render(<Panel mounted={mounted} />);
  expect(
    screen
      .getByRole("complementary")
      .parentElement?.getAttribute("data-placement"),
  ).toBe("left");
  expect(screen.getByRole("separator").getAttribute("aria-valuenow")).toBe(
    "364",
  );
  fireEvent.click(screen.getByRole("button", { name: "右侧固定研究助手" }));
  fireEvent.keyDown(screen.getByRole("separator"), { key: "ArrowRight" });
  expect(screen.getByRole("separator").getAttribute("aria-valuenow")).toBe(
    "344",
  );
});

it("resizes a docked panel using its divider", () => {
  vi.stubGlobal("PointerEvent", MouseEvent);
  render(<Panel mounted={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "右侧固定研究助手" }));
  const divider = screen.getByRole("separator");
  Object.defineProperty(divider, "setPointerCapture", { value: vi.fn() });
  fireEvent.pointerDown(divider, { button: 0, clientX: 700, pointerId: 1 });
  fireEvent.pointerMove(divider, { clientX: 640, pointerId: 1 });
  fireEvent.pointerUp(divider, { pointerId: 1 });
  expect(divider.getAttribute("aria-valuenow")).toBe("404");
  expect(
    screen
      .getByRole("complementary")
      .parentElement?.style.getPropertyValue("--aux-width"),
  ).toBe("404px");
});

it("keeps space for the canvas with the assistant on either side of a 1366px workspace", () => {
  window.innerWidth = 1366;
  try {
    render(<Panel mounted={vi.fn()} />);
    for (const [side, key] of [["右", "ArrowLeft"], ["左", "ArrowRight"]]) {
      fireEvent.click(screen.getByRole("button", { name: `${side}侧固定研究助手` }));
      const divider = screen.getByRole("separator");
      for (let step = 0; step < 6; step++) fireEvent.keyDown(divider, { key });
      expect(divider.getAttribute("aria-valuenow")).toBe("428");
    }
  } finally {
    window.innerWidth = 1440;
  }
});

it("stores only changed dimensions, leaving placement to the workbench and other windows' sizes intact", () => {
  const key = "grammosaic.panel-layout.discussion-panel";
  render(<Panel mounted={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "底部固定研究助手" }));
  expect(localStorage.getItem(key)).toBeNull();
  localStorage.setItem(key, JSON.stringify({ width: 387, floatingWidth: 505 }));
  fireEvent.keyDown(screen.getByRole("separator"), { key: "ArrowUp" });
  expect(JSON.parse(localStorage.getItem(key)!)).toEqual({
    width: 387, floatingWidth: 505, bottomHeight: 244,
  });
});

it("retains both dimensions of a resized floating window when reopened and restored", () => {
  let resized: () => void = () => {};
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(callback: () => void) {
        resized = callback;
      }
      observe() {}
      disconnect() {}
    },
  );
  const view = render(<Panel mounted={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "悬浮研究助手" }));
  const panel = screen.getByRole("complementary");
  const host = panel.parentElement!;
  expect(panel.style.right).toBe("24px");
  panel.style.width = "510px";
  panel.style.height = "420px";
  Object.defineProperty(panel, "offsetWidth", { value: 400 });
  Object.defineProperty(panel, "offsetHeight", { value: 420 });
  // Native CSS resizing notifies the observer for both dimensions.
  act(() => resized());
  expect(host.style.getPropertyValue("--floating-width")).toBe("510px");
  collapse();
  expect(panel.hidden).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "打开研究助手" }));
  expect(panel.style.width).toBe("510px");
  expect(panel.style.right).toBe("24px");
  expect(panel.style.height).toBe("420px");
  view.unmount();
  render(<Panel mounted={vi.fn()} />);
  expect(screen.getByRole("complementary").style.width).toBe("510px");
  expect(screen.getByRole("complementary").style.height).toBe("420px");
});

it("keeps a draft across bottom docking, folding and keyboard resizing", () => {
  const mounted = vi.fn();
  const panel = <Panel mounted={mounted} draft="我的草稿" />;
  const view = render(panel);
  write("我的草稿");
  fireEvent.click(screen.getByRole("button", {name:"底部固定研究助手"}));
  const divider = screen.getByRole("separator", {name:"调整研究助手高度"});
  expect(divider.getAttribute("aria-orientation")).toBe("horizontal");
  fireEvent.keyDown(divider, {key:"ArrowUp"});
  expect(divider.getAttribute("aria-valuenow")).toBe("244");
  fireEvent.click(screen.getByRole("button", {name:"折叠研究助手"}));
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.getByText("草稿 · 我的草稿")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name:"展开研究助手"}));
  expect(draftValue()).toBe("我的草稿");
  expect(mounted).toHaveBeenCalledOnce();
  view.unmount();
  render(panel);
  expect(screen.getByRole("separator").getAttribute("aria-valuenow")).toBe("244");
});

it("preserves a wide dock preference through a smaller viewport", () => {
  render(<Panel mounted={vi.fn()}/>);
  fireEvent.click(screen.getByRole("button", {name:"右侧固定研究助手"}));
  const divider = screen.getByRole("separator");
  const initial = divider.getAttribute("aria-valuenow");
  window.innerWidth = 890;
  fireEvent(window, new Event("resize"));
  expect(Number(divider.getAttribute("aria-valuenow"))).toBeLessThan(Number(initial));
  window.innerWidth = 1440;
  fireEvent(window, new Event("resize"));
  expect(divider.getAttribute("aria-valuenow")).toBe(initial);
});
