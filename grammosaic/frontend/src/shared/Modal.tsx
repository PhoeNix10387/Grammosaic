import React, {
  useContext,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import type { ModalDiscussionReference } from "./ModalAssistant";
import { ModalAssistantContext, ModalReplyContext, RecallAssistantContext } from "./ModalAssistant";
import type { CSSProperties, RefObject } from "react";
import "./modal.css";
import { Icon } from "./Icon";
import {
  allowResearchAttachmentDrop,
  dropResearchAttachment,
  hasResearchElementDrag,
} from "./ResearchElement";

type OpenModal = { dialog: HTMLDialogElement; heading: HTMLHeadingElement };
const opened: OpenModal[] = [];

function topModal() {
  return opened
    .slice()
    .reverse()
    .find(({ dialog }) => dialog.isConnected && dialog.open);
}

function focusHeading(heading: HTMLHeadingElement) {
  heading.tabIndex = -1;
  heading.focus();
}

function tabStops(dialog: HTMLDialogElement) {
  return Array.from(
    dialog.querySelectorAll<HTMLElement>(
      "button,input,select,textarea,a[href],area[href],summary,iframe,[contenteditable=true],[tabindex]",
    ),
  ).filter(
    (element) =>
      element.closest("dialog") === dialog &&
      !element.hasAttribute("data-frame-return") &&
      element.tabIndex >= 0 &&
      !element.matches(":disabled") &&
      element.getClientRects().length > 0 &&
      getComputedStyle(element).visibility !== "hidden",
  );
}

/** Stored with a reading position so a round trip to another page keeps the same text width. */
export type ModalDockPlace = { collapsed?: boolean; width?: number };

export function Modal({
  title,
  headingContent,
  open = true,
  close,
  closeLabel,
  children,
  className,
  layout = "default",
  footer,
  initialFocusRef,
  discussionReference,
  dockPlace,
}: {
  dockPlace?: ModalDockPlace;
  open?: boolean;
  discussionReference?: ModalDiscussionReference;
  title: string;
  headingContent?: React.ReactNode;
  close?: () => void;
  closeLabel?: string;
  children: React.ReactNode;
  className?: string;
  layout?: "default" | "reading";
  footer?: React.ReactNode;
  initialFocusRef?: RefObject<HTMLElement | null>;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const assistantDock = useContext(ModalAssistantContext);
  const recall = useContext(RecallAssistantContext);
  const assistantSlot = useRef<HTMLElement>(null);
  const readingPanel = useRef<HTMLDivElement>(null);
  const [dockCollapsed, setDockCollapsed] = useState(false);
  // A short stacked layout cannot fit both a document and the composer.
  // Keep the desktop preference and both mounted while switching between them.
  const [compactView, setCompactView] = useState<"reader" | "assistant">();
  const assistantCollapsed = !!recall || (compactView ? compactView === "reader" : dockCollapsed);
  const newReply = useContext(ModalReplyContext);
  const unread = assistantCollapsed && !recall && !!newReply;
  const assistantAction = recall ? "收回独立助手" : unread ? "查看新回复"
    : assistantCollapsed ? "展开助手" : "收起助手";
  const revealAssistant = () => {
    if (dockPlace) dockPlace.collapsed = false;
    setDockCollapsed(false);
    setCompactView(current => current && "assistant");
  };
  const [assistantWidth, setAssistantWidth] = useState(dockPlace?.width ?? 342);
  const [availableWidth, setAvailableWidth] = useState(
    () => window.innerWidth - 32,
  );
  const restoreReading = useRef<(() => void) | null>(null);
  const dragging = useRef<{ x: number; width: number } | null>(null);
  const maximumWidth = Math.max(280, Math.min(720, availableWidth - 368));
  const width = Math.max(280, Math.min(assistantWidth, maximumWidth));
  const resizeAssistant = (next: number) => {
    const resized = Math.max(280, Math.min(next, maximumWidth));
    if (resized === width) return;
    restoreReading.current ??= assistantDock?.preserveReading() ?? null;
    if (dockPlace) dockPlace.width = resized;
    setAssistantWidth(resized);
  };
  useLayoutEffect(() => {
    restoreReading.current?.();
    restoreReading.current = null;
  }, [width, assistantCollapsed]);
  useLayoutEffect(() => {
    if (!open || !assistantDock || !ref.current) return;
    const dialog = ref.current;
    const update = () => {
      setAvailableWidth(
        dialog.getBoundingClientRect().width || window.innerWidth - 32,
      );
      const compact = layout === "reading" && window.innerWidth <= 700 && window.innerHeight <= 600;
      const typing = assistantSlot.current?.contains(document.activeElement);
      setCompactView(current => compact ? current ?? (typing ? "assistant" : "reader") : undefined);
    };
    update();
    const observer =
      typeof ResizeObserver === "undefined" ? null : new ResizeObserver(update);
    observer?.observe(dialog);
    window.addEventListener("resize", update);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", update);
    };
  }, [assistantDock, open, layout]);
  const heading = useRef<HTMLHeadingElement>(null);
  const returnFocus = useRef<(() => void) | null>(null);
  const id = useId();
  useLayoutEffect(() => {
    if (!open) {
      setCompactView(undefined);
      // React restores pre-commit focus after layout cleanup. A retained closed
      // dialog must return it again after that commit; unmounted dialogs do not.
      returnFocus.current?.();
      returnFocus.current = null;
      return;
    }
    const previous = document.activeElement as HTMLElement | null;
    returnFocus.current = null;
    const dialog = ref.current!;
    const trapTab = (event: KeyboardEvent) => {
      const dialog = ref.current!;
      if (event.key !== "Tab" || topModal()?.dialog !== dialog) return;
      const stops = tabStops(dialog);
      const first = stops[0],
        last = stops.at(-1);
      const active = document.activeElement;
      if (!first || !last) {
        event.preventDefault();
        if (heading.current) focusHeading(heading.current);
        return;
      }
      const beforeFirst =
        active === dialog ||
        !!(
          active &&
          active.compareDocumentPosition(first) &
            Node.DOCUMENT_POSITION_FOLLOWING
        );
      const afterLast = !!(
        active &&
        active.compareDocumentPosition(last) & Node.DOCUMENT_POSITION_PRECEDING
      );
      if (
        event.shiftKey
          ? active === first || beforeFirst
          : active === last || afterLast
      ) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
      }
    };
    dialog.addEventListener("keydown", trapTab);
    const entry = { dialog, heading: heading.current! };
    opened.push(entry);
    if (!dialog.open) dialog.showModal();
    if (assistantDock) {
      const collapsed = dockPlace?.collapsed ?? assistantDock.collapsedOnOpen();
      if (dockPlace) dockPlace.collapsed = collapsed;
      setDockCollapsed(collapsed);
    }
    const detachAssistant = assistantDock?.attach(
      assistantSlot.current!,
      false,
      revealAssistant,
      layout === "reading" ? { page: id, stage: readingPanel } : undefined,
    );
    const initial =
      initialFocusRef?.current ?? (layout === "reading" ? entry.heading : null);
    initial?.focus();
    return () => {
      // Passive cleanup may run after React has detached the closing dialog.
      const wasTop = opened[opened.length - 1] === entry;
      opened.splice(opened.indexOf(entry), 1);
      if (dialog.open) dialog.close();
      detachAssistant?.();
      dialog.removeEventListener("keydown", trapTab);
      if (!wasTop) return;
      returnFocus.current = () => {
        const parent = topModal();
        if (parent) {
          if (previous?.isConnected && parent.dialog.contains(previous)) {
            previous.focus();
            if (document.activeElement !== previous)
              focusHeading(parent.heading);
          } else focusHeading(parent.heading);
        } else if (previous?.isConnected) previous.focus();
      };
      returnFocus.current();
    };
  }, [open]);
  const discussionIdentity = JSON.stringify(discussionReference ?? null);
  useLayoutEffect(() => {
    if (open && assistantSlot.current)
      assistantDock?.setReference(
        assistantSlot.current,
        discussionReference ?? null,
      );
  }, [assistantDock, discussionIdentity, open]);
  const content = (
    <>
      <div className="modal-heading">
        <h2
          id={id}
          ref={heading}
          tabIndex={layout === "reading" ? -1 : undefined}
        >
          <span>{title}</span>
        </h2>
        {headingContent}
        {assistantDock && <div className="study-work-status" />}
        {assistantDock && (
          <button
            type="button"
            className="modal-assistant-toggle"
            data-unread={unread || undefined}
            aria-label={assistantAction}
            title={assistantAction}
            aria-expanded={!assistantCollapsed}
            aria-controls={`${id}-assistant`}
            onDragEnter={(event) => {
              if (!recall && hasResearchElementDrag(event.dataTransfer))
                revealAssistant();
            }}
            onDragOver={allowResearchAttachmentDrop}
            onDrop={dropResearchAttachment}
            onClick={() => {
              if (recall) return recall();
              if (unread) newReply();
              restoreReading.current = assistantDock.preserveReading();
              if (compactView) setCompactView(assistantCollapsed ? "assistant" : "reader");
              else {
                if (dockPlace) dockPlace.collapsed = !dockCollapsed;
                setDockCollapsed(!dockCollapsed);
              }
            }}
          >
            <Icon name={recall ? "contract" : compactView === "assistant" ? "book" : "chat"} size={18} />
          </button>
        )}
        {close && (
          <button
            type="button"
            className={closeLabel ? "modal-return" : "close"}
            aria-label={closeLabel || "关闭窗口"}
            title={closeLabel || "关闭窗口"}
            onClick={close}
          >
            {closeLabel ? <><Icon name="arrow-left" size={15} />{closeLabel}</> : <Icon name="close" size={18} />}
          </button>
        )}
      </div>
      {layout === "reading" ? (
        <div className="modal-body">{children}</div>
      ) : (
        children
      )}
      {footer != null && <footer className="modal-footer">{footer}</footer>}
    </>
  );
  return (
    <dialog
      ref={ref}
      className={[
        "modal",
        layout === "reading" && "modal-reading",
        assistantDock && "modal-with-assistant",
        assistantDock && assistantCollapsed && "modal-assistant-collapsed",
        !recall && compactView === "assistant" && "modal-compact-assistant",
        className,
      ]
        .filter(Boolean)
        .join(" ")}
      onCancel={(e) => {
        e.preventDefault();
        e.stopPropagation();
        if (topModal()?.dialog === ref.current) close?.();
      }}
      style={
        assistantDock
          ? ({ "--modal-assistant-width": `${width}px` } as CSSProperties)
          : undefined
      }
      aria-labelledby={id}
    >
      {assistantDock ? (
        <>
          <div className="modal-main" ref={readingPanel}>{content}</div>
          <div
            className="modal-assistant-splitter"
            hidden={assistantCollapsed}
            role="separator"
            aria-label="调整窗口内助手宽度"
            aria-orientation="vertical"
            aria-valuemin={280}
            aria-valuemax={maximumWidth}
            aria-valuenow={width}
            tabIndex={0}
            onKeyDown={(event) => {
              const next =
                event.key === "ArrowLeft"
                  ? width + 24
                  : event.key === "ArrowRight"
                    ? width - 24
                    : event.key === "Home"
                      ? 280
                      : event.key === "End"
                        ? maximumWidth
                        : null;
              if (next == null) return;
              event.preventDefault();
              resizeAssistant(next);
            }}
            onPointerDown={(event) => {
              if (event.button !== 0) return;
              dragging.current = { x: event.clientX, width };
              event.currentTarget.setPointerCapture(event.pointerId);
            }}
            onPointerMove={(event) => {
              if (dragging.current)
                resizeAssistant(
                  dragging.current.width + dragging.current.x - event.clientX,
                );
            }}
            onPointerUp={(event) => {
              dragging.current = null;
              event.currentTarget.releasePointerCapture(event.pointerId);
            }}
            onPointerCancel={() => {
              dragging.current = null;
            }}
            onLostPointerCapture={() => {
              dragging.current = null;
            }}
          />
          <aside
            className="modal-assistant"
            id={`${id}-assistant`}
            hidden={assistantCollapsed}
            ref={assistantSlot}
          />
        </>
      ) : (
        content
      )}
      <span
        className="sr-only modal-frame-return"
        data-frame-return=""
        tabIndex={0}
        onFocus={() => {
          const dialog = ref.current;
          if (!dialog || topModal()?.dialog !== dialog) return;
          // A Tab leaving an embedded document does not bubble through this dialog.
          const first = tabStops(dialog)[0];
          if (first) first.focus({ preventScroll: true });
          else if (heading.current) focusHeading(heading.current);
        }}
      />
    </dialog>
  );
}
